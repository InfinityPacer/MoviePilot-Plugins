"""
入库辅助三项能力：整理后局部刷新 Plex（无整库回退）、已有剧集补进订阅、剧集根目录 .plexmatch。
"""

from __future__ import annotations

import errno
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.application.directory import DirectoryHelper
from app.chain.subscribe import SubscribeChain
from app.schemas.file import FileURI
from app.schemas.types import MediaSource, MediaType
from app.sdk.logging import logger

from .delete_sync import MediaKind, infer_media_kind
from .history import fetch_local_tv_tmdb_page
from .plex_api import SUPPORTED_SECTION_TYPES, PlexApi, PlexClientError, PlexPartInfo, PlexServerEndpoint
from .schemas import (
    AttentionItem,
    PlexLibraryInfo,
    PlexMatchBackfillSummary,
    PlexMatchStatus,
    PlexServerStatus,
    SubscribeBackfillActivity,
    SubscribeBackfillStatus,
    TransferRefreshStatus,
)
from .store import (
    SEASON_DIR_RE,
    StateStore,
    as_mapping,
    dir_tree_has_media,
    fold_name,
    fold_parts,
    format_episode_ranges,
    format_season_label,
    host_video_extensions,
    is_local_storage,
    is_relative_to,
    normalize_posix_path,
    parent_dir,
    parse_optional_int,
    parse_plex_guids,
    parse_positive_int,
    path_parts,
    split_title_year,
)

DEFAULT_DEBOUNCE_SECONDS = 5.0
DEFAULT_MAX_DEBOUNCE_SECONDS = 20.0
DEFAULT_VERIFY_DELAY_SECONDS = 300.0
RECENT_PAGE_LIMIT = 100
PLEXMATCH_FILENAME = ".plexmatch"
PLEXMATCH_MARKER = "# Managed by Cirvel"
JOB_ID_REFRESH_DUE = "transfer_refresh_due"
JOB_ID_VERIFY_DUE = "transfer_verify_due"
JOB_ID_SUBSCRIBE_BACKFILL = "subscribe_backfill"
_TMDB_LINE_RE = re.compile(r"^tmdbid\s*:\s*(\d+)$", re.IGNORECASE)
_TYPE_DIR_NAMES = frozenset({"电视剧", "剧集", "电影", "tv", "tv shows", "shows", "series", "movie", "movies"})


def _field_of(obj: Any, name: str, default: Any = None) -> Any:
    return (
        default
        if obj is None
        else (obj.get(name, default) if isinstance(obj, Mapping) else getattr(obj, name, default))
    )


@dataclass(frozen=True, slots=True)
class ParsedTransferTarget:
    mp_dir: str
    target_path: str
    is_dir: bool
    mp_files: tuple[str, ...]
    media_kind: Optional[MediaKind]
    tmdb_id: Optional[int]
    title: str
    year: Optional[int] = None
    category: Optional[str] = None


def parse_transfer_complete(
    event_data: Any, *, directory_media_types: Sequence[tuple[str, MediaKind]] = ()
) -> Optional[ParsedTransferTarget]:
    data = as_mapping(event_data)
    ti = data.get("transferinfo")
    if ti is None or not bool(_field_of(ti, "success", False)):
        return None
    t_item, t_dir = _field_of(ti, "target_item"), _field_of(ti, "target_diritem")
    if not is_local_storage(str(_field_of(t_item, "storage") or _field_of(t_dir, "storage") or "").strip() or None):
        return None
    raw_t, raw_d = str(_field_of(t_item, "path") or "").strip(), str(_field_of(t_dir, "path") or "").strip()
    if raw_t:
        is_dir = _field_of(t_item, "type") == "dir" or raw_t.endswith("/")
        target_path = normalize_posix_path(raw_t)
        mp_dir = target_path if is_dir else parent_dir(target_path)
    elif raw_d:
        is_dir, target_path = True, normalize_posix_path(raw_d)
        mp_dir = target_path
    else:
        return None
    if not mp_dir or mp_dir == "/":
        return None
    mi = data.get("mediainfo")
    rt = _field_of(mi, "type")
    if rt is MediaType.MUSIC:
        return None
    if rt is MediaType.MOVIE:
        mk: Optional[MediaKind] = "movie"
    elif rt is MediaType.TV:
        mk = "show"
    else:
        ts = str(rt.value if hasattr(rt, "value") else (rt or "")).strip().lower()
        if ts in {"音乐", "music", "音频", "audio", "未知"}:
            return None
        if ts in {"电影", "movie"}:
            mk = "movie"
        elif ts in {"电视剧", "show", "tv", "episode"}:
            mk = "show"
        else:
            mk = infer_media_kind(
                {}, mp_dir=mp_dir, target_path=target_path, directory_media_types=directory_media_types
            )
    tmdb_id = parse_positive_int(_field_of(mi, "tmdb_id"))
    if tmdb_id is None and (
        _field_of(mi, "media_source") == MediaSource.TMDB
        or str(_field_of(mi, "media_source") or "").strip().lower() == "themoviedb"
    ):
        tmdb_id = parse_positive_int(_field_of(mi, "media_id"))
    year = parse_positive_int(_field_of(mi, "year"))
    raw_title = str(_field_of(mi, "title") or _field_of(mi, "title_year") or "").strip()
    title, year = split_title_year(raw_title or (path_parts(mp_dir)[-1] if path_parts(mp_dir) else mp_dir), year)
    cat = str(_field_of(mi, "category") or "").strip() or None
    return ParsedTransferTarget(
        mp_dir, target_path, is_dir, (target_path,) if not is_dir else (), mk, tmdb_id, title, year, cat
    )


@dataclass(slots=True)
class _PendingRefresh:
    mp_dir: str
    media_kind: Optional[MediaKind]
    title: str
    mp_files: set[str]
    first_at: float
    ready_at: float
    year: Optional[int] = None
    tmdb_id: Optional[int] = None


@dataclass(slots=True)
class _PendingVerify:
    server_name: str
    section_id: str
    section_type: str
    mp_dir: str
    plex_dir: str
    title: str
    file_pairs: dict[str, str] = field(default_factory=dict)
    check_at: float = 0.0
    year: Optional[int] = None
    tmdb_id: Optional[int] = None


class TransferRefresh:
    """整理后防抖局部刷新与零整库核对（最近变动单页 + find_work_items 点查）。"""

    def __init__(
        self,
        *,
        plex_api: PlexApi,
        store: StateStore,
        servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]],
        roots_provider: Callable[[], tuple[str, ...]],
        schedule_once: Callable[[str, Callable[[], Any], str, float], bool],
        clock: Callable[[], float] = time.time,
        debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
        max_debounce_seconds: float = DEFAULT_MAX_DEBOUNCE_SECONDS,
        verify_delay_seconds: float = DEFAULT_VERIFY_DELAY_SECONDS,
    ) -> None:
        self._plex_api, self._store, self._servers_provider, self._roots_provider = (
            plex_api,
            store,
            servers_provider,
            roots_provider,
        )
        self._schedule_once, self._clock = schedule_once, clock
        self._debounce, self._max_debounce, self._verify_delay = (
            max(0.0, float(debounce_seconds)),
            max(float(debounce_seconds), float(max_debounce_seconds)),
            max(0.0, float(verify_delay_seconds)),
        )
        self._lock, self._enabled = threading.RLock(), True
        self._refreshes: dict[str, _PendingRefresh] = {}
        self._verifies: dict[tuple[str, str, str], _PendingVerify] = {}
        self._unmatched_dir: dict[str, str] = {}

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def configure(self, *, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            if not self._enabled:
                self._refreshes.clear()
                self._verifies.clear()

    def get_status(self) -> TransferRefreshStatus:
        with self._lock:
            cnt = len(self._refreshes) + len(self._verifies)
        return TransferRefreshStatus(
            enabled=self.enabled, pending_count=cnt, attention_items=self._store.list_attention(prefix="refresh_")
        )

    def enqueue_target(self, target: Optional[ParsedTransferTarget]) -> bool:
        if not self.enabled or target is None:
            return False
        now = float(self._clock())
        with self._lock:
            if (ex := self._refreshes.get(target.mp_dir)) is None:
                self._refreshes[target.mp_dir] = _PendingRefresh(
                    target.mp_dir,
                    target.media_kind,
                    target.title,
                    set(target.mp_files),
                    now,
                    now + self._debounce,
                    target.year,
                    target.tmdb_id,
                )
            else:
                ex.mp_files.update(target.mp_files)
                ex.media_kind, ex.tmdb_id = ex.media_kind or target.media_kind, ex.tmdb_id or target.tmdb_id
                ex.ready_at = min(ex.first_at + self._max_debounce, now + self._debounce)
            delay = min(max(0.0, v.ready_at - now) for v in self._refreshes.values())
        self._schedule_once(JOB_ID_REFRESH_DUE, self.process_due_refreshes, "整理后刷新 Plex", delay)
        return True

    def retry_attention(self, item_id: str) -> bool:
        if (
            not self.enabled
            or (att := self._store.get_attention(item_id)) is None
            or not (loc := normalize_posix_path(att.location or ""))
            or loc == "/"
        ):
            return False
        now = float(self._clock())
        with self._lock:
            mp_dir = self._unmatched_dir.get(loc, loc) if item_id.startswith("refresh_unmatched:") else loc
            self._refreshes[mp_dir] = _PendingRefresh(mp_dir, None, att.title, set(), now, now, att.year)
        self._schedule_once(JOB_ID_REFRESH_DUE, self.process_due_refreshes, "重新刷新 Plex", 0.0)
        return True

    def _resolve_targets(
        self, entry: _PendingRefresh, srv: PlexServerStatus, ep: PlexServerEndpoint, roots: Sequence[str]
    ) -> list[tuple[PlexLibraryInfo, str]]:
        cands = [
            l
            for l in srv.libraries
            if l.type in SUPPORTED_SECTION_TYPES
            and (entry.media_kind is None or l.type == entry.media_kind)
            and l.locations
        ]
        if direct := [
            (l, entry.mp_dir) for l in cands if any(is_relative_to(entry.mp_dir, loc) for loc in l.locations)
        ]:
            return direct
        mp_root = max(
            (r for r in roots if is_relative_to(entry.mp_dir, r)),
            key=lambda r: len(path_parts(r)),
            default=parent_dir(entry.mp_dir),
        )
        rt_tail = fold_parts(path_parts(mp_root))[-1:] if mp_root else ()
        scored = []
        for lib in cands:
            try:
                recent, _ = self._plex_api.fetch_section_recent_parts(ep, lib.id, lib.type, limit=RECENT_PAGE_LIMIT)
            except PlexClientError:
                recent = []
            for loc in lib.locations:
                sc = int(bool(rt_tail) and fold_parts(path_parts(loc))[-1:] == rt_tail) + int(
                    any(not p.is_strm and is_relative_to(p.part_file, loc, strict=True) for p in recent)
                )
                if sc > 0 and mp_root:
                    rel = PurePosixPath(entry.mp_dir).relative_to(PurePosixPath(mp_root)).as_posix()
                    scored.append((sc, lib, normalize_posix_path(loc if rel in {"", "."} else f"{loc}/{rel}")))
        if not scored:
            return []
        top = max(x[0] for x in scored)
        winners = [(l, pd) for sc, l, pd in scored if sc == top]
        return winners if len({pd for _, pd in winners}) == 1 else []

    def process_due_refreshes(self) -> None:
        if not self.enabled:
            return
        now = float(self._clock())
        with self._lock:
            due = [self._refreshes.pop(k) for k, v in list(self._refreshes.items()) if v.ready_at <= now]
            nxt = min((max(0.0, v.ready_at - now) for v in self._refreshes.values()), default=None)
        if nxt is not None:
            self._schedule_once(JOB_ID_REFRESH_DUE, self.process_due_refreshes, "整理后刷新 Plex", nxt)
        if not due:
            return
        servers, endpoints = self._servers_provider()
        roots = self._roots_provider()
        synced = [
            s
            for s in servers
            if s.libraries_synced_at is not None and s.libraries_error is None and s.name in endpoints
        ]
        sched_verify = False
        for entry in due:
            t_root = max(
                (r for r in roots if is_relative_to(entry.mp_dir, r)),
                key=lambda r: len(path_parts(r)),
                default=parent_dir(entry.mp_dir) or entry.mp_dir,
            )
            targets = [
                (s, l, pd) for s in synced for l, pd in self._resolve_targets(entry, s, endpoints[s.name], roots)
            ]
            if not targets:
                if not self._store.is_root_ignored(t_root):
                    self._unmatched_dir[t_root] = entry.mp_dir
                    self._store.add_attention(
                        AttentionItem(
                            item_id=f"refresh_unmatched:{t_root}",
                            title=PurePosixPath(t_root).name or t_root,
                            reason=f"目标目录「{t_root}」未对应任何 Plex 媒体库，未触发整库扫描，若非 Plex 使用可直接忽略",
                            location=t_root,
                            retryable=True,
                            created_at=now,
                        )
                    )
                continue
            self._store.clear_ignored_root(t_root)
            self._store.clear_attention(f"refresh_unmatched:{t_root}")
            for srv, lib, pdir in targets:
                att_id = f"refresh_scan_failed:{srv.name}:{entry.mp_dir}"
                try:
                    self._plex_api.refresh_section_path(endpoints[srv.name], lib.id, pdir)
                except PlexClientError as exc:
                    self._store.add_attention(
                        AttentionItem(
                            item_id=att_id,
                            title=entry.title,
                            year=entry.year,
                            reason=f"通知 Plex「{srv.name}」局部扫描失败（{exc}）",
                            location=entry.mp_dir,
                            retryable=True,
                            created_at=now,
                        )
                    )
                    continue
                self._store.clear_attention(att_id)
                pairs = {
                    f: normalize_posix_path(
                        f"{pdir}/{PurePosixPath(f).relative_to(PurePosixPath(entry.mp_dir)).as_posix()}"
                    )
                    for f in sorted(entry.mp_files)
                    if is_relative_to(f, entry.mp_dir, strict=True)
                }
                vkey = (srv.name, lib.id, pdir)
                with self._lock:
                    if (ev := self._verifies.get(vkey)) is None:
                        self._verifies[vkey] = _PendingVerify(
                            srv.name,
                            lib.id,
                            lib.type,
                            entry.mp_dir,
                            pdir,
                            entry.title,
                            pairs,
                            now + self._verify_delay,
                            entry.year,
                            entry.tmdb_id,
                        )
                    else:
                        ev.file_pairs.update(pairs)
                        ev.check_at = now + self._verify_delay
                sched_verify = True
        if sched_verify:
            now_after = float(self._clock())
            with self._lock:
                nxt_v = min((max(0.0, v.check_at - now_after) for v in self._verifies.values()), default=None)
            if nxt_v is not None:
                self._schedule_once(JOB_ID_VERIFY_DUE, self.process_due_verifies, "核对 Plex 入库结果", nxt_v)

    def process_due_verifies(self) -> None:
        if not self.enabled:
            return
        now = float(self._clock())
        with self._lock:
            due = [self._verifies.pop(k) for k, v in list(self._verifies.items()) if v.check_at <= now]
            nxt = min((max(0.0, v.check_at - now) for v in self._verifies.values()), default=None)
        if not due:
            if nxt is not None:
                self._schedule_once(JOB_ID_VERIFY_DUE, self.process_due_verifies, "核对 Plex 入库结果", nxt)
            return
        servers, endpoints = self._servers_provider()
        srv_map = {s.name: s for s in servers}
        for item in due:
            if item.file_pairs:
                item.file_pairs = {mp: pf for mp, pf in item.file_pairs.items() if os.path.lexists(mp)}
                if not item.file_pairs:
                    self._store.clear_attention(f"refresh_missing:{item.server_name}:{item.mp_dir}")
                    continue
            ep, srv = endpoints.get(item.server_name), srv_map.get(item.server_name)
            if ep is None or srv is None:
                continue
            try:
                recent, _ = self._plex_api.fetch_section_recent_parts(
                    ep, item.section_id, item.section_type, limit=RECENT_PAGE_LIMIT
                )
            except PlexClientError as exc:
                self._store.add_attention(
                    AttentionItem(
                        item_id=f"refresh_missing:{item.server_name}:{item.mp_dir}",
                        title=item.title,
                        year=item.year,
                        reason=f"无法向 Plex「{item.server_name}」核对入库结果（{exc}）",
                        location=item.mp_dir,
                        retryable=True,
                        created_at=now,
                    )
                )
                continue
            if self._is_verified(item, recent):
                self._store.clear_attention(f"refresh_missing:{item.server_name}:{item.mp_dir}")
                continue
            try:
                if self._plex_api.is_server_scanning(ep):
                    item.check_at = now + self._verify_delay
                    with self._lock:
                        self._verifies[(item.server_name, item.section_id, item.plex_dir)] = item
                    continue
            except PlexClientError:
                pass
            point_parts: list[PlexPartInfo] = []
            try:
                found = self._plex_api.find_work_items(
                    ep,
                    srv,
                    media_type="show" if item.section_type == "show" else "movie",
                    title=item.title,
                    year=item.year,
                    media_source=MediaSource.TMDB.value if item.tmdb_id else None,
                    media_id=str(item.tmdb_id) if item.tmdb_id else None,
                    section_ids=[item.section_id],
                )
                point_parts = [pt for it in found for pt in it.parts]
            except PlexClientError:
                pass
            if self._is_verified(item, point_parts):
                self._store.clear_attention(f"refresh_missing:{item.server_name}:{item.mp_dir}")
            else:
                self._store.add_attention(
                    AttentionItem(
                        item_id=f"refresh_missing:{item.server_name}:{item.mp_dir}",
                        title=item.title,
                        year=item.year,
                        reason=f"已通知 Plex「{item.server_name}」局部扫描，但未在媒体库看到新片入库，请核对「{item.mp_dir}」",
                        location=item.mp_dir,
                        retryable=True,
                        created_at=now,
                    )
                )
        now_after = float(self._clock())
        with self._lock:
            nxt_v = min((max(0.0, v.check_at - now_after) for v in self._verifies.values()), default=None)
        if nxt_v is not None:
            self._schedule_once(JOB_ID_VERIFY_DUE, self.process_due_verifies, "核对 Plex 入库结果", nxt_v)

    @staticmethod
    def _is_verified(item: _PendingVerify, parts: Sequence[PlexPartInfo]) -> bool:
        if item.file_pairs:
            seen = {fold_parts(path_parts(p.part_file)) for p in parts}
            return all(fold_parts(path_parts(pf)) in seen for pf in item.file_pairs.values())
        return any(is_relative_to(p.part_file, item.plex_dir) for p in parts)


class SubscribeBackfill:
    """将 Plex 已有剧集补进 MoviePilot 订阅（点查，无全库翻页）。"""

    def __init__(
        self,
        *,
        plex_api: PlexApi,
        store: StateStore,
        servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]],
        subscribe_chain_factory: Callable[[], Any] = SubscribeChain,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._plex_api = plex_api
        self._store = store
        self._servers_provider = servers_provider
        self._chain_factory = subscribe_chain_factory
        self._clock = clock
        self.enabled = True

    def configure(self, *, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def get_status(self) -> SubscribeBackfillStatus:
        return SubscribeBackfillStatus(enabled=self.enabled, recent_activities=self._store.list_subscribe_activities())

    def _apply_backfill(self, chain: Any, sub: Any, episodes: Sequence[int]) -> bool:
        nums = sorted({int(e) for e in episodes if isinstance(e, int) and not isinstance(e, bool) and e > 0})
        if not nums:
            return True
        try:
            res = chain.backfill_existing_episodes(sub, nums, priority=None, scene="cirvel")
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 补订阅「{sub.name}」失败：{exc}")
            return False
        if isinstance(res, Mapping) and (
            acc := sorted(
                {
                    int(e)
                    for e in (res.get("accepted") or ())
                    if isinstance(e, int) and not isinstance(e, bool) and e > 0
                }
            )
        ):
            now = float(self._clock())
            name, year = split_title_year(
                str(sub.name or "").strip() or f"订阅 #{sub.id}", parse_positive_int(sub.year)
            )
            lbl = format_season_label(sub.season)
            self._store.add_subscribe_activity(
                SubscribeBackfillActivity(
                    activity_id=f"sub:{sub.id}:{int(now * 1000)}",
                    subscribe_id=int(sub.id),
                    title=f"{name} · {lbl}" if lbl else name,
                    year=year,
                    poster=str(sub.poster or "").strip() or None,
                    season=sub.season,
                    episodes=acc,
                    summary=format_episode_ranges(acc),
                    completed_at=now,
                )
            )
        return True

    def handle_library_new(self, payload: Mapping[str, Any]) -> bool:
        if not self.enabled or not isinstance(payload, Mapping):
            return False
        extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
        meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
        if str(extra.get("kind") or meta.get("type") or "").strip().lower() in {"movie", "summary"}:
            return False
        season = parse_optional_int(extra.get("season"))
        raw_eps = extra.get("episodes")
        if season is None or not isinstance(raw_eps, Sequence) or isinstance(raw_eps, (str, bytes)):
            return False
        if not (eps := sorted({e for x in raw_eps if (e := parse_positive_int(x)) is not None})):
            return False
        tmdb_id, imdb_id, tvdb_id = parse_plex_guids(extra.get("guids"))
        title, year = str(meta.get("grandparentTitle") or "").strip(), parse_positive_int(meta.get("year"))
        chain = self._chain_factory()
        try:
            subs = list(chain.subscription_repository.list() or ())
        except Exception:  # noqa: BLE001
            return False
        hit = False
        for sub in subs:
            if sub.type != MediaType.TV.value or (int(sub.season) if sub.season is not None else 1) != int(season):
                continue
            src, mid = sub.media_source, str(sub.media_id or "").strip()
            matched = (
                (src == MediaSource.TMDB and tmdb_id and mid.isdigit() and tmdb_id == int(mid))
                or (src == MediaSource.IMDb and imdb_id and imdb_id.casefold() == mid.casefold())
                or (src == MediaSource.TVDB and tvdb_id and tvdb_id == mid)
                or (
                    bool(title)
                    and fold_name(str(sub.name or "").strip()) == fold_name(title)
                    and year
                    and parse_positive_int(sub.year) == year
                )
            )
            if matched:
                self._apply_backfill(chain, sub, eps)
                hit = True
        return hit

    def backfill_subscriptions(self, subscribe_ids: Optional[Sequence[int]] = None) -> bool:
        if not self.enabled:
            return False
        servers, endpoints = self._servers_provider()
        synced = [
            s
            for s in servers
            if s.libraries_synced_at is not None
            and s.libraries_error is None
            and s.name in endpoints
            and any(l.type == "show" for l in s.libraries)
        ]
        if not synced:
            return False
        chain = self._chain_factory()
        try:
            subs = (
                [chain.subscription_repository.get(sid) for sid in subscribe_ids]
                if subscribe_ids is not None
                else list(chain.subscription_repository.list() or ())
            )
        except Exception:  # noqa: BLE001
            return False
        all_ok = True
        for sub in (s for s in subs if s is not None and s.type == MediaType.TV.value):
            target_s = int(sub.season) if sub.season is not None else 1
            found_eps: set[int] = set()
            for srv in synced:
                try:
                    msrc = (
                        str(sub.media_source.value if hasattr(sub.media_source, "value") else (sub.media_source or ""))
                        or None
                    )
                    items = self._plex_api.find_work_items(
                        endpoints[srv.name],
                        srv,
                        media_type="show",
                        title=str(sub.name or "").strip() or None,
                        year=parse_positive_int(sub.year),
                        media_source=msrc,
                        media_id=str(sub.media_id or "").strip() or None,
                        season=target_s,
                    )
                    found_eps.update(
                        it.episode for it in items if it.season == target_s and it.episode and it.episode > 0
                    )
                except PlexClientError:
                    all_ok = False
            if found_eps and not self._apply_backfill(chain, sub, sorted(found_eps)):
                all_ok = False
        if subscribe_ids is None and all_ok:
            self._store.set_subscribe_backfill_done(True)
        return all_ok


def render_plexmatch(tmdb_id: int) -> str:
    return f"{PLEXMATCH_MARKER}\ntmdbid: {int(tmdb_id)}\n"


def classify_plexmatch_content(content: str) -> tuple[Literal["managed", "single_tmdb", "user_content"], Optional[int]]:
    lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
    if len(lines) == 1:
        m = _TMDB_LINE_RE.match(lines[0])
        return ("single_tmdb", int(m.group(1))) if (m and int(m.group(1)) > 0) else ("user_content", None)
    if len(lines) == 2 and PLEXMATCH_MARKER in lines:
        other = next((ln for ln in lines if ln != PLEXMATCH_MARKER), "")
        if (m := _TMDB_LINE_RE.match(other)) and int(m.group(1)) > 0:
            return "managed", int(m.group(1))
    return "user_content", None


def resolve_show_root(
    target_path: str,
    *,
    is_dir_target: bool = False,
    configured_local_roots: Sequence[str] = (),
    category: Optional[str] = None,
) -> Optional[str]:
    norm = normalize_posix_path(target_path)
    parent = norm if is_dir_target else parent_dir(norm)
    if not parent or parent == "/":
        return None
    cand = parent
    if SEASON_DIR_RE.match(PurePosixPath(parent).name) and (a := parent_dir(parent)) and a != "/":
        cand = a
    elif (
        (a := parent_dir(parent))
        and a != "/"
        and SEASON_DIR_RE.match(PurePosixPath(a).name)
        and (a2 := parent_dir(a))
        and a2 != "/"
    ):
        cand = a2
    try:
        if (
            cr := DirectoryHelper().get_media_cleanup_root(FileURI(storage="local", path=norm))
        ) is not None and is_relative_to(normalize_posix_path(str(cr)), cand):
            return None
    except Exception:  # noqa: BLE001
        pass
    if any((nr := normalize_posix_path(r)) and is_relative_to(nr, cand) for r in configured_local_roots):
        return None
    leaf = fold_name(PurePosixPath(cand).name.strip())
    if leaf in _TYPE_DIR_NAMES or (
        category and leaf in {fold_name(s.strip()) for s in str(category).replace("\\", "/").split("/") if s.strip()}
    ):
        return None
    return cand


class PlexMatch:
    """剧集根目录 .plexmatch 维护与窄列主键游标补全。"""

    def __init__(self, *, store: StateStore, clock: Callable[[], float] = time.time) -> None:
        self._store, self._clock, self.enabled, self._reported = store, clock, False, set()

    def configure(self, *, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def get_status(self) -> PlexMatchStatus:
        return PlexMatchStatus(enabled=self.enabled, attention_items=self._store.list_attention(prefix="plexmatch_"))

    def _report_err(self, root: str, exc: OSError) -> None:
        key = f"plexmatch_ro:{root}" if exc.errno == errno.EROFS else f"plexmatch_perm:{root}"
        if key not in self._reported:
            self._reported.add(key)
            name, year = split_title_year(PurePosixPath(root).name)
            self._store.add_attention(
                AttentionItem(
                    item_id=key,
                    title=f"{name}（.plexmatch）",
                    year=year,
                    reason="媒体库所在存储为只读，无法写入 .plexmatch"
                    if exc.errno == errno.EROFS
                    else "没有目录写入权限，无法写入 .plexmatch",
                    location=root,
                    retryable=False,
                    created_at=float(self._clock()),
                )
            )

    def ensure_plexmatch(
        self, show_root: str, tmdb_id: int
    ) -> Literal["written", "updated", "unchanged", "skipped_user_content", "skipped_missing_dir", "failed"]:
        norm = normalize_posix_path(show_root)
        if not norm or not os.path.isdir(norm):
            return "skipped_missing_dir"
        target, existed = f"{norm.rstrip('/')}/{PLEXMATCH_FILENAME}", False
        if os.path.lexists(target):
            if os.path.islink(target) or os.path.isdir(target):
                return "skipped_user_content"
            try:
                kind, cur_id = classify_plexmatch_content(open(target, "r", encoding="utf-8").read())
            except UnicodeDecodeError:
                return "skipped_user_content"
            except OSError as exc:
                self._report_err(norm, exc)
                return "failed"
            if kind == "user_content":
                return "skipped_user_content"
            if cur_id == int(tmdb_id):
                self._store.clear_attention(f"plexmatch_perm:{norm}", f"plexmatch_ro:{norm}")
                return "unchanged"
            existed = True
        tmp: Optional[str] = None
        try:
            fd, tmp = tempfile.mkstemp(prefix=".plexmatch.tmp.", dir=norm)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(render_plexmatch(int(tmdb_id)))
            os.chmod(tmp, 0o644)
            os.replace(tmp, target)
            tmp = None
        except OSError as exc:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            self._report_err(norm, exc)
            return "failed"
        self._store.clear_attention(f"plexmatch_perm:{norm}", f"plexmatch_ro:{norm}")
        return "updated" if existed else "written"

    def handle_transfer_target(
        self, target: Optional[ParsedTransferTarget], *, configured_local_roots: Sequence[str] = ()
    ) -> Optional[str]:
        if (
            not self.enabled
            or target is None
            or target.media_kind != "show"
            or target.tmdb_id is None
            or not os.path.lexists(target.target_path)
        ):
            return None
        root = resolve_show_root(
            target.target_path,
            is_dir_target=target.is_dir,
            configured_local_roots=configured_local_roots,
            category=target.category,
        )
        return self.ensure_plexmatch(root, target.tmdb_id) if root else None

    def backfill_from_transfer_history(self, *, configured_local_roots: Sequence[str] = ()) -> PlexMatchBackfillSummary:
        summary, latest, after_id = PlexMatchBackfillSummary(), {}, 0
        while rows := fetch_local_tv_tmdb_page(after_id=after_id, limit=500):
            for rec in rows:
                after_id = rec.id
                if (tid := parse_positive_int(rec.media_id)) is None or not (
                    dest := normalize_posix_path(str(rec.dest or ""))
                ):
                    continue
                summary.scanned_records += 1
                is_dir = (isinstance(rec.dest_fileitem, Mapping) and rec.dest_fileitem.get("type") == "dir") or str(
                    rec.dest or ""
                ).strip().endswith("/")
                latest[dest] = (tid, rec.category, is_dir)
        by_root: dict[str, set[int]] = {}
        for dest, (tid, cat, is_dir) in latest.items():
            if root := resolve_show_root(
                dest, is_dir_target=is_dir, configured_local_roots=configured_local_roots, category=cat
            ):
                by_root.setdefault(root, set()).add(tid)
        exts = host_video_extensions()
        for root, tids in by_root.items():
            summary.checked_dirs += 1
            if len(tids) > 1 or not os.path.isdir(root) or not dir_tree_has_media(root, exts, on_error=False):
                summary.skipped_missing_dir += 1
                continue
            out = self.ensure_plexmatch(root, next(iter(tids)))
            setattr(summary, out, getattr(summary, out) + 1)
        return summary

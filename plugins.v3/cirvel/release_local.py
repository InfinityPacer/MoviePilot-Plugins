"""
以媒体库为中心的「释放本地（只留 STRM）」。

- 单一媒体库候选流服务于预览与执行：
  同条目通过真实 PMS 的 duplicate=1（type=1 电影 / type=4 单集）筛选分页；
  分库读取同一服务器内 MoviePilot 已同步且在至少两个库共享外部编号的 MediaServerItem，
  归一化 item_id（兼容数字与 /library/metadata/<id>(/children)）并按编号点查，剧集仅查共同季集；
- 下载器与整理记录仅用于认领种子与源归属，整理记录清空后仍可凭本地硬链接 (dev, ino) 识别关联种子；
  已关联种子整组（含跨下载器辅种与整季包全部正片）满足保护标签、非下载中、做种天数与在播避让才释放；
  下载器离线绝不按无种处理；默认跳过无种/归属不明，开启 include_unseeded 时仅移除媒体库本地版本，
  绝不动无法确认的下载源与种子；
- 仅在同片同集单 Part 的可用 STRM 与本地单文件字节数严格相等时，通过 Plex 原生单版本接口
  （带 X-Cirvel-Skip-Hook: 1）删除本地 Media；停用删除权限（403）、目录只读（400）或删后未确认
  本地消失与 STRM 保留时绝不清源；确认后再复用 LocalCleanup 清理确定关联的下载与记录。
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.schemas.types import MediaSource
from app.sdk.logging import logger

from .cleanup import LocalCleanup, check_torrent_guard, is_non_main_feature
from .history import (
    MediaServerSyncRow,
    TransferRow,
    dedup_latest_by_dest,
    fetch_mediaserver_identities_by_keys,
    fetch_split_library_rows,
    fetch_transfers_by_guids,
    fetch_transfers_by_hash,
    fetch_transfers_by_identity,
    fetch_transfers_by_src,
)
from .notify import Notifier
from .plex_api import (
    PlexApi,
    PlexClientError,
    PlexMediaItemInfo,
    PlexPartInfo,
    PlexServerEndpoint,
    _source_to_guid,
    guids_compatible,
    normalize_plex_rating_key,
)
from .schemas import (
    AttentionItem,
    CleanupFileRecord,
    MediaTypeKind,
    PendingJob,
    PlexServerStatus,
    RecentCleanupActivity,
    ReleaseLocalStatus,
    ReleasePreviewData,
    ReleasePreviewGroup,
)
from .store import (
    DEFAULT_RELEASE_MIN_DAYS,
    StateStore,
    activity_summary,
    check_path_gone,
    extract_fileitem_meta,
    fold_name,
    host_video_extensions,
    is_local_storage,
    is_relative_to,
    is_video_path,
    normalize_posix_path,
    parse_optional_int,
    parse_plex_guids,
    parse_protected_tags,
    parse_transfer_date,
    path_parts,
    record_media_type,
    sizes_match,
    split_title_year,
)
from .torrents import (
    DownloaderClient,
    DownloaderQueryError,
    TorrentFileEntry,
    TorrentIndex,
    TorrentSnapshot,
    torrent_elapsed_seconds,
)

JOB_ID_RELEASE_MANUAL = "release_run_manual"
JOB_ID_RELEASE_429 = "release_retry_429"
JOB_ID_RELEASE_PREVIEW = "release_preview"
_MAX_GROUPS_PER_CYCLE = 50
_MAX_COOLDOWN_ENTRIES = 2048
_COOLDOWN_CHECK_FAILED_SECONDS = 3600.0
_COOLDOWN_TRANSIENT_SECONDS = 600.0
_PREVIEW_TTL_SECONDS = 300.0
_PREVIEW_ERROR_TTL_SECONDS = 30.0
_MULTI_EP_NAME_RE = re.compile(r"S\d{1,2}E\d{1,3}(?:[-~]E?\d{1,3}|E\d{1,3})", re.IGNORECASE)
_EP_NUM_RE = re.compile(r"\d+")
_RELEASE_CONFIG_ATTENTIONS = (
    "release_admin_required",
    "release_unsupported_server",
    "release_unclaimed",
    "release_secure_required",
)
def _canonical_source(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    val = str(raw.value if hasattr(raw, "value") else raw).strip().lower()
    if val in {"tmdb", MediaSource.TMDB.value}:
        return MediaSource.TMDB.value
    if val == MediaSource.IMDb.value:
        return MediaSource.IMDb.value
    if val in {MediaSource.TVDB.value, "thetvdb"}:
        return MediaSource.TVDB.value
    return val or None


def _identity_from_guids(guids: Sequence[str]) -> tuple[Optional[str], Optional[str]]:
    tmdb_id, imdb_id, tvdb_id = parse_plex_guids(guids)
    if tmdb_id is not None:
        return MediaSource.TMDB.value, str(tmdb_id)
    if imdb_id:
        return MediaSource.IMDb.value, imdb_id
    if tvdb_id:
        return MediaSource.TVDB.value, tvdb_id
    return None, None


def _parse_seasoninfo(raw: Any) -> dict[int, set[int]]:
    if not isinstance(raw, Mapping):
        return {}
    out: dict[int, set[int]] = {}
    for raw_s, raw_eps in raw.items():
        if (s_num := parse_optional_int(raw_s)) is None or s_num < 0:
            continue
        if not isinstance(raw_eps, Sequence) or isinstance(raw_eps, (str, bytes)):
            continue
        eps = {e for x in raw_eps if (e := parse_optional_int(x)) is not None and e >= 0}
        if eps:
            out[s_num] = eps
    return out


def _has_multi_episode_marker(filename: str, episodes_text: Optional[str]) -> bool:
    if episodes_text and len(_EP_NUM_RE.findall(str(episodes_text))) > 1:
        return True
    return bool(filename and _MULTI_EP_NAME_RE.search(filename))


def _estimate_physical_freed_bytes(
    local_items: Sequence[tuple[str, os.stat_result]],
    extra_delete_paths: Sequence[str] = (),
) -> int:
    """按 (st_dev, st_ino) 与 st_nlink 核算实际会腾出的物理字节数，不把未断完硬链接的文件大小当释放空间。"""
    inode_meta: dict[tuple[int, int], tuple[int, int]] = {}
    inode_paths: dict[tuple[int, int], set[str]] = {}
    for path, st in local_items:
        norm = normalize_posix_path(path)
        if not norm:
            continue
        key = (int(st.st_dev), int(st.st_ino))
        inode_meta[key] = (int(st.st_size), int(st.st_nlink))
        inode_paths.setdefault(key, set()).add(fold_name(norm))
    for raw in extra_delete_paths:
        norm = normalize_posix_path(raw)
        if not norm:
            continue
        try:
            st = os.lstat(norm)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        key = (int(st.st_dev), int(st.st_ino))
        inode_meta[key] = (int(st.st_size), int(st.st_nlink))
        inode_paths.setdefault(key, set()).add(fold_name(norm))
    return sum(sz for key, (sz, nlink) in inode_meta.items() if len(inode_paths.get(key, ())) >= max(1, nlink))


@dataclass(frozen=True, slots=True)
class _StrmTarget:
    strm_section_id: str
    strm_rating_key: str
    strm_part_id: int
    strm_path: str


@dataclass(slots=True)
class _MediaCandidate:
    server_name: str
    server_id: str
    section_id: str
    section_type: Literal["movie", "show"]
    rating_key: str
    media_id: int
    local_part_id: int
    local_plex_path: str
    local_plex_dir: str
    local_plex_size: Optional[int]
    title: str
    show_title: Optional[str]
    year: Optional[int]
    season: Optional[int]
    episode: Optional[int]
    guids: tuple[str, ...]
    show_guids: tuple[str, ...]
    grandparent_rating_key: Optional[str]
    media_source: Optional[str]
    media_id_str: Optional[str]
    strm_targets: list[_StrmTarget] = field(default_factory=list)
    local_mp_path: Optional[str] = None
    local_stat: Optional[os.stat_result] = None
    history_row: Optional[TransferRow] = None
    torrents: dict[tuple[str, str], TorrentSnapshot] = field(default_factory=dict)
    cov_fids: dict[tuple[str, str], set[int]] = field(default_factory=dict)
    source_specs: list[dict[str, Any]] = field(default_factory=list)
    source_paths: set[str] = field(default_factory=set)
    blocked_reason: Optional[str] = None
    fallback_transfer_ts: Optional[float] = None

    @property
    def media_type(self) -> MediaTypeKind:
        return "tv" if self.section_type == "show" else "movie"

    @property
    def work_title(self) -> str:
        raw = (self.show_title or self.title) if self.section_type == "show" else self.title
        cleaned, _ = split_title_year(raw, self.year)
        return cleaned or PurePosixPath(self.local_mp_path or self.local_plex_path).stem

    @property
    def display_title(self) -> str:
        base = self.work_title
        if self.section_type == "show" and self.season is not None and self.episode is not None:
            return f"{base} S{self.season:02d}E{self.episode:02d}"
        return base

    @property
    def unit_key(self) -> str:
        """仅依据 Plex 条目自身外部编号与季集（无编号时用本地路径）生成保留键，绝不依赖 MP 同步表或整理记录。"""
        src, mid = _identity_from_guids(self.guids)
        if src and mid:
            if self.section_type == "show":
                s_lbl = f"S{self.season:02d}" if self.season is not None else ""
                e_lbl = f"E{self.episode:02d}" if self.episode is not None else ""
                return f"tv:{src}:{mid}:{s_lbl}:{e_lbl}"
            return f"movie:{src}:{mid}"
        if self.local_mp_path:
            return f"file:{self.local_mp_path}"
        return f"plex:{self.server_id}:{self.section_id}:{self.rating_key}:{self.local_part_id}"


@dataclass(slots=True)
class _ReleaseGroup:
    gid: str
    server_name: str
    server_id: str
    candidates: list[_MediaCandidate]
    torrents: list[TorrentSnapshot]
    cov_fids: dict[tuple[str, str], set[int]]
    source_specs: list[dict[str, Any]]
    source_paths: set[str]
    latest_ts: float
    fallback_transfer_ts: float
    blocked_reason: Optional[str] = None

    @property
    def is_seeded(self) -> bool:
        return bool(self.torrents)

    @property
    def title(self) -> str:
        head = self.candidates[0]
        if head.section_type == "show" and len(self.candidates) > 1:
            return head.work_title
        if head.section_type == "show" and self.is_seeded:
            return head.work_title
        return head.display_title

    @property
    def year(self) -> Optional[int]:
        for c in self.candidates:
            if c.year is not None:
                return c.year
            if c.history_row and (yr := parse_optional_int(c.history_row.year)) is not None:
                return yr
        return None

    @property
    def poster(self) -> Optional[str]:
        for c in self.candidates:
            if c.history_row and (img := str(c.history_row.image or "").strip()):
                return img
        return None


@dataclass(frozen=True, slots=True)
class _PostDeleteInspection:
    verified: list[dict[str, Any]]
    present: list[dict[str, Any]]
    strm_missing: list[dict[str, Any]]
    transient_reason: Optional[str] = None


@dataclass(slots=True)
class _PreviewSnap:
    min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS
    include_unseeded: bool = False
    protected_tags: frozenset[str] = frozenset()
    state: Literal["idle", "building", "ready", "error"] = "idle"
    scanned: int = 0
    total: int = 0
    built_at: float = 0.0
    error_at: float = 0.0
    error_message: Optional[str] = None
    groups: list[ReleasePreviewGroup] = field(default_factory=list)
    seeding_groups: list[ReleasePreviewGroup] = field(default_factory=list)
    skipped_notes: list[str] = field(default_factory=list)


class ReleaseLocal:
    """以媒体库为中心的释放本地：同条目与分库统一候选流、下载归属认领、Plex 原生单版本删除与清源复用。"""

    def __init__(
        self,
        *,
        store: StateStore,
        plex_api: PlexApi,
        downloaders: DownloaderClient,
        cleanup: LocalCleanup,
        notifier: Notifier,
        servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]],
        media_roots_provider: Callable[[], tuple[str, ...]],
        download_roots_provider: Callable[[], tuple[str, ...]],
        exclude_words_provider: Callable[[], Sequence[str]],
        schedule_once: Callable[[str, Callable[[], Any], str, float], bool],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._plex_api = plex_api
        self._downloaders = downloaders
        self._cleanup = cleanup
        self._notifier = notifier
        self._servers_provider = servers_provider
        self._media_roots = media_roots_provider
        self._dl_roots = download_roots_provider
        self._ex_words = exclude_words_provider
        self._schedule_once = schedule_once
        self._clock = clock
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()
        self._cleanup_lock = threading.Lock()
        self.enabled = False
        self.min_seeding_days = DEFAULT_RELEASE_MIN_DAYS
        self.include_unseeded = False
        self._configured_once = False
        self._preview = _PreviewSnap()
        self._cooldown_until: dict[str, float] = {}
        self._resume_after_gid: Optional[str] = None

    def _invalidate_preview(self) -> None:
        with self._lock:
            self._preview = _PreviewSnap(
                min_seeding_days=self.min_seeding_days,
                include_unseeded=self.include_unseeded,
                protected_tags=self._cleanup.protected_tags_folded,
            )

    def _reset_runtime_progress(self) -> None:
        with self._lock:
            self._cooldown_until.clear()
            self._resume_after_gid = None

    def _set_cooldown(self, gid: str, until: float, now: float) -> None:
        with self._lock:
            if len(self._cooldown_until) >= _MAX_COOLDOWN_ENTRIES and gid not in self._cooldown_until:
                for k in [k for k, v in self._cooldown_until.items() if v <= now]:
                    self._cooldown_until.pop(k, None)
                if len(self._cooldown_until) >= _MAX_COOLDOWN_ENTRIES:
                    oldest = min(self._cooldown_until, key=self._cooldown_until.__getitem__)
                    self._cooldown_until.pop(oldest, None)
            self._cooldown_until[gid] = until

    def _is_cooled_down(self, gid: str, now: float) -> bool:
        with self._lock:
            exp = self._cooldown_until.get(gid)
            if exp is None:
                return False
            if exp <= now:
                self._cooldown_until.pop(gid, None)
                return False
            return True

    def configure(
        self,
        *,
        enabled: bool,
        min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS,
        include_unseeded: bool = False,
        release_flag: Optional[bool] = None,
    ) -> None:
        days = max(0, min(365, int(min_seeding_days)))
        inc = bool(include_unseeded)
        flag = bool(enabled) if release_flag is None else bool(release_flag)
        with self._lock:
            scope_changed = self._configured_once and (days != self.min_seeding_days or inc != self.include_unseeded)
            self._configured_once = True
            self.enabled = bool(enabled)
            self.min_seeding_days = days
            self.include_unseeded = inc
            if scope_changed:
                self._preview = _PreviewSnap(
                    min_seeding_days=days,
                    include_unseeded=inc,
                    protected_tags=self._cleanup.protected_tags_folded,
                )
                self._cooldown_until.clear()
                self._resume_after_gid = None

        def _sync(rl: dict[str, Any]) -> None:
            cmd = rl.get("confirmed_min_days")
            ciu = bool(rl.get("confirmed_include_unseeded", False))
            keep_ok = (
                flag
                and bool(rl.get("confirmed"))
                and isinstance(cmd, int)
                and days >= cmd
                and (ciu or not inc)
            )
            rl["confirmed"] = keep_ok
            rl["confirmed_min_days"] = cmd if keep_ok else None
            rl["confirmed_include_unseeded"] = inc if keep_ok else False

        self._store.update_release_state(_sync)
        if not flag:
            self._store.remove_job(JOB_ID_RELEASE_429)
            self._store.remove_job(JOB_ID_RELEASE_MANUAL)

    def get_status(self) -> ReleaseLocalStatus:
        rl = self._store.get_release_state()
        return ReleaseLocalStatus(
            enabled=self.enabled,
            confirmed=bool(rl.get("confirmed")),
            confirmed_min_days=rl.get("confirmed_min_days"),
            min_seeding_days=self.min_seeding_days,
            include_unseeded=self.include_unseeded,
            kept_local_count=len(rl.get("kept_unit_keys") or ()),
            active_jobs=self._store.list_jobs(kinds=frozenset({"release_run", "release_cleanup"})),
        )

    def attention_items(self) -> list[AttentionItem]:
        rl = self._store.get_release_state()
        if self.enabled and not rl.get("confirmed"):
            return [
                AttentionItem(
                    item_id="release_unconfirmed",
                    title="待确认释放清单",
                    category="release_unconfirmed",
                    reason="释放本地已开启但尚未确认释放清单，请先预览并确认后再自动执行",
                    retryable=False,
                    created_at=float(self._clock()),
                )
            ]
        return []

    def _active_cleanup_guards(self) -> tuple[set[str], set[str], set[str]]:
        """收集正处于 release_cleanup 的组、本地路径与种子哈希，避免窗口期重复处理。"""
        gids: set[str] = set()
        paths: set[str] = set()
        hashes: set[str] = set()
        for job in self._store.list_jobs(kinds=frozenset({"release_cleanup"})):
            p = job.payload
            if gid := str(p.get("group_id") or "").strip():
                gids.add(gid)
            for s in p.get("files") or ():
                if isinstance(s, Mapping) and (lp := normalize_posix_path(str(s.get("local_mp_path") or ""))):
                    paths.add(fold_name(lp))
            for dl_hash in p.get("torrent_refs") or ():
                if len(dl_hash) == 2 and (dh := str(dl_hash[1] or "").strip().lower()):
                    hashes.add(dh)
        return gids, paths, hashes

    def get_preview(
        self,
        *,
        min_seeding_days: Optional[int] = None,
        protected_tags: Optional[str | Sequence[str]] = None,
        include_unseeded: Optional[bool] = None,
        cursor: Optional[str] = None,
        limit: int = 100,
    ) -> ReleasePreviewData:
        days = max(0, min(365, int(self.min_seeding_days if min_seeding_days is None else min_seeding_days)))
        inc = self.include_unseeded if include_unseeded is None else bool(include_unseeded)
        prot = (
            self._cleanup.protected_tags_folded
            if protected_tags is None
            else frozenset(t.casefold() for t in parse_protected_tags(protected_tags))
        )
        lim = max(1, min(500, int(limit or 100)))
        now = float(self._clock())
        confirmed = bool(self._store.get_release_state().get("confirmed"))
        need_build = False
        with self._lock:
            s = self._preview
            same_key = s.min_seeding_days == days and s.include_unseeded == inc and s.protected_tags == prot
            if s.state == "error" and same_key and (now - s.error_at) < _PREVIEW_ERROR_TTL_SECONDS:
                raise ValueError(s.error_message or "生成释放本地预览失败，请稍后重试")
            if s.state == "ready" and same_key and (now - s.built_at) < _PREVIEW_TTL_SECONDS:
                off = int(cursor) if (cursor and cursor.isdigit()) else 0
                return ReleasePreviewData(
                    state="ready",
                    scanned=s.scanned,
                    total=s.total,
                    enabled=self.enabled,
                    confirmed=confirmed,
                    min_seeding_days=days,
                    include_unseeded=inc,
                    total_groups=len(s.groups),
                    total_estimated_freed_bytes=sum(g.estimated_freed_bytes for g in s.groups),
                    groups=s.groups[off : off + lim],
                    seeding_groups=list(s.seeding_groups),
                    next_cursor=str(off + lim) if (off + lim) < len(s.groups) else None,
                    skipped_notes=list(s.skipped_notes),
                )
            if s.state != "building" or not same_key:
                self._preview = _PreviewSnap(
                    min_seeding_days=days,
                    include_unseeded=inc,
                    protected_tags=prot,
                    state="building",
                    total=0,
                )
                need_build = True
            sc, tot = self._preview.scanned, self._preview.total
        if need_build:
            ok = self._schedule_once(
                JOB_ID_RELEASE_PREVIEW,
                lambda d=days, p=prot, u=inc: self.build_preview_snapshot(d, p, u),
                "构建释放本地预览",
                0.0,
            )
            if not ok:
                threading.Thread(
                    target=self.build_preview_snapshot,
                    args=(days, prot, inc),
                    name="cirvel-preview",
                    daemon=True,
                ).start()
        return ReleasePreviewData(
            state="building",
            scanned=sc,
            total=tot,
            enabled=self.enabled,
            confirmed=confirmed,
            min_seeding_days=days,
            include_unseeded=inc,
        )

    def build_preview_snapshot(
        self,
        min_seeding_days: int,
        protected_tags: Optional[frozenset[str]] = None,
        include_unseeded: Optional[bool] = None,
    ) -> None:
        prot = self._cleanup.protected_tags_folded if protected_tags is None else frozenset(protected_tags)
        inc = self.include_unseeded if include_unseeded is None else bool(include_unseeded)
        with self._lock:
            if self._preview.state != "building":
                self._preview = _PreviewSnap(
                    min_seeding_days=min_seeding_days,
                    include_unseeded=inc,
                    protected_tags=prot,
                    state="building",
                )
        try:
            now = float(self._clock())
            kept = set(self._store.get_release_state().get("kept_unit_keys") or ())
            servers, endpoints = self._servers_provider()
            notes: list[str] = [] if servers else ["尚未检测到可用的 Plex 服务器"]
            for srv in servers:
                if srv.error:
                    notes.append(f"Plex「{srv.name}」：{srv.error}")
                elif srv.libraries_error:
                    notes.append(f"Plex「{srv.name}」：{srv.libraries_error}")
            inv: Optional[TorrentIndex] = None
            try:
                inv = self._downloaders.inspect_all()
            except DownloaderQueryError as exc:
                notes.append(str(exc))
            if inv is not None and inv.unavailable_downloaders:
                off_names = "、".join(sorted(inv.unavailable_downloaders))
                notes.append(f"下载器（{off_names}）当前离线，涉及该目录或未确认种子的条目已暂缓")

            groups: list[_ReleaseGroup] = []
            if inv is not None:
                groups = self._collect_and_build_groups(
                    servers=servers,
                    endpoints=endpoints,
                    inventory=inv,
                    now=now,
                    kept=kept,
                    notes=notes,
                )
            tot = len(groups)
            with self._lock:
                if self._same_preview_target(min_seeding_days, inc, prot):
                    self._preview.total = tot

            ready: list[ReleasePreviewGroup] = []
            seeding: list[ReleasePreviewGroup] = []
            min_secs = float(min_seeding_days) * 86400.0
            scanned = 0
            for group in groups:
                scanned += 1
                if inv is not None:
                    status = self._eval_group(
                        group,
                        inventory=inv,
                        min_secs=min_secs,
                        now=now,
                        protected=prot,
                        include_unseeded=inc,
                        allow_unmatured=True,
                    )
                    if status in {"ready", "seeding"}:
                        ready_or_seed = self._to_preview_group(group, now=now)
                        (ready if status == "ready" else seeding).append(ready_or_seed)
                with self._lock:
                    if self._same_preview_target(min_seeding_days, inc, prot):
                        self._preview.scanned = scanned

            with self._lock:
                if self._same_preview_target(min_seeding_days, inc, prot):
                    self._preview = _PreviewSnap(
                        min_seeding_days=min_seeding_days,
                        include_unseeded=inc,
                        protected_tags=prot,
                        state="ready",
                        scanned=scanned,
                        total=tot,
                        built_at=float(self._clock()),
                        groups=ready,
                        seeding_groups=seeding,
                        skipped_notes=list(dict.fromkeys(notes)),
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 构建释放本地预览失败：{exc}")
            with self._lock:
                if self._same_preview_target(min_seeding_days, inc, prot):
                    self._preview = _PreviewSnap(
                        min_seeding_days=min_seeding_days,
                        include_unseeded=inc,
                        protected_tags=prot,
                        state="error",
                        error_at=float(self._clock()),
                        error_message=f"生成释放本地预览失败：{exc}",
                    )

    def _same_preview_target(self, days: int, inc: bool, prot: frozenset[str]) -> bool:
        return (
            self._preview.state == "building"
            and self._preview.min_seeding_days == days
            and self._preview.include_unseeded == inc
            and self._preview.protected_tags == prot
        )

    @staticmethod
    def _to_preview_group(group: _ReleaseGroup, *, now: float) -> ReleasePreviewGroup:
        head = group.candidates[0]
        local_items = [(c.local_mp_path, c.local_stat) for c in group.candidates if c.local_mp_path and c.local_stat]
        extra_paths = sorted(group.source_paths) if group.is_seeded else ()
        est_bytes = _estimate_physical_freed_bytes(local_items, extra_paths)
        seeding_days: Optional[float] = None
        if group.is_seeded:
            els = [
                e
                for t in group.torrents
                if (e := torrent_elapsed_seconds(t, now=now, fallback_transfer_ts=group.fallback_transfer_ts or None))
                is not None
            ]
            if els:
                seeding_days = round(min(els) / 86400.0, 2)
        elif group.fallback_transfer_ts > 0 and now >= group.fallback_transfer_ts:
            seeding_days = round((now - group.fallback_transfer_ts) / 86400.0, 2)
        unique_files = list(dict.fromkeys(c.local_mp_path for c in group.candidates if c.local_mp_path))
        unit_keys = list(dict.fromkeys(c.unit_key for c in group.candidates if c.unit_key))
        return ReleasePreviewGroup(
            group_id=group.gid,
            unit_keys=unit_keys,
            title=group.title,
            year=group.year,
            media_type=head.media_type,
            poster=group.poster,
            item_count=len(unique_files) or len(group.candidates),
            estimated_freed_bytes=est_bytes,
            seeding_days=seeding_days,
            torrent_names=[t.name or t.hash for t in group.torrents],
            files=unique_files,
        )

    def confirm_release(
        self,
        *,
        min_seeding_days: int,
        include_unseeded: bool,
        keep_local_unit_keys: Sequence[str] = (),
    ) -> ReleaseLocalStatus:
        if int(min_seeding_days) != self.min_seeding_days or bool(include_unseeded) != self.include_unseeded:
            raise ValueError("确认条件与已保存配置不一致，请先保存设置后再确认")
        keys = [k.strip() for k in keep_local_unit_keys if isinstance(k, str) and k.strip()]

        def _confirm(rl: dict[str, Any]) -> None:
            rl["confirmed"] = True
            rl["confirmed_min_days"] = int(min_seeding_days)
            rl["confirmed_include_unseeded"] = bool(include_unseeded)
            rl["kept_unit_keys"] = list(dict.fromkeys([*(rl.get("kept_unit_keys") or ()), *keys]))

        self._store.update_release_state(_confirm)
        self._invalidate_preview()
        self._reset_runtime_progress()
        self._store.put_job(
            PendingJob(
                job_id=JOB_ID_RELEASE_MANUAL,
                kind="release_run",
                title="执行已确认释放清单",
                created_at=float(self._clock()),
                payload={"trigger": "manual"},
            )
        )
        self._schedule_once(JOB_ID_RELEASE_MANUAL, lambda: self.run_cycle(trigger="manual"), "释放本地执行", 0.0)
        return self.get_status()

    def restore_kept(self, unit_keys: Optional[Sequence[str]] = None) -> tuple[int, ReleaseLocalStatus]:
        tgts = {k.strip() for k in (unit_keys or ()) if isinstance(k, str) and k.strip()}
        cnt = [0]

        def _mut(rl: dict[str, Any]) -> None:
            prev = list(rl.get("kept_unit_keys") or ())
            kept = [] if not tgts else [k for k in prev if k not in tgts]
            cnt[0] = len(prev) - len(kept)
            rl["kept_unit_keys"] = kept

        self._store.update_release_state(_mut)
        if cnt[0]:
            self._invalidate_preview()
            self._reset_runtime_progress()
        return cnt[0], self.get_status()

    def notify_library_new(self, _payload: Optional[dict[str, Any]] = None) -> None:
        """收到 library.new 时清空内存冷却表，让等待 STRM 的条目下轮即时复查。"""
        if not self.enabled:
            return
        with self._lock:
            self._cooldown_until.clear()

    def reset_cooldown(self) -> None:
        """用户手动重试权限或配置提示后立即解除内存冷却。"""
        with self._lock:
            self._cooldown_until.clear()

    def _collect_media_candidates(
        self,
        servers: Sequence[PlexServerStatus],
        endpoints: Mapping[str, PlexServerEndpoint],
        *,
        notes: list[str],
    ) -> list[_MediaCandidate]:
        """构造单一媒体库候选流：同条目 duplicate=1 (type 1/4) + 分库 MediaServerItem 共同编号点查。"""
        merged: dict[tuple[str, str, str, int, int], _MediaCandidate] = {}

        def _merge(
            srv: PlexServerStatus,
            item: PlexMediaItemInfo,
            lpart: PlexPartInfo,
            strms: Sequence[_StrmTarget],
            *,
            media_source: Optional[str] = None,
            media_id_str: Optional[str] = None,
        ) -> None:
            if (
                lpart.is_strm
                or lpart.part_id is None
                or lpart.media_id is None
                or lpart.media_part_count != 1
                or not strms
                or not srv.server_id
            ):
                return
            sec_type: Literal["movie", "show"] = "show" if item.section_type == "show" else "movie"
            key = (srv.server_id, item.section_id, item.rating_key, lpart.media_id, lpart.part_id)
            if (existing := merged.get(key)) is not None:
                known_ids = {s.strm_part_id for s in existing.strm_targets}
                for st in strms:
                    if st.strm_part_id not in known_ids:
                        existing.strm_targets.append(st)
                        known_ids.add(st.strm_part_id)
                if not existing.media_source and media_source:
                    existing.media_source = media_source
                if not existing.media_id_str and media_id_str:
                    existing.media_id_str = media_id_str
                if not existing.show_guids and item.show_guids:
                    existing.show_guids = item.show_guids
                return
            merged[key] = _MediaCandidate(
                server_name=srv.name,
                server_id=srv.server_id,
                section_id=item.section_id,
                section_type=sec_type,
                rating_key=item.rating_key,
                media_id=lpart.media_id,
                local_part_id=lpart.part_id,
                local_plex_path=lpart.part_file,
                local_plex_dir=lpart.plex_dir,
                local_plex_size=lpart.size,
                title=item.title,
                show_title=item.show_title,
                year=item.year,
                season=item.season,
                episode=item.episode,
                guids=item.guids,
                show_guids=item.show_guids,
                grandparent_rating_key=item.grandparent_rating_key,
                media_source=media_source,
                media_id_str=media_id_str,
                strm_targets=list(dict.fromkeys(strms)),
            )

        for srv in servers:
            if not srv.server_id or (ep := endpoints.get(srv.name)) is None:
                continue
            movie_sec_ids = {lib.id for lib in srv.libraries if lib.type == "movie"}
            show_sec_ids = {lib.id for lib in srv.libraries if lib.type == "show"}

            # 入口 A：同条目多版本（真实 PMS duplicate=1，type=1 电影 / type=4 单集）
            for mtype, allowed_secs in (("movie", movie_sec_ids), ("show", show_sec_ids)):
                if not allowed_secs:
                    continue
                try:
                    dup_items = self._plex_api.fetch_duplicate_items(
                        ep,
                        media_type=mtype,  # type: ignore[arg-type]
                    )
                except PlexClientError as exc:
                    notes.append(f"Plex「{srv.name}」读取多版本条目失败：{exc}")
                    continue
                gp_identities: dict[str, tuple[str, str]] = {}
                if mtype == "show":
                    gp_keys = [
                        it.grandparent_rating_key
                        for it in dup_items
                        if it.section_id in allowed_secs and it.grandparent_rating_key
                    ]
                    if gp_keys:
                        gp_identities = fetch_mediaserver_identities_by_keys(srv.name, gp_keys)
                for item in dup_items:
                    if item.section_id not in allowed_secs:
                        continue
                    local_parts = [
                        p
                        for p in item.parts
                        if not p.is_strm
                        and p.part_id is not None
                        and p.media_id is not None
                        and p.media_part_count == 1
                    ]
                    strms = [
                        _StrmTarget(item.section_id, item.rating_key, p.part_id, p.part_file)
                        for p in item.parts
                        if p.is_strm and p.part_id is not None and p.media_part_count == 1
                    ]
                    if not local_parts or not strms:
                        continue
                    gp_id = gp_identities.get(item.grandparent_rating_key) if item.grandparent_rating_key else None
                    for lp in local_parts:
                        _merge(
                            srv,
                            item,
                            lp,
                            strms,
                            media_source=gp_id[0] if gp_id else None,
                            media_id_str=gp_id[1] if gp_id else None,
                        )

            # 入口 B：分库候选（同一服务器 MP 已同步至少两个库且共享外部编号的 MediaServerItem）
            if len(movie_sec_ids) >= 2 or len(show_sec_ids) >= 2:
                self._collect_split_library_candidates(
                    srv=srv,
                    ep=ep,
                    movie_sec_ids=movie_sec_ids,
                    show_sec_ids=show_sec_ids,
                    merge_fn=_merge,
                    notes=notes,
                )

        return list(merged.values())

    def _collect_split_library_candidates(
        self,
        *,
        srv: PlexServerStatus,
        ep: PlexServerEndpoint,
        movie_sec_ids: set[str],
        show_sec_ids: set[str],
        merge_fn: Callable[..., None],
        notes: list[str],
    ) -> None:
        rows = fetch_split_library_rows(srv.name)
        if not rows:
            return
        movie_groups: dict[tuple[str, str], list[tuple[MediaServerSyncRow, str]]] = {}
        show_groups: dict[tuple[str, str], list[tuple[MediaServerSyncRow, str, dict[int, set[int]]]]] = {}

        for row in rows:
            mtype = record_media_type(row.item_type)
            rk = normalize_plex_rating_key(row.item_id)
            if not rk:
                continue
            gkey = (_canonical_source(row.media_source) or row.media_source.lower(), row.media_id.lower())
            if mtype == "movie" and len(movie_sec_ids) >= 2 and row.library in movie_sec_ids:
                movie_groups.setdefault(gkey, []).append((row, rk))
            elif (
                mtype == "tv"
                and len(show_sec_ids) >= 2
                and row.library in show_sec_ids
                and (sinfo := _parse_seasoninfo(row.seasoninfo))
            ):
                show_groups.setdefault(gkey, []).append((row, rk, sinfo))

        # 分库电影：按库批量点查
        valid_movie_groups = {
            k: entries for k, entries in movie_groups.items() if len({r.library for r, _ in entries}) >= 2
        }
        keys_by_sec: dict[str, list[str]] = {}
        for entries in valid_movie_groups.values():
            for row, rk in entries:
                keys_by_sec.setdefault(row.library, []).append(rk)
        fetched_movies: dict[tuple[str, str], PlexMediaItemInfo] = {}
        for sec_id, rks in keys_by_sec.items():
            try:
                by_rk = self._plex_api.fetch_items_by_keys(ep, sec_id, "movie", rks)
            except PlexClientError as exc:
                notes.append(f"Plex「{srv.name}」分库电影点查失败：{exc}")
                continue
            for rk, info in by_rk.items():
                fetched_movies[(sec_id, rk)] = info

        for entries in valid_movie_groups.values():
            msrc, mid = entries[0][0].media_source, entries[0][0].media_id
            exp_guid = _source_to_guid(msrc, mid)
            items = [
                info
                for row, rk in entries
                if (info := fetched_movies.get((row.library, rk))) is not None
                and (not exp_guid or guids_compatible(info.guids, (exp_guid,)))
            ]
            self._pair_items_across_libraries(srv, items, merge_fn, media_source=msrc, media_id_str=mid)

        # 分库剧集：仅查两库共同季集
        for entries in show_groups.values():
            if len({r.library for r, _, _ in entries}) < 2:
                continue
            msrc, mid = entries[0][0].media_source, entries[0][0].media_id
            exp_guid = _source_to_guid(msrc, mid)
            ep_libs: dict[tuple[int, int], set[str]] = {}
            for row, _rk, sinfo in entries:
                for s_num, eps in sinfo.items():
                    for e_num in eps:
                        ep_libs.setdefault((s_num, e_num), set()).add(row.library)
            common_by_season: dict[int, set[int]] = {}
            for (s_num, e_num), libs in ep_libs.items():
                if len(libs) >= 2:
                    common_by_season.setdefault(s_num, set()).add(e_num)
            for s_num, common_eps in sorted(common_by_season.items()):
                by_ep: dict[int, list[PlexMediaItemInfo]] = {}
                for row, rk, sinfo in entries:
                    if not (sinfo.get(s_num, set()) & common_eps):
                        continue
                    try:
                        ep_items = self._plex_api.fetch_show_episodes(
                            ep,
                            row.library,
                            rk,
                            season=s_num,
                            show_guids=(exp_guid,) if exp_guid else (),
                        )
                    except PlexClientError as exc:
                        notes.append(f"Plex「{srv.name}」分库剧集点查失败：{exc}")
                        continue
                    for ep_it in ep_items:
                        if ep_it.season == s_num and ep_it.episode in common_eps:
                            by_ep.setdefault(ep_it.episode, []).append(ep_it)
                for ep_items in by_ep.values():
                    self._pair_items_across_libraries(srv, ep_items, merge_fn, media_source=msrc, media_id_str=mid)

    @staticmethod
    def _pair_items_across_libraries(
        srv: PlexServerStatus,
        items: Sequence[PlexMediaItemInfo],
        merge_fn: Callable[..., None],
        *,
        media_source: str,
        media_id_str: str,
    ) -> None:
        local_pairs = [
            (it, p)
            for it in items
            for p in it.parts
            if not p.is_strm and p.part_id is not None and p.media_id is not None and p.media_part_count == 1
        ]
        strm_pairs = [
            (it, p)
            for it in items
            for p in it.parts
            if p.is_strm and p.part_id is not None and p.media_part_count == 1
        ]
        if not local_pairs or not strm_pairs:
            return
        for l_item, lp in local_pairs:
            same = [
                _StrmTarget(s_it.section_id, s_it.rating_key, sp.part_id, sp.part_file)
                for s_it, sp in strm_pairs
                if sp.part_id is not None
                and s_it.section_id == l_item.section_id
                and s_it.rating_key == l_item.rating_key
            ]
            other = [
                _StrmTarget(s_it.section_id, s_it.rating_key, sp.part_id, sp.part_file)
                for s_it, sp in strm_pairs
                if sp.part_id is not None
                and not (s_it.section_id == l_item.section_id and s_it.rating_key == l_item.rating_key)
            ]
            merge_fn(srv, l_item, lp, [*same, *other], media_source=media_source, media_id_str=media_id_str)

    @staticmethod
    def _stat_matching_file(path: str, expected_size: Optional[int]) -> Optional[os.stat_result]:
        norm = normalize_posix_path(path)
        if not norm:
            return None
        try:
            st = os.lstat(norm)
        except OSError:
            return None
        if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or not sizes_match(st.st_size, expected_size):
            return None
        return st

    def _lookup_work_history(
        self,
        cand: _MediaCandidate,
        cache: dict[tuple[Any, ...], list[TransferRow]],
    ) -> list[TransferRow]:
        """仅按索引列（media_source+media_id 或 title）查询作品本地整理记录，单轮复用缓存。"""
        src = _canonical_source(cand.media_source)
        mid = (cand.media_id_str or "").strip() or None
        if not (src and mid):
            # 剧集单集 Guid 是单集编号而非剧编号，只采用剧级 show_guids；电影直接使用条目 guids
            src, mid = _identity_from_guids(cand.show_guids if cand.section_type == "show" else cand.guids)
        if src and mid:
            ck: tuple[Any, ...] = ("id", src, mid)
            if ck not in cache:
                cache[ck] = fetch_transfers_by_identity(media_source=src, media_id=mid, dest_local_only=True)
            if cache[ck]:
                return cache[ck]
        title = cand.work_title
        yr = str(cand.year) if (cand.year is not None and cand.section_type == "movie") else None
        guids = cand.show_guids if cand.section_type == "show" else cand.guids
        ck = ("guid_title", cand.section_type, guids, title, yr or "")
        if ck not in cache:
            cache[ck] = fetch_transfers_by_guids(
                guids,
                title=title or None,
                year=yr,
                dest_local_only=True,
            )
        return cache[ck]

    def _resolve_local_file(
        self,
        cand: _MediaCandidate,
        srv: PlexServerStatus,
        media_roots: Sequence[str],
    ) -> tuple[Optional[str], Optional[os.stat_result]]:
        """把 Plex 媒体路径解析为 MoviePilot 本地可 lstat 的唯一文件；仅走同路径或已配本地根，绝不依赖整理记录。"""
        if (st := self._stat_matching_file(cand.local_plex_path, cand.local_plex_size)) is not None:
            return cand.local_plex_path, st

        lib = next((x for x in srv.libraries if x.id == cand.section_id), None)
        if lib is not None:
            matched_locs = [loc for loc in lib.locations if is_relative_to(cand.local_plex_path, loc, strict=True)]
            if matched_locs:
                base_loc = max(matched_locs, key=lambda loc: len(path_parts(loc)))
                rel = PurePosixPath(cand.local_plex_path).relative_to(PurePosixPath(base_loc)).as_posix()
                hits: dict[str, os.stat_result] = {}
                for raw_root in media_roots:
                    if not (root := normalize_posix_path(raw_root)):
                        continue
                    mp_path = normalize_posix_path(f"{root}/{rel}")
                    if (hst := self._stat_matching_file(mp_path, cand.local_plex_size)) is not None:
                        hits[mp_path] = hst
                if len(hits) == 1:
                    path, hst = next(iter(hits.items()))
                    return path, hst
        return None, None

    def _ensure_multi_ep_all_have_strm(
        self,
        cand: _MediaCandidate,
        ep: PlexServerEndpoint,
        candidate_rks: set[tuple[str, str, str]],
        season_cache: dict[tuple[str, str, str, int], list[PlexMediaItemInfo]],
    ) -> bool:
        """单文件多集（如 S01E01-E02）须确认同季引用该本地文件的全部集都有 STRM，防止误删共享本地文件。"""
        if cand.section_type != "show" or not cand.grandparent_rating_key or cand.season is None:
            return True
        fname = PurePosixPath(cand.local_mp_path or cand.local_plex_path).name
        eps_text = cand.history_row.episodes if cand.history_row else None
        if not _has_multi_episode_marker(fname, eps_text):
            return True
        ck = (cand.server_id, cand.section_id, cand.grandparent_rating_key, cand.season)
        if ck not in season_cache:
            try:
                season_cache[ck] = self._plex_api.fetch_show_episodes(
                    ep,
                    cand.section_id,
                    cand.grandparent_rating_key,
                    season=cand.season,
                )
            except PlexClientError:
                return False
        target_fold = fold_name(cand.local_plex_path)
        for ep_it in season_cache[ck]:
            if (
                any(not p.is_strm and fold_name(p.part_file) == target_fold for p in ep_it.parts)
                and (cand.server_id, ep_it.section_id, ep_it.rating_key) not in candidate_rks
            ):
                return False
        return True

    def _attribute_candidate(
        self,
        cand: _MediaCandidate,
        *,
        inventory: TorrentIndex,
        work_rows: Sequence[TransferRow],
        dl_roots: Sequence[str],
    ) -> None:
        """用整理记录与本地硬链接认领下载器种子归属，绝不凭标题或体积猜种，下载器离线绝不当无种。"""
        assert cand.local_mp_path is not None and cand.local_stat is not None
        local_mp = cand.local_mp_path
        lst = cand.local_stat
        dest_fold = fold_name(local_mp)
        matched_rows = [
            r
            for r in dedup_latest_by_dest(work_rows)
            if fold_name(normalize_posix_path(str(r.dest or ""))) == dest_fold
        ]
        rec = max(matched_rows, key=lambda r: r.id) if matched_rows else None
        cand.history_row = rec
        if rec is not None and (ts := parse_transfer_date(rec.date)) is not None:
            cand.fallback_transfer_ts = ts

        seen_src_specs: set[tuple[str, str, str]] = set()

        def _attach_source(
            *,
            src_path: str,
            rec_dl: Optional[str],
            rec_hash: Optional[str],
            exp_sz: int,
            sdev: Optional[int],
            sino: Optional[int],
            off_dls: Sequence[str],
        ) -> Literal["matched", "empty", "blocked"]:
            norm_sp = normalize_posix_path(src_path)
            if not norm_sp:
                return "empty"
            ov_pre, nv_pre = self._cleanup.offline_root_conflicts([norm_sp], off_dls)
            if ov_pre or nv_pre:
                cand.blocked_reason = "blocked_retry"
                return "blocked"
            try:
                mt, fids, _, vfiles, st_info, _, _ = self._cleanup.resolve_source_and_torrents(
                    inventory,
                    src_path=norm_sp,
                    rec_dl=rec_dl,
                    rec_hash=rec_hash,
                    src_exp_sz=exp_sz,
                    src_dev=sdev,
                    src_ino=sino,
                    roots=dl_roots,
                    dest_inode=(lst.st_dev, lst.st_ino),
                )
            except Exception:  # noqa: BLE001
                cand.blocked_reason = "blocked_retry"
                return "blocked"
            ov_post, nv_post = self._cleanup.offline_root_conflicts(list(vfiles), off_dls)
            if ov_post or nv_post:
                cand.blocked_reason = "blocked_retry"
                return "blocked"
            if not mt:
                return "empty"
            for k, mt_t in mt.items():
                cand.torrents[k] = mt_t
                cand.cov_fids.setdefault(k, set()).update(fids.get(k, ()))
            cand.source_paths.update(vfiles.keys())
            cand.source_paths.add(norm_sp)
            spec_key = (norm_sp, rec_dl or "", rec_hash or "")
            if spec_key not in seen_src_specs:
                seen_src_specs.add(spec_key)
                cand.source_specs.append(
                    {
                        "src_path": norm_sp,
                        "downloader": rec_dl,
                        "download_hash": rec_hash,
                        "src_size": (st_info[2] if st_info else exp_sz) or lst.st_size,
                        "local_size": lst.st_size,
                        "src_dev": st_info[0] if st_info else sdev,
                        "src_ino": st_info[1] if st_info else sino,
                    }
                )
            return "matched"

        # 路径 1：最新整理记录指向本地源
        if rec is not None and (gsrc := normalize_posix_path(str(rec.src or ""))) and is_local_storage(rec.src_storage):
            rec_dl = str(rec.downloader or "").strip() or None
            rec_hash = str(rec.download_hash or "").strip().lower() or None
            blk, off_dls = inventory.check_record_downloader(rec_dl, block_disabled=True)
            if blk:
                cand.blocked_reason = "blocked_retry"
                return
            ssz, sdev, sino = extract_fileitem_meta(rec.src_fileitem)
            res = _attach_source(
                src_path=gsrc,
                rec_dl=rec_dl,
                rec_hash=rec_hash,
                exp_sz=ssz or lst.st_size,
                sdev=sdev,
                sino=sino,
                off_dls=off_dls,
            )
            if res in {"matched", "blocked"}:
                return

        # 路径 2：无整理记录（或旧记录未命中种子）时，先查直接同路径做种（含 nlink==1），再按硬链接 (dev, ino) 认领
        off_dls = sorted(inventory.unavailable_downloaders)
        discovered: list[tuple[TorrentSnapshot, TorrentFileEntry]] = []
        seen_disc: set[tuple[str, str, str]] = set()
        local_norm = normalize_posix_path(local_mp)
        try:
            for t in inventory.candidates_for_paths([local_norm]):
                for f in inventory.get_files(t):
                    if f.wanted and f.mapped_path and normalize_posix_path(f.mapped_path) == local_norm:
                        dk = (t.downloader, t.hash, local_norm)
                        if dk not in seen_disc:
                            seen_disc.add(dk)
                            discovered.append((t, f))
            if lst.st_nlink > 1:
                for t, f in inventory.find_hardlink_matches(
                    file_size=lst.st_size,
                    file_dev=lst.st_dev,
                    file_ino=lst.st_ino,
                ):
                    norm_fp = normalize_posix_path(f.mapped_path)
                    dk = (t.downloader, t.hash, norm_fp)
                    if norm_fp and dk not in seen_disc:
                        seen_disc.add(dk)
                        discovered.append((t, f))
        except Exception:  # noqa: BLE001
            cand.blocked_reason = "blocked_retry"
            return

        for t, f in discovered:
            sp = normalize_posix_path(f.mapped_path)
            if not sp:
                continue
            res = _attach_source(
                src_path=sp,
                rec_dl=t.downloader,
                rec_hash=t.hash,
                exp_sz=lst.st_size,
                sdev=lst.st_dev,
                sino=lst.st_ino,
                off_dls=off_dls,
            )
            if res == "blocked":
                return
            if cand.history_row is None:
                src_rows = [
                    r
                    for r in fetch_transfers_by_src(sp)
                    if is_local_storage(r.dest_storage)
                    and fold_name(normalize_posix_path(str(r.dest or ""))) == dest_fold
                ]
                if src_rows:
                    cand.history_row = max(src_rows, key=lambda r: r.id)
                    if (ts := parse_transfer_date(cand.history_row.date)) is not None:
                        cand.fallback_transfer_ts = ts
        if cand.torrents:
            return

        # 路径 3：未命中在线种子时，只要存在离线下载器就不得当无种
        if inventory.unavailable_downloaders:
            cand.blocked_reason = "blocked_retry"

    def _collect_and_build_groups(
        self,
        *,
        servers: Sequence[PlexServerStatus],
        endpoints: Mapping[str, PlexServerEndpoint],
        inventory: TorrentIndex,
        now: float,
        kept: set[str],
        notes: list[str],
    ) -> list[_ReleaseGroup]:
        """收集统一媒体库候选流、解析本地路径、认领归属并按共享种子/本地文件合并分组。"""
        raw_candidates = self._collect_media_candidates(servers, endpoints, notes=notes)
        if not raw_candidates:
            return []
        srv_by_name = {s.name: s for s in servers}
        media_roots = self._media_roots()
        dl_roots = self._dl_roots()
        history_cache: dict[tuple[Any, ...], list[TransferRow]] = {}
        season_cache: dict[tuple[str, str, str, int], list[PlexMediaItemInfo]] = {}
        cand_rks = {(c.server_id, c.section_id, c.rating_key) for c in raw_candidates}
        cleanup_gids, cleanup_paths, cleanup_hashes = self._active_cleanup_guards()

        resolved: list[_MediaCandidate] = []
        for cand in raw_candidates:
            srv = srv_by_name.get(cand.server_name)
            ep = endpoints.get(cand.server_name)
            if srv is None or ep is None:
                continue
            mp_path, mp_stat = self._resolve_local_file(cand, srv, media_roots)
            if mp_path is None or mp_stat is None:
                notes.append(f"未能在 MoviePilot 本地目录定位「{cand.display_title}」，已跳过（未按无种处理）")
                continue
            if fold_name(mp_path) in cleanup_paths:
                continue
            cand.local_mp_path = mp_path
            cand.local_stat = mp_stat
            work_rows = self._lookup_work_history(cand, history_cache)
            self._attribute_candidate(cand, inventory=inventory, work_rows=work_rows, dl_roots=dl_roots)
            if not self._ensure_multi_ep_all_have_strm(cand, ep, cand_rks, season_cache):
                cand.blocked_reason = "no_strm"
            resolved.append(cand)

        if not resolved:
            return []

        # 并查集按共享 (downloader, hash) 与共享本地路径合并，确保整季包与单文件多集整组一致裁决
        parent = list(range(len(resolved)))

        def _find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def _union(a: int, b: int) -> None:
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[rb] = ra

        by_torrent: dict[tuple[str, str], int] = {}
        by_local_path: dict[str, int] = {}
        for idx, cand in enumerate(resolved):
            assert cand.local_mp_path is not None
            lp_key = fold_name(cand.local_mp_path)
            if lp_key in by_local_path:
                _union(idx, by_local_path[lp_key])
            else:
                by_local_path[lp_key] = idx
            for tkey in cand.torrents:
                if tkey in by_torrent:
                    _union(idx, by_torrent[tkey])
                else:
                    by_torrent[tkey] = idx

        buckets: dict[int, list[_MediaCandidate]] = {}
        for idx, cand in enumerate(resolved):
            buckets.setdefault(_find(idx), []).append(cand)

        groups: list[_ReleaseGroup] = []
        for members in buckets.values():
            members.sort(key=lambda c: (c.section_id, c.rating_key, c.media_id, c.local_part_id))
            if any(c.unit_key in kept for c in members):
                continue
            torrents: dict[tuple[str, str], TorrentSnapshot] = {}
            cov_fids: dict[tuple[str, str], set[int]] = {}
            source_specs: list[dict[str, Any]] = []
            seen_specs: set[tuple[str, str, str]] = set()
            source_paths: set[str] = set()
            blocked: Optional[str] = None
            for c in members:
                if c.blocked_reason is not None and blocked is None:
                    blocked = c.blocked_reason
                for k, t in c.torrents.items():
                    torrents[k] = t
                    cov_fids.setdefault(k, set()).update(c.cov_fids.get(k, ()))
                source_paths.update(c.source_paths)
                for sp in c.source_specs:
                    sk = (str(sp["src_path"]), str(sp.get("downloader") or ""), str(sp.get("download_hash") or ""))
                    if sk not in seen_specs:
                        seen_specs.add(sk)
                        source_specs.append(sp)
            if len({c.server_id for c in members}) != 1:
                blocked = "blocked_retry"
            tlist = [torrents[k] for k in sorted(torrents)]
            if any(t.hash in cleanup_hashes for t in tlist):
                continue
            if tlist:
                gid = (
                    "torrent:"
                    + hashlib.sha1("|".join(f"{t.downloader}:{t.hash}" for t in tlist).encode()).hexdigest()[:12]
                )
            else:
                sig = "|".join(
                    f"{c.server_id}:{c.section_id}:{c.rating_key}:{c.media_id}:{c.local_part_id}" for c in members
                )
                gid = "media:" + hashlib.sha1(sig.encode()).hexdigest()[:12]
            if gid in cleanup_gids:
                continue

            fallback_ts = max((c.fallback_transfer_ts or 0.0 for c in members), default=0.0)
            if tlist:
                t_ts: list[float] = []
                for mt_t in tlist:
                    if mt_t.completed_at and mt_t.completed_at > 0:
                        t_ts.append(float(mt_t.completed_at))
                    elif fallback_ts > 0:
                        t_ts.append(fallback_ts)
                    elif mt_t.seeding_seconds is not None and mt_t.seeding_seconds >= 0:
                        t_ts.append(max(0.0, now - float(mt_t.seeding_seconds)))
                    else:
                        t_ts.append(0.0)
                latest_ts = max(t_ts, default=fallback_ts)
            else:
                latest_ts = fallback_ts

            groups.append(
                _ReleaseGroup(
                    gid=gid,
                    server_name=members[0].server_name,
                    server_id=members[0].server_id,
                    candidates=members,
                    torrents=tlist,
                    cov_fids=cov_fids,
                    source_specs=source_specs,
                    source_paths=source_paths,
                    latest_ts=latest_ts,
                    fallback_transfer_ts=fallback_ts,
                    blocked_reason=blocked,
                )
            )

        groups.sort(key=lambda g: (g.latest_ts, g.gid))
        return groups

    def _eval_group(
        self,
        group: _ReleaseGroup,
        *,
        inventory: TorrentIndex,
        min_secs: float,
        now: float,
        protected: frozenset[str],
        include_unseeded: bool,
        allow_unmatured: bool = False,
    ) -> str:
        """预览与执行共享的资格判断：保护标签、做种天数、整季包完整性与无种开关。"""
        if group.blocked_reason is not None:
            return group.blocked_reason

        if not group.is_seeded:
            return "ready" if include_unseeded else "skip_unseeded"

        seeding_wait = False
        for t in group.torrents:
            try:
                check_torrent_guard(t, protected_tags_folded=protected)
            except Exception:  # noqa: BLE001
                return "blocked_retry"
            if t.is_downloading:
                return "blocked_retry"
            if min_secs > 0:
                el = torrent_elapsed_seconds(t, now=now, fallback_transfer_ts=group.fallback_transfer_ts or None)
                if el is None or el < min_secs:
                    seeding_wait = True
        if seeding_wait and not allow_unmatured:
            return "seeding"

        all_vexts = host_video_extensions()
        exw = tuple(self._ex_words())
        covered_paths = {normalize_posix_path(p) for p in group.source_paths}
        for t in group.torrents:
            try:
                tfs = inventory.get_files(t)
            except Exception:  # noqa: BLE001
                return "blocked_retry"
            rsz = max((f.size for f in tfs if f.wanted and is_video_path(f.raw_name, all_vexts)), default=0)
            mv = [
                f
                for f in tfs
                if f.wanted
                and is_video_path(f.raw_name, all_vexts)
                and not is_non_main_feature(f, torrent_name=t.name, ref_size=rsz, exclude_words=exw)
            ]
            cids = group.cov_fids.get((t.downloader, t.hash), set())
            if not mv or not all(
                (f.file_id in cids if f.file_id is not None else f.mapped_path in covered_paths) for f in mv
            ):
                return "no_strm"
        return "seeding" if seeding_wait else "ready"

    def _flush_cycle_summaries(
        self,
        summaries: Sequence[tuple[str, int, int, str, Optional[str]]],
    ) -> None:
        """每轮释放结束按服务器合并发送一条汇总通知，避免多组释放刷屏。"""
        if not summaries:
            return
        by_srv: dict[str, list[tuple[str, int, int, Optional[str]]]] = {}
        for title, file_count, freed_bytes, srv_name, poster in summaries:
            by_srv.setdefault(srv_name, []).append((title, file_count, freed_bytes, poster))
        for srv_name, items in by_srv.items():
            titles = list(dict.fromkeys(t for t, _, _, _ in items if t))
            total_files = sum(fc for _, fc, _, _ in items)
            total_freed = sum(fb for _, _, fb, _ in items)
            poster = next((p for _, _, _, p in items if p), None)
            self._notifier.send_release_summary(
                titles=titles,
                file_count=total_files,
                freed_bytes=total_freed,
                server_name=srv_name,
                poster=poster,
            )

    def run_cycle(self, *, trigger: Literal["scheduled", "manual"] = "scheduled") -> None:
        with self._run_lock:
            rl = self._store.get_release_state()
            if not self.enabled or not rl.get("confirmed"):
                return
            now = float(self._clock())
            pending_429 = self._store.get_job(JOB_ID_RELEASE_429)
            if trigger == "scheduled" and pending_429 is not None:
                if pending_429.retry_after > now:
                    return
                if pending_429.payload.get("trigger") == "manual":
                    trigger = "manual"
            self._store.remove_job(JOB_ID_RELEASE_MANUAL)
            self._store.remove_job(JOB_ID_RELEASE_429)
            servers, endpoints = self._servers_provider()
            if not servers:
                return
            try:
                inv = self._downloaders.inspect_all()
            except DownloaderQueryError:
                return

            min_secs = float(self.min_seeding_days) * 86400.0
            prot = self._cleanup.protected_tags_folded
            kept = set(rl.get("kept_unit_keys") or ())
            notes: list[str] = []

            groups = self._collect_and_build_groups(
                servers=servers,
                endpoints=endpoints,
                inventory=inv,
                now=now,
                kept=kept,
                notes=notes,
            )
            if not groups:
                with self._lock:
                    self._resume_after_gid = None
                return

            with self._lock:
                resume_gid = self._resume_after_gid
            if resume_gid:
                idx = next((i for i, g in enumerate(groups) if g.gid == resume_gid), None)
                if idx is not None:
                    groups = [*groups[idx + 1 :], *groups[: idx + 1]]

            checked_groups = 0
            last_completed_gid: Optional[str] = None
            stopped_servers: set[str] = set()
            cycle_summaries: list[tuple[str, int, int, str, Optional[str]]] = []

            try:
                for group in groups:
                    if group.server_id in stopped_servers or self._is_cooled_down(group.gid, now):
                        continue
                    status = self._eval_group(
                        group,
                        inventory=inv,
                        min_secs=min_secs,
                        now=now,
                        protected=prot,
                        include_unseeded=self.include_unseeded,
                    )
                    if status in {"seeding", "skip_unseeded"}:
                        continue
                    if status in {"no_strm", "blocked_retry"}:
                        self._set_cooldown(group.gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
                        checked_groups += 1
                        last_completed_gid = group.gid
                        if checked_groups >= _MAX_GROUPS_PER_CYCLE:
                            with self._lock:
                                self._resume_after_gid = last_completed_gid
                            return
                        continue

                    checked_groups += 1
                    action = self._verify_and_release_group(
                        group,
                        trigger=trigger,
                        endpoints=endpoints,
                        now=float(self._clock()),
                        summary_sink=cycle_summaries,
                    )
                    if action == "stop_all":
                        with self._lock:
                            self._resume_after_gid = last_completed_gid
                        return
                    if action == "stop_server":
                        stopped_servers.add(group.server_id)
                    last_completed_gid = group.gid
                    if checked_groups >= _MAX_GROUPS_PER_CYCLE:
                        with self._lock:
                            self._resume_after_gid = last_completed_gid
                        return

                with self._lock:
                    self._resume_after_gid = None
            finally:
                self._flush_cycle_summaries(cycle_summaries)

    def _check_live_pre_delete_guards(
        self,
        *,
        ep: PlexServerEndpoint,
        unit_keys: Sequence[str],
        rating_keys: Sequence[str],
        local_plex_paths: Sequence[str],
        is_seeded: bool,
        torrent_refs: Sequence[tuple[str, str]],
        fallback_transfer_ts: float,
    ) -> tuple[Literal["ok", "skip", "stop_server", "stop_all"], Optional[str]]:
        """实际调用 Plex 删除前的实时门禁：核对仍启用、仍确认、未保留、未在播及种子保护与做种条件。"""
        rl = self._store.get_release_state()
        if not self.enabled or not rl.get("confirmed"):
            return "stop_all", "释放本地已关闭或需要重新确认，已停止后续释放"
        live_kept = set(rl.get("kept_unit_keys") or ())
        if any(uk in live_kept for uk in unit_keys if uk):
            return "skip", "该条目已被标记保留本地，已跳过释放"
        if not is_seeded and not self.include_unseeded:
            return "skip", "无种释放开关已关闭，已跳过释放"

        try:
            p_keys, p_files = self._plex_api.fetch_active_sessions(ep)
        except PlexClientError as exc:
            return "stop_server", f"读取 Plex 播放状态失败：{exc}"
        if any(rk in p_keys for rk in rating_keys) or any(fp in p_files for fp in local_plex_paths):
            return "skip", "当前正在播放该本地版本，暂不释放"

        if is_seeded and torrent_refs:
            live_dls = frozenset(dl for dl, _ in torrent_refs if dl)
            try:
                live_inv = self._downloaders.inspect_all(only_downloaders=live_dls)
            except DownloaderQueryError as exc:
                return "skip", str(exc)
            if live_inv.unavailable_downloaders:
                off = "、".join(sorted(live_inv.unavailable_downloaders))
                return "skip", f"下载器（{off}）当前离线，暂不释放"
            live_prot = self._cleanup.protected_tags_folded
            live_min_secs = float(self.min_seeding_days) * 86400.0
            now = float(self._clock())
            for dl_name, thash in torrent_refs:
                live_t = live_inv.find_torrent(dl_name, thash)
                if live_t is None:
                    continue
                try:
                    check_torrent_guard(live_t, protected_tags_folded=live_prot)
                except Exception as exc:  # noqa: BLE001
                    return "skip", str(exc)
                if live_t.is_downloading:
                    return "skip", f"种子「{live_t.name or thash}」正在下载中，暂不释放"
                if live_min_secs > 0:
                    el = torrent_elapsed_seconds(
                        live_t,
                        now=now,
                        fallback_transfer_ts=fallback_transfer_ts or None,
                    )
                    if el is None or el < live_min_secs:
                        return "skip", f"种子「{live_t.name or thash}」尚未满足最少做种天数"
        return "ok", None

    def _execute_plex_delete_phase(
        self,
        *,
        ep: PlexServerEndpoint,
        gid: str,
        server_id: str,
        server_name: str,
        title: str,
        year: Optional[int],
        all_files: list[dict[str, Any]],
        pending_files: list[dict[str, Any]],
        already_deleted_count: int,
        is_seeded: bool,
        torrent_refs: Sequence[tuple[str, str]],
        fallback_transfer_ts: float,
        trigger: Literal["scheduled", "manual"],
        now: float,
        cleanup_job: Optional[PendingJob] = None,
        build_cleanup_job: Optional[Callable[[list[dict[str, Any]], int], PendingJob]] = None,
    ) -> tuple[Literal["verified", "continue", "stop_server", "stop_all"], Optional[PendingJob], int]:
        """首次释放与整季中断后手动重试共用的单一路径：等长核验 -> 实时门禁 -> 删前落盘 -> 去重 DELETE -> 删后复核。"""
        is_retry = cleanup_job is not None

        def _hold_retry_job(
            reason: str,
            *,
            location: Optional[str] = None,
            category: Literal["disk_offline", "manual_check"] = "disk_offline",
            manual_only: bool = True,
            retry_delay: float = 30.0,
        ) -> None:
            if cleanup_job is None:
                return
            updates: dict[str, Any] = {
                "manual_retry_only": manual_only,
                "category": category,
                "last_reason": reason,
            }
            if not manual_only:
                updates["retry_after"] = now + retry_delay
            if location:
                updates["location"] = location
            self._store.put_job(cleanup_job.model_copy(update=updates))

        # 阶段 1：逐文件确认本地在盘、STRM 可用且单文件字节数严格相等
        live_local_stats: list[tuple[str, os.stat_result]] = []
        for fspec in pending_files:
            lpath = str(fspec["local_mp_path"])
            live_st = self._stat_matching_file(lpath, parse_optional_int(fspec.get("local_size")))
            if live_st is None:
                if is_retry:
                    _hold_retry_job(
                        f"剩余本地文件「{fspec['title']}」状态已变化，已保留剩余文件、下载源和种子",
                        location=lpath,
                    )
                else:
                    self._set_cooldown(gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
                return "continue", cleanup_job, 0
            local_size = int(live_st.st_size)
            strm_cands: Sequence[Mapping[str, Any]] = fspec.get("strm_candidates") or (
                {
                    "strm_section_id": fspec["strm_section_id"],
                    "strm_rating_key": fspec["strm_rating_key"],
                    "strm_part_id": fspec["strm_part_id"],
                    "strm_path": fspec["strm_path"],
                },
            )
            chosen: Optional[Mapping[str, Any]] = None
            last_detail = ""
            for strm in strm_cands:
                res = self._plex_api.check_strm(
                    ep,
                    strm_part_id=int(strm["strm_part_id"]),
                    local_part_id=int(fspec["local_part_id"]),
                    trigger=trigger,
                )
                if res.http_status == 200:
                    self._store.clear_attention(*_RELEASE_CONFIG_ATTENTIONS)
                if res.status == "usable" and res.size is not None and int(res.size) == local_size:
                    chosen = strm
                    break
                if res.status in {"rate_limited", "host_paused", "queue_busy", "quiet_hours"}:
                    ra = max(1, int(res.retry_after or (15 if res.status == "queue_busy" else 600)))
                    if is_retry:
                        _hold_retry_job(
                            f"剩余版本「{fspec['title']}」STRM 核验暂受限（{res.message or res.status}），"
                            "已保留剩余文件、下载源和种子",
                            location=lpath,
                        )
                    else:
                        self._store.put_job(
                            PendingJob(
                                job_id=JOB_ID_RELEASE_429,
                                kind="release_run",
                                title="释放本地限流续跑",
                                created_at=now,
                                retry_after=now + ra,
                                payload={"trigger": trigger},
                            )
                        )
                        self._schedule_once(
                            JOB_ID_RELEASE_429,
                            lambda t=trigger: self.run_cycle(trigger=t),
                            "释放本地续跑",
                            float(ra),
                        )
                    return "stop_all", cleanup_job, 0
                if res.status in {"admin_required", "unsupported_server", "unclaimed", "secure_required"}:
                    cat = "admin_required" if res.status == "admin_required" else "manual_check"
                    self._store.add_attention(
                        AttentionItem(
                            item_id=f"release_{res.status}",
                            title="释放本地需要检查 Plex 配置",
                            category=cat,
                            reason=res.message,
                            retryable=True,
                            created_at=now,
                        )
                    )
                    if is_retry:
                        _hold_retry_job(
                            f"{res.message}，已保留剩余文件、下载源和种子",
                            location=lpath,
                            category="manual_check",
                        )
                    return "stop_all", cleanup_job, 0
                if res.status == "unsafe":
                    unsafe_msg = res.message or f"安全核验未通过（{res.reason}），已跳过释放"
                    self._store.add_attention(
                        AttentionItem(
                            item_id=f"release_unsafe:{gid}",
                            title=str(fspec["title"]),
                            year=year,
                            category="unsafe",
                            reason=unsafe_msg,
                            location=lpath,
                            retryable=False,
                            created_at=now,
                        )
                    )
                    if is_retry:
                        _hold_retry_job(
                            f"剩余版本「{fspec['title']}」{unsafe_msg}，已保留剩余文件、下载源和种子",
                            location=lpath,
                        )
                    else:
                        self._set_cooldown(gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
                    return "continue", cleanup_job, 0
                last_detail = res.message or res.reason or "大小不一致或不可用"
            if chosen is None:
                if is_retry:
                    _hold_retry_job(
                        f"剩余版本「{fspec['title']}」STRM 核验未通过（{last_detail}），已保留剩余文件、下载源和种子",
                        location=lpath,
                    )
                else:
                    self._set_cooldown(gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
                return "continue", cleanup_job, 0

            live_local_stats.append((lpath, live_st))
            fspec["local_size"] = local_size
            fspec["local_dev"] = int(live_st.st_dev)
            fspec["local_ino"] = int(live_st.st_ino)
            fspec["strm_section_id"] = str(chosen["strm_section_id"])
            fspec["strm_rating_key"] = str(chosen["strm_rating_key"])
            fspec["strm_part_id"] = int(chosen["strm_part_id"])
            fspec["strm_path"] = str(chosen["strm_path"])
            fspec.pop("strm_candidates", None)

        # 阶段 2：慢核验之后、实际删除前的实时门禁（仍启用、仍确认、未保留、未在播及种子保护与做种条件）
        unit_keys = list(dict.fromkeys(str(f["unit_key"]) for f in all_files if f.get("unit_key")))
        guard_state, guard_reason = self._check_live_pre_delete_guards(
            ep=ep,
            unit_keys=unit_keys,
            rating_keys=[str(f["rating_key"]) for f in pending_files],
            local_plex_paths=[str(f["local_plex_path"]) for f in pending_files],
            is_seeded=is_seeded,
            torrent_refs=torrent_refs,
            fallback_transfer_ts=fallback_transfer_ts,
        )
        if guard_state != "ok":
            if is_retry:
                _hold_retry_job(
                    f"{guard_reason}，已保留剩余文件、下载源和种子",
                    location=str(pending_files[0]["local_mp_path"]),
                )
            elif guard_state != "stop_all":
                self._set_cooldown(gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
            return ("continue" if guard_state == "skip" else guard_state), cleanup_job, 0

        # 阶段 3：首次执行且有确认关联种子时，删前将原任务事实写入 pending_jobs 防止删后断联
        media_freed = (
            int(cleanup_job.payload["media_freed_bytes"])
            if cleanup_job is not None
            else _estimate_physical_freed_bytes(live_local_stats)
        )
        if cleanup_job is None and build_cleanup_job is not None:
            cleanup_job = build_cleanup_job(all_files, media_freed)
            self._store.put_job(cleanup_job)

        # 阶段 4：对未删除目标去重调用 Plex 原生单版本 DELETE（带 X-Cirvel-Skip-Hook: 1）
        deleted_count = already_deleted_count
        total_targets = len(dict.fromkeys((str(f["rating_key"]), int(f["media_id"])) for f in all_files))
        interrupted: Optional[tuple[Literal["timeout", "forbidden", "readonly"], dict[str, Any], str]] = None
        seen_del_targets: set[tuple[str, int]] = set()
        for fspec in pending_files:
            dkey = (str(fspec["rating_key"]), int(fspec["media_id"]))
            if dkey in seen_del_targets:
                continue
            seen_del_targets.add(dkey)
            try:
                del_res = self._plex_api.delete_media_version(ep, dkey[0], dkey[1])
            except PlexClientError as exc:
                logger.warning(f"Cirvel 释放本地调用 Plex 删除结果未明（{fspec['title']}）：{exc}")
                interrupted = ("timeout", fspec, str(exc))
                break
            if del_res == "forbidden":
                self._store.add_attention(
                    AttentionItem(
                        item_id=f"release_delete_forbidden:{server_id}",
                        title="释放本地需要开启 Plex 删除权限",
                        category="manual_check",
                        reason=(
                            f"Plex「{server_name}」未开启「允许删除媒体」，暂未删除本地版本，"
                            "请在 Plex 设置中开启后重试"
                        ),
                        retryable=True,
                        created_at=now,
                    )
                )
                if deleted_count == 0:
                    if cleanup_job is not None:
                        self._store.remove_job(cleanup_job.job_id)
                    return "stop_server", None, 0
                interrupted = ("forbidden", fspec, f"Plex「{server_name}」未开启「允许删除媒体」")
                break
            if del_res == "bad_request":
                if deleted_count == 0:
                    if cleanup_job is not None:
                        self._store.remove_job(cleanup_job.job_id)
                    self._store.add_attention(
                        AttentionItem(
                            item_id=f"release_delete_readonly:{gid}",
                            title=str(fspec["title"]),
                            year=year,
                            category="disk_offline",
                            reason=f"Plex「{server_name}」无法删除本地文件，请检查本地媒体目录写权限",
                            location=str(fspec["local_mp_path"]),
                            size=int(fspec["local_size"]),
                            retryable=True,
                            created_at=now,
                        )
                    )
                    self._set_cooldown(gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
                    return "continue", None, 0
                interrupted = ("readonly", fspec, "本地媒体目录不可写")
                break
            deleted_count += 1

        if interrupted is not None:
            ikind, stop_spec, detail = interrupted
            stop_title, stop_loc = str(stop_spec["title"]), str(stop_spec["local_mp_path"])
            if ikind == "timeout":
                reason = (
                    f"已删除 {deleted_count}/{total_targets} 个本地版本，在「{stop_title}」请求超时或中断（{detail}），"
                    "已保留其余文件、下载源和种子，稍后自动复核"
                    if deleted_count > 0
                    else (
                        f"删除「{stop_title}」时连接超时或中断（{detail}），结果未明，"
                        "稍后自动复核，暂未清理下载源和种子"
                    )
                )
                if cleanup_job is not None:
                    _hold_retry_job(reason, location=stop_loc, manual_only=False, retry_delay=30.0)
                elif deleted_count > 0:
                    self._store.add_attention(
                        AttentionItem(
                            item_id=f"release_verify_failed:{gid}",
                            title=title,
                            year=year,
                            category="disk_offline",
                            reason=reason,
                            location=stop_loc,
                            retryable=False,
                            created_at=now,
                        )
                    )
                self._set_cooldown(gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
                return "continue", cleanup_job, 0

            partial_reason = (
                f"已删除 {deleted_count}/{total_targets} 个本地版本，在「{stop_title}」因{detail}中断，"
                "已保留剩余文件、下载源和种子，处理后请重试"
            )
            cat: Literal["manual_check", "disk_offline"] = "manual_check" if ikind == "forbidden" else "disk_offline"
            if cleanup_job is not None:
                _hold_retry_job(partial_reason, location=stop_loc, category=cat, manual_only=True)
            else:
                self._store.add_attention(
                    AttentionItem(
                        item_id=f"release_verify_failed:{gid}",
                        title=title,
                        year=year,
                        category=cat,
                        reason=partial_reason,
                        location=stop_loc,
                        retryable=False,
                        created_at=now,
                    )
                )
            self._set_cooldown(gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
            return ("stop_server" if ikind == "forbidden" else "continue"), cleanup_job, 0

        self._store.clear_attention(
            f"release_delete_forbidden:{server_id}",
            f"release_delete_readonly:{gid}",
            f"release_unsafe:{gid}",
            f"release_verify_failed:{gid}",
        )

        # 阶段 5：删后逐文件核对全组本地消失、Plex 摘除与 STRM 保留
        insp = self._inspect_post_delete_files(ep, all_files)
        if insp.transient_reason is not None:
            _hold_retry_job(insp.transient_reason, manual_only=False, retry_delay=30.0)
            self._set_cooldown(gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
            return "continue", cleanup_job, 0
        if insp.strm_missing:
            first_m = insp.strm_missing[0]
            if cleanup_job is not None:
                self._store.remove_job(cleanup_job.job_id)
            self._store.add_attention(
                AttentionItem(
                    item_id=f"release_verify_failed:{gid}",
                    title=title,
                    year=year,
                    category="disk_offline",
                    reason=f"未在 Plex 看到「{first_m['title']}」的 STRM，已保留源文件与种子",
                    location=str(first_m["local_mp_path"]),
                    size=int(first_m["local_size"]),
                    retryable=False,
                    created_at=now,
                )
            )
            self._set_cooldown(gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
            return "continue", None, 0
        if insp.present:
            first_p = insp.present[0]
            if insp.verified and cleanup_job is not None:
                _hold_retry_job(
                    f"已删除 {len(insp.verified)}/{len(all_files)} 个本地版本，"
                    f"「{first_p['title']}」等其余版本仍在，已保留剩余文件、下载源和种子，处理后请重试",
                    location=str(first_p["local_mp_path"]),
                    manual_only=True,
                )
            else:
                if cleanup_job is not None:
                    self._store.remove_job(cleanup_job.job_id)
                self._store.add_attention(
                    AttentionItem(
                        item_id=f"release_verify_failed:{gid}",
                        title=title,
                        year=year,
                        category="disk_offline",
                        reason=f"Plex 返回成功但「{first_p['title']}」本地版本仍在，未清理下载源与种子",
                        location=str(first_p["local_mp_path"]),
                        size=int(first_p["local_size"]),
                        retryable=False,
                        created_at=now,
                    )
                )
            self._set_cooldown(gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
            return "continue", cleanup_job, 0

        return "verified", cleanup_job, media_freed

    def _verify_and_release_group(
        self,
        group: _ReleaseGroup,
        *,
        trigger: Literal["scheduled", "manual"],
        endpoints: Mapping[str, PlexServerEndpoint],
        now: float,
        summary_sink: Optional[list[tuple[str, int, int, str, Optional[str]]]] = None,
    ) -> Literal["continue", "stop_server", "stop_all"]:
        if (ep := endpoints.get(group.server_name)) is None:
            self._set_cooldown(group.gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
            return "continue"

        all_files: list[dict[str, Any]] = []
        for cand in group.candidates:
            assert cand.local_mp_path is not None
            all_files.append(
                {
                    "title": cand.display_title,
                    "unit_key": cand.unit_key,
                    "local_mp_path": cand.local_mp_path,
                    "local_size": cand.local_plex_size,
                    "section_id": cand.section_id,
                    "section_type": cand.section_type,
                    "rating_key": cand.rating_key,
                    "media_id": cand.media_id,
                    "local_part_id": cand.local_part_id,
                    "local_plex_path": cand.local_plex_path,
                    "strm_candidates": [
                        {
                            "strm_section_id": s.strm_section_id,
                            "strm_rating_key": s.strm_rating_key,
                            "strm_part_id": s.strm_part_id,
                            "strm_path": s.strm_path,
                        }
                        for s in cand.strm_targets
                    ],
                    "history_id": cand.history_row.id if cand.history_row else None,
                    "download_hash": (
                        str(cand.history_row.download_hash or "").strip().lower() or None
                        if cand.history_row
                        else None
                    ),
                }
            )

        cleanup_job_id = f"release_cleanup_{group.gid}"
        torrent_refs = [(t.downloader, t.hash) for t in group.torrents]

        def _build_job(files: list[dict[str, Any]], media_freed: int) -> PendingJob:
            history_ids = list(dict.fromkeys(int(f["history_id"]) for f in files if f.get("history_id") is not None))
            return PendingJob(
                job_id=cleanup_job_id,
                kind="release_cleanup",
                title=group.title,
                year=group.year,
                media_type=group.candidates[0].media_type,
                created_at=now,
                retry_after=now + 60.0,
                category="downloader_offline",
                payload={
                    "group_id": group.gid,
                    "server_id": group.server_id,
                    "server_name": group.server_name,
                    "poster": group.poster,
                    "files": files,
                    "source_specs": list(group.source_specs),
                    "history_ids": history_ids,
                    "torrent_refs": [list(ref) for ref in torrent_refs],
                    "fallback_transfer_ts": group.fallback_transfer_ts,
                    "media_freed_bytes": media_freed,
                    "plex_deleted": False,
                },
            )

        outcome, cleanup_job, media_freed = self._execute_plex_delete_phase(
            ep=ep,
            gid=group.gid,
            server_id=group.server_id,
            server_name=group.server_name,
            title=group.title,
            year=group.year,
            all_files=all_files,
            pending_files=all_files,
            already_deleted_count=0,
            is_seeded=group.is_seeded,
            torrent_refs=torrent_refs,
            fallback_transfer_ts=group.fallback_transfer_ts,
            trigger=trigger,
            now=now,
            build_cleanup_job=_build_job if group.is_seeded else None,
        )
        if outcome != "verified":
            return outcome

        if group.is_seeded and cleanup_job is not None:
            cleanup_job.payload["plex_deleted"] = True
            self._store.put_job(cleanup_job)
            self.process_cleanup_job(cleanup_job.job_id, summary_sink=summary_sink)
            return "continue"

        summary = self._record_release_activity(
            gid=group.gid,
            title=group.title,
            year=group.year,
            mtype=group.candidates[0].media_type,
            poster=group.poster,
            srv_name=group.server_name,
            verified_files=all_files,
            media_freed=media_freed,
            source_deleted=(),
            removed_torrents=(),
            removed_dirs=(),
            deleted_history_ids=(),
            kept_notes=["已通过 Plex 移除本地版本并保留 STRM（无关联种子，未改动下载源与种子）"],
            now=now,
        )
        if summary_sink is not None:
            summary_sink.append(summary)
        else:
            self._flush_cycle_summaries((summary,))
        return "continue"

    def _inspect_post_delete_files(
        self,
        ep: PlexServerEndpoint,
        verified_files: Sequence[Mapping[str, Any]],
    ) -> _PostDeleteInspection:
        """逐文件核对本地磁盘与 Plex 状态（复用 fetch_items_by_keys 批读），区分已删、仍在与 STRM 缺失。"""
        media_roots = self._media_roots()
        disk_states: list[str] = []
        keys_by_sec: dict[tuple[str, str], list[str]] = {}
        for fspec in verified_files:
            lpath = str(fspec["local_mp_path"])
            disk_state = check_path_gone(
                lpath,
                roots=media_roots,
                allow_empty_root=True,
                expected_dev=parse_optional_int(fspec.get("local_dev")),
            )
            if disk_state == "unreadable":
                return _PostDeleteInspection([], [], [], transient_reason="本地媒体目录暂时读不到，稍后自动复核")
            disk_states.append(disk_state)
            sec_type = "show" if str(fspec.get("section_type") or "") == "show" else "movie"
            keys_by_sec.setdefault((str(fspec["section_id"]), sec_type), []).append(str(fspec["rating_key"]))
            keys_by_sec.setdefault((str(fspec["strm_section_id"]), sec_type), []).append(str(fspec["strm_rating_key"]))

        items_by_sec: dict[tuple[str, str], dict[str, PlexMediaItemInfo]] = {}
        for (sec_id, sec_type), rks in keys_by_sec.items():
            try:
                items_by_sec[(sec_id, sec_type)] = self._plex_api.fetch_items_by_keys(ep, sec_id, sec_type, rks)
            except PlexClientError as exc:
                return _PostDeleteInspection([], [], [], transient_reason=f"核对 Plex 删除结果失败：{exc}")

        verified: list[dict[str, Any]] = []
        present: list[dict[str, Any]] = []
        strm_missing: list[dict[str, Any]] = []
        for fspec, disk_state in zip(verified_files, disk_states, strict=True):
            sec_type = "show" if str(fspec.get("section_type") or "") == "show" else "movie"
            local_rk = str(fspec["rating_key"])
            local_mid = int(fspec["media_id"])
            local_pid = int(fspec["local_part_id"])
            local_plex_path = str(fspec["local_plex_path"])
            local_item = items_by_sec.get((str(fspec["section_id"]), sec_type), {}).get(local_rk)
            in_plex = bool(
                local_item is not None
                and any(
                    (not pt.is_strm)
                    and (pt.media_id == local_mid or pt.part_id == local_pid or pt.part_file == local_plex_path)
                    for pt in local_item.parts
                )
            )
            if disk_state == "present" or in_plex:
                present.append(fspec)  # type: ignore[arg-type]
                continue

            strm_rk = str(fspec["strm_rating_key"])
            strm_pid = int(fspec["strm_part_id"])
            strm_path = str(fspec["strm_path"])
            strm_item = items_by_sec.get((str(fspec["strm_section_id"]), sec_type), {}).get(strm_rk)
            strm_ok = bool(
                strm_item
                and any(pt.is_strm and (pt.part_id == strm_pid or pt.part_file == strm_path) for pt in strm_item.parts)
            )
            (verified if strm_ok else strm_missing).append(fspec)  # type: ignore[arg-type]
        return _PostDeleteInspection(verified=verified, present=present, strm_missing=strm_missing)

    @staticmethod
    def _collect_gone_companion_histories(verified_files: Sequence[Mapping[str, Any]]) -> list[int]:
        """收集同种子哈希下目标已不在磁盘的本地附属（如字幕）整理记录，随主记录一并清理。"""
        vexts = host_video_extensions() - {".strm"}
        hashes = list(
            dict.fromkeys(h for f in verified_files if (h := str(f.get("download_hash") or "").strip().lower()))
        )
        out: list[int] = []
        for dh in hashes:
            for row in fetch_transfers_by_hash(dh):
                if (
                    is_local_storage(row.dest_storage)
                    and not is_video_path(str(row.dest or ""), vexts)
                    and row.dest
                    and not os.path.lexists(str(row.dest))
                ):
                    out.append(row.id)
        return out

    def process_cleanup_job(
        self,
        job_id: str,
        *,
        allow_resume_plex_delete: bool = False,
        summary_sink: Optional[list[tuple[str, int, int, str, Optional[str]]]] = None,
    ) -> bool:
        """执行或恢复释放本地的下载源与种子清理（绝不拆种、绝不直接删盘，周期运行绝不自动补删）。"""
        with self._cleanup_lock:
            if (job := self._store.get_job(job_id)) is None or job.kind != "release_cleanup":
                return True
            p = job.payload
            verified_files: list[dict[str, Any]] = list(p["files"])
            source_specs = list(p["source_specs"])
            srv_name = str(p["server_name"])
            srv_id = str(p["server_id"])
            gid = str(p["group_id"])
            now = float(self._clock())

            if not p["plex_deleted"]:
                if (ep := self._servers_provider()[1].get(srv_name)) is None:
                    self._store.put_job(
                        job.model_copy(
                            update={
                                "retry_after": now + 60.0,
                                "category": "disk_offline",
                                "last_reason": f"Plex「{srv_name}」暂不可用，无法确认删后状态",
                            }
                        )
                    )
                    return False
                insp = self._inspect_post_delete_files(ep, verified_files)
                if insp.transient_reason is not None:
                    self._store.put_job(
                        job.model_copy(
                            update={
                                "retry_after": now + 60.0,
                                "category": "disk_offline",
                                "last_reason": insp.transient_reason,
                            }
                        )
                    )
                    return False
                if insp.strm_missing:
                    first_m = insp.strm_missing[0]
                    self._store.remove_job(job_id)
                    self._store.add_attention(
                        AttentionItem(
                            item_id=f"release_verify_failed:{gid}",
                            title=job.title,
                            year=job.year,
                            category="disk_offline",
                            reason=f"未在 Plex 看到「{first_m['title']}」的 STRM，已保留源文件与种子",
                            location=str(first_m["local_mp_path"]),
                            retryable=False,
                            created_at=now,
                        )
                    )
                    return True
                if insp.present and not insp.verified:
                    # 一个文件都未删成（例如超时前 Plex 未开始删除），安全取消原清源任务，不动源与种
                    self._store.remove_job(job_id)
                    return True
                if insp.present and insp.verified:
                    if not allow_resume_plex_delete:
                        first_p = insp.present[0]
                        self._store.put_job(
                            job.model_copy(
                                update={
                                    "manual_retry_only": True,
                                    "category": "disk_offline",
                                    "last_reason": (
                                        f"已删除 {len(insp.verified)}/{len(verified_files)} 个本地版本，"
                                        f"「{first_p['title']}」等其余版本仍在，已保留剩余文件、下载源和种子，处理后请重试"
                                    ),
                                    "location": str(first_p["local_mp_path"]),
                                }
                            )
                        )
                        return False
                    torrent_refs = [(str(r[0]), str(r[1])) for r in p["torrent_refs"]]
                    outcome, _, _ = self._execute_plex_delete_phase(
                        ep=ep,
                        gid=gid,
                        server_id=srv_id,
                        server_name=srv_name,
                        title=job.title,
                        year=job.year,
                        all_files=verified_files,
                        pending_files=insp.present,
                        already_deleted_count=len(insp.verified),
                        is_seeded=True,
                        torrent_refs=torrent_refs,
                        fallback_transfer_ts=float(p["fallback_transfer_ts"]),
                        trigger="manual",
                        now=now,
                        cleanup_job=job,
                    )
                    if outcome != "verified":
                        return False
                p["plex_deleted"] = True
                self._store.put_job(
                    job.model_copy(update={"payload": p, "manual_retry_only": False, "last_reason": None})
                )

            all_hids = list(
                dict.fromkeys(
                    [
                        *(int(h) for h in p["history_ids"]),
                        *self._collect_gone_companion_histories(verified_files),
                    ]
                )
            )
            cleanup_roots = tuple(dict.fromkeys((*self._dl_roots(), *self._media_roots())))
            try:
                sdel, rem_t, rdirs, dhids, extra_notes = self._cleanup.cleanup_release_sources(
                    job=job,
                    specs=source_specs,
                    histories_to_delete=all_hids,
                    roots=cleanup_roots,
                )
            except Exception as exc:  # noqa: BLE001
                cat = (
                    "downloader_offline"
                    if isinstance(exc, DownloaderQueryError)
                    else getattr(exc, "category", "disk_offline")
                )
                self._store.put_job(
                    job.model_copy(
                        update={
                            "retry_after": now + 600.0,
                            "last_reason": str(exc),
                            "category": cat,
                        }
                    )
                )
                return False

            self._store.remove_job(job_id)
            self._store.clear_attention(
                f"release_delete_forbidden:{srv_id}",
                f"release_delete_readonly:{gid}",
                f"release_unsafe:{gid}",
                f"release_verify_failed:{gid}",
            )
            summary = self._record_release_activity(
                gid=gid,
                title=job.title,
                year=job.year,
                mtype=job.media_type,
                poster=p.get("poster"),
                srv_name=srv_name,
                verified_files=verified_files,
                media_freed=int(p["media_freed_bytes"]),
                source_deleted=sdel,
                removed_torrents=rem_t,
                removed_dirs=rdirs,
                deleted_history_ids=dhids,
                kept_notes=["已通过 Plex 移除本地版本并保留 STRM", *extra_notes],
                now=now,
            )
            if summary_sink is not None:
                summary_sink.append(summary)
            else:
                self._flush_cycle_summaries((summary,))
            return True

    def _record_release_activity(
        self,
        *,
        gid: str,
        title: str,
        year: Optional[int],
        mtype: Optional[MediaTypeKind],
        poster: Optional[str],
        srv_name: str,
        verified_files: Sequence[Mapping[str, Any]],
        media_freed: int,
        source_deleted: Sequence[CleanupFileRecord],
        removed_torrents: Sequence[Any],
        removed_dirs: Sequence[str],
        deleted_history_ids: Sequence[int],
        kept_notes: Sequence[str],
        now: float,
    ) -> tuple[str, int, int, str, Optional[str]]:
        unique_media: list[Mapping[str, Any]] = []
        seen_paths: set[str] = set()
        for f in verified_files:
            lp = str(f["local_mp_path"])
            if (fk := fold_name(lp)) not in seen_paths:
                seen_paths.add(fk)
                unique_media.append(f)
        src_freed = sum(f.freed_size for f in source_deleted)
        total_freed = max(0, media_freed) + src_freed
        file_count = len(unique_media) or 1
        del_recs = [
            CleanupFileRecord(
                name=PurePosixPath(str(s["local_mp_path"])).name,
                path=str(s["local_mp_path"]),
                storage="local",
                size=int(s.get("local_size") or 0),
                freed_size=media_freed if i == 0 else 0,
            )
            for i, s in enumerate(unique_media)
        ] + list(source_deleted)
        act = RecentCleanupActivity(
            activity_id=f"req:release:{gid}",
            kind="release_local",
            title=title,
            year=year,
            media_type=mtype,
            poster=poster,
            item_count=file_count,
            counted_item_keys=[f"rel:{gid}:{i}" for i in range(file_count)],
            summary="",
            deleted_files=del_recs,
            removed_torrents=list(removed_torrents),
            kept_notes=list(kept_notes),
            removed_dirs=list(removed_dirs),
            deleted_history_count=len(deleted_history_ids),
            deleted_history_ids=list(deleted_history_ids),
            freed_bytes=total_freed,
            completed_at=now,
        )
        self._store.add_recent(act.model_copy(update={"summary": activity_summary(act)}))
        return title, file_count, total_freed, srv_name, poster

    def process_due_jobs(self) -> None:
        now = float(self._clock())
        for j in self._store.list_jobs(kinds=frozenset({"release_cleanup"})):
            if not j.manual_retry_only and j.retry_after <= now:
                self.process_cleanup_job(j.job_id)
        for j in self._store.list_jobs(kinds=frozenset({"release_run"})):
            if not j.manual_retry_only and j.retry_after <= now:
                self.run_cycle(trigger="manual" if j.payload.get("trigger") == "manual" else "scheduled")

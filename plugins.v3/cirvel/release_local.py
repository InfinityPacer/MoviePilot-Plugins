"""
以媒体库为中心的「释放本地（只留 STRM）」。

- 单一媒体库候选流服务于预览与执行：
  同条目通过 Cirvel 只读游标接口 GET /cirvel/api/v1/strm/duplicates（media_type=movie|show）拉取；
  分库读取同一服务器内 MoviePilot 已同步且在至少两个库共享外部编号的 MediaServerItem，
  归一化 item_id（兼容数字与 /library/metadata/<id>(/children)）并按编号点查，剧集仅查共同季集；
- 下载器与整理记录仅用于认领种子与源归属，整理记录清空后仍可凭本地硬链接 (dev, ino) 识别关联种子；
  已关联种子整组（含跨下载器辅种与整季包全部正片）满足保护标签、非下载中与做种天数才释放；
  任意已启用下载器离线时跳过本轮释放，绝不按无种处理；默认跳过无种/归属不明，开启 include_unseeded 时
  仅移除媒体库本地版本，绝不动无法确认的下载源与种子；
- 仅在同片同集单 Part 的可用 STRM 与本地单文件字节数严格相等时，通过 Plex 原生单版本接口
  （带 X-Cirvel-Skip-Hook: 1）删除本地 Media；停用删除权限（403）、目录只读（400）或本地复核未确认
  文件已消失时绝不清源；确认后再复用 LocalCleanup 清理确定关联的下载与记录。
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

from .cleanup import LocalCleanup
from .history import (
    TransferRow,
    dedup_latest_by_dest,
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
    PlexShowInfo,
    _source_to_guid,
    guids_compatible,
    guids_share_external_id,
    normalize_plex_rating_key,
)
from .release_filters import (
    apply_plex_skip_filters,
    candidate_match_keys,
    fallback_kept_item,
    fetch_available_collections,
    search_plex_local_works,
    verify_files_not_skipped_live,
)
from .schemas import (
    AttentionItem,
    CleanupFileRecord,
    MediaTypeKind,
    PendingJob,
    PlexServerStatus,
    RecentCleanupActivity,
    ReleaseKeptItem,
    ReleaseLocalStatus,
    ReleasePreviewData,
    ReleasePreviewGroup,
    ReleaseSearchItem,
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
    normalize_media_source,
    normalize_posix_path,
    normalize_skip_collections,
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
_COLLECTIONS_CACHE_TTL_SECONDS = 300.0
_COLLECTIONS_ERROR_TTL_SECONDS = 60.0
_MULTI_EP_NAME_RE = re.compile(r"S\d{1,2}E\d{1,3}(?:[-~]E?\d{1,3}|E\d{1,3})", re.IGNORECASE)
_EP_NUM_RE = re.compile(r"\d+")
_RELEASE_CONFIG_ATTENTIONS = (
    "release_admin_required",
    "release_unsupported_server",
    "release_unclaimed",
    "release_secure_required",
)


def _has_kept_metadata(item: ReleaseKeptItem) -> bool:
    return bool(item.title.strip() or item.year is not None or item.media_type or item.estimated_freed_bytes > 0)


def _upsert_kept_items(
    existing_raw: Sequence[Mapping[str, Any]],
    incoming: Sequence[ReleaseKeptItem],
) -> list[dict[str, Any]]:
    """按重叠 unit_keys 合并去重保留项，重复保留不产生副本并尽量保留完整元数据。"""
    items: list[dict[str, Any]] = []
    for raw in existing_raw:
        if not isinstance(raw, Mapping):
            continue
        keys = list(dict.fromkeys(k.strip() for k in (raw.get("unit_keys") or ()) if isinstance(k, str) and k.strip()))
        if not keys:
            continue
        try:
            items.append(ReleaseKeptItem.model_validate({**raw, "unit_keys": keys}).model_dump(mode="json"))
        except Exception:  # noqa: BLE001
            continue

    for inc in incoming:
        inc_keys = list(dict.fromkeys(k.strip() for k in inc.unit_keys if isinstance(k, str) and k.strip()))
        if not inc_keys:
            continue
        inc_set = set(inc_keys)
        overlapping = [it for it in items if inc_set.intersection(it["unit_keys"])]
        items = [it for it in items if not inc_set.intersection(it["unit_keys"])]
        merged_keys = list(dict.fromkeys([*(k for it in overlapping for k in it["unit_keys"]), *inc_keys]))
        first_old = overlapping[0] if overlapping else {}
        title = inc.title.strip() or str(first_old.get("title") or "").strip()
        year = inc.year if inc.year is not None else first_old.get("year")
        media_type = inc.media_type or first_old.get("media_type")
        est_bytes = (
            inc.estimated_freed_bytes
            if inc.estimated_freed_bytes > 0
            else max((int(it.get("estimated_freed_bytes") or 0) for it in overlapping), default=0)
        )
        if not overlapping:
            item_count = max(1, inc.item_count)
        elif len(merged_keys) > len(inc_keys):
            item_count = max(inc.item_count, len(merged_keys))
        else:
            old_cnt = max((int(it.get("item_count") or 1) for it in overlapping), default=1)
            item_count = max(1, inc.item_count if (inc.title.strip() or inc.item_count > 1) else old_cnt)
        merged = ReleaseKeptItem(
            title=title,
            year=year,
            media_type=media_type,
            item_count=item_count,
            estimated_freed_bytes=est_bytes,
            unit_keys=merged_keys,
        )
        items.append(merged.model_dump(mode="json"))
    return items


def _members_to_kept_item(
    members: Sequence[_MediaCandidate],
    kept: set[str],
    source_paths: set[str],
    has_torrents: bool,
) -> Optional[ReleaseKeptItem]:
    matched = [c for c in members if candidate_match_keys(c) & kept]
    if not matched:
        return None
    unit_keys = list(dict.fromkeys(k for c in matched for k in sorted(candidate_match_keys(c) & kept)))
    if not unit_keys:
        return None
    head = matched[0]
    is_work_level_show = head.section_type == "show" and any(
        (k.startswith("tv:") and len(k.split(":")) == 3) or k.startswith("plex:show:")
        for k in unit_keys
    )
    title = (
        head.work_title
        if (head.section_type == "show" and (is_work_level_show or len(matched) > 1 or has_torrents))
        else head.display_title
    )
    year: Optional[int] = None
    for c in matched:
        if c.year is not None:
            year = c.year
            break
        if c.history_row and (yr := parse_optional_int(c.history_row.year)) is not None:
            year = yr
            break
    local_items = [(c.local_mp_path, c.local_stat) for c in matched if c.local_mp_path and c.local_stat]
    extra_paths = sorted(source_paths) if (has_torrents and len(matched) == len(members)) else ()
    est_bytes = _estimate_physical_freed_bytes(local_items, extra_paths)
    unique_files = list(dict.fromkeys(c.local_mp_path for c in matched if c.local_mp_path))
    return ReleaseKeptItem(
        title=title,
        year=year,
        media_type=head.media_type,
        item_count=len(unique_files) or len(matched),
        estimated_freed_bytes=est_bytes,
        unit_keys=unit_keys,
    )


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
    skip_by_filter: bool = False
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


@dataclass(slots=True)
class _PreviewSnap:
    min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS
    include_unseeded: bool = False
    protected_tags: frozenset[str] = frozenset()
    skip_favorites: bool = False
    skip_collections: tuple[str, ...] = ()
    state: Literal["idle", "building", "ready", "error"] = "idle"
    scanned: int = 0
    total: int = 0
    built_at: float = 0.0
    error_at: float = 0.0
    error_message: Optional[str] = None
    groups: list[ReleasePreviewGroup] = field(default_factory=list)
    seeding_groups: list[ReleasePreviewGroup] = field(default_factory=list)
    group_match_keys: dict[str, set[str]] = field(default_factory=dict)
    skipped_notes: list[str] = field(default_factory=list)


_ReleaseSummaries = dict[str, list[tuple[RecentCleanupActivity, Sequence[str]]]]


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
        self._schedule_once = schedule_once
        self._clock = clock
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()
        self._cleanup_lock = threading.Lock()
        self.enabled = False
        self.min_seeding_days = DEFAULT_RELEASE_MIN_DAYS
        self.include_unseeded = False
        self.skip_favorites = False
        self.skip_collections: list[str] = []
        self._configured_once = False
        self._preview = _PreviewSnap()
        self._cooldown_until: dict[str, float] = {}
        self._collections_cache: list[str] = []
        self._collections_fetched_at: float = 0.0
        self._collections_cache_ttl: float = _COLLECTIONS_CACHE_TTL_SECONDS

    def _invalidate_preview(self) -> None:
        with self._lock:
            self._preview = _PreviewSnap(
                min_seeding_days=self.min_seeding_days,
                include_unseeded=self.include_unseeded,
                protected_tags=self._cleanup.protected_tags_folded,
                skip_favorites=self.skip_favorites,
                skip_collections=tuple(fold_name(c) for c in self.skip_collections),
            )

    def invalidate_collections_cache(self) -> None:
        with self._lock:
            self._collections_fetched_at = 0.0
            self._collections_cache_ttl = _COLLECTIONS_CACHE_TTL_SECONDS

    def _reset_runtime_progress(self) -> None:
        with self._lock:
            self._cooldown_until.clear()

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
        skip_favorites: bool = False,
        skip_collections: Sequence[str] = (),
        release_flag: Optional[bool] = None,
    ) -> None:
        days = max(0, min(365, int(min_seeding_days)))
        inc = bool(include_unseeded)
        fav = bool(skip_favorites)
        cols = normalize_skip_collections(skip_collections)
        flag = bool(enabled) if release_flag is None else bool(release_flag)
        with self._lock:
            scope_changed = self._configured_once and (
                days != self.min_seeding_days
                or inc != self.include_unseeded
                or fav != self.skip_favorites
                or tuple(fold_name(c) for c in cols) != tuple(fold_name(c) for c in self.skip_collections)
            )
            self._configured_once = True
            self.enabled = bool(enabled)
            self.min_seeding_days = days
            self.include_unseeded = inc
            self.skip_favorites = fav
            self.skip_collections = cols
            if scope_changed:
                self._preview = _PreviewSnap(
                    min_seeding_days=days,
                    include_unseeded=inc,
                    protected_tags=self._cleanup.protected_tags_folded,
                    skip_favorites=fav,
                    skip_collections=tuple(fold_name(c) for c in cols),
                )
                self._cooldown_until.clear()

        def _sync(rl: dict[str, Any]) -> None:
            cmd = rl.get("confirmed_min_days")
            ciu = bool(rl.get("confirmed_include_unseeded", False))
            csf = bool(rl.get("confirmed_skip_favorites", False))
            csc_folded = {fold_name(c) for c in normalize_skip_collections(rl.get("confirmed_skip_collections"))}
            cur_cols_folded = {fold_name(c) for c in cols}
            keep_ok = (
                flag
                and bool(rl.get("confirmed"))
                and isinstance(cmd, int)
                and days >= cmd
                and (ciu or not inc)
                and (not csf or fav)
                and csc_folded <= cur_cols_folded
            )
            rl["confirmed"] = keep_ok
            rl["confirmed_min_days"] = cmd if keep_ok else None
            rl["confirmed_include_unseeded"] = inc if keep_ok else False
            rl["confirmed_skip_favorites"] = fav if keep_ok else False
            rl["confirmed_skip_collections"] = list(cols) if keep_ok else []

        self._store.update_release_state(_sync)
        if not flag:
            self._store.remove_job(JOB_ID_RELEASE_429)
            self._store.remove_job(JOB_ID_RELEASE_MANUAL)

    @staticmethod
    def _effective_kept_items(rl: Mapping[str, Any]) -> list[ReleaseKeptItem]:
        live_list = list(
            dict.fromkeys(k.strip() for k in (rl.get("kept_unit_keys") or ()) if isinstance(k, str) and k.strip())
        )
        if not live_list:
            return []
        key_order = {k: idx for idx, k in enumerate(live_list)}
        live_set = set(live_list)
        covered: set[str] = set()
        items: list[ReleaseKeptItem] = []

        for raw in rl.get("kept_items") or ():
            if not isinstance(raw, Mapping):
                continue
            old_keys = [k.strip() for k in (raw.get("unit_keys") or ()) if isinstance(k, str) and k.strip()]
            active_keys = list(dict.fromkeys(k for k in old_keys if k in live_set and k not in covered))
            if not active_keys:
                continue
            try:
                parsed = ReleaseKeptItem.model_validate({**raw, "unit_keys": active_keys})
            except Exception:  # noqa: BLE001
                continue
            if not parsed.title.strip():
                fallback = fallback_kept_item(active_keys[0])
                parsed = parsed.model_copy(
                    update={
                        "title": fallback.title,
                        "year": parsed.year if parsed.year is not None else fallback.year,
                        "media_type": parsed.media_type or fallback.media_type,
                    }
                )
            if len(active_keys) < len(old_keys):
                parsed = parsed.model_copy(update={"item_count": max(1, min(parsed.item_count, len(active_keys)))})
            items.append(parsed)
            covered.update(active_keys)

        for k in live_list:
            if k not in covered:
                items.append(fallback_kept_item(k))
                covered.add(k)

        items.sort(key=lambda it: min(key_order[k] for k in it.unit_keys))
        return items

    def _resolve_keep_inputs(
        self,
        items: Sequence[ReleaseKeptItem],
        unit_keys: Sequence[str],
    ) -> tuple[list[str], list[ReleaseKeptItem]]:
        """清洗并结合内存预览补全保留本地请求，返回待持久化 unit_keys 与带元数据的保留项列表。"""
        with self._lock:
            preview_groups = (
                [*self._preview.groups, *self._preview.seeding_groups] if self._preview.state == "ready" else []
            )
        group_by_key: dict[str, ReleasePreviewGroup] = {uk: g for g in preview_groups for uk in g.unit_keys if uk}
        all_keys: list[str] = []
        seen_keys: set[str] = set()
        resolved_items: list[ReleaseKeptItem] = []

        for item in items:
            keys = list(dict.fromkeys(k.strip() for k in item.unit_keys if isinstance(k, str) and k.strip()))
            if not keys:
                continue
            for k in keys:
                if k not in seen_keys:
                    seen_keys.add(k)
                    all_keys.append(k)
            matched = next((group_by_key[k] for k in keys if k in group_by_key), None)
            title = item.title.strip() or (matched.title if matched is not None else "")
            year = item.year if item.year is not None else (matched.year if matched is not None else None)
            media_type = item.media_type or (matched.media_type if matched is not None else None)
            est_bytes = (
                item.estimated_freed_bytes
                if item.estimated_freed_bytes > 0
                else (matched.estimated_freed_bytes if matched is not None else 0)
            )
            full_match = matched is not None and set(keys) >= set(matched.unit_keys)
            item_count = (
                matched.item_count
                if (full_match and item.item_count == 1 and matched.item_count > 1)
                else max(1, item.item_count)
            )
            enriched = ReleaseKeptItem(
                title=title,
                year=year,
                media_type=media_type,
                item_count=item_count,
                estimated_freed_bytes=est_bytes,
                unit_keys=keys,
            )
            if _has_kept_metadata(enriched):
                resolved_items.append(enriched)

        grouped_raw: dict[str, tuple[ReleasePreviewGroup, list[str]]] = {}
        for raw_k in unit_keys:
            if not isinstance(raw_k, str) or not (k := raw_k.strip()):
                continue
            if k in seen_keys:
                continue
            seen_keys.add(k)
            all_keys.append(k)
            if (g := group_by_key.get(k)) is not None:
                grouped_raw.setdefault(g.group_id, (g, []))[1].append(k)

        for g, g_keys in grouped_raw.values():
            full_match = set(g_keys) >= set(g.unit_keys)
            resolved_items.append(
                ReleaseKeptItem(
                    title=g.title,
                    year=g.year,
                    media_type=g.media_type,
                    item_count=g.item_count if full_match else max(1, len(g_keys)),
                    estimated_freed_bytes=g.estimated_freed_bytes if full_match else 0,
                    unit_keys=g_keys,
                )
            )
        return all_keys, resolved_items

    def _backfill_kept_items(self, candidates: Sequence[ReleaseKeptItem]) -> None:
        """回填遗留 kept_unit_keys 缺失的片名元数据，跳过并发已恢复或已有元数据的键。"""

        def _mut(rl: dict[str, Any]) -> None:
            live_keys = set(rl.get("kept_unit_keys") or ())
            existing = list(rl.get("kept_items") or ())
            covered = {
                k
                for raw in existing
                if isinstance(raw, Mapping)
                for k in (raw.get("unit_keys") or ())
                if isinstance(k, str) and k
            }
            to_add: list[ReleaseKeptItem] = []
            for cand in candidates:
                missing = [k for k in cand.unit_keys if k in live_keys and k not in covered]
                if not missing:
                    continue
                if len(missing) == len(cand.unit_keys):
                    to_add.append(cand)
                else:
                    to_add.append(cand.model_copy(update={"unit_keys": missing, "item_count": max(1, len(missing))}))
                covered.update(missing)
            if to_add:
                rl["kept_items"] = _upsert_kept_items(existing, to_add)

        self._store.update_release_state(_mut)

    def get_available_collections(
        self,
        *,
        servers: Optional[Sequence[PlexServerStatus]] = None,
        endpoints: Optional[Mapping[str, PlexServerEndpoint]] = None,
        force: bool = False,
    ) -> list[str]:
        now = float(self._clock())
        with self._lock:
            if (
                not force
                and self._collections_fetched_at > 0
                and (now - self._collections_fetched_at) < self._collections_cache_ttl
            ):
                return list(self._collections_cache)
        if servers is None or endpoints is None:
            servers, endpoints = self._servers_provider()
        if not any(
            s.libraries_synced_at is not None and s.libraries_error is None and s.name in endpoints for s in servers
        ):
            with self._lock:
                return list(self._collections_cache)
        ok, cols = fetch_available_collections(self._plex_api, servers, endpoints)
        with self._lock:
            self._collections_fetched_at = now
            if ok:
                self._collections_cache = cols
                self._collections_cache_ttl = _COLLECTIONS_CACHE_TTL_SECONDS
            else:
                # Plex 暂不可用时保留上次成功缓存，并短退避避免每次打开状态页重复卡顿。
                self._collections_cache_ttl = _COLLECTIONS_ERROR_TTL_SECONDS
            return list(self._collections_cache)

    def search_local_works(self, query: str, *, limit: int = 20) -> list[ReleaseSearchItem]:
        kw = (query or "").strip()
        if not kw:
            return []
        servers, endpoints = self._servers_provider()
        kept = set(self._store.get_release_state().get("kept_unit_keys") or ())
        return search_plex_local_works(self._plex_api, servers, endpoints, kw, kept, limit=limit)

    def get_status(
        self,
        *,
        servers: Optional[Sequence[PlexServerStatus]] = None,
        endpoints: Optional[Mapping[str, PlexServerEndpoint]] = None,
        refresh_collections: bool = False,
    ) -> ReleaseLocalStatus:
        rl = self._store.get_release_state()
        kept_items = self._effective_kept_items(rl)
        if refresh_collections:
            avail = self.get_available_collections(servers=servers, endpoints=endpoints)
        else:
            with self._lock:
                avail = list(self._collections_cache)
        confirmed = bool(rl.get("confirmed"))
        return ReleaseLocalStatus(
            enabled=self.enabled,
            confirmed=confirmed,
            confirmed_min_days=rl.get("confirmed_min_days"),
            confirmed_skip_favorites=bool(rl.get("confirmed_skip_favorites", False)) if confirmed else None,
            confirmed_skip_collections=(
                normalize_skip_collections(rl.get("confirmed_skip_collections")) if confirmed else []
            ),
            min_seeding_days=self.min_seeding_days,
            include_unseeded=self.include_unseeded,
            skip_favorites=self.skip_favorites,
            skip_collections=list(self.skip_collections),
            available_collections=avail,
            kept_local_count=len(kept_items),
            kept_items=kept_items,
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
        skip_favorites: Optional[bool] = None,
        skip_collections: Optional[Sequence[str]] = None,
        cursor: Optional[str] = None,
        limit: int = 500,
    ) -> ReleasePreviewData:
        days = max(0, min(365, int(self.min_seeding_days if min_seeding_days is None else min_seeding_days)))
        inc = self.include_unseeded if include_unseeded is None else bool(include_unseeded)
        fav = self.skip_favorites if skip_favorites is None else bool(skip_favorites)
        cols = (
            list(self.skip_collections)
            if skip_collections is None
            else normalize_skip_collections(skip_collections)
        )
        cols_key = tuple(fold_name(c) for c in cols)
        prot = (
            self._cleanup.protected_tags_folded
            if protected_tags is None
            else frozenset(t.casefold() for t in parse_protected_tags(protected_tags))
        )
        lim = max(1, min(500, int(limit or 500)))
        now = float(self._clock())
        confirmed = bool(self._store.get_release_state().get("confirmed"))
        need_build = False
        with self._lock:
            s = self._preview
            same_key = (
                s.min_seeding_days == days
                and s.include_unseeded == inc
                and s.protected_tags == prot
                and s.skip_favorites == fav
                and s.skip_collections == cols_key
            )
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
                    skip_favorites=fav,
                    skip_collections=cols_key,
                    state="building",
                    total=0,
                )
                need_build = True
            sc, tot = self._preview.scanned, self._preview.total
        if need_build:
            ok = self._schedule_once(
                JOB_ID_RELEASE_PREVIEW,
                lambda d=days, p=prot, u=inc, sf=fav, sc_cols=tuple(cols): self.build_preview_snapshot(
                    d, p, u, skip_favorites=sf, skip_collections=sc_cols
                ),
                "构建释放本地预览",
                0.0,
            )
            if not ok:
                with self._lock:
                    if self._same_preview_target(days, inc, prot, fav, cols_key):
                        self._preview = _PreviewSnap()
                raise ValueError("MoviePilot 调度器暂不可用，请稍后重试")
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
        *,
        skip_favorites: Optional[bool] = None,
        skip_collections: Optional[Sequence[str]] = None,
    ) -> None:
        prot = self._cleanup.protected_tags_folded if protected_tags is None else frozenset(protected_tags)
        inc = self.include_unseeded if include_unseeded is None else bool(include_unseeded)
        fav = self.skip_favorites if skip_favorites is None else bool(skip_favorites)
        cols = (
            list(self.skip_collections)
            if skip_collections is None
            else normalize_skip_collections(skip_collections)
        )
        cols_key = tuple(fold_name(c) for c in cols)
        with self._lock:
            if self._preview.state != "building":
                self._preview = _PreviewSnap(
                    min_seeding_days=min_seeding_days,
                    include_unseeded=inc,
                    protected_tags=prot,
                    skip_favorites=fav,
                    skip_collections=cols_key,
                    state="building",
                )
        try:
            now = float(self._clock())
            rl_snap = self._store.get_release_state()
            kept = set(rl_snap.get("kept_unit_keys") or ())
            covered_kept = {
                k
                for raw in (rl_snap.get("kept_items") or ())
                if isinstance(raw, Mapping)
                for k in (raw.get("unit_keys") or ())
                if isinstance(k, str) and k
            }
            uncovered_kept = kept - covered_kept
            kept_backfill: list[ReleaseKeptItem] = []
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
            groups: list[_ReleaseGroup] = []
            if inv is not None and inv.unavailable_downloaders:
                off_names = "、".join(sorted(inv.unavailable_downloaders))
                notes.append(f"下载器（{off_names}）当前离线，恢复上线后可生成完整释放清单")
            elif inv is not None:
                groups = self._collect_and_build_groups(
                    servers=servers,
                    endpoints=endpoints,
                    inventory=inv,
                    now=now,
                    kept=kept,
                    notes=notes,
                    skip_favorites=fav,
                    skip_collections=cols,
                    kept_sink=kept_backfill if uncovered_kept else None,
                )
            if kept_backfill:
                self._backfill_kept_items(kept_backfill)
            tot = len(groups)
            with self._lock:
                if self._same_preview_target(min_seeding_days, inc, prot, fav, cols_key):
                    self._preview.total = tot

            ready: list[ReleasePreviewGroup] = []
            seeding: list[ReleasePreviewGroup] = []
            group_match_keys: dict[str, set[str]] = {}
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
                        group_match_keys[group.gid] = {
                            k for c in group.candidates for k in candidate_match_keys(c)
                        }
                        (ready if status == "ready" else seeding).append(ready_or_seed)
                with self._lock:
                    if self._same_preview_target(min_seeding_days, inc, prot, fav, cols_key):
                        self._preview.scanned = scanned

            live_kept = set(self._store.get_release_state().get("kept_unit_keys") or ())
            if live_kept - kept:
                ready = [
                    g
                    for g in ready
                    if not (
                        live_kept.intersection(g.unit_keys)
                        or live_kept.intersection(group_match_keys.get(g.group_id, ()))
                    )
                ]
                seeding = [
                    g
                    for g in seeding
                    if not (
                        live_kept.intersection(g.unit_keys)
                        or live_kept.intersection(group_match_keys.get(g.group_id, ()))
                    )
                ]

            with self._lock:
                if self._same_preview_target(min_seeding_days, inc, prot, fav, cols_key):
                    self._preview = _PreviewSnap(
                        min_seeding_days=min_seeding_days,
                        include_unseeded=inc,
                        protected_tags=prot,
                        skip_favorites=fav,
                        skip_collections=cols_key,
                        state="ready",
                        scanned=scanned,
                        total=tot,
                        built_at=float(self._clock()),
                        groups=ready,
                        seeding_groups=seeding,
                        group_match_keys=group_match_keys,
                        skipped_notes=list(dict.fromkeys(notes)),
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 构建释放本地预览失败：{exc}")
            with self._lock:
                if self._same_preview_target(min_seeding_days, inc, prot, fav, cols_key):
                    self._preview = _PreviewSnap(
                        min_seeding_days=min_seeding_days,
                        include_unseeded=inc,
                        protected_tags=prot,
                        skip_favorites=fav,
                        skip_collections=cols_key,
                        state="error",
                        error_at=float(self._clock()),
                        error_message=f"生成释放本地预览失败：{exc}",
                    )

    def _same_preview_target(
        self,
        days: int,
        inc: bool,
        prot: frozenset[str],
        fav: bool,
        cols_key: tuple[str, ...],
    ) -> bool:
        return (
            self._preview.state == "building"
            and self._preview.min_seeding_days == days
            and self._preview.include_unseeded == inc
            and self._preview.protected_tags == prot
            and self._preview.skip_favorites == fav
            and self._preview.skip_collections == cols_key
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

    def keep_local(
        self,
        *,
        items: Sequence[ReleaseKeptItem] = (),
        unit_keys: Sequence[str] = (),
    ) -> ReleaseLocalStatus:
        """立即持久化保留本地条目并同步从内存预览剔除，不改动确认状态也不触发释放任务。"""
        all_keys, resolved_items = self._resolve_keep_inputs(items, unit_keys)
        if not all_keys:
            return self.get_status()

        def _mut(rl: dict[str, Any]) -> None:
            rl["kept_unit_keys"] = list(dict.fromkeys([*(rl.get("kept_unit_keys") or ()), *all_keys]))
            if resolved_items:
                rl["kept_items"] = _upsert_kept_items(rl.get("kept_items") or (), resolved_items)

        self._store.update_release_state(_mut)
        key_set = set(all_keys)
        with self._lock:
            if self._preview.state == "ready":
                gmk = self._preview.group_match_keys
                self._preview.groups = [
                    g
                    for g in self._preview.groups
                    if not (key_set.intersection(g.unit_keys) or key_set.intersection(gmk.get(g.group_id, ())))
                ]
                self._preview.seeding_groups = [
                    g
                    for g in self._preview.seeding_groups
                    if not (key_set.intersection(g.unit_keys) or key_set.intersection(gmk.get(g.group_id, ())))
                ]
        return self.get_status()

    def confirm_release(
        self,
        *,
        min_seeding_days: int,
        include_unseeded: bool,
        skip_favorites: Optional[bool] = None,
        skip_collections: Optional[Sequence[str]] = None,
        keep_local_unit_keys: Sequence[str] = (),
    ) -> ReleaseLocalStatus:
        if int(min_seeding_days) != self.min_seeding_days or bool(include_unseeded) != self.include_unseeded:
            raise ValueError("确认条件与已保存配置不一致，请先保存设置后再确认")
        if skip_favorites is not None and bool(skip_favorites) != self.skip_favorites:
            raise ValueError("确认条件与已保存配置不一致，请先保存设置后再确认")
        if skip_collections is not None and {fold_name(c) for c in normalize_skip_collections(skip_collections)} != {
            fold_name(c) for c in self.skip_collections
        }:
            raise ValueError("确认条件与已保存配置不一致，请先保存设置后再确认")
        keys, resolved_items = self._resolve_keep_inputs((), keep_local_unit_keys)

        def _confirm(rl: dict[str, Any]) -> None:
            rl["confirmed"] = True
            rl["confirmed_min_days"] = int(min_seeding_days)
            rl["confirmed_include_unseeded"] = bool(include_unseeded)
            rl["confirmed_skip_favorites"] = self.skip_favorites
            rl["confirmed_skip_collections"] = list(self.skip_collections)
            rl["kept_unit_keys"] = list(dict.fromkeys([*(rl.get("kept_unit_keys") or ()), *keys]))
            if resolved_items:
                rl["kept_items"] = _upsert_kept_items(rl.get("kept_items") or (), resolved_items)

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
            prev_keys = list(rl.get("kept_unit_keys") or ())
            prev_items = self._effective_kept_items(rl)
            if not tgts:
                removed_keys = len(prev_keys)
                rl["kept_unit_keys"] = []
                rl["kept_items"] = []
                cnt[0] = len(prev_items) if prev_items else removed_keys
                return
            kept_keys = [k for k in prev_keys if k not in tgts]
            removed_keys = len(prev_keys) - len(kept_keys)
            rl["kept_unit_keys"] = kept_keys
            new_stored: list[dict[str, Any]] = []
            for raw in rl.get("kept_items") or ():
                if not isinstance(raw, Mapping):
                    continue
                old_uks = [k.strip() for k in (raw.get("unit_keys") or ()) if isinstance(k, str) and k.strip()]
                rem_uks = [k for k in old_uks if k not in tgts]
                if not rem_uks:
                    continue
                updated = {**raw, "unit_keys": rem_uks}
                if len(rem_uks) < len(old_uks):
                    updated["item_count"] = max(1, min(int(raw.get("item_count") or len(old_uks)), len(rem_uks)))
                new_stored.append(updated)
            rl["kept_items"] = new_stored
            new_items = self._effective_kept_items(rl)
            removed_items = max(0, len(prev_items) - len(new_items))
            cnt[0] = removed_items if removed_items > 0 else removed_keys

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

    def _record_release_config_attention(self, code: str, reason: str, now: float) -> None:
        cat = "admin_required" if code == "admin_required" else "manual_check"
        self._store.add_attention(
            AttentionItem(
                item_id=f"release_{code}",
                title="释放本地需要检查 Plex 配置",
                category=cat,
                reason=reason,
                retryable=True,
                created_at=now,
            )
        )

    def _collect_media_candidates(
        self,
        servers: Sequence[PlexServerStatus],
        endpoints: Mapping[str, PlexServerEndpoint],
        *,
        notes: list[str],
        now: Optional[float] = None,
        record_attention: bool = False,
    ) -> list[_MediaCandidate]:
        """构造单一媒体库候选流：同条目 Cirvel /cirvel/api/v1/strm/duplicates + 分库 MediaServerItem 共同编号点查。"""
        merged: dict[tuple[str, str, str, int, int], _MediaCandidate] = {}
        eff_now = float(self._clock()) if now is None else float(now)
        had_dup_ok = False
        had_config_error = False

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

            # 入口 A：同条目多版本（Cirvel 只读游标接口 /cirvel/api/v1/strm/duplicates）
            server_blocked = False
            for mtype, allowed_secs in (("movie", movie_sec_ids), ("show", show_sec_ids)):
                if not allowed_secs:
                    continue
                try:
                    dup_items = self._plex_api.fetch_strm_duplicates(
                        ep,
                        media_type=mtype,  # type: ignore[arg-type]
                    )
                except PlexClientError as exc:
                    notes.append(f"Plex「{srv.name}」读取多版本条目失败：{exc}")
                    if exc.attention_code is not None:
                        had_config_error = True
                        server_blocked = True
                        if record_attention:
                            self._record_release_config_attention(exc.attention_code, str(exc), eff_now)
                        break
                    continue
                had_dup_ok = True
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
                        _StrmTarget(item.section_id, item.rating_key, p.part_id)
                        for p in item.parts
                        if p.is_strm and p.part_id is not None and p.media_part_count == 1
                    ]
                    if not local_parts or not strms:
                        continue
                    id_guids = item.show_guids if mtype == "show" else item.guids
                    live_src, live_mid = _identity_from_guids(id_guids)
                    for lp in local_parts:
                        _merge(
                            srv,
                            item,
                            lp,
                            strms,
                            media_source=live_src,
                            media_id_str=live_mid,
                        )

            if server_blocked:
                continue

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

        if record_attention and had_dup_ok and not had_config_error:
            self._store.clear_attention(*_RELEASE_CONFIG_ATTENTIONS)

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
        movie_groups: dict[tuple[str, str], set[str]] = {}
        show_groups: dict[tuple[str, str], dict[str, dict[int, set[int]]]] = {}

        # 不凭可能被虚拟库覆写的 row.library 过滤或猜测，先按作品归组并去重归一化编号
        for row in rows:
            mtype = record_media_type(row.item_type)
            rk = normalize_plex_rating_key(row.item_id)
            if not rk:
                continue
            gkey = (normalize_media_source(row.media_source) or row.media_source.lower(), row.media_id.lower())
            if mtype == "movie" and len(movie_sec_ids) >= 2:
                movie_groups.setdefault(gkey, set()).add(rk)
            elif mtype == "tv" and len(show_sec_ids) >= 2 and (sinfo := _parse_seasoninfo(row.seasoninfo)):
                show_groups.setdefault(gkey, {}).setdefault(rk, sinfo)

        # 分库电影：按两条以上编号经 /library/all?type=1 批读一次真实物理库与现役外部编号
        movie_rk_groups = [rks for rks in movie_groups.values() if len(rks) >= 2]
        fetched_movies: dict[str, PlexMediaItemInfo] = {}
        if movie_rk_groups:
            try:
                fetched_movies = self._plex_api.fetch_items_by_keys(
                    ep,
                    None,
                    "movie",
                    [rk for rks in movie_rk_groups for rk in sorted(rks)],
                )
            except PlexClientError as exc:
                notes.append(f"Plex「{srv.name}」分库电影点查失败：{exc}")

        for rks in movie_rk_groups:
            items = [
                info
                for rk in sorted(rks)
                if (info := fetched_movies.get(rk)) is not None and info.section_id in movie_sec_ids
            ]
            self._pair_items_across_libraries(srv, items, merge_fn)

        # 分库剧集：按两条以上剧根经 /library/all?type=2 批读一次，对实库同编号剧求一次共同季集后再拉分集
        show_rk_groups = [entries for entries in show_groups.values() if len(entries) >= 2]
        fetched_shows: dict[str, PlexShowInfo] = {}
        if show_rk_groups:
            try:
                fetched_shows = self._plex_api.fetch_shows_by_keys(
                    ep,
                    [rk for entries in show_rk_groups for rk in entries],
                )
            except PlexClientError as exc:
                notes.append(f"Plex「{srv.name}」分库剧集身份点查失败：{exc}")

        for entries in show_rk_groups:
            live = [
                (show, sinfo)
                for rk, sinfo in entries.items()
                if (show := fetched_shows.get(rk)) is not None and show.section_id in show_sec_ids
            ]
            common_by_season: dict[int, set[int]] = {}
            season_shows: dict[int, dict[str, PlexShowInfo]] = {}
            for idx, (sa, sia) in enumerate(live):
                for sb, sib in live[idx + 1 :]:
                    if sa.section_id == sb.section_id or not guids_share_external_id(sa.guids, sb.guids):
                        continue
                    for s_num in sia.keys() & sib.keys():
                        if overlap := (sia[s_num] & sib[s_num]):
                            common_by_season.setdefault(s_num, set()).update(overlap)
                            targets = season_shows.setdefault(s_num, {})
                            targets[sa.rating_key] = sa
                            targets[sb.rating_key] = sb
            for s_num, common_eps in sorted(common_by_season.items()):
                by_ep: dict[int, list[PlexMediaItemInfo]] = {}
                for show in season_shows[s_num].values():
                    try:
                        ep_items = self._plex_api.fetch_show_episodes(
                            ep,
                            show.section_id,
                            show.rating_key,
                            season=s_num,
                            show_guids=show.guids,
                        )
                    except PlexClientError as exc:
                        notes.append(f"Plex「{srv.name}」分库剧集点查失败：{exc}")
                        continue
                    for ep_it in ep_items:
                        if ep_it.season == s_num and ep_it.episode in common_eps:
                            by_ep.setdefault(ep_it.episode, []).append(ep_it)
                for ep_items in by_ep.values():
                    self._pair_items_across_libraries(srv, ep_items, merge_fn)

    @staticmethod
    def _items_confirmed_same_entry(left: PlexMediaItemInfo, right: PlexMediaItemInfo) -> bool:
        """核对跨库两条目是否为现役同片/同集：无共同电影或剧级外部编号不猜，同源单集编号冲突绝不配对。"""
        if left.section_id == right.section_id or left.section_type != right.section_type:
            return False
        if left.section_type == "movie":
            return guids_share_external_id(left.guids, right.guids)
        if left.season is None or left.episode is None or left.season < 0 or left.episode < 0:
            return False
        if (left.season, left.episode) != (right.season, right.episode):
            return False
        return guids_share_external_id(left.show_guids, right.show_guids) and guids_compatible(left.guids, right.guids)

    @staticmethod
    def _pair_items_across_libraries(
        srv: PlexServerStatus,
        items: Sequence[PlexMediaItemInfo],
        merge_fn: Callable[..., None],
    ) -> None:
        local_pairs = [
            (it, p)
            for it in items
            for p in it.parts
            if not p.is_strm and p.part_id is not None and p.media_id is not None and p.media_part_count == 1
        ]
        strm_pairs = [
            (it, p) for it in items for p in it.parts if p.is_strm and p.part_id is not None and p.media_part_count == 1
        ]
        if not local_pairs or not strm_pairs:
            return
        for l_item, lp in local_pairs:
            other = [
                _StrmTarget(s_it.section_id, s_it.rating_key, sp.part_id)
                for s_it, sp in strm_pairs
                if sp.part_id is not None and ReleaseLocal._items_confirmed_same_entry(l_item, s_it)
            ]
            if not other:
                continue
            same = [
                _StrmTarget(s_it.section_id, s_it.rating_key, sp.part_id)
                for s_it, sp in strm_pairs
                if sp.part_id is not None
                and s_it.section_id == l_item.section_id
                and s_it.rating_key == l_item.rating_key
            ]
            id_guids = l_item.show_guids if l_item.section_type == "show" else l_item.guids
            live_src, live_mid = _identity_from_guids(id_guids)
            merge_fn(srv, l_item, lp, [*same, *other], media_source=live_src, media_id_str=live_mid)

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
        src = normalize_media_source(cand.media_source)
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
        ) -> Literal["matched", "empty", "blocked"]:
            norm_sp = normalize_posix_path(src_path)
            if not norm_sp:
                return "empty"
            try:
                res = self._cleanup.resolve_source_and_torrents(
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
            if not res.matched:
                return "empty"
            for k, mt_t in res.matched.items():
                cand.torrents[k] = mt_t
                cand.cov_fids.setdefault(k, set()).update(res.file_ids.get(k, ()))
            cand.source_paths.update(res.video_files.keys())
            for ps in res.matched_paths.values():
                cand.source_paths.update(ps)
            cand.source_paths.add(norm_sp)
            spec_key = (norm_sp, rec_dl or "", rec_hash or "")
            if spec_key not in seen_src_specs:
                seen_src_specs.add(spec_key)
                st_info = res.stat_info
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
            if inventory.offline_error(rec_dl, block_disabled=True):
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
            )
            if res in {"matched", "blocked"}:
                return

        # 路径 2：无整理记录（或旧记录未命中种子）时，先查直接同路径做种（含 nlink==1），再按硬链接 (dev, ino) 认领
        if inventory.unavailable_downloaders:
            cand.blocked_reason = "blocked_retry"
            return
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

    def _collect_and_build_groups(
        self,
        *,
        servers: Sequence[PlexServerStatus],
        endpoints: Mapping[str, PlexServerEndpoint],
        inventory: TorrentIndex,
        now: float,
        kept: set[str],
        notes: list[str],
        skip_favorites: bool = False,
        skip_collections: Sequence[str] = (),
        record_attention: bool = False,
        kept_sink: Optional[list[ReleaseKeptItem]] = None,
    ) -> list[_ReleaseGroup]:
        """收集统一媒体库候选流、解析本地路径、认领归属并按共享种子/本地文件合并分组。"""
        raw_candidates = self._collect_media_candidates(
            servers,
            endpoints,
            notes=notes,
            now=now,
            record_attention=record_attention,
        )
        if not raw_candidates:
            return []
        if skip_favorites or skip_collections:
            apply_plex_skip_filters(
                plex_api=self._plex_api,
                candidates=raw_candidates,
                endpoints=endpoints,
                skip_favorites=skip_favorites,
                skip_collections=skip_collections,
                notes=notes,
            )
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
            if any(candidate_match_keys(c) & kept for c in members):
                if kept_sink is not None:
                    m_paths = {p for c in members for p in c.source_paths}
                    if ki := _members_to_kept_item(members, kept, m_paths, any(c.torrents for c in members)):
                        kept_sink.append(ki)
                continue
            if any(c.skip_by_filter for c in members):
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
        """预览与执行共享的资格判断：复用 LocalCleanup 统一保护、做种与整包核对。"""
        if group.blocked_reason is not None:
            return group.blocked_reason
        if not group.is_seeded:
            return "ready" if include_unseeded else "skip_unseeded"
        try:
            return self._cleanup.check_release_torrents_ready(
                group.torrents,
                inventory=inventory,
                min_secs=min_secs,
                now=now,
                fallback_transfer_ts=group.fallback_transfer_ts or None,
                cov_fids=group.cov_fids,
                covered_paths=frozenset(normalize_posix_path(p) for p in group.source_paths),
                protected_tags_folded=protected,
                allow_unmatured=allow_unmatured,
            )
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "code", "")
            if code == "unmatured":
                return "seeding"
            if code == "incomplete_pack":
                return "no_strm"
            return "blocked_retry"

    @staticmethod
    def _group_notify_guids(group: _ReleaseGroup) -> list[str]:
        """提取可用于通知三级补图的规范作品外部编号（剧集只取剧级编号，电影取条目编号）。"""
        out: list[str] = []
        for c in group.candidates:
            if g := _source_to_guid(c.media_source, c.media_id_str):
                out.append(g)
            out.extend(c.show_guids if c.section_type == "show" else c.guids)
            if c.history_row and (hg := _source_to_guid(c.history_row.media_source, c.history_row.media_id)):
                out.append(hg)
        return list(dict.fromkeys(out))

    def _flush_cycle_summaries(self, summaries: _ReleaseSummaries) -> None:
        """按服务器汇总本轮已完成的动态，图片与外部编号来自同一部作品。"""
        for server, items in summaries.items():
            cover, guids = max(items, key=lambda it: (bool(it[0].poster), bool(it[1])))
            self._notifier.send_release_summary(
                titles=list(dict.fromkeys(act.title for act, _ in items if act.title)),
                file_count=sum(act.item_count for act, _ in items),
                freed_bytes=sum(act.freed_bytes for act, _ in items),
                server_name=server,
                poster=cover.poster,
                guids=guids,
                media_type=cover.media_type,
            )

    def run_cycle(self, *, trigger: Literal["scheduled", "manual"] = "scheduled") -> None:
        with self._run_lock:
            rl = self._store.get_release_state()
            if not self.enabled or not rl.get("confirmed"):
                return
            now = float(self._clock())
            pending_manual = self._store.get_job(JOB_ID_RELEASE_MANUAL)
            pending_429 = self._store.get_job(JOB_ID_RELEASE_429)
            if trigger == "scheduled":
                if pending_manual is not None and pending_manual.payload.get("trigger", "manual") == "manual":
                    trigger = "manual"
                elif pending_429 is not None:
                    if pending_429.retry_after > now:
                        return
                    if pending_429.payload.get("trigger") == "manual":
                        trigger = "manual"
            servers, endpoints = self._servers_provider()
            if not servers:
                return
            offline_msg: Optional[str] = None
            inv: Optional[TorrentIndex] = None
            try:
                inv = self._downloaders.inspect_all()
                if inv.unavailable_downloaders:
                    offline_msg = inv.offline_error()
            except DownloaderQueryError as exc:
                offline_msg = str(exc)
            if offline_msg or inv is None:
                # 下载器离线时保留触发来源并挂起等待，恢复上线前不删手动标记。
                self._store.put_job(
                    PendingJob(
                        job_id=JOB_ID_RELEASE_MANUAL,
                        kind="release_run",
                        title="自动释放本地",
                        created_at=pending_manual.created_at if pending_manual is not None else now,
                        retry_after=now + 600.0,
                        category="downloader_offline",
                        last_reason=offline_msg or "下载器当前离线，恢复上线后自动继续",
                        payload={"trigger": trigger},
                    )
                )
                if pending_429 is not None:
                    self._store.remove_job(JOB_ID_RELEASE_429)
                return
            self._store.remove_job(JOB_ID_RELEASE_MANUAL)
            self._store.remove_job(JOB_ID_RELEASE_429)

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
                skip_favorites=self.skip_favorites,
                skip_collections=self.skip_collections,
                record_attention=True,
            )
            if not groups:
                return

            checked_groups = 0
            stopped_servers: set[str] = set()
            cycle_summaries: _ReleaseSummaries = {}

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
                        return
                    if action == "stop_server":
                        stopped_servers.add(group.server_id)
                    if checked_groups >= _MAX_GROUPS_PER_CYCLE:
                        return
            finally:
                self._flush_cycle_summaries(cycle_summaries)

    def _check_live_pre_delete_guards(
        self,
        *,
        unit_keys: Sequence[str],
        is_seeded: bool,
        check_torrents: bool,
        torrent_refs: Sequence[tuple[str, str]],
        cov_fids: Mapping[tuple[str, str], set[int]],
        covered_paths: frozenset[str],
        fallback_transfer_ts: float,
    ) -> tuple[Literal["ok", "skip", "stop_all"], Optional[str]]:
        """实际调用 Plex 删除前的实时门禁：首次仅核对本地状态，手动续删剩余集前重查下载器与种子条件。"""
        rl = self._store.get_release_state()
        if not self.enabled or not rl.get("confirmed"):
            return "stop_all", "释放本地已关闭或需要重新确认，已停止后续释放"
        live_kept = set(rl.get("kept_unit_keys") or ())
        if any(uk in live_kept for uk in unit_keys if uk):
            return "skip", "该条目已被标记保留本地，已跳过释放"
        if not is_seeded and not self.include_unseeded:
            return "skip", "无种释放开关已关闭，已跳过释放"

        if check_torrents and is_seeded and torrent_refs:
            try:
                live_inv = self._downloaders.inspect_all()
            except DownloaderQueryError as exc:
                return "skip", str(exc)
            if off_msg := live_inv.offline_error():
                return "skip", off_msg
            live_torrents: list[TorrentSnapshot] = []
            for dl_name, thash in torrent_refs:
                live_t = live_inv.find_torrent(dl_name, thash)
                if live_t is None:
                    return "skip", f"关联种子（{dl_name}）已不在下载器中，未继续释放"
                live_torrents.append(live_t)
            try:
                self._cleanup.check_release_torrents_ready(
                    live_torrents,
                    inventory=live_inv,
                    min_secs=float(self.min_seeding_days) * 86400.0,
                    now=float(self._clock()),
                    fallback_transfer_ts=fallback_transfer_ts or None,
                    cov_fids=cov_fids,
                    covered_paths=covered_paths,
                )
            except Exception as exc:  # noqa: BLE001
                return "skip", str(exc)
        return "ok", None

    def _execute_plex_delete_phase(
        self,
        ep: PlexServerEndpoint,
        job: PendingJob,
        *,
        trigger: Literal["scheduled", "manual"],
        now: float,
        remaining: Optional[list[dict[str, Any]]] = None,
    ) -> Literal["verified", "continue", "stop_server", "stop_all"]:
        """首次执行和手动续做使用同一组事实。只有需清理下载的任务才在删前持久化。"""
        p = job.payload
        gid, year = p["group_id"], job.year
        all_files = p["files"]
        is_retry = remaining is not None
        pending_files = remaining if remaining is not None else all_files
        torrent_refs = [(dl, thash) for dl, thash in p["torrent_refs"]]
        is_seeded = bool(torrent_refs)

        def _defer(
            reason: str,
            *,
            cooldown: float = _COOLDOWN_TRANSIENT_SECONDS,
            location: Optional[str] = None,
            skip_cooldown: bool = False,
        ) -> None:
            if is_retry:
                self._pause_cleanup(job, now, reason, location=location)
            elif not skip_cooldown:
                self._set_cooldown(gid, now + cooldown, now)

        # 阶段 1：逐文件确认本地在盘、STRM 可用且单文件字节数严格相等
        live_local_stats: list[tuple[str, os.stat_result]] = []
        for fspec in pending_files:
            lpath = str(fspec["local_mp_path"])
            live_st = self._stat_matching_file(lpath, parse_optional_int(fspec.get("local_size")))
            if live_st is None:
                _defer(
                    f"剩余本地文件「{fspec['title']}」状态已变化，已保留剩余文件、下载源和种子",
                    location=lpath,
                )
                return "continue"
            local_size = int(live_st.st_size)
            # 首次核验候选，手动续做只复查上次确认的目标。
            strm_cands = fspec.get("strm_candidates") or (fspec,)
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
                        self._pause_cleanup(
                            job,
                            now,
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
                    return "stop_all"
                if res.status in {"admin_required", "unsupported_server", "unclaimed", "secure_required"}:
                    self._record_release_config_attention(res.status, res.message, now)
                    _defer(f"{res.message}，已保留剩余文件、下载源和种子", location=lpath, skip_cooldown=True)
                    return "stop_all"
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
                    _defer(
                        f"剩余版本「{fspec['title']}」{unsafe_msg}，已保留剩余文件、下载源和种子",
                        cooldown=_COOLDOWN_CHECK_FAILED_SECONDS,
                        location=lpath,
                    )
                    return "continue"
                last_detail = res.message or res.reason or "大小不一致或不可用"
            if chosen is None:
                _defer(
                    f"剩余版本「{fspec['title']}」STRM 核验未通过（{last_detail}），已保留剩余文件、下载源和种子",
                    cooldown=_COOLDOWN_CHECK_FAILED_SECONDS,
                    location=lpath,
                )
                return "continue"

            live_local_stats.append((lpath, live_st))
            fspec["local_size"] = local_size
            fspec["local_dev"] = int(live_st.st_dev)
            fspec["local_ino"] = int(live_st.st_ino)
            for k in ("strm_section_id", "strm_rating_key", "strm_part_id"):
                if k in chosen:
                    fspec[k] = chosen[k]
            fspec.pop("strm_candidates", None)

        # 阶段 2：慢核验之后、实际删除前的实时门禁（首次仅核本地状态，手动续删重查下载器与种子）
        unit_keys = list(
            dict.fromkeys(
                [
                    *(str(f["unit_key"]) for f in all_files if f.get("unit_key")),
                    *(str(mk) for f in all_files for mk in (f.get("match_keys") or ()) if mk),
                ]
            )
        )
        cov_fids = {
            (str(e[0]), str(e[1])): {int(fid) for fid in e[2]}
            for e in (p.get("cov_fids") or ())
            if isinstance(e, (list, tuple)) and len(e) == 3
        }
        guard_state, guard_reason = self._check_live_pre_delete_guards(
            unit_keys=unit_keys,
            is_seeded=is_seeded,
            check_torrents=is_retry,
            torrent_refs=torrent_refs,
            cov_fids=cov_fids,
            covered_paths=frozenset(normalize_posix_path(str(x)) for x in p["covered_paths"] if x),
            fallback_transfer_ts=p["fallback_transfer_ts"],
        )
        if guard_state != "ok":
            _defer(
                f"{guard_reason}，已保留剩余文件、下载源和种子",
                location=str(pending_files[0]["local_mp_path"]),
                skip_cooldown=guard_state == "stop_all",
            )
            return "continue" if guard_state == "skip" else guard_state
        if filter_reason := verify_files_not_skipped_live(
            plex_api=self._plex_api,
            ep=ep,
            files=pending_files,
            skip_favorites=self.skip_favorites,
            skip_collections=self.skip_collections,
        ):
            _defer(
                f"{filter_reason}，已保留剩余文件、下载源和种子",
                location=str(pending_files[0]["local_mp_path"]),
            )
            return "continue"

        # 阶段 3：首次执行且有确认关联种子时，删前将原任务事实写入 pending_jobs 防止删后断联
        if not is_retry:
            p["media_freed_bytes"] = _estimate_physical_freed_bytes(live_local_stats)
            if is_seeded:
                self._store.put_job(job)

        outcome = self._delete_media_versions(ep, job, pending_files, now)
        if outcome != "deleted":
            return outcome
        gone, present, unreadable = self._check_local_files_gone(all_files)
        return self._check_removal(job, gone, present, unreadable, now)

    def _pause_cleanup(
        self, job: PendingJob, now: float, reason: str, *, location: Optional[str] = None, delay: float = 0
    ) -> None:
        """只有复核可以自动续跑。中断后再次请求 Plex 删除须用户明确重试。"""
        self._store.put_job(
            job.model_copy(
                update={
                    "manual_retry_only": not delay,
                    "category": "disk_offline" if delay else "manual_check",
                    "last_reason": reason,
                    "retry_after": now + delay,
                    "location": location or job.location,
                }
            )
        )

    def _report_delete_failure(
        self, job: PendingJob, file: Mapping[str, Any], reason: str, now: float, *, readonly: bool = False
    ) -> None:
        gid = job.payload["group_id"]
        kind = "delete_readonly" if readonly else "verify_failed"
        self._store.add_attention(
            AttentionItem(
                item_id=f"release_{kind}:{gid}",
                title=file["title"] if readonly else job.title,
                year=job.year,
                category="manual_check",
                reason=reason,
                location=file["local_mp_path"],
                size=file["local_size"],
                retryable=readonly,
                created_at=now,
            )
        )

    def _delete_media_versions(
        self, ep: PlexServerEndpoint, job: PendingJob, files: Sequence[dict[str, Any]], now: float
    ) -> Literal["deleted", "continue", "stop_server"]:
        p = job.payload
        gid, server = p["group_id"], p["server_name"]
        total = len({(f["rating_key"], f["media_id"]) for f in p["files"]})
        pending = {(f["rating_key"], f["media_id"]): f for f in files}
        for done, ((rk, mid), f) in enumerate(pending.items(), start=total - len(pending)):
            try:
                result = self._plex_api.delete_media_version(ep, rk, mid)
            except PlexClientError as exc:
                # 超时后 Plex 仍可能完成删除。保留原任务供复核，不能据此清理种子。
                reason = f"已删除 {done}/{total} 个本地版本，删除「{f['title']}」时连接中断，结果未明"
                logger.warning(f"Cirvel {reason}：{exc}")
                if p["torrent_refs"]:
                    self._pause_cleanup(job, now, reason + "，稍后自动复核", location=f["local_mp_path"], delay=30)
                else:
                    self._report_delete_failure(job, f, reason + "，请在 Plex 中检查", now)
                self._set_cooldown(gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
                return "continue"
            if result in {"deleted", "not_found"}:
                continue

            forbidden = result == "forbidden"
            if forbidden:
                detail = f"Plex「{server}」未开启「允许删除媒体」"
                self._store.add_attention(
                    AttentionItem(
                        item_id=f"release_delete_forbidden:{p['server_id']}",
                        title="释放本地需要开启 Plex 删除权限",
                        category="manual_check",
                        reason=detail + "，请在 Plex 设置中开启后重试",
                        retryable=True,
                        created_at=now,
                    )
                )
            else:
                detail = f"Plex「{server}」无法删除本地文件，请检查本地媒体目录写权限"

            if done and p["torrent_refs"]:
                reason = f"已删除 {done}/{total} 个本地版本，在「{f['title']}」中断。{detail}，已保留下载源和种子"
                self._pause_cleanup(job, now, reason, location=f["local_mp_path"])
            else:
                if p["torrent_refs"]:
                    self._store.remove_job(job.job_id)
                if not forbidden:
                    self._report_delete_failure(job, f, detail, now, readonly=True)
            if not forbidden:
                self._set_cooldown(gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
            return "stop_server" if forbidden else "continue"
        return "deleted"

    def _check_local_files_gone(
        self, files: Sequence[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], Optional[str]]:
        """用本地 check_path_gone 复核已删/仍在盘文件，确认未掉盘且文件消失，不再发双库回查 HTTP。"""
        media_roots = self._media_roots()
        gone: list[dict[str, Any]] = []
        present: list[dict[str, Any]] = []
        for fspec in files:
            disk_state = check_path_gone(
                str(fspec["local_mp_path"]),
                roots=media_roots,
                allow_empty_root=False,
                expected_dev=parse_optional_int(fspec.get("local_dev")),
            )
            if disk_state == "unreadable":
                return [], [], "本地媒体目录暂时读不到，稍后自动复核"
            (present if disk_state == "present" else gone).append(fspec)
        return gone, present, None

    def _check_removal(
        self,
        job: PendingJob,
        gone: list[dict[str, Any]],
        present: list[dict[str, Any]],
        unreadable: Optional[str],
        now: float,
        *,
        recovering: bool = False,
    ) -> Literal["verified", "continue"]:
        """初次删除和重启/超时复核都必须确认本地文件已消失且未掉盘，才能清理关联下载。"""
        p = job.payload
        gid = p["group_id"]
        if unreadable:
            if p["torrent_refs"]:
                self._pause_cleanup(job, now, unreadable, delay=60 if recovering else 30)
            self._set_cooldown(gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
            return "continue"
        if not present:
            self._store.clear_attention(
                f"release_delete_forbidden:{p['server_id']}",
                f"release_delete_readonly:{gid}",
                f"release_unsafe:{gid}",
                f"release_verify_failed:{gid}",
            )
            return "verified"

        self._set_cooldown(gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
        file = present[0]
        if gone and p["torrent_refs"]:
            reason = (
                f"已删除 {len(gone)}/{len(p['files'])} 个本地版本，"
                f"「{file['title']}」等其余版本仍在，已保留剩余文件、下载源和种子，处理后请重试"
            )
            self._pause_cleanup(job, now, reason, location=file["local_mp_path"])
            return "continue"
        reason = f"「{file['title']}」本地版本仍在，未清理下载源与种子"
        if p["torrent_refs"]:
            self._store.remove_job(job.job_id)
        if not recovering:
            self._report_delete_failure(job, file, reason, now)
        return "continue"

    def _verify_and_release_group(
        self,
        group: _ReleaseGroup,
        *,
        trigger: Literal["scheduled", "manual"],
        endpoints: Mapping[str, PlexServerEndpoint],
        now: float,
        summary_sink: Optional[_ReleaseSummaries] = None,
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
                    "match_keys": sorted(candidate_match_keys(cand)),
                    "local_mp_path": cand.local_mp_path,
                    "local_size": cand.local_plex_size,
                    "section_id": cand.section_id,
                    "section_type": cand.section_type,
                    "rating_key": cand.rating_key,
                    "grandparent_rating_key": cand.grandparent_rating_key,
                    "media_id": cand.media_id,
                    "local_part_id": cand.local_part_id,
                    "local_plex_path": cand.local_plex_path,
                    "strm_candidates": [
                        {
                            "strm_section_id": s.strm_section_id,
                            "strm_rating_key": s.strm_rating_key,
                            "strm_part_id": s.strm_part_id,
                        }
                        for s in cand.strm_targets
                    ],
                    "history_id": cand.history_row.id if cand.history_row else None,
                    "download_hash": (
                        str(cand.history_row.download_hash or "").strip().lower() or None if cand.history_row else None
                    ),
                }
            )

        job = PendingJob(
            job_id=f"release_cleanup_{group.gid}",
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
                "guids": self._group_notify_guids(group),
                "files": all_files,
                "source_specs": list(group.source_specs),
                "covered_paths": sorted(group.source_paths),
                "torrent_refs": [[t.downloader, t.hash] for t in group.torrents],
                "cov_fids": [[dl, th, sorted(ids)] for (dl, th), ids in sorted(group.cov_fids.items()) if ids],
                "fallback_transfer_ts": group.fallback_transfer_ts,
                "plex_deleted": False,
            },
        )

        outcome = self._execute_plex_delete_phase(ep, job, trigger=trigger, now=now)
        if outcome != "verified":
            return outcome

        if group.is_seeded:
            job.payload["plex_deleted"] = True
            self._store.put_job(job)
            self.process_cleanup_job(job.job_id, summary_sink=summary_sink)
            return "continue"

        self._record_release_activity(
            job, now, summary_sink, kept_notes=["已通过 Plex 移除本地版本并保留 STRM（无关联种子，未改动下载源与种子）"]
        )
        return "continue"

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
        summary_sink: Optional[_ReleaseSummaries] = None,
    ) -> bool:
        """执行或恢复释放本地的下载源与种子清理（绝不拆种、绝不直接删盘，周期运行绝不自动补删）。"""
        with self._cleanup_lock:
            if (job := self._store.get_job(job_id)) is None or job.kind != "release_cleanup":
                return True
            p = job.payload
            verified_files: list[dict[str, Any]] = list(p["files"])
            source_specs = list(p["source_specs"])
            srv_name = str(p["server_name"])
            now = float(self._clock())

            if not p["plex_deleted"]:
                gone, present, unreadable = self._check_local_files_gone(verified_files)
                if allow_resume_plex_delete and gone and present and not unreadable:
                    ep = self._servers_provider()[1].get(srv_name)
                    if ep is None:
                        self._pause_cleanup(job, now, f"Plex「{srv_name}」暂不可用，无法续删剩余版本", delay=60)
                        return False
                    outcome = self._execute_plex_delete_phase(ep, job, trigger="manual", now=now, remaining=present)
                else:
                    outcome = self._check_removal(job, gone, present, unreadable, now, recovering=True)
                if outcome != "verified":
                    return self._store.get_job(job_id) is None
                p["plex_deleted"] = True
                self._store.put_job(
                    job.model_copy(update={"payload": p, "manual_retry_only": False, "last_reason": None})
                )

            all_hids = list(
                dict.fromkeys(
                    [
                        *(int(f["history_id"]) for f in verified_files if f.get("history_id") is not None),
                        *self._collect_gone_companion_histories(verified_files),
                    ]
                )
            )
            cleanup_roots = tuple(dict.fromkeys((*self._dl_roots(), *self._media_roots())))
            authorized_refs = frozenset((str(r[0]), str(r[1])) for r in p["torrent_refs"])
            try:
                sdel, rem_t, rdirs, dhids, extra_notes = self._cleanup.cleanup_release_sources(
                    specs=source_specs,
                    histories_to_delete=all_hids,
                    roots=cleanup_roots,
                    min_seeding_days=self.min_seeding_days,
                    fallback_transfer_ts=float(p["fallback_transfer_ts"]) or None,
                    authorized_torrents=authorized_refs,
                )
            except Exception as exc:  # noqa: BLE001
                cat = (
                    "downloader_offline"
                    if isinstance(exc, DownloaderQueryError)
                    else getattr(exc, "category", "disk_offline")
                )
                manual_only = not getattr(exc, "retryable", True)
                self._store.put_job(
                    job.model_copy(
                        update={
                            "retry_after": now + 600.0,
                            "manual_retry_only": manual_only,
                            "last_reason": str(exc),
                            "category": cat,
                        }
                    )
                )
                return False

            self._store.remove_job(job_id)
            self._record_release_activity(
                job,
                now,
                summary_sink,
                source_deleted=sdel,
                removed_torrents=rem_t,
                removed_dirs=rdirs,
                deleted_history_ids=dhids,
                kept_notes=["已通过 Plex 移除本地版本并保留 STRM", *extra_notes],
            )
            return True

    def _record_release_activity(
        self,
        job: PendingJob,
        now: float,
        summaries: Optional[_ReleaseSummaries],
        *,
        kept_notes: Sequence[str],
        source_deleted: Sequence[CleanupFileRecord] = (),
        removed_torrents: Sequence[Any] = (),
        removed_dirs: Sequence[str] = (),
        deleted_history_ids: Sequence[int] = (),
    ) -> None:
        p = job.payload
        gid, server = p["group_id"], p["server_name"]
        media_freed = int(p["media_freed_bytes"])
        # 多集共用同一文件时只统计一次。
        unique_media = {fold_name(f["local_mp_path"]): f for f in p["files"]}.values()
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
        poster = p.get("poster")
        if not poster and job.media_type in {"movie", "tv"}:
            poster = self._notifier.obtain_poster_url(p.get("guids") or (), job.media_type)
        act = RecentCleanupActivity(
            activity_id=f"req:release:{gid}",
            kind="release_local",
            title=job.title,
            year=job.year,
            media_type=job.media_type,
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
        entry = (act, p["guids"])
        if summaries is None:
            self._flush_cycle_summaries({server: [entry]})
        else:
            summaries.setdefault(server, []).append(entry)

    def process_due_jobs(self) -> None:
        now = float(self._clock())
        summaries: _ReleaseSummaries = {}
        try:
            for j in self._store.list_jobs(kinds=frozenset({"release_cleanup"})):
                if not j.manual_retry_only and j.retry_after <= now:
                    self.process_cleanup_job(j.job_id, summary_sink=summaries)
        finally:
            self._flush_cycle_summaries(summaries)
        for j in self._store.list_jobs(kinds=frozenset({"release_run"})):
            if not j.manual_retry_only and j.retry_after <= now:
                self.run_cycle(trigger="manual" if j.payload.get("trigger") == "manual" else "scheduled")

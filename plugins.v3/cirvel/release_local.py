"""
释放本地（只留 STRM）与媒体库附属文件共用清理模块。

边界约定（仅在本模块头声明一次）：
- 插件侧不访问网盘，不读取 STRM 内容，网盘文件可用性由 Cirvel 校验；
- 查询 Plex 全程只使用列表接口，不调用触发媒体分析的条目详情接口；
- 释放本地以种子为单位（无种子按单文件），每步落盘、重启续做，STRM 未确认存在绝不删源文件。
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.schemas.query import TransferHistoryFilter
from app.sdk.logging import logger
from app.sdk.queries import get_transfer_history, list_transfer_history

from .cleanup_executor import (
    RETRY_INTERVAL_SECONDS,
    CleanupExecutor,
    PermanentBlockError,
    RetryableStepError,
    build_history_snapshot,
    check_torrent_guard,
    dir_tree_has_media,
    extract_fileitem_meta,
    format_size,
    host_video_extensions,
    is_local_storage,
    is_strm_or_video,
    is_video_path,
    parse_optional_int,
    parse_transfer_date,
    query_transfer_history,
    rmdir_empty_torrent_dirs,
    sizes_match,
)
from .client import (
    SUPPORTED_SECTION_TYPES,
    CirvelHttpClient,
    PlexClientError,
    PlexMediaItemInfo,
    PlexServerEndpoint,
    fold_parts,
    is_relative_to,
    normalize_posix_path,
    path_parts,
)
from .cloud_delete import is_vlib_path
from .delete_sync import DeleteSyncManager, MediaKind
from .downloader_bridge import (
    DownloaderBridge,
    DownloaderInventory,
    DownloaderQueryError,
    TorrentFileEntry,
    TorrentSnapshot,
    effective_seeding_seconds,
)
from .schemas import (
    AttentionItem,
    CleanupFileRecord,
    CleanupTask,
    MediaTypeKind,
    PlexServerStatus,
    RecentCleanupActivity,
    ReleaseGroupFileSpec,
    ReleaseJob,
    ReleaseLocalStatus,
    ReleasePreviewData,
    ReleasePreviewGroup,
    ReleaseSmallConfirmItem,
    TaskFileItem,
    TaskHistoryItem,
)

DEFAULT_RELEASE_MIN_DAYS = 7
_CHECK_RESULT_MAX_AGE_SECONDS = 7200.0
_MAX_CONCURRENT_WAIT_PLEX = 5
_WAIT_PLEX_POLL_SECONDS = 5.0
_WAIT_PLEX_RESCAN_SECONDS = 120.0
_WAIT_ATTENTION_THRESHOLD_SECONDS = 600.0
_MOVE_MODES = frozenset({"move", "rclone_move"})
_NOTICE_PREFIXES = ("release_unsafe:", "release_unavail:", "release_nosize:")

# 媒体库文件夹内允许收拾的刮削、字幕与匹配附属文件（清空剧集目录时含 .plexmatch）。
_COMPANION_EXTS = frozenset({
    ".nfo", ".jpg", ".jpeg", ".png", ".webp", ".tbn", ".gif", ".bmp",
    ".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup", ".lrc", ".txt", ".xml", ".bif",
})
_COMPANION_EXACT_NAMES = frozenset({".plexmatch", ".ds_store", "thumbs.db", "desktop.ini"})


def _is_removable_companion_file(filename: str, video_exts: frozenset[str]) -> bool:
    if is_strm_or_video(filename, video_exts):
        return False
    low = filename.lower()
    return low in _COMPANION_EXACT_NAMES or PurePosixPath(low).suffix in _COMPANION_EXTS


def _unlink_companion_files(target_dir: str, *, video_exts: frozenset[str], only_matching_stem: Optional[str] = None) -> tuple[list[str], int]:
    removed: list[str] = []
    freed = 0
    stem_folded = unicodedata.normalize("NFC", only_matching_stem).casefold() if only_matching_stem else None
    try:
        entries = sorted(os.scandir(target_dir), key=lambda e: e.name)
    except OSError:
        return removed, freed

    for entry in entries:
        if not entry.is_file(follow_symlinks=False) or not _is_removable_companion_file(entry.name, video_exts):
            continue
        if stem_folded is not None:
            fn = unicodedata.normalize("NFC", entry.name).casefold()
            if not (fn.startswith(f"{stem_folded}.") or fn.startswith(f"{stem_folded}-")):
                continue
        try:
            st = os.lstat(entry.path)
            if not stat.S_ISREG(st.st_mode):
                continue
            os.unlink(entry.path)
            removed.append(normalize_posix_path(entry.path))
            if st.st_nlink <= 1:
                freed += st.st_size
        except OSError:
            continue
    return removed, freed


def cleanup_media_library_folder(
    media_file_path: str,
    *,
    media_kind: Optional[MediaKind],
    roots: Sequence[str],
    delete_sync: Optional[DeleteSyncManager] = None,
    direct_rmdir: bool = False,
) -> tuple[list[str], list[str], int]:
    """
    共用媒体库附属文件与空文件夹收拾。

    目录树内仍有其他视频或 .strm 时只删同名附属；整棵目录树已无媒体时删附属文件（含 .plexmatch），
    按 direct_rmdir 决定直接安全 rmdir 或交 delete_sync 等 Plex 扫完后再删。
    """
    norm_file = normalize_posix_path(media_file_path)
    if not norm_file:
        return [], [], 0
    folder = normalize_posix_path(PurePosixPath(norm_file).parent.as_posix())
    if not folder or folder == "/" or not os.path.isdir(folder):
        return [], [], 0

    matched_roots = [r for raw in roots if (r := normalize_posix_path(raw)) and r != "/" and is_relative_to(folder, r, strict=True)]
    if not matched_roots:
        return [], [], 0
    stop_root = max(matched_roots, key=lambda r: len(path_parts(r)))
    video_exts = host_video_extensions()

    if dir_tree_has_media(folder, video_exts):
        rem_files, freed = _unlink_companion_files(folder, video_exts=video_exts, only_matching_stem=PurePosixPath(norm_file).stem)
        return rem_files, [], freed

    removed_files, freed = _unlink_companion_files(folder, video_exts=video_exts)
    dirs_for_cleanup = [folder]
    if media_kind == "show":
        show_dir = normalize_posix_path(PurePosixPath(folder).parent.as_posix())
        if show_dir and show_dir != stop_root and is_relative_to(show_dir, stop_root, strict=True) and os.path.isdir(show_dir):
            if not dir_tree_has_media(show_dir, video_exts):
                sf, s_freed = _unlink_companion_files(show_dir, video_exts=video_exts)
                removed_files.extend(sf)
                freed += s_freed
                dirs_for_cleanup.append(show_dir)

    if direct_rmdir:
        return removed_files, rmdir_empty_torrent_dirs([f"{folder}/_placeholder"], stop_root), freed
    if delete_sync is not None:
        delete_sync.register_empty_dirs_for_cleanup(folder, dirs_for_cleanup, mp_root=stop_root, media_kind=media_kind)
    return removed_files, [], freed


def _record_media_type(raw_type: Any) -> Optional[MediaTypeKind]:
    low = str(raw_type or "").strip().lower()
    return "movie" if low in {"电影", "movie"} else ("tv" if low in {"电视剧", "show", "tv", "episode"} else None)


@dataclass(frozen=True, slots=True)
class _StrmRef:
    section_id: str
    section_type: str
    rating_key: str
    part_id: int
    part_file: str


@dataclass(frozen=True, slots=True)
class _LocalPartHit:
    section_id: str
    section_type: str
    rating_key: str
    part_file: str
    plex_dir: str
    size: Optional[int]
    guids: tuple[str, ...]
    show_guids: tuple[str, ...]
    season: Optional[int]
    episode: Optional[int]
    same_item_strm: Optional[_StrmRef]


@dataclass(slots=True)
class _RecordEntry:
    rec: Any
    dest: str
    dst_st: os.stat_result
    src: Optional[str]
    is_move: bool
    mtype: Optional[MediaTypeKind]
    section_type: str
    local_hit: _LocalPartHit
    strm_ref: _StrmRef
    srv: PlexServerStatus
    related: dict[tuple[str, str], TorrentSnapshot] = field(default_factory=dict)


@dataclass(slots=True)
class _CandidateGroup:
    group_id: str
    title: str
    year: Optional[int]
    media_type: Optional[MediaTypeKind]
    poster: Optional[str]
    server_id: str
    server_name: str
    seeding_seconds: Optional[float]
    torrent_names: list[str]
    estimated_freed_bytes: int
    files: list[ReleaseGroupFileSpec]

    def to_preview(self) -> ReleasePreviewGroup:
        return ReleasePreviewGroup(
            group_id=self.group_id, title=self.title, year=self.year, media_type=self.media_type, poster=self.poster,
            item_count=len(self.files), estimated_freed_bytes=self.estimated_freed_bytes,
            seeding_days=round(self.seeding_seconds / 86400.0, 2) if self.seeding_seconds is not None else None,
            torrent_names=list(self.torrent_names), files=[f.local_mp_path for f in self.files],
        )

    def to_contract_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "files": [{"strm_part_id": f.strm_part_id, "local_path": f.local_plex_path, "local_size": f.local_size} for f in self.files],
        }


class _PlexReleaseIndex:
    """流式过滤构建的单台 Plex 轻量索引：只留能对上本地记录的条目与分库 STRM 编号信息。"""

    def __init__(self, server: PlexServerStatus) -> None:
        self.server = server
        self._lib_locations: dict[str, tuple[str, ...]] = {
            lib.id: tuple(normalize_posix_path(loc) for loc in lib.locations if normalize_posix_path(loc))
            for lib in server.libraries
        }
        self._local_by_tail: dict[tuple[str, tuple[str, ...]], list[_LocalPartHit]] = {}
        self._strm_movies_by_guid: dict[str, _StrmRef] = {}
        self._strm_eps_by_show_guid: dict[tuple[str, int, int], _StrmRef] = {}
        self._strm_eps_by_ep_guid: dict[str, _StrmRef] = {}

    def ingest(
        self,
        item: PlexMediaItemInfo,
        *,
        wanted_movie_2: frozenset[tuple[str, ...]],
        wanted_show_3: frozenset[tuple[str, ...]],
        wanted_show_2: frozenset[tuple[str, ...]],
    ) -> None:
        same_strm: Optional[_StrmRef] = None
        for part in item.parts:
            if is_vlib_path(part.part_file) or not part.is_strm or part.part_id is None:
                continue
            ref = _StrmRef(item.section_id, item.section_type, item.rating_key, part.part_id, part.part_file)
            if same_strm is None:
                same_strm = ref
            if item.section_type == "movie":
                for g in item.guids:
                    self._strm_movies_by_guid.setdefault(g, ref)
            elif item.section_type == "show":
                for g in item.guids:
                    self._strm_eps_by_ep_guid.setdefault(g, ref)
                if item.season is not None and item.episode is not None:
                    for sg in item.show_guids:
                        self._strm_eps_by_show_guid.setdefault((sg, item.season, item.episode), ref)

        for part in item.parts:
            if part.is_strm or is_vlib_path(part.part_file):
                continue
            segs = path_parts(part.part_file)
            if len(segs) < 2:
                continue
            t2 = fold_parts(segs[-2:])
            t3 = fold_parts(segs[-3:]) if len(segs) >= 3 else ()
            matched_keys: list[tuple[str, tuple[str, ...]]] = []
            if item.section_type == "movie":
                if t2 in wanted_movie_2:
                    matched_keys.append(("movie", t2))
            else:
                if t3 and t3 in wanted_show_3:
                    matched_keys.append(("show", t3))
                if t2 in wanted_show_2:
                    matched_keys.append(("show", t2))
            if not matched_keys:
                continue
            hit = _LocalPartHit(
                section_id=item.section_id, section_type=item.section_type, rating_key=item.rating_key,
                part_file=part.part_file, plex_dir=part.plex_dir, size=part.size,
                guids=item.guids, show_guids=item.show_guids, season=item.season, episode=item.episode,
                same_item_strm=same_strm,
            )
            for key in matched_keys:
                self._local_by_tail.setdefault(key, []).append(hit)

    def _is_flat_show_part(self, hit: _LocalPartHit) -> bool:
        segs = path_parts(hit.part_file)
        return any(
            is_relative_to(hit.part_file, loc) and len(segs) - len(path_parts(loc)) == 2
            for loc in self._lib_locations.get(hit.section_id, ())
        )

    def find_local_and_strm(self, dest_mp_path: str, *, section_type: str, local_size: int) -> Optional[tuple[_LocalPartHit, _StrmRef]]:
        segs = path_parts(dest_mp_path)
        if len(segs) < 2:
            return None
        if section_type == "show" and len(segs) >= 3:
            cands = list(self._local_by_tail.get(("show", fold_parts(segs[-3:])), ()))
            if not cands:
                cands = [h for h in self._local_by_tail.get(("show", fold_parts(segs[-2:])), ()) if self._is_flat_show_part(h)]
        else:
            cands = list(self._local_by_tail.get((section_type, fold_parts(segs[-2:])), ()))

        matched = [h for h in cands if sizes_match(h.size, local_size)]
        if len(matched) != 1:
            return None
        local_hit = matched[0]
        if local_hit.same_item_strm is not None:
            return local_hit, local_hit.same_item_strm

        if section_type == "movie":
            for g in local_hit.guids:
                if (ref := self._strm_movies_by_guid.get(g)) is not None:
                    return local_hit, ref
        else:
            if local_hit.season is not None and local_hit.episode is not None:
                for sg in local_hit.show_guids:
                    if (ref := self._strm_eps_by_show_guid.get((sg, local_hit.season, local_hit.episode))) is not None:
                        return local_hit, ref
            for g in local_hit.guids:
                if (ref := self._strm_eps_by_ep_guid.get(g)) is not None:
                    return local_hit, ref
        return None


class ReleaseLocalManager:
    """释放本地核心管理器：条件评估、接口处理与四步持久化状态机。"""

    def __init__(
        self,
        *,
        http_client: CirvelHttpClient,
        downloader_bridge: DownloaderBridge,
        executor: CleanupExecutor,
        delete_sync: DeleteSyncManager,
        servers_provider: Callable[[], Sequence[PlexServerStatus]],
        endpoints_provider: Callable[[], dict[str, PlexServerEndpoint]],
        roots_provider: Callable[[], Sequence[str]],
        download_roots_provider: Callable[[], Sequence[str]],
        exclude_words_provider: Callable[[], Sequence[str]],
        is_non_main_feature_fn: Callable[[TorrentFileEntry, str, int, Sequence[str]], bool],
        resolve_source_and_torrents_fn: Callable[..., tuple[dict[tuple[str, str], TorrentSnapshot], dict[tuple[str, str], set[int]], dict[tuple[str, str], int], dict[str, int]]],
        build_cleanup_plan_parts_fn: Callable[..., tuple[list[TaskFileItem], list[Any], list[TaskHistoryItem]]],
        list_history_fn: Callable[..., Any] = list_transfer_history,
        get_history_fn: Callable[[int], Any] = get_transfer_history,
        save_state: Callable[[dict[str, Any]], None] = lambda _: None,
        wake_worker: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client = http_client
        self._downloaders = downloader_bridge
        self._executor = executor
        self._delete_sync = delete_sync
        self._servers_provider = servers_provider
        self._endpoints_provider = endpoints_provider
        self._roots_provider = roots_provider
        self._download_roots_provider = download_roots_provider
        self._exclude_words_provider = exclude_words_provider
        self._is_non_main_feature_fn = is_non_main_feature_fn
        self._resolve_source_and_torrents_fn = resolve_source_and_torrents_fn
        self._build_cleanup_plan_parts_fn = build_cleanup_plan_parts_fn
        self._list_history_fn = list_history_fn
        self._get_history_fn = get_history_fn
        self._save_state = save_state
        self._wake_worker = wake_worker
        self._clock = clock

        self._lock = threading.RLock()
        self._job_exec_lock = threading.Lock()
        self._enabled = False
        self._confirmed = False
        self._min_seeding_days = DEFAULT_RELEASE_MIN_DAYS
        self._active_jobs: dict[str, ReleaseJob] = {}
        self._small_confirm_items: dict[str, ReleaseSmallConfirmItem] = {}
        self._confirmed_small_groups: dict[str, dict[str, int]] = {}
        self._kept_local_groups: set[str] = set()
        self._cached_groups: dict[str, _CandidateGroup] = {}

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def confirmed(self) -> bool:
        with self._lock:
            return self._confirmed

    @property
    def min_seeding_days(self) -> int:
        with self._lock:
            return self._min_seeding_days

    def _min_seeding_seconds(self) -> float:
        with self._lock:
            return float(self._min_seeding_days) * 86400.0

    def configure(self, *, enabled: bool, min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            self._min_seeding_days = max(0, int(min_seeding_days))

    def load_persisted(self, raw: Any) -> None:
        if not isinstance(raw, dict):
            return
        jobs: dict[str, ReleaseJob] = {}
        for item in raw.get("active_jobs") or ():
            if isinstance(item, dict):
                try:
                    j = ReleaseJob.model_validate(item)
                    jobs[j.job_id] = j
                except Exception:  # noqa: BLE001
                    continue
        smalls: dict[str, ReleaseSmallConfirmItem] = {}
        for item in raw.get("small_confirm_items") or ():
            if isinstance(item, dict):
                try:
                    s = ReleaseSmallConfirmItem.model_validate(item)
                    smalls[s.group_id] = s
                except Exception:  # noqa: BLE001
                    continue
        conf_small: dict[str, dict[str, int]] = {}
        if isinstance(raw_cs := raw.get("confirmed_small_groups"), dict):
            for gid, mp in raw_cs.items():
                if isinstance(gid, str) and isinstance(mp, dict):
                    conf_small[gid] = {str(k): int(v) for k, v in mp.items() if isinstance(v, int)}
        kept = {str(x) for x in (raw.get("kept_local_groups") or ()) if isinstance(x, str) and x}
        with self._lock:
            self._confirmed = bool(raw.get("confirmed", False))
            self._active_jobs = jobs
            self._small_confirm_items = smalls
            self._confirmed_small_groups = conf_small
            self._kept_local_groups = kept

    def _persist_locked(self) -> None:
        self._save_state({
            "confirmed": self._confirmed,
            "active_jobs": [j.model_dump(mode="json") for j in self._active_jobs.values()],
            "small_confirm_items": [s.model_dump(mode="json") for s in self._small_confirm_items.values()],
            "confirmed_small_groups": dict(self._confirmed_small_groups),
            "kept_local_groups": sorted(self._kept_local_groups),
        })

    def get_status(self) -> ReleaseLocalStatus:
        with self._lock:
            return ReleaseLocalStatus(
                enabled=self._enabled, confirmed=self._confirmed, min_seeding_days=self._min_seeding_days,
                active_jobs=sorted((j.model_copy(deep=True) for j in self._active_jobs.values()), key=lambda x: x.created_at),
                small_confirm_items=sorted((s.model_copy(deep=True) for s in self._small_confirm_items.values()), key=lambda x: x.created_at, reverse=True),
            )

    def _active_wait_plex_count_locked(self) -> int:
        return sum(1 for j in self._active_jobs.values() if j.phase == "wait_plex" and not j.strm_missing_paused)

    def attention_items(self) -> list[AttentionItem]:
        now = self._clock()
        out: list[AttentionItem] = []
        with self._lock:
            for item in self._small_confirm_items.values():
                out.append(AttentionItem(
                    item_id=f"release_small:{item.group_id}", title=item.title, category="release_confirm",
                    reason=item.reason, size=item.local_size, retryable=False, created_at=item.created_at,
                ))
            for job in self._active_jobs.values():
                if not job.last_error or (job.phase == "delete_media" and not any(f.media_deleted for f in job.files)):
                    continue
                if not job.strm_missing_paused and job.wait_started_at is not None and (now - job.wait_started_at) < _WAIT_ATTENTION_THRESHOLD_SECONDS:
                    continue
                out.append(AttentionItem(
                    item_id=f"release_job:{job.job_id}", title=job.title, category="manual_check",
                    reason=job.last_error, retryable=True, created_at=job.created_at,
                ))
        return out

    def has_pending_jobs(self) -> bool:
        with self._lock:
            return self._enabled and bool(self._active_jobs)

    def next_wait_seconds(self) -> Optional[float]:
        now = self._clock()
        with self._lock:
            if not self._enabled or not self._active_jobs:
                return None
            slots_full = self._active_wait_plex_count_locked() >= _MAX_CONCURRENT_WAIT_PLEX
            waits = [
                max(0.0, j.retry_after - now)
                for j in self._active_jobs.values()
                if not (slots_full and j.phase == "delete_media" and not any(f.media_deleted for f in j.files))
            ]
            return min(waits) if waits else None

    def _clear_group_notices(self, group_id: str) -> None:
        for prefix in _NOTICE_PREFIXES:
            self._executor.clear_attention(f"{prefix}{group_id}")

    def confirm_initial_list(self, keep_local_group_ids: Sequence[str] = ()) -> ReleaseLocalStatus:
        cleaned = [gid.strip() for gid in keep_local_group_ids if isinstance(gid, str) and gid.strip()]
        with self._lock:
            self._confirmed = True
            for gid in cleaned:
                self._kept_local_groups.add(gid)
                self._small_confirm_items.pop(gid, None)
                self._confirmed_small_groups.pop(gid, None)
                self._cached_groups.pop(gid, None)
            self._persist_locked()
        for gid in cleaned:
            self._clear_group_notices(gid)
        return self.get_status()

    def decide_small_group(self, group_id: str, action: Literal["force_release", "keep_local"]) -> bool:
        gid = group_id.strip().removeprefix("release_small:")
        if not gid:
            return False
        with self._lock:
            item = self._small_confirm_items.pop(gid, None)
            if item is None:
                return False
            if action == "force_release":
                self._confirmed_small_groups[gid] = dict(item.strm_sizes)
                self._kept_local_groups.discard(gid)
            else:
                self._kept_local_groups.add(gid)
                self._confirmed_small_groups.pop(gid, None)
                self._cached_groups.pop(gid, None)
            self._persist_locked()
            return True

    def ignore_item(self, item_id: str) -> bool:
        """忽略释放本地的任意「需要处理」项，等同将该组记为保留本地，不再反复提示。"""
        raw = item_id.strip()
        if raw.startswith("release_small:"):
            return self.decide_small_group(raw, "keep_local")
        for prefix in _NOTICE_PREFIXES:
            if raw.startswith(prefix):
                gid = raw.removeprefix(prefix)
                if not gid:
                    return False
                with self._lock:
                    self._kept_local_groups.add(gid)
                    self._cached_groups.pop(gid, None)
                    self._persist_locked()
                self._executor.clear_attention(raw)
                return True
        if raw.startswith("release_job:"):
            jid = raw.removeprefix("release_job:")
            with self._lock:
                job = self._active_jobs.pop(jid, None)
                if job is None:
                    return False
                self._kept_local_groups.add(job.group_id)
                self._cached_groups.pop(job.group_id, None)
                self._persist_locked()
            for tid in job.source_cleanup_task_ids:
                self._executor.ignore_task(tid)
            return True
        return False

    def retry_item_now(self, item_id: str) -> bool:
        """立即唤醒卡住的释放任务及其关联清理任务。"""
        raw = item_id.strip()
        target_jid = raw.removeprefix("release_job:") if raw.startswith("release_job:") else None
        task_ids: list[str] = []
        found = False
        with self._lock:
            for jid, job in list(self._active_jobs.items()):
                if jid == target_jid or raw in job.source_cleanup_task_ids:
                    self._active_jobs[jid] = job.model_copy(update={"retry_after": 0.0})
                    task_ids.extend(job.source_cleanup_task_ids)
                    found = True
            if found:
                self._persist_locked()
        for tid in task_ids:
            self._executor.retry_task_now(tid)
        if found:
            self._wake_worker()
        return found

    def _build_plex_index(
        self,
        srv: PlexServerStatus,
        *,
        wanted_movie_2: frozenset[tuple[str, ...]],
        wanted_show_3: frozenset[tuple[str, ...]],
        wanted_show_2: frozenset[tuple[str, ...]],
    ) -> Optional[_PlexReleaseIndex]:
        ep = self._endpoints_provider().get(srv.name)
        if ep is None or not srv.server_id:
            return None
        index = _PlexReleaseIndex(srv)
        for lib in srv.libraries:
            if lib.type not in SUPPORTED_SECTION_TYPES:
                continue
            try:
                for item in self._client.iter_section_media_items(ep, lib.id, lib.type):
                    index.ingest(item, wanted_movie_2=wanted_movie_2, wanted_show_3=wanted_show_3, wanted_show_2=wanted_show_2)
            except PlexClientError as exc:
                logger.warning(f"Cirvel 读取 Plex「{srv.name}」媒体库「{lib.title}」列表失败：{exc}")
                return None
        return index

    def _evaluate_for_servers(self, target_server_uuid: Optional[str] = None) -> tuple[list[_CandidateGroup], list[str]]:
        """先对整理记录与 Plex 筛出存在 STRM 的条目，再按种子分组核对做种时长与完整性。"""
        now = self._clock()
        min_secs = self._min_seeding_seconds()
        skipped_notes: list[str] = []

        servers = [s for s in self._servers_provider() if s.server_id and (target_server_uuid is None or s.server_id == target_server_uuid)]
        if not servers:
            return [], ["尚未检测到可用的 Plex 服务器"]

        # 1. 先查本地成功整理记录，提取待查路径尾段以流式过滤 Plex 列表。
        latest_by_dest: dict[str, Any] = {}
        for rec in query_transfer_history(self._list_history_fn, TransferHistoryFilter(status=True)):
            if rec.status is True and is_local_storage(rec.dest_storage) and (d := normalize_posix_path(str(rec.dest or ""))):
                latest_by_dest.setdefault(d, rec)

        raw_records: list[tuple[Any, str, os.stat_result, Optional[str], bool, Optional[MediaTypeKind], str]] = []
        movie_2: set[tuple[str, ...]] = set()
        show_3: set[tuple[str, ...]] = set()
        show_2: set[tuple[str, ...]] = set()
        for dest_norm, rec in latest_by_dest.items():
            is_move = str(rec.mode or "").strip().lower() in _MOVE_MODES
            src_norm = normalize_posix_path(str(rec.src or "")) or None
            if not is_move and (not src_norm or not is_local_storage(rec.src_storage)):
                continue
            try:
                dst_st = os.lstat(dest_norm)
            except OSError:
                continue
            if not stat.S_ISREG(dst_st.st_mode):
                continue
            segs = path_parts(dest_norm)
            if len(segs) < 2:
                continue
            mtype = _record_media_type(rec.type)
            sec_type = "show" if mtype == "tv" else "movie"
            if sec_type == "movie":
                movie_2.add(fold_parts(segs[-2:]))
            else:
                show_2.add(fold_parts(segs[-2:]))
                if len(segs) >= 3:
                    show_3.add(fold_parts(segs[-3:]))
            raw_records.append((rec, dest_norm, dst_st, src_norm, is_move, mtype, sec_type))

        if not raw_records:
            self._replace_cached_groups([], target_server_uuid)
            return [], []

        # 2. 流式扫 Plex，仅保留命中的本地条目与 STRM 编号，无 STRM 的记录直接跳过不找种子。
        f_m2, f_s3, f_s2 = frozenset(movie_2), frozenset(show_3), frozenset(show_2)
        plex_indexes: list[_PlexReleaseIndex] = []
        for srv in servers:
            if (idx := self._build_plex_index(srv, wanted_movie_2=f_m2, wanted_show_3=f_s3, wanted_show_2=f_s2)) is None:
                skipped_notes.append(f"暂时无法完整读取 Plex「{srv.name}」的媒体库列表")
            else:
                plex_indexes.append(idx)
        if not plex_indexes:
            return [], skipped_notes

        strm_entries: dict[int, _RecordEntry] = {}
        for rec, dest_norm, dst_st, src_norm, is_move, mtype, sec_type in raw_records:
            for pidx in plex_indexes:
                if (pm := pidx.find_local_and_strm(dest_norm, section_type=sec_type, local_size=dst_st.st_size)) is not None:
                    strm_entries[int(rec.id)] = _RecordEntry(
                        rec=rec, dest=dest_norm, dst_st=dst_st, src=src_norm, is_move=is_move,
                        mtype=mtype, section_type=sec_type, local_hit=pm[0], strm_ref=pm[1], srv=pidx.server,
                    )
                    break

        if not strm_entries:
            self._replace_cached_groups([], target_server_uuid)
            return [], skipped_notes

        # 3. 仅对有 STRM 版本的非移动记录巡检下载器与认种。
        inventory: Optional[DownloaderInventory] = None
        any_dl_unavailable = False
        if any(not e.is_move and e.src for e in strm_entries.values()):
            try:
                inventory = self._downloaders.inspect_all()
                if inventory.unavailable_downloaders:
                    any_dl_unavailable = True
                    skipped_notes.append(f"下载器（{'、'.join(sorted(inventory.unavailable_downloaders))}）离线，带种子的条目暂不评估释放")
            except DownloaderQueryError as exc:
                any_dl_unavailable = True
                skipped_notes.append(str(exc))

        dl_roots = tuple(self._download_roots_provider())
        torrent_to_hids: dict[tuple[str, str], set[int]] = {}
        torrent_objs: dict[tuple[str, str], TorrentSnapshot] = {}
        single_hids: list[int] = []

        for hid, entry in strm_entries.items():
            if not entry.is_move and entry.src:
                if any_dl_unavailable or inventory is None:
                    continue
                rec = entry.rec
                src_sz, src_dev, _ = extract_fileitem_meta(rec.src_fileitem)
                try:
                    matched_t, _, _, _ = self._resolve_source_and_torrents_fn(
                        inventory,
                        src_path=entry.src,
                        rec_dl=str(rec.downloader or "").strip() or None,
                        rec_hash=str(rec.download_hash or "").strip().lower() or None,
                        src_exp_sz=src_sz or entry.dst_st.st_size,
                        src_dev=src_dev,
                        roots=dl_roots,
                    )
                except (DownloaderQueryError, RetryableStepError, PermanentBlockError):
                    continue
                entry.related = matched_t
                if matched_t:
                    for tk, tobj in matched_t.items():
                        torrent_objs[tk] = tobj
                        torrent_to_hids.setdefault(tk, set()).add(hid)
                    continue
            single_hids.append(hid)

        # 4. 并查集按共享种子分组，整季包要求全部选中正片全有记录与 STRM。
        parent_map = {tk: tk for tk in torrent_objs}

        def find_root(x: tuple[str, str]) -> tuple[str, str]:
            while parent_map[x] != x:
                parent_map[x] = parent_map[parent_map[x]]
                x = parent_map[x]
            return x

        for entry in strm_entries.values():
            tkeys = list(entry.related.keys())
            for other in tkeys[1:]:
                ra, rb = find_root(tkeys[0]), find_root(other)
                if ra != rb:
                    parent_map[rb] = ra

        comp_torrents: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for tk in torrent_objs:
            comp_torrents.setdefault(find_root(tk), []).append(tk)

        with self._lock:
            excluded_gids = {j.group_id for j in self._active_jobs.values()} | self._kept_local_groups | set(self._small_confirm_items)

        protected = self._executor.protected_tags_folded
        video_exts = host_video_extensions()
        exclude_words = tuple(self._exclude_words_provider())
        results: list[_CandidateGroup] = []

        for tkeys in comp_torrents.values():
            tkeys_sorted = sorted(tkeys)
            group_id = f"torrent:{hashlib.sha1('|'.join(f'{d}:{h}' for d, h in tkeys_sorted).encode()).hexdigest()[:12]}"
            if group_id in excluded_gids or inventory is None:
                continue

            torrents = [torrent_objs[tk] for tk in tkeys_sorted]
            min_group_seeding: Optional[float] = None
            for t in torrents:
                try:
                    check_torrent_guard(t, protected_tags_folded=protected)
                except Exception:  # noqa: BLE001
                    min_group_seeding = None
                    break
                if t.is_downloading or (s_sec := effective_seeding_seconds(t, now=now)) is None or s_sec < min_secs:
                    min_group_seeding = None
                    break
                min_group_seeding = s_sec if min_group_seeding is None else min(min_group_seeding, s_sec)
            if min_group_seeding is None:
                continue

            group_hids = sorted({h for tk in tkeys_sorted for h in torrent_to_hids.get(tk, ())})
            group_entries = [strm_entries[h] for h in group_hids]
            if not group_entries or len({e.srv.server_id for e in group_entries}) != 1:
                continue
            if not self._torrent_pack_fully_covered(torrents, group_entries, inventory, video_exts, exclude_words):
                continue

            results.append(self._build_candidate_group(
                group_id=group_id, entries=group_entries, torrents=torrents,
                seeding_seconds=min_group_seeding, inventory=inventory,
            ))

        for hid in single_hids:
            group_id = f"single:{hid}"
            if group_id in excluded_gids:
                continue
            entry = strm_entries[hid]
            rec_ts = parse_transfer_date(entry.rec.date)
            if rec_ts is None or (now - rec_ts) < min_secs:
                continue
            results.append(self._build_candidate_group(
                group_id=group_id, entries=[entry], torrents=(),
                seeding_seconds=now - rec_ts, inventory=inventory,
            ))

        self._replace_cached_groups(results, target_server_uuid)
        return results, skipped_notes

    def _build_candidate_group(
        self,
        *,
        group_id: str,
        entries: Sequence[_RecordEntry],
        torrents: Sequence[TorrentSnapshot],
        seeding_seconds: float,
        inventory: Optional[DownloaderInventory],
    ) -> _CandidateGroup:
        specs = [self._make_file_spec(e) for e in entries]
        head = entries[0]
        return _CandidateGroup(
            group_id=group_id,
            title=str(head.rec.title or "").strip() or PurePosixPath(head.dest).stem,
            year=parse_optional_int(head.rec.year), media_type=head.mtype,
            poster=str(head.rec.image or "").strip() or None,
            server_id=specs[0].plex_server_id, server_name=specs[0].plex_server_name,
            seeding_seconds=seeding_seconds, torrent_names=[t.name or t.hash for t in torrents],
            estimated_freed_bytes=self._estimate_freed_bytes(entries, torrents, inventory),
            files=specs,
        )

    def _replace_cached_groups(self, results: Sequence[_CandidateGroup], target_server_uuid: Optional[str]) -> None:
        with self._lock:
            if target_server_uuid is None:
                self._cached_groups = {g.group_id: g for g in results}
            else:
                kept = {gid: g for gid, g in self._cached_groups.items() if g.server_id != target_server_uuid}
                for g in results:
                    kept[g.group_id] = g
                self._cached_groups = kept

    def _torrent_pack_fully_covered(
        self,
        torrents: Sequence[TorrentSnapshot],
        entries: Sequence[_RecordEntry],
        inventory: DownloaderInventory,
        video_exts: frozenset[str],
        exclude_words: Sequence[str],
    ) -> bool:
        """整季包中每个选中正片都必须对应到本组已找到 STRM 的整理记录，缺一集整包不动。"""
        covered_paths: set[str] = set()
        covered_inodes: set[tuple[int, int]] = set()
        for e in entries:
            if e.src:
                covered_paths.add(e.src)
                try:
                    sst = os.lstat(e.src)
                    if stat.S_ISREG(sst.st_mode):
                        covered_inodes.add((sst.st_dev, sst.st_ino))
                except OSError:
                    pass

        for t in torrents:
            try:
                t_files = inventory.get_files(t)
            except DownloaderQueryError:
                return False
            ref_sz = max((f.size for f in t_files if f.wanted and is_video_path(f.raw_name, video_exts)), default=0)
            main_videos = [
                f for f in t_files
                if f.wanted and is_video_path(f.raw_name, video_exts)
                and not self._is_non_main_feature_fn(f, t.name, ref_sz, exclude_words)
            ]
            if not main_videos:
                return False
            for mv in main_videos:
                if not mv.mapped_path:
                    return False
                if mv.mapped_path in covered_paths:
                    continue
                try:
                    mst = os.lstat(mv.mapped_path)
                    if stat.S_ISREG(mst.st_mode) and (mst.st_dev, mst.st_ino) in covered_inodes:
                        continue
                except OSError:
                    pass
                if any(
                    e.src and e.src.endswith("/" + mv.canonical_rel_path.lstrip("/"))
                    and sizes_match(extract_fileitem_meta(e.rec.src_fileitem)[0] or e.dst_st.st_size, mv.size)
                    for e in entries
                ):
                    continue
                return False
        return True

    @staticmethod
    def _make_file_spec(entry: _RecordEntry) -> ReleaseGroupFileSpec:
        rec, lh, sr = entry.rec, entry.local_hit, entry.strm_ref
        title = str(rec.title or "").strip() or PurePosixPath(entry.dest).stem
        if rec.seasons or rec.episodes:
            title = f"{title} {rec.seasons or ''}{rec.episodes or ''}".strip()
        return ReleaseGroupFileSpec(
            history_id=int(rec.id), title=title, local_mp_path=entry.dest, local_plex_path=lh.part_file,
            local_size=entry.dst_st.st_size, src_path=None if entry.is_move else entry.src,
            src_storage=str(rec.src_storage or "local").strip() or "local", mode=str(rec.mode or "link").strip(),
            downloader=str(rec.downloader or "").strip() or None,
            download_hash=str(rec.download_hash or "").strip().lower() or None,
            plex_server_name=entry.srv.name, plex_server_id=entry.srv.server_id or "",
            local_section_id=lh.section_id, local_section_type=lh.section_type,
            local_rating_key=lh.rating_key, local_plex_dir=lh.plex_dir,
            strm_section_id=sr.section_id, strm_section_type=sr.section_type,
            strm_rating_key=sr.rating_key, strm_part_id=sr.part_id, strm_path=sr.part_file,
        )

    @staticmethod
    def _estimate_freed_bytes(entries: Sequence[_RecordEntry], torrents: Sequence[TorrentSnapshot], inventory: Optional[DownloaderInventory]) -> int:
        seen_inodes: set[tuple[int, int]] = set()
        total = 0

        def add_path(p: Optional[str]) -> None:
            nonlocal total
            if not p:
                return
            try:
                st = os.lstat(p)
            except OSError:
                return
            if stat.S_ISREG(st.st_mode) and (ino := (st.st_dev, st.st_ino)) not in seen_inodes:
                seen_inodes.add(ino)
                total += st.st_size

        for e in entries:
            add_path(e.dest)
            if not e.is_move:
                add_path(e.src)
        if inventory is not None:
            for t in torrents:
                try:
                    for f in inventory.get_files(t):
                        add_path(f.mapped_path)
                except DownloaderQueryError:
                    continue
        return total

    def preview_candidates(self) -> ReleasePreviewData:
        groups, notes = self._evaluate_for_servers(None)
        previews = [g.to_preview() for g in groups]
        return ReleasePreviewData(
            enabled=self.enabled, confirmed=self.confirmed, min_seeding_days=self.min_seeding_days,
            total_groups=len(previews), total_estimated_freed_bytes=sum(g.estimated_freed_bytes for g in previews),
            groups=previews, skipped_notes=notes,
        )

    def build_release_list(self, server_uuid: str) -> dict[str, Any]:
        if not self.enabled or not self.confirmed or not server_uuid:
            return {"groups": []}
        groups, _ = self._evaluate_for_servers(server_uuid)
        return {"groups": [g.to_contract_dict() for g in groups]}

    def handle_release_result(
        self,
        *,
        server_uuid: str,
        group_id: str,
        checked_at: int,
        files_result: Sequence[dict[str, Any]],
    ) -> tuple[int, dict[str, Any]]:
        if not self.enabled or not self.confirmed:
            return 200, {"status": "ignored", "reason": "release_local_disabled"}

        now = self._clock()
        if (now - float(checked_at)) > _CHECK_RESULT_MAX_AGE_SECONDS:
            return 200, {"status": "ignored", "reason": "stale_check"}

        with self._lock:
            if any(j.group_id == group_id for j in self._active_jobs.values()):
                return 200, {"status": "duplicate"}
            if group_id in self._kept_local_groups:
                return 200, {"status": "ignored", "reason": "kept_local"}
            group = self._cached_groups.get(group_id)

        if group is None:
            groups, _ = self._evaluate_for_servers(server_uuid)
            group = next((g for g in groups if g.group_id == group_id), None)
        if group is None or group.server_id != server_uuid:
            return 200, {"status": "ignored", "reason": "group_not_found"}

        by_part_id = {int(item["strm_part_id"]): item for item in files_result}
        non_ok = {
            "unknown" if (res := by_part_id.get(f.strm_part_id)) is None else str(res["status"])
            for f in group.files
            if by_part_id.get(f.strm_part_id) is None or by_part_id[f.strm_part_id]["status"] != "ok"
        }
        if non_ok:
            if "unsafe" in non_ok:
                self._executor.add_attention(
                    item_id=f"release_unsafe:{group_id}", title=group.title, category="manual_check",
                    reason="STRM 指向的文件和正要删的本地文件在同一块盘或是同一份，已停止释放，请核对 STRM 配置", retryable=False,
                )
            elif "unavailable" in non_ok:
                self._executor.add_attention(
                    item_id=f"release_unavail:{group_id}", title=group.title, category="manual_check",
                    reason="网盘上的 STRM 暂时打不开或文件已不存在，未释放本地文件", retryable=False,
                )
            return 200, {"status": "skipped", "reasons": sorted(non_ok)}

        total_local = total_cloud = 0
        smaller = False
        strm_sizes: dict[str, int] = {}
        updated_files: list[ReleaseGroupFileSpec] = []
        for f in group.files:
            csize = by_part_id[f.strm_part_id].get("size")
            if not isinstance(csize, int) or isinstance(csize, bool) or csize < 0:
                self._executor.add_attention(
                    item_id=f"release_nosize:{group_id}", title=group.title, category="manual_check",
                    reason="网盘未返回有效文件大小，无法确认是否完整，未释放本地文件", retryable=False,
                )
                return 200, {"status": "skipped", "reason": "missing_cloud_size"}
            total_local += f.local_size
            total_cloud += csize
            strm_sizes[str(f.strm_part_id)] = csize
            if csize < f.local_size:
                smaller = True
            updated_files.append(f.model_copy(update={"cloud_checked_size": csize}))

        self._clear_group_notices(group_id)
        with self._lock:
            if smaller and self._confirmed_small_groups.get(group_id) != strm_sizes:
                self._small_confirm_items[group_id] = ReleaseSmallConfirmItem(
                    group_id=group_id, title=group.title, year=group.year, media_type=group.media_type, poster=group.poster,
                    local_size=total_local, cloud_size=total_cloud, checked_at=checked_at, strm_sizes=strm_sizes,
                    reason=f"网盘版本（{format_size(total_cloud)}）比本地文件（{format_size(total_local)}）小，确认后再释放本地文件",
                    created_at=now,
                )
                self._persist_locked()
                return 200, {"status": "needs_confirmation"}

            job = ReleaseJob(
                job_id=f"rel:{group_id}:{int(now * 1000)}", group_id=group_id, title=group.title, year=group.year,
                media_type=group.media_type, poster=group.poster, server_id=group.server_id, server_name=group.server_name,
                checked_at=checked_at, created_at=now, phase="delete_media", files=updated_files,
            )
            self._active_jobs[job.job_id] = job
            self._cached_groups.pop(group_id, None)
            self._confirmed_small_groups.pop(group_id, None)
            self._small_confirm_items.pop(group_id, None)
            self._persist_locked()

        self._wake_worker()
        return 200, {"status": "accepted", "job_id": job.job_id}

    def _save_job(self, job: ReleaseJob) -> bool:
        with self._lock:
            if job.job_id not in self._active_jobs:
                return False
            self._active_jobs[job.job_id] = job
            self._persist_locked()
            return True

    def _drop_job_quietly(self, job: ReleaseJob, reason: str) -> None:
        """尚未动手前条件不再满足时只记日志并移除任务，等待下小时自动重查，不打扰用户。"""
        logger.info(f"Cirvel 释放本地「{job.title}」本次取消，下小时重查：{reason}")
        with self._lock:
            self._active_jobs.pop(job.job_id, None)
            self._persist_locked()

    def _finish_job(self, job: ReleaseJob, *, activity: Optional[RecentCleanupActivity] = None) -> None:
        with self._lock:
            self._active_jobs.pop(job.job_id, None)
            self._persist_locked()
        if activity is not None:
            self._executor.add_recent(activity)

    def _finish_job_stopped(self, job: ReleaseJob) -> None:
        self._finish_job(job, activity=RecentCleanupActivity(
            activity_id=f"req:release:{job.group_id}", kind="release_local", title=job.title, year=job.year,
            media_type=job.media_type, poster=job.poster, item_count=len(job.files),
            counted_item_keys=[f"rel:{job.group_id}:{i}" for i in range(len(job.files))],
            summary="已停止释放本地，源文件与种子仍保留", kept_notes=["已停止释放本地，源文件与种子仍保留"],
            completed_at=self._clock(),
        ))

    def _reverify_before_delete(self, job: ReleaseJob, get_inv: Callable[[], DownloaderInventory]) -> Optional[str]:
        now = self._clock()
        if (now - float(job.checked_at)) > _CHECK_RESULT_MAX_AGE_SECONDS:
            return "网盘校验结果已超过 2 小时"
        for f in job.files:
            rec = self._get_history_fn(f.history_id)
            if rec is None or rec.status is not True or normalize_posix_path(str(rec.dest or "")) != f.local_mp_path:
                return "整理记录已发生变化"
            try:
                st = os.lstat(f.local_mp_path)
            except OSError:
                return "本地媒体库文件已不存在"
            if not stat.S_ISREG(st.st_mode) or st.st_size != f.local_size:
                return "本地媒体库文件大小已变化"

        if any(f.src_path for f in job.files):
            try:
                inventory = get_inv()
            except DownloaderQueryError as exc:
                return str(exc)
            if inventory.unavailable_downloaders:
                return "有下载器暂时离线"
            protected = self._executor.protected_tags_folded
            min_secs = self._min_seeding_seconds()
            dl_roots = tuple(self._download_roots_provider())
            for f in job.files:
                if not f.src_path:
                    continue
                try:
                    matched, _, _, _ = self._resolve_source_and_torrents_fn(
                        inventory, src_path=f.src_path, rec_dl=f.downloader, rec_hash=f.download_hash,
                        src_exp_sz=f.local_size, roots=dl_roots,
                    )
                except (DownloaderQueryError, RetryableStepError, PermanentBlockError) as exc:
                    return str(exc)
                for t in matched.values():
                    try:
                        check_torrent_guard(t, protected_tags_folded=protected)
                    except Exception as exc:  # noqa: BLE001
                        return str(exc)
                    if t.is_downloading or (s_sec := effective_seeding_seconds(t, now=now)) is None or s_sec < min_secs:
                        return f"种子「{t.name}」不再满足做种条件"
        return None

    def _verify_plex_parts(self, job: ReleaseJob, *, require_local_gone: bool) -> tuple[Literal["ok", "waiting", "strm_missing", "error"], str]:
        ep = self._endpoints_provider().get(job.server_name)
        if ep is None:
            return "error", f"暂时找不到 Plex「{job.server_name}」的连接配置"

        by_sec: dict[tuple[str, str], set[str]] = {}
        for f in job.files:
            by_sec.setdefault((f.local_section_id, f.local_section_type), set()).add(f.local_rating_key)
            by_sec.setdefault((f.strm_section_id, f.strm_section_type), set()).add(f.strm_rating_key)

        fetched: dict[tuple[str, str], PlexMediaItemInfo] = {}
        try:
            for (sec_id, sec_type), rks in by_sec.items():
                for rk, info in self._client.fetch_section_items_media_info(ep, sec_id, sec_type, sorted(rks)).items():
                    fetched[(sec_id, rk)] = info
        except PlexClientError as exc:
            return "error", f"查询 Plex 条目状态失败：{exc}"

        # 已删掉本地媒体后，若 STRM 短暂消失曾被 Plex 清掉旧条目并重新扫回，Plex 会分配新 ratingKey；
        # 此时在原 STRM 媒体库按精确 STRM 路径兜底核对，避免永久卡死，同时仍严格确认本地路径已移除。
        missing_strm_secs: dict[tuple[str, str], set[str]] = {}
        if any(f.media_deleted for f in job.files):
            for f in job.files:
                strm_item = fetched.get((f.strm_section_id, f.strm_rating_key))
                if strm_item is None or not any(
                    p.is_strm and (p.part_id == f.strm_part_id or p.part_file == f.strm_path)
                    for p in strm_item.parts
                ):
                    missing_strm_secs.setdefault((f.strm_section_id, f.strm_section_type), set()).add(f.strm_path)

        fallback_strm: dict[tuple[str, str], tuple[str, Optional[int]]] = {}
        fallback_local_present: set[tuple[str, str]] = set()
        if missing_strm_secs:
            wanted_local_by_sec: dict[tuple[str, str], set[str]] = {}
            if require_local_gone:
                for f in job.files:
                    if (f.local_section_id, f.local_section_type) in missing_strm_secs:
                        wanted_local_by_sec.setdefault((f.local_section_id, f.local_section_type), set()).add(f.local_plex_path)
            try:
                for (sec_id, sec_type), wanted_strms in missing_strm_secs.items():
                    wanted_locals = wanted_local_by_sec.get((sec_id, sec_type), set())
                    for item in self._client.iter_section_media_items(ep, sec_id, sec_type, include_guids=False):
                        for p in item.parts:
                            if p.is_strm and p.part_file in wanted_strms:
                                fallback_strm.setdefault((sec_id, p.part_file), (item.rating_key, p.part_id))
                            if wanted_locals and p.part_file in wanted_locals:
                                fallback_local_present.add((sec_id, p.part_file))
            except PlexClientError as exc:
                return "error", f"查询 Plex 条目状态失败：{exc}"

        all_local_gone = True
        for idx, f in enumerate(job.files):
            strm_item = fetched.get((f.strm_section_id, f.strm_rating_key))
            has_strm = strm_item is not None and any(
                p.is_strm and (p.part_id == f.strm_part_id or p.part_file == f.strm_path)
                for p in strm_item.parts
            )
            if not has_strm:
                if (rebound := fallback_strm.get((f.strm_section_id, f.strm_path))) is not None:
                    new_rk, new_pid = rebound
                    job.files[idx] = f.model_copy(update={"strm_rating_key": new_rk, "strm_part_id": new_pid or f.strm_part_id})
                else:
                    return "strm_missing", f"暂时未在 Plex 中看到「{f.title}」的 STRM 版本，已暂停等待并保留源文件与种子，每 10 分钟自动重查"
            if require_local_gone:
                local_item = fetched.get((f.local_section_id, f.local_rating_key))
                if (
                    (local_item is not None and any(p.part_file == f.local_plex_path for p in local_item.parts))
                    or (f.local_section_id, f.local_plex_path) in fallback_local_present
                ):
                    all_local_gone = False
        return ("waiting", "已删除本地媒体库视频并触发扫描，等待 Plex 移除本地版本登记") if (require_local_gone and not all_local_gone) else ("ok", "")

    def _send_job_scans(self, job: ReleaseJob) -> bool:
        ep = self._endpoints_provider().get(job.server_name)
        if ep is None:
            return False
        seen: set[tuple[str, str]] = set()
        for f in job.files:
            key = (f.local_section_id, f.local_plex_dir)
            if key in seen:
                continue
            seen.add(key)
            try:
                self._client.refresh_section_path(ep, f.local_section_id, f.local_plex_dir)
            except PlexClientError as exc:
                logger.warning(f"Cirvel 释放本地触发 Plex 局部扫描失败（{f.local_plex_dir}）：{exc}")
                return False
        return bool(seen)

    def _new_batch_loader(self) -> tuple[Callable[[], DownloaderInventory], Callable[[], Optional[DownloaderInventory]]]:
        box: list[Optional[DownloaderInventory]] = [None]
        err: list[Optional[DownloaderQueryError]] = [None]

        def load() -> DownloaderInventory:
            if err[0] is not None:
                raise err[0]
            if box[0] is None:
                try:
                    box[0] = self._downloaders.inspect_all()
                except DownloaderQueryError as exc:
                    err[0] = exc
                    raise
            return box[0]

        return load, lambda: box[0]

    def process_active_jobs(self, *, should_stop: Callable[[], bool] = lambda: False) -> None:
        with self._job_exec_lock:
            if not self.enabled or should_stop():
                return
            now = self._clock()
            # 先推进已在执行中的任务以释放并发名额，再按建单顺序启动排队中的新任务。
            with self._lock:
                due_ids = [
                    j.job_id for j in sorted(
                        self._active_jobs.values(),
                        key=lambda x: (1 if (x.phase == "delete_media" and not any(f.media_deleted for f in x.files)) else 0, x.created_at),
                    )
                    if j.retry_after <= now
                ]
            get_inv, peek_inv = self._new_batch_loader()
            for jid in due_ids:
                if should_stop() or not self.enabled:
                    return
                with self._lock:
                    job = j.model_copy(deep=True) if (j := self._active_jobs.get(jid)) is not None else None
                    slots_full = self._active_wait_plex_count_locked() >= _MAX_CONCURRENT_WAIT_PLEX
                if job is None:
                    continue
                is_queued = job.phase == "delete_media" and not any(f.media_deleted for f in job.files)
                if is_queued and slots_full:
                    if (self._clock() - float(job.checked_at)) > _CHECK_RESULT_MAX_AGE_SECONDS:
                        self._drop_job_quietly(job, "网盘校验结果已超过 2 小时")
                    continue
                self._step_job(job, get_inv=get_inv, peek_inv=peek_inv, should_stop=should_stop)

    def _step_job(
        self,
        job: ReleaseJob,
        *,
        get_inv: Callable[[], DownloaderInventory],
        peek_inv: Callable[[], Optional[DownloaderInventory]],
        should_stop: Callable[[], bool],
    ) -> None:
        if job.phase == "delete_media":
            if not any(f.media_deleted for f in job.files):
                if reason := self._reverify_before_delete(job, get_inv):
                    self._drop_job_quietly(job, reason)
                    return
                st_code, st_msg = self._verify_plex_parts(job, require_local_gone=False)
                if st_code != "ok":
                    self._drop_job_quietly(job, st_msg)
                    return

            for idx, f in enumerate(job.files):
                if f.media_deleted:
                    continue
                if should_stop() or not self.enabled:
                    return
                freed_inc = 0
                try:
                    st = os.lstat(f.local_mp_path)
                    if stat.S_ISREG(st.st_mode):
                        os.unlink(f.local_mp_path)
                        if st.st_nlink <= 1:
                            freed_inc = st.st_size
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    self._save_job(job.model_copy(update={
                        "last_error": f"删除本地媒体库文件失败，稍后重试（{type(exc).__name__}）",
                        "retry_after": self._clock() + 30.0,
                    }))
                    return
                job.files[idx] = f.model_copy(update={"media_deleted": True})
                job.freed_media_bytes += freed_inc
                if not self._save_job(job):
                    return

            now = self._clock()
            scan_ok = self._send_job_scans(job)
            self._save_job(job.model_copy(update={
                "phase": "wait_plex",
                "scan_sent_at": now if scan_ok else None,
                "last_scan_retry_at": now if scan_ok else None,
                "wait_started_at": now,
                "strm_missing_paused": False,
                "last_error": None if scan_ok else "发送 Plex 局部扫描失败，稍后自动重试",
                "retry_after": now + (_WAIT_PLEX_POLL_SECONDS if scan_ok else 15.0),
            }))
            return

        if job.phase == "wait_plex":
            now = self._clock()
            wait_since = job.wait_started_at if job.wait_started_at is not None else now
            if job.scan_sent_at is None:
                if self._send_job_scans(job):
                    job = job.model_copy(update={
                        "scan_sent_at": now, "last_scan_retry_at": now,
                        "wait_started_at": wait_since, "strm_missing_paused": False, "last_error": None,
                    })
                    self._save_job(job)
                else:
                    self._save_job(job.model_copy(update={
                        "wait_started_at": wait_since, "strm_missing_paused": False,
                        "last_error": "发送 Plex 局部扫描失败，稍后自动重试", "retry_after": now + 15.0,
                    }))
                    return

            st_code, st_msg = self._verify_plex_parts(job, require_local_gone=True)
            if st_code == "strm_missing":
                # 本地文件已删后若 STRM 暂时消失，停在这一步每 10 分钟重查，不占等待名额且立即提示。
                self._save_job(job.model_copy(update={
                    "strm_missing_paused": True, "last_error": st_msg, "retry_after": now + RETRY_INTERVAL_SECONDS,
                }))
                return
            if st_code == "error":
                self._save_job(job.model_copy(update={
                    "wait_started_at": wait_since, "strm_missing_paused": False,
                    "last_error": st_msg, "retry_after": now + 15.0,
                }))
                return
            if st_code == "waiting":
                last_retry = job.last_scan_retry_at or job.scan_sent_at or now
                if (now - last_retry) >= _WAIT_PLEX_RESCAN_SECONDS:
                    self._send_job_scans(job)
                    last_retry = now
                self._save_job(job.model_copy(update={
                    "last_scan_retry_at": last_retry, "wait_started_at": wait_since,
                    "strm_missing_paused": False, "last_error": st_msg, "retry_after": now + _WAIT_PLEX_POLL_SECONDS,
                }))
                return

            job = job.model_copy(update={
                "phase": "cleanup_companions",
                "files": [f.model_copy(update={"plex_local_gone": True}) for f in job.files],
                "wait_started_at": None, "strm_missing_paused": False, "last_error": None, "retry_after": 0.0,
            })
            if not self._save_job(job) or should_stop() or not self.enabled:
                return

        if job.phase == "cleanup_companions":
            roots = tuple(self._roots_provider())
            for idx, f in enumerate(job.files):
                if f.companions_cleaned:
                    continue
                if should_stop() or not self.enabled:
                    return
                mkind: MediaKind = "show" if f.local_section_type == "show" else "movie"
                _, _, freed_inc = cleanup_media_library_folder(f.local_mp_path, media_kind=mkind, roots=roots, direct_rmdir=True)
                job.files[idx] = f.model_copy(update={"companions_cleaned": True})
                job.freed_media_bytes += freed_inc
                if not self._save_job(job):
                    return
            job = job.model_copy(update={"phase": "cleanup_source", "last_error": None, "retry_after": 0.0})
            if not self._save_job(job) or should_stop() or not self.enabled:
                return

        if job.phase == "cleanup_source":
            if not job.source_cleanup_task_ids:
                now = self._clock()
                st_code, st_msg = self._verify_plex_parts(job, require_local_gone=False)
                if st_code == "strm_missing":
                    self._save_job(job.model_copy(update={
                        "strm_missing_paused": True, "last_error": st_msg, "retry_after": now + RETRY_INTERVAL_SECONDS,
                    }))
                    return
                if st_code == "error":
                    wait_since = job.wait_started_at if job.wait_started_at is not None else now
                    self._save_job(job.model_copy(update={
                        "wait_started_at": wait_since, "strm_missing_paused": False,
                        "last_error": st_msg, "retry_after": now + 15.0,
                    }))
                    return
                tid = self._enqueue_source_cleanup_task(job, get_inv=get_inv)
                if tid is None:
                    self._save_job(job.model_copy(update={
                        "wait_started_at": None, "strm_missing_paused": False,
                        "last_error": "准备清理源文件与种子失败，稍后自动重试", "retry_after": now + 30.0,
                    }))
                    return
                job = job.model_copy(update={
                    "source_cleanup_task_ids": [tid], "wait_started_at": None,
                    "strm_missing_paused": False, "last_error": None,
                })
                if not self._save_job(job):
                    return

            tid = job.source_cleanup_task_ids[0]
            task = self._executor.get_task(tid)
            if task is None:
                # 关联清理任务已不在（用户点了忽略），按「已停止」收尾，绝不报「已释放」。
                self._finish_job_stopped(job)
                return

            done = self._executor.execute_task(task, batch_inventory=peek_inv(), should_stop=should_stop)
            if (cur_task := self._executor.get_task(tid)) is not None:
                self._save_job(job.model_copy(update={"retry_after": max(self._clock() + 15.0, cur_task.retry_after)}))
                return
            if (
                not done
                or not all(f.done for f in task.files)
                or not all(t.torrent_done for t in task.torrents)
                or not all(h.done for h in task.histories)
            ):
                self._finish_job_stopped(job)
                return

            self._finish_job(job, activity=RecentCleanupActivity(
                activity_id=f"req:release:{job.group_id}", kind="release_local", title=job.title, year=job.year,
                media_type=job.media_type, poster=job.poster, item_count=len(job.files),
                counted_item_keys=[f"rel:{job.group_id}:{i}" for i in range(len(job.files))],
                summary=f"已释放本地版本保留 STRM，释放 {len(job.files)} 个本地媒体文件",
                deleted_files=[
                    CleanupFileRecord(
                        name=PurePosixPath(f.local_mp_path).name, path=f.local_mp_path, storage="local",
                        size=f.local_size, freed_size=job.freed_media_bytes if i == 0 else 0,
                    )
                    for i, f in enumerate(job.files)
                ],
                kept_notes=["已释放本地版本保留 STRM"], completed_at=self._clock(),
            ))

    def _enqueue_source_cleanup_task(self, job: ReleaseJob, *, get_inv: Callable[[], DownloaderInventory]) -> Optional[str]:
        """复用统一认种与建单逻辑生成 release_source 任务，联动清理绝不认领。"""
        source_files_map: dict[str, int] = {}
        matched_torrents: dict[tuple[str, str], TorrentSnapshot] = {}
        file_ids: dict[tuple[str, str], set[int]] = {}
        del_sizes: dict[tuple[str, str], int] = {}
        base_histories: list[TaskHistoryItem] = []

        inventory: Optional[DownloaderInventory] = None
        if any(f.src_path for f in job.files):
            try:
                inventory = get_inv()
            except DownloaderQueryError:
                return None

        dl_roots = tuple(self._download_roots_provider())
        for f in job.files:
            rec = self._get_history_fn(f.history_id)
            if rec is not None and rec.status is True:
                base_histories.append(build_history_snapshot(rec))
            if f.src_path and inventory is not None:
                try:
                    m_t, f_ids, d_sz, v_files = self._resolve_source_and_torrents_fn(
                        inventory, src_path=f.src_path, rec_dl=f.downloader, rec_hash=f.download_hash,
                        src_exp_sz=f.local_size, roots=dl_roots,
                    )
                except (DownloaderQueryError, RetryableStepError, PermanentBlockError):
                    return None
                matched_torrents.update(m_t)
                for k, s in f_ids.items():
                    file_ids.setdefault(k, set()).update(s)
                for k, sz in d_sz.items():
                    del_sizes[k] = max(del_sizes.get(k, 0), sz)
                source_files_map.update(v_files)

        src_items = [TaskFileItem(path=p, role="source", size=sz) for p, sz in sorted(source_files_map.items())]
        try:
            all_files, t_items, all_histories = self._build_cleanup_plan_parts_fn(
                matched=matched_torrents, file_ids=file_ids, del_sizes=del_sizes, staying=(), inventory=inventory,
                source_files=src_items, base_histories=base_histories, exclude_hids={h.history_id for h in base_histories},
            )
        except DownloaderQueryError:
            return None

        first_src = next(iter(source_files_map), None)
        src_stop = (
            max((r for raw in dl_roots if (r := normalize_posix_path(raw)) and is_relative_to(first_src, r, strict=True)), key=lambda r: len(path_parts(r)), default=None)
            if (not t_items and first_src)
            else None
        )
        tid = f"relsrc:{job.job_id}"
        self._executor.accept_tasks([CleanupTask(
            task_id=tid, kind="release_source", phase="executing", title=job.title, media_title=job.title,
            year=job.year, media_type=job.media_type, poster=job.poster, created_at=self._clock(),
            server_key="release", request_id=job.group_id, files=all_files, torrents=t_items,
            histories=all_histories, source_cleanup_stop_dir=src_stop,
        )])
        return tid

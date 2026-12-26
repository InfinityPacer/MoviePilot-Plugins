"""
释放本地（只留 STRM）与媒体库附属文件共用清理模块（1G + 第八节末尾）。

职责边界：
- 共用媒体库文件夹收拾：与联动清理（Plex 删完后留下的海报/.nfo/.plexmatch）和释放本地第 3 步共用，
  还有别的集时只删与被删文件同名的附属文件，没有视频也没有 .strm 时清附属文件并经 delete_sync 或
  在已确认 Plex 移除后安全清理空文件夹。
- 释放本地：以种子为单位（无种子按单文件）检查第八节条件 1~3，复用 1E 的认种/待办/执行器与
  delete_sync 的 Plex 扫描机制，通过 /release/list 与 /release/result 与 Cirvel 协作完成 STRM 校验；
  插件绝不访问网盘，也不调用 Plex 条目详情接口（只用列表接口）。
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
import time
import unicodedata
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.schemas.query import MAX_QUERY_PAGE_SIZE, QueryPageRequest, QuerySort, QuerySortDirection, QuerySortField, TransferHistoryFilter
from app.sdk.logging import logger
from app.sdk.queries import get_transfer_history, list_transfer_history

from .cleanup_executor import (
    CleanupExecutor,
    build_history_snapshot,
    check_torrent_guard,
    extract_fileitem_meta,
    format_size,
    has_valid_size,
    history_matches,
    host_video_extensions,
    is_local_storage,
    is_video_path,
    parse_optional_int,
    rmdir_empty_torrent_dirs,
    sizes_match,
)
from .client import (
    SUPPORTED_SECTION_TYPES,
    CirvelHttpClient,
    PlexClientError,
    PlexMediaItemInfo,
    PlexPartInfo,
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
    torrent_rmdir_stop_dir,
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
    TaskTorrentItem,
)

DEFAULT_RELEASE_MIN_DAYS = 7
_CHECK_RESULT_MAX_AGE_SECONDS = 7200.0
_WAIT_PLEX_POLL_SECONDS = 5.0
_WAIT_PLEX_RESCAN_SECONDS = 30.0
_SORT_DESC = QuerySort(field=QuerySortField.ID, direction=QuerySortDirection.DESC)
_MOVE_MODES = frozenset({"move", "rclone_move"})

# 媒体库文件夹内允许收拾的刮削/字幕/匹配附属文件（清空剧集文件夹时包含 .plexmatch）。
_COMPANION_EXTS = frozenset({
    ".nfo", ".jpg", ".jpeg", ".png", ".webp", ".tbn", ".gif", ".bmp",
    ".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup", ".lrc", ".txt", ".xml", ".bif",
})
_COMPANION_EXACT_NAMES = frozenset({".plexmatch", ".ds_store", "thumbs.db", "desktop.ini"})


def _is_strm_or_video(filename: str, video_exts: frozenset[str]) -> bool:
    low = filename.lower()
    if low.endswith(".strm"):
        return True
    return PurePosixPath(low).suffix in video_exts


def _is_removable_companion_file(filename: str, video_exts: frozenset[str]) -> bool:
    if _is_strm_or_video(filename, video_exts):
        return False
    low = filename.lower()
    if low in _COMPANION_EXACT_NAMES:
        return True
    return PurePosixPath(low).suffix in _COMPANION_EXTS


def _dir_tree_has_media(root_dir: str, video_exts: frozenset[str]) -> bool:
    """检查目录下（含直接子目录）是否仍存在任何视频或 .strm 文件。"""
    try:
        for _cur, _dirs, files in os.walk(root_dir):
            for fname in files:
                if _is_strm_or_video(fname, video_exts):
                    return True
    except OSError:
        return True
    return False


def _dir_has_media_direct(target_dir: str, video_exts: frozenset[str]) -> bool:
    try:
        with os.scandir(target_dir) as it:
            for entry in it:
                if entry.is_file(follow_symlinks=False) and _is_strm_or_video(entry.name, video_exts):
                    return True
    except OSError:
        return True
    return False


def _unlink_companion_files(
    target_dir: str,
    *,
    video_exts: frozenset[str],
    only_matching_stem: Optional[str] = None,
) -> tuple[list[str], int]:
    """删除目标目录内允许清理的附属文件；给定 only_matching_stem 时仅删同名附属文件。"""
    removed: list[str] = []
    freed = 0
    stem_folded = unicodedata.normalize("NFC", only_matching_stem).casefold() if only_matching_stem else None
    try:
        entries = sorted(os.scandir(target_dir), key=lambda e: e.name)
    except OSError:
        return removed, freed

    for entry in entries:
        if not entry.is_file(follow_symlinks=False):
            continue
        if not _is_removable_companion_file(entry.name, video_exts):
            continue
        if stem_folded is not None:
            fn_folded = unicodedata.normalize("NFC", entry.name).casefold()
            if not (fn_folded.startswith(f"{stem_folded}.") or fn_folded.startswith(f"{stem_folded}-")):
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
    共用媒体库附属文件与空文件夹收拾（第八节第 3 步与第八节末尾联动清理共用）。

    - 目录内还有其他视频或 .strm 时，只删与 media_file_path 同名的附属文件，不动目录；
    - 目录内没有视频也没有 .strm 时，删全部附属文件（含 .plexmatch）：
      - direct_rmdir=False 时留着空文件夹交由 delete_sync 等 Plex 扫描确认后再删（避免混合库缺陷）；
      - direct_rmdir=True 时（释放本地第 2 步已确认 Plex 去掉本地版本且 STRM 仍在）直接安全 rmdir 空文件夹。
    返回 (已删附属文件路径列表, 已直接删除的空目录列表, 释放字节数)。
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

    # 1. 同目录还有其他视频或 .strm -> 只删同名附属文件，目录不动。
    if _dir_has_media_direct(folder, video_exts):
        stem = PurePosixPath(norm_file).stem
        rem_files, freed = _unlink_companion_files(folder, video_exts=video_exts, only_matching_stem=stem)
        return rem_files, [], freed

    # 2. 同目录已无视频与 .strm -> 清空本目录附属文件（含 .plexmatch）。
    removed_files, freed = _unlink_companion_files(folder, video_exts=video_exts)
    dirs_for_cleanup = [folder]

    # 剧集：若上级剧目录同样已无任何视频与 .strm，一并清空剧目录附属文件并登记剧目录。
    if media_kind == "show":
        show_dir = normalize_posix_path(PurePosixPath(folder).parent.as_posix())
        if show_dir and show_dir != stop_root and is_relative_to(show_dir, stop_root, strict=True) and os.path.isdir(show_dir):
            if not _dir_tree_has_media(show_dir, video_exts):
                sf, s_freed = _unlink_companion_files(show_dir, video_exts=video_exts)
                removed_files.extend(sf)
                freed += s_freed
                dirs_for_cleanup.append(show_dir)

    if direct_rmdir:
        removed_dirs = rmdir_empty_torrent_dirs([f"{folder}/_placeholder"], stop_root)
        return removed_files, removed_dirs, freed

    if delete_sync is not None:
        delete_sync.register_empty_dirs_for_cleanup(
            folder, dirs_for_cleanup, mp_root=stop_root, media_kind=media_kind
        )
    return removed_files, [], freed


def _parse_transfer_date(raw_date: Any) -> Optional[float]:
    if raw_date is None:
        return None
    if isinstance(raw_date, datetime):
        return raw_date.timestamp()
    text = str(raw_date).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def _record_media_type(raw_type: Any) -> Optional[MediaTypeKind]:
    low = str(raw_type or "").strip().lower()
    if low in {"电影", "movie"}:
        return "movie"
    if low in {"电视剧", "show", "tv", "episode"}:
        return "tv"
    return None


def _is_move_mode(mode: Any) -> bool:
    return str(mode or "").strip().lower() in _MOVE_MODES


class _PlexReleaseIndex:
    """单台 Plex 的只读列表索引：支持按本地路径定位条目，并在同库与分库查找对应 STRM。"""

    def __init__(self, server: PlexServerStatus, items: Sequence[PlexMediaItemInfo]) -> None:
        self.server = server
        self.items = list(items)
        self._lib_locations: dict[str, tuple[str, ...]] = {
            lib.id: tuple(normalize_posix_path(loc) for loc in lib.locations if normalize_posix_path(loc))
            for lib in server.libraries
        }
        self._local_by_tail: dict[tuple[str, tuple[str, ...]], list[tuple[PlexMediaItemInfo, PlexPartInfo]]] = {}
        self._strm_movies_by_guid: dict[str, list[tuple[PlexMediaItemInfo, PlexPartInfo]]] = {}
        self._strm_eps_by_show_guid: dict[tuple[str, int, int], list[tuple[PlexMediaItemInfo, PlexPartInfo]]] = {}
        self._strm_eps_by_ep_guid: dict[str, list[tuple[PlexMediaItemInfo, PlexPartInfo]]] = {}

        for it in self.items:
            for part in it.parts:
                if is_vlib_path(part.part_file):
                    continue
                if part.is_strm:
                    if part.part_id is None:
                        continue
                    if it.section_type == "movie":
                        for g in it.guids:
                            self._strm_movies_by_guid.setdefault(g, []).append((it, part))
                    elif it.section_type == "show":
                        for g in it.guids:
                            self._strm_eps_by_ep_guid.setdefault(g, []).append((it, part))
                        if it.season is not None and it.episode is not None:
                            for sg in it.show_guids:
                                self._strm_eps_by_show_guid.setdefault((sg, it.season, it.episode), []).append((it, part))
                else:
                    segs = path_parts(part.part_file)
                    if len(segs) >= 2:
                        self._local_by_tail.setdefault((it.section_type, fold_parts(segs[-2:])), []).append((it, part))
                    if len(segs) >= 3:
                        self._local_by_tail.setdefault((it.section_type, fold_parts(segs[-3:])), []).append((it, part))

    def _is_flat_show_part(self, item: PlexMediaItemInfo, part: PlexPartInfo) -> bool:
        segs = path_parts(part.part_file)
        return any(
            is_relative_to(part.part_file, loc) and len(segs) - len(path_parts(loc)) == 2
            for loc in self._lib_locations.get(item.section_id, ())
        )

    def find_local_and_strm(
        self,
        dest_mp_path: str,
        *,
        section_type: str,
        local_size: int,
    ) -> Optional[tuple[PlexMediaItemInfo, PlexPartInfo, PlexMediaItemInfo, PlexPartInfo]]:
        """定位本地版本与对应的同库或分库 STRM 版本；缺失或歧义返回 None。"""
        segs = path_parts(dest_mp_path)
        if len(segs) < 2:
            return None
        candidates: list[tuple[PlexMediaItemInfo, PlexPartInfo]] = []
        if section_type == "show" and len(segs) >= 3:
            candidates = list(self._local_by_tail.get(("show", fold_parts(segs[-3:])), ()))
            if not candidates:
                candidates = [
                    (it, pt) for it, pt in self._local_by_tail.get(("show", fold_parts(segs[-2:])), ())
                    if self._is_flat_show_part(it, pt)
                ]
        else:
            candidates = list(self._local_by_tail.get((section_type, fold_parts(segs[-2:])), ()))

        matched_local = [(it, pt) for it, pt in candidates if sizes_match(pt.size, local_size)]
        if len(matched_local) != 1:
            return None
        local_item, local_part = matched_local[0]

        # 1. 同库优先：同一条目里的有效 STRM 版本
        same_item_strms = [p for p in local_item.parts if p.is_strm and p.part_id is not None and not is_vlib_path(p.part_file)]
        if same_item_strms:
            return local_item, local_part, local_item, same_item_strms[0]

        # 2. 分库匹配：按片或剧的外部编号（剧集同时核对季、集号）
        cross: list[tuple[PlexMediaItemInfo, PlexPartInfo]] = []
        seen_keys: set[tuple[str, int]] = set()
        if section_type == "movie":
            for g in local_item.guids:
                for it, pt in self._strm_movies_by_guid.get(g, ()):
                    if pt.part_id is not None and (it.rating_key, pt.part_id) not in seen_keys:
                        seen_keys.add((it.rating_key, pt.part_id))
                        cross.append((it, pt))
        else:
            if local_item.season is not None and local_item.episode is not None:
                for sg in local_item.show_guids:
                    for it, pt in self._strm_eps_by_show_guid.get((sg, local_item.season, local_item.episode), ()):
                        if pt.part_id is not None and (it.rating_key, pt.part_id) not in seen_keys:
                            seen_keys.add((it.rating_key, pt.part_id))
                            cross.append((it, pt))
            if not cross:
                for g in local_item.guids:
                    for it, pt in self._strm_eps_by_ep_guid.get(g, ()):
                        if pt.part_id is not None and (it.rating_key, pt.part_id) not in seen_keys:
                            seen_keys.add((it.rating_key, pt.part_id))
                            cross.append((it, pt))
        if not cross:
            return None
        strm_item, strm_part = cross[0]
        return local_item, local_part, strm_item, strm_part


class _CandidateGroup:
    """内部评估出的完整释放组（含用于预览、给 Cirvel 校验与建单的全部元数据）。"""

    def __init__(
        self,
        *,
        group_id: str,
        title: str,
        year: Optional[int],
        media_type: Optional[MediaTypeKind],
        poster: Optional[str],
        server_id: str,
        server_name: str,
        seeding_seconds: Optional[float],
        torrent_names: list[str],
        estimated_freed_bytes: int,
        files: list[ReleaseGroupFileSpec],
    ) -> None:
        self.group_id = group_id
        self.title = title
        self.year = year
        self.media_type = media_type
        self.poster = poster
        self.server_id = server_id
        self.server_name = server_name
        self.seeding_seconds = seeding_seconds
        self.torrent_names = torrent_names
        self.estimated_freed_bytes = estimated_freed_bytes
        self.files = files

    def to_preview(self) -> ReleasePreviewGroup:
        return ReleasePreviewGroup(
            group_id=self.group_id,
            title=self.title,
            year=self.year,
            media_type=self.media_type,
            poster=self.poster,
            item_count=len(self.files),
            estimated_freed_bytes=self.estimated_freed_bytes,
            seeding_days=round(self.seeding_seconds / 86400.0, 2) if self.seeding_seconds is not None else None,
            torrent_names=list(self.torrent_names),
            files=[f.local_mp_path for f in self.files],
        )

    def to_contract_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "files": [
                {
                    "strm_part_id": f.strm_part_id,
                    "local_path": f.local_plex_path,
                    "local_size": f.local_size,
                }
                for f in self.files
            ],
        }


class ReleaseLocalManager:
    """释放本地（只留 STRM）核心管理器：评估、接口处理与四步可恢复执行机。"""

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
        find_related_torrents_fn: Callable[[DownloaderInventory, str, Optional[str], Optional[str], Optional[int]], tuple[dict[tuple[str, str], TorrentSnapshot], dict[tuple[str, str], set[int]], dict[tuple[str, str], int], dict[str, int]]],
        has_peer_in_folder_fn: Optional[Callable[[TorrentSnapshot, Sequence[TorrentFileEntry], DownloaderInventory, set[tuple[str, str]]], bool]] = None,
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
        self._find_related_torrents_fn = find_related_torrents_fn
        self._has_peer_in_folder_fn = has_peer_in_folder_fn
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
        self._min_seeding_seconds_override: Optional[float] = None

        self._active_jobs: dict[str, ReleaseJob] = {}
        self._completed_groups: dict[str, float] = {}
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
            if self._min_seeding_seconds_override is not None:
                return max(0.0, self._min_seeding_seconds_override)
            return float(self._min_seeding_days) * 86400.0

    def configure(
        self,
        *,
        enabled: bool,
        min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS,
        confirmed_from_config: Optional[bool] = None,
        min_seeding_seconds_override: Optional[float] = None,
    ) -> None:
        days = max(0, int(min_seeding_days))
        with self._lock:
            self._enabled = bool(enabled)
            self._min_seeding_days = days
            self._min_seeding_seconds_override = min_seeding_seconds_override
            if confirmed_from_config is True:
                self._confirmed = True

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
        raw_conf_small = raw.get("confirmed_small_groups")
        conf_small: dict[str, dict[str, int]] = {}
        if isinstance(raw_conf_small, dict):
            for gid, mp in raw_conf_small.items():
                if isinstance(gid, str) and isinstance(mp, dict):
                    conf_small[gid] = {str(k): int(v) for k, v in mp.items() if isinstance(v, int)}
        raw_comp = raw.get("completed_groups")
        comp: dict[str, float] = {str(k): float(v) for k, v in raw_comp.items() if isinstance(v, (int, float))} if isinstance(raw_comp, dict) else {}
        kept = {str(x) for x in (raw.get("kept_local_groups") or ()) if isinstance(x, str) and x}
        with self._lock:
            self._confirmed = bool(raw.get("confirmed", False)) or self._confirmed
            self._active_jobs = jobs
            self._small_confirm_items = smalls
            self._confirmed_small_groups = conf_small
            self._kept_local_groups = kept
            self._completed_groups = comp

    def _persist_locked(self) -> None:
        payload = {
            "confirmed": self._confirmed,
            "active_jobs": [j.model_dump(mode="json") for j in self._active_jobs.values()],
            "small_confirm_items": [s.model_dump(mode="json") for s in self._small_confirm_items.values()],
            "confirmed_small_groups": dict(self._confirmed_small_groups),
            "kept_local_groups": sorted(self._kept_local_groups),
            "completed_groups": dict(self._completed_groups),
        }
        self._save_state(payload)

    def get_status(self) -> ReleaseLocalStatus:
        with self._lock:
            return ReleaseLocalStatus(
                enabled=self._enabled,
                confirmed=self._confirmed,
                min_seeding_days=self._min_seeding_days,
                active_jobs=sorted((j.model_copy(deep=True) for j in self._active_jobs.values()), key=lambda x: x.created_at),
                small_confirm_items=sorted((s.model_copy(deep=True) for s in self._small_confirm_items.values()), key=lambda x: x.created_at, reverse=True),
            )

    def attention_items(self) -> list[AttentionItem]:
        """将网盘较小待确认事项与进行中释放等待提示合并为标准 AttentionItem。"""
        out: list[AttentionItem] = []
        with self._lock:
            for item in self._small_confirm_items.values():
                out.append(AttentionItem(
                    item_id=f"release_small:{item.group_id}",
                    title=item.title,
                    category="release_confirm",
                    reason=item.reason,
                    size=item.local_size,
                    retryable=False,
                    created_at=item.created_at,
                ))
            for job in self._active_jobs.values():
                if job.last_error:
                    out.append(AttentionItem(
                        item_id=f"release_job:{job.job_id}",
                        title=job.title,
                        category="manual_check",
                        reason=job.last_error,
                        retryable=True,
                        created_at=job.created_at,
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
            return min(max(0.0, j.retry_after - now) for j in self._active_jobs.values())

    def confirm_initial_list(self) -> ReleaseLocalStatus:
        with self._lock:
            self._confirmed = True
            self._persist_locked()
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
            self._persist_locked()
            return True

    def ignore_item(self, item_id: str) -> bool:
        raw = item_id.strip()
        if raw.startswith("release_small:"):
            return self.decide_small_group(raw, "keep_local")
        if raw.startswith("release_job:"):
            jid = raw.removeprefix("release_job:")
            with self._lock:
                if jid in self._active_jobs:
                    self._active_jobs.pop(jid, None)
                    self._persist_locked()
                    return True
        return False

    def _query_all_success_history(self) -> list[Any]:
        seen, out, page_num = set(), [], 1
        while True:
            page = self._list_history_fn(
                TransferHistoryFilter(status=True),
                QueryPageRequest(page=page_num, count=MAX_QUERY_PAGE_SIZE, sort=_SORT_DESC),
            )
            for rec in page.items:
                if rec.id not in seen:
                    seen.add(rec.id)
                    out.append(rec)
            if not page.items or page_num * MAX_QUERY_PAGE_SIZE >= page.total:
                break
            page_num += 1
        return out

    def _build_plex_index(self, srv: PlexServerStatus) -> Optional[_PlexReleaseIndex]:
        ep = self._endpoints_provider().get(srv.name)
        if ep is None or not srv.server_id:
            return None
        items: list[PlexMediaItemInfo] = []
        for lib in srv.libraries:
            if lib.type not in SUPPORTED_SECTION_TYPES:
                continue
            try:
                items.extend(self._client.fetch_section_media_index(ep, lib.id, lib.type))
            except PlexClientError as exc:
                logger.warning(f"Cirvel 读取 Plex「{srv.name}」媒体库「{lib.title}」列表失败：{exc}")
                return None
        return _PlexReleaseIndex(srv, items)

    def _evaluate_for_servers(
        self,
        target_server_uuid: Optional[str] = None,
    ) -> tuple[list[_CandidateGroup], list[str]]:
        """按第八节条件 1~3 评估可释放组（以种子为单位，绝不访问网盘）。"""
        now = self._clock()
        min_secs = self._min_seeding_seconds()
        skipped_notes: list[str] = []

        servers = [
            s for s in self._servers_provider()
            if s.server_id and (target_server_uuid is None or s.server_id == target_server_uuid)
        ]
        if not servers:
            return [], ["尚未检测到可用的 Plex 服务器"]

        plex_indexes: list[_PlexReleaseIndex] = []
        for srv in servers:
            idx = self._build_plex_index(srv)
            if idx is None:
                skipped_notes.append(f"暂时无法完整读取 Plex「{srv.name}」的媒体库列表")
            else:
                plex_indexes.append(idx)
        if not plex_indexes:
            return [], skipped_notes

        try:
            inventory = self._downloaders.inspect_all()
        except DownloaderQueryError as exc:
            return [], [str(exc)]

        # 条件 1：成功的本地媒体库整理记录，同一 dest 去重取最新，磁盘文件存在；非移动方式须源文件也在本地。
        raw_rows = self._query_all_success_history()
        latest_by_dest: dict[str, Any] = {}
        for rec in raw_rows:
            if rec.status is not True or not is_local_storage(rec.dest_storage):
                continue
            dest_norm = normalize_posix_path(str(rec.dest or ""))
            if dest_norm and dest_norm not in latest_by_dest:
                latest_by_dest[dest_norm] = rec

        eligible_records: list[tuple[Any, str, os.stat_result, Optional[str], bool]] = []
        for dest_norm, rec in latest_by_dest.items():
            is_move = _is_move_mode(rec.mode)
            src_norm = normalize_posix_path(str(rec.src or "")) or None
            if not is_move and (not src_norm or not is_local_storage(rec.src_storage)):
                continue
            try:
                dst_st = os.lstat(dest_norm)
            except OSError:
                continue
            if not stat.S_ISREG(dst_st.st_mode):
                continue
            eligible_records.append((rec, dest_norm, dst_st, src_norm, is_move))

        # 为每条记录找全相关种子（按第六节规则），再以种子为单位并查集分组。
        protected = self._executor.protected_tags_folded
        video_exts = host_video_extensions()
        exclude_words = tuple(self._exclude_words_provider())
        any_dl_unavailable = bool(inventory.unavailable_downloaders)
        if any_dl_unavailable:
            skipped_notes.append(f"下载器（{'、'.join(sorted(inventory.unavailable_downloaders))}）离线，带种子的条目暂不评估释放")

        record_info: dict[int, dict[str, Any]] = {}
        torrent_to_hids: dict[tuple[str, str], set[int]] = {}
        torrent_objs: dict[tuple[str, str], TorrentSnapshot] = {}
        single_hids: list[int] = []

        for rec, dest_norm, dst_st, src_norm, is_move in eligible_records:
            hid = int(rec.id)
            rec_dl = str(rec.downloader or "").strip() or None
            rec_hash = str(rec.download_hash or "").strip().lower() or None
            mtype = _record_media_type(rec.type)
            section_type = "show" if mtype == "tv" else "movie"

            # 匹配 Plex 本地版本与同库/分库 STRM 版本
            plex_match = None
            matched_srv: Optional[PlexServerStatus] = None
            for pidx in plex_indexes:
                if (res := pidx.find_local_and_strm(dest_norm, section_type=section_type, local_size=dst_st.st_size)) is not None:
                    plex_match = res
                    matched_srv = pidx.server
                    break

            related: dict[tuple[str, str], TorrentSnapshot] = {}
            dl_blocked = False
            if not is_move and src_norm:
                if any_dl_unavailable:
                    # 存在离线下载器时无法确认全部辅种与保护标签，保守跳过有源文件的记录。
                    dl_blocked = True
                else:
                    src_sz = extract_fileitem_meta(rec.src_fileitem)[0] or dst_st.st_size
                    try:
                        matched_t, _fids, _dsz, _vfiles = self._find_related_torrents_fn(
                            inventory, src_norm, rec_dl, rec_hash, src_sz
                        )
                        related = matched_t
                    except DownloaderQueryError:
                        dl_blocked = True

            record_info[hid] = {
                "rec": rec, "dest": dest_norm, "dst_st": dst_st, "src": src_norm,
                "is_move": is_move, "mtype": mtype, "section_type": section_type,
                "plex_match": plex_match, "srv": matched_srv, "dl_blocked": dl_blocked,
                "related": related,
            }
            if dl_blocked:
                continue
            if related:
                for tk, tobj in related.items():
                    torrent_objs[tk] = tobj
                    torrent_to_hids.setdefault(tk, set()).add(hid)
            else:
                single_hids.append(hid)

        # 并查集合并共享种子的全部记录与种子
        parent_map: dict[tuple[str, str], tuple[str, str]] = {tk: tk for tk in torrent_objs}

        def find_root(x: tuple[str, str]) -> tuple[str, str]:
            while parent_map[x] != x:
                parent_map[x] = parent_map[parent_map[x]]
                x = parent_map[x]
            return x

        def union(a: tuple[str, str], b: tuple[str, str]) -> None:
            ra, rb = find_root(a), find_root(b)
            if ra != rb:
                parent_map[rb] = ra

        for info in record_info.values():
            tkeys = list(info["related"].keys())
            for other in tkeys[1:]:
                union(tkeys[0], other)

        comp_torrents: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for tk in torrent_objs:
            comp_torrents.setdefault(find_root(tk), []).append(tk)

        with self._lock:
            active_gids = {j.group_id for j in self._active_jobs.values()}
            kept_gids = set(self._kept_local_groups)
            pending_small_gids = set(self._small_confirm_items.keys())

        results: list[_CandidateGroup] = []

        # A. 评估每个种子组（整季包所有正片必须全部满足才一起释放！）
        for root_key, tkeys in sorted(comp_torrents.items()):
            tkeys_sorted = sorted(tkeys)
            group_hash = hashlib.sha1("|".join(f"{d}:{h}" for d, h in tkeys_sorted).encode("utf-8")).hexdigest()[:12]
            group_id = f"torrent:{group_hash}"
            if group_id in active_gids or group_id in kept_gids or group_id in pending_small_gids:
                continue

            torrents = [torrent_objs[tk] for tk in tkeys_sorted]
            group_hids: set[int] = set()
            for tk in tkeys_sorted:
                group_hids.update(torrent_to_hids.get(tk, ()))

            # 条件 3：全部关联种子都无保护标签、不在下载中、且做种时长满门槛
            seed_ok = True
            min_group_seeding: Optional[float] = None
            for t in torrents:
                try:
                    check_torrent_guard(t, protected_tags_folded=protected)
                except Exception:  # noqa: BLE001
                    seed_ok = False
                    break
                if t.is_downloading:
                    seed_ok = False
                    break
                s_sec = effective_seeding_seconds(t, now=now)
                if s_sec is None or s_sec < min_secs:
                    seed_ok = False
                    break
                min_group_seeding = s_sec if min_group_seeding is None else min(min_group_seeding, s_sec)
            if not seed_ok:
                continue

            # 整季包原子性：每个种子里全部选中的正片视频文件都必须有合格整理记录 + STRM 版本！
            group_infos = [record_info[h] for h in sorted(group_hids)]
            if not group_infos or any(inf["dl_blocked"] or inf["plex_match"] is None for inf in group_infos):
                continue
            srv_ids = {inf["srv"].server_id for inf in group_infos if inf["srv"] is not None}
            if len(srv_ids) != 1:
                continue

            # 收集本组全部源文件路径与 inode，核对种子清单里的每个正片是否全覆盖
            covered_paths: set[str] = set()
            covered_inodes: set[tuple[int, int]] = set()
            for inf in group_infos:
                if inf["src"]:
                    covered_paths.add(inf["src"])
                    try:
                        sst = os.lstat(inf["src"])
                        if stat.S_ISREG(sst.st_mode):
                            covered_inodes.add((sst.st_dev, sst.st_ino))
                    except OSError:
                        pass

            pack_complete = True
            for t in torrents:
                try:
                    t_files = inventory.get_files(t)
                except DownloaderQueryError:
                    pack_complete = False
                    break
                ref_sz = max((f.size for f in t_files if f.wanted and is_video_path(f.raw_name, video_exts)), default=0)
                main_videos = [
                    f for f in t_files
                    if f.wanted and is_video_path(f.raw_name, video_exts)
                    and not self._is_non_main_feature_fn(f, t.name, ref_sz, exclude_words)
                ]
                if not main_videos:
                    pack_complete = False
                    break
                for mv in main_videos:
                    if not mv.mapped_path:
                        pack_complete = False
                        break
                    if mv.mapped_path in covered_paths:
                        continue
                    try:
                        mst = os.lstat(mv.mapped_path)
                        if stat.S_ISREG(mst.st_mode) and (mst.st_dev, mst.st_ino) in covered_inodes:
                            continue
                    except OSError:
                        pass
                    # 另存辅种按相对路径与大小对上本组源文件
                    if any(
                        inf["src"] and inf["src"].endswith("/" + mv.canonical_rel_path.lstrip("/"))
                        and sizes_match(extract_fileitem_meta(inf["rec"].src_fileitem)[0] or inf["dst_st"].st_size, mv.size)
                        for inf in group_infos
                    ):
                        continue
                    pack_complete = False
                    break
                if not pack_complete:
                    break
            if not pack_complete:
                continue

            specs = self._build_file_specs(group_infos)
            if not specs:
                continue
            freed_est = self._estimate_freed_bytes(group_infos, torrents, inventory)
            head = group_infos[0]["rec"]
            title = str(head.title or "").strip() or PurePosixPath(group_infos[0]["dest"]).stem
            results.append(_CandidateGroup(
                group_id=group_id,
                title=title,
                year=parse_optional_int(head.year),
                media_type=group_infos[0]["mtype"],
                poster=str(head.image or "").strip() or None,
                server_id=specs[0].plex_server_id,
                server_name=specs[0].plex_server_name,
                seeding_seconds=min_group_seeding,
                torrent_names=[t.name or t.hash for t in torrents],
                estimated_freed_bytes=freed_est,
                files=specs,
            ))

        # B. 评估无种子的单条记录（整理满 min_days 天，移动整理不要求源文件）
        for hid in single_hids:
            group_id = f"single:{hid}"
            if group_id in active_gids or group_id in kept_gids or group_id in pending_small_gids:
                continue
            inf = record_info[hid]
            if inf["plex_match"] is None:
                continue
            rec = inf["rec"]
            rec_ts = _parse_transfer_date(rec.date)
            if rec_ts is None or (now - rec_ts) < min_secs:
                continue
            specs = self._build_file_specs([inf])
            if not specs:
                continue
            freed_est = self._estimate_freed_bytes([inf], [], inventory)
            title = str(rec.title or "").strip() or PurePosixPath(inf["dest"]).stem
            results.append(_CandidateGroup(
                group_id=group_id,
                title=title,
                year=parse_optional_int(rec.year),
                media_type=inf["mtype"],
                poster=str(rec.image or "").strip() or None,
                server_id=specs[0].plex_server_id,
                server_name=specs[0].plex_server_name,
                seeding_seconds=now - rec_ts,
                torrent_names=[],
                estimated_freed_bytes=freed_est,
                files=specs,
            ))

        with self._lock:
            for grp in results:
                self._cached_groups[grp.group_id] = grp
        return results, skipped_notes

    @staticmethod
    def _build_file_specs(infos: Sequence[dict[str, Any]]) -> list[ReleaseGroupFileSpec]:
        specs: list[ReleaseGroupFileSpec] = []
        for inf in infos:
            rec, srv, pm = inf["rec"], inf["srv"], inf["plex_match"]
            if srv is None or not srv.server_id or pm is None:
                return []
            local_item, local_part, strm_item, strm_part = pm
            if strm_part.part_id is None:
                return []
            title = str(rec.title or "").strip() or PurePosixPath(inf["dest"]).stem
            if rec.seasons or rec.episodes:
                title = f"{title} {rec.seasons or ''}{rec.episodes or ''}".strip()
            specs.append(ReleaseGroupFileSpec(
                history_id=int(rec.id),
                title=title,
                local_mp_path=inf["dest"],
                local_plex_path=local_part.part_file,
                local_size=inf["dst_st"].st_size,
                src_path=None if inf["is_move"] else inf["src"],
                src_storage=str(rec.src_storage or "local").strip() or "local",
                mode=str(rec.mode or "link").strip(),
                downloader=str(rec.downloader or "").strip() or None,
                download_hash=str(rec.download_hash or "").strip().lower() or None,
                plex_server_name=srv.name,
                plex_server_id=srv.server_id,
                local_section_id=local_item.section_id,
                local_section_type=local_item.section_type,
                local_rating_key=local_item.rating_key,
                local_plex_dir=local_part.plex_dir,
                strm_section_id=strm_item.section_id,
                strm_section_type=strm_item.section_type,
                strm_rating_key=strm_item.rating_key,
                strm_part_id=strm_part.part_id,
                strm_path=strm_part.part_file,
                strm_plex_size=strm_part.size,
            ))
        return specs

    @staticmethod
    def _estimate_freed_bytes(
        infos: Sequence[dict[str, Any]],
        torrents: Sequence[TorrentSnapshot],
        inventory: DownloaderInventory,
    ) -> int:
        """按 inode 去重估算释放本地媒体文件与源文件可腾出的真实磁盘字节。"""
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
            if not stat.S_ISREG(st.st_mode):
                return
            ino = (st.st_dev, st.st_ino)
            if ino not in seen_inodes:
                seen_inodes.add(ino)
                total += st.st_size

        for inf in infos:
            add_path(inf["dest"])
            if not inf["is_move"]:
                add_path(inf["src"])
        for t in torrents:
            try:
                for f in inventory.get_files(t):
                    add_path(f.mapped_path)
            except DownloaderQueryError:
                continue
        return total

    def preview_candidates(self) -> ReleasePreviewData:
        """首次清单与状态预览（不访问网盘）。"""
        groups, notes = self._evaluate_for_servers(None)
        previews = [g.to_preview() for g in groups]
        return ReleasePreviewData(
            enabled=self.enabled,
            confirmed=self.confirmed,
            min_seeding_days=self.min_seeding_days,
            total_groups=len(previews),
            total_estimated_freed_bytes=sum(g.estimated_freed_bytes for g in previews),
            groups=previews,
            skipped_notes=notes,
        )

    def build_release_list(self, server_uuid: str) -> dict[str, Any]:
        """POST /release/list：仅在功能开启且用户已确认首次清单时返回待查组。"""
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
        """POST /release/result：校验时效、去重、比大小，通过即落盘建单，网盘较小则列给用户确认。"""
        if not self.enabled or not self.confirmed:
            return 200, {"status": "ignored", "reason": "release_local_disabled"}

        now = self._clock()
        if (now - float(checked_at)) > _CHECK_RESULT_MAX_AGE_SECONDS:
            return 200, {"status": "ignored", "reason": "stale_check"}

        with self._lock:
            if any(j.group_id == group_id for j in self._active_jobs.values()):
                return 200, {"status": "duplicate"}
            if (prev_done := self._completed_groups.get(group_id)) is not None and (now - prev_done) < _CHECK_RESULT_MAX_AGE_SECONDS:
                return 200, {"status": "duplicate"}
            if group_id in self._kept_local_groups:
                return 200, {"status": "ignored", "reason": "kept_local"}
            group = self._cached_groups.get(group_id)

        if group is None:
            # 进程刚重启缓存为空时，按该服务器现算一次定位对应 group_id。
            groups, _ = self._evaluate_for_servers(server_uuid)
            group = next((g for g in groups if g.group_id == group_id), None)
        if group is None or group.server_id != server_uuid:
            return 200, {"status": "ignored", "reason": "group_not_found"}

        by_part_id: dict[int, dict[str, Any]] = {}
        for item in files_result:
            by_part_id[int(item["strm_part_id"])] = item

        # 组里有一个不是 ok 就不能释放
        non_ok_statuses: set[str] = set()
        for f in group.files:
            res = by_part_id.get(f.strm_part_id)
            if res is None:
                non_ok_statuses.add("unknown")
            elif res["status"] != "ok":
                non_ok_statuses.add(str(res["status"]))

        if non_ok_statuses:
            if "unsafe" in non_ok_statuses:
                self._executor.add_attention(
                    item_id=f"release_unsafe:{group_id}",
                    title=group.title,
                    category="manual_check",
                    reason="STRM 指向的文件和正要删的本地文件在同一块盘或是同一份，已停止释放，请核对 STRM 配置",
                    retryable=False,
                )
            elif "unavailable" in non_ok_statuses:
                self._executor.add_attention(
                    item_id=f"release_unavail:{group_id}",
                    title=group.title,
                    category="manual_check",
                    reason="网盘上的 STRM 暂时打不开或文件已不存在，未释放本地文件",
                    retryable=False,
                )
            return 200, {"status": "skipped", "reasons": sorted(non_ok_statuses)}

        # 全部 ok：由插件比对网盘大小与本地大小
        total_local = 0
        total_cloud = 0
        smaller_found = False
        strm_sizes: dict[str, int] = {}
        updated_files: list[ReleaseGroupFileSpec] = []
        for f in group.files:
            res = by_part_id[f.strm_part_id]
            csize = res.get("size")
            if not isinstance(csize, int) or isinstance(csize, bool) or csize < 0:
                self._executor.add_attention(
                    item_id=f"release_nosize:{group_id}",
                    title=group.title,
                    category="manual_check",
                    reason="网盘未返回有效文件大小，无法确认是否完整，未释放本地文件",
                    retryable=False,
                )
                return 200, {"status": "skipped", "reason": "missing_cloud_size"}
            total_local += f.local_size
            total_cloud += csize
            strm_sizes[str(f.strm_part_id)] = csize
            if csize < f.local_size:
                smaller_found = True
            updated_files.append(f.model_copy(update={"cloud_checked_size": csize}))

        with self._lock:
            confirmed_map = self._confirmed_small_groups.get(group_id)
            small_already_confirmed = confirmed_map is not None and confirmed_map == strm_sizes
            if smaller_found and not small_already_confirmed:
                self._small_confirm_items[group_id] = ReleaseSmallConfirmItem(
                    group_id=group_id,
                    title=group.title,
                    year=group.year,
                    media_type=group.media_type,
                    poster=group.poster,
                    local_size=total_local,
                    cloud_size=total_cloud,
                    checked_at=checked_at,
                    strm_sizes=strm_sizes,
                    reason=f"网盘版本（{format_size(total_cloud)}）比本地文件（{format_size(total_local)}）小，确认后再释放本地文件",
                    created_at=now,
                )
                self._persist_locked()
                return 200, {"status": "needs_confirmation"}

            job = ReleaseJob(
                job_id=f"rel:{group_id}:{int(now * 1000)}",
                group_id=group_id,
                title=group.title,
                year=group.year,
                media_type=group.media_type,
                poster=group.poster,
                server_id=group.server_id,
                server_name=group.server_name,
                checked_at=checked_at,
                created_at=now,
                phase="delete_media",
                files=updated_files,
            )
            self._active_jobs[job.job_id] = job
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

    def _abort_job(self, job: ReleaseJob, *, reason: str, category: str = "manual_check") -> None:
        with self._lock:
            self._active_jobs.pop(job.job_id, None)
            self._persist_locked()
        self._executor.add_attention(
            item_id=f"release_abort:{job.job_id}",
            title=job.title,
            category=category,  # type: ignore[arg-type]
            reason=reason,
            retryable=False,
        )

    def _finish_job(self, job: ReleaseJob, *, activity: Optional[RecentCleanupActivity] = None) -> None:
        with self._lock:
            self._active_jobs.pop(job.job_id, None)
            self._completed_groups[job.group_id] = self._clock()
            # 只保留近 256 条去重记录
            if len(self._completed_groups) > 256:
                for k in sorted(self._completed_groups, key=lambda x: self._completed_groups[x])[:-256]:
                    self._completed_groups.pop(k, None)
            self._persist_locked()
        if activity is not None:
            self._executor.add_recent(activity)

    def _reverify_before_delete(self, job: ReleaseJob) -> Optional[str]:
        """动手前复核全部条件：checked_at 未超 2 小时、整理记录仍在、本地文件大小未变、种子仍合格。"""
        now = self._clock()
        if (now - float(job.checked_at)) > _CHECK_RESULT_MAX_AGE_SECONDS:
            return "网盘校验结果已超过 2 小时，已取消本次自动释放，等待下轮重新检查"

        for f in job.files:
            rec = self._get_history_fn(f.history_id)
            if rec is None or rec.status is not True or normalize_posix_path(str(rec.dest or "")) != f.local_mp_path:
                return "整理记录已发生变化，已取消本次自动释放"
            try:
                st = os.lstat(f.local_mp_path)
            except OSError:
                return "本地媒体库文件已不存在，已取消本次自动释放"
            if not stat.S_ISREG(st.st_mode) or st.st_size != f.local_size:
                return "本地媒体库文件大小已变化，已取消本次自动释放"

        # 复核非移动文件的种子条件
        if any(f.src_path for f in job.files):
            try:
                inventory = self._downloaders.inspect_all()
            except DownloaderQueryError as exc:
                return str(exc)
            if inventory.unavailable_downloaders:
                return "有下载器暂时离线，无法复核关联种子状态，已取消本次自动释放"
            protected = self._executor.protected_tags_folded
            min_secs = self._min_seeding_seconds()
            for f in job.files:
                if not f.src_path:
                    continue
                try:
                    matched, _, _, _ = self._find_related_torrents_fn(
                        inventory, f.src_path, f.downloader, f.download_hash, f.local_size
                    )
                except DownloaderQueryError as exc:
                    return str(exc)
                for t in matched.values():
                    try:
                        check_torrent_guard(t, protected_tags_folded=protected)
                    except Exception as exc:  # noqa: BLE001
                        return str(exc)
                    if t.is_downloading:
                        return f"种子「{t.name}」当前正在下载或校验，已取消本次自动释放"
                    s_sec = effective_seeding_seconds(t, now=now)
                    if s_sec is None or s_sec < min_secs:
                        return f"种子「{t.name}」做种时长不再满足门槛，已取消本次自动释放"
        return None

    def _verify_plex_parts(
        self,
        job: ReleaseJob,
        *,
        require_local_gone: bool,
    ) -> tuple[Literal["ok", "waiting", "strm_missing", "error"], str]:
        """仅用列表接口核对 Plex 中本地版本与 STRM 版本状态，绝不调用 /library/metadata/{id}。"""
        ep = self._endpoints_provider().get(job.server_name)
        if ep is None:
            return "error", f"暂时找不到 Plex「{job.server_name}」的连接配置"

        # 按 (section_id, section_type) 分组批量查询，避免逐条发请求
        by_sec: dict[tuple[str, str], set[str]] = {}
        for f in job.files:
            by_sec.setdefault((f.local_section_id, f.local_section_type), set()).add(f.local_rating_key)
            by_sec.setdefault((f.strm_section_id, f.strm_section_type), set()).add(f.strm_rating_key)

        fetched: dict[tuple[str, str], PlexMediaItemInfo] = {}
        try:
            for (sec_id, sec_type), rks in by_sec.items():
                got = self._client.fetch_section_items_media_info(ep, sec_id, sec_type, sorted(rks))
                for rk, info in got.items():
                    fetched[(sec_id, rk)] = info
        except PlexClientError as exc:
            return "error", f"查询 Plex 条目状态失败：{exc}"

        all_local_gone = True
        for f in job.files:
            strm_item = fetched.get((f.strm_section_id, f.strm_rating_key))
            if strm_item is None:
                return "strm_missing", f"释放中途条目「{f.title}」的 STRM 版本从 Plex 中消失，已中止释放并保留源文件与种子"
            strm_part = next(
                (p for p in strm_item.parts if p.is_strm and (p.part_id == f.strm_part_id or p.part_file == f.strm_path)),
                None,
            )
            if strm_part is None:
                return "strm_missing", f"释放中途条目「{f.title}」的 STRM 版本从 Plex 中消失，已中止释放并保留源文件与种子"
            if f.strm_plex_size and strm_part.size is not None and strm_part.size != f.strm_plex_size:
                return "strm_missing", f"释放中途条目「{f.title}」的 STRM 大小发生变化，已中止释放并保留源文件与种子"

            if require_local_gone:
                local_item = fetched.get((f.local_section_id, f.local_rating_key))
                if local_item is not None and any(p.part_file == f.local_plex_path for p in local_item.parts):
                    all_local_gone = False

        if require_local_gone and not all_local_gone:
            return "waiting", "已删除本地媒体库视频并触发扫描，等待 Plex 移除本地版本登记"
        return "ok", ""

    def _send_job_scans(self, job: ReleaseJob) -> bool:
        ep = self._endpoints_provider().get(job.server_name)
        if ep is None:
            return False
        sent_any = False
        seen: set[tuple[str, str]] = set()
        for f in job.files:
            key = (f.local_section_id, f.local_plex_dir)
            if key in seen:
                continue
            seen.add(key)
            try:
                self._client.refresh_section_path(ep, f.local_section_id, f.local_plex_dir)
                sent_any = True
            except PlexClientError as exc:
                logger.warning(f"Cirvel 释放本地触发 Plex 局部扫描失败（{f.local_plex_dir}）：{exc}")
                return False
        return sent_any

    def process_active_jobs(self, *, should_stop: Callable[[], bool] = lambda: False) -> None:
        """在共享后台线程推进全部到期释放本地任务，每步落盘、重启续做。"""
        with self._job_exec_lock:
            if not self.enabled or should_stop():
                return
            now = self._clock()
            with self._lock:
                due_ids = [
                    j.job_id for j in sorted(self._active_jobs.values(), key=lambda x: x.created_at)
                    if j.retry_after <= now
                ]
            for jid in due_ids:
                if should_stop() or not self.enabled:
                    return
                with self._lock:
                    job = self._active_jobs.get(jid)
                    job = job.model_copy(deep=True) if job is not None else None
                if job is not None:
                    self._step_job(job, should_stop=should_stop)

    def _step_job(self, job: ReleaseJob, *, should_stop: Callable[[], bool]) -> None:
        # Step 1: 删本地媒体库视频（留文件夹）并发局部扫描
        if job.phase == "delete_media":
            if not any(f.media_deleted for f in job.files):
                # 零进度动手前最后复核全部条件 + 确认 STRM 仍在 Plex
                if err := self._reverify_before_delete(job):
                    self._abort_job(job, reason=err)
                    return
                st_code, st_msg = self._verify_plex_parts(job, require_local_gone=False)
                if st_code == "strm_missing":
                    self._abort_job(job, reason=st_msg)
                    return
                if st_code == "error":
                    self._save_job(job.model_copy(update={"last_error": st_msg, "retry_after": self._clock() + 15.0}))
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
            job = job.model_copy(update={
                "phase": "wait_plex",
                "scan_sent_at": now if scan_ok else None,
                "last_scan_retry_at": now if scan_ok else None,
                "last_error": None if scan_ok else "发送 Plex 局部扫描失败，稍后自动重试",
                "retry_after": now + _WAIT_PLEX_POLL_SECONDS,
            })
            self._save_job(job)
            return

        # Step 2: 等 Plex 去掉本地版本并确认 STRM 版本还在；STRM 不见立刻停下报错！
        if job.phase == "wait_plex":
            now = self._clock()
            if job.scan_sent_at is None:
                if self._send_job_scans(job):
                    job = job.model_copy(update={"scan_sent_at": now, "last_scan_retry_at": now, "last_error": None})
                    self._save_job(job)
                else:
                    self._save_job(job.model_copy(update={"last_error": "发送 Plex 局部扫描失败，稍后自动重试", "retry_after": now + 15.0}))
                    return

            st_code, st_msg = self._verify_plex_parts(job, require_local_gone=True)
            if st_code == "strm_missing":
                self._abort_job(job, reason=st_msg)
                return
            if st_code == "error":
                self._save_job(job.model_copy(update={"last_error": st_msg, "retry_after": now + 15.0}))
                return
            if st_code == "waiting":
                last_retry = job.last_scan_retry_at or job.scan_sent_at or now
                if (now - last_retry) >= _WAIT_PLEX_RESCAN_SECONDS:
                    self._send_job_scans(job)
                    last_retry = now
                self._save_job(job.model_copy(update={
                    "last_scan_retry_at": last_retry,
                    "last_error": st_msg,
                    "retry_after": now + _WAIT_PLEX_POLL_SECONDS,
                }))
                return

            job = job.model_copy(update={
                "phase": "cleanup_companions",
                "files": [f.model_copy(update={"plex_local_gone": True}) for f in job.files],
                "last_error": None,
                "retry_after": 0.0,
            })
            if not self._save_job(job) or should_stop() or not self.enabled:
                return

        # Step 3: 删媒体库附属文件与空文件夹（共用清理函数）
        if job.phase == "cleanup_companions":
            roots = tuple(self._roots_provider())
            for idx, f in enumerate(job.files):
                if f.companions_cleaned:
                    continue
                if should_stop() or not self.enabled:
                    return
                mkind: MediaKind = "show" if f.local_section_type == "show" else "movie"
                _rem_files, _rem_dirs, freed_inc = cleanup_media_library_folder(
                    f.local_mp_path,
                    media_kind=mkind,
                    roots=roots,
                    delete_sync=None,
                    direct_rmdir=True,
                )
                job.files[idx] = f.model_copy(update={"companions_cleaned": True})
                job.freed_media_bytes += freed_inc
                if not self._save_job(job):
                    return
            job = job.model_copy(update={"phase": "cleanup_source", "last_error": None, "retry_after": 0.0})
            if not self._save_job(job) or should_stop() or not self.enabled:
                return

        # Step 4: 按单子删源文件、种子与整理记录（复用 1E 同一套执行器，不再查第二次网盘）
        if job.phase == "cleanup_source":
            if not job.source_cleanup_task_ids:
                # 删源文件前再核对一次 Plex STRM 仍在且大小未变（绝不访问网盘）
                st_code, st_msg = self._verify_plex_parts(job, require_local_gone=False)
                if st_code == "strm_missing":
                    self._abort_job(job, reason=st_msg)
                    return
                if st_code == "error":
                    self._save_job(job.model_copy(update={"last_error": st_msg, "retry_after": self._clock() + 15.0}))
                    return
                task_id = self._enqueue_source_cleanup_task(job)
                if task_id is None:
                    self._save_job(job.model_copy(update={
                        "last_error": "准备清理源文件与种子失败，稍后自动重试",
                        "retry_after": self._clock() + 30.0,
                    }))
                    return
                job = job.model_copy(update={"source_cleanup_task_ids": [task_id], "last_error": None})
                if not self._save_job(job):
                    return

            tid = job.source_cleanup_task_ids[0]
            task = self._executor.get_task(tid)
            if task is not None:
                self._executor.execute_task(task, should_stop=should_stop)
                if self._executor.is_task_active(tid):
                    self._save_job(job.model_copy(update={"retry_after": self._clock() + 15.0}))
                    return

            # 第 4 步已完成：写出合并的释放本地最近动态并收尾任务（与第 4 步任务共用 activity_id）
            act = RecentCleanupActivity(
                activity_id=f"req:release:{job.group_id}",
                kind="release_local",
                title=job.title,
                year=job.year,
                media_type=job.media_type,
                poster=job.poster,
                item_count=len(job.files),
                summary="",
                deleted_files=[
                    CleanupFileRecord(
                        name=PurePosixPath(f.local_mp_path).name,
                        path=f.local_mp_path,
                        storage="local",
                        size=f.local_size,
                        freed_size=job.freed_media_bytes if i == 0 else 0,
                    )
                    for i, f in enumerate(job.files)
                ],
                kept_notes=["已释放本地版本保留 STRM"],
                completed_at=self._clock(),
            )
            self._finish_job(job, activity=act.model_copy(update={"summary": f"已释放本地版本保留 STRM，释放 {len(job.files)} 个本地媒体文件"}))

    def _enqueue_source_cleanup_task(self, job: ReleaseJob) -> Optional[str]:
        """复用 1E 认种与 CleanupExecutor，为释放组构造一张统一的执行中任务并落盘。"""
        source_files: dict[str, int] = {}
        matched_torrents: dict[tuple[str, str], TorrentSnapshot] = {}
        file_ids: dict[tuple[str, str], set[int]] = {}
        del_sizes: dict[tuple[str, str], int] = {}
        histories: list[TaskHistoryItem] = []

        has_source = any(f.src_path for f in job.files)
        inventory: Optional[DownloaderInventory] = None
        if has_source:
            try:
                inventory = self._downloaders.inspect_all()
            except DownloaderQueryError:
                return None

        for f in job.files:
            rec = self._get_history_fn(f.history_id)
            if rec is not None and rec.status is True:
                histories.append(build_history_snapshot(rec))
            if f.src_path and inventory is not None:
                try:
                    m_t, f_ids, d_sz, v_files = self._find_related_torrents_fn(
                        inventory, f.src_path, f.downloader, f.download_hash, f.local_size
                    )
                except DownloaderQueryError:
                    return None
                matched_torrents.update(m_t)
                for k, s in f_ids.items():
                    file_ids.setdefault(k, set()).update(s)
                for k, sz in d_sz.items():
                    del_sizes[k] = max(del_sizes.get(k, 0), sz)
                source_files.update(v_files)

        video_exts = host_video_extensions()
        exclude_words = tuple(self._exclude_words_provider())
        t_items: list[TaskTorrentItem] = []
        comp_paths: set[str] = set()
        planned_videos = set(source_files.keys())

        if inventory is not None:
            removing_keys: set[tuple[str, str]] = set()
            torrent_files_map: dict[tuple[str, str], list[TorrentFileEntry]] = {}
            for key in sorted(matched_torrents):
                t = matched_torrents[key]
                del_ids = file_ids.get(key, set())
                ref_sz = del_sizes.get(key, 0)
                try:
                    all_files = inventory.get_files(t)
                except DownloaderQueryError:
                    return None
                torrent_files_map[key] = all_files
                has_video = any(is_video_path(fl.raw_name, video_exts) for fl in all_files)
                remaining = [
                    fl for fl in all_files
                    if fl.wanted and is_video_path(fl.raw_name, video_exts) and fl.file_id not in del_ids
                    and not self._is_non_main_feature_fn(fl, t.name, ref_sz, exclude_words)
                ]
                if has_video and not remaining:
                    removing_keys.add(key)
                    t_items.append(TaskTorrentItem(
                        downloader=t.downloader, hash=t.hash, raw_hash=t.raw_hash, name=t.name,
                        action="remove", save_path=t.mapped_save_path, cleanup_stop_dir=torrent_rmdir_stop_dir(t),
                        torrent_file_paths=[fl.mapped_path for fl in all_files if fl.mapped_path],
                    ))
                else:
                    t_items.append(TaskTorrentItem(
                        downloader=t.downloader, hash=t.hash, raw_hash=t.raw_hash, name=t.name,
                        action="keep", save_path=t.mapped_save_path, cleanup_stop_dir=torrent_rmdir_stop_dir(t),
                        unwanted_file_ids=sorted(del_ids),
                        remaining_videos=[PurePosixPath(fl.raw_name).name for fl in remaining],
                    ))

            for idx, item in enumerate(t_items):
                if item.action != "remove":
                    continue
                key = (item.downloader, item.hash)
                all_files = torrent_files_map[key]
                ref_sz = del_sizes.get(key, 0)
                t = matched_torrents[key]
                if self._has_peer_in_folder_fn is not None and self._has_peer_in_folder_fn(t, all_files, inventory, removing_keys):
                    t_items[idx] = item.model_copy(update={"rmdir_done": True})
                    continue
                comp_paths.update(
                    fl.mapped_path for fl in all_files
                    if fl.mapped_path and fl.mapped_path not in planned_videos and os.path.exists(fl.mapped_path)
                    and not (is_video_path(fl.raw_name, video_exts) and not self._is_non_main_feature_fn(fl, t.name, ref_sz, exclude_words))
                )

        dl_roots = tuple(self._download_roots_provider())
        first_src = next(iter(source_files), None)
        src_stop = (
            max((r for raw in dl_roots if (r := normalize_posix_path(raw)) and is_relative_to(first_src, r, strict=True)), key=lambda r: len(path_parts(r)), default=None)
            if (not t_items and first_src)
            else None
        )

        tid = f"relsrc:{job.job_id}"
        task = CleanupTask(
            task_id=tid,
            kind="plex_delete",
            phase="executing",
            title=job.title,
            media_title=job.title,
            year=job.year,
            media_type=job.media_type,
            poster=job.poster,
            created_at=self._clock(),
            server_key="release",
            request_id=job.group_id,
            files=[TaskFileItem(path=p, role="source", size=sz) for p, sz in sorted(source_files.items())]
            + [TaskFileItem(path=p, role="companion") for p in sorted(comp_paths)],
            torrents=t_items,
            histories=histories,
            source_cleanup_stop_dir=src_stop,
        )
        self._executor.accept_tasks([task])
        return tid

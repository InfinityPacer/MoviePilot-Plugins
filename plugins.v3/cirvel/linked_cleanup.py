"""
Cirvel 联动清理规划与调度模块。

按一个文件一张任务接收 Plex 删除事件与历史页删源事件，复用宿主分页查询与路径换算，
实现四种认种规则、正片识别与同目录共享跳过；持久化与五步执行委托给 CleanupExecutor。
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any, Optional

from pydantic import BaseModel

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.schemas.query import QueryPageRequest, QuerySort, QuerySortDirection, QuerySortField, TransferHistoryFilter
from app.sdk.logging import logger
from app.sdk.queries import get_transfer_history, list_transfer_history

from .cleanup_executor import (
    DEFAULT_PROTECTED_TAGS,
    RETRY_INTERVAL_SECONDS,
    CleanupExecutor,
    PermanentBlockError,
    RetryableStepError,
    TaskInvalidatedError,
    as_mapping,
    build_attention_notice_id,
    build_history_snapshot,
    build_task_activity,
    check_path_gone,
    check_torrent_guard,
    extract_fileitem_meta,
    format_size,
    has_valid_size,
    history_matches,
    host_video_extensions,
    is_local_storage,
    is_record_newer_than,
    is_video_path,
    parse_optional_int,
    parse_protected_tags,
    query_transfer_history,
    query_transfer_history_by_text,
    record_media_type,
    sizes_match,
    split_title_year,
    task_notice_id,
)
from .client import CirvelHttpClient, PlexServerEndpoint, fold_name, fold_parts, is_relative_to, is_vlib_path, normalize_posix_path, path_parts
from .cloud_delete import CloudDeleteBatchState, CloudDeleteManager, CloudRateLimitError, CloudStorageAdapter
from .delete_sync import _SEASON_DIR_RE
from .downloader_bridge import DownloaderBridge, DownloaderInventory, DownloaderQueryError, TorrentFileEntry, TorrentSnapshot, torrent_rmdir_stop_dir
from .schemas import (
    AttentionItem,
    CleanupTask,
    DownloadDeletedTorrentSnapshot,
    IntegrationEvent,
    IntegrationEventPart,
    LinkedCleanupStatus,
    MediaTypeKind,
    PlexServerStatus,
    RecentCleanupActivity,
    TaskFileItem,
    TaskHistoryItem,
    TaskTorrentItem,
)
from .subscribe_backfill import format_season_label

__all__ = ["DEFAULT_PROTECTED_TAGS", "RETRY_INTERVAL_SECONDS", "LinkedCleanupManager", "format_size", "parse_protected_tags"]

_MAX_DD_SNAPSHOTS = 50
_HISTORY_SNAPSHOT_WAIT_SECONDS = 30.0
_SORT_DESC = QuerySort(field=QuerySortField.ID, direction=QuerySortDirection.DESC)
_EXTRA_DIR_NAMES: frozenset[str] = frozenset({
    "sample", "samples", "extra", "extras", "bonus", "bonuses", "bonus features",
    "featurette", "featurettes", "trailer", "trailers", "behind the scenes",
    "deleted scenes", "interviews", "making of", "menu", "menus", "pv", "cm", "ncop", "nced", "sps",
    "花絮", "特典", "预告", "预告片", "样片",
})
_EXTRA_FILE_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(?:sample|trailer|ncop|nced|preview|promo|teaser|making[\s._\-]?of|behind[\s._\-]?the[\s._\-]?scenes)(?:$|[\s._\-\]\)\d])",
    re.IGNORECASE,
)
_SEASON_NUM_RE = re.compile(r"(\d+)")
_EP_SEASON_RE = re.compile(r"S(\d{1,2})E\d{1,3}", re.IGNORECASE)


def _parse_season_num(raw: Any) -> Optional[int]:
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    text = str(raw or "").strip()
    if not text:
        return None
    if m := _SEASON_NUM_RE.search(text):
        return int(m.group(1))
    return 0 if text.casefold() in {"specials", "sps", "特别篇"} else None


def _format_media_title(raw_title: str, *, year: Optional[int], mtype: Optional[MediaTypeKind], season: Optional[int]) -> tuple[str, Optional[int]]:
    clean, resolved_year = split_title_year(raw_title, year)
    if mtype == "tv" and clean and (label := format_season_label(season)):
        return f"{clean} · {label}", resolved_year
    return clean, resolved_year


def _infer_media_from_dest(dest: str) -> tuple[Optional[str], Optional[int], Optional[MediaTypeKind]]:
    """从整理目标路径（如 电影 (2016)/电影 (2016).mp4 或 剧名 (2001)/Season 01/...）推断作品名、年份与类型。"""
    segs = path_parts(dest)
    if not segs:
        return None, None, None
    stem = PurePosixPath(segs[-1]).stem
    if len(segs) >= 3 and _SEASON_DIR_RE.match(segs[-2]):
        title, year = _format_media_title(segs[-3], year=None, mtype="tv", season=_parse_season_num(segs[-2]))
        return (title or None), year, "tv"
    if (ep_m := _EP_SEASON_RE.search(stem)) and len(segs) >= 2:
        title, year = _format_media_title(segs[-2], year=None, mtype="tv", season=int(ep_m.group(1)))
        return (title or None), year, "tv"
    if len(segs) >= 2:
        folder_title, folder_year = split_title_year(segs[-2])
        if folder_year is not None:
            return folder_title, folder_year, "movie"
    stem_title, stem_year = split_title_year(stem)
    if stem_year is not None:
        return stem_title, stem_year, "movie"
    return None, None, None


class _UnmatchedHistorySkip(Exception):
    """未找到匹配整理记录，写入最近动态而不进入需要处理。"""


class _SilentSkip(Exception):
    """确认本地版本仍在或无需处理，安静结束任务，不进需要处理也不进动态。"""


def _media_stem(filename: str, video_exts: frozenset[str]) -> str:
    """去掉末尾 .strm（若有）与一层视频扩展名，得到用于比对的主名。"""
    name = (filename or "").strip()
    if name.lower().endswith(".strm"):
        name = name[:-5]
    p = PurePosixPath(name)
    return p.stem if p.suffix.lower() in video_exts else name


def _matches_exclude_words(targets: Sequence[str], exclude_words: Sequence[str]) -> bool:
    for raw_word in exclude_words:
        if not (word := str(raw_word or "").strip()):
            continue
        for target in targets:
            if not target:
                continue
            try:
                if re.search(word, target, re.IGNORECASE):
                    return True
            except re.error:
                if word.casefold() in target.casefold():
                    return True
    return False


def _is_extra_name(entry: TorrentFileEntry, *, torrent_name: str, exclude_words: Sequence[str]) -> bool:
    """命中用户整理屏蔽词、常见花絮目录名或样片/预告文件名时返回 True。"""
    if exclude_words and _matches_exclude_words((entry.mapped_path, entry.raw_name, entry.canonical_rel_path), exclude_words):
        return True
    segs = tuple(s for s in PurePosixPath(entry.canonical_rel_path.replace("\\", "/").lstrip("/")).parts if s and s != "/")
    dir_segs = segs[1:-1] if len(segs) >= 3 else (segs[:1] if (len(segs) == 2 and segs[0].casefold() != torrent_name.strip().casefold()) else ())
    if any(seg.strip().casefold() in _EXTRA_DIR_NAMES for seg in dir_segs):
        return True
    return bool((stem := PurePosixPath(entry.raw_name).stem) and _EXTRA_FILE_RE.search(stem))


def _ends_with_segments(full_path: str, rel_path: str) -> bool:
    fp = path_parts(full_path)
    rp = tuple(s for s in PurePosixPath(rel_path.replace("\\", "/").lstrip("/")).parts if s and s != "/")
    return bool(fp and rp and len(fp) >= len(rp) and fp[-len(rp) :] == rp)


def _event_title(ev: IntegrationEvent, part: IntegrationEventPart) -> str:
    if (item := ev.item) is not None:
        if item.type == "episode" and (show := split_title_year(item.show_title or item.title or "")[0]):
            if item.season is not None and item.episode is not None:
                return f"{show} S{item.season:02d}E{item.episode:02d}"
            if item.season is not None and (label := format_season_label(item.season)):
                return f"{show} · {label}"
            return show
        if item.title:
            return split_title_year(item.title)[0]
    return PurePosixPath(normalize_posix_path(part.path)).name or part.path or ev.event_id


def _event_media_meta(ev: IntegrationEvent) -> tuple[Optional[str], Optional[int], Optional[MediaTypeKind]]:
    if (item := ev.item) is None:
        return None, None, None
    mtype: Optional[MediaTypeKind] = "tv" if item.type == "episode" else ("movie" if item.type == "movie" else None)
    raw_title = (item.show_title or item.title) if item.type == "episode" else item.title
    mtitle, myear = split_title_year(raw_title or "", item.year) if isinstance(raw_title, str) else ("", item.year)
    return (mtitle or None), myear, mtype


def _verify_source_size(path: str, st: os.stat_result, expected_size: Optional[int]) -> None:
    if not stat.S_ISREG(st.st_mode):
        raise PermanentBlockError("源文件不是普通文件，未自动清理，请手动核对", category="manual_check", location=path, size=expected_size)
    if has_valid_size(expected_size) and st.st_size != expected_size:
        raise PermanentBlockError("源文件大小与整理记录不一致，可能是重新下载的文件，未自动清理，请手动核对", category="manual_check", location=path, size=st.st_size)


def _match_hardlink_torrents(
    inventory: DownloaderInventory,
    *,
    file_size: int,
    file_dev: int,
    file_ino: int,
    matched: Mapping[tuple[str, str], TorrentSnapshot],
    hit: Callable[[TorrentSnapshot, TorrentFileEntry], None],
    video_files: dict[str, int],
) -> None:
    """复用按设备一次性构建的硬链接索引找出同设备同编号的硬链接辅种并登记其路径。"""
    for t, f in inventory.find_hardlink_matches(file_size=file_size, file_dev=file_dev, file_ino=file_ino):
        if (t.downloader, t.hash) not in matched:
            hit(t, f)
            video_files[f.mapped_path] = file_size


def _expand_rule4_and_peers(
    inventory: DownloaderInventory,
    *,
    anchor: Optional[tuple[str, int, str, Optional[int]]],
    rec_hash: Optional[str],
    matched: dict[tuple[str, str], TorrentSnapshot],
    hit: Callable[[TorrentSnapshot, TorrentFileEntry], None],
    video_files: dict[str, int],
) -> None:
    """按名称与总字节数找另存辅种，再把共用该另存文件路径或硬链接的其余种子一并纳入。"""
    if not anchor or not anchor[0] or anchor[1] <= 0:
        return
    a_name, a_total, a_rel, a_fsize = anchor
    new_copies: list[tuple[str, os.stat_result]] = []
    for t in inventory.by_total_size(a_total):
        if (t.downloader, t.hash) in matched or t.name != a_name:
            continue
        t_files = inventory.get_files(t)
        if has_valid_size(a_fsize):
            r4 = [f for f in t_files if f.canonical_rel_path == a_rel and f.size == a_fsize] or [f for f in t_files if f.size == a_fsize]
        else:
            r4 = [f for f in t_files if f.canonical_rel_path == a_rel]
        if len(r4) != 1:
            continue
        hit(t, r4[0])
        if t.mapped_save_path and r4[0].mapped_path:
            try:
                hst = os.lstat(r4[0].mapped_path)
            except OSError:
                hst = None
            if hst is not None and stat.S_ISREG(hst.st_mode) and sizes_match(hst.st_size, a_fsize):
                video_files[r4[0].mapped_path] = hst.st_size
                new_copies.append((r4[0].mapped_path, hst))

    if not new_copies:
        return
    copy_paths = {cp for cp, _ in new_copies}
    for ot in inventory.candidates_for_paths(list(copy_paths)):
        if (ot.downloader, ot.hash) in matched:
            continue
        for f in inventory.get_files(ot):
            if f.mapped_path in copy_paths and (f.wanted or ot.hash == rec_hash):
                hit(ot, f)
    for _cp, hst in new_copies:
        if hst.st_nlink >= 2:
            _match_hardlink_torrents(inventory, file_size=hst.st_size, file_dev=hst.st_dev, file_ino=hst.st_ino, matched=matched, hit=hit, video_files=video_files)


class LinkedCleanupManager:
    """管理联动清理的事件接收、认种规划、历史页删源收尾与状态聚合。"""

    def __init__(
        self,
        *,
        downloader_bridge: Optional[DownloaderBridge] = None,
        cloud_storage_adapter: Optional[CloudStorageAdapter] = None,
        http_client: Optional[CirvelHttpClient] = None,
        list_history_fn: Callable[..., Any] = list_transfer_history,
        get_history_fn: Callable[[int], Any] = get_transfer_history,
        transfer_history_factory: Callable[[], TransferHistoryOper] = TransferHistoryOper,
        download_history_factory: Callable[[], DownloadHistoryOper] = DownloadHistoryOper,
        servers_provider: Callable[[], Sequence[PlexServerStatus]] = lambda: (),
        endpoints_provider: Callable[[], dict[str, PlexServerEndpoint]] = lambda: {},
        roots_provider: Callable[[], Sequence[str]] = lambda: (),
        media_roots_provider: Optional[Callable[[], Sequence[str]]] = None,
        delete_sync: Optional[Any] = None,
        exclude_words_provider: Callable[[], Sequence[str]] = lambda: (),
        save_tasks: Callable[[list[dict[str, Any]]], None] = lambda _: None,
        save_processed_events: Callable[[list[str]], None] = lambda _: None,
        save_state_log: Callable[[dict[str, Any]], None] = lambda _: None,
        save_cloud_mappings: Callable[[dict[str, Any]], None] = lambda _: None,
        wake_worker: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.time,
        retry_interval_seconds: float = RETRY_INTERVAL_SECONDS,
    ) -> None:
        self._downloaders = downloader_bridge or DownloaderBridge()
        self._list_history_fn, self._get_history_fn = list_history_fn, get_history_fn
        self._servers_provider, self._roots_provider, self._exclude_words_provider = servers_provider, roots_provider, exclude_words_provider
        self._media_roots_provider = media_roots_provider or roots_provider
        self._delete_sync = delete_sync
        self._wake_worker, self._clock = wake_worker, clock
        self._retry_interval = max(1.0, float(retry_interval_seconds))
        self._executor = CleanupExecutor(
            downloader_bridge=self._downloaders, get_history_fn=get_history_fn,
            transfer_history_factory=transfer_history_factory, download_history_factory=download_history_factory,
            save_tasks=save_tasks, save_processed_events=save_processed_events, save_state_log=save_state_log,
            clock=clock, retry_interval_seconds=self._retry_interval,
        )
        self._cloud_delete = CloudDeleteManager(
            storage_adapter=cloud_storage_adapter,
            list_history_fn=list_history_fn,
            servers_provider=servers_provider,
            endpoints_provider=endpoints_provider,
            http_client=http_client or CirvelHttpClient(),
            save_mappings=save_cloud_mappings,
            clock=clock,
            retry_interval_seconds=self._retry_interval,
        )
        self._lock, self._exec_lock = threading.RLock(), threading.Lock()
        self._enabled, self._cloud_delete_enabled = False, False
        self._download_deleted: dict[str, DownloadDeletedTorrentSnapshot] = {}

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def cloud_delete_enabled(self) -> bool:
        with self._lock:
            return self._cloud_delete_enabled

    @property
    def any_delete_enabled(self) -> bool:
        with self._lock:
            return self._enabled or self._cloud_delete_enabled

    @property
    def executor(self) -> CleanupExecutor:
        return self._executor

    @property
    def cloud_delete(self) -> CloudDeleteManager:
        return self._cloud_delete

    def _active_task_kinds(self) -> frozenset[str]:
        with self._lock:
            kinds: set[str] = set()
            if self._enabled:
                kinds.update({"plex_delete", "history_source_cleanup"})
            if self._cloud_delete_enabled:
                kinds.update({"cloud_delete", "cloud_strm_delete"})
            return frozenset(kinds)

    def configure(
        self,
        *,
        enabled: bool,
        protected_tags: Sequence[str],
        cloud_delete_enabled: bool = False,
        plugin_enabled: bool = True,
    ) -> None:
        self._executor.set_protected_tags(protected_tags)
        with self._lock:
            self._enabled = bool(enabled)
            self._cloud_delete_enabled = bool(cloud_delete_enabled)
        if plugin_enabled and not cloud_delete_enabled:
            self.cancel_pending_cloud_tasks()

    def load_persisted(
        self,
        *,
        raw_tasks: Any = None,
        raw_processed_events: Any = None,
        raw_state_log: Any = None,
        raw_cloud_mappings: Any = None,
    ) -> None:
        self._executor.load_persisted(raw_tasks=raw_tasks, raw_processed_events=raw_processed_events, raw_state_log=raw_state_log)
        self._cloud_delete.load_persisted(raw_cloud_mappings)

    def get_status(self) -> LinkedCleanupStatus:
        tasks, attention, recent = self._executor.snapshot_state()
        return LinkedCleanupStatus(enabled=self.enabled, protected_tags=self._executor.protected_tags, tasks=tasks, attention_items=attention, recent_activities=recent)

    def has_pending_work(self) -> bool:
        kinds = self._active_task_kinds()
        return bool(kinds) and self._executor.has_tasks(kinds=kinds, auto_only=True)

    def next_retry_wait_seconds(self) -> Optional[float]:
        kinds = self._active_task_kinds()
        return self._executor.next_wait_seconds(kinds=kinds) if kinds else None

    def retry_task_now(self, task_id: str) -> bool:
        if not self.any_delete_enabled:
            return False
        ok = self._executor.retry_task_now(task_id)
        if ok:
            self._wake_worker()
        return ok

    def cancel_pending_cloud_tasks(self) -> int:
        """用户关掉「删除网盘文件」开关时作废全部未删完的网盘与反向清 STRM 任务并记入最近动态。"""
        removed = self._executor.cancel_tasks(lambda t: t.kind in {"cloud_delete", "cloud_strm_delete"})
        if not removed:
            return 0
        now = self._clock()
        cloud_cnt = sum(1 for t in removed if t.kind == "cloud_delete")
        strm_cnt = len(removed) - cloud_cnt
        parts = ([f"{cloud_cnt} 个网盘文件未删除"] if cloud_cnt else []) + ([f"{strm_cnt} 个 STRM 版本未移除"] if strm_cnt else [])
        note = f"已停止，还有 {'、'.join(parts)}"
        group_keys = {
            (f"req:{t.server_key or ''}:{t.request_id}" if t.request_id else None)
            for t in removed
        }
        head = removed[0]
        if len(group_keys) == 1 and (single_gk := next(iter(group_keys))) is not None:
            act_id = single_gk
            title = head.media_title or head.title
            year, mtype, poster = head.year, head.media_type, head.poster
        else:
            act_id = f"stop:cloud:{int(now * 1000)}"
            title = head.media_title or head.title if len(removed) == 1 else f"{head.media_title or head.title} 等 {len(removed)} 项"
            year, mtype, poster = (head.year, head.media_type, head.poster) if len(removed) == 1 else (None, None, None)
        keys = list(dict.fromkeys(f"ev:{t.event_key}" if t.event_key else f"task:{t.task_id}" for t in removed))
        self._executor.add_recent(RecentCleanupActivity(
            activity_id=act_id,
            kind="cloud_delete",
            title=title,
            year=year,
            media_type=mtype,
            poster=poster,
            item_count=len(keys),
            counted_item_keys=keys,
            summary=note,
            kept_notes=[note],
            completed_at=now,
        ))
        return len(removed)

    def invalidate_mapping_cloud_tasks(self) -> int:
        """目录对应变化后，作废不再匹配当前目录对应的未完成删网盘与反向清 STRM 待办。"""
        removed = self._executor.cancel_tasks(
            lambda t: (t.kind == "cloud_delete" and not self._cloud_delete.current_mapping_for_task(t)[0])
            or (
                t.kind == "cloud_strm_delete"
                and not self._cloud_delete.match_reverse_mappings(t.cloud_storage or "", t.cloud_path or "", server_key=t.server_key)
            )
        )
        now = self._clock()
        for t in removed:
            self._executor.add_recent(build_task_activity(
                t, now=now, kept_notes=["网盘目录对应已修改或删除，网盘文件未删除"],
            ))
        return len(removed)

    def ignore_task(self, task_id: str) -> bool:
        return self._executor.ignore_task(task_id)

    def record_download_deleted(self, event_data: Any) -> None:
        data = as_mapping(event_data)
        if not isinstance(torrents := data.get("torrents"), list):
            return
        raw_hash, now = str(data.get("hash") or "").strip().lower(), self._clock()
        snaps = [
            DownloadDeletedTorrentSnapshot(
                hash=h, downloader=str(e.get("downloader") or "").strip() or None, title=t, total_size=sz,
                save_path=normalize_posix_path(str(e.get("save_path") or "")) or None,
                content_path=normalize_posix_path(str(e.get("content_path") or e.get("path") or "")) or None, recorded_at=now,
            )
            for e in torrents
            if isinstance(e, Mapping) and (h := str(e.get("hash") or raw_hash).strip().lower())
            and (t := str(e.get("title") or "").strip()) and (sz := parse_optional_int(e.get("size")) or 0) > 0
        ]
        if not snaps:
            return
        with self._lock:
            for s in snaps:
                self._download_deleted[s.hash] = s
            if len(self._download_deleted) > _MAX_DD_SNAPSHOTS:
                for stale in sorted(self._download_deleted.values(), key=lambda x: x.recorded_at)[: len(self._download_deleted) - _MAX_DD_SNAPSHOTS]:
                    self._download_deleted.pop(stale.hash, None)

    def _resolve_history_deleted_media(
        self,
        data: Mapping[str, Any],
        *,
        hid: Optional[int],
        src: str,
        dest: str,
        raw_hash: Optional[str],
    ) -> tuple[Optional[str], Optional[int], Optional[MediaTypeKind], Optional[str]]:
        """按 事件字段 -> 整理记录 -> 同批任务 -> 整理目标路径 依次解析历史删源动态的作品名、年份、类型与海报。"""
        if raw_t := str(data.get("title") or "").strip():
            mtype = record_media_type(data.get("type"))
            season = _parse_season_num(data.get("seasons") if data.get("seasons") is not None else data.get("season"))
            title, year = _format_media_title(raw_t, year=parse_optional_int(data.get("year")), mtype=mtype, season=season)
            poster = str(data.get("image") or data.get("poster") or "").strip() or None
            if title:
                return title, year, mtype, poster

        rec = None
        try:
            if hid is not None and data.get("history_deleted") is not True:
                rec = self._get_history_fn(hid)
            if rec is None and raw_hash:
                page = self._list_history_fn(TransferHistoryFilter(status=True, download_hash=raw_hash), QueryPageRequest(page=1, count=1, sort=_SORT_DESC))
                rec = page.items[0] if page.items else None
            if rec is None and src:
                page = self._list_history_fn(TransferHistoryFilter(status=True, src=src), QueryPageRequest(page=1, count=1, sort=_SORT_DESC))
                rec = page.items[0] if page.items else None
        except Exception:  # noqa: BLE001
            rec = None
        if rec is not None and (rec_t := str(rec.title or "").strip()):
            mtype = record_media_type(rec.type)
            season = _parse_season_num(rec.seasons)
            if season is None and mtype == "tv" and dest:
                segs = path_parts(dest)
                if len(segs) >= 3 and _SEASON_DIR_RE.match(segs[-2]):
                    season = _parse_season_num(segs[-2])
                elif ep_m := _EP_SEASON_RE.search(PurePosixPath(segs[-1]).stem if segs else ""):
                    season = int(ep_m.group(1))
            title, year = _format_media_title(rec_t, year=parse_optional_int(rec.year), mtype=mtype, season=season)
            poster = str(rec.image or "").strip() or None
            if title:
                return title, year, mtype, poster

        if raw_hash and (peer := self._executor.find_hash_peer_meta(raw_hash)) is not None:
            return peer

        if dest:
            title, year, mtype = _infer_media_from_dest(dest)
            if title:
                return title, year, mtype, None
        return None, None, None, None

    def enqueue_history_deleted(self, event_data: Any) -> bool:
        """历史页删源（含已不在）后建本地收尾任务，删网盘文件且命中目录对应时按 Plex 各自建反向移 STRM 任务。"""
        data = as_mapping(event_data)
        now, hid = self._clock(), parse_optional_int(data.get("history_id"))
        dest = normalize_posix_path(str(data.get("dest") or ""))
        new_tasks: list[CleanupTask] = []
        if self.enabled and str(data.get("source_status") or "").strip().lower() in {"deleted", "already_missing"}:
            src = normalize_posix_path(str(data.get("src") or ""))
            if src and is_local_storage(str(data.get("src_storage") or "").strip() or None):
                src_sz, src_dev, src_ino = extract_fileitem_meta(data.get("src_fileitem"))
                raw_hash = str(data.get("download_hash") or "").strip().lower() or None
                suffix = hashlib.sha1(src.encode("utf-8")).hexdigest()[:8]
                mtitle, myear, mtype, mposter = self._resolve_history_deleted_media(data, hid=hid, src=src, dest=dest, raw_hash=raw_hash)
                new_tasks.append(CleanupTask(
                    task_id=f"hist:{hid or 0}:{int(now * 1000)}:{suffix}", kind="history_source_cleanup", phase="waiting",
                    title=mtitle or PurePosixPath(src).name or src, media_title=mtitle, year=myear, media_type=mtype, poster=mposter,
                    created_at=now, history_src=src,
                    history_src_dev=src_dev, history_src_ino=src_ino, history_src_size=src_sz, history_hash=raw_hash, history_id=hid,
                ))
        if self.cloud_delete_enabled and str(data.get("destination_status") or "").strip().lower() in {"deleted", "already_missing"}:
            dest_storage = str(data.get("dest_storage") or "").strip()
            if dest and dest_storage and not is_local_storage(dest_storage):
                if rev_maps := self._cloud_delete.match_reverse_mappings(dest_storage, dest):
                    suffix = hashlib.sha1(f"{dest_storage}:{dest}".encode("utf-8")).hexdigest()[:8]
                    resolved_storage = self._cloud_delete.resolve_storage_id(dest_storage)
                    title, rev_year = split_title_year(PurePosixPath(dest).stem or PurePosixPath(dest).name or dest)
                    server_keys = self._cloud_delete.reverse_target_server_keys(rev_maps)
                    for idx, srv_key in enumerate(server_keys):
                        tid = f"revstrm:{hid or 0}:{int(now * 1000)}:{suffix}" if len(server_keys) == 1 else f"revstrm:{hid or 0}:{int(now * 1000)}:{suffix}:s{idx}"
                        new_tasks.append(CleanupTask(
                            task_id=tid, kind="cloud_strm_delete", phase="waiting",
                            title=title, year=rev_year, created_at=now, server_key=srv_key,
                            cloud_storage=resolved_storage, cloud_path=dest, history_id=hid,
                        ))
        if not new_tasks:
            return False
        self._executor.accept_tasks(new_tasks)
        self._wake_worker()
        return True

    def _new_batch_loader(self) -> tuple[Callable[[], DownloaderInventory], Callable[[], Optional[DownloaderInventory]]]:
        return self._downloaders.make_batch_loader(wrap_error=lambda exc: RetryableStepError(str(exc), category="downloader_offline"))

    def accept_events(self, server_key: str, events: Sequence[IntegrationEvent]) -> int:
        """收下一批删除事件，按已开开关为本地清理与网盘删除建任务并全部落盘后才返回。"""
        with self._lock:
            linked_on, cloud_on = self._enabled, self._cloud_delete_enabled
        if not (linked_on or cloud_on) or not events:
            return 0
        new_tasks: list[CleanupTask] = []
        skip_keys: list[str] = []
        seen_keys: set[str] = set()
        video_exts = host_video_extensions()
        now = self._clock()
        server_id = server_key[3:] if server_key.startswith("id:") else None
        for ev in events:
            event_key = f"{server_key}:{ev.event_id}"
            if event_key in seen_keys or self._executor.is_event_known(event_key):
                continue
            seen_keys.add(event_key)
            if ev.type != "media.deleted":
                skip_keys.append(event_key)
                continue

            local_parts = [p for p in ev.deleted_parts if str(p.kind or "").strip().lower() == "local" and p.path and not p.path.lower().endswith(".strm")]
            strm_parts = [p for p in ev.deleted_parts if p.path and (str(p.kind or "").strip().lower() == "strm" or p.path.lower().endswith(".strm"))]
            has_local_remaining = any(str(p.kind or "").strip().lower() == "local" and p.path and not p.path.lower().endswith(".strm") for p in ev.remaining_parts)
            remaining_strms = [
                p for p in ev.remaining_parts
                if p.path and not is_vlib_path(p.path) and (str(p.kind or "").strip().lower() == "strm" or p.path.lower().endswith(".strm"))
            ]
            event_time = float(ev.time) if (ev.time is not None and ev.time > 0) else now

            ev_tasks: list[CleanupTask] = []
            mtitle, myear, mtype = _event_media_meta(ev)
            if linked_on:
                chosen: list[tuple[IntegrationEventPart, str]] = [(p, "local") for p in local_parts]
                if not has_local_remaining and strm_parts:
                    local_stems = {
                        (fold_name(segs[-2]), fold_name(_media_stem(segs[-1], video_exts)))
                        for lp in local_parts if len(segs := path_parts(lp.path)) >= 2
                    }
                    for sp in strm_parts:
                        if len(segs := path_parts(sp.path)) >= 2 and (fold_name(segs[-2]), fold_name(_media_stem(segs[-1], video_exts))) in local_stems:
                            continue
                        chosen.append((sp, "strm"))
                for idx, (p, p_kind) in enumerate(chosen):
                    ev_tasks.append(CleanupTask(
                        task_id=f"plex:{event_key}:{idx}", kind="plex_delete", phase="waiting",
                        title=_event_title(ev, p), media_title=mtitle, year=myear, media_type=mtype,
                        created_at=now, event_key=event_key, request_id=ev.request_id, server_key=server_key,
                        part_path=p.path, part_kind="strm" if p_kind == "strm" else "local", part_size=p.size,
                        item_type=ev.item.type if ev.item is not None else None, library_id=ev.item.library_id if ev.item is not None else None,
                        event_time=event_time,
                        remaining_strms=list(remaining_strms) if p_kind == "strm" else [],
                    ))

            if cloud_on:
                for idx, sp in enumerate(strm_parts):
                    if is_vlib_path(sp.path):
                        continue
                    try:
                        matched_map = self._cloud_delete.match_mapping(sp.path, server_id=server_id)
                    except PermanentBlockError as exc:
                        ev_gk = f"req:{server_key}:{ev.request_id}" if ev.request_id else f"ev:{event_key}"
                        self._executor.add_attention(
                            item_id=build_attention_notice_id(ev_gk, str(exc), fallback_id=f"cloud:{event_key}:{idx}"),
                            title=_event_title(ev, sp), year=myear, category=exc.category,
                            reason=str(exc), location=exc.location or sp.path, size=sp.size, retryable=False,
                        )
                        continue
                    ev_tasks.append(CleanupTask(
                        task_id=f"cloud:{event_key}:{idx}", kind="cloud_delete", phase="waiting",
                        title=_event_title(ev, sp), media_title=mtitle, year=myear, media_type=mtype,
                        created_at=now, event_key=event_key, request_id=ev.request_id, server_key=server_key,
                        part_path=sp.path, part_kind="strm", part_size=sp.size,
                        item_type=ev.item.type if ev.item is not None else None, library_id=ev.item.library_id if ev.item is not None else None,
                        event_time=event_time,
                        remaining_strms=list(remaining_strms),
                        cloud_source="mapping" if matched_map is not None else "history",
                        mapping_id=matched_map.mapping_id if matched_map is not None else None,
                        cloud_storage=matched_map.storage if matched_map is not None else None,
                    ))

            if not ev_tasks:
                skip_keys.append(event_key)
                continue
            new_tasks.extend(ev_tasks)
        if new_tasks:
            self._executor.accept_tasks(new_tasks)
        for key in skip_keys:
            self._executor.mark_event_processed(key)
        if new_tasks:
            self._wake_worker()
        return len(new_tasks)

    def process_pending(self, *, should_stop: Callable[[], bool] = lambda: False, after_task: Callable[[], None] = lambda: None) -> None:
        with self._exec_lock:
            kinds = self._active_task_kinds()
            if not kinds or should_stop():
                return
            get_inv, peek_inv = self._new_batch_loader()
            cloud_batch = CloudDeleteBatchState()
            due_ids = self._executor.due_task_ids(kinds=kinds)
            rev_tasks = [t for tid in due_ids if (t := self._executor.get_task(tid)) is not None and t.kind == "cloud_strm_delete"]
            if rev_tasks:
                self._cloud_delete.prepare_reverse_batch(rev_tasks, batch=cloud_batch)
            for tid in due_ids:
                if should_stop() or not self._active_task_kinds():
                    return
                self._run_task(tid, get_inv=get_inv, peek_inv=peek_inv, cloud_batch=cloud_batch, should_stop=should_stop)
                after_task()

    def _run_task(
        self,
        task_id: str,
        *,
        get_inv: Callable[[], DownloaderInventory],
        peek_inv: Callable[[], Optional[DownloaderInventory]],
        cloud_batch: CloudDeleteBatchState,
        should_stop: Callable[[], bool],
    ) -> None:
        task = self._executor.get_task(task_id)
        if task is None or should_stop() or task.kind not in self._active_task_kinds():
            return
        if task.kind in {"cloud_delete", "cloud_strm_delete"}:
            try:
                if task.kind == "cloud_delete":
                    depth = max(2, self._plex_tail_depth(task.server_key, task.item_type, task.library_id, task.part_path or ""))
                    activity = self._cloud_delete.execute_cloud_task(
                        task, depth=depth, batch=cloud_batch, on_task_bound=self._executor.save_task,
                        should_stop=should_stop, is_task_active=self._executor.is_task_active,
                    )
                    if activity is not None:
                        self._executor.finish_task(task, activity=activity)
                else:
                    finished, activity = self._cloud_delete.execute_reverse_strm_task(
                        task, batch=cloud_batch, should_stop=should_stop, is_task_active=self._executor.is_task_active,
                    )
                    if finished:
                        self._executor.finish_task(task, activity=activity)
            except TaskInvalidatedError as exc:
                self._executor.finish_task(task, activity=build_task_activity(task, now=self._clock(), kept_notes=[str(exc)]))
            except CloudRateLimitError as exc:
                self._executor.defer_task(
                    task, str(exc), category="cloud_rate_limit", retry_delay_seconds=exc.retry_delay_seconds,
                    location=exc.location, increment_attempts=not exc.paused_skip,
                )
            except RetryableStepError as exc:
                self._executor.defer_task(
                    task, str(exc), category=exc.category, retry_delay_seconds=exc.retry_delay_seconds,
                    location=exc.location, size=exc.size, manual_retry_only=exc.manual_retry_only,
                )
            except PermanentBlockError as exc:
                self._executor.finish_task(task, notice=AttentionItem(
                    item_id=task_notice_id(task, str(exc)), title=task.title, year=task.year, category=exc.category, reason=str(exc),
                    location=exc.location or task.part_path or task.cloud_path, size=exc.size if exc.size is not None else task.part_size, retryable=False, created_at=self._clock(),
                ))
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 处理网盘清理任务「{task.task_id}」出错：{type(exc).__name__}")
                self._executor.defer_task(task, "处理网盘清理时发生异常，稍后会自动重试，请检查网盘与 Plex 连接", category="disk_offline", location=task.part_path or task.cloud_path)
            return

        if task.phase == "executing":
            if not any(f.done for f in task.files) and not any(t.torrent_done or t.rmdir_done for t in task.torrents) and not any(h.done for h in task.histories):
                task = task.model_copy(update={"phase": "waiting", "files": [], "torrents": [], "histories": [], "offline_downloaders": [], "post_exec_defer": None})
            else:
                if self._executor.execute_task(task, batch_inventory=peek_inv(), should_stop=should_stop):
                    self._cleanup_plex_deleted_media_companions(task)
                return
        try:
            (self._advance_plex_task if task.kind == "plex_delete" else self._advance_history_task)(task, get_inv=get_inv, should_stop=should_stop)
        except _SilentSkip:
            self._executor.finish_task(task)
        except _UnmatchedHistorySkip:
            self._executor.finish_task(task, activity=build_task_activity(
                task, now=self._clock(), kept_notes=["没有找到对应的整理记录，未改动源文件和种子"],
            ))
        except TaskInvalidatedError as exc:
            self._executor.finish_task(task, activity=build_task_activity(task, now=self._clock(), kept_notes=[str(exc)]))
        except (RetryableStepError, DownloaderQueryError) as exc:
            if isinstance(exc, RetryableStepError):
                self._executor.defer_task(task, str(exc), category=exc.category, retry_delay_seconds=exc.retry_delay_seconds, location=exc.location, size=exc.size)
            else:
                self._executor.defer_task(task, str(exc), category="downloader_offline")
        except PermanentBlockError as exc:
            self._executor.finish_task(task, notice=AttentionItem(
                item_id=task_notice_id(task, str(exc)), title=task.title, year=task.year, category=exc.category, reason=str(exc),
                location=exc.location or task.part_path or task.history_src, size=exc.size if exc.size is not None else task.part_size, retryable=False, created_at=self._clock(),
            ))
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 处理联动清理任务「{task.task_id}」出错：{exc}")
            self._executor.defer_task(task, "处理联动清理任务时读取数据失败，稍后会自动重试，请检查 MoviePilot 状态", category="manual_check")

    def _plex_tail_depth(self, server_key: Optional[str], item_type: Optional[str], library_id: Optional[str], part_path: str) -> int:
        if item_type != "episode" or len(segs := path_parts(norm := normalize_posix_path(part_path))) < 3:
            return 2
        for srv in self._servers_provider():
            if server_key and not (server_key.startswith("id:") and srv.server_id == server_key[3:]):
                continue
            for lib in srv.libraries:
                if (not library_id or lib.id == library_id) and any((nl := normalize_posix_path(loc)) and is_relative_to(norm, nl) and len(segs) - len(path_parts(nl)) == 2 for loc in lib.locations):
                    return 2
        return 3

    def _resolve_or_verify_history(self, task: CleanupTask) -> TaskHistoryItem:
        roots = tuple(self._roots_provider())
        is_local_del = task.part_kind == "local"
        if (bound := task.bound_history) is not None:
            current = self._get_history_fn(bound.history_id)
            if current is None or not history_matches(current, bound):
                raise TaskInvalidatedError("等待期间整理记录已变化（可能已重新下载并整理），已取消本次清理，无需处理")
            if is_local_storage(bound.dest_storage):
                if (state := check_path_gone(bound.dest, roots=roots, allow_empty_root=is_local_del, expected_dev=bound.dest_dev)) == "present":
                    raise TaskInvalidatedError("媒体库里的这个文件已重新出现，已取消本次清理，无需处理")
                if state == "unreadable":
                    raise RetryableStepError("媒体库目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", category="disk_offline", location=bound.dest)
            return bound

        part_segs = path_parts(task.part_path or "")
        if len(part_segs) < 2:
            raise PermanentBlockError("删除事件缺少有效路径，无法匹配整理记录，未自动清理，请手动核对", category="manual_check", location=task.part_path)
        depth = max(2, self._plex_tail_depth(task.server_key, task.item_type, task.library_id, task.part_path or ""))
        if len(part_segs) < depth:
            raise PermanentBlockError("删除事件里的文件路径层级不足，无法匹配整理记录，未自动清理，请手动核对", category="manual_check", location=task.part_path)

        video_exts = host_video_extensions()
        real_video_exts = video_exts - {".strm"}
        leaf_stripped = part_segs[-1][:-5] if (not is_local_del and part_segs[-1].lower().endswith(".strm")) else part_segs[-1]
        has_explicit_ext = (not is_local_del) and PurePosixPath(leaf_stripped).suffix.lower() in real_video_exts
        query_name = part_segs[-1] if is_local_del else (leaf_stripped if has_explicit_ext else _media_stem(part_segs[-1], real_video_exts))
        if not query_name:
            raise _UnmatchedHistorySkip()
        rows = query_transfer_history_by_text(self._list_history_fn, query_name)

        mp = None
        mapped_scope: Optional[tuple[str, tuple[str, ...]]] = None
        if not is_local_del and task.part_path:
            sid = task.server_key[3:] if (task.server_key and task.server_key.startswith("id:")) else None
            try:
                mp = self._cloud_delete.match_mapping(task.part_path, server_id=sid)
            except PermanentBlockError:
                mp = None
            if mp is not None:
                if task.remaining_strms and self._cloud_delete.has_mapping_remaining_strm_conflict(
                    mp, task.part_path, task.remaining_strms, server_id=sid, video_exts=real_video_exts,
                ):
                    raise _SilentSkip()
                mapped_full = self._cloud_delete.mapped_cloud_path(mp, task.part_path)
                mapped_scope = (mp.storage, fold_parts(path_parts(PurePosixPath(mapped_full).parent.as_posix())))

        folder_tail = fold_parts(part_segs[-depth:-1])
        folded_target = fold_name(query_name)
        # 同一目标路径多次成功整理（洗版/重下）时先按最新一条去重，再比对大小。
        latest_by_dest: dict[tuple[str, str], Any] = {}
        for rec in rows:
            if rec.status is not True or (is_local_del and not is_local_storage(rec.dest_storage)):
                continue
            dest_norm = normalize_posix_path(str(rec.dest or ""))
            rs = path_parts(dest_norm)
            if len(rs) < depth or fold_parts(rs[-depth:-1]) != folder_tail:
                continue
            if not is_local_del and not is_local_storage(rec.dest_storage):
                if dest_norm.lower().endswith(".strm"):
                    continue
                if mapped_scope is not None:
                    rec_parent = fold_parts(path_parts(PurePosixPath(dest_norm).parent.as_posix()))
                    if self._cloud_delete.resolve_storage_id(rec.dest_storage) != mapped_scope[0] or rec_parent != mapped_scope[1]:
                        continue
            if is_local_del:
                rec_leaf = rs[-1]
            elif has_explicit_ext:
                rec_leaf = rs[-1][:-5] if rs[-1].lower().endswith(".strm") else rs[-1]
            else:
                rec_leaf = _media_stem(rs[-1], real_video_exts)
            if fold_name(rec_leaf) != folded_target:
                continue
            dkey = (str(rec.dest_storage or "local").strip() or "local", dest_norm)
            latest_by_dest.setdefault(dkey, rec)

        matched = []
        for rec in latest_by_dest.values():
            dest_sz = extract_fileitem_meta(rec.dest_fileitem)[0]
            src_sz = extract_fileitem_meta(rec.src_fileitem)[0]
            if not is_local_del and not is_local_storage(rec.dest_storage):
                rec_sizes = [sz for sz in (src_sz, dest_sz) if has_valid_size(sz)]
                if not has_valid_size(task.part_size) or not rec_sizes or task.part_size in rec_sizes:
                    matched.append(rec)
            else:
                rec_sz = src_sz if (not is_local_del and str(rec.dest or "").lower().endswith(".strm") and has_valid_size(src_sz)) else (dest_sz if has_valid_size(dest_sz) else src_sz)
                if sizes_match(rec_sz, task.part_size):
                    matched.append(rec)
        if not matched:
            raise _UnmatchedHistorySkip()

        gone, present, unreadable = [], [], []
        for rec in matched:
            if not is_local_del and not is_local_storage(rec.dest_storage):
                gone.append(rec)
                continue
            dest_dev = extract_fileitem_meta(rec.dest_fileitem)[1]
            st = check_path_gone(str(rec.dest or ""), roots=roots, allow_empty_root=is_local_del, expected_dev=dest_dev)
            (gone if st == "gone" else present if st == "present" else unreadable).append(rec)
        if not is_local_del and present:
            raise _SilentSkip()
        if unreadable:
            raise RetryableStepError("媒体库目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", category="disk_offline")
        if not gone:
            raise RetryableStepError(
                "媒体库里的这个文件还在磁盘上，暂时不删，每 10 分钟会自动重查，确认要删时可重新删除或点忽略",
                category="manual_check", retry_delay_seconds=self._retry_interval, location=str(present[0].dest or ""), size=task.part_size,
            )
        if len(gone) > 1:
            raise PermanentBlockError(
                f"找到 {len(gone)} 条路径匹配且文件都已消失的整理记录，无法确定对应哪一条，未自动清理，请在整理历史里手动核对",
                category="manual_check", location="、".join(str(r.dest or "") for r in gone), size=task.part_size,
            )

        chosen_rec = gone[0]
        if not is_local_del and mp is None and task.remaining_strms:
            dest_sz = extract_fileitem_meta(chosen_rec.dest_fileitem)[0]
            src_sz = extract_fileitem_meta(chosen_rec.src_fileitem)[0]
            rec_sizes = tuple(dict.fromkeys(sz for sz in (src_sz, dest_sz) if has_valid_size(sz)))
            self._cloud_delete.check_history_remaining_conflict(
                normalize_posix_path(str(chosen_rec.dest or "")), rec_sizes, task, depth=depth, video_exts=real_video_exts,
            )
        cutoff_ts = task.event_time if task.event_time is not None else task.created_at
        if is_record_newer_than(chosen_rec.date, cutoff_ts):
            raise TaskInvalidatedError("已重新整理，未删除")

        bound = build_history_snapshot(chosen_rec, fallback_dest_size=task.part_size if (is_local_del and has_valid_size(task.part_size)) else None)
        task.bound_history = bound
        task.poster = bound.image or task.poster
        task.media_title = task.media_title or bound.title
        task.year = task.year if task.year is not None else bound.year
        task.media_type = task.media_type or bound.media_type
        self._executor.save_task(task)
        return bound

    @staticmethod
    def _derive_rel(snap: DownloadDeletedTorrentSnapshot, src_path: str) -> Optional[str]:
        norm_src, top = normalize_posix_path(src_path), snap.title.strip().strip("/")
        if snap.save_path and is_relative_to(norm_src, snap.save_path):
            rel = PurePosixPath(norm_src).relative_to(PurePosixPath(snap.save_path)).as_posix()
            if rel and rel != ".":
                return f"{top}/{rel}" if (snap.content_path and snap.save_path == snap.content_path and top and rel != top and not rel.startswith(f"{top}/")) else rel
        if snap.content_path:
            if norm_src == snap.content_path:
                return top
            if is_relative_to(norm_src, snap.content_path):
                sub = PurePosixPath(norm_src).relative_to(PurePosixPath(snap.content_path)).as_posix()
                return f"{top}/{sub}" if top else sub
        return None

    def _has_peer_in_folder(self, torrent: TorrentSnapshot, all_files: Sequence[TorrentFileEntry], *, inventory: DownloaderInventory, removing_keys: set[tuple[str, str]], extra_staying: Sequence[TorrentSnapshot]) -> bool:
        """待移除种子所在目录及子目录里还有其他未移除种子时返回 True，跳过清理剩余文件与空目录。"""
        if not (local_dirs := {PurePosixPath(f.mapped_path).parent.as_posix() for f in all_files if f.mapped_path}):
            return False
        scope = set(local_dirs)
        if torrent.mapped_content_path and torrent.mapped_content_path != torrent_rmdir_stop_dir(torrent) and any(is_relative_to(d, torrent.mapped_content_path) for d in local_dirs):
            scope.add(torrent.mapped_content_path)
        seen: set[tuple[str, str]] = set()
        for ot in list(extra_staying) + inventory.candidates_for_paths(list(scope)):
            if (okey := (ot.downloader, ot.hash)) in removing_keys or okey in seen:
                continue
            seen.add(okey)
            if (ocp := ot.mapped_content_path) and ocp != ot.mapped_save_path and os.path.exists(ocp) and not any(is_relative_to(d, ocp) or is_relative_to(ocp, d) for d in scope):
                continue
            if any(of.wanted and of.mapped_path and any(is_relative_to(PurePosixPath(of.mapped_path).parent.as_posix(), d) for d in scope) for of in inventory.get_files(ot)):
                return True
        return False

    def _is_non_main_feature(self, f: TorrentFileEntry, *, torrent_name: str, ref_sz: int, exclude_words: Sequence[str]) -> bool:
        """无成功整理记录且命中整理屏蔽词/常见花絮目录名，或不到所删视频十分之一时不算正片。"""
        if not (_is_extra_name(f, torrent_name=torrent_name, exclude_words=exclude_words) or (ref_sz > 0 and f.size * 10 < ref_sz)):
            return False
        return not (f.mapped_path and self._list_history_fn(TransferHistoryFilter(status=True, src=f.mapped_path), QueryPageRequest(page=1, count=1, sort=_SORT_DESC)).items)

    def is_non_main_feature(self, f: TorrentFileEntry, torrent_name: str, ref_sz: int, exclude_words: Sequence[str]) -> bool:
        return self._is_non_main_feature(f, torrent_name=torrent_name, ref_sz=ref_sz, exclude_words=exclude_words)

    def resolve_source_and_torrents(
        self,
        inventory: DownloaderInventory,
        *,
        src_path: str,
        rec_dl: Optional[str],
        rec_hash: Optional[str],
        src_exp_sz: Optional[int],
        src_dev: Optional[int] = None,
        roots: Sequence[str] = (),
    ) -> tuple[dict[tuple[str, str], TorrentSnapshot], dict[tuple[str, str], set[int]], dict[tuple[str, str], int], dict[str, int]]:
        """严格认种唯一实现：按同路径、硬链接、换位主种、同名同总大小另存辅种找全相关种子与本地源。"""
        rec_dl_active = bool(rec_dl and rec_dl in inventory.enabled_configs)
        primary_path: Optional[str] = None
        primary_stat: Optional[os.stat_result] = None
        video_files: dict[str, int] = {}
        matched: dict[tuple[str, str], TorrentSnapshot] = {}
        matched_file: dict[tuple[str, str], TorrentFileEntry] = {}
        file_ids: dict[tuple[str, str], set[int]] = {}
        del_sizes: dict[tuple[str, str], int] = {}

        def hit(t: TorrentSnapshot, f: TorrentFileEntry) -> None:
            k = (t.downloader, t.hash)
            matched[k] = t
            matched_file.setdefault(k, f)
            del_sizes[k] = max(del_sizes.get(k, 0), f.size or (src_exp_sz or 0))
            if f.file_id is not None:
                file_ids.setdefault(k, set()).add(f.file_id)

        if src_path:
            try:
                src_st: Optional[os.stat_result] = os.lstat(src_path)
            except (FileNotFoundError, NotADirectoryError):
                src_st = None
            except OSError as exc:
                logger.warning(f"Cirvel 读取源文件「{src_path}」失败：{exc}")
                raise RetryableStepError("暂时读不到源文件，恢复后会自动继续，请检查磁盘挂载", category="disk_offline", location=src_path) from exc

            if src_st is not None:
                _verify_source_size(src_path, src_st, src_exp_sz)
                primary_path, primary_stat, video_files[src_path] = src_path, src_st, src_st.st_size
            else:
                if rec_dl_active and rec_hash and (cand := inventory.find_torrent(rec_dl, rec_hash)) is not None:
                    r3 = [f for f in inventory.get_files(cand) if sizes_match(f.size, src_exp_sz) and _ends_with_segments(src_path, f.canonical_rel_path)]
                    if len(r3) > 1:
                        raise PermanentBlockError(f"种子「{cand.name}」里有多个末尾路径匹配的文件，无法确定删哪一个，请手动核对", category="manual_check", location=cand.mapped_save_path, size=cand.total_size)
                    if len(r3) == 1:
                        hit(cand, r3[0])
                        if cand.mapped_save_path and r3[0].mapped_path:
                            try:
                                hst = os.lstat(r3[0].mapped_path)
                            except (FileNotFoundError, NotADirectoryError):
                                hst = None
                            except OSError as exc:
                                logger.warning(f"Cirvel 读取换位源文件「{r3[0].mapped_path}」失败：{exc}")
                                raise RetryableStepError("暂时读不到源文件，恢复后会自动继续，请检查磁盘挂载", category="disk_offline", location=r3[0].mapped_path) from exc
                            if hst is not None:
                                _verify_source_size(r3[0].mapped_path, hst, src_exp_sz)
                                primary_path, primary_stat, video_files[r3[0].mapped_path] = r3[0].mapped_path, hst, hst.st_size
                if primary_path is None and check_path_gone(src_path, roots=roots, allow_empty_root=False, expected_dev=src_dev) == "unreadable":
                    raise RetryableStepError("下载目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", category="disk_offline", location=src_path)

        base_paths = {p for p in (src_path, primary_path) if p}
        for t in inventory.candidates_for_paths(list(base_paths)):
            for f in inventory.get_files(t):
                if f.mapped_path in base_paths and (f.wanted or t.hash == rec_hash):
                    hit(t, f)

        if primary_stat is not None and primary_stat.st_nlink >= 2:
            _match_hardlink_torrents(
                inventory, file_size=primary_stat.st_size, file_dev=primary_stat.st_dev, file_ino=primary_stat.st_ino,
                matched=matched, hit=hit, video_files=video_files,
            )

        anchor: Optional[tuple[str, int, str, Optional[int]]] = None
        actual_sz = primary_stat.st_size if primary_stat is not None else src_exp_sz
        if rec_hash:
            for k, t in matched.items():
                if t.hash == rec_hash and (not rec_dl_active or t.downloader == rec_dl):
                    anchor = (t.name, t.total_size, matched_file[k].canonical_rel_path, matched_file[k].size)
                    break
            if anchor is None:
                with self._lock:
                    snap = self._download_deleted.get(rec_hash)
                if snap is not None and (not rec_dl or not snap.downloader or snap.downloader == rec_dl) and (rel := self._derive_rel(snap, src_path)):
                    anchor = (snap.title, snap.total_size, rel, actual_sz)
        if anchor is None and matched:
            fk = next(iter(matched))
            anchor = (matched[fk].name, matched[fk].total_size, matched_file[fk].canonical_rel_path, matched_file[fk].size)

        _expand_rule4_and_peers(inventory, anchor=anchor, rec_hash=rec_hash, matched=matched, hit=hit, video_files=video_files)
        return matched, file_ids, del_sizes, video_files

    def _cleanup_plex_deleted_media_companions(self, task: CleanupTask) -> None:
        """Plex 删掉本地视频后，共用媒体库文件夹收拾逻辑清残余附属文件并交 delete_sync 清理空目录。"""
        if task.kind != "plex_delete" or task.part_kind != "local" or task.bound_history is None:
            return
        if task.histories and not all(h.done for h in task.histories):
            return
        bound = task.bound_history
        if not is_local_storage(bound.dest_storage) or not bound.dest or os.path.lexists(bound.dest):
            return
        from .release_local import cleanup_media_library_folder
        mkind = "show" if (task.item_type == "episode" or bound.media_type == "tv") else "movie"
        cleanup_media_library_folder(
            bound.dest,
            media_kind=mkind,  # type: ignore[arg-type]
            roots=tuple(self._media_roots_provider()),
            delete_sync=self._delete_sync,
        )

    def build_cleanup_plan_parts(
        self,
        *,
        matched: dict[tuple[str, str], TorrentSnapshot],
        file_ids: dict[tuple[str, str], set[int]],
        del_sizes: dict[tuple[str, str], int],
        staying: Sequence[TorrentSnapshot],
        inventory: Optional[DownloaderInventory],
        source_files: list[TaskFileItem],
        base_histories: list[TaskHistoryItem],
        exclude_hids: set[int],
    ) -> tuple[list[TaskFileItem], list[TaskTorrentItem], list[TaskHistoryItem]]:
        """由待删源文件与关联种子得出完整的待删文件清单、种子收尾清单与整理记录清单（含附带字幕记录）。"""
        video_exts, exclude_words = host_video_extensions(), tuple(self._exclude_words_provider())
        removing: dict[tuple[str, str], tuple[TorrentSnapshot, list[TorrentFileEntry]]] = {}
        t_items: list[TaskTorrentItem] = []
        if inventory is not None:
            for key in sorted(matched):
                t, del_ids, ref_sz = matched[key], file_ids.get(key, set()), del_sizes.get(key, 0)
                all_files = inventory.get_files(t)
                has_video = any(is_video_path(f.raw_name, video_exts) for f in all_files)
                remaining = [
                    f for f in all_files
                    if f.wanted and is_video_path(f.raw_name, video_exts) and f.file_id not in del_ids
                    and not self._is_non_main_feature(f, torrent_name=t.name, ref_sz=ref_sz, exclude_words=exclude_words)
                ]
                if has_video and not remaining:
                    removing[key] = (t, all_files)
                    t_items.append(TaskTorrentItem(downloader=t.downloader, hash=t.hash, raw_hash=t.raw_hash, name=t.name, action="remove", save_path=t.mapped_save_path, cleanup_stop_dir=torrent_rmdir_stop_dir(t), torrent_file_paths=[f.mapped_path for f in all_files if f.mapped_path]))
                else:
                    t_items.append(TaskTorrentItem(downloader=t.downloader, hash=t.hash, raw_hash=t.raw_hash, name=t.name, action="keep", save_path=t.mapped_save_path, cleanup_stop_dir=torrent_rmdir_stop_dir(t), unwanted_file_ids=sorted(del_ids), remaining_videos=[PurePosixPath(f.raw_name).name for f in remaining]))

        planned_videos, comp_paths = {f.path for f in source_files}, set()
        if inventory is not None:
            for idx, item in enumerate(t_items):
                if item.action == "remove":
                    t, all_files = removing[(item.downloader, item.hash)]
                    ref_sz = del_sizes.get((item.downloader, item.hash), 0)
                    if self._has_peer_in_folder(t, all_files, inventory=inventory, removing_keys=set(removing), extra_staying=staying):
                        t_items[idx] = item.model_copy(update={"rmdir_done": True})
                    else:
                        # 附带文件不含正片：未在源文件清单里的正片视频不删，其整理记录也不动。
                        comp_paths.update(
                            f.mapped_path for f in all_files
                            if f.mapped_path and f.mapped_path not in planned_videos and os.path.exists(f.mapped_path)
                            and not (is_video_path(f.raw_name, video_exts) and not self._is_non_main_feature(f, torrent_name=t.name, ref_sz=ref_sz, exclude_words=exclude_words))
                        )

        seen_h, comp_hists = set(exclude_hids), []
        for path in sorted(comp_paths):
            for rec in query_transfer_history(self._list_history_fn, TransferHistoryFilter(status=True, src=path)):
                if rec.id not in seen_h and rec.status is True and is_local_storage(rec.src_storage) and normalize_posix_path(str(rec.src or "")) == path:
                    seen_h.add(rec.id)
                    comp_hists.append(build_history_snapshot(rec))

        all_files_out = source_files + [TaskFileItem(path=p, role="companion") for p in sorted(comp_paths)]
        return all_files_out, t_items, [*base_histories, *comp_hists]

    def _finalize_and_run(
        self, task: CleanupTask, *, matched: dict[tuple[str, str], TorrentSnapshot], file_ids: dict[tuple[str, str], set[int]],
        del_sizes: dict[tuple[str, str], int], staying: Sequence[TorrentSnapshot], inventory: DownloaderInventory,
        source_files: list[TaskFileItem], base_histories: list[TaskHistoryItem], exclude_hids: set[int],
        should_stop: Callable[[], bool], offline_downloaders: Sequence[str] = (), source_cleanup_stop_dir: Optional[str] = None,
        post_exec_defer: Optional[dict[str, Any]] = None,
    ) -> None:
        all_files, t_items, all_histories = self.build_cleanup_plan_parts(
            matched=matched, file_ids=file_ids, del_sizes=del_sizes, staying=staying, inventory=inventory,
            source_files=source_files, base_histories=base_histories, exclude_hids=exclude_hids,
        )
        exec_task = task.model_copy(update={
            "phase": "executing", "files": all_files, "torrents": t_items, "histories": all_histories, "last_reason": None,
            "offline_downloaders": list(offline_downloaders), "source_cleanup_stop_dir": source_cleanup_stop_dir, "post_exec_defer": post_exec_defer,
        })
        if self._executor.save_task(exec_task):
            if self._executor.execute_task(exec_task, batch_inventory=inventory, should_stop=should_stop):
                self._cleanup_plex_deleted_media_companions(exec_task)

    def _advance_plex_task(self, task: CleanupTask, *, get_inv: Callable[[], DownloaderInventory], should_stop: Callable[[], bool]) -> None:
        bound = self._resolve_or_verify_history(task)
        if not is_local_storage(bound.src_storage):
            self._executor.finish_task(task)
            return

        roots = tuple(self._roots_provider())
        inventory = get_inv()
        rec_dl, rec_hash = bound.downloader, bound.download_hash
        block_reason, offline_dls = inventory.check_record_downloader(rec_dl)
        if block_reason:
            raise RetryableStepError(block_reason, category="downloader_offline")

        src_path = bound.src
        src_exp_sz = bound.src_size if has_valid_size(bound.src_size) else (bound.dest_size if (task.part_kind == "local" and has_valid_size(bound.dest_size)) else None)
        matched, file_ids, del_sizes, video_files = self.resolve_source_and_torrents(
            inventory, src_path=src_path, rec_dl=rec_dl, rec_hash=rec_hash, src_exp_sz=src_exp_sz, src_dev=bound.src_dev, roots=roots,
        )

        protected = self._executor.protected_tags_folded
        for key in sorted(matched):
            check_torrent_guard(matched[key], protected_tags_folded=protected, retry_interval_seconds=self._retry_interval)

        src_stop_dir = max((r for raw in roots if (r := normalize_posix_path(raw)) and is_relative_to(src_path, r, strict=True)), key=lambda r: len(path_parts(r)), default=None) if (not matched and src_path) else None
        self._finalize_and_run(
            task, matched=matched, file_ids=file_ids, del_sizes=del_sizes, staying=(), inventory=inventory,
            source_files=[TaskFileItem(path=p, role="source", size=sz) for p, sz in sorted(video_files.items())],
            base_histories=[bound], exclude_hids={bound.history_id}, should_stop=should_stop,
            offline_downloaders=offline_dls, source_cleanup_stop_dir=src_stop_dir,
        )

    def _advance_history_task(self, task: CleanupTask, *, get_inv: Callable[[], DownloaderInventory], should_stop: Callable[[], bool]) -> None:
        if not (src_path := normalize_posix_path(task.history_src or "")):
            self._executor.finish_task(task)
            return
        roots = tuple(self._roots_provider())
        if (state := check_path_gone(src_path, roots=roots, allow_empty_root=False, expected_dev=task.history_src_dev)) == "present":
            self._executor.finish_task(task)
            return
        if state == "unreadable":
            raise RetryableStepError("下载目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", category="disk_offline", location=src_path)

        inventory = get_inv()
        if inventory.enabled_configs and len(inventory.unavailable_downloaders) == len(inventory.enabled_configs):
            raise RetryableStepError("已启用的下载器当前都连不上，恢复后会自动继续，请检查下载器状态", category="downloader_offline")
        offline_dls = sorted(inventory.unavailable_downloaders)

        matched: dict[tuple[str, str], TorrentSnapshot] = {}
        matched_file: dict[tuple[str, str], TorrentFileEntry] = {}
        matched_paths: dict[tuple[str, str], set[str]] = {}
        file_ids: dict[tuple[str, str], set[int]] = {}
        del_sizes: dict[tuple[str, str], int] = {}
        copy_files: dict[str, int] = {}

        def hit(t: TorrentSnapshot, f: TorrentFileEntry) -> None:
            k = (t.downloader, t.hash)
            matched[k] = t
            matched_file.setdefault(k, f)
            if f.mapped_path:
                matched_paths.setdefault(k, set()).add(f.mapped_path)
            del_sizes[k] = max(del_sizes.get(k, 0), f.size or (task.history_src_size or 0))
            if f.wanted and f.file_id is not None:
                file_ids.setdefault(k, set()).add(f.file_id)

        for t in inventory.candidates_for_paths([src_path]):
            for f in inventory.get_files(t):
                if f.mapped_path == src_path:
                    hit(t, f)

        if has_valid_size(task.history_src_size) and task.history_src_dev is not None and task.history_src_ino is not None:
            _match_hardlink_torrents(inventory, file_size=task.history_src_size or 0, file_dev=task.history_src_dev, file_ino=task.history_src_ino, matched=matched, hit=hit, video_files=copy_files)

        anchor: Optional[tuple[str, int, str, Optional[int]]] = None
        if task.history_hash:
            for k, t in matched.items():
                if t.hash == task.history_hash:
                    anchor = (t.name, t.total_size, matched_file[k].canonical_rel_path, matched_file[k].size)
                    break
            if anchor is None:
                with self._lock:
                    snap = self._download_deleted.get(task.history_hash)
                if snap is not None and (rel := self._derive_rel(snap, src_path)):
                    anchor = (snap.title, snap.total_size, rel, task.history_src_size)
        if anchor is None and matched:
            fk = next(iter(matched))
            anchor = (matched[fk].name, matched[fk].total_size, matched_file[fk].canonical_rel_path, matched_file[fk].size)
        if anchor is None and task.anchor_name and task.anchor_total_size and task.anchor_rel_path:
            anchor = (task.anchor_name, task.anchor_total_size, task.anchor_rel_path, task.history_src_size)
        if anchor and anchor[0] and anchor[1] > 0:
            task.anchor_name, task.anchor_total_size, task.anchor_rel_path = anchor[0], anchor[1], anchor[2]

        _expand_rule4_and_peers(inventory, anchor=anchor, rec_hash=task.history_hash, matched=matched, hit=hit, video_files=copy_files)

        if not matched:
            # 主种编号存在但尚未找到种子与快照时，安静等一次（30 秒）再查，不进需要处理。
            if task.history_hash and not anchor and task.attempts == 0:
                self._executor.save_task(task.model_copy(update={"attempts": 1, "retry_after": self._clock() + _HISTORY_SNAPSHOT_WAIT_SECONDS, "last_reason": None}))
                return
            self._executor.finish_task(task)
            return

        eligible: dict[tuple[str, str], TorrentSnapshot] = {}
        el_ids: dict[tuple[str, str], set[int]] = {}
        el_sizes: dict[tuple[str, str], int] = {}
        blocked: list[TorrentSnapshot] = []
        blocked_paths: set[str] = set()
        defer_exc: Optional[RetryableStepError] = None
        protected = self._executor.protected_tags_folded

        for k in sorted(matched):
            t = matched[k]
            try:
                check_torrent_guard(t, protected_tags_folded=protected, retry_interval_seconds=self._retry_interval)
            except RetryableStepError as exc:
                blocked.append(t)
                blocked_paths.update(matched_paths.get(k, ()))
                defer_exc = defer_exc or exc
                continue
            eligible[k], el_ids[k], el_sizes[k] = t, file_ids.get(k, set()), del_sizes.get(k, 0)

        for k in list(eligible):
            if any(p in blocked_paths and os.path.exists(p) for p in matched_paths.get(k, ())):
                blocked.append(eligible.pop(k))
                el_ids.pop(k, None)
                el_sizes.pop(k, None)

        if not eligible:
            if defer_exc is not None:
                raise defer_exc
            self._executor.finish_task(task)
            return

        source_files = [TaskFileItem(path=p, role="source", size=sz) for p, sz in sorted(copy_files.items()) if p != src_path and p not in blocked_paths]
        post_defer = (
            {"reason": str(defer_exc), "category": defer_exc.category, "delay": defer_exc.retry_delay_seconds, "location": defer_exc.location, "size": defer_exc.size}
            if defer_exc is not None
            else None
        )
        self._finalize_and_run(
            task, matched=eligible, file_ids=el_ids, del_sizes=el_sizes, staying=blocked, inventory=inventory,
            source_files=source_files, base_histories=[], exclude_hids={task.history_id} if task.history_id is not None else set(),
            should_stop=should_stop, offline_downloaders=offline_dls, post_exec_defer=post_defer,
        )

"""
Cirvel 联动清理核心模块（1E）：清整理记录、本地源文件、主种与辅种。

严格遵守先列清单持久化、再按序动手、重启续做重验与异常作废的不可逆清理边界：
1. 路径按末尾文件夹名加文件名（剧集三级，电影二级）匹配成功的本地整理记录，核对大小与目标已消失。
2. 源文件核对大小、修改时间且禁止软链接。
3. 四种认种方式（同路径、硬链接、换位主种、同名同总大小辅种）跨全部已启用下载器识别，严格核对错误标志。
4. 动手前把文件（路径、大小、文件编号、修改时间）、种子与整理记录快照写入插件数据，重启续做前全量复核，
   文件或记录变化或已删文件重现时整张清单作废。
5. 顺序：先逐个删本地文件，再对选中文件一个都不剩的种子执行 delete_file=False 移除，最后删整理记录并标下载文件已删且复核。
6. MoviePilot 历史页删源文件成功后，仅按同位置收尾辅种（不查硬链接、不查媒体库文件、遵守保护标签）。
"""

from __future__ import annotations

import os
import re
import stat
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Callable, Mapping, Optional, Sequence

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.schemas.file import FileURI
from app.schemas.query import QueryPageRequest, QuerySort, QuerySortDirection, QuerySortField, TransferHistoryFilter
from app.sdk.logging import logger
from app.sdk.services import StorageHelper

from .client import normalize_posix_path
from .downloader_bridge import (
    DownloaderBridge,
    DownloaderDisabledError,
    DownloaderInventory,
    DownloaderQueryError,
    TorrentFileEntry,
    TorrentSnapshot,
)
from .event_poller import PollInterruptedError
from .schemas import (
    AttentionItem,
    CleanupManifest,
    DownloadDeletedTorrentSnapshot,
    IntegrationEvent,
    IntegrationEventPart,
    LinkedCleanupStatus,
    ManifestFileEntry,
    ManifestHistorySnapshot,
    ManifestTorrentEntry,
    PendingRetryItem,
    PlexServerStatus,
    RecentCleanupActivity,
)

DEFAULT_PROTECTED_TAGS: tuple[str, ...] = ("H&R",)

_MAX_PROCESSED_EVENT_IDS = 2048
_MAX_DOWNLOAD_DELETED_SNAPSHOTS = 500
_MAX_ATTENTION_ITEMS = 100
_MAX_RECENT_ACTIVITIES = 100
_MTIME_TOLERANCE_SECONDS = 1e-3
_RETRY_BACKOFF_STEPS: tuple[float, ...] = (15.0, 30.0, 60.0, 120.0, 300.0)
_QUERY_PAGE_SIZE = 200
_FULL_SCAN_TORRENT_THRESHOLD = 200
_TAG_SPLIT_RE = re.compile(r"[,，;；\r\n]+")


def parse_protected_tags(raw: Any) -> list[str]:
    """解析用户配置的保护标签；配置缺省时默认为 ['H&R']，显式留空则返回空列表。"""
    if raw is None:
        return list(DEFAULT_PROTECTED_TAGS)
    if isinstance(raw, (list, tuple, set)):
        items = [str(item).strip() for item in raw]
    else:
        items = [part.strip() for part in _TAG_SPLIT_RE.split(str(raw))]
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if not item:
            continue
        folded = item.casefold()
        if folded not in seen:
            seen.add(folded)
            result.append(item)
    return result


def _path_parts(path: str) -> tuple[str, ...]:
    norm = normalize_posix_path(path)
    return tuple(seg for seg in PurePosixPath(norm).parts if seg and seg != "/") if norm else ()


def _fold_segment(seg: str) -> str:
    return seg.casefold() if seg.isascii() else unicodedata.normalize("NFC", seg).casefold()


def _fold_parts(parts: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(_fold_segment(seg) for seg in parts)


def _path_ends_with_segments(full_path: str, rel_path: str) -> bool:
    """按路径段边界判断 full_path 是否以 rel_path 结尾，避免文件名子串误命中。"""
    full_parts = _path_parts(full_path)
    rel_parts = tuple(seg for seg in PurePosixPath(rel_path.replace("\\", "/").lstrip("/")).parts if seg and seg != "/")
    if not full_parts or not rel_parts or len(full_parts) < len(rel_parts):
        return False
    return full_parts[-len(rel_parts) :] == rel_parts


def _is_relative_to(path: str, ancestor: str) -> bool:
    p = normalize_posix_path(path)
    a = normalize_posix_path(ancestor)
    if not p or not a:
        return False
    return PurePosixPath(p).is_relative_to(PurePosixPath(a))


def _coerce_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        try:
            return int(float(text))
        except ValueError:
            return None


def _coerce_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _extract_fileitem_meta(fileitem: Any) -> tuple[Optional[int], Optional[int], Optional[float], Optional[int]]:
    """提取文件项里的 size、modify_time_ns、modify_time 与本地 fileid 设备号。"""
    if not isinstance(fileitem, Mapping):
        return None, None, None, None
    size = _coerce_int(fileitem.get("size"))
    mtime_ns = _coerce_int(fileitem.get("modify_time_ns"))
    mtime = _coerce_float(fileitem.get("modify_time"))
    dev_id: Optional[int] = None
    raw_fileid = fileitem.get("fileid")
    if isinstance(raw_fileid, str) and ":" in raw_fileid:
        left, _, _ = raw_fileid.partition(":")
        dev_id = _coerce_int(left)
    return size, mtime_ns, mtime, dev_id


def _mtime_matches(st: os.stat_result, expected_mtime_ns: Optional[int], expected_mtime: Optional[float]) -> bool:
    if expected_mtime_ns is not None:
        return st.st_mtime_ns == expected_mtime_ns
    if expected_mtime is not None:
        return abs(st.st_mtime - expected_mtime) <= _MTIME_TOLERANCE_SECONDS
    return False


def _dir_readable_dev(dir_path: str) -> Optional[int]:
    """确认目录存在且可列举，返回其 st_dev；不存在或读取报错返回 None。"""
    norm = normalize_posix_path(dir_path)
    if not norm:
        return None
    try:
        st = os.stat(norm)
        if not stat.S_ISDIR(st.st_mode):
            return None
        with os.scandir(norm) as it:
            next(it, None)
        return st.st_dev
    except OSError:
        return None


def _dir_is_empty(dir_path: str) -> Optional[bool]:
    norm = normalize_posix_path(dir_path)
    if not norm:
        return None
    try:
        with os.scandir(norm) as it:
            return next(it, None) is None
    except OSError:
        return None


def _retry_delay(attempts: int) -> float:
    idx = max(0, min(attempts, len(_RETRY_BACKOFF_STEPS) - 1))
    return _RETRY_BACKOFF_STEPS[idx]


def _default_is_local_storage(storage: Optional[str]) -> bool:
    cleaned = str(storage or "").strip()
    if not cleaned or cleaned == "local":
        return True
    try:
        return StorageHelper().get_storage_type(cleaned) == "local"
    except Exception:  # noqa: BLE001
        return False


def _event_display_title(event: IntegrationEvent, part: Optional[IntegrationEventPart] = None) -> str:
    item = event.item
    if item is not None:
        if item.type == "episode":
            show = item.show_title or item.title or ""
            se = ""
            if item.season is not None and item.episode is not None:
                se = f" S{item.season:02d}E{item.episode:02d}"
            elif item.season is not None:
                se = f" S{item.season:02d}"
            if show:
                return f"{show}{se}".strip()
        if item.title:
            return f"{item.title} ({item.year})" if item.year else item.title
    if part is not None and part.path:
        return PurePosixPath(normalize_posix_path(part.path)).name or part.path
    return event.event_id


@dataclass(frozen=True, slots=True)
class _QueuedHistoryDelete:
    history_id: Optional[int]
    src: str
    src_storage: Optional[str]
    download_hash: Optional[str]
    queued_at: float


@dataclass(frozen=True, slots=True)
class _PrimaryAnchor:
    name: str
    total_size: int
    rel_path: str
    file_size: int
    downloader: Optional[str] = None
    hash: Optional[str] = None


class _ManifestInvalidatedError(RuntimeError):
    """续做时发现文件、整理记录变化或已删文件重现，整张清单作废。"""


class _RetryableStepError(RuntimeError):
    """临时条件不满足（下载器离线、盘不可读等），保留现状稍后重试。"""


class _PermanentBlockError(RuntimeError):
    """非临时条件不满足（软链接、保护标签、下载中、大小不符等），不删并列给用户。"""

    def __init__(self, message: str, *, location: Optional[str] = None, size: Optional[int] = None) -> None:
        super().__init__(message)
        self.location = location
        self.size = size


class LinkedCleanupManager:
    """
    管理联动清理的清单持久化、事件消费、历史页辅种收尾、重启续做与状态展示。
    """

    def __init__(
        self,
        *,
        downloader_bridge: Optional[DownloaderBridge] = None,
        transfer_history_factory: Callable[[], TransferHistoryOper] = TransferHistoryOper,
        download_history_factory: Callable[[], DownloadHistoryOper] = DownloadHistoryOper,
        is_local_storage: Callable[[Optional[str]], bool] = _default_is_local_storage,
        library_roots_provider: Callable[[], Sequence[str]] = lambda: (),
        servers_provider: Callable[[], Sequence[PlexServerStatus]] = lambda: (),
        save_manifests: Callable[[list[dict[str, Any]]], None] = lambda _: None,
        save_retries: Callable[[list[dict[str, Any]]], None] = lambda _: None,
        save_processed_ids: Callable[[list[str]], None] = lambda _: None,
        save_download_deleted: Callable[[dict[str, dict[str, Any]]], None] = lambda _: None,
        save_state_log: Callable[[dict[str, Any]], None] = lambda _: None,
        wake_worker: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._downloaders = downloader_bridge or DownloaderBridge()
        self._transfer_history_factory = transfer_history_factory
        self._download_history_factory = download_history_factory
        self._is_local_storage = is_local_storage
        self._library_roots_provider = library_roots_provider
        self._servers_provider = servers_provider
        self._save_manifests = save_manifests
        self._save_retries = save_retries
        self._save_processed_ids = save_processed_ids
        self._save_download_deleted = save_download_deleted
        self._save_state_log = save_state_log
        self._wake_worker = wake_worker
        self._clock = clock

        self._lock = threading.RLock()
        self._exec_lock = threading.Lock()
        self._enabled = False
        self._protected_tags: list[str] = list(DEFAULT_PROTECTED_TAGS)
        self._protected_tags_folded: frozenset[str] = frozenset(t.casefold() for t in DEFAULT_PROTECTED_TAGS)

        self._manifests: dict[str, CleanupManifest] = {}
        self._retries: dict[str, PendingRetryItem] = {}
        self._processed_event_order: deque[str] = deque(maxlen=_MAX_PROCESSED_EVENT_IDS)
        self._processed_event_set: set[str] = set()
        self._download_deleted: dict[str, DownloadDeletedTorrentSnapshot] = {}
        self._download_deleted_dirty = False
        self._history_delete_queue: deque[_QueuedHistoryDelete] = deque()
        self._attention_items: dict[str, AttentionItem] = {}
        self._recent_activities: deque[RecentCleanupActivity] = deque(maxlen=_MAX_RECENT_ACTIVITIES)

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def configure(self, *, enabled: bool, protected_tags: Sequence[str]) -> None:
        cleaned = parse_protected_tags(list(protected_tags))
        with self._lock:
            self._enabled = bool(enabled)
            self._protected_tags = cleaned
            self._protected_tags_folded = frozenset(t.casefold() for t in cleaned)
            if not self._enabled:
                self._history_delete_queue.clear()

    def load_persisted(
        self,
        *,
        raw_manifests: Any = None,
        raw_retries: Any = None,
        raw_processed_ids: Any = None,
        raw_download_deleted: Any = None,
        raw_state_log: Any = None,
    ) -> None:
        manifests: dict[str, CleanupManifest] = {}
        if isinstance(raw_manifests, list):
            for item in raw_manifests:
                if isinstance(item, dict):
                    try:
                        m = CleanupManifest.model_validate(item)
                        manifests[m.manifest_id] = m
                    except Exception:  # noqa: BLE001
                        continue

        retries: dict[str, PendingRetryItem] = {}
        if isinstance(raw_retries, list):
            for item in raw_retries:
                if isinstance(item, dict):
                    try:
                        r = PendingRetryItem.model_validate(item)
                        retries[r.retry_id] = r
                    except Exception:  # noqa: BLE001
                        continue

        processed_order: deque[str] = deque(maxlen=_MAX_PROCESSED_EVENT_IDS)
        processed_set: set[str] = set()
        if isinstance(raw_processed_ids, list):
            for eid in raw_processed_ids[-_MAX_PROCESSED_EVENT_IDS:]:
                if isinstance(eid, str) and eid and eid not in processed_set:
                    processed_order.append(eid)
                    processed_set.add(eid)

        dd_map: dict[str, DownloadDeletedTorrentSnapshot] = {}
        if isinstance(raw_download_deleted, dict):
            for k, v in raw_download_deleted.items():
                if isinstance(k, str) and isinstance(v, dict):
                    try:
                        snap = DownloadDeletedTorrentSnapshot.model_validate(v)
                        dd_map[snap.hash.lower()] = snap
                    except Exception:  # noqa: BLE001
                        continue

        attention: dict[str, AttentionItem] = {}
        recent: deque[RecentCleanupActivity] = deque(maxlen=_MAX_RECENT_ACTIVITIES)
        if isinstance(raw_state_log, dict):
            for item in raw_state_log.get("attention_items") or []:
                if isinstance(item, dict):
                    try:
                        att = AttentionItem.model_validate(item)
                        attention[att.item_id] = att
                    except Exception:  # noqa: BLE001
                        continue
            for item in (raw_state_log.get("recent_activities") or [])[-_MAX_RECENT_ACTIVITIES:]:
                if isinstance(item, dict):
                    try:
                        recent.append(RecentCleanupActivity.model_validate(item))
                    except Exception:  # noqa: BLE001
                        continue

        with self._lock:
            self._manifests = manifests
            self._retries = retries
            self._processed_event_order = processed_order
            self._processed_event_set = processed_set
            self._download_deleted = dd_map
            self._download_deleted_dirty = False
            self._attention_items = attention
            self._recent_activities = recent

    def get_status(self) -> LinkedCleanupStatus:
        with self._lock:
            return LinkedCleanupStatus(
                enabled=self._enabled,
                protected_tags=list(self._protected_tags),
                active_manifests=sorted(
                    (m.model_copy(deep=True) for m in self._manifests.values()),
                    key=lambda m: m.created_at,
                ),
                pending_retries=sorted(
                    (r.model_copy(deep=True) for r in self._retries.values()),
                    key=lambda r: r.created_at,
                ),
                attention_items=sorted(
                    (a.model_copy(deep=True) for a in self._attention_items.values()),
                    key=lambda a: a.created_at,
                    reverse=True,
                ),
                recent_activities=list(reversed([a.model_copy(deep=True) for a in self._recent_activities])),
            )

    def has_pending_work(self) -> bool:
        with self._lock:
            return bool(
                self._history_delete_queue
                or self._manifests
                or self._retries
                or self._download_deleted_dirty
            )

    def next_retry_wait_seconds(self) -> Optional[float]:
        now = self._clock()
        with self._lock:
            if self._history_delete_queue or self._download_deleted_dirty:
                return 0.0
            times: list[float] = []
            for m in self._manifests.values():
                times.append(max(0.0, m.retry_after - now))
            for r in self._retries.values():
                times.append(max(0.0, r.retry_after - now))
            return min(times) if times else None

    def record_download_deleted(self, event_data: Any) -> None:
        """
        轻量缓存 DownloadDeleted 快照，绝不在事件回调内执行磁盘、网络或数据库 I/O。
        """
        if not isinstance(event_data, Mapping):
            dump = getattr(event_data, "model_dump", None)
            event_data = dump() if callable(dump) else {}
        raw_hash = str(event_data.get("hash") or "").strip().lower()
        torrents = event_data.get("torrents")
        if not isinstance(torrents, list):
            return
        now = self._clock()
        snapshots: list[DownloadDeletedTorrentSnapshot] = []
        for entry in torrents:
            if not isinstance(entry, Mapping):
                continue
            thash = str(entry.get("hash") or raw_hash).strip().lower()
            title = str(entry.get("title") or "").strip()
            total_size = _coerce_int(entry.get("size")) or 0
            if not thash or not title or total_size <= 0:
                continue
            save_path = normalize_posix_path(str(entry.get("save_path") or "")) or None
            content_path = normalize_posix_path(str(entry.get("content_path") or entry.get("path") or "")) or None
            downloader = str(entry.get("downloader") or "").strip() or None
            snapshots.append(
                DownloadDeletedTorrentSnapshot(
                    hash=thash,
                    downloader=downloader,
                    title=title,
                    total_size=total_size,
                    save_path=save_path,
                    content_path=content_path,
                    recorded_at=now,
                )
            )
        if not snapshots:
            return
        with self._lock:
            for snap in snapshots:
                self._download_deleted[snap.hash] = snap
            if len(self._download_deleted) > _MAX_DOWNLOAD_DELETED_SNAPSHOTS:
                ordered = sorted(self._download_deleted.values(), key=lambda s: s.recorded_at)
                for stale in ordered[: len(ordered) - _MAX_DOWNLOAD_DELETED_SNAPSHOTS]:
                    self._download_deleted.pop(stale.hash, None)
            self._download_deleted_dirty = True
        self._wake_worker()

    def enqueue_history_deleted(self, event_data: Any) -> bool:
        """
        在事件回调中无阻塞入队历史页删源后的辅种收尾任务，绝不做磁盘或网络操作。
        """
        with self._lock:
            if not self._enabled:
                return False
        if not isinstance(event_data, Mapping):
            dump = getattr(event_data, "model_dump", None)
            event_data = dump() if callable(dump) else {}
        if str(event_data.get("source_status") or "").strip().lower() != "deleted":
            return False
        src = normalize_posix_path(str(event_data.get("src") or ""))
        if not src:
            return False
        src_storage = str(event_data.get("src_storage") or "").strip() or None
        raw_hash = str(event_data.get("download_hash") or "").strip().lower() or None
        history_id = _coerce_int(event_data.get("history_id"))
        queued = _QueuedHistoryDelete(
            history_id=history_id,
            src=src,
            src_storage=src_storage,
            download_hash=raw_hash,
            queued_at=self._clock(),
        )
        with self._lock:
            if not self._enabled:
                return False
            self._history_delete_queue.append(queued)
        self._wake_worker()
        return True

    def _persist_manifests(self) -> None:
        with self._lock:
            payload = [m.model_dump(mode="json") for m in self._manifests.values()]
        self._save_manifests(payload)

    def _persist_retries(self) -> None:
        with self._lock:
            payload = [r.model_dump(mode="json") for r in self._retries.values()]
        self._save_retries(payload)

    def _persist_processed_ids(self) -> None:
        with self._lock:
            payload = list(self._processed_event_order)
        self._save_processed_ids(payload)

    def _flush_download_deleted(self) -> None:
        with self._lock:
            if not self._download_deleted_dirty:
                return
            payload = {k: v.model_dump(mode="json") for k, v in self._download_deleted.items()}
            self._download_deleted_dirty = False
        try:
            self._save_download_deleted(payload)
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._download_deleted_dirty = True
            logger.warning(f"Cirvel 保存下载任务删除快照失败：{exc}")

    def _persist_state_log(self) -> None:
        with self._lock:
            payload = {
                "attention_items": [a.model_dump(mode="json") for a in self._attention_items.values()],
                "recent_activities": [a.model_dump(mode="json") for a in self._recent_activities],
            }
        try:
            self._save_state_log(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存联动清理动态记录失败：{exc}")

    def _add_attention(
        self,
        *,
        item_id: str,
        title: str,
        reason: str,
        location: Optional[str] = None,
        size: Optional[int] = None,
        retryable: bool = False,
    ) -> None:
        item = AttentionItem(
            item_id=item_id,
            title=title,
            reason=reason,
            location=location,
            size=size,
            retryable=retryable,
            created_at=self._clock(),
        )
        with self._lock:
            self._attention_items[item_id] = item
            if len(self._attention_items) > _MAX_ATTENTION_ITEMS:
                oldest = sorted(self._attention_items.values(), key=lambda x: x.created_at)
                for stale in oldest[: len(oldest) - _MAX_ATTENTION_ITEMS]:
                    self._attention_items.pop(stale.item_id, None)
        self._persist_state_log()

    def _clear_attention(self, item_id: str) -> None:
        with self._lock:
            removed = self._attention_items.pop(item_id, None)
        if removed is not None:
            self._persist_state_log()

    def _add_recent(self, activity: RecentCleanupActivity) -> None:
        with self._lock:
            self._recent_activities.append(activity)
        self._persist_state_log()

    def _mark_event_processed(self, event_id: str) -> None:
        if not event_id:
            return
        with self._lock:
            if event_id in self._processed_event_set:
                return
            if len(self._processed_event_order) == self._processed_event_order.maxlen:
                evicted = self._processed_event_order.popleft()
                self._processed_event_set.discard(evicted)
            self._processed_event_order.append(event_id)
            self._processed_event_set.add(event_id)
        self._persist_processed_ids()

    def _is_event_processed(self, event_id: str) -> bool:
        if not event_id:
            return False
        with self._lock:
            if event_id in self._processed_event_set:
                return True
            if any(m.event_id == event_id for m in self._manifests.values()):
                return True
            if any(r.event is not None and r.event.event_id == event_id for r in self._retries.values()):
                return True
            return False

    def handle_events(
        self,
        server_key: str,
        events: list[IntegrationEvent],
        *,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> None:
        """
        消费一批 integration/v1 事件。每条事件先去重、规划、持久化清单或重试项，
        完成或安全落盘后再记录已受理，确保重启与重载不重复处理同一事件。
        """
        with self._exec_lock:
            if not self.enabled:
                return
            self._flush_download_deleted()
            for ev in events:
                if should_stop():
                    raise PollInterruptedError("联动清理收到停机信号，暂停消费剩余事件")
                if ev.type != "media.deleted":
                    self._mark_event_processed(ev.event_id)
                    continue
                if self._is_event_processed(ev.event_id):
                    continue
                self._process_plex_delete_event(server_key, ev, retry_id=None, should_stop=should_stop)
                self._mark_event_processed(ev.event_id)

    def process_pending(self, *, should_stop: Callable[[], bool] = lambda: False) -> None:
        """后台线程定期调用：持久化下载删除快照、续做清单、重试暂缓事件与处理历史页辅种收尾。"""
        with self._exec_lock:
            self._flush_download_deleted()
            if not self.enabled or should_stop():
                return

            # 1. 先续做已落盘的执行清单（重启恢复优先）
            now = self._clock()
            with self._lock:
                due_manifests = [
                    m.manifest_id
                    for m in sorted(self._manifests.values(), key=lambda x: x.created_at)
                    if m.retry_after <= now
                ]
            for mid in due_manifests:
                if should_stop() or not self.enabled:
                    return
                with self._lock:
                    manifest = self._manifests.get(mid)
                if manifest is not None:
                    self._resume_or_execute_manifest(manifest, is_resume=True, should_stop=should_stop)

            # 2. 处理事件回调入队的历史页删源辅种收尾
            while not should_stop() and self.enabled:
                with self._lock:
                    if not self._history_delete_queue:
                        break
                    queued = self._history_delete_queue.popleft()
                self._process_history_deleted_item(queued, retry_id=None, should_stop=should_stop)

            # 3. 从头重查之前因临时故障（下载器离线、盘不可读等）暂缓的事件
            now = self._clock()
            with self._lock:
                due_retries = [
                    r.retry_id
                    for r in sorted(self._retries.values(), key=lambda x: x.created_at)
                    if r.retry_after <= now
                ]
            for rid in due_retries:
                if should_stop() or not self.enabled:
                    return
                with self._lock:
                    retry_item = self._retries.get(rid)
                if retry_item is None:
                    continue
                if retry_item.kind == "plex_delete" and retry_item.event is not None:
                    self._process_plex_delete_event(
                        retry_item.server_key or "",
                        retry_item.event,
                        retry_id=rid,
                        should_stop=should_stop,
                    )
                elif retry_item.kind == "history_source_cleanup" and retry_item.history_src:
                    self._process_history_deleted_item(
                        _QueuedHistoryDelete(
                            history_id=retry_item.history_id,
                            src=retry_item.history_src,
                            src_storage="local",
                            download_hash=retry_item.history_hash,
                            queued_at=retry_item.created_at,
                        ),
                        retry_id=rid,
                        should_stop=should_stop,
                    )

    def _schedule_retry(
        self,
        *,
        retry_id: str,
        kind: str,
        title: str,
        reason: str,
        server_key: Optional[str] = None,
        event: Optional[IntegrationEvent] = None,
        history_src: Optional[str] = None,
        history_id: Optional[int] = None,
        history_hash: Optional[str] = None,
        location: Optional[str] = None,
    ) -> None:
        now = self._clock()
        with self._lock:
            prev = self._retries.get(retry_id)
            attempts = (prev.attempts + 1) if prev is not None else 1
            created_at = prev.created_at if prev is not None else now
            item = PendingRetryItem(
                retry_id=retry_id,
                kind="plex_delete" if kind == "plex_delete" else "history_source_cleanup",
                title=title,
                server_key=server_key,
                event=event,
                history_src=history_src,
                history_id=history_id,
                history_hash=history_hash,
                reason=reason,
                created_at=created_at,
                retry_after=now + _retry_delay(attempts - 1),
                attempts=attempts,
            )
            self._retries[retry_id] = item
        self._persist_retries()
        self._add_attention(
            item_id=f"retry:{retry_id}",
            title=title,
            reason=reason,
            location=location,
            retryable=True,
        )

    def _clear_retry(self, retry_id: Optional[str]) -> None:
        if not retry_id:
            return
        with self._lock:
            removed = self._retries.pop(retry_id, None)
        if removed is not None:
            self._persist_retries()
        self._clear_attention(f"retry:{retry_id}")

    def _plex_tail_depth(self, event: IntegrationEvent, part: IntegrationEventPart) -> int:
        is_episode = bool(event.item is not None and event.item.type == "episode")
        default_depth = 3 if is_episode else 2
        part_norm = normalize_posix_path(part.path)
        part_segs = _path_parts(part_norm)
        if len(part_segs) < default_depth:
            return len(part_segs)
        # 若已知对应 Plex 媒体库根目录，且剧集/电影目录下无季目录（扁平布局），按实际相对层数收窄，
        # 避免把库根目录名算入末尾路径。
        lib_id = event.item.library_id if event.item is not None else None
        for srv in self._servers_provider():
            for lib in srv.libraries:
                if lib_id and lib.id != lib_id:
                    continue
                for loc in lib.locations:
                    norm_loc = normalize_posix_path(loc)
                    if norm_loc and _is_relative_to(part_norm, norm_loc):
                        rel_depth = len(part_segs) - len(_path_parts(norm_loc))
                        if 0 < rel_depth < default_depth:
                            return rel_depth
        return default_depth

    def _query_successful_history_by_filename(self, filename: str) -> list[Any]:
        oper = self._transfer_history_factory()
        seen_ids: set[int] = set()
        results: list[Any] = []

        def collect_query(text_filter: Optional[str]) -> None:
            page_num = 1
            while True:
                records, total = oper.query(
                    TransferHistoryFilter(status=True, text=text_filter),
                    QueryPageRequest(
                        page=page_num,
                        count=_QUERY_PAGE_SIZE,
                        sort=QuerySort(field=QuerySortField.ID, direction=QuerySortDirection.DESC),
                    ),
                )
                for rec in records:
                    if rec.id not in seen_ids:
                        seen_ids.add(rec.id)
                        results.append(rec)
                if not records or page_num * _QUERY_PAGE_SIZE >= total:
                    break
                page_num += 1

        nfc_name = unicodedata.normalize("NFC", filename)
        nfd_name = unicodedata.normalize("NFD", filename)
        collect_query(nfc_name)
        if nfd_name != nfc_name:
            collect_query(nfd_name)
        if not results and not filename.isascii():
            # SQLite ILIKE 对非 ASCII 大小写折叠有限，仅在字面筛选未命中时回退全表成功记录。
            collect_query(None)
        return results

    def _check_dest_disk_state(self, dest_path: str, dest_fileitem: Any) -> str:
        """
        返回目标文件磁盘状态：'present'（仍在盘）、'gone'（确认消失且库根目录可读）、'unreadable'（盘异常）。
        """
        norm_dest = normalize_posix_path(dest_path)
        if not norm_dest:
            return "unreadable"
        try:
            os.lstat(norm_dest)
            return "present"
        except (FileNotFoundError, NotADirectoryError):
            pass
        except OSError:
            return "unreadable"

        # 目标路径本身不存在时，核对媒体库根目录可读性以防媒体盘掉线被误当成已删。
        configured_roots = sorted(
            (normalize_posix_path(r) for r in self._library_roots_provider() if normalize_posix_path(r)),
            key=len,
            reverse=True,
        )
        matched_root = next((r for r in configured_roots if _is_relative_to(norm_dest, r)), None)
        if matched_root:
            root_dev = _dir_readable_dev(matched_root)
            if root_dev is None:
                return "unreadable"
            _, _, _, dest_dev = _extract_fileitem_meta(dest_fileitem)
            if dest_dev is not None and root_dev != dest_dev and _dir_is_empty(matched_root) is True:
                return "unreadable"
            return "gone"

        # 未配置目录映射时，沿祖先找到最近的现存上级（跳过可能已被 Plex 清掉的影片/季目录）并校验可读。
        p = PurePosixPath(norm_dest)
        ancestors = list(p.parents)
        # 至少有一层非根目录现存且可读；若一直退到 '/' 才存在，说明整条挂载树已不可见。
        for anc in ancestors[:4]:
            anc_str = anc.as_posix()
            if anc_str == "/":
                return "unreadable"
            if _dir_readable_dev(anc_str) is not None:
                return "gone"
        return "unreadable"

    def _match_transfer_history(
        self,
        event: IntegrationEvent,
        part: IntegrationEventPart,
    ) -> Any:
        """
        按末尾路径与大小匹配唯一成功的本地整理记录，并确认目标文件确实已不在磁盘上。
        """
        norm_part = normalize_posix_path(part.path)
        part_segs = _path_parts(norm_part)
        if not part_segs:
            raise _PermanentBlockError("删除事件中的文件路径无效，未自动清理", location=part.path)
        if part.size is None or part.size <= 0:
            raise _PermanentBlockError("删除事件缺少有效文件大小，无法核对整理记录，未自动清理", location=part.path)

        depth = self._plex_tail_depth(event, part)
        if depth <= 0 or len(part_segs) < depth:
            raise _PermanentBlockError("删除事件中的路径层级不足，无法核对整理记录，未自动清理", location=part.path)
        expected_tail = _fold_parts(part_segs[-depth:])
        filename = part_segs[-1]

        candidates = self._query_successful_history_by_filename(filename)
        tail_size_matched: list[Any] = []
        for rec in candidates:
            if rec.status is not True:
                continue
            if not self._is_local_storage(rec.dest_storage):
                continue
            rec_dest = normalize_posix_path(str(rec.dest or ""))
            rec_segs = _path_parts(rec_dest)
            if len(rec_segs) < depth or _fold_parts(rec_segs[-depth:]) != expected_tail:
                continue
            dest_size, _, _, _ = _extract_fileitem_meta(rec.dest_fileitem)
            if dest_size is None:
                dest_size, _, _, _ = _extract_fileitem_meta(rec.src_fileitem)
            if dest_size != part.size:
                continue
            tail_size_matched.append(rec)

        if not tail_size_matched:
            return None

        gone: list[Any] = []
        still_present: list[Any] = []
        unreadable: list[Any] = []
        for rec in tail_size_matched:
            state = self._check_dest_disk_state(str(rec.dest or ""), rec.dest_fileitem)
            if state == "gone":
                gone.append(rec)
            elif state == "present":
                still_present.append(rec)
            else:
                unreadable.append(rec)

        if unreadable:
            raise _RetryableStepError("媒体库目录暂时不可读或磁盘可能掉线，恢复后会自动继续")
        if len(gone) == 0:
            if still_present:
                raise _PermanentBlockError(
                    "媒体库文件仍在磁盘上，未执行清理",
                    location=str(still_present[0].dest or ""),
                    size=part.size,
                )
            return None
        if len(gone) > 1:
            paths = "、".join(str(r.dest or "") for r in gone)
            raise _PermanentBlockError(
                f"找到 {len(gone)} 条均已消失且大小相同的整理记录，无法确定唯一目标，未自动清理",
                location=paths,
                size=part.size,
            )
        return gone[0]

    def _find_protected_tag(self, torrent: TorrentSnapshot) -> Optional[str]:
        with self._lock:
            protected = self._protected_tags_folded
        if not protected:
            return None
        for tag in torrent.tags:
            if tag.strip().casefold() in protected:
                return tag.strip()
        return None

    def _lookup_deleted_primary_snapshot(
        self,
        download_hash: Optional[str],
        downloader: Optional[str],
    ) -> Optional[DownloadDeletedTorrentSnapshot]:
        if not download_hash:
            return None
        key = download_hash.strip().lower()
        with self._lock:
            snap = self._download_deleted.get(key)
        if snap is None:
            return None
        if downloader and snap.downloader and snap.downloader != downloader:
            return None
        return snap

    @staticmethod
    def _derive_rel_path_from_snapshot(
        snap: DownloadDeletedTorrentSnapshot,
        src_path: str,
    ) -> Optional[str]:
        norm_src = normalize_posix_path(src_path)
        top = snap.title.strip().strip("/")
        if snap.save_path and _is_relative_to(norm_src, snap.save_path):
            rel = PurePosixPath(norm_src).relative_to(PurePosixPath(snap.save_path)).as_posix()
            if rel and rel != ".":
                # rTorrent 多文件任务的 save_path 与 content_path 同为任务目录，需补上顶层目录名。
                if (
                    snap.content_path
                    and snap.save_path == snap.content_path
                    and top
                    and not rel.startswith(f"{top}/")
                    and rel != top
                ):
                    return f"{top}/{rel}"
                return rel
        if snap.content_path:
            if norm_src == snap.content_path:
                return top
            if _is_relative_to(norm_src, snap.content_path):
                sub = PurePosixPath(norm_src).relative_to(PurePosixPath(snap.content_path)).as_posix()
                return f"{top}/{sub}" if top else sub
        return None

    def _should_inspect_torrent_files(
        self,
        torrent: TorrentSnapshot,
        *,
        src_path: str,
        primary_src_path: Optional[str],
        primary_src_stat: Optional[os.stat_result],
        record_downloader: Optional[str],
        record_hash: Optional[str],
        total_torrents: int,
    ) -> bool:
        if total_torrents <= _FULL_SCAN_TORRENT_THRESHOLD:
            return True
        if record_hash and torrent.hash == record_hash and (not record_downloader or torrent.downloader == record_downloader):
            return True
        if torrent.save_path_is_local and torrent.mapped_save_path:
            if _is_relative_to(src_path, torrent.mapped_save_path):
                return True
            if primary_src_path and _is_relative_to(primary_src_path, torrent.mapped_save_path):
                return True
        if torrent.content_path_is_local and torrent.mapped_content_path:
            if torrent.mapped_content_path in {src_path, primary_src_path}:
                return True
        if primary_src_stat is not None and primary_src_stat.st_nlink >= 2:
            return True
        return False

    def _plan_plex_delete_manifest(
        self,
        *,
        server_key: str,
        event: IntegrationEvent,
        part: IntegrationEventPart,
        record: Any,
    ) -> tuple[CleanupManifest, list[AttentionItem]]:
        """
        核对源文件、全量下载器状态与四种认种规则，在动手前构造完整待执行清单。
        """
        title = _event_display_title(event, part)
        src_path = normalize_posix_path(str(record.src or ""))
        dest_path = normalize_posix_path(str(record.dest or ""))
        src_storage = str(record.src_storage or "local").strip() or "local"
        dest_storage = str(record.dest_storage or "local").strip() or "local"
        mode = str(record.mode or "").strip().lower()
        record_downloader = str(record.downloader or "").strip() or None
        record_hash = str(record.download_hash or "").strip().lower() or None

        if not self._is_local_storage(src_storage):
            raise _PermanentBlockError(
                "源文件位于网盘存储，未自动删除，整理记录已保留以防重复整理",
                location=src_path or None,
                size=part.size,
            )

        expected_size, expected_mtime_ns, expected_mtime, _ = _extract_fileitem_meta(record.src_fileitem)
        if mode != "move":
            if expected_size is None or (expected_mtime_ns is None and expected_mtime is None):
                raise _PermanentBlockError(
                    "整理记录缺少源文件的大小或修改时间，无法核验是否同一文件，未自动清理",
                    location=src_path or None,
                    size=part.size,
                )

        try:
            inventory = self._downloaders.inspect_all(required_downloader=record_downloader)
        except DownloaderDisabledError as exc:
            raise _PermanentBlockError(str(exc), location=src_path or None, size=expected_size or part.size) from exc
        except DownloaderQueryError as exc:
            raise _RetryableStepError(str(exc)) from exc

        # 核对本地源文件：先查整理记录登记的原路径，缺失时尝试按规则 3 找回换过保存位置的主种文件。
        primary_src_path: Optional[str] = None
        primary_src_stat: Optional[os.stat_result] = None
        relocated_primary: Optional[tuple[TorrentSnapshot, TorrentFileEntry]] = None
        unmatched_notices: list[AttentionItem] = []

        def verify_source_stat(candidate_path: str, st: os.stat_result) -> None:
            if stat.S_ISLNK(st.st_mode):
                raise _PermanentBlockError(
                    "源文件是软链接，未自动清理，请人工确认",
                    location=candidate_path,
                    size=expected_size,
                )
            if not stat.S_ISREG(st.st_mode):
                raise _PermanentBlockError(
                    "源文件不是普通文件，未自动清理",
                    location=candidate_path,
                    size=expected_size,
                )
            if expected_size is None or st.st_size != expected_size:
                raise _PermanentBlockError(
                    "源文件大小与整理记录不一致，可能是同一位置新下载的文件，未自动清理",
                    location=candidate_path,
                    size=st.st_size,
                )
            if not _mtime_matches(st, expected_mtime_ns, expected_mtime):
                raise _PermanentBlockError(
                    "源文件修改时间与整理记录不一致，可能是同一位置新下载的文件，未自动清理",
                    location=candidate_path,
                    size=st.st_size,
                )

        if src_path:
            try:
                src_st = os.lstat(src_path)
            except (FileNotFoundError, NotADirectoryError):
                src_st = None
            except OSError as exc:
                raise _RetryableStepError(f"无法读取本地源文件（{exc}），恢复后会自动继续") from exc

            if src_st is not None:
                parent_dir = PurePosixPath(src_path).parent.as_posix()
                if _dir_readable_dev(parent_dir) is None:
                    raise _RetryableStepError("源文件所在下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                verify_source_stat(src_path, src_st)
                primary_src_path = src_path
                primary_src_stat = src_st
            else:
                # 尝试按规则 3 找回换过保存位置的主种文件
                if record_downloader and record_hash and expected_size is not None:
                    candidate_primary = inventory.find_torrent(record_downloader, record_hash)
                    if candidate_primary is not None:
                        try:
                            p_files = inventory.get_files(candidate_primary)
                        except DownloaderQueryError as exc:
                            raise _RetryableStepError(str(exc)) from exc
                        r3_hits = [
                            f
                            for f in p_files
                            if f.wanted
                            and f.size == expected_size
                            and _path_ends_with_segments(src_path, f.canonical_rel_path)
                        ]
                        if len(r3_hits) > 1:
                            raise _PermanentBlockError(
                                "主种内存在多个末尾路径与大小都相同的文件，无法确定唯一目标，未自动清理",
                                location=candidate_primary.mapped_content_path or candidate_primary.mapped_save_path,
                                size=candidate_primary.total_size,
                            )
                        if len(r3_hits) == 1:
                            moved_f = r3_hits[0]
                            if not candidate_primary.save_path_is_local or not moved_f.is_local:
                                raise _PermanentBlockError(
                                    "换位主种文件位于 MoviePilot 无法直接访问的路径，未自动清理",
                                    location=moved_f.mapped_path or candidate_primary.mapped_save_path,
                                    size=moved_f.size,
                                )
                            if _dir_readable_dev(candidate_primary.mapped_save_path) is None:
                                raise _RetryableStepError("换位主种的下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                            try:
                                moved_st = os.lstat(moved_f.mapped_path)
                            except (FileNotFoundError, NotADirectoryError) as exc:
                                raise _RetryableStepError("换位主种对应的本地文件暂不可见，恢复后会自动继续") from exc
                            except OSError as exc:
                                raise _RetryableStepError(f"无法读取换位主种文件（{exc}），恢复后会自动继续") from exc
                            verify_source_stat(moved_f.mapped_path, moved_st)
                            primary_src_path = moved_f.mapped_path
                            primary_src_stat = moved_st
                            relocated_primary = (candidate_primary, moved_f)
                        else:
                            # 主种 hash/下载器一致，但种子内找不到末尾路径和大小匹配的文件（例如改过名）
                            unmatched_notices.append(
                                AttentionItem(
                                    item_id=f"unmatched:{candidate_primary.downloader}:{candidate_primary.hash}",
                                    title=f"{title} / {candidate_primary.name}",
                                    reason="主种内的文件可能已改名且与整理记录对不上，未自动清理",
                                    location=candidate_primary.mapped_content_path or candidate_primary.mapped_save_path,
                                    size=candidate_primary.total_size,
                                    retryable=False,
                                    created_at=self._clock(),
                                )
                            )

                if primary_src_path is None:
                    parent_dir = PurePosixPath(src_path).parent.as_posix()
                    parent_readable = _dir_readable_dev(parent_dir) is not None
                    if mode == "move":
                        if not parent_readable:
                            # move 模式下影片子目录可能已被删空，检查再上一层下载根目录是否可读。
                            grandparent = PurePosixPath(parent_dir).parent.as_posix()
                            if grandparent == "/" or _dir_readable_dev(grandparent) is None:
                                raise _RetryableStepError("下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                    else:
                        if not parent_readable:
                            raise _RetryableStepError("源文件所在下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                        raise _PermanentBlockError(
                            "未找到整理记录对应的本地源文件，无法核验大小与修改时间，未自动清理",
                            location=src_path,
                            size=expected_size,
                        )

        all_torrents = inventory.all_torrents()
        matched_torrents: dict[tuple[str, str], TorrentSnapshot] = {}
        matched_torrent_files: dict[tuple[str, str], TorrentFileEntry] = {}
        files_to_delete: dict[str, ManifestFileEntry] = {}

        def add_file_entry(
            path: str,
            st: os.stat_result,
            *,
            save_path: Optional[str],
            save_path_dev: Optional[int],
        ) -> None:
            norm_p = normalize_posix_path(path)
            if norm_p in files_to_delete:
                # 若新来源带有更精确的下载器 save_path，补齐之。
                existing = files_to_delete[norm_p]
                if existing.save_path is None and save_path:
                    files_to_delete[norm_p] = existing.model_copy(
                        update={"save_path": save_path, "save_path_dev": save_path_dev}
                    )
                return
            eff_save = save_path or PurePosixPath(norm_p).parent.as_posix()
            eff_dev = save_path_dev if save_path_dev is not None else _dir_readable_dev(eff_save)
            files_to_delete[norm_p] = ManifestFileEntry(
                path=norm_p,
                storage="local",
                size=st.st_size,
                file_id=f"{st.st_dev}:{st.st_ino}",
                mtime_ns=st.st_mtime_ns,
                save_path=eff_save,
                save_path_dev=eff_dev,
                done=False,
            )

        if primary_src_path is not None and primary_src_stat is not None:
            p_save = relocated_primary[0].mapped_save_path if relocated_primary else PurePosixPath(primary_src_path).parent.as_posix()
            add_file_entry(
                primary_src_path,
                primary_src_stat,
                save_path=p_save,
                save_path_dev=_dir_readable_dev(p_save),
            )

        if relocated_primary is not None:
            rp_t, rp_f = relocated_primary
            matched_torrents[(rp_t.downloader, rp_t.hash)] = rp_t
            matched_torrent_files[(rp_t.downloader, rp_t.hash)] = rp_f

        # 规则 1（同路径）、规则 2（硬链接）、规则 3（同下载器与 hash 的换位主种）
        total_torrents = len(all_torrents)
        for torrent in all_torrents:
            tkey = (torrent.downloader, torrent.hash)
            if tkey in matched_torrents:
                continue
            if not self._should_inspect_torrent_files(
                torrent,
                src_path=src_path,
                primary_src_path=primary_src_path,
                primary_src_stat=primary_src_stat,
                record_downloader=record_downloader,
                record_hash=record_hash,
                total_torrents=total_torrents,
            ):
                continue
            try:
                t_files = inventory.get_files(torrent)
            except DownloaderQueryError as exc:
                raise _RetryableStepError(str(exc)) from exc

            # 规则 1：文件现在的位置就是源文件位置
            r1_hit: Optional[TorrentFileEntry] = None
            for f in t_files:
                if not f.wanted or not f.is_local:
                    continue
                if f.mapped_path == src_path or (primary_src_path and f.mapped_path == primary_src_path):
                    r1_hit = f
                    break
            if r1_hit is not None:
                matched_torrents[tkey] = torrent
                matched_torrent_files[tkey] = r1_hit
                if primary_src_path is not None and primary_src_stat is not None and r1_hit.mapped_path == primary_src_path:
                    add_file_entry(
                        primary_src_path,
                        primary_src_stat,
                        save_path=torrent.mapped_save_path,
                        save_path_dev=_dir_readable_dev(torrent.mapped_save_path),
                    )
                continue

            # 规则 2：文件与源文件是同一份数据的硬链接（同设备、同 inode，且绝不把软链接当硬链接）
            if primary_src_stat is not None:
                r2_hits: list[tuple[TorrentFileEntry, os.stat_result]] = []
                for f in t_files:
                    if not f.wanted or not f.is_local or not f.mapped_path:
                        continue
                    try:
                        fst = os.lstat(f.mapped_path)
                    except OSError:
                        continue
                    if (
                        not stat.S_ISLNK(fst.st_mode)
                        and stat.S_ISREG(fst.st_mode)
                        and fst.st_dev == primary_src_stat.st_dev
                        and fst.st_ino == primary_src_stat.st_ino
                    ):
                        r2_hits.append((f, fst))
                if r2_hits:
                    matched_torrents[tkey] = torrent
                    matched_torrent_files[tkey] = r2_hits[0][0]
                    save_dev = _dir_readable_dev(torrent.mapped_save_path)
                    for hit_f, hit_st in r2_hits:
                        add_file_entry(
                            hit_f.mapped_path,
                            hit_st,
                            save_path=torrent.mapped_save_path,
                            save_path_dev=save_dev,
                        )
                    continue

            # 规则 3：hash 与下载器均和整理记录一致，源路径以种子内相对路径结尾且大小相同，且种子内唯一符合
            if (
                record_downloader
                and record_hash
                and expected_size is not None
                and torrent.downloader == record_downloader
                and torrent.hash == record_hash
            ):
                r3_hits = [
                    f
                    for f in t_files
                    if f.wanted
                    and f.size == expected_size
                    and _path_ends_with_segments(src_path, f.canonical_rel_path)
                ]
                if len(r3_hits) > 1:
                    raise _PermanentBlockError(
                        "主种内存在多个末尾路径与大小都相同的文件，无法确定唯一目标，未自动清理",
                        location=torrent.mapped_content_path or torrent.mapped_save_path,
                        size=torrent.total_size,
                    )
                if len(r3_hits) == 1:
                    hit_f = r3_hits[0]
                    if not torrent.save_path_is_local or not hit_f.is_local:
                        raise _PermanentBlockError(
                            "换位主种文件位于 MoviePilot 无法直接访问的路径，未自动清理",
                            location=hit_f.mapped_path or torrent.mapped_save_path,
                            size=hit_f.size,
                        )
                    save_dev = _dir_readable_dev(torrent.mapped_save_path)
                    if save_dev is None:
                        raise _RetryableStepError("换位主种的下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                    try:
                        hit_st = os.lstat(hit_f.mapped_path)
                    except (FileNotFoundError, NotADirectoryError):
                        hit_st = None
                    except OSError as exc:
                        raise _RetryableStepError(f"无法读取换位主种文件（{exc}），恢复后会自动继续") from exc
                    if hit_st is not None:
                        verify_source_stat(hit_f.mapped_path, hit_st)
                        add_file_entry(
                            hit_f.mapped_path,
                            hit_st,
                            save_path=torrent.mapped_save_path,
                            save_path_dev=save_dev,
                        )
                    matched_torrents[tkey] = torrent
                    matched_torrent_files[tkey] = hit_f
                else:
                    unmatched_notices.append(
                        AttentionItem(
                            item_id=f"unmatched:{torrent.downloader}:{torrent.hash}",
                            title=f"{title} / {torrent.name}",
                            reason="主种内的文件可能已改名且与整理记录对不上，未自动清理",
                            location=torrent.mapped_content_path or torrent.mapped_save_path,
                            size=torrent.total_size,
                            retryable=False,
                            created_at=self._clock(),
                        )
                    )

        # 确定主种锚点，供规则 4 匹配另存了一份的辅种
        anchor: Optional[_PrimaryAnchor] = None
        if record_hash:
            for tkey, torrent in matched_torrents.items():
                if torrent.hash == record_hash and (not record_downloader or torrent.downloader == record_downloader):
                    mf = matched_torrent_files[tkey]
                    anchor = _PrimaryAnchor(
                        name=torrent.name,
                        total_size=torrent.total_size,
                        rel_path=mf.canonical_rel_path,
                        file_size=mf.size,
                        downloader=torrent.downloader,
                        hash=torrent.hash,
                    )
                    break
            if anchor is None:
                deleted_snap = self._lookup_deleted_primary_snapshot(record_hash, record_downloader)
                if deleted_snap is not None and expected_size is not None:
                    rel = self._derive_rel_path_from_snapshot(deleted_snap, src_path)
                    if rel:
                        anchor = _PrimaryAnchor(
                            name=deleted_snap.title,
                            total_size=deleted_snap.total_size,
                            rel_path=rel,
                            file_size=expected_size,
                            downloader=deleted_snap.downloader,
                            hash=deleted_snap.hash,
                        )
        elif matched_torrents:
            first_key = next(iter(matched_torrents))
            first_t = matched_torrents[first_key]
            first_f = matched_torrent_files[first_key]
            anchor = _PrimaryAnchor(
                name=first_t.name,
                total_size=first_t.total_size,
                rel_path=first_f.canonical_rel_path,
                file_size=first_f.size,
                downloader=first_t.downloader,
                hash=first_t.hash,
            )

        # 规则 4：整个种子名称与主种相同、总字节数一致，且内含唯一相对路径与大小都相同的文件
        if anchor is not None and anchor.name and anchor.total_size > 0 and anchor.rel_path:
            for torrent in all_torrents:
                tkey = (torrent.downloader, torrent.hash)
                if tkey in matched_torrents:
                    continue
                if torrent.total_size != anchor.total_size:
                    continue
                try:
                    t_files = inventory.get_files(torrent)
                except DownloaderQueryError as exc:
                    raise _RetryableStepError(str(exc)) from exc
                if torrent.name != anchor.name:
                    # 总大小一致但种子改了名：不删，列出提示供用户核对
                    if any(f.wanted and f.size == anchor.file_size for f in t_files):
                        unmatched_notices.append(
                            AttentionItem(
                                item_id=f"unmatched:{torrent.downloader}:{torrent.hash}",
                                title=f"{title} / {torrent.name}",
                                reason="发现总大小相同但名称不一致的种子，未自动清理",
                                location=torrent.mapped_content_path or torrent.mapped_save_path,
                                size=torrent.total_size,
                                retryable=False,
                                created_at=self._clock(),
                            )
                        )
                    continue

                r4_hits = [
                    f
                    for f in t_files
                    if f.wanted
                    and f.canonical_rel_path == anchor.rel_path
                    and f.size == anchor.file_size
                ]
                if len(r4_hits) == 1:
                    hit_f = r4_hits[0]
                    if not torrent.save_path_is_local or not hit_f.is_local:
                        raise _PermanentBlockError(
                            "关联辅种文件位于 MoviePilot 无法直接访问的路径，未自动清理",
                            location=hit_f.mapped_path or torrent.mapped_save_path,
                            size=hit_f.size,
                        )
                    save_dev = _dir_readable_dev(torrent.mapped_save_path)
                    if save_dev is None:
                        raise _RetryableStepError(f"下载器「{torrent.downloader}」的下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                    try:
                        hit_st = os.lstat(hit_f.mapped_path)
                    except (FileNotFoundError, NotADirectoryError):
                        hit_st = None
                    except OSError as exc:
                        raise _RetryableStepError(f"无法读取关联辅种文件（{exc}），恢复后会自动继续") from exc
                    if hit_st is not None:
                        if stat.S_ISLNK(hit_st.st_mode):
                            raise _PermanentBlockError(
                                "关联辅种文件是软链接，未自动清理，请人工确认",
                                location=hit_f.mapped_path,
                                size=hit_f.size,
                            )
                        if not stat.S_ISREG(hit_st.st_mode) or hit_st.st_size != anchor.file_size:
                            raise _PermanentBlockError(
                                "关联辅种文件大小与种子清单不一致，未自动清理",
                                location=hit_f.mapped_path,
                                size=hit_st.st_size,
                            )
                        add_file_entry(
                            hit_f.mapped_path,
                            hit_st,
                            save_path=torrent.mapped_save_path,
                            save_path_dev=save_dev,
                        )
                    matched_torrents[tkey] = torrent
                    matched_torrent_files[tkey] = hit_f
                elif len(r4_hits) > 1:
                    unmatched_notices.append(
                        AttentionItem(
                            item_id=f"unmatched:{torrent.downloader}:{torrent.hash}",
                            title=f"{title} / {torrent.name}",
                            reason="同名同大小辅种内存在多个重名文件，无法唯一确定，未自动清理",
                            location=torrent.mapped_content_path or torrent.mapped_save_path,
                            size=torrent.total_size,
                            retryable=False,
                            created_at=self._clock(),
                        )
                    )

        # 全量准入闸门：任意一个关联种子不满足条件，整单一样都不删
        manifest_torrents: list[ManifestTorrentEntry] = []
        for tkey in sorted(matched_torrents):
            torrent = matched_torrents[tkey]
            protected_tag = self._find_protected_tag(torrent)
            if protected_tag is not None:
                raise _PermanentBlockError(
                    f"关联种子「{torrent.name}」（{torrent.downloader}）带有保护标签「{protected_tag}」，未自动清理",
                    location=torrent.mapped_content_path or torrent.mapped_save_path,
                    size=torrent.total_size,
                )
            if torrent.is_downloading:
                raise _PermanentBlockError(
                    f"关联种子「{torrent.name}」（{torrent.downloader}）仍在下载中，未自动清理",
                    location=torrent.mapped_content_path or torrent.mapped_save_path,
                    size=torrent.total_size,
                )
            if not torrent.save_path_is_local:
                raise _PermanentBlockError(
                    f"关联种子「{torrent.name}」所在目录 MoviePilot 无法访问，未自动清理",
                    location=torrent.mapped_save_path,
                    size=torrent.total_size,
                )
            save_dev = _dir_readable_dev(torrent.mapped_save_path)
            if save_dev is None:
                raise _RetryableStepError(f"下载器「{torrent.downloader}」的下载目录不可读或磁盘可能掉线，恢复后会自动继续")
            try:
                t_files = inventory.get_files(torrent)
            except DownloaderQueryError as exc:
                raise _RetryableStepError(str(exc)) from exc
            if any(f.wanted and not f.is_local for f in t_files):
                raise _PermanentBlockError(
                    f"关联种子「{torrent.name}」包含 MoviePilot 无法访问的文件路径，未自动清理",
                    location=torrent.mapped_save_path,
                    size=torrent.total_size,
                )
            manifest_torrents.append(
                ManifestTorrentEntry(
                    downloader=torrent.downloader,
                    hash=torrent.hash,
                    name=torrent.name,
                    total_size=torrent.total_size,
                    save_path=torrent.mapped_save_path,
                    save_path_dev=save_dev,
                    done=False,
                )
            )

        dest_size, _, _, dest_dev = _extract_fileitem_meta(record.dest_fileitem)
        history_snapshot = ManifestHistorySnapshot(
            history_id=int(record.id),
            src=src_path,
            src_storage=src_storage,
            dest=dest_path,
            dest_storage=dest_storage,
            date=str(record.date) if record.date is not None else None,
            mode=str(record.mode) if record.mode is not None else None,
            title=str(record.title) if record.title is not None else None,
            year=str(record.year) if record.year is not None else None,
            seasons=str(record.seasons) if record.seasons is not None else None,
            episodes=str(record.episodes) if record.episodes is not None else None,
            downloader=record_downloader,
            download_hash=record_hash,
            src_size=expected_size,
            src_mtime_ns=expected_mtime_ns,
            src_mtime=expected_mtime,
            dest_size=dest_size if dest_size is not None else part.size,
            dest_dev=dest_dev,
            done=False,
        )
        manifest = CleanupManifest(
            manifest_id=f"plex:{event.event_id}:{record.id}",
            kind="plex_delete",
            event_id=event.event_id,
            server_key=server_key,
            title=title,
            created_at=self._clock(),
            files=sorted(files_to_delete.values(), key=lambda f: f.path),
            torrents=manifest_torrents,
            history=history_snapshot,
        )
        return manifest, unmatched_notices

    def _process_plex_delete_event(
        self,
        server_key: str,
        event: IntegrationEvent,
        *,
        retry_id: Optional[str],
        should_stop: Callable[[], bool],
    ) -> None:
        local_parts = [
            p
            for p in event.deleted_parts
            if str(p.kind or "").strip().lower() == "local"
            and p.path
            and not p.path.lower().endswith(".strm")
        ]
        if not local_parts:
            # 仅删除 STRM 版本（或无本地文件删除）：不动本地源文件、种子与记录。
            self._clear_retry(retry_id)
            return

        for idx, part in enumerate(local_parts):
            if should_stop():
                raise PollInterruptedError("联动清理收到停机信号")
            part_retry_id = retry_id or f"plex:{event.event_id}:{idx}"
            title = _event_display_title(event, part)
            try:
                record = self._match_transfer_history(event, part)
                if record is None:
                    self._clear_retry(part_retry_id)
                    continue
                manifest, unmatched_notices = self._plan_plex_delete_manifest(
                    server_key=server_key,
                    event=event,
                    part=part,
                    record=record,
                )
            except _RetryableStepError as exc:
                self._schedule_retry(
                    retry_id=part_retry_id,
                    kind="plex_delete",
                    title=title,
                    reason=str(exc),
                    server_key=server_key,
                    event=event,
                    location=part.path,
                )
                continue
            except _PermanentBlockError as exc:
                self._clear_retry(part_retry_id)
                self._add_attention(
                    item_id=f"block:{part_retry_id}",
                    title=title,
                    reason=str(exc),
                    location=exc.location or part.path,
                    size=exc.size if exc.size is not None else part.size,
                    retryable=False,
                )
                continue

            self._clear_retry(part_retry_id)
            for notice in unmatched_notices:
                self._add_attention(
                    item_id=notice.item_id,
                    title=notice.title,
                    reason=notice.reason,
                    location=notice.location,
                    size=notice.size,
                    retryable=False,
                )

            # 第一次删任何文件之前，必须先把整张清单持久化进插件数据。
            with self._lock:
                self._manifests[manifest.manifest_id] = manifest
            self._persist_manifests()
            self._resume_or_execute_manifest(manifest, is_resume=False, should_stop=should_stop)

    def _validate_manifest_before_continue(
        self,
        manifest: CleanupManifest,
        *,
        is_resume: bool,
    ) -> DownloaderInventory:
        """
        执行或续做清单前重验全部前提与快照一致性；发现重新下载或重新整理时整张作废。
        """
        required_dl = manifest.history.downloader if manifest.history is not None else None
        try:
            inventory = self._downloaders.inspect_all(required_downloader=required_dl)
        except DownloaderDisabledError as exc:
            raise _PermanentBlockError(str(exc)) from exc
        except DownloaderQueryError as exc:
            raise _RetryableStepError(str(exc)) from exc

        # 1. 复核整理记录与目标文件状态
        if manifest.history is not None and not manifest.history.done:
            h = manifest.history
            dest_meta = {"fileid": f"{h.dest_dev}:1"} if h.dest_dev is not None else None
            dest_state = self._check_dest_disk_state(h.dest, dest_meta)
            if dest_state == "present":
                raise _ManifestInvalidatedError("媒体库文件重新出现，可能已重新整理，整张清理清单已作废")
            if dest_state == "unreadable":
                raise _RetryableStepError("媒体库目录暂时不可读或磁盘可能掉线，恢复后会自动继续")

            oper = self._transfer_history_factory()
            current = oper.get(h.history_id)
            all_files_done = all(f.done for f in manifest.files)
            all_torrents_done = all(t.done for t in manifest.torrents)
            if current is None:
                if not (all_files_done and all_torrents_done):
                    raise _ManifestInvalidatedError("整理记录已不存在，整张清理清单已作废")
            else:
                cur_src = normalize_posix_path(str(current.src or ""))
                cur_dest = normalize_posix_path(str(current.dest or ""))
                cur_src_storage = str(current.src_storage or "local").strip() or "local"
                cur_dest_storage = str(current.dest_storage or "local").strip() or "local"
                cur_date = str(current.date) if current.date is not None else None
                cur_dl = str(current.downloader or "").strip() or None
                cur_hash = str(current.download_hash or "").strip().lower() or None
                cur_src_size, cur_src_mtime_ns, cur_src_mtime, _ = _extract_fileitem_meta(current.src_fileitem)
                if (
                    current.status is not True
                    or cur_src != h.src
                    or cur_dest != h.dest
                    or cur_src_storage != h.src_storage
                    or cur_dest_storage != h.dest_storage
                    or cur_date != h.date
                    or cur_dl != h.downloader
                    or cur_hash != h.download_hash
                    or cur_src_size != h.src_size
                    or cur_src_mtime_ns != h.src_mtime_ns
                    or cur_src_mtime != h.src_mtime
                ):
                    raise _ManifestInvalidatedError("整理记录内容已变化（可能已重新整理），整张清理清单已作废")

        # 2. 复核单子里的全部本地文件
        changed_manifest = False
        for idx, entry in enumerate(manifest.files):
            if entry.storage != "local":
                raise _ManifestInvalidatedError("清单中出现非本地文件，已作废")
            check_dir = entry.save_path or PurePosixPath(entry.path).parent.as_posix()
            cur_dev = _dir_readable_dev(check_dir)
            if cur_dev is None or (entry.save_path_dev is not None and cur_dev != entry.save_path_dev):
                raise _RetryableStepError("下载目录不可读或挂载发生变化，恢复后会自动继续")
            try:
                st = os.lstat(entry.path)
            except (FileNotFoundError, NotADirectoryError):
                if not entry.done:
                    # 续做时文件已经不在（且所在目录挂载未变），算做完并划掉。
                    manifest.files[idx] = entry.model_copy(update={"done": True})
                    changed_manifest = True
                continue
            except OSError as exc:
                raise _RetryableStepError(f"无法检查待删文件状态（{exc}），恢复后会自动继续") from exc

            if entry.done:
                raise _ManifestInvalidatedError(
                    f"已划掉的文件「{PurePosixPath(entry.path).name}」重新出现（可能已重新下载），整张清理清单已作废"
                )
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise _ManifestInvalidatedError("待删文件类型已变化，整张清理清单已作废")
            if (
                st.st_size != entry.size
                or f"{st.st_dev}:{st.st_ino}" != entry.file_id
                or st.st_mtime_ns != entry.mtime_ns
            ):
                raise _ManifestInvalidatedError(
                    f"文件「{PurePosixPath(entry.path).name}」的大小、文件编号或修改时间与清单不符（可能已重新下载），整张清理清单已作废"
                )

        if changed_manifest:
            with self._lock:
                self._manifests[manifest.manifest_id] = manifest
            self._persist_manifests()

        # 3. 复核单子里的全部未收尾种子（保护标签、下载状态、做种时长、下载目录挂载、文件可见性）
        for entry in manifest.torrents:
            if entry.done:
                continue
            cur_dev = _dir_readable_dev(entry.save_path)
            if cur_dev is None or (entry.save_path_dev is not None and cur_dev != entry.save_path_dev):
                raise _RetryableStepError(f"下载器「{entry.downloader}」的下载目录不可读或挂载发生变化，恢复后会自动继续")
            live = inventory.find_torrent(entry.downloader, entry.hash)
            if live is None:
                continue
            protected_tag = self._find_protected_tag(live)
            if protected_tag is not None:
                raise _PermanentBlockError(
                    f"关联种子「{live.name}」（{live.downloader}）已带有保护标签「{protected_tag}」，暂停继续清理",
                    location=live.mapped_content_path or live.mapped_save_path,
                    size=live.total_size,
                )
            if live.is_downloading:
                raise _PermanentBlockError(
                    f"关联种子「{live.name}」（{live.downloader}）正在下载中，暂停继续清理",
                    location=live.mapped_content_path or live.mapped_save_path,
                    size=live.total_size,
                )
            if manifest.min_seeding_seconds is not None:
                if live.seeding_time_seconds is None or live.seeding_time_seconds < manifest.min_seeding_seconds:
                    raise _PermanentBlockError(
                        f"关联种子「{live.name}」（{live.downloader}）尚未达到要求的做种时长，暂停继续清理",
                        location=live.mapped_content_path or live.mapped_save_path,
                        size=live.total_size,
                    )
            try:
                live_files = inventory.get_files(live)
            except DownloaderQueryError as exc:
                raise _RetryableStepError(str(exc)) from exc
            if any(f.wanted and not f.is_local for f in live_files):
                raise _PermanentBlockError(
                    f"关联种子「{live.name}」包含 MoviePilot 无法访问的文件路径，暂停继续清理",
                    location=live.mapped_save_path,
                    size=live.total_size,
                )
            if is_resume and manifest.kind == "plex_delete":
                # 若重启期间种子换了名或总大小，说明不是原任务，拒绝继续
                if entry.name and live.name != entry.name:
                    raise _ManifestInvalidatedError("关联种子信息已变化，整张清理清单已作废")
        return inventory

    def _invalidate_manifest(self, manifest: CleanupManifest, reason: str) -> None:
        with self._lock:
            self._manifests.pop(manifest.manifest_id, None)
        self._persist_manifests()
        self._clear_attention(f"manifest:{manifest.manifest_id}")
        self._add_attention(
            item_id=f"invalidated:{manifest.manifest_id}",
            title=manifest.title,
            reason=reason,
            location=manifest.history.src if manifest.history else None,
            retryable=False,
        )

    def _defer_manifest(self, manifest: CleanupManifest, reason: str, *, retryable: bool) -> None:
        now = self._clock()
        attempts = manifest.attempts + 1
        updated = manifest.model_copy(
            update={
                "last_error": reason,
                "attempts": attempts,
                "retry_after": (now + _retry_delay(attempts - 1)) if retryable else (now + 3600.0),
            }
        )
        with self._lock:
            self._manifests[manifest.manifest_id] = updated
        self._persist_manifests()
        self._add_attention(
            item_id=f"manifest:{manifest.manifest_id}",
            title=manifest.title,
            reason=reason,
            location=manifest.history.src if manifest.history else None,
            retryable=retryable,
        )

    def _resume_or_execute_manifest(
        self,
        manifest: CleanupManifest,
        *,
        is_resume: bool,
        should_stop: Callable[[], bool],
    ) -> None:
        try:
            inventory = self._validate_manifest_before_continue(manifest, is_resume=is_resume)
        except _ManifestInvalidatedError as exc:
            logger.warning(f"Cirvel 清理清单作废（{manifest.manifest_id}）：{exc}")
            self._invalidate_manifest(manifest, str(exc))
            return
        except _RetryableStepError as exc:
            self._defer_manifest(manifest, str(exc), retryable=True)
            return
        except _PermanentBlockError as exc:
            self._defer_manifest(manifest, str(exc), retryable=False)
            return

        # 步骤 1：逐个删单子里的本地文件，删完即划掉并持久化
        for idx, entry in enumerate(manifest.files):
            if should_stop():
                return
            if entry.done:
                continue
            if entry.storage != "local":
                self._invalidate_manifest(manifest, "清单包含非本地文件，已作废")
                return
            try:
                st = os.lstat(entry.path)
            except (FileNotFoundError, NotADirectoryError):
                manifest.files[idx] = entry.model_copy(update={"done": True})
                with self._lock:
                    self._manifests[manifest.manifest_id] = manifest
                self._persist_manifests()
                continue
            except OSError as exc:
                self._defer_manifest(manifest, f"检查待删文件失败（{exc}），稍后重试", retryable=True)
                return

            if (
                stat.S_ISLNK(st.st_mode)
                or not stat.S_ISREG(st.st_mode)
                or st.st_size != entry.size
                or f"{st.st_dev}:{st.st_ino}" != entry.file_id
                or st.st_mtime_ns != entry.mtime_ns
            ):
                self._invalidate_manifest(manifest, "删除前核对发现源文件已变化，整张清理清单已作废")
                return

            try:
                os.unlink(entry.path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                self._defer_manifest(manifest, f"删除本地文件失败（{exc}），源文件保留，整理记录同步保留", retryable=True)
                return

            manifest.files[idx] = entry.model_copy(update={"done": True})
            with self._lock:
                self._manifests[manifest.manifest_id] = manifest
            self._persist_manifests()

        if any(not f.done for f in manifest.files):
            return

        # 步骤 2：相关种子里选中下载的文件一个都不剩了才移除种子（delete_file=False），还有别的文件时留着
        for idx, entry in enumerate(manifest.torrents):
            if should_stop():
                return
            if entry.done:
                continue
            cur_dev = _dir_readable_dev(entry.save_path)
            if cur_dev is None or (entry.save_path_dev is not None and cur_dev != entry.save_path_dev):
                self._defer_manifest(
                    manifest,
                    f"下载器「{entry.downloader}」的下载目录不可读或挂载变化，恢复后会自动继续",
                    retryable=True,
                )
                return
            live = inventory.find_torrent(entry.downloader, entry.hash)
            if live is None:
                manifest.torrents[idx] = entry.model_copy(update={"done": True, "outcome": "already_gone"})
                with self._lock:
                    self._manifests[manifest.manifest_id] = manifest
                self._persist_manifests()
                continue
            protected_tag = self._find_protected_tag(live)
            if protected_tag is not None:
                self._defer_manifest(
                    manifest,
                    f"关联种子「{live.name}」（{live.downloader}）带有保护标签「{protected_tag}」，暂停移除",
                    retryable=False,
                )
                return
            if live.is_downloading:
                self._defer_manifest(
                    manifest,
                    f"关联种子「{live.name}」（{live.downloader}）正在下载中，暂停移除",
                    retryable=False,
                )
                return
            try:
                live_files = inventory.get_files(live)
            except DownloaderQueryError as exc:
                self._defer_manifest(manifest, str(exc), retryable=True)
                return
            selected_files = [f for f in live_files if f.wanted]
            if not selected_files:
                self._defer_manifest(
                    manifest,
                    f"无法确认种子「{live.name}」的选中文件清单，暂停移除",
                    retryable=True,
                )
                return
            if any(not f.is_local for f in selected_files):
                self._defer_manifest(
                    manifest,
                    f"种子「{live.name}」包含 MoviePilot 无法访问的文件路径，暂停移除",
                    retryable=False,
                )
                return

            has_remaining_selected = False
            for sf in selected_files:
                try:
                    os.lstat(sf.mapped_path)
                    has_remaining_selected = True
                    break
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError as exc:
                    self._defer_manifest(
                        manifest,
                        f"核对种子剩余文件失败（{exc}），恢复后会自动继续",
                        retryable=True,
                    )
                    return

            if has_remaining_selected:
                manifest.torrents[idx] = entry.model_copy(update={"done": True, "outcome": "kept_remaining_files"})
            else:
                try:
                    removed = self._downloaders.remove_torrent_keep_data(entry.downloader, entry.hash)
                except DownloaderQueryError as exc:
                    self._defer_manifest(manifest, str(exc), retryable=True)
                    return
                if not removed:
                    self._defer_manifest(
                        manifest,
                        f"从下载器「{entry.downloader}」移除种子失败，稍后重试",
                        retryable=True,
                    )
                    return
                manifest.torrents[idx] = entry.model_copy(update={"done": True, "outcome": "removed"})
            with self._lock:
                self._manifests[manifest.manifest_id] = manifest
            self._persist_manifests()

        if any(not t.done for t in manifest.torrents):
            return

        # 步骤 3：删整理记录，把下载文件标成已删除，删完再查一次确认生效
        deleted_history_ids: list[int] = []
        if manifest.history is not None and not manifest.history.done:
            if should_stop():
                return
            h = manifest.history
            try:
                h_oper = self._transfer_history_factory()
                h_oper.delete(h.history_id)
                if h_oper.get(h.history_id) is not None:
                    self._defer_manifest(manifest, "整理记录未能成功删除，稍后重试", retryable=True)
                    return

                d_oper = self._download_history_factory()
                fullpaths = list(dict.fromkeys([h.src, *(f.path for f in manifest.files if f.storage == "local")]))
                for fp in fullpaths:
                    if not fp:
                        continue
                    uri = FileURI(storage="local", path=fp).uri
                    d_oper.delete_file_by_fullpath(uri)
                    active_rows = [
                        row for row in (d_oper.get_files_by_fullpath(uri) or []) if getattr(row, "state", None) == 1
                    ]
                    if active_rows:
                        self._defer_manifest(manifest, "下载文件记录未能标记为已删除，稍后重试", retryable=True)
                        return
            except Exception as exc:  # noqa: BLE001
                self._defer_manifest(manifest, f"清理整理记录或下载文件状态失败（{exc}），稍后重试", retryable=True)
                return

            manifest.history = h.model_copy(update={"done": True})
            deleted_history_ids.append(h.history_id)

        # 全单完成：移出待执行清单并写入「最近做了什么」
        with self._lock:
            self._manifests.pop(manifest.manifest_id, None)
        self._persist_manifests()
        self._clear_attention(f"manifest:{manifest.manifest_id}")

        deleted_files = [f.path for f in manifest.files]
        removed_torrents = [f"{t.downloader}/{t.hash}" for t in manifest.torrents if t.outcome == "removed"]
        kept_torrents = [f"{t.downloader}/{t.hash}" for t in manifest.torrents if t.outcome == "kept_remaining_files"]
        parts_desc: list[str] = []
        if deleted_files:
            parts_desc.append(f"删除 {len(deleted_files)} 个本地源文件")
        if removed_torrents:
            parts_desc.append(f"移除 {len(removed_torrents)} 个种子")
        if kept_torrents:
            parts_desc.append(f"保留 {len(kept_torrents)} 个仍有其余文件的种子")
        if deleted_history_ids:
            parts_desc.append("清理整理记录")
        summary = "，".join(parts_desc) if parts_desc else "已完成核对，无需删除额外项"

        self._add_recent(
            RecentCleanupActivity(
                activity_id=f"done:{manifest.manifest_id}:{int(self._clock() * 1000)}",
                kind=manifest.kind,
                title=manifest.title,
                summary=summary,
                deleted_files=deleted_files,
                removed_torrents=removed_torrents,
                kept_torrents=kept_torrents,
                deleted_history_ids=deleted_history_ids,
                completed_at=self._clock(),
            )
        )

    def _process_history_deleted_item(
        self,
        queued: _QueuedHistoryDelete,
        *,
        retry_id: Optional[str],
        should_stop: Callable[[], bool],
    ) -> None:
        """
        MoviePilot 历史页删除并成功删掉本地源文件后，按同位置规则收尾辅种。

        不查硬链接，不要求媒体库文件不在，遵守保护标签与下载中检查，移除时始终 delete_file=False。
        """
        if should_stop():
            return
        if not self._is_local_storage(queued.src_storage):
            self._clear_retry(retry_id)
            return
        src_path = normalize_posix_path(queued.src)
        if not src_path:
            self._clear_retry(retry_id)
            return
        item_retry_id = retry_id or f"hist:{queued.history_id or 0}:{src_path}"
        title = PurePosixPath(src_path).name or src_path

        try:
            inventory = self._downloaders.inspect_all()
        except DownloaderQueryError as exc:
            self._schedule_retry(
                retry_id=item_retry_id,
                kind="history_source_cleanup",
                title=title,
                reason=str(exc),
                history_src=src_path,
                history_id=queued.history_id,
                history_hash=queued.download_hash,
                location=src_path,
            )
            return

        # 仅找文件位置就是源文件位置的种子（同目录主种/辅种）
        all_torrents = inventory.all_torrents()
        matched: list[TorrentSnapshot] = []
        for torrent in all_torrents:
            if len(all_torrents) > _FULL_SCAN_TORRENT_THRESHOLD:
                if not (
                    (torrent.save_path_is_local and torrent.mapped_save_path and _is_relative_to(src_path, torrent.mapped_save_path))
                    or (torrent.content_path_is_local and torrent.mapped_content_path == src_path)
                ):
                    continue
            try:
                t_files = inventory.get_files(torrent)
            except DownloaderQueryError as exc:
                self._schedule_retry(
                    retry_id=item_retry_id,
                    kind="history_source_cleanup",
                    title=title,
                    reason=str(exc),
                    history_src=src_path,
                    history_id=queued.history_id,
                    history_hash=queued.download_hash,
                    location=src_path,
                )
                return
            if any(f.wanted and f.is_local and f.mapped_path == src_path for f in t_files):
                matched.append(torrent)

        if not matched:
            self._clear_retry(item_retry_id)
            return

        eligible: list[ManifestTorrentEntry] = []
        for torrent in matched:
            protected_tag = self._find_protected_tag(torrent)
            if protected_tag is not None:
                self._add_attention(
                    item_id=f"hist-protected:{torrent.downloader}:{torrent.hash}",
                    title=torrent.name or title,
                    reason=f"同目录种子「{torrent.name}」（{torrent.downloader}）带有保护标签「{protected_tag}」，已保留",
                    location=torrent.mapped_content_path or torrent.mapped_save_path,
                    size=torrent.total_size,
                    retryable=False,
                )
                continue
            if torrent.is_downloading:
                self._add_attention(
                    item_id=f"hist-downloading:{torrent.downloader}:{torrent.hash}",
                    title=torrent.name or title,
                    reason=f"同目录种子「{torrent.name}」（{torrent.downloader}）仍在下载中，已保留",
                    location=torrent.mapped_content_path or torrent.mapped_save_path,
                    size=torrent.total_size,
                    retryable=False,
                )
                continue
            if not torrent.save_path_is_local:
                self._add_attention(
                    item_id=f"hist-unmapped:{torrent.downloader}:{torrent.hash}",
                    title=torrent.name or title,
                    reason=f"同目录种子「{torrent.name}」的下载目录 MoviePilot 无法访问，已保留",
                    location=torrent.mapped_save_path,
                    size=torrent.total_size,
                    retryable=False,
                )
                continue
            save_dev = _dir_readable_dev(torrent.mapped_save_path)
            if save_dev is None:
                self._schedule_retry(
                    retry_id=item_retry_id,
                    kind="history_source_cleanup",
                    title=title,
                    reason=f"下载器「{torrent.downloader}」的下载目录不可读或磁盘可能掉线，恢复后会自动继续",
                    history_src=src_path,
                    history_id=queued.history_id,
                    history_hash=queued.download_hash,
                    location=torrent.mapped_save_path,
                )
                return
            eligible.append(
                ManifestTorrentEntry(
                    downloader=torrent.downloader,
                    hash=torrent.hash,
                    name=torrent.name,
                    total_size=torrent.total_size,
                    save_path=torrent.mapped_save_path,
                    save_path_dev=save_dev,
                    done=False,
                )
            )

        self._clear_retry(item_retry_id)
        if not eligible:
            return

        manifest = CleanupManifest(
            manifest_id=f"hist:{queued.history_id or 0}:{int(self._clock() * 1000)}:{len(eligible)}",
            kind="history_source_cleanup",
            title=title,
            created_at=self._clock(),
            files=[],
            torrents=eligible,
            history=None,
        )
        with self._lock:
            self._manifests[manifest.manifest_id] = manifest
        self._persist_manifests()
        self._resume_or_execute_manifest(manifest, is_resume=False, should_stop=should_stop)

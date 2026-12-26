"""
Cirvel 联动清理认种与规划模块（1E）。

职责限定为事件去重、整理记录路径匹配、四种认种规则、批次共享下载器读取、
临时/每小时重查调度与历史页删源入口；清单持久化、动手前复核、文件与附带文件删除、
种子移除、空文件夹清理与整理记录核销全部委托给 cleanup_executor.CleanupExecutor。
"""

from __future__ import annotations

import os
import stat
import threading
import time
import unicodedata
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Mapping, Optional

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.schemas.query import QueryPageRequest, QuerySort, QuerySortDirection, QuerySortField, TransferHistoryFilter
from app.sdk.logging import logger
from app.sdk.services import StorageHelper

from .cleanup_executor import (
    DEFAULT_PROTECTED_TAGS,
    HOURLY_RETRY_SECONDS,
    CleanupExecutor,
    PermanentBlockError,
    RetryableStepError,
    build_history_snapshot,
    check_dest_disk_state,
    check_torrent_guard,
    coerce_int,
    collect_companion_files,
    dir_readable_dev,
    extract_fileitem_meta,
    format_size_human,
    host_video_extensions,
    is_relative_to,
    parse_protected_tags,
    retry_backoff,
)
from .client import normalize_posix_path
from .downloader_bridge import (
    DownloaderBridge,
    DownloaderInventory,
    DownloaderQueryError,
    TorrentFileEntry,
    TorrentSnapshot,
    torrent_rmdir_stop_dir,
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
)

__all__ = [
    "DEFAULT_PROTECTED_TAGS",
    "HOURLY_RETRY_SECONDS",
    "LinkedCleanupManager",
    "format_size_human",
    "parse_protected_tags",
]

_MAX_PROCESSED_EVENT_IDS = 2048
_MAX_DOWNLOAD_DELETED_SNAPSHOTS = 500
_MTIME_TOLERANCE_SECONDS = 1e-3
_QUERY_PAGE_SIZE = 200


def _path_parts(path: str) -> tuple[str, ...]:
    norm = normalize_posix_path(path)
    return tuple(seg for seg in PurePosixPath(norm).parts if seg and seg != "/") if norm else ()


def _fold_parts(parts: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(seg.casefold() if seg.isascii() else unicodedata.normalize("NFC", seg).casefold() for seg in parts)


def _path_ends_with_segments(full_path: str, rel_path: str) -> bool:
    fp = _path_parts(full_path)
    rp = tuple(seg for seg in PurePosixPath(rel_path.replace("\\", "/").lstrip("/")).parts if seg and seg != "/")
    return bool(fp and rp and len(fp) >= len(rp) and fp[-len(rp) :] == rp)


def _mtime_matches(st: os.stat_result, expected_ns: Optional[int], expected_s: Optional[float]) -> bool:
    if expected_ns is not None:
        return st.st_mtime_ns == expected_ns
    return expected_s is not None and abs(st.st_mtime - expected_s) <= _MTIME_TOLERANCE_SECONDS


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
        if item.type == "episode" and (show := item.show_title or item.title or ""):
            se = f" S{item.season:02d}E{item.episode:02d}" if item.season is not None and item.episode is not None else (
                f" S{item.season:02d}" if item.season is not None else ""
            )
            return f"{show}{se}".strip()
        if item.title:
            return f"{item.title} ({item.year})" if item.year else item.title
    return (PurePosixPath(normalize_posix_path(part.path)).name or part.path) if (part and part.path) else event.event_id


def _verify_source_stat(path: str, st: os.stat_result, *, expected_size: Optional[int], expected_ns: Optional[int], expected_s: Optional[float]) -> None:
    if stat.S_ISLNK(st.st_mode):
        raise PermanentBlockError("源文件是软链接，未自动清理，请人工确认", location=path, size=expected_size)
    if not stat.S_ISREG(st.st_mode):
        raise PermanentBlockError("源文件不是普通文件，未自动清理", location=path, size=expected_size)
    if expected_size is None or st.st_size != expected_size:
        raise PermanentBlockError("源文件大小与整理记录不一致，可能是同一位置新下载的文件，未自动清理", location=path, size=st.st_size)
    if not _mtime_matches(st, expected_ns, expected_s):
        raise PermanentBlockError("源文件修改时间与整理记录不一致，可能是同一位置新下载的文件，未自动清理", location=path, size=st.st_size)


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


class _BatchInventoryCache:
    """同一批删除的规划阶段共享一次全量下载器读取与索引缓存。"""

    def __init__(self, bridge: DownloaderBridge, hourly_retry_seconds: float) -> None:
        self._bridge = bridge
        self._hourly = hourly_retry_seconds
        self._inventory: Optional[DownloaderInventory] = None
        self._error: Optional[Exception] = None

    @property
    def current(self) -> Optional[DownloaderInventory]:
        return self._inventory

    def get(self, *, required_downloader: Optional[str] = None) -> DownloaderInventory:
        if self._error is not None:
            raise self._error
        if self._inventory is None:
            try:
                self._inventory = self._bridge.inspect_all()
            except DownloaderQueryError as exc:
                self._error = RetryableStepError(str(exc))
                raise self._error from exc
        if required_downloader and required_downloader not in self._inventory.enabled_configs:
            raise RetryableStepError(f"整理记录对应的下载器「{required_downloader}」已停用，每小时重查一次", retry_delay_seconds=self._hourly)
        return self._inventory


class LinkedCleanupManager:
    """管理联动清理的事件消费、认种规划、历史页辅种收尾、重试调度与状态聚合。"""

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
        hourly_retry_seconds: float = HOURLY_RETRY_SECONDS,
    ) -> None:
        self._downloaders = downloader_bridge or DownloaderBridge()
        self._transfer_history_factory = transfer_history_factory
        self._is_local_storage = is_local_storage
        self._library_roots_provider = library_roots_provider
        self._servers_provider = servers_provider
        self._save_retries = save_retries
        self._save_processed_ids = save_processed_ids
        self._save_download_deleted = save_download_deleted
        self._wake_worker = wake_worker
        self._clock = clock
        self._hourly_retry_seconds = max(1.0, float(hourly_retry_seconds))
        self._executor = CleanupExecutor(
            downloader_bridge=self._downloaders,
            transfer_history_factory=transfer_history_factory,
            download_history_factory=download_history_factory,
            library_roots_provider=library_roots_provider,
            save_manifests=save_manifests,
            save_state_log=save_state_log,
            clock=clock,
            hourly_retry_seconds=self._hourly_retry_seconds,
        )
        self._lock = threading.RLock()
        self._exec_lock = threading.Lock()
        self._enabled = False
        self._retries: dict[str, PendingRetryItem] = {}
        self._processed_event_order: deque[str] = deque(maxlen=_MAX_PROCESSED_EVENT_IDS)
        self._processed_event_set: set[str] = set()
        self._download_deleted: dict[str, DownloadDeletedTorrentSnapshot] = {}
        self._download_deleted_dirty = False
        self._history_delete_queue: deque[_QueuedHistoryDelete] = deque()

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def executor(self) -> CleanupExecutor:
        return self._executor

    def configure(self, *, enabled: bool, protected_tags: Sequence[str]) -> None:
        self._executor.set_protected_tags(protected_tags)
        with self._lock:
            self._enabled = bool(enabled)
            if not self._enabled:
                self._history_delete_queue.clear()

    def load_persisted(
        self, *, raw_manifests: Any = None, raw_retries: Any = None, raw_processed_ids: Any = None, raw_download_deleted: Any = None, raw_state_log: Any = None
    ) -> None:
        self._executor.load_persisted(raw_manifests=raw_manifests, raw_state_log=raw_state_log)
        retries: dict[str, PendingRetryItem] = {}
        for item in raw_retries if isinstance(raw_retries, list) else ():
            if isinstance(item, dict):
                try:
                    r = PendingRetryItem.model_validate(item)
                    retries[r.retry_id] = r
                except Exception:  # noqa: BLE001
                    continue
        processed_order: deque[str] = deque(maxlen=_MAX_PROCESSED_EVENT_IDS)
        processed_set: set[str] = set()
        for eid in (raw_processed_ids[-_MAX_PROCESSED_EVENT_IDS:] if isinstance(raw_processed_ids, list) else ()):
            if isinstance(eid, str) and eid and eid not in processed_set:
                processed_order.append(eid)
                processed_set.add(eid)
        dd_map: dict[str, DownloadDeletedTorrentSnapshot] = {}
        for k, v in (raw_download_deleted.items() if isinstance(raw_download_deleted, dict) else ()):
            if isinstance(k, str) and isinstance(v, dict):
                try:
                    snap = DownloadDeletedTorrentSnapshot.model_validate(v)
                    dd_map[snap.hash.lower()] = snap
                except Exception:  # noqa: BLE001
                    continue
        with self._lock:
            self._retries, self._processed_event_order, self._processed_event_set = retries, processed_order, processed_set
            self._download_deleted, self._download_deleted_dirty = dd_map, False

    def get_status(self) -> LinkedCleanupStatus:
        manifests, attention, recent = self._executor.snapshot_state()
        with self._lock:
            return LinkedCleanupStatus(
                enabled=self._enabled,
                protected_tags=self._executor.protected_tags,
                active_manifests=manifests,
                pending_retries=sorted((r.model_copy(deep=True) for r in self._retries.values()), key=lambda r: r.created_at),
                attention_items=attention,
                recent_activities=recent,
            )

    def has_pending_work(self) -> bool:
        if self._executor.has_active_manifests():
            return True
        with self._lock:
            return bool(self._history_delete_queue or self._retries or self._download_deleted_dirty)

    def next_retry_wait_seconds(self) -> Optional[float]:
        now = self._clock()
        waits = [w] if (w := self._executor.next_manifest_wait()) is not None else []
        with self._lock:
            if self._history_delete_queue or self._download_deleted_dirty:
                return 0.0
            waits.extend(max(0.0, r.retry_after - now) for r in self._retries.values())
        return min(waits) if waits else None

    def record_download_deleted(self, event_data: Any) -> None:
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
            total_size = coerce_int(entry.get("size")) or 0
            if thash and title and total_size > 0:
                snapshots.append(
                    DownloadDeletedTorrentSnapshot(
                        hash=thash,
                        downloader=str(entry.get("downloader") or "").strip() or None,
                        title=title,
                        total_size=total_size,
                        save_path=normalize_posix_path(str(entry.get("save_path") or "")) or None,
                        content_path=normalize_posix_path(str(entry.get("content_path") or entry.get("path") or "")) or None,
                        recorded_at=now,
                    )
                )
        if not snapshots:
            return
        with self._lock:
            for snap in snapshots:
                self._download_deleted[snap.hash] = snap
            if len(self._download_deleted) > _MAX_DOWNLOAD_DELETED_SNAPSHOTS:
                for stale in sorted(self._download_deleted.values(), key=lambda s: s.recorded_at)[: len(self._download_deleted) - _MAX_DOWNLOAD_DELETED_SNAPSHOTS]:
                    self._download_deleted.pop(stale.hash, None)
            self._download_deleted_dirty = True
        self._wake_worker()

    def enqueue_history_deleted(self, event_data: Any) -> bool:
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
        queued = _QueuedHistoryDelete(
            history_id=coerce_int(event_data.get("history_id")),
            src=src,
            src_storage=str(event_data.get("src_storage") or "").strip() or None,
            download_hash=str(event_data.get("download_hash") or "").strip().lower() or None,
            queued_at=self._clock(),
        )
        with self._lock:
            if not self._enabled:
                return False
            self._history_delete_queue.append(queued)
        self._wake_worker()
        return True

    def _persist_retries(self) -> None:
        with self._lock:
            payload = [r.model_dump(mode="json") for r in self._retries.values()]
        self._save_retries(payload)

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

    def _mark_event_processed(self, event_id: str) -> None:
        if not event_id:
            return
        with self._lock:
            if event_id in self._processed_event_set:
                return
            if len(self._processed_event_order) == self._processed_event_order.maxlen:
                self._processed_event_set.discard(self._processed_event_order.popleft())
            self._processed_event_order.append(event_id)
            self._processed_event_set.add(event_id)
            payload = list(self._processed_event_order)
        self._save_processed_ids(payload)

    def _is_event_processed(self, event_id: str) -> bool:
        if not event_id:
            return False
        if self._executor.has_event_in_manifests(event_id):
            return True
        with self._lock:
            return event_id in self._processed_event_set or any(
                r.event is not None and r.event.event_id == event_id for r in self._retries.values()
            )

    def _schedule_retry(
        self,
        *,
        retry_id: str,
        kind: str,
        title: str,
        reason: str,
        retry_delay_seconds: Optional[float] = None,
        server_key: Optional[str] = None,
        event: Optional[IntegrationEvent] = None,
        history_src: Optional[str] = None,
        history_id: Optional[int] = None,
        history_hash: Optional[str] = None,
        location: Optional[str] = None,
        size: Optional[int] = None,
    ) -> None:
        now = self._clock()
        with self._lock:
            prev = self._retries.get(retry_id)
            attempts = (prev.attempts + 1) if prev is not None else 1
            created_at = prev.created_at if prev is not None else now
            delay = retry_delay_seconds if retry_delay_seconds is not None else retry_backoff(attempts - 1)
            self._retries[retry_id] = PendingRetryItem(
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
                retry_after=now + delay,
                attempts=attempts,
            )
        self._persist_retries()
        self._executor.add_attention(item_id=f"retry:{retry_id}", title=title, reason=reason, location=location, size=size, retryable=True)

    def _clear_retry(self, retry_id: Optional[str]) -> None:
        if not retry_id:
            return
        with self._lock:
            removed = self._retries.pop(retry_id, None)
        if removed is not None:
            self._persist_retries()
        self._executor.clear_attention(f"retry:{retry_id}")

    def handle_events(self, server_key: str, events: list[IntegrationEvent], *, should_stop: Callable[[], bool] = lambda: False) -> None:
        with self._exec_lock:
            if not self.enabled:
                return
            self._flush_download_deleted()
            batch_cache = _BatchInventoryCache(self._downloaders, self._hourly_retry_seconds)
            for ev in events:
                if should_stop():
                    raise PollInterruptedError("联动清理收到停机信号，暂停消费剩余事件")
                if ev.type != "media.deleted":
                    self._mark_event_processed(ev.event_id)
                    continue
                if self._is_event_processed(ev.event_id):
                    continue
                self._process_plex_delete_event(server_key, ev, retry_id=None, batch_cache=batch_cache, should_stop=should_stop)
                self._mark_event_processed(ev.event_id)

    def process_pending(self, *, should_stop: Callable[[], bool] = lambda: False) -> None:
        with self._exec_lock:
            self._flush_download_deleted()
            if not self.enabled or should_stop():
                return
            self._executor.resume_due_manifests(should_stop=should_stop)
            batch_cache = _BatchInventoryCache(self._downloaders, self._hourly_retry_seconds)

            while not should_stop() and self.enabled:
                with self._lock:
                    if not self._history_delete_queue:
                        break
                    queued = self._history_delete_queue.popleft()
                self._process_history_deleted_item(queued, retry_id=None, batch_cache=batch_cache, should_stop=should_stop)

            now = self._clock()
            with self._lock:
                due_ids = [r.retry_id for r in sorted(self._retries.values(), key=lambda x: x.created_at) if r.retry_after <= now]
            for rid in due_ids:
                if should_stop() or not self.enabled:
                    return
                with self._lock:
                    item = self._retries.get(rid)
                if item is None:
                    continue
                if item.kind == "plex_delete" and item.event is not None:
                    self._process_plex_delete_event(item.server_key or "", item.event, retry_id=rid, batch_cache=batch_cache, should_stop=should_stop)
                elif item.kind == "history_source_cleanup" and item.history_src:
                    self._process_history_deleted_item(
                        _QueuedHistoryDelete(item.history_id, item.history_src, "local", item.history_hash, item.created_at),
                        retry_id=rid,
                        batch_cache=batch_cache,
                        should_stop=should_stop,
                    )

    def _plex_tail_depth(self, event: IntegrationEvent, part: IntegrationEventPart) -> int:
        default_depth = 3 if (event.item is not None and event.item.type == "episode") else 2
        part_norm = normalize_posix_path(part.path)
        part_segs = _path_parts(part_norm)
        if len(part_segs) < default_depth:
            return len(part_segs)
        lib_id = event.item.library_id if event.item is not None else None
        for srv in self._servers_provider():
            for lib in srv.libraries:
                if lib_id and lib.id != lib_id:
                    continue
                for loc in lib.locations:
                    norm_loc = normalize_posix_path(loc)
                    if norm_loc and is_relative_to(part_norm, norm_loc):
                        rel_depth = len(part_segs) - len(_path_parts(norm_loc))
                        if 0 < rel_depth < default_depth:
                            return rel_depth
        return default_depth

    def _query_successful_history_by_filename(self, filename: str) -> list[Any]:
        oper = self._transfer_history_factory()
        seen_ids: set[int] = set()
        results: list[Any] = []

        def collect(text_filter: Optional[str]) -> None:
            page_num = 1
            while True:
                records, total = oper.query(
                    TransferHistoryFilter(status=True, text=text_filter),
                    QueryPageRequest(page=page_num, count=_QUERY_PAGE_SIZE, sort=QuerySort(field=QuerySortField.ID, direction=QuerySortDirection.DESC)),
                )
                for rec in records:
                    if rec.id not in seen_ids:
                        seen_ids.add(rec.id)
                        results.append(rec)
                if not records or page_num * _QUERY_PAGE_SIZE >= total:
                    break
                page_num += 1

        nfc, nfd = unicodedata.normalize("NFC", filename), unicodedata.normalize("NFD", filename)
        collect(nfc)
        if nfd != nfc:
            collect(nfd)
        if not results and not filename.isascii():
            collect(None)
        return results

    def _match_transfer_history(self, event: IntegrationEvent, part: IntegrationEventPart) -> Any:
        part_segs = _path_parts(part.path)
        if not part_segs:
            raise PermanentBlockError("删除事件中的文件路径无效，未自动清理", location=part.path)
        if part.size is None or part.size <= 0:
            raise PermanentBlockError("删除事件缺少有效文件大小，无法核对整理记录，未自动清理", location=part.path)
        depth = self._plex_tail_depth(event, part)
        if depth <= 0 or len(part_segs) < depth:
            raise PermanentBlockError("删除事件中的路径层级不足，无法核对整理记录，未自动清理", location=part.path)
        expected_tail = _fold_parts(part_segs[-depth:])

        matched: list[Any] = []
        for rec in self._query_successful_history_by_filename(part_segs[-1]):
            if rec.status is not True or not self._is_local_storage(rec.dest_storage):
                continue
            rec_segs = _path_parts(str(rec.dest or ""))
            if len(rec_segs) < depth or _fold_parts(rec_segs[-depth:]) != expected_tail:
                continue
            dest_size = extract_fileitem_meta(rec.dest_fileitem)[0]
            if dest_size is None:
                dest_size = extract_fileitem_meta(rec.src_fileitem)[0]
            if dest_size == part.size:
                matched.append(rec)
        if not matched:
            return None

        roots = self._library_roots_provider()
        gone, still_present, unreadable = [], [], []
        for rec in matched:
            state = check_dest_disk_state(str(rec.dest or ""), rec.dest_fileitem, roots)
            (gone if state == "gone" else still_present if state == "present" else unreadable).append(rec)
        if unreadable:
            raise RetryableStepError("媒体库目录暂时不可读或磁盘可能掉线，恢复后会自动继续")
        if not gone:
            if still_present:
                raise PermanentBlockError("媒体库文件仍在磁盘上，未执行清理", location=str(still_present[0].dest or ""), size=part.size)
            return None
        if len(gone) > 1:
            raise PermanentBlockError(
                f"找到 {len(gone)} 条均已消失且大小相同的整理记录，无法确定唯一目标，未自动清理",
                location="、".join(str(r.dest or "") for r in gone),
                size=part.size,
            )
        return gone[0]

    def _lookup_deleted_primary_snapshot(self, download_hash: Optional[str], downloader: Optional[str]) -> Optional[DownloadDeletedTorrentSnapshot]:
        if not download_hash:
            return None
        with self._lock:
            snap = self._download_deleted.get(download_hash.strip().lower())
        return None if (snap is None or (downloader and snap.downloader and snap.downloader != downloader)) else snap

    @staticmethod
    def _derive_rel_path_from_snapshot(snap: DownloadDeletedTorrentSnapshot, src_path: str) -> Optional[str]:
        norm_src, top = normalize_posix_path(src_path), snap.title.strip().strip("/")
        if snap.save_path and is_relative_to(norm_src, snap.save_path):
            rel = PurePosixPath(norm_src).relative_to(PurePosixPath(snap.save_path)).as_posix()
            if rel and rel != ".":
                if snap.content_path and snap.save_path == snap.content_path and top and not rel.startswith(f"{top}/") and rel != top:
                    return f"{top}/{rel}"
                return rel
        if snap.content_path:
            if norm_src == snap.content_path:
                return top
            if is_relative_to(norm_src, snap.content_path):
                sub = PurePosixPath(norm_src).relative_to(PurePosixPath(snap.content_path)).as_posix()
                return f"{top}/{sub}" if top else sub
        return None

    def _match_rule3_moved_primary(
        self,
        torrent: TorrentSnapshot,
        inventory: DownloaderInventory,
        *,
        src_path: str,
        title: str,
        expected_size: int,
        expected_ns: Optional[int],
        expected_s: Optional[float],
        require_on_disk: bool,
    ) -> tuple[Optional[tuple[TorrentFileEntry, Optional[os.stat_result]]], Optional[AttentionItem]]:
        """规则 3 唯一实现：同下载器、同 hash、源路径以种子相对路径结尾、大小相同且种子内唯一。"""
        try:
            t_files = inventory.get_files(torrent)
        except DownloaderQueryError as exc:
            raise RetryableStepError(str(exc)) from exc
        hits = [f for f in t_files if f.wanted and f.size == expected_size and _path_ends_with_segments(src_path, f.canonical_rel_path)]
        if len(hits) > 1:
            raise PermanentBlockError(
                "主种内存在多个末尾路径与大小都相同的文件，无法确定唯一目标，未自动清理",
                location=torrent.mapped_content_path or torrent.mapped_save_path,
                size=torrent.total_size,
            )
        if not hits:
            return None, AttentionItem(
                item_id=f"unmatched:{torrent.downloader}:{torrent.hash}",
                title=f"{title} / {torrent.name}",
                reason="主种内的文件可能已改名且与整理记录对不上，未自动清理",
                location=torrent.mapped_content_path or torrent.mapped_save_path,
                size=torrent.total_size,
                retryable=False,
                created_at=self._clock(),
            )
        hf = hits[0]
        if not torrent.save_path_is_local or not hf.is_local:
            raise PermanentBlockError("换位主种文件位于 MoviePilot 无法直接访问的路径，未自动清理", location=hf.mapped_path or torrent.mapped_save_path, size=hf.size)
        if dir_readable_dev(torrent.mapped_save_path) is None:
            raise RetryableStepError("换位主种的下载目录不可读或磁盘可能掉线，恢复后会自动继续")
        try:
            hst: Optional[os.stat_result] = os.lstat(hf.mapped_path)
        except (FileNotFoundError, NotADirectoryError) as exc:
            if require_on_disk:
                raise RetryableStepError("换位主种对应的本地文件暂不可见，恢复后会自动继续") from exc
            hst = None
        except OSError as exc:
            raise RetryableStepError(f"无法读取换位主种文件（{exc}），恢复后会自动继续") from exc
        if hst is not None:
            _verify_source_stat(hf.mapped_path, hst, expected_size=expected_size, expected_ns=expected_ns, expected_s=expected_s)
        return (hf, hst), None

    def _collect_companion_history_snapshots(
        self,
        companions: Sequence[ManifestFileEntry],
        *,
        exclude_ids: set[int],
    ) -> list[ManifestHistorySnapshot]:
        """查找随本次附带文件一同删除、源路径完全一致的成功本地整理记录，写入清单以便删前复核。"""
        if not companions:
            return []
        h_oper = self._transfer_history_factory()
        seen_ids = set(exclude_ids)
        snapshots: list[ManifestHistorySnapshot] = []
        for comp in companions:
            if comp.storage != "local" or not comp.path:
                continue
            rows = h_oper.list_success_by_src(comp.path, storage=None, recursive=False)
            for row in rows:
                rid = int(row.id)
                if rid in seen_ids or row.status is not True:
                    continue
                if not self._is_local_storage(row.src_storage):
                    continue
                if normalize_posix_path(str(row.src or "")) != comp.path:
                    continue
                seen_ids.add(rid)
                snapshots.append(build_history_snapshot(row))
        return snapshots

    def _plan_plex_delete_manifest(
        self, *, server_key: str, event: IntegrationEvent, part: IntegrationEventPart, record: Any, batch_cache: _BatchInventoryCache
    ) -> tuple[CleanupManifest, list[AttentionItem]]:
        title = _event_display_title(event, part)
        src_path = normalize_posix_path(str(record.src or ""))
        src_storage = str(record.src_storage or "local").strip() or "local"
        mode = str(record.mode or "").strip().lower()
        rec_dl = str(record.downloader or "").strip() or None
        rec_hash = str(record.download_hash or "").strip().lower() or None

        if not self._is_local_storage(src_storage):
            raise PermanentBlockError("源文件位于网盘存储，未自动删除，整理记录已保留以防重复整理", location=src_path or None, size=part.size)
        exp_sz, exp_ns, exp_s, _ = extract_fileitem_meta(record.src_fileitem)
        if mode != "move" and (exp_sz is None or (exp_ns is None and exp_s is None)):
            raise PermanentBlockError("整理记录缺少源文件的大小或修改时间，无法核验是否同一文件，未自动清理", location=src_path or None, size=part.size)

        inventory = batch_cache.get(required_downloader=rec_dl)
        primary_path: Optional[str] = None
        primary_stat: Optional[os.stat_result] = None
        matched_torrents: dict[tuple[str, str], TorrentSnapshot] = {}
        matched_files: dict[tuple[str, str], TorrentFileEntry] = {}
        matched_file_ids: dict[tuple[str, str], set[int]] = {}
        files_to_delete: dict[str, ManifestFileEntry] = {}
        notices: list[AttentionItem] = []

        def record_unwanted(tkey: tuple[str, str], entry: TorrentFileEntry) -> None:
            if entry.file_id is not None:
                matched_file_ids.setdefault(tkey, set()).add(entry.file_id)

        def add_src(path: str, st: os.stat_result, *, save_path: Optional[str], save_dev: Optional[int]) -> None:
            np = normalize_posix_path(path)
            if np in files_to_delete:
                if files_to_delete[np].save_path is None and save_path:
                    files_to_delete[np] = files_to_delete[np].model_copy(update={"save_path": save_path, "save_path_dev": save_dev})
                return
            eff_save = save_path or PurePosixPath(np).parent.as_posix()
            files_to_delete[np] = ManifestFileEntry(
                path=np,
                storage="local",
                role="source",
                size=st.st_size,
                file_id=f"{st.st_dev}:{st.st_ino}",
                mtime_ns=st.st_mtime_ns,
                save_path=eff_save,
                save_path_dev=save_dev if save_dev is not None else dir_readable_dev(eff_save),
                done=False,
            )

        # 1. 核对本地源文件（缺失时经单一规则 3 找回换位主种）
        if src_path:
            try:
                src_st: Optional[os.stat_result] = os.lstat(src_path)
            except (FileNotFoundError, NotADirectoryError):
                src_st = None
            except OSError as exc:
                raise RetryableStepError(f"无法读取本地源文件（{exc}），恢复后会自动继续") from exc

            if src_st is not None:
                if dir_readable_dev(PurePosixPath(src_path).parent.as_posix()) is None:
                    raise RetryableStepError("源文件所在下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                _verify_source_stat(src_path, src_st, expected_size=exp_sz, expected_ns=exp_ns, expected_s=exp_s)
                primary_path, primary_stat = src_path, src_st
                add_src(src_path, src_st, save_path=None, save_dev=None)
            else:
                if rec_dl and rec_hash and exp_sz is not None and (cand := inventory.find_torrent(rec_dl, rec_hash)) is not None:
                    r3_res, r3_notice = self._match_rule3_moved_primary(
                        cand, inventory, src_path=src_path, title=title, expected_size=exp_sz, expected_ns=exp_ns, expected_s=exp_s, require_on_disk=True
                    )
                    if r3_notice is not None:
                        notices.append(r3_notice)
                    elif r3_res is not None:
                        mf, mst = r3_res
                        assert mst is not None
                        primary_path, primary_stat = mf.mapped_path, mst
                        tkey_r3 = (cand.downloader, cand.hash)
                        matched_torrents[tkey_r3], matched_files[tkey_r3] = cand, mf
                        record_unwanted(tkey_r3, mf)
                        add_src(mf.mapped_path, mst, save_path=cand.mapped_save_path, save_dev=dir_readable_dev(cand.mapped_save_path))
                if primary_path is None:
                    parent = PurePosixPath(src_path).parent.as_posix()
                    parent_ok = dir_readable_dev(parent) is not None
                    if mode == "move":
                        gp = PurePosixPath(parent).parent.as_posix()
                        if not parent_ok and (gp == "/" or dir_readable_dev(gp) is None):
                            raise RetryableStepError("下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                    else:
                        if not parent_ok:
                            raise RetryableStepError("源文件所在下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                        raise PermanentBlockError("未找到整理记录对应的本地源文件，无法核验大小与修改时间，未自动清理", location=src_path, size=exp_sz)

        # 2. 规则 1（路径索引命中）、规则 2（仅 st_nlink >= 2 时查硬链接）、规则 3（同 dl/hash 换位主种）
        candidates: list[TorrentSnapshot] = (
            inventory.all_torrents()
            if (primary_stat is not None and primary_stat.st_nlink >= 2)
            else inventory.candidates_for_paths([p for p in (src_path, primary_path) if p])
        )
        if rec_dl and rec_hash and (primary_t := inventory.find_torrent(rec_dl, rec_hash)) is not None:
            if not any(t.downloader == primary_t.downloader and t.hash == primary_t.hash for t in candidates):
                candidates.append(primary_t)

        for torrent in candidates:
            tkey = (torrent.downloader, torrent.hash)
            if tkey in matched_torrents:
                continue
            try:
                t_files = inventory.get_files(torrent)
            except DownloaderQueryError as exc:
                raise RetryableStepError(str(exc)) from exc

            r1_hits = [f for f in t_files if f.wanted and f.is_local and f.mapped_path in {src_path, primary_path}]
            if r1_hits:
                matched_torrents[tkey], matched_files[tkey] = torrent, r1_hits[0]
                for hf in r1_hits:
                    record_unwanted(tkey, hf)
                if primary_path and primary_stat is not None and any(hf.mapped_path == primary_path for hf in r1_hits):
                    add_src(primary_path, primary_stat, save_path=torrent.mapped_save_path, save_dev=dir_readable_dev(torrent.mapped_save_path))
                continue

            if primary_stat is not None and primary_stat.st_nlink >= 2:
                r2_hits: list[tuple[TorrentFileEntry, os.stat_result]] = []
                for f in t_files:
                    if not f.wanted or not f.is_local or not f.mapped_path:
                        continue
                    try:
                        fst = os.lstat(f.mapped_path)
                    except OSError:
                        continue
                    if not stat.S_ISLNK(fst.st_mode) and stat.S_ISREG(fst.st_mode) and (fst.st_dev, fst.st_ino) == (primary_stat.st_dev, primary_stat.st_ino):
                        r2_hits.append((f, fst))
                if r2_hits:
                    matched_torrents[tkey], matched_files[tkey] = torrent, r2_hits[0][0]
                    save_dev = dir_readable_dev(torrent.mapped_save_path)
                    for hf, hst in r2_hits:
                        record_unwanted(tkey, hf)
                        add_src(hf.mapped_path, hst, save_path=torrent.mapped_save_path, save_dev=save_dev)
                    continue

            if rec_dl and rec_hash and exp_sz is not None and torrent.downloader == rec_dl and torrent.hash == rec_hash:
                r3_res, r3_notice = self._match_rule3_moved_primary(
                    torrent, inventory, src_path=src_path, title=title, expected_size=exp_sz, expected_ns=exp_ns, expected_s=exp_s, require_on_disk=False
                )
                if r3_notice is not None:
                    notices.append(r3_notice)
                elif r3_res is not None:
                    hf, hst = r3_res
                    matched_torrents[tkey], matched_files[tkey] = torrent, hf
                    record_unwanted(tkey, hf)
                    if hst is not None:
                        add_src(hf.mapped_path, hst, save_path=torrent.mapped_save_path, save_dev=dir_readable_dev(torrent.mapped_save_path))

        # 3. 规则 4：按总字节数索引 O(1) 定位主种锚点对应的另存辅种（含 DownloadDeleted 快照）
        anchor: Optional[_PrimaryAnchor] = None
        if rec_hash:
            for tkey, torrent in matched_torrents.items():
                if torrent.hash == rec_hash and (not rec_dl or torrent.downloader == rec_dl):
                    mf = matched_files[tkey]
                    anchor = _PrimaryAnchor(torrent.name, torrent.total_size, mf.canonical_rel_path, mf.size)
                    break
            if anchor is None and exp_sz is not None and (snap := self._lookup_deleted_primary_snapshot(rec_hash, rec_dl)) is not None:
                if rel := self._derive_rel_path_from_snapshot(snap, src_path):
                    anchor = _PrimaryAnchor(snap.title, snap.total_size, rel, exp_sz)
        elif matched_torrents:
            fk = next(iter(matched_torrents))
            ft, ff = matched_torrents[fk], matched_files[fk]
            anchor = _PrimaryAnchor(ft.name, ft.total_size, ff.canonical_rel_path, ff.size)

        if anchor is not None and anchor.name and anchor.total_size > 0 and anchor.rel_path:
            for torrent in inventory.by_total_size(anchor.total_size):
                tkey = (torrent.downloader, torrent.hash)
                if tkey in matched_torrents:
                    continue
                try:
                    t_files = inventory.get_files(torrent)
                except DownloaderQueryError as exc:
                    raise RetryableStepError(str(exc)) from exc
                if torrent.name != anchor.name:
                    if any(f.wanted and f.size == anchor.file_size for f in t_files):
                        notices.append(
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
                r4 = [f for f in t_files if f.wanted and f.canonical_rel_path == anchor.rel_path and f.size == anchor.file_size]
                if len(r4) == 1:
                    hf = r4[0]
                    if not torrent.save_path_is_local or not hf.is_local:
                        raise PermanentBlockError("关联辅种文件位于 MoviePilot 无法直接访问的路径，未自动清理", location=hf.mapped_path or torrent.mapped_save_path, size=hf.size)
                    save_dev = dir_readable_dev(torrent.mapped_save_path)
                    if save_dev is None:
                        raise RetryableStepError(f"下载器「{torrent.downloader}」的下载目录不可读或磁盘可能掉线，恢复后会自动继续")
                    try:
                        hst = os.lstat(hf.mapped_path)
                    except (FileNotFoundError, NotADirectoryError):
                        hst = None
                    except OSError as exc:
                        raise RetryableStepError(f"无法读取关联辅种文件（{exc}），恢复后会自动继续") from exc
                    if hst is not None:
                        if stat.S_ISLNK(hst.st_mode):
                            raise PermanentBlockError("关联辅种文件是软链接，未自动清理，请人工确认", location=hf.mapped_path, size=hf.size)
                        if not stat.S_ISREG(hst.st_mode) or hst.st_size != anchor.file_size:
                            raise PermanentBlockError("关联辅种文件大小与种子清单不一致，未自动清理", location=hf.mapped_path, size=hst.st_size)
                        add_src(hf.mapped_path, hst, save_path=torrent.mapped_save_path, save_dev=save_dev)
                    matched_torrents[tkey], matched_files[tkey] = torrent, hf
                    record_unwanted(tkey, hf)
                elif len(r4) > 1:
                    notices.append(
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

        # 4. 单一守卫核对全部关联种子 + 收集清空视频后的非软链接附带文件
        ordered = [matched_torrents[k] for k in sorted(matched_torrents)]
        manifest_torrents: list[ManifestTorrentEntry] = []
        protected = self._executor.protected_tags_folded
        for torrent in ordered:
            try:
                t_files = inventory.get_files(torrent)
            except DownloaderQueryError as exc:
                raise RetryableStepError(str(exc)) from exc
            save_dev = check_torrent_guard(torrent, protected_tags_folded=protected, hourly_retry_seconds=self._hourly_retry_seconds, live_files=t_files)
            manifest_torrents.append(
                ManifestTorrentEntry(
                    downloader=torrent.downloader,
                    downloader_type=torrent.downloader_type,
                    hash=torrent.hash,
                    name=torrent.name,
                    total_size=torrent.total_size,
                    save_path=torrent.mapped_save_path,
                    cleanup_stop_dir=torrent_rmdir_stop_dir(torrent),
                    save_path_dev=save_dev,
                    unwanted_file_ids=sorted(matched_file_ids.get((torrent.downloader, torrent.hash), ())),
                    done=False,
                )
            )

        companions, comp_notices = collect_companion_files(
            eligible_torrents=ordered,
            blocked_staying_torrents=(),
            inventory=inventory,
            planned_video_paths=set(files_to_delete),
            video_exts=host_video_extensions(),
            is_movie_item=bool(event.item is not None and event.item.type == "movie"),
            now=self._clock(),
        )
        notices.extend(comp_notices)
        for comp in companions:
            files_to_delete.setdefault(comp.path, comp)
        companion_histories = self._collect_companion_history_snapshots(companions, exclude_ids={int(record.id)})

        manifest = CleanupManifest(
            manifest_id=f"plex:{event.event_id}:{record.id}",
            kind="plex_delete",
            event_id=event.event_id,
            server_key=server_key,
            title=title,
            created_at=self._clock(),
            files=sorted(files_to_delete.values(), key=lambda f: f.path),
            torrents=manifest_torrents,
            history=build_history_snapshot(record, fallback_dest_size=part.size),
            companion_histories=companion_histories,
        )
        return manifest, notices

    def _process_plex_delete_event(
        self, server_key: str, event: IntegrationEvent, *, retry_id: Optional[str], batch_cache: _BatchInventoryCache, should_stop: Callable[[], bool]
    ) -> None:
        local_parts = [p for p in event.deleted_parts if str(p.kind or "").strip().lower() == "local" and p.path and not p.path.lower().endswith(".strm")]
        if not local_parts:
            self._clear_retry(retry_id)
            return
        for idx, part in enumerate(local_parts):
            if should_stop():
                raise PollInterruptedError("联动清理收到停机信号")
            part_rid = retry_id or f"plex:{event.event_id}:{idx}"
            title = _event_display_title(event, part)
            try:
                record = self._match_transfer_history(event, part)
                if record is None:
                    self._clear_retry(part_rid)
                    continue
                manifest, notices = self._plan_plex_delete_manifest(
                    server_key=server_key, event=event, part=part, record=record, batch_cache=batch_cache
                )
            except RetryableStepError as exc:
                self._schedule_retry(
                    retry_id=part_rid,
                    kind="plex_delete",
                    title=title,
                    reason=str(exc),
                    retry_delay_seconds=exc.retry_delay_seconds,
                    server_key=server_key,
                    event=event,
                    location=exc.location or part.path,
                    size=exc.size if exc.size is not None else part.size,
                )
                continue
            except PermanentBlockError as exc:
                self._clear_retry(part_rid)
                self._executor.add_attention(
                    item_id=f"block:{part_rid}",
                    title=title,
                    reason=str(exc),
                    location=exc.location or part.path,
                    size=exc.size if exc.size is not None else part.size,
                    retryable=False,
                )
                continue

            self._clear_retry(part_rid)
            for n in notices:
                self._executor.add_attention(item_id=n.item_id, title=n.title, reason=n.reason, location=n.location, size=n.size, retryable=n.retryable)
            self._executor.persist_new_manifest(manifest)
            self._executor.execute_manifest(manifest, is_resume=False, batch_inventory=batch_cache.current, should_stop=should_stop)

    def _process_history_deleted_item(
        self, queued: _QueuedHistoryDelete, *, retry_id: Optional[str], batch_cache: _BatchInventoryCache, should_stop: Callable[[], bool]
    ) -> None:
        if should_stop():
            return
        if not self._is_local_storage(queued.src_storage):
            self._clear_retry(retry_id)
            return
        src_path = normalize_posix_path(queued.src)
        if not src_path:
            self._clear_retry(retry_id)
            return
        item_rid = retry_id or f"hist:{queued.history_id or 0}:{src_path}"
        title = PurePosixPath(src_path).name or src_path

        def defer_hist(exc: RetryableStepError) -> None:
            self._schedule_retry(
                retry_id=item_rid,
                kind="history_source_cleanup",
                title=title,
                reason=str(exc),
                retry_delay_seconds=exc.retry_delay_seconds,
                history_src=src_path,
                history_id=queued.history_id,
                history_hash=queued.download_hash,
                location=exc.location or src_path,
                size=exc.size,
            )

        try:
            inventory = batch_cache.get()
        except RetryableStepError as exc:
            defer_hist(exc)
            return

        matched: list[tuple[TorrentSnapshot, list[int]]] = []
        for torrent in inventory.candidates_for_paths([src_path]):
            try:
                t_files = inventory.get_files(torrent)
            except DownloaderQueryError as exc:
                defer_hist(RetryableStepError(str(exc)))
                return
            hits = [f for f in t_files if f.is_local and f.mapped_path == src_path]
            if hits:
                matched.append((torrent, sorted({f.file_id for f in hits if f.wanted and f.file_id is not None})))
        if not matched:
            self._clear_retry(item_rid)
            return

        eligible: list[TorrentSnapshot] = []
        manifest_torrents: list[ManifestTorrentEntry] = []
        blocked_staying: list[TorrentSnapshot] = []
        retry_defer: Optional[RetryableStepError] = None
        protected = self._executor.protected_tags_folded

        for torrent, unwanted_ids in matched:
            try:
                t_files = inventory.get_files(torrent)
                save_dev = check_torrent_guard(torrent, protected_tags_folded=protected, hourly_retry_seconds=self._hourly_retry_seconds, live_files=t_files)
            except RetryableStepError as exc:
                blocked_staying.append(torrent)
                if retry_defer is None or (exc.retry_delay_seconds is None and retry_defer.retry_delay_seconds is not None):
                    retry_defer = exc
                continue
            except PermanentBlockError as exc:
                blocked_staying.append(torrent)
                self._executor.add_attention(
                    item_id=f"hist-block:{torrent.downloader}:{torrent.hash}",
                    title=torrent.name or title,
                    reason=str(exc),
                    location=exc.location,
                    size=exc.size,
                    retryable=False,
                )
                continue
            eligible.append(torrent)
            manifest_torrents.append(
                ManifestTorrentEntry(
                    downloader=torrent.downloader,
                    downloader_type=torrent.downloader_type,
                    hash=torrent.hash,
                    name=torrent.name,
                    total_size=torrent.total_size,
                    save_path=torrent.mapped_save_path,
                    cleanup_stop_dir=torrent_rmdir_stop_dir(torrent),
                    save_path_dev=save_dev,
                    unwanted_file_ids=unwanted_ids,
                    done=False,
                )
            )

        if retry_defer is not None:
            defer_hist(retry_defer)
        else:
            self._clear_retry(item_rid)
        if not eligible:
            return

        try:
            companions, notices = collect_companion_files(
                eligible_torrents=eligible,
                blocked_staying_torrents=blocked_staying,
                inventory=inventory,
                planned_video_paths=set(),
                video_exts=host_video_extensions(),
                is_movie_item=False,
                now=self._clock(),
            )
        except RetryableStepError as exc:
            defer_hist(exc)
            return
        for n in notices:
            self._executor.add_attention(item_id=n.item_id, title=n.title, reason=n.reason, location=n.location, size=n.size, retryable=n.retryable)

        companion_histories = self._collect_companion_history_snapshots(
            companions,
            exclude_ids={int(queued.history_id)} if queued.history_id is not None else set(),
        )
        manifest = CleanupManifest(
            manifest_id=f"hist:{queued.history_id or 0}:{int(self._clock() * 1000)}:{len(manifest_torrents)}",
            kind="history_source_cleanup",
            title=title,
            created_at=self._clock(),
            files=companions,
            torrents=manifest_torrents,
            history=None,
            companion_histories=companion_histories,
        )
        self._executor.persist_new_manifest(manifest)
        self._executor.execute_manifest(manifest, is_resume=False, batch_inventory=batch_cache.current, should_stop=should_stop)

"""
Cirvel 联动清理规划与调度模块。

按一个文件一张任务接收 Plex 删除事件与历史页删源事件，复用宿主分页查询与路径换算，
实现四种认种规则、正片识别与同目录共享跳过；持久化与五步执行委托给 CleanupExecutor。
"""

from __future__ import annotations

import os
import stat
import threading
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any, Optional

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.schemas.query import MAX_QUERY_PAGE_SIZE, QueryPageRequest, QuerySort, QuerySortDirection, QuerySortField, TransferHistoryFilter
from app.sdk.logging import logger
from app.sdk.queries import get_transfer_history, list_transfer_history
from app.sdk.services import StorageHelper

from .cleanup_executor import (
    DEFAULT_PROTECTED_TAGS,
    HOURLY_RETRY_SECONDS,
    CleanupExecutor,
    PermanentBlockError,
    RetryableStepError,
    TaskInvalidatedError,
    build_history_snapshot,
    check_path_gone,
    check_torrent_guard,
    coerce_int,
    extract_fileitem_size_and_dev,
    fold_parts,
    format_size,
    history_matches,
    host_video_extensions,
    is_relative_to,
    is_video_path,
    parse_protected_tags,
    path_parts,
)
from .client import normalize_posix_path
from .downloader_bridge import DownloaderBridge, DownloaderInventory, DownloaderQueryError, TorrentFileEntry, TorrentSnapshot, torrent_rmdir_stop_dir
from .schemas import (
    AttentionItem,
    CleanupTask,
    DownloadDeletedTorrentSnapshot,
    IntegrationEvent,
    IntegrationEventPart,
    LinkedCleanupStatus,
    PlexServerStatus,
    RecentCleanupActivity,
    TaskFileItem,
    TaskHistoryItem,
    TaskTorrentItem,
)

__all__ = ["DEFAULT_PROTECTED_TAGS", "HOURLY_RETRY_SECONDS", "LinkedCleanupManager", "format_size", "parse_protected_tags"]

_MAX_DD_SNAPSHOTS = 500
_SORT_DESC = QuerySort(field=QuerySortField.ID, direction=QuerySortDirection.DESC)


def _ends_with_segments(full_path: str, rel_path: str) -> bool:
    fp = path_parts(full_path)
    rp = tuple(s for s in PurePosixPath(rel_path.replace("\\", "/").lstrip("/")).parts if s and s != "/")
    return bool(fp and rp and len(fp) >= len(rp) and fp[-len(rp) :] == rp)


def _default_is_local_storage(storage: Optional[str]) -> bool:
    if not (cleaned := str(storage or "").strip()) or cleaned == "local":
        return True
    try:
        return StorageHelper().get_storage_type(cleaned) == "local"
    except Exception:  # noqa: BLE001
        return False


def _event_title(ev: IntegrationEvent, part: IntegrationEventPart) -> str:
    if (item := ev.item) is not None:
        if item.type == "episode" and (show := item.show_title or item.title or ""):
            se = f" S{item.season:02d}E{item.episode:02d}" if item.season is not None and item.episode is not None else (f" S{item.season:02d}" if item.season is not None else "")
            return f"{show}{se}".strip()
        if item.title:
            return f"{item.title} ({item.year})" if item.year else item.title
    return PurePosixPath(normalize_posix_path(part.path)).name or part.path or ev.event_id


def _verify_source_size(path: str, st: os.stat_result, expected_size: Optional[int]) -> None:
    if not stat.S_ISREG(st.st_mode):
        raise PermanentBlockError("源文件不是普通文件，未自动清理，请手动核对", location=path, size=expected_size)
    if expected_size is None or st.st_size != expected_size:
        raise PermanentBlockError("源文件大小与整理记录不一致，可能是重新下载的文件，未自动清理，请手动核对", location=path, size=st.st_size)


def _safe_files(inventory: DownloaderInventory, t: TorrentSnapshot, *, required_dl: Optional[str] = None) -> Optional[list[TorrentFileEntry]]:
    try:
        return inventory.get_files(t)
    except DownloaderQueryError as exc:
        if required_dl and t.downloader == required_dl:
            raise RetryableStepError(str(exc)) from exc
        return None


class LinkedCleanupManager:
    """管理联动清理的事件接收、认种规划、历史页删源收尾与状态聚合。"""

    def __init__(
        self,
        *,
        downloader_bridge: Optional[DownloaderBridge] = None,
        list_history_fn: Callable[..., Any] = list_transfer_history,
        get_history_fn: Callable[[int], Any] = get_transfer_history,
        transfer_history_factory: Callable[[], TransferHistoryOper] = TransferHistoryOper,
        download_history_factory: Callable[[], DownloadHistoryOper] = DownloadHistoryOper,
        is_local_storage: Callable[[Optional[str]], bool] = _default_is_local_storage,
        servers_provider: Callable[[], Sequence[PlexServerStatus]] = lambda: (),
        save_tasks: Callable[[list[dict[str, Any]]], None] = lambda _: None,
        save_processed_events: Callable[[list[str]], None] = lambda _: None,
        save_download_deleted: Callable[[dict[str, dict[str, Any]]], None] = lambda _: None,
        save_state_log: Callable[[dict[str, Any]], None] = lambda _: None,
        wake_worker: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.time,
        hourly_retry_seconds: float = HOURLY_RETRY_SECONDS,
    ) -> None:
        self._downloaders = downloader_bridge or DownloaderBridge()
        self._list_history_fn, self._get_history_fn = list_history_fn, get_history_fn
        self._is_local_storage, self._servers_provider = is_local_storage, servers_provider
        self._save_download_deleted, self._wake_worker, self._clock = save_download_deleted, wake_worker, clock
        self._hourly = max(1.0, float(hourly_retry_seconds))
        self._executor = CleanupExecutor(
            downloader_bridge=self._downloaders, get_history_fn=get_history_fn,
            transfer_history_factory=transfer_history_factory, download_history_factory=download_history_factory,
            save_tasks=save_tasks, save_processed_events=save_processed_events, save_state_log=save_state_log,
            clock=clock, hourly_retry_seconds=self._hourly,
        )
        self._lock, self._exec_lock = threading.RLock(), threading.Lock()
        self._enabled, self._dd_dirty = False, False
        self._download_deleted: dict[str, DownloadDeletedTorrentSnapshot] = {}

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

    def load_persisted(self, *, raw_tasks: Any = None, raw_processed_events: Any = None, raw_download_deleted: Any = None, raw_state_log: Any = None) -> None:
        self._executor.load_persisted(raw_tasks=raw_tasks, raw_processed_events=raw_processed_events, raw_state_log=raw_state_log)
        dd: dict[str, DownloadDeletedTorrentSnapshot] = {}
        for k, v in (raw_download_deleted.items() if isinstance(raw_download_deleted, dict) else ()):
            if isinstance(k, str) and isinstance(v, dict):
                try:
                    snap = DownloadDeletedTorrentSnapshot.model_validate(v)
                    dd[snap.hash.lower()] = snap
                except Exception:  # noqa: BLE001
                    continue
        with self._lock:
            self._download_deleted, self._dd_dirty = dd, False

    def get_status(self) -> LinkedCleanupStatus:
        tasks, attention, recent = self._executor.snapshot_state()
        return LinkedCleanupStatus(enabled=self.enabled, protected_tags=self._executor.protected_tags, tasks=tasks, attention_items=attention, recent_activities=recent)

    def has_pending_work(self) -> bool:
        with self._lock:
            return self._dd_dirty or self._executor.has_tasks()

    def next_retry_wait_seconds(self) -> Optional[float]:
        with self._lock:
            if self._dd_dirty:
                return 0.0
        return self._executor.next_wait_seconds()

    def record_download_deleted(self, event_data: Any) -> None:
        if not isinstance(event_data, Mapping):
            event_data = dump() if callable(dump := getattr(event_data, "model_dump", None)) else {}
        if not isinstance(torrents := event_data.get("torrents"), list):
            return
        raw_hash, now = str(event_data.get("hash") or "").strip().lower(), self._clock()
        snaps = [
            DownloadDeletedTorrentSnapshot(
                hash=h, downloader=str(e.get("downloader") or "").strip() or None, title=t, total_size=sz,
                save_path=normalize_posix_path(str(e.get("save_path") or "")) or None,
                content_path=normalize_posix_path(str(e.get("content_path") or e.get("path") or "")) or None, recorded_at=now,
            )
            for e in torrents
            if isinstance(e, Mapping) and (h := str(e.get("hash") or raw_hash).strip().lower())
            and (t := str(e.get("title") or "").strip()) and (sz := coerce_int(e.get("size")) or 0) > 0
        ]
        if not snaps:
            return
        with self._lock:
            for s in snaps:
                self._download_deleted[s.hash] = s
            if len(self._download_deleted) > _MAX_DD_SNAPSHOTS:
                for stale in sorted(self._download_deleted.values(), key=lambda x: x.recorded_at)[: len(self._download_deleted) - _MAX_DD_SNAPSHOTS]:
                    self._download_deleted.pop(stale.hash, None)
            self._dd_dirty = True
        self._wake_worker()

    def _flush_dd(self) -> None:
        with self._lock:
            if not self._dd_dirty:
                return
            payload, self._dd_dirty = {k: v.model_dump(mode="json") for k, v in self._download_deleted.items()}, False
        try:
            self._save_download_deleted(payload)
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._dd_dirty = True
            logger.warning(f"Cirvel 保存下载任务删除快照失败：{exc}")

    def enqueue_history_deleted(self, event_data: Any) -> bool:
        """历史页删源成功后立即建任务并持久化。"""
        if not self.enabled:
            return False
        if not isinstance(event_data, Mapping):
            event_data = dump() if callable(dump := getattr(event_data, "model_dump", None)) else {}
        if str(event_data.get("source_status") or "").strip().lower() != "deleted":
            return False
        src = normalize_posix_path(str(event_data.get("src") or ""))
        if not src or not self._is_local_storage(str(event_data.get("src_storage") or "").strip() or None):
            return False
        now, hid = self._clock(), coerce_int(event_data.get("history_id"))
        self._executor.accept_tasks([CleanupTask(
            task_id=f"hist:{hid or 0}:{int(now * 1000)}:{src}", kind="history_source_cleanup", phase="waiting",
            title=PurePosixPath(src).name or src, created_at=now, history_src=src,
            history_src_dev=extract_fileitem_size_and_dev(event_data.get("src_fileitem"))[1], history_id=hid,
        )])
        self._wake_worker()
        return True

    def _new_batch_loader(self) -> tuple[Callable[[], DownloaderInventory], Callable[[], Optional[DownloaderInventory]]]:
        box: list[Optional[DownloaderInventory]] = [None]
        err: list[Optional[Exception]] = [None]

        def load() -> DownloaderInventory:
            if err[0] is not None:
                raise err[0]
            if box[0] is None:
                try:
                    box[0] = self._downloaders.inspect_all()
                except DownloaderQueryError as exc:
                    err[0] = RetryableStepError(str(exc))
                    raise err[0] from exc
            return box[0]

        return load, lambda: box[0]

    def accept_events(self, server_key: str, events: Sequence[IntegrationEvent]) -> int:
        """收下一批删除事件，为每个本地文件建任务并全部落盘后才返回，不依赖具体取事件方式。"""
        if not self.enabled or not events:
            return 0
        new_tasks: list[CleanupTask] = []
        skip_keys: list[str] = []
        seen_keys: set[str] = set()
        now = self._clock()
        for ev in events:
            event_key = f"{server_key}:{ev.event_id}"
            if event_key in seen_keys or self._executor.is_event_known(event_key):
                continue
            seen_keys.add(event_key)
            if ev.type != "media.deleted":
                skip_keys.append(event_key)
                continue
            local_parts = [p for p in ev.deleted_parts if str(p.kind or "").strip().lower() == "local" and p.path and not p.path.lower().endswith(".strm")]
            if not local_parts:
                skip_keys.append(event_key)
                continue
            for idx, p in enumerate(local_parts):
                new_tasks.append(CleanupTask(
                    task_id=f"plex:{event_key}:{idx}", kind="plex_delete", phase="waiting", title=_event_title(ev, p),
                    created_at=now, event_key=event_key, server_key=server_key, part_path=p.path, part_size=p.size,
                    item_type=ev.item.type if ev.item is not None else None, library_id=ev.item.library_id if ev.item is not None else None,
                ))
        if new_tasks:
            self._executor.accept_tasks(new_tasks)
        for key in skip_keys:
            self._executor.mark_event_processed(key)
        if new_tasks:
            self._wake_worker()
        return len(new_tasks)

    def handle_events(self, server_key: str, events: list[IntegrationEvent], *, should_stop: Callable[[], bool] = lambda: False, after_task: Callable[[], None] = lambda: None) -> None:
        """收下整批事件并立即推进待办（供同步调用与单测使用）。"""
        if not self.enabled:
            return
        self.accept_events(server_key, events)
        self.process_pending(should_stop=should_stop, after_task=after_task)

    def process_pending(self, *, should_stop: Callable[[], bool] = lambda: False, after_task: Callable[[], None] = lambda: None) -> None:
        with self._exec_lock:
            self._flush_dd()
            if not self.enabled or should_stop():
                return
            get_inv, peek_inv = self._new_batch_loader()
            for tid in self._executor.due_task_ids():
                if should_stop() or not self.enabled:
                    return
                self._run_task(tid, get_inv=get_inv, peek_inv=peek_inv, should_stop=should_stop)
                after_task()

    def _run_task(self, task_id: str, *, get_inv: Callable[[], DownloaderInventory], peek_inv: Callable[[], Optional[DownloaderInventory]], should_stop: Callable[[], bool]) -> None:
        task = self._executor.get_task(task_id)
        if task is None or should_stop() or not self.enabled:
            return
        if task.phase == "executing":
            self._executor.execute_task(task, batch_inventory=peek_inv(), should_stop=should_stop)
            return
        try:
            (self._advance_plex_task if task.kind == "plex_delete" else self._advance_history_task)(task, get_inv=get_inv, should_stop=should_stop)
        except RetryableStepError as exc:
            self._executor.defer_task(task, str(exc), retry_delay_seconds=exc.retry_delay_seconds, location=exc.location, size=exc.size)
        except (PermanentBlockError, TaskInvalidatedError) as exc:
            self._executor.finish_task(task, notice=AttentionItem(
                item_id=f"block:{task.task_id}", title=task.title, reason=str(exc),
                location=exc.location or task.part_path or task.history_src, size=exc.size if exc.size is not None else task.part_size, retryable=False, created_at=self._clock(),
            ))
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 处理联动清理任务「{task.task_id}」出错：{exc}")
            self._executor.defer_task(task, "处理联动清理任务时读取数据失败，稍后会自动重试，请检查 MoviePilot 状态")

    def _query_history(self, flt: TransferHistoryFilter) -> list[Any]:
        seen, out, page_num = set(), [], 1
        while True:
            page = self._list_history_fn(flt, QueryPageRequest(page=page_num, count=MAX_QUERY_PAGE_SIZE, sort=_SORT_DESC))
            for r in page.items:
                if r.id not in seen:
                    seen.add(r.id)
                    out.append(r)
            if not page.items or page_num * MAX_QUERY_PAGE_SIZE >= page.total:
                break
            page_num += 1
        return out

    def _plex_tail_depth(self, server_key: Optional[str], item_type: Optional[str], library_id: Optional[str], part_path: str) -> int:
        if item_type != "episode" or len(segs := path_parts(norm := normalize_posix_path(part_path))) < 3:
            return 2
        for srv in self._servers_provider():
            if server_key and not ((server_key.startswith("id:") and srv.server_id == server_key[3:]) or (server_key.startswith("name:") and srv.name == server_key[5:])):
                continue
            for lib in srv.libraries:
                if (not library_id or lib.id == library_id) and any((nl := normalize_posix_path(loc)) and is_relative_to(norm, nl) and len(segs) - len(path_parts(nl)) == 2 for loc in lib.locations):
                    return 2
        return 3

    def _resolve_or_verify_history(self, task: CleanupTask) -> TaskHistoryItem:
        if (bound := task.bound_history) is not None:
            current = self._get_history_fn(bound.history_id)
            if current is None or not history_matches(current, bound):
                raise TaskInvalidatedError("等待期间整理记录已变化（可能已重新下载并整理），已取消本次清理，无需处理")
            if (state := check_path_gone(bound.dest, expected_dev=bound.dest_dev)) == "present":
                raise TaskInvalidatedError("媒体库里的这个文件已重新出现，已取消本次清理，无需处理")
            if state == "unreadable":
                raise RetryableStepError("媒体库目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", location=bound.dest)
            return bound

        part_segs = path_parts(task.part_path or "")
        if len(part_segs) < 2 or task.part_size is None or task.part_size <= 0:
            raise PermanentBlockError("删除事件缺少有效路径或大小，无法匹配整理记录，未自动清理，请手动核对", location=task.part_path)
        depth = max(2, self._plex_tail_depth(task.server_key, task.item_type, task.library_id, task.part_path or ""))
        if len(part_segs) < depth:
            raise PermanentBlockError("删除事件里的文件路径层级不足，无法匹配整理记录，未自动清理，请手动核对", location=task.part_path)
        tail = fold_parts(part_segs[-depth:])
        nfc, nfd = unicodedata.normalize("NFC", part_segs[-1]), unicodedata.normalize("NFD", part_segs[-1])
        rows = self._query_history(TransferHistoryFilter(status=True, text=nfc))
        if nfd != nfc:
            seen = {r.id for r in rows}
            rows.extend(r for r in self._query_history(TransferHistoryFilter(status=True, text=nfd)) if r.id not in seen)

        matched = [
            rec for rec in rows
            if rec.status is True and self._is_local_storage(rec.dest_storage)
            and len(rs := path_parts(str(rec.dest or ""))) >= depth and fold_parts(rs[-depth:]) == tail
            and (ds if (ds := extract_fileitem_size_and_dev(rec.dest_fileitem)[0]) is not None else extract_fileitem_size_and_dev(rec.src_fileitem)[0]) == task.part_size
        ]
        if not matched:
            raise PermanentBlockError("在 MoviePilot 整理历史里没有找到匹配的本地记录，未自动清理，如果不是通过 MoviePilot 整理的请忽略，否则请手动清理", location=task.part_path, size=task.part_size)

        gone, present, unreadable = [], [], []
        for rec in matched:
            st = check_path_gone(str(rec.dest or ""), expected_dev=extract_fileitem_size_and_dev(rec.dest_fileitem)[1])
            (gone if st == "gone" else present if st == "present" else unreadable).append(rec)
        if unreadable:
            raise RetryableStepError("媒体库目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载")
        if not gone:
            raise PermanentBlockError("媒体库里的这个文件还在磁盘上，未自动清理，确认要删时请重新删除", location=str(present[0].dest or ""), size=task.part_size)
        if len(gone) > 1:
            raise PermanentBlockError(f"找到 {len(gone)} 条大小相同且文件都已消失的整理记录，无法确定对应哪一条，未自动清理，请在整理历史里手动核对", location="、".join(str(r.dest or "") for r in gone), size=task.part_size)

        bound = build_history_snapshot(gone[0], fallback_dest_size=task.part_size)
        task.bound_history = bound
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
        """待移除种子所在文件夹里还有其他未移除种子时返回 True，跳过清理剩余文件与空目录。"""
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
            if (ot_files := _safe_files(inventory, ot)) is None:
                return True
            if any(of.wanted and of.mapped_path and any((op := PurePosixPath(of.mapped_path).parent.as_posix()) == d or is_relative_to(op, d) or is_relative_to(d, op) for d in scope) for of in ot_files):
                return True
        return False

    def _finalize_and_run(
        self, task: CleanupTask, *, matched: dict[tuple[str, str], TorrentSnapshot], file_ids: dict[tuple[str, str], set[int]],
        del_sizes: dict[tuple[str, str], int], staying: Sequence[TorrentSnapshot], inventory: DownloaderInventory,
        source_files: list[TaskFileItem], base_histories: list[TaskHistoryItem], exclude_hids: set[int],
        should_stop: Callable[[], bool], on_complete: Optional[Callable[[CleanupTask, RecentCleanupActivity], None]] = None,
    ) -> None:
        video_exts = host_video_extensions()
        removing: dict[tuple[str, str], tuple[TorrentSnapshot, list[TorrentFileEntry]]] = {}
        t_items: list[TaskTorrentItem] = []
        for key in sorted(matched):
            t, del_ids, ref_sz = matched[key], file_ids.get(key, set()), del_sizes.get(key, 0)
            all_files = inventory.get_files(t)
            has_video = any(is_video_path(f.raw_name, video_exts) for f in all_files)
            remaining = [
                f for f in all_files
                if f.wanted and is_video_path(f.raw_name, video_exts) and f.file_id not in del_ids
                and not (ref_sz > 0 and f.size * 2 < ref_sz and not (f.mapped_path and self._list_history_fn(TransferHistoryFilter(status=True, src=f.mapped_path), QueryPageRequest(page=1, count=1, sort=_SORT_DESC)).items))
            ]
            if has_video and not remaining:
                removing[key] = (t, all_files)
                t_items.append(TaskTorrentItem(downloader=t.downloader, hash=t.hash, raw_hash=t.raw_hash, name=t.name, action="remove", save_path=t.mapped_save_path, cleanup_stop_dir=torrent_rmdir_stop_dir(t), torrent_file_paths=[f.mapped_path for f in all_files if f.mapped_path]))
            else:
                t_items.append(TaskTorrentItem(downloader=t.downloader, hash=t.hash, raw_hash=t.raw_hash, name=t.name, action="keep", save_path=t.mapped_save_path, cleanup_stop_dir=torrent_rmdir_stop_dir(t), unwanted_file_ids=sorted(del_ids), remaining_videos=[PurePosixPath(f.raw_name).name for f in remaining[:3]]))

        planned_videos, comp_paths = {f.path for f in source_files}, set()
        for idx, item in enumerate(t_items):
            if item.action == "remove":
                t, all_files = removing[(item.downloader, item.hash)]
                if self._has_peer_in_folder(t, all_files, inventory=inventory, removing_keys=set(removing), extra_staying=staying):
                    t_items[idx] = item.model_copy(update={"rmdir_done": True})
                else:
                    comp_paths.update(f.mapped_path for f in all_files if f.mapped_path and f.mapped_path not in planned_videos and os.path.exists(f.mapped_path))

        seen_h, comp_hists = set(exclude_hids), []
        for path in sorted(comp_paths):
            for rec in self._query_history(TransferHistoryFilter(status=True, src=path)):
                if rec.id not in seen_h and rec.status is True and self._is_local_storage(rec.src_storage) and normalize_posix_path(str(rec.src or "")) == path:
                    seen_h.add(rec.id)
                    comp_hists.append(build_history_snapshot(rec))

        exec_task = task.model_copy(update={
            "phase": "executing", "files": source_files + [TaskFileItem(path=p, role="companion") for p in sorted(comp_paths)],
            "torrents": t_items, "histories": [*base_histories, *comp_hists], "last_reason": None,
        })
        self._executor.save_task(exec_task)
        self._executor.execute_task(exec_task, batch_inventory=inventory, should_stop=should_stop, on_complete=on_complete)

    def _note_offline(self, inventory: DownloaderInventory, *, exclude: Optional[str] = None) -> None:
        for dl in sorted(inventory.unavailable_downloaders):
            if dl != exclude:
                self._executor.add_attention(item_id=f"dl-offline:{dl}", title=f"下载器 {dl}", reason=f"下载器「{dl}」当前离线或查询出错，其他下载器已照常清理，该下载器里的辅种暂未处理，请检查连接", retryable=False)

    def _advance_plex_task(self, task: CleanupTask, *, get_inv: Callable[[], DownloaderInventory], should_stop: Callable[[], bool]) -> None:
        bound = self._resolve_or_verify_history(task)
        if not self._is_local_storage(bound.src_storage):
            self._executor.finish_task(task)
            return

        inventory = get_inv()
        rec_dl, rec_hash = bound.downloader, bound.download_hash
        if rec_dl:
            if rec_dl not in inventory.enabled_configs:
                raise RetryableStepError(f"下载器「{rec_dl}」已停用，暂时不删，每小时会自动重查，重新启用后会自动继续", retry_delay_seconds=self._hourly)
            if rec_dl in inventory.unavailable_downloaders:
                raise RetryableStepError(inventory.unavailable_downloaders[rec_dl])
        self._note_offline(inventory, exclude=rec_dl)

        src_path = bound.src
        exp_sz = bound.src_size if bound.src_size is not None else (bound.dest_size if bound.dest_size is not None else task.part_size)
        primary_path, primary_stat = None, None
        video_files: dict[str, int] = {}
        matched: dict[tuple[str, str], TorrentSnapshot] = {}
        matched_file: dict[tuple[str, str], TorrentFileEntry] = {}
        file_ids: dict[tuple[str, str], set[int]] = {}
        del_sizes: dict[tuple[str, str], int] = {}

        def hit(t: TorrentSnapshot, f: TorrentFileEntry) -> None:
            k = (t.downloader, t.hash)
            matched[k] = t
            matched_file.setdefault(k, f)
            del_sizes[k] = max(del_sizes.get(k, 0), f.size or (exp_sz or 0))
            if f.file_id is not None:
                file_ids.setdefault(k, set()).add(f.file_id)

        # 1. 源文件核对与规则 3（换位主种或已删源的空种子）
        if src_path:
            try:
                src_st: Optional[os.stat_result] = os.lstat(src_path)
            except (FileNotFoundError, NotADirectoryError):
                src_st = None
            except OSError as exc:
                logger.warning(f"Cirvel 读取源文件「{src_path}」失败：{exc}")
                raise RetryableStepError("暂时读不到源文件，恢复后会自动继续，请检查磁盘挂载", location=src_path) from exc

            if src_st is not None:
                _verify_source_size(src_path, src_st, exp_sz)
                primary_path, primary_stat, video_files[src_path] = src_path, src_st, src_st.st_size
            else:
                if rec_dl and rec_hash and exp_sz is not None and (cand := inventory.find_torrent(rec_dl, rec_hash)) is not None:
                    r3 = [f for f in (_safe_files(inventory, cand, required_dl=rec_dl) or ()) if f.size == exp_sz and _ends_with_segments(src_path, f.canonical_rel_path)]
                    if len(r3) > 1:
                        raise PermanentBlockError(f"种子「{cand.name}」里有多个末尾路径与大小都相同的文件，无法确定删哪一个，请手动核对", location=cand.mapped_save_path, size=cand.total_size)
                    if len(r3) == 1:
                        hit(cand, r3[0])
                        if cand.mapped_save_path and r3[0].mapped_path:
                            try:
                                hst = os.lstat(r3[0].mapped_path)
                            except (FileNotFoundError, NotADirectoryError):
                                hst = None
                            if hst is not None:
                                _verify_source_size(r3[0].mapped_path, hst, exp_sz)
                                primary_path, primary_stat, video_files[r3[0].mapped_path] = r3[0].mapped_path, hst, hst.st_size
                if primary_path is None and check_path_gone(src_path, expected_dev=bound.src_dev) == "unreadable":
                    raise RetryableStepError("下载目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", location=src_path)

        # 2. 规则 1（同路径）与规则 2（硬链接）
        base_paths = {p for p in (src_path, primary_path) if p}
        for t in inventory.candidates_for_paths(list(base_paths)):
            for f in (_safe_files(inventory, t, required_dl=rec_dl) or ()):
                if f.mapped_path in base_paths and (f.wanted or t.hash == rec_hash):
                    hit(t, f)

        if primary_stat is not None and primary_stat.st_nlink >= 2:
            for t in inventory.candidates_for_hardlink(file_size=primary_stat.st_size, file_dev=primary_stat.st_dev, file_ino=primary_stat.st_ino):
                if (t.downloader, t.hash) in matched:
                    continue
                for f in (_safe_files(inventory, t, required_dl=rec_dl) or ()):
                    if f.wanted and f.mapped_path:
                        try:
                            fst = os.lstat(f.mapped_path)
                        except OSError:
                            continue
                        if stat.S_ISREG(fst.st_mode) and (fst.st_dev, fst.st_ino) == (primary_stat.st_dev, primary_stat.st_ino):
                            hit(t, f)
                            video_files[f.mapped_path] = fst.st_size

        # 3. 规则 4（同名同总大小辅种，含 DownloadDeleted 快照；空种子也算相关）
        anchor: Optional[tuple[str, int, str, int]] = None
        if rec_hash:
            for k, t in matched.items():
                if t.hash == rec_hash and (not rec_dl or t.downloader == rec_dl):
                    anchor = (t.name, t.total_size, matched_file[k].canonical_rel_path, matched_file[k].size)
                    break
            if anchor is None and exp_sz is not None:
                with self._lock:
                    snap = self._download_deleted.get(rec_hash)
                if snap is not None and (not rec_dl or not snap.downloader or snap.downloader == rec_dl) and (rel := self._derive_rel(snap, src_path)):
                    anchor = (snap.title, snap.total_size, rel, exp_sz)
        elif matched:
            fk = next(iter(matched))
            anchor = (matched[fk].name, matched[fk].total_size, matched_file[fk].canonical_rel_path, matched_file[fk].size)

        if anchor and anchor[0] and anchor[1] > 0:
            a_name, a_total, a_rel, a_fsize = anchor
            for t in inventory.by_total_size(a_total):
                if (t.downloader, t.hash) in matched or t.name != a_name or not (t_files := _safe_files(inventory, t)):
                    continue
                r4 = [f for f in t_files if f.canonical_rel_path == a_rel and f.size == a_fsize] or [f for f in t_files if f.size == a_fsize]
                if len(r4) != 1:
                    continue
                hit(t, r4[0])
                if t.mapped_save_path and r4[0].mapped_path:
                    try:
                        hst = os.lstat(r4[0].mapped_path)
                    except OSError:
                        hst = None
                    if hst is not None and stat.S_ISREG(hst.st_mode) and hst.st_size == a_fsize:
                        video_files[r4[0].mapped_path] = hst.st_size

        # 4. 全部相关种子过单一守卫后落盘执行
        protected = self._executor.protected_tags_folded
        for key in sorted(matched):
            check_torrent_guard(matched[key], protected_tags_folded=protected, hourly_retry_seconds=self._hourly)
        self._finalize_and_run(
            task, matched=matched, file_ids=file_ids, del_sizes=del_sizes, staying=(), inventory=inventory,
            source_files=[TaskFileItem(path=p, role="source", size=sz) for p, sz in sorted(video_files.items())],
            base_histories=[bound], exclude_hids={bound.history_id}, should_stop=should_stop,
        )

    def _advance_history_task(self, task: CleanupTask, *, get_inv: Callable[[], DownloaderInventory], should_stop: Callable[[], bool]) -> None:
        if not (src_path := normalize_posix_path(task.history_src or "")):
            self._executor.finish_task(task)
            return
        if (state := check_path_gone(src_path, expected_dev=task.history_src_dev)) == "present":
            self._executor.finish_task(task)
            return
        if state == "unreadable":
            raise RetryableStepError("下载目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", location=src_path)

        inventory = get_inv()
        if inventory.enabled_configs and len(inventory.unavailable_downloaders) == len(inventory.enabled_configs):
            raise RetryableStepError("已启用的下载器当前都连不上，恢复后会自动继续，请检查下载器状态")
        self._note_offline(inventory)

        eligible: dict[tuple[str, str], TorrentSnapshot] = {}
        el_ids: dict[tuple[str, str], set[int]] = {}
        el_sizes: dict[tuple[str, str], int] = {}
        blocked: list[TorrentSnapshot] = []
        defer_exc: Optional[RetryableStepError] = None
        protected = self._executor.protected_tags_folded

        for t in inventory.candidates_for_paths([src_path]):
            hits = [f for f in (_safe_files(inventory, t) or ()) if f.mapped_path == src_path]
            if not hits:
                continue
            try:
                check_torrent_guard(t, protected_tags_folded=protected, hourly_retry_seconds=self._hourly)
            except RetryableStepError as exc:
                blocked.append(t)
                defer_exc = defer_exc or exc
                continue
            k = (t.downloader, t.hash)
            eligible[k], el_ids[k], el_sizes[k] = t, {f.file_id for f in hits if f.wanted and f.file_id is not None}, max(f.size for f in hits)

        if not eligible:
            if defer_exc is not None:
                raise defer_exc
            self._executor.finish_task(task)
            return

        def _after_eligible(done_task: CleanupTask, activity: RecentCleanupActivity) -> None:
            self._executor.add_recent(activity)
            if defer_exc is not None:
                self._executor.defer_task(done_task.model_copy(update={"phase": "waiting", "files": [], "torrents": [], "histories": []}), str(defer_exc), retry_delay_seconds=defer_exc.retry_delay_seconds, location=defer_exc.location, size=defer_exc.size)
            else:
                self._executor.finish_task(done_task)

        self._finalize_and_run(
            task, matched=eligible, file_ids=el_ids, del_sizes=el_sizes, staying=blocked, inventory=inventory,
            source_files=[], base_histories=[], exclude_hids={task.history_id} if task.history_id is not None else set(),
            should_stop=should_stop, on_complete=_after_eligible,
        )

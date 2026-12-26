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
    RETRY_INTERVAL_SECONDS,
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
    has_valid_size,
    history_matches,
    host_video_extensions,
    is_relative_to,
    is_video_path,
    parse_protected_tags,
    path_parts,
    sizes_match,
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

__all__ = ["DEFAULT_PROTECTED_TAGS", "RETRY_INTERVAL_SECONDS", "LinkedCleanupManager", "format_size", "parse_protected_tags"]

_MAX_DD_SNAPSHOTS = 500
_SORT_DESC = QuerySort(field=QuerySortField.ID, direction=QuerySortDirection.DESC)
_FALLBACK_VIDEO_EXTS: frozenset[str] = frozenset({
    ".mp4", ".mkv", ".avi", ".ts", ".mov", ".m2ts", ".iso", ".flv", ".wmv", ".webm", ".rmvb", ".mpg", ".mpeg",
})
_EXTRA_DIR_NAMES: frozenset[str] = frozenset({
    "sample", "samples",
    "extra", "extras",
    "bonus", "bonuses", "bonus features",
    "featurette", "featurettes",
    "trailer", "trailers",
    "behind the scenes", "deleted scenes", "interviews", "making of",
    "menu", "menus", "pv", "cm", "ncop", "nced", "sps",
    "花絮", "特典", "预告", "预告片", "样片",
})
_EXTRA_FILE_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(?:sample|trailer|ncop|nced|preview|promo|teaser|making[\s._\-]?of|behind[\s._\-]?the[\s._\-]?scenes)(?:$|[\s._\-\]\)\d])",
    re.IGNORECASE,
)


class _UnmatchedHistorySkip(Exception):
    """未找到匹配整理记录，写入最近动态而不进入需要处理。"""


class _SilentSkip(Exception):
    """确认本地版本仍在或无需处理，安静结束任务，不进需要处理也不进动态。"""


def _effective_video_exts() -> frozenset[str]:
    return host_video_extensions() or _FALLBACK_VIDEO_EXTS


def _media_stem(filename: str, video_exts: frozenset[str]) -> str:
    """去掉末尾 .strm（若有）与一层视频扩展名，得到用于比对的主名。"""
    name = (filename or "").strip()
    if name.lower().endswith(".strm"):
        name = name[:-5]
    p = PurePosixPath(name)
    return p.stem if p.suffix.lower() in video_exts else name


def _matches_exclude_words(targets: Sequence[str], exclude_words: Sequence[str]) -> bool:
    for raw_word in exclude_words:
        word = str(raw_word or "").strip()
        if not word:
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
    if len(segs) >= 3:
        dir_segs = segs[1:-1]
    elif len(segs) == 2 and segs[0].casefold() != torrent_name.strip().casefold():
        dir_segs = segs[:1]
    else:
        dir_segs = ()
    if any(seg.strip().casefold() in _EXTRA_DIR_NAMES for seg in dir_segs):
        return True
    stem = PurePosixPath(entry.raw_name).stem
    return bool(stem and _EXTRA_FILE_RE.search(stem))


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
    if has_valid_size(expected_size) and st.st_size != expected_size:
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
        roots_provider: Callable[[], Sequence[str]] = lambda: (),
        exclude_words_provider: Callable[[], Sequence[str]] = lambda: (),
        save_tasks: Callable[[list[dict[str, Any]]], None] = lambda _: None,
        save_processed_events: Callable[[list[str]], None] = lambda _: None,
        save_download_deleted: Callable[[dict[str, dict[str, Any]]], None] = lambda _: None,
        save_state_log: Callable[[dict[str, Any]], None] = lambda _: None,
        wake_worker: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.time,
        retry_interval_seconds: float = RETRY_INTERVAL_SECONDS,
    ) -> None:
        self._downloaders = downloader_bridge or DownloaderBridge()
        self._list_history_fn, self._get_history_fn = list_history_fn, get_history_fn
        self._is_local_storage, self._servers_provider = is_local_storage, servers_provider
        self._roots_provider, self._exclude_words_provider = roots_provider, exclude_words_provider
        self._save_download_deleted, self._wake_worker, self._clock = save_download_deleted, wake_worker, clock
        self._retry_interval = max(1.0, float(retry_interval_seconds))
        self._executor = CleanupExecutor(
            downloader_bridge=self._downloaders, get_history_fn=get_history_fn,
            transfer_history_factory=transfer_history_factory, download_history_factory=download_history_factory,
            save_tasks=save_tasks, save_processed_events=save_processed_events, save_state_log=save_state_log,
            clock=clock, retry_interval_seconds=self._retry_interval,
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

    def retry_task_now(self, task_id: str) -> bool:
        """立即重试指定任务并唤醒后台线程。"""
        if not self.enabled:
            return False
        ok = self._executor.retry_task_now(task_id)
        if ok:
            self._wake_worker()
        return ok

    def ignore_task(self, task_id: str) -> bool:
        """忽略指定任务或待处理提示。"""
        return self._executor.ignore_task(task_id)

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
        """历史页删源成功后立即建任务并持久化，保留主种哈希与源文件大小供规则 4 查辅种。"""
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
        src_sz, src_dev = extract_fileitem_size_and_dev(event_data.get("src_fileitem"))
        raw_hash = str(event_data.get("download_hash") or "").strip().lower() or None
        suffix = hashlib.sha1(src.encode("utf-8")).hexdigest()[:8]
        self._executor.accept_tasks([CleanupTask(
            task_id=f"hist:{hid or 0}:{int(now * 1000)}:{suffix}", kind="history_source_cleanup", phase="waiting",
            title=PurePosixPath(src).name or src, created_at=now, history_src=src,
            history_src_dev=src_dev, history_src_size=src_sz, history_hash=raw_hash, history_id=hid,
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
        """收下一批删除事件，为每个本地文件及无本地版本留存的 STRM 建任务并全部落盘后才返回。"""
        if not self.enabled or not events:
            return 0
        new_tasks: list[CleanupTask] = []
        skip_keys: list[str] = []
        seen_keys: set[str] = set()
        video_exts = _effective_video_exts()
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
            strm_parts = [p for p in ev.deleted_parts if p.path and (str(p.kind or "").strip().lower() == "strm" or p.path.lower().endswith(".strm"))]
            has_local_remaining = any(
                str(p.kind or "").strip().lower() == "local" and p.path and not p.path.lower().endswith(".strm")
                for p in ev.remaining_parts
            )

            chosen: list[tuple[IntegrationEventPart, str]] = [(p, "local") for p in local_parts]
            if not has_local_remaining and strm_parts:
                local_stems: set[tuple[str, str]] = set()
                for lp in local_parts:
                    segs = path_parts(lp.path)
                    if len(segs) >= 2:
                        local_stems.add((fold_parts((segs[-2],))[0], fold_parts((_media_stem(segs[-1], video_exts),))[0]))
                for sp in strm_parts:
                    segs = path_parts(sp.path)
                    if len(segs) >= 2 and (fold_parts((segs[-2],))[0], fold_parts((_media_stem(segs[-1], video_exts),))[0]) in local_stems:
                        continue
                    chosen.append((sp, "strm"))

            if not chosen:
                skip_keys.append(event_key)
                continue
            for idx, (p, p_kind) in enumerate(chosen):
                new_tasks.append(CleanupTask(
                    task_id=f"plex:{event_key}:{idx}", kind="plex_delete", phase="waiting", title=_event_title(ev, p),
                    created_at=now, event_key=event_key, request_id=ev.request_id, server_key=server_key,
                    part_path=p.path, part_kind="strm" if p_kind == "strm" else "local", part_size=p.size,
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
        except _SilentSkip:
            self._executor.finish_task(task)
        except _UnmatchedHistorySkip:
            self._executor.record_unmatched_recent(task)
            self._executor.finish_task(task)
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
        roots = tuple(self._roots_provider())
        if (bound := task.bound_history) is not None:
            current = self._get_history_fn(bound.history_id)
            if current is None or not history_matches(current, bound):
                raise TaskInvalidatedError("等待期间整理记录已变化（可能已重新下载并整理），已取消本次清理，无需处理")
            if self._is_local_storage(bound.dest_storage):
                if (state := check_path_gone(bound.dest, roots=roots, allow_empty_root=True)) == "present":
                    raise TaskInvalidatedError("媒体库里的这个文件已重新出现，已取消本次清理，无需处理")
                if state == "unreadable":
                    raise RetryableStepError("媒体库目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", location=bound.dest)
            return bound

        part_segs = path_parts(task.part_path or "")
        if len(part_segs) < 2:
            raise PermanentBlockError("删除事件缺少有效路径，无法匹配整理记录，未自动清理，请手动核对", location=task.part_path)
        depth = max(2, self._plex_tail_depth(task.server_key, task.item_type, task.library_id, task.part_path or ""))
        if len(part_segs) < depth:
            raise PermanentBlockError("删除事件里的文件路径层级不足，无法匹配整理记录，未自动清理，请手动核对", location=task.part_path)

        video_exts = _effective_video_exts()
        if task.part_kind == "strm":
            stem = _media_stem(part_segs[-1], video_exts)
            if not stem:
                raise _UnmatchedHistorySkip()
            nfc, nfd = unicodedata.normalize("NFC", stem), unicodedata.normalize("NFD", stem)
            rows = self._query_history(TransferHistoryFilter(status=True, text=nfc))
            if nfd != nfc:
                seen = {r.id for r in rows}
                rows.extend(r for r in self._query_history(TransferHistoryFilter(status=True, text=nfd)) if r.id not in seen)
            folder_tail = fold_parts(part_segs[-depth:-1])
            folded_stem = fold_parts((stem,))[0]
            matched = []
            for rec in rows:
                if rec.status is not True:
                    continue
                rs = path_parts(str(rec.dest or ""))
                if len(rs) < depth or fold_parts(rs[-depth:-1]) != folder_tail:
                    continue
                if fold_parts((_media_stem(rs[-1], video_exts),))[0] != folded_stem:
                    continue
                dest_sz = extract_fileitem_size_and_dev(rec.dest_fileitem)[0]
                src_sz = extract_fileitem_size_and_dev(rec.src_fileitem)[0]
                rec_sz = src_sz if (str(rec.dest or "").lower().endswith(".strm") and has_valid_size(src_sz)) else (dest_sz if has_valid_size(dest_sz) else src_sz)
                if sizes_match(rec_sz, task.part_size):
                    matched.append(rec)
        else:
            tail = fold_parts(part_segs[-depth:])
            nfc, nfd = unicodedata.normalize("NFC", part_segs[-1]), unicodedata.normalize("NFD", part_segs[-1])
            rows = self._query_history(TransferHistoryFilter(status=True, text=nfc))
            if nfd != nfc:
                seen = {r.id for r in rows}
                rows.extend(r for r in self._query_history(TransferHistoryFilter(status=True, text=nfd)) if r.id not in seen)
            matched = []
            for rec in rows:
                if rec.status is not True or not self._is_local_storage(rec.dest_storage):
                    continue
                rs = path_parts(str(rec.dest or ""))
                if len(rs) < depth or fold_parts(rs[-depth:]) != tail:
                    continue
                dest_sz = extract_fileitem_size_and_dev(rec.dest_fileitem)[0]
                src_sz = extract_fileitem_size_and_dev(rec.src_fileitem)[0]
                rec_sz = dest_sz if has_valid_size(dest_sz) else src_sz
                if sizes_match(rec_sz, task.part_size):
                    matched.append(rec)

        if not matched:
            raise _UnmatchedHistorySkip()

        gone, present, unreadable = [], [], []
        for rec in matched:
            if task.part_kind == "strm" and not self._is_local_storage(rec.dest_storage):
                gone.append(rec)
                continue
            st = check_path_gone(str(rec.dest or ""), roots=roots, allow_empty_root=True)
            (gone if st == "gone" else present if st == "present" else unreadable).append(rec)
        if task.part_kind == "strm" and present:
            # 本地与 STRM 分库时，只要对上的成功记录里有一条本地目标仍在磁盘，即视为本地版本还在。
            raise _SilentSkip()
        if unreadable:
            raise RetryableStepError("媒体库目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载")
        if not gone:
            raise PermanentBlockError("媒体库里的这个文件还在磁盘上，未自动清理，确认要删时请重新删除", location=str(present[0].dest or ""), size=task.part_size)
        if len(gone) > 1:
            raise PermanentBlockError(f"找到 {len(gone)} 条路径匹配且文件都已消失的整理记录，无法确定对应哪一条，未自动清理，请在整理历史里手动核对", location="、".join(str(r.dest or "") for r in gone), size=task.part_size)

        fallback_dest_size = task.part_size if task.part_kind == "local" and has_valid_size(task.part_size) else None
        bound = build_history_snapshot(gone[0], fallback_dest_size=fallback_dest_size)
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

    def _is_non_main_feature(self, f: TorrentFileEntry, *, torrent_name: str, ref_sz: int, exclude_words: Sequence[str]) -> bool:
        """无成功整理记录且命中整理屏蔽词/常见花絮目录名，或不到所删视频十分之一时不算正片。"""
        if not (_is_extra_name(f, torrent_name=torrent_name, exclude_words=exclude_words) or (ref_sz > 0 and f.size * 10 < ref_sz)):
            return False
        return not (f.mapped_path and self._list_history_fn(TransferHistoryFilter(status=True, src=f.mapped_path), QueryPageRequest(page=1, count=1, sort=_SORT_DESC)).items)

    def _finalize_and_run(
        self, task: CleanupTask, *, matched: dict[tuple[str, str], TorrentSnapshot], file_ids: dict[tuple[str, str], set[int]],
        del_sizes: dict[tuple[str, str], int], staying: Sequence[TorrentSnapshot], inventory: DownloaderInventory,
        source_files: list[TaskFileItem], base_histories: list[TaskHistoryItem], exclude_hids: set[int],
        should_stop: Callable[[], bool], on_complete: Optional[Callable[[CleanupTask, RecentCleanupActivity], None]] = None,
    ) -> None:
        video_exts = _effective_video_exts()
        exclude_words = tuple(self._exclude_words_provider())
        removing: dict[tuple[str, str], tuple[TorrentSnapshot, list[TorrentFileEntry]]] = {}
        t_items: list[TaskTorrentItem] = []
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
        still_offline = set(inventory.unavailable_downloaders)
        for item_id in self._executor.notice_ids_with_prefix("dl-offline:"):
            if item_id.removeprefix("dl-offline:") not in still_offline:
                self._executor.clear_attention(item_id)
        for dl in sorted(still_offline):
            if dl != exclude:
                self._executor.add_attention(item_id=f"dl-offline:{dl}", title=f"下载器 {dl}", reason=f"下载器「{dl}」当前离线或查询出错，其他下载器已照常清理，该下载器里的辅种暂未处理，请检查连接", retryable=False)

    def _advance_plex_task(self, task: CleanupTask, *, get_inv: Callable[[], DownloaderInventory], should_stop: Callable[[], bool]) -> None:
        bound = self._resolve_or_verify_history(task)
        if not self._is_local_storage(bound.src_storage):
            self._executor.finish_task(task)
            return

        roots = tuple(self._roots_provider())
        inventory = get_inv()
        rec_dl, rec_hash = bound.downloader, bound.download_hash
        rec_dl_active = bool(rec_dl and rec_dl in inventory.enabled_configs)
        self._note_offline(inventory, exclude=rec_dl if rec_dl_active else None)
        if rec_dl_active and rec_dl in inventory.unavailable_downloaders:
            raise RetryableStepError(inventory.unavailable_downloaders[rec_dl])
        req_dl = rec_dl if rec_dl_active else None

        src_path = bound.src
        src_exp_sz = bound.src_size if has_valid_size(bound.src_size) else (bound.dest_size if (task.part_kind == "local" and has_valid_size(bound.dest_size)) else None)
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
            del_sizes[k] = max(del_sizes.get(k, 0), f.size or (src_exp_sz or 0))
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
                _verify_source_size(src_path, src_st, src_exp_sz)
                primary_path, primary_stat, video_files[src_path] = src_path, src_st, src_st.st_size
            else:
                if rec_dl_active and rec_hash and (cand := inventory.find_torrent(rec_dl, rec_hash)) is not None:
                    r3 = [
                        f for f in (_safe_files(inventory, cand, required_dl=req_dl) or ())
                        if sizes_match(f.size, src_exp_sz) and _ends_with_segments(src_path, f.canonical_rel_path)
                    ]
                    if len(r3) > 1:
                        raise PermanentBlockError(f"种子「{cand.name}」里有多个末尾路径匹配的文件，无法确定删哪一个，请手动核对", location=cand.mapped_save_path, size=cand.total_size)
                    if len(r3) == 1:
                        hit(cand, r3[0])
                        if cand.mapped_save_path and r3[0].mapped_path:
                            try:
                                hst = os.lstat(r3[0].mapped_path)
                            except (FileNotFoundError, NotADirectoryError):
                                hst = None
                            if hst is not None:
                                _verify_source_size(r3[0].mapped_path, hst, src_exp_sz)
                                primary_path, primary_stat, video_files[r3[0].mapped_path] = r3[0].mapped_path, hst, hst.st_size
                if primary_path is None and check_path_gone(src_path, roots=roots, allow_empty_root=False, expected_dev=bound.src_dev) == "unreadable":
                    raise RetryableStepError("下载目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", location=src_path)

        # 2. 规则 1（同路径）与规则 2（硬链接）
        base_paths = {p for p in (src_path, primary_path) if p}
        for t in inventory.candidates_for_paths(list(base_paths)):
            for f in (_safe_files(inventory, t, required_dl=req_dl) or ()):
                if f.mapped_path in base_paths and (f.wanted or t.hash == rec_hash):
                    hit(t, f)

        if primary_stat is not None and primary_stat.st_nlink >= 2:
            for t in inventory.candidates_for_hardlink(file_size=primary_stat.st_size, file_dev=primary_stat.st_dev, file_ino=primary_stat.st_ino):
                if (t.downloader, t.hash) in matched:
                    continue
                for f in (_safe_files(inventory, t, required_dl=req_dl) or ()):
                    if f.wanted and f.mapped_path:
                        try:
                            fst = os.lstat(f.mapped_path)
                        except OSError:
                            continue
                        if stat.S_ISREG(fst.st_mode) and (fst.st_dev, fst.st_ino) == (primary_stat.st_dev, primary_stat.st_ino):
                            hit(t, f)
                            video_files[f.mapped_path] = fst.st_size

        # 3. 规则 4（同名同总大小辅种，含 DownloadDeleted 快照；空种子也算相关）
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

        if anchor and anchor[0] and anchor[1] > 0:
            a_name, a_total, a_rel, a_fsize = anchor
            for t in inventory.by_total_size(a_total):
                if (t.downloader, t.hash) in matched or t.name != a_name or not (t_files := _safe_files(inventory, t)):
                    continue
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

        # 4. 全部相关种子过单一守卫后落盘执行
        protected = self._executor.protected_tags_folded
        for key in sorted(matched):
            check_torrent_guard(matched[key], protected_tags_folded=protected, retry_interval_seconds=self._retry_interval)
        self._finalize_and_run(
            task, matched=matched, file_ids=file_ids, del_sizes=del_sizes, staying=(), inventory=inventory,
            source_files=[TaskFileItem(path=p, role="source", size=sz) for p, sz in sorted(video_files.items())],
            base_histories=[bound], exclude_hids={bound.history_id}, should_stop=should_stop,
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
            raise RetryableStepError("下载目录暂时读不到，可能磁盘掉线，恢复后会自动继续，请检查磁盘挂载", location=src_path)

        inventory = get_inv()
        if inventory.enabled_configs and len(inventory.unavailable_downloaders) == len(inventory.enabled_configs):
            raise RetryableStepError("已启用的下载器当前都连不上，恢复后会自动继续，请检查下载器状态")
        self._note_offline(inventory)

        eligible: dict[tuple[str, str], TorrentSnapshot] = {}
        el_ids: dict[tuple[str, str], set[int]] = {}
        el_sizes: dict[tuple[str, str], int] = {}
        blocked: list[TorrentSnapshot] = []
        blocked_paths: set[str] = set()
        same_path_hits: dict[tuple[str, str], tuple[TorrentSnapshot, TorrentFileEntry]] = {}
        defer_exc: Optional[RetryableStepError] = None
        protected = self._executor.protected_tags_folded

        for t in inventory.candidates_for_paths([src_path]):
            hits = [f for f in (_safe_files(inventory, t) or ()) if f.mapped_path == src_path]
            if not hits:
                continue
            k = (t.downloader, t.hash)
            same_path_hits[k] = (t, hits[0])
            try:
                check_torrent_guard(t, protected_tags_folded=protected, retry_interval_seconds=self._retry_interval)
            except RetryableStepError as exc:
                blocked.append(t)
                blocked_paths.update(f.mapped_path for f in hits if f.mapped_path)
                defer_exc = defer_exc or exc
                continue
            eligible[k], el_ids[k], el_sizes[k] = t, {f.file_id for f in hits if f.wanted and f.file_id is not None}, max(f.size for f in hits)

        # 规则 4：按主种（仍在下载器内或 DownloadDeleted 快照）的名称与总字节数找别处的另存辅种
        anchor: Optional[tuple[str, int, str, Optional[int]]] = None
        if task.history_hash:
            for t, hf in same_path_hits.values():
                if t.hash == task.history_hash:
                    anchor = (t.name, t.total_size, hf.canonical_rel_path, hf.size)
                    break
            if anchor is None:
                with self._lock:
                    snap = self._download_deleted.get(task.history_hash)
                if snap is not None and (rel := self._derive_rel(snap, src_path)):
                    anchor = (snap.title, snap.total_size, rel, task.history_src_size)
        if anchor is None and same_path_hits:
            t, hf = next(iter(same_path_hits.values()))
            anchor = (t.name, t.total_size, hf.canonical_rel_path, hf.size)
        if anchor is None and task.anchor_name and task.anchor_total_size and task.anchor_rel_path:
            anchor = (task.anchor_name, task.anchor_total_size, task.anchor_rel_path, task.history_src_size)

        if anchor and anchor[0] and anchor[1] > 0:
            task.anchor_name, task.anchor_total_size, task.anchor_rel_path = anchor[0], anchor[1], anchor[2]

        r4_copy_candidates: list[tuple[str, Optional[int]]] = []
        if anchor and anchor[0] and anchor[1] > 0:
            a_name, a_total, a_rel, a_fsize = anchor
            for t in inventory.by_total_size(a_total):
                k = (t.downloader, t.hash)
                if k in same_path_hits or t.name != a_name or not (t_files := _safe_files(inventory, t)):
                    continue
                if has_valid_size(a_fsize):
                    r4 = [f for f in t_files if f.canonical_rel_path == a_rel and f.size == a_fsize] or [f for f in t_files if f.size == a_fsize]
                else:
                    r4 = [f for f in t_files if f.canonical_rel_path == a_rel]
                if len(r4) != 1:
                    continue
                try:
                    check_torrent_guard(t, protected_tags_folded=protected, retry_interval_seconds=self._retry_interval)
                except RetryableStepError as exc:
                    blocked.append(t)
                    if r4[0].mapped_path:
                        blocked_paths.add(r4[0].mapped_path)
                    defer_exc = defer_exc or exc
                    continue
                eligible[k] = t
                el_ids[k] = {r4[0].file_id} if (r4[0].wanted and r4[0].file_id is not None) else set()
                el_sizes[k] = r4[0].size or (a_fsize or 0)
                if t.mapped_save_path and r4[0].mapped_path:
                    r4_copy_candidates.append((r4[0].mapped_path, a_fsize))

        if not eligible:
            if defer_exc is not None:
                raise defer_exc
            self._executor.finish_task(task)
            return

        r4_source_files: list[TaskFileItem] = []
        seen_r4_paths: set[str] = set()
        for cp, fsize in r4_copy_candidates:
            if cp in blocked_paths or cp in seen_r4_paths:
                continue
            try:
                hst = os.lstat(cp)
            except OSError:
                continue
            if stat.S_ISREG(hst.st_mode) and sizes_match(hst.st_size, fsize):
                seen_r4_paths.add(cp)
                r4_source_files.append(TaskFileItem(path=cp, role="source", size=hst.st_size))

        def _after_eligible(done_task: CleanupTask, activity: RecentCleanupActivity) -> None:
            self._executor.add_recent(activity)
            if defer_exc is not None:
                self._executor.defer_task(done_task.model_copy(update={"phase": "waiting", "files": [], "torrents": [], "histories": []}), str(defer_exc), retry_delay_seconds=defer_exc.retry_delay_seconds, location=defer_exc.location, size=defer_exc.size)
            else:
                self._executor.finish_task(done_task)

        self._finalize_and_run(
            task, matched=eligible, file_ids=el_ids, del_sizes=el_sizes, staying=blocked, inventory=inventory,
            source_files=r4_source_files, base_histories=[], exclude_hids={task.history_id} if task.history_id is not None else set(),
            should_stop=should_stop, on_complete=_after_eligible,
        )

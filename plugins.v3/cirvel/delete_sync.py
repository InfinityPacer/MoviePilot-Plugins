"""
MoviePilot 整理历史删除后保护混合库 STRM 的核心逻辑。

不推算两边目录对应，仅在确认所有启用的 Plex 均无多目录电影/剧集库时跳过补文件夹。
补文件夹在插件专属单线程串行执行，事件入口无锁且不等待数据库写入；后台线程负责查库、
发局部扫描与收尾 rmdir，避免坏挂载点拖住好盘补文件夹。
只有找到对应本地登记且全部确认消失时才立即 rmdir，其余情况一律留满 24 小时且全部启用 Plex 可读后再删。
"""

from __future__ import annotations

import os
import threading
import time
import unicodedata
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Callable, Optional

from pydantic import BaseModel

from app.sdk.logging import logger

from .client import (
    SUPPORTED_SECTION_TYPES,
    ActivePlexPart,
    CirvelHttpClient,
    PlexClientError,
    PlexServerEndpoint,
    normalize_posix_path,
)
from .schemas import DeleteSyncStatus, PendingCleanupStatus, PlexLibraryInfo, PlexServerStatus

_ELIGIBLE_DEST_STATUSES = frozenset({"deleted", "failed"})
_MAX_FALLBACK_CREATE_DEPTH = 4
FAST_WATCH_WINDOW_SECONDS = 120.0
RETENTION_SECONDS = 24 * 3600.0


def supports_history_deleted_dest() -> bool:
    try:
        from app.schemas.event import HistoryDeletedEventData
    except ImportError:
        return False
    fields = getattr(HistoryDeletedEventData, "model_fields", None)
    return isinstance(fields, dict) and "dest" in fields


def _parts(path: str) -> tuple[str, ...]:
    norm = normalize_posix_path(path)
    return tuple(p for p in PurePosixPath(norm).parts if p and p != "/") if norm else ()


def _parent(path: str) -> str:
    norm = normalize_posix_path(path)
    return "" if not norm or norm == "/" else normalize_posix_path(PurePosixPath(norm).parent.as_posix())


def _is_descendant(path: str, ancestor: str, *, strict: bool = True) -> bool:
    p, a = normalize_posix_path(path), normalize_posix_path(ancestor)
    if not p or not a or (strict and p == a):
        return False
    return PurePosixPath(p).is_relative_to(PurePosixPath(a))


def _fold_parts(parts: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(unicodedata.normalize("NFC", seg).casefold() for seg in parts)


def _sort_inner_to_outer(paths: list[str]) -> list[str]:
    unique = {normalize_posix_path(x) for x in paths if normalize_posix_path(x)}
    return sorted(unique, key=lambda x: (-len(_parts(x)), x))


def mkdir_recording_created(target_dir: str, stop_at: Optional[str] = None) -> list[str]:
    """补回 target_dir 及其缺失祖先层（严格止于 stop_at 之下），返回本次新建目录（由内向外）。"""
    target = normalize_posix_path(target_dir)
    if not target or target == "/":
        return []
    boundary = normalize_posix_path(stop_at) if stop_at else None
    if boundary and (not _is_descendant(target, boundary) or not os.path.isdir(boundary)):
        return []

    missing: list[str] = []
    cur = target
    while cur and cur != "/" and cur != boundary and not os.path.lexists(cur):
        missing.append(cur)
        parent = _parent(cur)
        if not parent or parent == cur:
            break
        cur = parent
    if not missing:
        return []
    if boundary is None and (not cur or cur == "/" or not os.path.isdir(cur) or len(missing) > _MAX_FALLBACK_CREATE_DEPTH):
        return []

    created: list[str] = []
    for directory in reversed(missing):
        try:
            os.mkdir(directory)
            created.append(directory)
        except FileExistsError:
            continue
        except OSError as exc:
            logger.warning(f"Cirvel 补回空文件夹失败（{directory}）：{exc}")
            break
    return _sort_inner_to_outer(created)


@dataclass(slots=True)
class TrackedPlexFolder:
    server_name: str
    section_id: str
    section_type: str
    plex_dir: str
    watched_rating_keys: tuple[str, ...]
    watched_parts: frozenset[str]
    scan_sent: bool = False
    confirmed_gone: bool = False
    last_error: Optional[str] = None


def match_part_to_mp_dir(
    part_file: str,
    *,
    section_type: str,
    locations: list[str],
    mp_dir: str,
) -> Optional[str]:
    """按末尾文件夹名（剧集为剧与季两级，电影为一级）以 NFC+忽略大小写比对本地文件路径。"""
    if part_file.lower().endswith(".strm"):
        return None
    p_parts, mp_parts = _parts(part_file), _parts(mp_dir)
    if len(p_parts) < 2 or not mp_parts:
        return None

    dir_parts = p_parts[:-1]
    min_start = max((len(_parts(loc)) for loc in locations if _is_descendant(part_file, loc)), default=0)
    rel_dir_depth = len(dir_parts) - min_start
    if rel_dir_depth <= 0:
        return None

    folded_dirs, folded_mp = _fold_parts(dir_parts), _fold_parts(mp_parts)
    needle_len = 2 if (section_type == "show" and rel_dir_depth >= 2 and len(folded_mp) >= 2) else 1
    needle = folded_mp[-needle_len:]
    for idx in range(len(dir_parts) - needle_len, min_start - 1, -1):
        if folded_dirs[idx : idx + needle_len] == needle:
            return "/" + "/".join(dir_parts[: idx + needle_len])
    return None


@dataclass(slots=True)
class _PendingEntry:
    mp_dir: str
    mp_root: Optional[str]
    created_dirs: list[str]
    recreated_at: float
    last_error: Optional[str] = None
    located_servers: set[str] = field(default_factory=set)
    located_at: Optional[float] = None
    tracked_folders: list[TrackedPlexFolder] = field(default_factory=list)
    generation: int = 1

    def to_schema(self) -> PendingCleanupStatus:
        return PendingCleanupStatus(
            mp_dir=self.mp_dir,
            created_dirs=list(self.created_dirs),
            recreated_at=self.recreated_at,
            last_error=self.last_error,
        )

    def to_persisted(self) -> dict[str, Any]:
        return {
            "mp_dir": self.mp_dir,
            "mp_root": self.mp_root,
            "created_dirs": list(self.created_dirs),
            "recreated_at": self.recreated_at,
            "last_error": self.last_error,
        }

    @classmethod
    def from_persisted(cls, raw: dict[str, Any], *, now: float) -> Optional["_PendingEntry"]:
        mp_dir = normalize_posix_path(str(raw.get("mp_dir") or ""))
        if not mp_dir:
            return None
        raw_created = raw.get("created_dirs")
        created = _sort_inner_to_outer([x for x in raw_created if isinstance(x, str)]) if isinstance(raw_created, list) else []
        raw_root = raw.get("mp_root")
        ts = raw.get("recreated_at") if raw.get("recreated_at") is not None else raw.get("created_at")
        return cls(
            mp_dir=mp_dir,
            mp_root=normalize_posix_path(raw_root) if isinstance(raw_root, str) and raw_root else None,
            created_dirs=created or [mp_dir],
            recreated_at=float(ts) if ts is not None else now,
            last_error=raw["last_error"] if isinstance(raw.get("last_error"), str) else None,
        )


@dataclass(frozen=True, slots=True)
class RecreationPlan:
    target_path: str
    is_dir_target: bool
    mp_dir: str
    mp_root: Optional[str]


@dataclass(frozen=True, slots=True)
class CachedLibraryContext:
    servers: tuple[PlexServerStatus, ...] = ()
    configured_local_roots: tuple[str, ...] = ()
    local_storage_ids: frozenset[str] = field(default_factory=lambda: frozenset({"local"}))
    config_read_error: bool = False

    @property
    def should_protect(self) -> bool:
        """只有确认全部启用的 Plex 均无多目录电影/剧集库时才不补文件夹；读配置出错一律照补。"""
        if self.config_read_error:
            return True
        if not self.servers:
            return False
        return any(
            s.libraries_synced_at is None
            or s.libraries_error is not None
            or any(lib.is_multi_root and lib.type in SUPPORTED_SECTION_TYPES for lib in s.libraries)
            for s in self.servers
        )

    def multi_root_libraries(self) -> list[tuple[str, PlexLibraryInfo]]:
        return [
            (s.name, lib)
            for s in self.servers
            if s.libraries_synced_at is not None and s.libraries_error is None
            for lib in s.libraries
            if lib.is_multi_root and lib.type in SUPPORTED_SECTION_TYPES
        ]


@dataclass(frozen=True, slots=True)
class ProcessRoundSummary:
    has_fast_watch: bool
    has_fast_unlocated: bool
    needs_library_refresh: bool


class DeleteSyncManager:
    def __init__(
        self,
        *,
        client: CirvelHttpClient,
        save_pending: Callable[[list[dict[str, Any]]], None],
        wake_worker: Callable[[], None],
        clock: Callable[[], float] = time.time,
        fast_watch_seconds: float = FAST_WATCH_WINDOW_SECONDS,
        retention_seconds: float = RETENTION_SECONDS,
    ) -> None:
        self._client = client
        self._save_pending = save_pending
        self._wake_worker = wake_worker
        self._clock = clock
        self._fast_watch_seconds = max(1.0, float(fast_watch_seconds))
        self._retention_seconds = max(1.0, float(retention_seconds))

        # _lock 仅保护极短内存状态读写，严禁持锁做磁盘、网络或数据库 I/O。
        self._lock = threading.RLock()
        self._persist_lock = threading.Lock()
        self._context = CachedLibraryContext()
        self._active = False
        self._pending: dict[str, _PendingEntry] = {}
        self._pending_dirty = False
        self._persist_seq = 0
        self._first_unlocated_at: Optional[float] = None
        self._fs_executor: Optional[ThreadPoolExecutor] = None

    def start(self, *, active: bool) -> None:
        with self._lock:
            self._active = active
            if self._fs_executor is None:
                self._fs_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cirvel-fs")

    def stop(self) -> None:
        with self._lock:
            self._active = False
            executor = self._fs_executor
            self._fs_executor = None
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=False)
        self.flush_pending()

    @property
    def fs_executor(self) -> Optional[ThreadPoolExecutor]:
        with self._lock:
            return self._fs_executor

    def update_context(self, context: CachedLibraryContext) -> None:
        """原子替换上下文快照，并立即裁掉已移除 Plex 服务器的旧跟踪目标。"""
        self._context = context
        active_names = {s.name for s in context.servers}
        with self._lock:
            for e in self._pending.values():
                e.located_servers.intersection_update(active_names)
                e.tracked_folders = [tf for tf in e.tracked_folders if tf.server_name in active_names]

    def load_pending(self, raw: object) -> None:
        now = self._clock()
        restored = {
            entry.mp_dir: entry
            for item in (raw if isinstance(raw, list) else ())
            if isinstance(item, dict) and (entry := _PendingEntry.from_persisted(item, now=now)) is not None
        }
        with self._lock:
            self._pending = restored
            self._pending_dirty = False
            self._first_unlocated_at = now if restored else None

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._pending)

    def pending_dirs(self) -> list[str]:
        with self._lock:
            return sorted(self._pending.keys())

    def unlocated_debounce_remaining(self, debounce_seconds: float) -> float:
        with self._lock:
            started = self._first_unlocated_at
        return 0.0 if started is None else max(0.0, debounce_seconds - (self._clock() - started))

    def get_status(self) -> DeleteSyncStatus:
        with self._lock:
            entries = sorted(self._pending.values(), key=lambda item: item.recreated_at)
            return DeleteSyncStatus(active=self._active, pending_cleanups=[e.to_schema() for e in entries])

    def _mark_dirty_locked(self) -> None:
        self._persist_seq += 1
        self._pending_dirty = True

    def flush_pending(self) -> None:
        """在内存锁之外写插件数据，避免慢数据库阻塞事件入口或补文件夹线程。"""
        with self._persist_lock:
            with self._lock:
                if not self._pending_dirty:
                    return
                seq = self._persist_seq
                payload = [e.to_persisted() for e in sorted(self._pending.values(), key=lambda x: x.recreated_at)]
            try:
                self._save_pending(payload)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 保存待清理空文件夹记录失败：{exc}")
                return
            with self._lock:
                if self._persist_seq == seq:
                    self._pending_dirty = False

    def plan_event(self, event_data: Any) -> Optional[RecreationPlan]:
        """无锁、零 I/O 判断是否需要补文件夹，旧记录缺省存储字段时按 local 处理。"""
        if not self._active:
            return None
        ctx = self._context
        if not ctx.should_protect:
            return None
        data = event_data.model_dump(mode="python") if isinstance(event_data, BaseModel) else (dict(event_data) if isinstance(event_data, Mapping) else None)
        if data is None or data.get("destination_status") not in _ELIGIBLE_DEST_STATUSES:
            return None
        raw_dest = data.get("dest")
        if not isinstance(raw_dest, str) or not raw_dest.strip():
            return None

        dest_item = data.get("dest_fileitem")
        storage = data.get("dest_storage") or (
            dest_item.get("storage") if isinstance(dest_item, Mapping) else getattr(dest_item, "storage", None)
        )
        resolved_storage = storage.strip() if isinstance(storage, str) and storage.strip() else "local"
        if resolved_storage not in ctx.local_storage_ids:
            return None

        item_type = dest_item.get("type") if isinstance(dest_item, Mapping) else getattr(dest_item, "type", None)
        is_dir = item_type == "dir" or raw_dest.strip().endswith("/")
        target_path = normalize_posix_path(raw_dest)
        mp_dir = target_path if is_dir else _parent(target_path)
        if not target_path or not mp_dir or mp_dir == "/":
            return None
        roots = [r for r in ctx.configured_local_roots if _is_descendant(mp_dir, r)]
        return RecreationPlan(target_path, is_dir, mp_dir, max(roots, key=lambda r: len(_parts(r))) if roots else None)

    def _propagate_ancestors_locked(self, newly_created: list[str]) -> None:
        for e in self._pending.values():
            extra = [
                d for d in newly_created
                if _is_descendant(e.mp_dir, d, strict=False)
                and (not e.mp_root or _is_descendant(d, e.mp_root))
                and d not in e.created_dirs
            ]
            if extra:
                e.created_dirs = _sort_inner_to_outer(e.created_dirs + extra)

    def _reset_recreated_locked(self, entry: _PendingEntry, created: list[str], now: float, mp_root: Optional[str]) -> None:
        entry.created_dirs = _sort_inner_to_outer(entry.created_dirs + created)
        entry.mp_root = entry.mp_root or mp_root
        entry.recreated_at = now
        entry.last_error = None
        entry.located_servers.clear()
        entry.located_at = None
        entry.tracked_folders = []
        entry.generation += 1

    def execute_plan_on_fs_thread(self, plan: RecreationPlan) -> bool:
        """在专属单线程上只补文件夹并一并补回同剧被连带删除的未收尾季文件夹。"""
        target_missing = not os.path.lexists(plan.target_path)
        if not (target_missing if plan.is_dir_target else (target_missing and not os.path.lexists(plan.mp_dir))):
            return False
        created = mkdir_recording_created(plan.mp_dir, stop_at=plan.mp_root)
        if not created:
            return False

        now = self._clock()
        with self._lock:
            existing = self._pending.get(plan.mp_dir)
            if existing is None:
                self._pending[plan.mp_dir] = _PendingEntry(plan.mp_dir, plan.mp_root, created, now)
            else:
                self._reset_recreated_locked(existing, created, now, plan.mp_root)
            self._propagate_ancestors_locked(created)
            siblings = [
                (e.mp_dir, e.mp_root)
                for e in self._pending.values()
                if e.mp_dir != plan.mp_dir and any(_is_descendant(e.mp_dir, anc) for anc in created)
            ]
            if self._first_unlocated_at is None:
                self._first_unlocated_at = now
            self._mark_dirty_locked()

        logger.info(f"Cirvel 已补回空文件夹以保护混合库 STRM：{plan.mp_dir}（新建 {len(created)} 层）")

        for sibling_dir, sibling_root in siblings:
            if os.path.lexists(sibling_dir):
                continue
            recreated = mkdir_recording_created(sibling_dir, stop_at=sibling_root)
            if recreated:
                with self._lock:
                    if (sib := self._pending.get(sibling_dir)) is not None:
                        self._reset_recreated_locked(sib, recreated, now, sibling_root)
                        self._propagate_ancestors_locked(recreated)
                        self._mark_dirty_locked()
                logger.info(f"Cirvel 已一并补回同一部剧被连带删除的空季文件夹：{sibling_dir}")

        self._wake_worker()
        return True

    def _rmdir_entry(self, mp_dir: str, expected_gen: int, *, should_stop: Callable[[], bool]) -> bool:
        """在后台线程由内向外删除自建空文件夹，不占用补文件夹单线程；动手前复核停止标志。"""
        if should_stop():
            return False
        with self._lock:
            entry = self._pending.get(mp_dir)
            if entry is None or entry.generation != expected_gen:
                return False
            dirs, mp_root = _sort_inner_to_outer(entry.created_dirs), entry.mp_root

        removed = 0
        for directory in dirs:
            if should_stop():
                return False
            if not directory or directory == "/" or (mp_root and not _is_descendant(directory, mp_root)):
                continue
            if not os.path.lexists(directory):
                continue
            try:
                os.rmdir(directory)
                removed += 1
            except OSError:
                break

        with self._lock:
            live = self._pending.get(mp_dir)
            if live is None or live.generation != expected_gen:
                return False
            del self._pending[mp_dir]
            self._mark_dirty_locked()
        logger.info(f"Cirvel 空文件夹已清理：{mp_dir}（移除 {removed} 层）")
        return True

    def _locate_batch(
        self,
        unlocated: list[tuple[str, int, frozenset[str]]],
        ctx: CachedLibraryContext,
        endpoints: dict[str, PlexServerEndpoint],
        *,
        should_stop: Callable[[], bool],
    ) -> bool:
        """对未定位记录，每个尚待检查的多目录电影/剧集库只读一次，按末尾文件夹名匹配本地登记。"""
        server_names = {s.name for s in ctx.servers}
        if not server_names:
            return ctx.config_read_error

        unsynced = {s.name for s in ctx.servers if s.libraries_synced_at is None or s.libraries_error is not None}
        missing_ep = {s.name for s in ctx.servers if s.name not in unsynced and s.name not in endpoints}
        needed_servers = {name for _d, _g, done in unlocated for name in (server_names - done)}
        server_errors: dict[str, str] = {}
        discovered: dict[str, list[TrackedPlexFolder]] = {mp_dir: [] for mp_dir, _, _ in unlocated}

        for srv_name, lib in ctx.multi_root_libraries():
            if should_stop():
                return False
            if srv_name not in needed_servers:
                continue
            ep = endpoints.get(srv_name)
            if ep is None:
                missing_ep.add(srv_name)
                continue
            try:
                parts = self._client.fetch_section_active_parts(ep, lib.id, lib.type)
            except PlexClientError as exc:
                server_errors.setdefault(srv_name, f"读取 Plex「{srv_name}」媒体库「{lib.title}」失败：{exc}")
                continue

            local_parts = [p for p in parts if not p.part_file.lower().endswith(".strm")]
            rep_by_dir: dict[str, ActivePlexPart] = {}
            for p in local_parts:
                rep_by_dir.setdefault(p.plex_dir, p)

            for mp_dir, _gen, done in unlocated:
                if srv_name in done:
                    continue
                matched_dirs = {
                    matched
                    for p in rep_by_dir.values()
                    if (matched := match_part_to_mp_dir(p.part_file, section_type=lib.type, locations=lib.locations, mp_dir=mp_dir))
                }
                for plex_dir in sorted(matched_dirs):
                    hits = [p for p in local_parts if _is_descendant(p.part_file, plex_dir, strict=False)]
                    if hits:
                        discovered[mp_dir].append(
                            TrackedPlexFolder(
                                srv_name,
                                lib.id,
                                lib.type,
                                plex_dir,
                                tuple(sorted({p.rating_key for p in hits})),
                                frozenset(p.part_file for p in hits),
                            )
                        )

        clean_servers = needed_servers - unsynced - missing_ep - set(server_errors)
        reason = (
            f"尚未获取到 Plex（{'、'.join(sorted(unsynced))}）的媒体库列表，恢复后会自动继续"
            if unsynced
            else f"Plex（{'、'.join(sorted(missing_ep))}）当前不可用，恢复后会自动继续"
            if missing_ep
            else next(iter(server_errors.values()), None)
        )
        now = self._clock()
        with self._lock:
            for mp_dir, gen, _done in unlocated:
                live = self._pending.get(mp_dir)
                if live is None or live.generation != gen:
                    continue
                existing = {(tf.server_name, tf.section_id, tf.plex_dir) for tf in live.tracked_folders}
                for tf in discovered.get(mp_dir, ()):
                    if (tf.server_name, tf.section_id, tf.plex_dir) not in existing:
                        live.tracked_folders.append(tf)
                        existing.add((tf.server_name, tf.section_id, tf.plex_dir))
                live.located_servers.update(clean_servers)
                if server_names.issubset(live.located_servers):
                    live.located_at = live.located_at if live.located_at is not None else now
                    live.last_error = None
                else:
                    live.last_error = reason
            if not any(not server_names.issubset(e.located_servers) for e in self._pending.values()):
                self._first_unlocated_at = None
        return bool(unsynced)

    def _in_fast_window(self, e: _PendingEntry, server_names: set[str], now: float) -> bool:
        if not server_names.issubset(e.located_servers):
            return (now - e.recreated_at) < self._fast_watch_seconds
        return bool(e.tracked_folders) and (now - (e.located_at if e.located_at is not None else e.recreated_at)) < self._fast_watch_seconds

    def process_pending_once(
        self,
        endpoints_by_name: dict[str, PlexServerEndpoint],
        *,
        include_slow: bool = False,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> ProcessRoundSummary:
        """推进待清理空文件夹：找到且全部确认消失立即 rmdir，其余满 24 小时且 Plex 全部可读后 rmdir。"""
        if should_stop():
            return ProcessRoundSummary(False, False, False)
        self.flush_pending()

        ctx = self._context
        server_names = {s.name for s in ctx.servers}
        all_readable = not ctx.config_read_error and all(
            s.libraries_synced_at is not None and s.libraries_error is None for s in ctx.servers
        )
        now = self._clock()

        with self._lock:
            active: list[tuple[str, int]] = []
            unlocated: list[tuple[str, int, frozenset[str]]] = []
            for e in self._pending.values():
                if not include_slow and not self._in_fast_window(e, server_names, now):
                    continue
                active.append((e.mp_dir, e.generation))
                if not server_names.issubset(e.located_servers):
                    unlocated.append((e.mp_dir, e.generation, frozenset(e.located_servers)))

        if not active:
            return ProcessRoundSummary(False, False, False)

        needs_lib_refresh = self._locate_batch(unlocated, ctx, endpoints_by_name, should_stop=should_stop) if unlocated else False
        if should_stop():
            return ProcessRoundSummary(False, False, False)

        def _live() -> list[_PendingEntry]:
            return [e for d, g in active if (e := self._pending.get(d)) is not None and e.generation == g]

        with self._lock:
            scan_tasks = list(
                dict.fromkeys(
                    (tf.server_name, tf.section_id, tf.plex_dir)
                    for e in _live() for tf in e.tracked_folders
                    if not tf.confirmed_gone and not tf.scan_sent
                )
            )
        scan_err: dict[tuple[str, str, str], Optional[str]] = {}
        for srv_name, sec_id, plex_dir in scan_tasks:
            if should_stop():
                return ProcessRoundSummary(False, False, False)
            ep = endpoints_by_name.get(srv_name)
            if ep is None:
                scan_err[(srv_name, sec_id, plex_dir)] = f"Plex「{srv_name}」当前不可用"
                continue
            try:
                self._client.refresh_section_path(ep, sec_id, plex_dir)
                scan_err[(srv_name, sec_id, plex_dir)] = None
            except PlexClientError as exc:
                scan_err[(srv_name, sec_id, plex_dir)] = f"通知 Plex「{srv_name}」局部扫描失败：{exc}"

        with self._lock:
            watch_keys: dict[tuple[str, str, str], set[str]] = {}
            for e in _live():
                for tf in e.tracked_folders:
                    skey = (tf.server_name, tf.section_id, tf.plex_dir)
                    if skey in scan_err:
                        tf.scan_sent, tf.last_error = (True, None) if scan_err[skey] is None else (False, scan_err[skey])
                    if not tf.confirmed_gone and tf.scan_sent:
                        watch_keys.setdefault((tf.server_name, tf.section_id, tf.section_type), set()).update(tf.watched_rating_keys)

        watch_data: dict[tuple[str, str], dict[str, list[ActivePlexPart]]] = {}
        watch_err: dict[tuple[str, str], str] = {}
        for (srv_name, sec_id, sec_type), rkeys in watch_keys.items():
            if should_stop():
                return ProcessRoundSummary(False, False, False)
            ep = endpoints_by_name.get(srv_name)
            if ep is None:
                watch_err[(srv_name, sec_id)] = f"Plex「{srv_name}」当前不可用"
                continue
            try:
                watch_data[(srv_name, sec_id)] = self._client.fetch_section_items_active_parts(ep, sec_id, sec_type, sorted(rkeys))
            except PlexClientError as exc:
                watch_err[(srv_name, sec_id)] = f"查询 Plex「{srv_name}」条目失败：{exc}"

        ready_to_clean: list[tuple[str, int]] = []
        now = self._clock()
        with self._lock:
            for e in _live():
                err = e.last_error
                for tf in e.tracked_folders:
                    if tf.confirmed_gone:
                        continue
                    if not tf.scan_sent:
                        err = tf.last_error or err
                        continue
                    wkey = (tf.server_name, tf.section_id)
                    if wkey in watch_err:
                        tf.last_error = err = watch_err[wkey]
                        continue
                    active_map = watch_data.get(wkey, {})
                    tf.confirmed_gone = not any(
                        p.part_file in tf.watched_parts for rk in tf.watched_rating_keys for p in active_map.get(rk, ())
                    )
                    tf.last_error = None

                located_all = server_names.issubset(e.located_servers)
                all_found_confirmed = bool(server_names) and located_all and bool(e.tracked_folders) and all(
                    tf.confirmed_gone for tf in e.tracked_folders
                )
                expired_24h = (now - e.recreated_at) >= self._retention_seconds and all_readable and located_all and not watch_err
                if all_found_confirmed or expired_24h:
                    ready_to_clean.append((e.mp_dir, e.generation))
                elif e.last_error != err:
                    e.last_error = err
                    self._mark_dirty_locked()

        for mp_dir, gen in ready_to_clean:
            if should_stop():
                return ProcessRoundSummary(False, False, False)
            self._rmdir_entry(mp_dir, gen, should_stop=should_stop)

        self.flush_pending()
        now = self._clock()
        with self._lock:
            has_fast_watch = any(
                server_names.issubset(e.located_servers) and bool(e.tracked_folders) and self._in_fast_window(e, server_names, now)
                for e in self._pending.values()
            )
            has_fast_unlocated = any(
                not server_names.issubset(e.located_servers) and (now - e.recreated_at) < self._fast_watch_seconds
                for e in self._pending.values()
            )
        return ProcessRoundSummary(has_fast_watch, has_fast_unlocated, needs_lib_refresh)

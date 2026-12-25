"""
MoviePilot 整理历史删除后联动 Plex 更新并保护混合库 STRM 条目的核心逻辑。

所有本地磁盘检查、补建与 rmdir 收尾由独立单线程串行执行，避免阻塞宿主事件循环，
并防止多季连续删除与后台收尾之间的竞态。
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from app.sdk.logging import logger

from .client import CirvelHttpClient, PlexClientError, PlexServerEndpoint, normalize_posix_path
from .path_mapping import is_subpath, match_mp_path_to_libraries, path_parts, replace_prefix
from .schemas import (
    CleanupRecordStatus,
    CleanupTargetInfo,
    DeleteSyncStatus,
    PendingCleanupStatus,
    PlexLibraryInfo,
    PlexServerStatus,
    ResolvedPathMapping,
    UnresolvedPathMapping,
)

# 仅在删除已执行或部分失败时补回缺失目录；not_requested 与 already_missing 绝不补回。
_ELIGIBLE_DEST_STATUSES = frozenset({"deleted", "failed"})
_RECENT_RESULTS_LIMIT = 50
_MAX_FALLBACK_CREATE_DEPTH = 4


def supports_history_deleted_dest() -> bool:
    """
    检查当前 MoviePilot 宿主的 HistoryDeletedEventData 是否包含 dest 等扩展字段。
    """
    try:
        from app.schemas.event import HistoryDeletedEventData
    except ImportError:
        return False
    model_fields = getattr(HistoryDeletedEventData, "model_fields", None)
    return isinstance(model_fields, dict) and "dest" in model_fields


def _parent_posix(path: str) -> str:
    normalized = normalize_posix_path(path)
    if not normalized or normalized == "/":
        return ""
    parent = Path(normalized).parent.as_posix()
    return normalize_posix_path(parent)


def _sort_inner_to_outer(paths: list[str]) -> list[str]:
    unique = {normalize_posix_path(item) for item in paths if normalize_posix_path(item)}
    return sorted(unique, key=lambda item: (-len(path_parts(item)), item))


def mkdir_recording_created(target_dir: str, stop_at: Optional[str] = None) -> list[str]:
    """
    补回 target_dir 及其缺失的祖先层（严格止于 stop_at 之下），返回本次新建的目录列表（由内向外）。

    若 stop_at 已指定但该根目录自身已不存在（例如媒体盘掉线），则不创建任何目录。
    若 stop_at 未指定且缺失层级超过安全阈值或直达根路径 /，同样放弃创建。
    """
    target = normalize_posix_path(target_dir)
    if not target or target == "/":
        return []
    boundary = normalize_posix_path(stop_at) if stop_at else None
    if boundary:
        if not is_subpath(target, boundary):
            return []
        if not os.path.isdir(boundary):
            return []

    missing_outer_to_inner: list[str] = []
    current = target
    while current and current != "/":
        if boundary and current == boundary:
            break
        if os.path.lexists(current):
            break
        missing_outer_to_inner.append(current)
        parent = _parent_posix(current)
        if not parent or parent == current:
            break
        current = parent

    if not missing_outer_to_inner:
        return []

    if boundary is None:
        # 尚无媒体库根目录边界时，要求上方存在有效祖先且连续缺失层级受控，防止在掉盘挂载点下造目录。
        if not current or current == "/" or not os.path.isdir(current):
            return []
        if len(missing_outer_to_inner) > _MAX_FALLBACK_CREATE_DEPTH:
            return []

    missing_outer_to_inner.reverse()
    created: list[str] = []
    for directory in missing_outer_to_inner:
        try:
            os.mkdir(directory)
            created.append(directory)
        except FileExistsError:
            continue
        except OSError as exc:
            logger.warning(f"Cirvel 补回空目录失败（{directory}）：{exc}")
            break
    return _sort_inner_to_outer(created)


@dataclass(slots=True)
class _PendingEntry:
    """
    内存中的待收尾空目录状态，含代际号防止并发收尾误删刚重补的目录。
    """

    mp_dir: str
    mp_root: Optional[str]
    created_dirs: list[str]
    state: str
    created_at: float
    updated_at: float
    attempts: int = 0
    last_error: Optional[str] = None
    targets: list[CleanupTargetInfo] = field(default_factory=list)
    needs_target_refresh: bool = False
    generation: int = 1

    def to_schema(self) -> PendingCleanupStatus:
        return PendingCleanupStatus(
            mp_dir=self.mp_dir,
            mp_root=self.mp_root,
            created_dirs=list(self.created_dirs),
            state="stuck" if self.state == "stuck" else "pending",
            created_at=self.created_at,
            updated_at=self.updated_at,
            attempts=self.attempts,
            last_error=self.last_error,
            targets=[target.model_copy(deep=True) for target in self.targets],
        )

    def to_persisted(self) -> dict[str, Any]:
        data = self.to_schema().model_dump(mode="json")
        data["needs_target_refresh"] = self.needs_target_refresh
        return data

    @classmethod
    def from_persisted(cls, raw: dict[str, Any]) -> Optional["_PendingEntry"]:
        try:
            schema = PendingCleanupStatus.model_validate(raw)
        except Exception:  # noqa: BLE001
            return None
        mp_dir = normalize_posix_path(schema.mp_dir)
        if not mp_dir:
            return None
        return cls(
            mp_dir=mp_dir,
            mp_root=normalize_posix_path(schema.mp_root) if schema.mp_root else None,
            created_dirs=_sort_inner_to_outer(schema.created_dirs or [mp_dir]),
            state=schema.state,
            created_at=schema.created_at,
            updated_at=schema.updated_at,
            attempts=schema.attempts,
            last_error=schema.last_error,
            targets=[target.model_copy(deep=True) for target in schema.targets],
            needs_target_refresh=bool(raw.get("needs_target_refresh", not schema.targets)),
            generation=1,
        )


@dataclass(frozen=True, slots=True)
class RecreationPlan:
    """
    事件热路径在纯内存中生成的补目录执行计划（不含任何磁盘或网络 I/O）。
    """

    target_path: str
    is_dir_target: bool
    mp_dir: str
    mp_root: Optional[str]
    targets: tuple[CleanupTargetInfo, ...]
    needs_target_refresh: bool
    should_recreate_self: bool


@dataclass(frozen=True, slots=True)
class CachedLibraryContext:
    """
    后台刷新写入的不可变媒体库与目录映射快照，供事件热路径无锁读取。
    """

    servers: tuple[PlexServerStatus, ...] = ()
    libraries_by_server: dict[str, list[PlexLibraryInfo]] = field(default_factory=dict)
    resolved_mappings: tuple[ResolvedPathMapping, ...] = ()
    unresolved_mappings: tuple[UnresolvedPathMapping, ...] = ()
    configured_local_roots: tuple[str, ...] = ()
    local_storage_ids: frozenset[str] = field(default_factory=lambda: frozenset({"local"}))


class DeleteSyncManager:
    """
    负责 HistoryDeleted 保护补目录、持久化恢复、Plex 局部扫描、脱钩等待与安全 rmdir 收尾。
    """

    def __init__(
        self,
        *,
        client: CirvelHttpClient,
        save_pending: Callable[[list[dict[str, Any]]], None],
        wake_worker: Callable[[], None],
        rescan_interval_seconds: float = 15.0,
        max_scan_attempts: int = 4,
        stuck_after_seconds: float = 120.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client = client
        self._save_pending = save_pending
        self._wake_worker = wake_worker
        self._rescan_interval_seconds = max(1.0, float(rescan_interval_seconds))
        self._max_scan_attempts = max(1, int(max_scan_attempts))
        self._stuck_after_seconds = max(5.0, float(stuck_after_seconds))
        self._clock = clock

        self._lock = threading.RLock()
        self._context = CachedLibraryContext()
        self._pending: dict[str, _PendingEntry] = {}
        self._recent: list[CleanupRecordStatus] = []
        self._active = False
        self._fs_executor: Optional[ThreadPoolExecutor] = None

    def start(self, *, active: bool) -> None:
        """
        启动专用单线程磁盘执行器并设置生效状态。
        """
        with self._lock:
            self._active = active
            if self._fs_executor is None:
                self._fs_executor = ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix="cirvel-fs",
                )

    def stop(self) -> None:
        """
        停用事件处理并等待磁盘单线程安全退出。
        """
        with self._lock:
            self._active = False
            executor = self._fs_executor
            self._fs_executor = None
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=False)

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def fs_executor(self) -> Optional[ThreadPoolExecutor]:
        with self._lock:
            return self._fs_executor

    def update_context(self, context: CachedLibraryContext) -> None:
        """
        原子替换内存中的媒体库与目录映射缓存快照。
        """
        with self._lock:
            self._context = context

    def load_pending(self, raw: object) -> None:
        """
        从插件数据加载重启前未收尾的空目录清单。
        """
        restored: dict[str, _PendingEntry] = {}
        if isinstance(raw, list):
            for item in raw:
                if not isinstance(item, dict):
                    continue
                entry = _PendingEntry.from_persisted(item)
                if entry is not None:
                    # 重启后重新发起一次局部扫描，确保关掉文件监控时也能接着收尾。
                    for target in entry.targets:
                        if not target.confirmed_gone:
                            target.scan_sent = False
                    restored[entry.mp_dir] = entry
        with self._lock:
            self._pending = restored

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._pending)

    def has_active_pending(self) -> bool:
        with self._lock:
            return any(entry.state == "pending" for entry in self._pending.values())

    def get_status(self) -> DeleteSyncStatus:
        with self._lock:
            pending_list: list[PendingCleanupStatus] = []
            stuck_list: list[PendingCleanupStatus] = []
            for entry in sorted(self._pending.values(), key=lambda item: item.created_at):
                schema = entry.to_schema()
                if entry.state == "stuck":
                    stuck_list.append(schema)
                else:
                    pending_list.append(schema)
            return DeleteSyncStatus(
                active=self._active,
                pending_cleanups=pending_list,
                stuck_cleanups=stuck_list,
                recent_results=list(self._recent),
            )

    def _persist_pending_locked(self) -> None:
        payload = [
            entry.to_persisted()
            for entry in sorted(self._pending.values(), key=lambda item: item.created_at)
        ]
        try:
            self._save_pending(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存待收尾空目录失败：{exc}")

    def _append_recent_locked(self, record: CleanupRecordStatus) -> None:
        self._recent.insert(0, record)
        if len(self._recent) > _RECENT_RESULTS_LIMIT:
            del self._recent[_RECENT_RESULTS_LIMIT:]

    def _is_local_storage(self, data: dict[str, Any], ctx: CachedLibraryContext) -> bool:
        storage = data.get("dest_storage")
        if not storage:
            dest_fileitem = data.get("dest_fileitem")
            if isinstance(dest_fileitem, dict):
                storage = dest_fileitem.get("storage")
        if not isinstance(storage, str) or not storage.strip():
            return False
        return storage.strip() in ctx.local_storage_ids

    @staticmethod
    def _deepest_configured_root(mp_dir: str, configured_roots: tuple[str, ...]) -> Optional[str]:
        best: Optional[str] = None
        best_depth = -1
        for root in configured_roots:
            norm = normalize_posix_path(root)
            if norm and is_subpath(mp_dir, norm):
                depth = len(path_parts(norm))
                if depth > best_depth:
                    best_depth = depth
                    best = norm
        return best

    @staticmethod
    def _matches_unresolved_multi_root(
        mp_dir: str,
        ctx: CachedLibraryContext,
    ) -> tuple[bool, Optional[str]]:
        """
        判断 mp_dir 是否落在某个多根目录库的未确定映射候选或同路径根目录之下。
        """
        multi_root_keys: set[tuple[str, str]] = set()
        for server_name, libraries in ctx.libraries_by_server.items():
            for lib in libraries:
                if not lib.is_multi_root:
                    continue
                for loc in lib.locations:
                    multi_root_keys.add((server_name, normalize_posix_path(loc)))

        best_root: Optional[str] = None
        best_depth = -1
        matched = False
        for unresolved in ctx.unresolved_mappings:
            key = (unresolved.server_name, normalize_posix_path(unresolved.plex_root))
            if key not in multi_root_keys:
                continue
            for candidate in unresolved.candidates:
                norm_cand = normalize_posix_path(candidate)
                if norm_cand and is_subpath(mp_dir, norm_cand):
                    matched = True
                    depth = len(path_parts(norm_cand))
                    if depth > best_depth:
                        best_depth = depth
                        best_root = norm_cand
            plex_root = normalize_posix_path(unresolved.plex_root)
            if plex_root and is_subpath(mp_dir, plex_root):
                matched = True
                depth = len(path_parts(plex_root))
                if depth > best_depth:
                    best_depth = depth
                    best_root = plex_root
        return matched, best_root

    def _resolve_targets_from_context(
        self,
        mp_dir: str,
        ctx: CachedLibraryContext,
    ) -> tuple[bool, Optional[str], list[CleanupTargetInfo], bool]:
        """
        按缓存快照评估 mp_dir 是否需要补回及其目标 Plex 媒体库列表。

        返回 `(should_recreate, mp_root, targets, needs_target_refresh)`。
        """
        if not ctx.servers:
            return False, None, [], False

        any_unsynced = any(server.libraries_synced_at is None for server in ctx.servers)
        matches = match_mp_path_to_libraries(
            mp_dir,
            libraries_by_server=ctx.libraries_by_server,
            resolved_mappings=list(ctx.resolved_mappings),
        )

        # 去重聚合全部命中的 Plex 媒体库目标。
        targets: list[CleanupTargetInfo] = []
        seen_target_keys: set[tuple[str, str, str]] = set()
        best_mp_root: Optional[str] = None
        best_root_depth = -1
        has_multi_root_match = False

        for match in matches:
            if match.is_multi_root:
                has_multi_root_match = True
            depth = len(path_parts(match.mp_root))
            if depth > best_root_depth:
                best_root_depth = depth
                best_mp_root = match.mp_root
            tkey = (match.server_name, match.section_id, match.plex_path)
            if tkey not in seen_target_keys:
                seen_target_keys.add(tkey)
                targets.append(
                    CleanupTargetInfo(
                        server_name=match.server_name,
                        section_id=match.section_id,
                        section_type=match.section_type,
                        plex_dir=match.plex_path,
                    )
                )

        unresolved_multi_hit, unresolved_root = self._matches_unresolved_multi_root(mp_dir, ctx)

        if has_multi_root_match:
            return True, best_mp_root, targets, any_unsynced or unresolved_multi_hit

        if any_unsynced:
            # 尚有 Plex 服务器的目录未拉取过：保守照补，待同步完成后再核对收尾。
            fallback_root = best_mp_root or self._deepest_configured_root(mp_dir, ctx.configured_local_roots)
            return True, fallback_root, targets, True

        if unresolved_multi_hit:
            fallback_root = unresolved_root or best_mp_root or self._deepest_configured_root(
                mp_dir, ctx.configured_local_roots
            )
            return True, fallback_root, targets, True

        # 全部服务器均已同步且该目录明确属于单根目录库或不在任何多根目录库内：不补。
        return False, None, [], False

    def plan_event(self, event_data: Any) -> Optional[RecreationPlan]:
        """
        纯内存判断 HistoryDeleted 事件是否需要进入磁盘补回流程（零磁盘与网络 I/O）。
        """
        if not isinstance(event_data, dict):
            return None
        with self._lock:
            if not self._active:
                return None
            ctx = self._context
            has_pending = bool(self._pending)

        status = event_data.get("destination_status")
        if status not in _ELIGIBLE_DEST_STATUSES:
            return None

        raw_dest = event_data.get("dest")
        if not isinstance(raw_dest, str) or not raw_dest.strip():
            return None

        if not self._is_local_storage(event_data, ctx):
            return None

        dest_fileitem = event_data.get("dest_fileitem")
        is_dir_target = (
            (isinstance(dest_fileitem, dict) and dest_fileitem.get("type") == "dir")
            or raw_dest.strip().endswith("/")
        )
        target_path = normalize_posix_path(raw_dest)
        if not target_path or target_path == "/":
            return None

        mp_dir = target_path if is_dir_target else _parent_posix(target_path)
        if not mp_dir or mp_dir == "/":
            return None

        should_recreate, mp_root, targets, needs_refresh = self._resolve_targets_from_context(mp_dir, ctx)
        if not should_recreate and not has_pending:
            return None

        return RecreationPlan(
            target_path=target_path,
            is_dir_target=is_dir_target,
            mp_dir=mp_dir,
            mp_root=mp_root,
            targets=tuple(targets),
            needs_target_refresh=needs_refresh,
            should_recreate_self=should_recreate,
        )

    def _propagate_created_ancestors_locked(self, newly_created: list[str]) -> None:
        """
        将本次新建的祖先层同步登记到所有位于该祖先之下的未收尾记录中，
        确保多季同时删除后无论哪一季后收尾都能把剧集根目录清理干净。
        """
        if not newly_created:
            return
        for entry in self._pending.values():
            added = False
            for directory in newly_created:
                if not is_subpath(entry.mp_dir, directory):
                    continue
                if entry.mp_root and not is_subpath(directory, entry.mp_root):
                    continue
                if directory not in entry.created_dirs:
                    entry.created_dirs.append(directory)
                    added = True
            if added:
                entry.created_dirs = _sort_inner_to_outer(entry.created_dirs)

    def execute_plan_on_fs_thread(self, plan: RecreationPlan) -> bool:
        """
        在插件专属单线程中执行磁盘检查、补建缺失目录、重补已消失的未收尾目录并落盘。

        返回 True 表示有新建或重补的待收尾目录需要立刻唤醒后台收尾循环。
        """
        now = self._clock()
        changed = False
        all_newly_created: list[str] = []

        if plan.should_recreate_self:
            target_missing = not os.path.lexists(plan.target_path)
            dir_missing = target_missing if plan.is_dir_target else (target_missing and not os.path.lexists(plan.mp_dir))
            if dir_missing:
                created = mkdir_recording_created(plan.mp_dir, stop_at=plan.mp_root)
                if created:
                    all_newly_created.extend(created)
                    with self._lock:
                        existing = self._pending.get(plan.mp_dir)
                        if existing is None:
                            self._pending[plan.mp_dir] = _PendingEntry(
                                mp_dir=plan.mp_dir,
                                mp_root=plan.mp_root,
                                created_dirs=created,
                                state="pending",
                                created_at=now,
                                updated_at=now,
                                targets=[t.model_copy(deep=True) for t in plan.targets],
                                needs_target_refresh=plan.needs_target_refresh,
                                generation=1,
                            )
                        else:
                            existing.created_dirs = _sort_inner_to_outer(existing.created_dirs + created)
                            existing.mp_root = existing.mp_root or plan.mp_root
                            existing.state = "pending"
                            existing.updated_at = now
                            existing.last_error = None
                            existing.generation += 1
                            existing.needs_target_refresh = existing.needs_target_refresh or plan.needs_target_refresh
                            if plan.targets:
                                existing.targets = [t.model_copy(deep=True) for t in plan.targets]
                            else:
                                for target in existing.targets:
                                    target.scan_sent = False
                                    target.confirmed_gone = False
                                    target.last_error = None
                        self._propagate_created_ancestors_locked(created)
                        changed = True
                    logger.info(
                        f"Cirvel 已补回被删目录以保护混合库 STRM：{plan.mp_dir}（新建 {len(created)} 层）"
                    )

        # 连同之前补过、还没收尾、现在又不见了的文件夹一并补回（如连删多季时后一季删掉整个剧目录）。
        with self._lock:
            pending_snapshot = list(self._pending.values())

        for entry in pending_snapshot:
            if entry.mp_dir == plan.mp_dir and changed:
                continue
            if os.path.lexists(entry.mp_dir):
                continue
            recreated = mkdir_recording_created(entry.mp_dir, stop_at=entry.mp_root)
            if not recreated:
                continue
            all_newly_created.extend(recreated)
            with self._lock:
                current = self._pending.get(entry.mp_dir)
                if current is not None:
                    current.created_dirs = _sort_inner_to_outer(current.created_dirs + recreated)
                    current.state = "pending"
                    current.updated_at = now
                    current.last_error = None
                    current.generation += 1
                    for target in current.targets:
                        target.scan_sent = False
                        target.confirmed_gone = False
                        target.last_error = None
                    self._propagate_created_ancestors_locked(recreated)
                    changed = True
            logger.info(f"Cirvel 同步重补未收尾空目录：{entry.mp_dir}")

        if all_newly_created:
            with self._lock:
                self._propagate_created_ancestors_locked(all_newly_created)
                self._persist_pending_locked()

        if changed:
            self._wake_worker()
        return changed

    def _rmdir_on_fs_thread(
        self,
        mp_dir: str,
        expected_generation: int,
        outcome: str,
        detail: Optional[str] = None,
    ) -> bool:
        """
        在专用单线程上由内向外仅删除由插件创建的空目录；目录内有其他文件时 rmdir 失败即保留。
        """
        with self._lock:
            entry = self._pending.get(mp_dir)
            if entry is None or entry.generation != expected_generation:
                return False
            created_dirs = _sort_inner_to_outer(entry.created_dirs)
            mp_root = entry.mp_root

        removed: list[str] = []
        kept_reason: Optional[str] = detail
        for directory in created_dirs:
            if not directory or directory == "/":
                continue
            if mp_root and not is_subpath(directory, mp_root):
                continue
            if not os.path.lexists(directory):
                continue
            try:
                os.rmdir(directory)
                removed.append(directory)
            except OSError as exc:
                # 目录非空（例如其他季仍在或用户放了新文件）时停止向上删除并保留。
                kept_reason = f"保留非空目录 {directory}（{exc.strerror or exc}）"
                break

        now = self._clock()
        with self._lock:
            current = self._pending.get(mp_dir)
            if current is None or current.generation != expected_generation:
                return False
            del self._pending[mp_dir]
            self._append_recent_locked(
                CleanupRecordStatus(
                    mp_dir=mp_dir,
                    outcome=outcome,
                    removed_dirs=removed,
                    finished_at=now,
                    detail=kept_reason,
                )
            )
            self._persist_pending_locked()
        logger.info(f"Cirvel 空目录收尾完成：{mp_dir}，已删 {len(removed)} 层（{outcome}）")
        return True

    def _run_on_fs_thread(self, fn: Callable[[], Any]) -> Any:
        executor = self.fs_executor
        if executor is not None:
            return executor.submit(fn).result()
        return fn()

    def _check_disk_state_on_fs_thread(self, mp_dir: str, created_dirs: list[str]) -> tuple[bool, bool]:
        """
        返回 `(any_created_exists, mp_dir_has_real_files)`。
        """
        any_exists = any(os.path.lexists(d) for d in created_dirs)
        if not os.path.isdir(mp_dir):
            return any_exists, False
        has_files = False
        try:
            with os.scandir(mp_dir) as it:
                for entry in it:
                    # 只要最内层补回目录本身出现了任何文件或非待收尾子项，即视为已有新内容。
                    entry_path = normalize_posix_path(entry.path)
                    with self._lock:
                        is_pending_child = entry_path in self._pending
                    if not is_pending_child:
                        has_files = True
                        break
        except OSError:
            pass
        return any_exists, has_files

    def process_pending_once(
        self,
        endpoints_by_name: dict[str, PlexServerEndpoint],
        *,
        include_stuck: bool = False,
    ) -> bool:
        """
        在后台工作线程中推进所有待收尾空目录一次：刷新目标、发局部扫描、轮询 Plex 并执行收尾 rmdir。

        返回 True 表示仍有活跃的 pending 条目需要较快继续轮询。
        """
        with self._lock:
            ctx = self._context
            entries = [
                entry
                for entry in self._pending.values()
                if include_stuck or entry.state == "pending"
            ]

        if not entries:
            return False

        now = self._clock()
        for entry in entries:
            with self._lock:
                live = self._pending.get(entry.mp_dir)
                if live is None:
                    continue
                generation = live.generation
                created_dirs = list(live.created_dirs)

            # 先在磁盘单线程核对目录是否还在。
            any_exists, has_real_files = self._run_on_fs_thread(
                lambda d=entry.mp_dir, dirs=created_dirs: self._check_disk_state_on_fs_thread(d, dirs)
            )
            if not any_exists:
                with self._lock:
                    live = self._pending.get(entry.mp_dir)
                    if live is not None and live.generation == generation:
                        del self._pending[entry.mp_dir]
                        self._append_recent_locked(
                            CleanupRecordStatus(
                                mp_dir=entry.mp_dir,
                                outcome="already_gone",
                                removed_dirs=[],
                                finished_at=now,
                                detail="补回的目录已不存在",
                            )
                        )
                        self._persist_pending_locked()
                continue

            # 若补回时部分服务器尚未拉取过目录或未完成映射，这里按最新快照重新解析目标。
            with self._lock:
                live = self._pending.get(entry.mp_dir)
                if live is None or live.generation != generation:
                    continue
                need_refresh = live.needs_target_refresh or not live.targets

            if need_refresh:
                self._refresh_entry_targets(entry.mp_dir, generation, ctx)

            with self._lock:
                live = self._pending.get(entry.mp_dir)
                if live is None or live.generation != generation:
                    continue
                targets = [t.model_copy(deep=True) for t in live.targets]
                needs_target_refresh = live.needs_target_refresh
                created_at = live.created_at

            # 若全部服务器均已同步且无歧义，确认该目录根本不属于任何 Plex 媒体库（启动前保守补回的非库目录），可安全清理自建空目录。
            if not targets:
                if not needs_target_refresh and ctx.servers and all(s.libraries_synced_at is not None for s in ctx.servers):
                    self._run_on_fs_thread(
                        lambda d=entry.mp_dir, g=generation: self._rmdir_on_fs_thread(
                            d, g, "outside_plex", "同步完成后确认不属于任何 Plex 媒体库"
                        )
                    )
                    continue
                reason = self._unresolved_reason(entry.mp_dir, ctx)
                self._update_entry_progress(
                    entry.mp_dir,
                    generation,
                    targets=[],
                    last_error=reason,
                    now=self._clock(),
                    force_stuck=(self._clock() - created_at >= self._stuck_after_seconds),
                )
                continue

            # 逐个目标执行局部扫描并检查是否仍有未标记 deletedAt 的本地版本。
            all_confirmed = not needs_target_refresh
            last_error: Optional[str] = None
            updated_targets: list[CleanupTargetInfo] = []

            for target in targets:
                endpoint = endpoints_by_name.get(target.server_name)
                if endpoint is None:
                    target.last_error = f"Plex 服务器「{target.server_name}」当前未启用或配置缺失"
                    last_error = target.last_error
                    all_confirmed = False
                    updated_targets.append(target)
                    continue

                if not target.confirmed_gone:
                    should_scan = (
                        not target.scan_sent
                        or (
                            target.scan_attempts < self._max_scan_attempts
                            and target.last_scan_at is not None
                            and (self._clock() - target.last_scan_at) >= self._rescan_interval_seconds
                        )
                    )
                    if should_scan:
                        try:
                            self._client.refresh_section_path(endpoint, target.section_id, target.plex_dir)
                            target.scan_sent = True
                            target.last_scan_at = self._clock()
                            target.scan_attempts += 1
                            target.last_error = None
                        except PlexClientError as exc:
                            target.last_error = str(exc)
                            last_error = target.last_error
                            all_confirmed = False
                            updated_targets.append(target)
                            continue

                    try:
                        still_present = self._client.has_active_local_media(
                            endpoint,
                            target.section_id,
                            target.section_type,
                            target.plex_dir,
                        )
                    except PlexClientError as exc:
                        # 查询 Plex 失败绝不当作本地版本已消失。
                        target.last_error = str(exc)
                        last_error = target.last_error
                        all_confirmed = False
                    else:
                        target.last_error = None
                        if not still_present:
                            target.confirmed_gone = True
                        else:
                            all_confirmed = False
                updated_targets.append(target)

            if all_confirmed:
                self._run_on_fs_thread(
                    lambda d=entry.mp_dir, g=generation: self._rmdir_on_fs_thread(
                        d, g, "cleaned", None
                    )
                )
                continue

            # 若补回目录内已出现新文件（例如用户重新整理了影片进来），无需继续等待，直接退出队列并保留目录。
            if has_real_files and (self._clock() - created_at) >= 5.0:
                with self._lock:
                    live = self._pending.get(entry.mp_dir)
                    if live is not None and live.generation == generation:
                        del self._pending[entry.mp_dir]
                        self._append_recent_locked(
                            CleanupRecordStatus(
                                mp_dir=entry.mp_dir,
                                outcome="retained_non_empty",
                                removed_dirs=[],
                                finished_at=self._clock(),
                                detail="目录内已有其他文件，停止等待并保留目录",
                            )
                        )
                        self._persist_pending_locked()
                continue

            now_ts = self._clock()
            stuck = (now_ts - created_at) >= self._stuck_after_seconds
            if not last_error:
                if needs_target_refresh:
                    last_error = self._unresolved_reason(entry.mp_dir, ctx)
                elif stuck:
                    last_error = "等待超时，Plex 中仍存在该目录的本地版本或尚未完成扫描，已保留空文件夹"
            self._update_entry_progress(
                entry.mp_dir,
                generation,
                targets=updated_targets,
                last_error=last_error,
                now=now_ts,
                force_stuck=stuck,
            )

        return self.has_active_pending()

    def _refresh_entry_targets(
        self,
        mp_dir: str,
        expected_generation: int,
        ctx: CachedLibraryContext,
    ) -> None:
        if not ctx.servers:
            return
        any_unsynced = any(server.libraries_synced_at is None for server in ctx.servers)
        matches = match_mp_path_to_libraries(
            mp_dir,
            libraries_by_server=ctx.libraries_by_server,
            resolved_mappings=list(ctx.resolved_mappings),
        )
        unresolved_hit, _ = self._matches_unresolved_multi_root(mp_dir, ctx)

        with self._lock:
            live = self._pending.get(mp_dir)
            if live is None or live.generation != expected_generation:
                return
            existing_by_key = {
                (t.server_name, t.section_id, t.plex_dir): t
                for t in live.targets
            }
            merged: list[CleanupTargetInfo] = []
            seen: set[tuple[str, str, str]] = set()
            best_root = live.mp_root
            best_depth = len(path_parts(best_root)) if best_root else -1

            for match in matches:
                depth = len(path_parts(match.mp_root))
                if depth > best_depth:
                    best_depth = depth
                    best_root = match.mp_root
                tkey = (match.server_name, match.section_id, match.plex_path)
                if tkey in seen:
                    continue
                seen.add(tkey)
                if tkey in existing_by_key:
                    merged.append(existing_by_key[tkey])
                else:
                    merged.append(
                        CleanupTargetInfo(
                            server_name=match.server_name,
                            section_id=match.section_id,
                            section_type=match.section_type,
                            plex_dir=match.plex_path,
                        )
                    )

            live.targets = merged
            live.mp_root = best_root
            live.needs_target_refresh = any_unsynced or unresolved_hit
            live.updated_at = self._clock()
            self._persist_pending_locked()

    @staticmethod
    def _unresolved_reason(mp_dir: str, ctx: CachedLibraryContext) -> str:
        if not ctx.servers:
            return "未发现启用的 Plex 媒体服务器，保留空文件夹"
        unsynced = [s.name for s in ctx.servers if s.libraries_synced_at is None]
        if unsynced:
            return f"Plex 服务器（{'、'.join(unsynced)}）尚未完成媒体库目录同步，保留空文件夹等待重试"
        for item in ctx.unresolved_mappings:
            if item.candidates and any(is_subpath(mp_dir, c) for c in item.candidates):
                if item.reason == "multiple_candidates":
                    return f"目录映射存在多个候选（{item.server_name}: {item.plex_root}），无法自动确认，已保留空文件夹"
                return f"目录映射尚未自动确认（{item.server_name}: {item.plex_root}，{item.reason}），已保留空文件夹"
            if is_subpath(mp_dir, item.plex_root):
                return f"目录映射尚未确认（{item.server_name}: {item.plex_root}），已保留空文件夹"
        return "目录与 Plex 媒体库路径尚未对上，已保留空文件夹"

    def _update_entry_progress(
        self,
        mp_dir: str,
        expected_generation: int,
        *,
        targets: list[CleanupTargetInfo],
        last_error: Optional[str],
        now: float,
        force_stuck: bool,
    ) -> None:
        with self._lock:
            live = self._pending.get(mp_dir)
            if live is None or live.generation != expected_generation:
                return
            live.targets = targets
            live.attempts += 1
            live.updated_at = now
            live.last_error = last_error
            if force_stuck:
                live.state = "stuck"
            self._persist_pending_locked()

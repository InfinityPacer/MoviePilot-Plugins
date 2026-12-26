"""
MoviePilot 整理历史删除后保护混合库 STRM 的核心逻辑。

不推算两边目录对应，仅在确认所有启用的 Plex 均无多目录媒体库时才跳过补文件夹。
补目录与 rmdir 在插件独立单线程串行执行，事件入口无锁且不等待数据库写入。
后台按路径末尾「文件夹名加文件名」每库每轮只读一次定位被删文件，找到后仅跟踪对应条目。
"""

from __future__ import annotations

import os
import threading
import time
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

# 仅在删除已执行或部分失败时补回缺失文件夹；not_requested 与 already_missing 绝不补回。
_ELIGIBLE_DEST_STATUSES = frozenset({"deleted", "failed"})
_MAX_FALLBACK_CREATE_DEPTH = 4


def supports_history_deleted_dest() -> bool:
    """检查当前 MoviePilot 宿主的 HistoryDeletedEventData 是否包含目标路径字段。"""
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


@dataclass(frozen=True, slots=True)
class DeletedTarget:
    mp_path: str
    is_dir: bool = False


@dataclass(slots=True)
class TrackedPlexFolder:
    server_name: str
    section_id: str
    plex_dir: str
    watched_rating_keys: tuple[str, ...]
    watched_parts: frozenset[str]
    scan_sent: bool = False
    confirmed_gone: bool = False
    last_error: Optional[str] = None


def match_part_to_deleted_target(
    part_file: str,
    *,
    section_type: str,
    locations: list[str],
    target: DeletedTarget,
) -> Optional[str]:
    """按路径末尾的文件夹名加文件名（剧集按剧、季、文件三级）匹配 Plex 路径并返回所在文件夹。"""
    p_parts, mp_parts = _parts(part_file), _parts(target.mp_path)
    if not p_parts or not mp_parts:
        return None

    rel_depths = [len(p_parts) - len(_parts(loc)) for loc in locations if _is_descendant(part_file, loc)]
    rel_depth = min(rel_depths) if rel_depths else len(p_parts)

    if not target.is_dir:
        if p_parts[-1] != mp_parts[-1]:
            return None
        desired = 3 if (section_type in {"show", "artist", "music"} and rel_depth >= 3 and len(mp_parts) >= 3) else 2
        count = min(desired, len(p_parts), len(mp_parts))
        return _parent(part_file) if p_parts[-count:] == mp_parts[-count:] else None

    # 原盘目录目标跳过 .strm 文件，只匹配库根目录之下的实体媒体父目录段。
    if part_file.lower().endswith(".strm") or len(p_parts) < 2:
        return None
    dir_parts = p_parts[:-1]
    needle = mp_parts[-(2 if section_type in {"show", "artist", "music"} and len(mp_parts) >= 2 else 1) :]
    min_start = max((len(_parts(loc)) for loc in locations if _is_descendant(part_file, loc)), default=0)
    for idx in range(len(dir_parts) - len(needle), min_start - 1, -1):
        if dir_parts[idx : idx + len(needle)] == needle:
            return ("/" if part_file.startswith("/") else "") + "/".join(dir_parts[: idx + len(needle)])
    return None


@dataclass(slots=True)
class _PendingEntry:
    mp_dir: str
    mp_root: Optional[str]
    created_dirs: list[str]
    deleted_files: list[DeletedTarget]
    state: str
    created_at: float
    wait_since: float
    last_error: Optional[str] = None
    located_servers: set[str] = field(default_factory=set)
    tracked_folders: list[TrackedPlexFolder] = field(default_factory=list)
    generation: int = 1

    def is_fully_located(self, server_names: set[str]) -> bool:
        return bool(server_names) and server_names.issubset(self.located_servers)

    def to_schema(self) -> PendingCleanupStatus:
        return PendingCleanupStatus(
            mp_dir=self.mp_dir,
            created_dirs=list(self.created_dirs),
            state="stuck" if self.state == "stuck" else "pending",
            created_at=self.created_at,
            last_error=self.last_error,
        )

    def to_persisted(self) -> dict[str, Any]:
        return {
            "mp_dir": self.mp_dir,
            "mp_root": self.mp_root,
            "created_dirs": list(self.created_dirs),
            "deleted_files": [{"mp_path": t.mp_path, "is_dir": t.is_dir} for t in self.deleted_files],
            "state": "stuck" if self.state == "stuck" else "pending",
            "created_at": self.created_at,
            "last_error": self.last_error,
        }

    @classmethod
    def from_persisted(cls, raw: dict[str, Any], *, now: float) -> Optional["_PendingEntry"]:
        mp_dir = normalize_posix_path(str(raw.get("mp_dir") or ""))
        if not mp_dir:
            return None
        raw_created = raw.get("created_dirs")
        created = _sort_inner_to_outer([x for x in raw_created if isinstance(x, str)]) if isinstance(raw_created, list) else []
        targets = [
            DeletedTarget(normalize_posix_path(str(item["mp_path"])), bool(item.get("is_dir")))
            for item in (raw.get("deleted_files") if isinstance(raw.get("deleted_files"), list) else [])
            if isinstance(item, dict) and normalize_posix_path(str(item.get("mp_path") or ""))
        ]
        raw_root = raw.get("mp_root")
        return cls(
            mp_dir=mp_dir,
            mp_root=normalize_posix_path(raw_root) if isinstance(raw_root, str) and raw_root else None,
            created_dirs=created or [mp_dir],
            deleted_files=targets or [DeletedTarget(mp_dir, is_dir=True)],
            state="pending",
            created_at=float(raw.get("created_at") or now),
            wait_since=now,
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
    """不可变媒体库概况快照，供事件入口无锁读取。"""

    servers: tuple[PlexServerStatus, ...] = ()
    configured_local_roots: tuple[str, ...] = ()
    local_storage_ids: frozenset[str] = field(default_factory=lambda: frozenset({"local"}))

    @property
    def should_protect(self) -> bool:
        """只有确认全部启用的 Plex 均无多目录媒体库时才不补文件夹。"""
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
    has_located_pending: bool
    has_unlocated_pending: bool
    needs_library_refresh: bool


class DeleteSyncManager:
    """管理 HistoryDeleted 补文件夹、持久化恢复、批量定位、单条目跟踪与安全 rmdir 收尾。"""

    def __init__(
        self,
        *,
        client: CirvelHttpClient,
        save_pending: Callable[[list[dict[str, Any]]], None],
        wake_worker: Callable[[], None],
        stuck_after_seconds: float = 120.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client = client
        self._save_pending = save_pending
        self._wake_worker = wake_worker
        self._stuck_after_seconds = max(5.0, float(stuck_after_seconds))
        self._clock = clock

        # _lock 仅保护内存状态，严禁在持锁期间做磁盘、网络或数据库 I/O。
        self._lock = threading.RLock()
        self._persist_lock = threading.Lock()
        self._context = CachedLibraryContext()
        self._active = False
        self._pending: dict[str, _PendingEntry] = {}
        self._pending_dirty = False
        self._persist_seq = 0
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
        self._context = context

    def load_pending(self, raw: object) -> None:
        now = self._clock()
        restored: dict[str, _PendingEntry] = {}
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    entry = _PendingEntry.from_persisted(item, now=now)
                    if entry is not None:
                        restored[entry.mp_dir] = entry
        with self._lock:
            self._pending = restored
            self._pending_dirty = False

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._pending)

    def pending_dirs(self) -> list[str]:
        with self._lock:
            return sorted(self._pending.keys())

    def get_status(self) -> DeleteSyncStatus:
        with self._lock:
            entries = sorted(self._pending.values(), key=lambda item: item.created_at)
            return DeleteSyncStatus(
                active=self._active,
                pending_cleanups=[e.to_schema() for e in entries if e.state != "stuck"],
                stuck_cleanups=[e.to_schema() for e in entries if e.state == "stuck"],
            )

    def _mark_dirty_locked(self) -> None:
        self._persist_seq += 1
        self._pending_dirty = True

    def flush_pending(self) -> None:
        """在内存锁之外写插件数据，避免慢数据库阻塞事件入口或磁盘补目录。"""
        with self._persist_lock:
            with self._lock:
                if not self._pending_dirty:
                    return
                seq = self._persist_seq
                payload = [e.to_persisted() for e in sorted(self._pending.values(), key=lambda x: x.created_at)]
            try:
                self._save_pending(payload)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 保存待清理空文件夹记录失败：{exc}")
                return
            with self._lock:
                if self._persist_seq == seq:
                    self._pending_dirty = False

    def plan_event(self, event_data: Any) -> Optional[RecreationPlan]:
        """主事件循环内无锁、零 I/O 判断是否需要补目录，兼容 dict 与 HistoryDeletedEventData。"""
        if not self._active:
            return None
        ctx = self._context
        if not ctx.should_protect:
            return None

        if isinstance(event_data, BaseModel):
            data = event_data.model_dump(mode="python")
        elif isinstance(event_data, Mapping):
            data = dict(event_data)
        else:
            return None

        if data.get("destination_status") not in _ELIGIBLE_DEST_STATUSES:
            return None
        raw_dest = data.get("dest")
        if not isinstance(raw_dest, str) or not raw_dest.strip():
            return None

        dest_item = data.get("dest_fileitem")
        storage = data.get("dest_storage")
        if not storage:
            storage = dest_item.get("storage") if isinstance(dest_item, Mapping) else getattr(dest_item, "storage", None)
        if not isinstance(storage, str) or storage.strip() not in ctx.local_storage_ids:
            return None

        item_type = dest_item.get("type") if isinstance(dest_item, Mapping) else getattr(dest_item, "type", None)
        is_dir = item_type == "dir" or raw_dest.strip().endswith("/")
        target_path = normalize_posix_path(raw_dest)
        mp_dir = target_path if is_dir else _parent(target_path)
        if not target_path or not mp_dir or mp_dir == "/":
            return None

        roots = [r for r in ctx.configured_local_roots if _is_descendant(mp_dir, r)]
        mp_root = max(roots, key=lambda r: len(_parts(r))) if roots else None
        return RecreationPlan(target_path=target_path, is_dir_target=is_dir, mp_dir=mp_dir, mp_root=mp_root)

    def _propagate_ancestors_locked(self, newly_created: list[str]) -> None:
        for entry in self._pending.values():
            extra = [
                d for d in newly_created
                if _is_descendant(entry.mp_dir, d, strict=False)
                and (not entry.mp_root or _is_descendant(d, entry.mp_root))
                and d not in entry.created_dirs
            ]
            if extra:
                entry.created_dirs = _sort_inner_to_outer(entry.created_dirs + extra)

    def execute_plan_on_fs_thread(self, plan: RecreationPlan) -> bool:
        """在专用单线程补回消失的文件夹，并一并补回同一部剧被连带删掉的未收尾季文件夹。"""
        target_missing = not os.path.lexists(plan.target_path)
        if not (target_missing if plan.is_dir_target else (target_missing and not os.path.lexists(plan.mp_dir))):
            return False

        created = mkdir_recording_created(plan.mp_dir, stop_at=plan.mp_root)
        if not created:
            return False

        now = self._clock()
        target_ref = DeletedTarget(plan.target_path, plan.is_dir_target)
        all_created = list(created)

        with self._lock:
            entry = self._pending.get(plan.mp_dir)
            if entry is None:
                self._pending[plan.mp_dir] = _PendingEntry(
                    mp_dir=plan.mp_dir,
                    mp_root=plan.mp_root,
                    created_dirs=created,
                    deleted_files=[target_ref],
                    state="pending",
                    created_at=now,
                    wait_since=now,
                )
            else:
                entry.created_dirs = _sort_inner_to_outer(entry.created_dirs + created)
                entry.mp_root = entry.mp_root or plan.mp_root
                if all(t.mp_path != target_ref.mp_path for t in entry.deleted_files):
                    entry.deleted_files.append(target_ref)
                entry.state, entry.wait_since, entry.last_error = "pending", now, None
                entry.located_servers.clear()
                entry.tracked_folders = []
                entry.generation += 1

            self._propagate_ancestors_locked(created)
            # 仅一并补回位于本次新建祖先（同一部剧目录）之下的未收尾季文件夹，别的剧与别的盘不动。
            siblings = [
                (e.mp_dir, e.mp_root)
                for e in self._pending.values()
                if e.mp_dir != plan.mp_dir and any(_is_descendant(e.mp_dir, anc) for anc in created)
            ]
            self._mark_dirty_locked()

        logger.info(f"Cirvel 已补回空文件夹以保护混合库 STRM：{plan.mp_dir}（新建 {len(created)} 层）")

        for sibling_dir, sibling_root in siblings:
            if os.path.lexists(sibling_dir):
                continue
            recreated = mkdir_recording_created(sibling_dir, stop_at=sibling_root)
            if not recreated:
                continue
            all_created.extend(recreated)
            with self._lock:
                sib = self._pending.get(sibling_dir)
                if sib is not None:
                    sib.created_dirs = _sort_inner_to_outer(sib.created_dirs + recreated)
                    sib.state, sib.wait_since, sib.last_error = "pending", now, None
                    sib.located_servers.clear()
                    sib.tracked_folders = []
                    sib.generation += 1
                    self._propagate_ancestors_locked(recreated)
                    self._mark_dirty_locked()
            logger.info(f"Cirvel 已一并补回同一部剧被连带删除的空季文件夹：{sibling_dir}")

        if len(all_created) > len(created):
            with self._lock:
                self._propagate_ancestors_locked(all_created)
                self._mark_dirty_locked()

        self._wake_worker()
        return True

    def _run_on_fs(self, fn: Callable[[], Any]) -> Any:
        executor = self.fs_executor
        return executor.submit(fn).result() if executor is not None else fn()

    def _rmdir_on_fs_thread(self, mp_dir: str, expected_gen: int) -> bool:
        with self._lock:
            entry = self._pending.get(mp_dir)
            if entry is None or entry.generation != expected_gen:
                return False
            dirs, mp_root = _sort_inner_to_outer(entry.created_dirs), entry.mp_root

        removed = 0
        for directory in dirs:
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

    def _live_entries_locked(self, active: list[tuple[str, int, list[DeletedTarget], frozenset[str]]]) -> list[_PendingEntry]:
        out: list[_PendingEntry] = []
        for mp_dir, gen, _, _ in active:
            live = self._pending.get(mp_dir)
            if live is not None and live.generation == gen:
                out.append(live)
        return out

    def _locate_batch(
        self,
        unlocated: list[tuple[str, int, list[DeletedTarget], frozenset[str]]],
        ctx: CachedLibraryContext,
        endpoints: dict[str, PlexServerEndpoint],
    ) -> bool:
        """对未定位记录，每个尚待检查的多目录库只读一次，再对命中条目批量 checkFiles=1 排除完好副本。"""
        if not ctx.servers:
            with self._lock:
                for mp_dir, gen, _, _ in unlocated:
                    live = self._pending.get(mp_dir)
                    if live is not None and live.generation == gen:
                        live.last_error = "当前没有启用的 Plex 服务器，无法确认是否可以清理空文件夹"
            return True

        server_names = {s.name for s in ctx.servers}
        unsynced = {s.name for s in ctx.servers if s.libraries_synced_at is None or s.libraries_error is not None}
        missing_ep = {s.name for s in ctx.servers if s.name not in unsynced and s.name not in endpoints}
        needed_servers = {
            name for _d, _g, _t, done in unlocated for name in (server_names - done)
        }
        server_errors: dict[str, str] = {}
        raw_matches: dict[tuple[str, str, str], list[tuple[ActivePlexPart, str, bool]]] = {}
        section_cache: dict[tuple[str, str], list[ActivePlexPart]] = {}

        for srv_name, lib in ctx.multi_root_libraries():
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

            section_cache[(srv_name, lib.id)] = parts
            by_name: dict[str, list[ActivePlexPart]] = {}
            non_strm: list[ActivePlexPart] = []
            for p in parts:
                by_name.setdefault(PurePosixPath(p.part_file).name, []).append(p)
                if not p.part_file.lower().endswith(".strm"):
                    non_strm.append(p)

            for mp_dir, _gen, targets, done in unlocated:
                if srv_name in done:
                    continue
                hits = [
                    (p, matched, t.is_dir)
                    for t in targets
                    for p in (non_strm if t.is_dir else by_name.get(PurePosixPath(t.mp_path).name, ()))
                    if (matched := match_part_to_deleted_target(p.part_file, section_type=lib.type, locations=lib.locations, target=t))
                ]
                if hits:
                    raw_matches[(mp_dir, srv_name, lib.id)] = hits

        keys_by_srv: dict[str, set[str]] = {}
        for (_dir, srv_name, _sec), hits in raw_matches.items():
            keys_by_srv.setdefault(srv_name, set()).update(p.rating_key for p, _, _ in hits)

        checked_by_srv: dict[str, dict[str, list[ActivePlexPart]]] = {}
        for srv_name, rkeys in keys_by_srv.items():
            ep = endpoints.get(srv_name)
            if ep is None:
                missing_ep.add(srv_name)
                continue
            try:
                checked_by_srv[srv_name] = self._client.fetch_metadata_active_parts(ep, sorted(rkeys), check_files=True)
            except PlexClientError as exc:
                server_errors.setdefault(srv_name, f"核对 Plex「{srv_name}」文件状态失败：{exc}")

        clean_servers = (needed_servers - unsynced - missing_ep - set(server_errors))
        reason = (
            f"尚未获取到 Plex（{'、'.join(sorted(unsynced))}）的媒体库列表，恢复后会自动继续"
            if unsynced
            else f"Plex（{'、'.join(sorted(missing_ep))}）当前不可用，恢复后会自动继续"
            if missing_ep
            else next(iter(server_errors.values()), None)
        )

        discovered: dict[str, list[TrackedPlexFolder]] = {mp_dir: [] for mp_dir, _, _, _ in unlocated}
        for (mp_dir, srv_name, sec_id), hits in raw_matches.items():
            if srv_name not in checked_by_srv:
                continue
            checked_map = checked_by_srv[srv_name]
            sec_parts = section_cache.get((srv_name, sec_id), ())
            confirmed_dirs: dict[str, bool] = {}
            for part, matched_dir, is_dir_target in hits:
                cur = [cp for cp in checked_map.get(part.rating_key, ()) if cp.part_file == part.part_file]
                # 刚已被 Plex 摘除、或 Plex 确认磁盘上仍存在（另一目录里的同名副本）均跳过。
                if not cur or all(cp.exists is True for cp in cur):
                    continue
                confirmed_dirs[matched_dir] = confirmed_dirs.get(matched_dir, False) or is_dir_target

            for plex_dir, is_dir_target in confirmed_dirs.items():
                matched_parts = [
                    p for p in sec_parts
                    if not p.part_file.lower().endswith(".strm")
                    and (_is_descendant(p.part_file, plex_dir, strict=False) if is_dir_target else p.plex_dir == plex_dir)
                ]
                if matched_parts:
                    discovered[mp_dir].append(
                        TrackedPlexFolder(
                            server_name=srv_name,
                            section_id=sec_id,
                            plex_dir=plex_dir,
                            watched_rating_keys=tuple(sorted({p.rating_key for p in matched_parts})),
                            watched_parts=frozenset(p.part_file for p in matched_parts),
                        )
                    )

        with self._lock:
            for mp_dir, gen, _targets, _done in unlocated:
                live = self._pending.get(mp_dir)
                if live is None or live.generation != gen:
                    continue
                existing = {(tf.server_name, tf.section_id, tf.plex_dir) for tf in live.tracked_folders}
                for tf in discovered.get(mp_dir, ()):
                    if (tf.server_name, tf.section_id, tf.plex_dir) not in existing:
                        live.tracked_folders.append(tf)
                        existing.add((tf.server_name, tf.section_id, tf.plex_dir))
                live.located_servers.update(clean_servers)
                live.last_error = None if live.is_fully_located(server_names) else reason

        return bool(unsynced)

    def process_pending_once(
        self,
        endpoints_by_name: dict[str, PlexServerEndpoint],
        *,
        include_stuck: bool = False,
    ) -> ProcessRoundSummary:
        """推进待清理空文件夹一轮：落盘、批量定位、局部扫描、按条目编号确认，再安全 rmdir。"""
        self.flush_pending()

        ctx = self._context
        server_names = {s.name for s in ctx.servers}
        with self._lock:
            snapshot = [
                (e.mp_dir, e.generation, list(e.deleted_files), frozenset(e.located_servers))
                for e in self._pending.values()
                if include_stuck or e.state == "pending"
            ]
        if not snapshot:
            return ProcessRoundSummary(False, False, False)

        # 仅当被删文件本身重新出现（如重新整理回原位）才退出等待；空文件夹中途消失不算处理完。
        active: list[tuple[str, int, list[DeletedTarget], frozenset[str]]] = []
        for mp_dir, gen, targets, done_srvs in snapshot:
            reappeared = self._run_on_fs(
                lambda ts=targets: any(not t.is_dir and os.path.lexists(t.mp_path) for t in ts)
            )
            if reappeared:
                with self._lock:
                    live = self._pending.get(mp_dir)
                    if live is not None and live.generation == gen:
                        del self._pending[mp_dir]
                        self._mark_dirty_locked()
                logger.info(f"Cirvel 检测到原位置已有新文件，保留文件夹并结束等待：{mp_dir}")
            else:
                active.append((mp_dir, gen, targets, done_srvs))

        unlocated = [(d, g, t, done) for d, g, t, done in active if not server_names or not server_names.issubset(done)]
        needs_lib_refresh = self._locate_batch(unlocated, ctx, endpoints_by_name) if unlocated else False

        # 统一发送本批全部尚未扫描的局部刷新，不阻塞后续条目。
        with self._lock:
            scan_tasks = list(
                dict.fromkeys(
                    (tf.server_name, tf.section_id, tf.plex_dir)
                    for live in self._live_entries_locked(active)
                    for tf in live.tracked_folders
                    if not tf.confirmed_gone and not tf.scan_sent
                )
            )
        scan_err: dict[tuple[str, str, str], Optional[str]] = {}
        for srv_name, sec_id, plex_dir in scan_tasks:
            ep = endpoints_by_name.get(srv_name)
            if ep is None:
                scan_err[(srv_name, sec_id, plex_dir)] = f"Plex「{srv_name}」当前不可用"
                continue
            try:
                self._client.refresh_section_path(ep, sec_id, plex_dir)
                scan_err[(srv_name, sec_id, plex_dir)] = None
            except PlexClientError as exc:
                scan_err[(srv_name, sec_id, plex_dir)] = f"通知 Plex「{srv_name}」局部扫描失败：{exc}"

        scan_now = self._clock()
        with self._lock:
            watch_keys: dict[str, set[str]] = {}
            for live in self._live_entries_locked(active):
                for tf in live.tracked_folders:
                    skey = (tf.server_name, tf.section_id, tf.plex_dir)
                    if skey in scan_err:
                        if scan_err[skey] is None:
                            tf.scan_sent, tf.last_error = True, None
                            # 刚发出局部扫描后给予新的等待窗口，服务恢复后 2 秒内即可确认收尾。
                            live.wait_since = scan_now
                            if live.state == "stuck":
                                live.state = "pending"
                                self._mark_dirty_locked()
                        else:
                            tf.last_error = scan_err[skey]
                    if not tf.confirmed_gone and tf.scan_sent:
                        watch_keys.setdefault(tf.server_name, set()).update(tf.watched_rating_keys)

        watch_data: dict[str, dict[str, list[ActivePlexPart]]] = {}
        watch_err: dict[str, str] = {}
        for srv_name, rkeys in watch_keys.items():
            ep = endpoints_by_name.get(srv_name)
            if ep is None:
                watch_err[srv_name] = f"Plex「{srv_name}」当前不可用"
                continue
            try:
                watch_data[srv_name] = self._client.fetch_metadata_active_parts(ep, sorted(rkeys), check_files=False)
            except PlexClientError as exc:
                watch_err[srv_name] = f"查询 Plex「{srv_name}」条目失败：{exc}"

        ready_to_clean: list[tuple[str, int]] = []
        now = self._clock()
        with self._lock:
            for live in self._live_entries_locked(active):
                err = live.last_error
                for tf in live.tracked_folders:
                    if tf.confirmed_gone:
                        continue
                    if not tf.scan_sent:
                        err = tf.last_error or err
                        continue
                    if tf.server_name in watch_err:
                        tf.last_error = watch_err[tf.server_name]
                        err = tf.last_error
                        continue
                    active_map = watch_data.get(tf.server_name, {})
                    still = any(
                        p.part_file in tf.watched_parts
                        for rk in tf.watched_rating_keys
                        for p in active_map.get(rk, ())
                    )
                    tf.confirmed_gone = not still
                    tf.last_error = None

                if live.is_fully_located(server_names) and all(tf.confirmed_gone for tf in live.tracked_folders):
                    ready_to_clean.append((live.mp_dir, live.generation))
                    continue
                if now - live.wait_since >= self._stuck_after_seconds:
                    if live.state != "stuck":
                        live.state = "stuck"
                        self._mark_dirty_locked()
                    err = err or "等待较久仍未确认 Plex 已移除本地版本，已安全保留空文件夹"
                if live.last_error != err:
                    live.last_error = err
                    self._mark_dirty_locked()

        for mp_dir, gen in ready_to_clean:
            self._run_on_fs(lambda d=mp_dir, g=gen: self._rmdir_on_fs_thread(d, g))

        self.flush_pending()

        with self._lock:
            has_located = any(e.state == "pending" and e.is_fully_located(server_names) for e in self._pending.values())
            has_unlocated = any(e.state == "pending" and not e.is_fully_located(server_names) for e in self._pending.values())
        return ProcessRoundSummary(has_located, has_unlocated, needs_lib_refresh)

"""
MoviePilot 整理历史删除后保护混合库 STRM 与触发 Plex 局部扫描的核心逻辑。

不推算两边目录对应，仅在确认所有启用的 Plex 均无多目录电影/剧集库时跳过补文件夹；
只要本地媒体库文件删除成功，无论是否补文件夹、单集还是单目录库，均按电影或剧集类型
分别在对应媒体库中查找并发送局部扫描。
补文件夹在插件专属单线程串行执行，事件入口无锁且不等待数据库写入；后台线程负责按末尾文件夹名
建索引查库、发局部扫描、确认扫描完成与收尾 rmdir，避免坏挂载点拖住好盘补文件夹。
找到过本地登记且全部确认消失时立即 rmdir；找到过但未全部消失时，在扫描成功发出满 2 分钟、
相关 Plex 已结束扫描且之后又成功查询过一次后 rmdir；一开始未找到时，在最后一次补回满 30 秒、
所有多目录库都已读到且均不在扫描时 rmdir。等待期间持续按快速间隔加退避轮询。
"""

from __future__ import annotations

import os
import re
import threading
import time
import unicodedata
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Callable, Literal, Optional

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
_MKDIR_RETRY_LIMIT = 3
SCAN_SETTLE_SECONDS = 120.0
UNFOUND_SETTLE_SECONDS = 30.0
_MIN_POLL_SECONDS = 0.5
_SEASON_DIR_RE = re.compile(r"^(?:season\s*\d+|s\d{1,2}|specials|第\s*\d+\s*季)$", re.IGNORECASE)
_EPISODE_FILE_RE = re.compile(r"(?:^|[\s._\-\(\[])S\d{1,2}\s*E\d{1,3}(?:$|[\s._\-\)\]])|第\s*\d+\s*集", re.IGNORECASE)

MediaKind = Literal["movie", "show"]


def _backoff_interval(elapsed: float) -> float:
    if elapsed < 30.0:
        return 5.0
    if elapsed < 120.0:
        return 10.0
    if elapsed < 300.0:
        return 15.0
    if elapsed < 900.0:
        return 30.0
    return 60.0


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


def _fold_seg(seg: str) -> str:
    return seg.casefold() if seg.isascii() else unicodedata.normalize("NFC", seg).casefold()


def _fold_parts(parts: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(_fold_seg(seg) for seg in parts)


def _join_prefix(original_path: str, dir_parts: tuple[str, ...], length: int) -> str:
    return ("/" if original_path.startswith("/") else "") + "/".join(dir_parts[:length])


def _split_normalized(path: str) -> tuple[str, ...]:
    return tuple(seg for seg in path.split("/") if seg)


def _sort_inner_to_outer(paths: list[str]) -> list[str]:
    unique = {normalize_posix_path(x) for x in paths if normalize_posix_path(x)}
    return sorted(unique, key=lambda x: (-len(_parts(x)), x))


def _infer_media_kind(
    data: Mapping[str, Any],
    *,
    mp_dir: str,
    target_path: str,
    directory_media_types: Sequence[tuple[str, MediaKind]],
) -> MediaKind:
    """按事件类型字段、宿主目录配置或季集命名推断电影/剧集，避免跨类型读库。"""
    raw_type = str(data.get("type") or "").strip().lower()
    if raw_type in {"电影", "movie"}:
        return "movie"
    if raw_type in {"电视剧", "show", "episode", "tv"}:
        return "show"
    matched = [
        (len(_parts(root)), kind)
        for root, kind in directory_media_types
        if _is_descendant(mp_dir, root, strict=False)
    ]
    if matched:
        return max(matched, key=lambda x: x[0])[1]
    dir_segs = _parts(mp_dir)
    if dir_segs and _SEASON_DIR_RE.match(dir_segs[-1]):
        return "show"
    file_segs = _parts(target_path)
    if file_segs and _EPISODE_FILE_RE.search(file_segs[-1]):
        return "show"
    return "movie"


def mkdir_recording_created(target_dir: str, stop_at: Optional[str] = None) -> list[str]:
    """
    补回 target_dir 及其缺失祖先层（严格止于 stop_at 之下），返回本次新建目录（由内向外）。

    若补建中途上级目录被后台 rmdir 并发删除（FileNotFoundError），重新计算缺失层再补，最多三次，
    最终确认 target_dir 存在才返回成功。
    """
    target = normalize_posix_path(target_dir)
    if not target or target == "/":
        return []
    boundary = normalize_posix_path(stop_at) if stop_at else None
    if boundary and (not _is_descendant(target, boundary) or not os.path.isdir(boundary)):
        return []

    created: list[str] = []
    for _ in range(_MKDIR_RETRY_LIMIT):
        missing: list[str] = []
        cur = target
        while cur and cur != "/" and cur != boundary and not os.path.lexists(cur):
            missing.append(cur)
            parent = _parent(cur)
            if not parent or parent == cur:
                break
            cur = parent
        if not missing:
            return _sort_inner_to_outer(created) if os.path.isdir(target) else []
        if boundary is None and (not cur or cur == "/" or not os.path.isdir(cur) or len(missing) > _MAX_FALLBACK_CREATE_DEPTH):
            return []

        parent_vanished = False
        for directory in reversed(missing):
            try:
                os.mkdir(directory)
                created.append(directory)
            except FileExistsError:
                continue
            except FileNotFoundError:
                # 后台线程并发删掉了刚存在的上级目录，外层重算缺失层再补。
                parent_vanished = True
                break
            except OSError as exc:
                logger.warning(f"Cirvel 补回空文件夹失败（{directory}）：{exc}")
                return _sort_inner_to_outer(created) if os.path.isdir(target) else []
        if not parent_vanished and os.path.isdir(target):
            return _sort_inner_to_outer(created)

    return _sort_inner_to_outer(created) if os.path.isdir(target) else []


@dataclass(slots=True)
class TrackedPlexFolder:
    server_name: str
    section_id: str
    section_type: str
    plex_dir: str
    watched_rating_keys: tuple[str, ...]
    watched_parts: frozenset[str]
    scan_sent_at: Optional[float] = None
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
            return _join_prefix(part_file, dir_parts, idx + needle_len)
    return None


def _build_section_folder_index(
    local_parts: list[ActivePlexPart],
    *,
    section_type: str,
    locations: list[str],
) -> tuple[dict[tuple[str, ...], set[str]], dict[str, list[ActivePlexPart]]]:
    """
    为单个媒体库按末尾文件夹名建一次索引，并同步按目录前缀归集本地文件。

    避免批量删除时按「待办数 × 库文件夹数」两层循环比对。
    """
    loc_prefixes = [
        (norm.rstrip("/") + "/", len(_split_normalized(norm)))
        for loc in locations
        if (norm := normalize_posix_path(loc))
    ]
    key_to_dirs: dict[tuple[str, ...], set[str]] = {}
    parts_by_prefix: dict[str, list[ActivePlexPart]] = {}
    seen_dirs: set[str] = set()

    for part in local_parts:
        pfile = part.part_file
        p_parts = _split_normalized(pfile)
        if len(p_parts) < 2:
            continue
        dir_parts = p_parts[:-1]
        min_start = 0
        for loc_prefix, depth in loc_prefixes:
            if pfile.startswith(loc_prefix) and depth > min_start:
                min_start = depth
        rel_dir_depth = len(dir_parts) - min_start
        if rel_dir_depth <= 0:
            continue

        # 收集每个合法目录前缀下的本地文件，命中后 O(1) 取出无需再扫全库。
        for end_idx in range(min_start + 1, len(dir_parts) + 1):
            prefix = _join_prefix(pfile, dir_parts, end_idx)
            parts_by_prefix.setdefault(prefix, []).append(part)

        if part.plex_dir in seen_dirs:
            continue
        seen_dirs.add(part.plex_dir)

        folded_dirs = _fold_parts(dir_parts)
        if section_type == "show":
            if rel_dir_depth >= 2:
                for idx in range(min_start, len(dir_parts) - 1):
                    prefix = _join_prefix(pfile, dir_parts, idx + 2)
                    key_to_dirs.setdefault(folded_dirs[idx : idx + 2], set()).add(prefix)
            else:
                prefix = _join_prefix(pfile, dir_parts, min_start + 1)
                key_to_dirs.setdefault(folded_dirs[min_start : min_start + 1], set()).add(prefix)
        else:
            for idx in range(min_start, len(dir_parts)):
                prefix = _join_prefix(pfile, dir_parts, idx + 1)
                key_to_dirs.setdefault(folded_dirs[idx : idx + 1], set()).add(prefix)

    return key_to_dirs, parts_by_prefix


@dataclass(slots=True)
class _PendingEntry:
    mp_dir: str
    mp_root: Optional[str]
    created_dirs: list[str]
    recreated_at: float
    last_error: Optional[str] = None
    media_kind: Optional[MediaKind] = None
    located_servers: set[str] = field(default_factory=set)
    located_at: Optional[float] = None
    tracked_folders: list[TrackedPlexFolder] = field(default_factory=list)
    generation: int = 1

    @property
    def is_scan_only(self) -> bool:
        return not self.created_dirs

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
            "media_kind": self.media_kind,
        }

    @classmethod
    def from_persisted(cls, raw: dict[str, Any], *, now: float) -> Optional["_PendingEntry"]:
        mp_dir = normalize_posix_path(str(raw.get("mp_dir") or ""))
        if not mp_dir:
            return None
        raw_created = raw.get("created_dirs")
        created = _sort_inner_to_outer([x for x in raw_created if isinstance(x, str)]) if isinstance(raw_created, list) else []
        raw_root = raw.get("mp_root")
        ts = raw.get("recreated_at")
        raw_kind = raw.get("media_kind")
        if raw_kind in {"movie", "show"}:
            media_kind: Optional[MediaKind] = raw_kind
        else:
            segs = _parts(mp_dir)
            media_kind = "show" if (segs and _SEASON_DIR_RE.match(segs[-1])) else None
        return cls(
            mp_dir=mp_dir,
            mp_root=normalize_posix_path(raw_root) if isinstance(raw_root, str) and raw_root else None,
            created_dirs=created or [mp_dir],
            recreated_at=float(ts) if ts is not None else now,
            last_error=raw["last_error"] if isinstance(raw.get("last_error"), str) else None,
            media_kind=media_kind,
        )


@dataclass(frozen=True, slots=True)
class RecreationPlan:
    target_path: str
    is_dir_target: bool
    mp_dir: str
    mp_root: Optional[str]
    allow_recreate: bool = True
    destination_status: str = "deleted"
    media_kind: Optional[MediaKind] = None


@dataclass(frozen=True, slots=True)
class CachedLibraryContext:
    servers: tuple[PlexServerStatus, ...] = ()
    configured_local_roots: tuple[str, ...] = ()
    config_read_error: bool = False
    directory_media_types: tuple[tuple[str, MediaKind], ...] = ()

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

    def all_media_libraries(self) -> list[tuple[str, PlexLibraryInfo]]:
        return [
            (s.name, lib)
            for s in self.servers
            if s.libraries_synced_at is not None and s.libraries_error is None
            for lib in s.libraries
            if lib.type in SUPPORTED_SECTION_TYPES
        ]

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
    next_poll_seconds: Optional[float]
    needs_library_refresh: bool


class DeleteSyncManager:
    def __init__(
        self,
        *,
        client: CirvelHttpClient,
        save_pending: Callable[[list[dict[str, Any]]], None],
        wake_worker: Callable[[], None],
        clock: Callable[[], float] = time.time,
        settle_seconds: float = SCAN_SETTLE_SECONDS,
        unfound_settle_seconds: float = UNFOUND_SETTLE_SECONDS,
    ) -> None:
        self._client = client
        self._save_pending = save_pending
        self._wake_worker = wake_worker
        self._clock = clock
        self._settle_seconds = max(1.0, float(settle_seconds))
        self._unfound_settle_seconds = max(1.0, float(unfound_settle_seconds))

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
        """
        原子替换上下文快照，并同步裁剪：
        - 已移除的 Plex 服务器；
        - 同名但地址已换台的 Plex 服务器（清掉旧定位与旧跟踪）；
        - 在 Plex 中已被删除的多目录媒体库。
        """
        prev_hosts = {s.name: s.host for s in self._context.servers}
        self._context = context
        active_names = {s.name for s in context.servers}
        changed_hosts = {
            s.name for s in context.servers if prev_hosts.get(s.name) and prev_hosts[s.name] != s.host
        }
        valid_sections: dict[str, set[str]] = {
            s.name: {lib.id for lib in s.libraries if lib.type in SUPPORTED_SECTION_TYPES}
            for s in context.servers
            if s.libraries_synced_at is not None and s.libraries_error is None
        }
        with self._lock:
            for e in self._pending.values():
                e.located_servers.intersection_update(active_names - changed_hosts)
                e.tracked_folders = [
                    tf
                    for tf in e.tracked_folders
                    if tf.server_name in active_names
                    and tf.server_name not in changed_hosts
                    and (tf.server_name not in valid_sections or tf.section_id in valid_sections[tf.server_name])
                ]
                if not active_names.issubset(e.located_servers):
                    e.located_at = None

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
            return sorted(k for k, e in self._pending.items() if e.created_dirs)

    def unlocated_debounce_remaining(self, debounce_seconds: float) -> float:
        with self._lock:
            started = self._first_unlocated_at
        return 0.0 if started is None else max(0.0, debounce_seconds - (self._clock() - started))

    def get_status(self) -> DeleteSyncStatus:
        with self._lock:
            entries = sorted((e for e in self._pending.values() if e.created_dirs), key=lambda item: item.recreated_at)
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
                payload = [
                    e.to_persisted()
                    for e in sorted(self._pending.values(), key=lambda x: x.recreated_at)
                    if e.created_dirs
                ]
            try:
                self._save_pending(payload)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 保存待清理空文件夹记录失败：{exc}")
                return
            with self._lock:
                if self._persist_seq == seq:
                    self._pending_dirty = False

    def plan_event(self, event_data: Any) -> Optional[RecreationPlan]:
        """无锁、零 I/O 判断是否需要补文件夹或发局部扫描，旧记录缺省存储字段时按 local 处理。"""
        if not self._active:
            return None
        ctx = self._context
        data = event_data.model_dump(mode="python") if isinstance(event_data, BaseModel) else (dict(event_data) if isinstance(event_data, Mapping) else None)
        if data is None:
            return None
        dest_status = data.get("destination_status")
        if dest_status not in _ELIGIBLE_DEST_STATUSES:
            return None
        allow_recreate = ctx.should_protect
        if dest_status == "failed" and not allow_recreate:
            return None
        if dest_status == "deleted" and not allow_recreate and not ctx.servers:
            return None
        raw_dest = data.get("dest")
        if not isinstance(raw_dest, str) or not raw_dest.strip():
            return None

        dest_item = data.get("dest_fileitem")
        storage = data.get("dest_storage") or (
            dest_item.get("storage") if isinstance(dest_item, Mapping) else getattr(dest_item, "storage", None)
        )
        # 宿主规定本地存储实例 ID 恒为 local，旧记录缺少存储字段时缺省按 local 处理。
        resolved_storage = storage.strip() if isinstance(storage, str) and storage.strip() else "local"
        if resolved_storage != "local":
            return None

        item_type = dest_item.get("type") if isinstance(dest_item, Mapping) else getattr(dest_item, "type", None)
        is_dir = item_type == "dir" or raw_dest.strip().endswith("/")
        target_path = normalize_posix_path(raw_dest)
        mp_dir = target_path if is_dir else _parent(target_path)
        if not target_path or not mp_dir or mp_dir == "/":
            return None
        roots = [r for r in ctx.configured_local_roots if _is_descendant(mp_dir, r)]
        media_kind = _infer_media_kind(
            data, mp_dir=mp_dir, target_path=target_path, directory_media_types=ctx.directory_media_types
        )
        return RecreationPlan(
            target_path,
            is_dir,
            mp_dir,
            max(roots, key=lambda r: len(_parts(r))) if roots else None,
            allow_recreate=allow_recreate,
            destination_status=str(dest_status),
            media_kind=media_kind,
        )

    def _propagate_ancestors_locked(self, newly_created: list[str]) -> None:
        for e in self._pending.values():
            if e.is_scan_only:
                continue
            extra = [
                d for d in newly_created
                if _is_descendant(e.mp_dir, d, strict=False)
                and (not e.mp_root or _is_descendant(d, e.mp_root))
                and d not in e.created_dirs
            ]
            if extra:
                e.created_dirs = _sort_inner_to_outer(e.created_dirs + extra)

    def _reset_recreated_locked(
        self,
        entry: _PendingEntry,
        created: list[str],
        now: float,
        mp_root: Optional[str],
        media_kind: Optional[MediaKind] = None,
    ) -> None:
        entry.created_dirs = _sort_inner_to_outer(entry.created_dirs + created)
        entry.mp_root = entry.mp_root or mp_root
        entry.media_kind = media_kind or entry.media_kind
        entry.recreated_at = now
        entry.last_error = None
        entry.located_servers.clear()
        entry.located_at = None
        entry.tracked_folders = []
        entry.generation += 1

    def execute_plan_on_fs_thread(self, plan: RecreationPlan) -> bool:
        """在专属单线程上补文件夹（满足保护条件时），或登记仅发局部扫描的待办。"""
        target_missing = not os.path.lexists(plan.target_path)
        folder_gone = target_missing if plan.is_dir_target else (target_missing and not os.path.lexists(plan.mp_dir))
        if plan.allow_recreate and folder_gone:
            created = mkdir_recording_created(plan.mp_dir, stop_at=plan.mp_root)
            if created:
                now = self._clock()
                with self._lock:
                    existing = self._pending.get(plan.mp_dir)
                    if existing is None:
                        self._pending[plan.mp_dir] = _PendingEntry(
                            plan.mp_dir, plan.mp_root, created, now, media_kind=plan.media_kind
                        )
                    else:
                        self._reset_recreated_locked(existing, created, now, plan.mp_root, plan.media_kind)
                    self._propagate_ancestors_locked(created)
                    siblings = [
                        (e.mp_dir, e.mp_root)
                        for e in self._pending.values()
                        if e.created_dirs and e.mp_dir != plan.mp_dir and any(_is_descendant(e.mp_dir, anc) for anc in created)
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

        if plan.destination_status != "deleted":
            return False

        # 只要本地媒体库文件删除成功，单集、单目录库或文件夹仍在磁盘上时均排入局部扫描。
        now = self._clock()
        with self._lock:
            existing = self._pending.get(plan.mp_dir)
            if existing is None:
                self._pending[plan.mp_dir] = _PendingEntry(
                    plan.mp_dir, plan.mp_root, [], now, media_kind=plan.media_kind
                )
            elif existing.is_scan_only:
                existing.recreated_at = now
                existing.media_kind = plan.media_kind or existing.media_kind
                existing.located_servers.clear()
                existing.located_at = None
                existing.tracked_folders = []
                existing.generation += 1
            elif existing.located_servers:
                existing.media_kind = plan.media_kind or existing.media_kind
                existing.located_servers.clear()
                existing.located_at = None
                existing.tracked_folders = []
                existing.generation += 1
            if self._first_unlocated_at is None:
                self._first_unlocated_at = now
        self._wake_worker()
        return True

    def _rmdir_entry(self, mp_dir: str, expected_gen: int, *, should_stop: Callable[[], bool]) -> bool:
        """在后台线程由内向外删除自建空文件夹；每次 rmdir 前均复核停止标志与代际号。"""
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
            with self._lock:
                live = self._pending.get(mp_dir)
                if live is None or live.generation != expected_gen:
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
        unlocated: list[tuple[str, int, frozenset[str], Optional[MediaKind]]],
        ctx: CachedLibraryContext,
        endpoints: dict[str, PlexServerEndpoint],
        *,
        should_stop: Callable[[], bool],
    ) -> bool:
        """每个尚待检查且类型匹配的电影/剧集库只读一次，建末尾文件夹名索引后 O(1) 匹配全部待办。"""
        server_names = {s.name for s in ctx.servers}
        if not server_names:
            return ctx.config_read_error

        unsynced = {s.name for s in ctx.servers if s.libraries_synced_at is None or s.libraries_error is not None}
        missing_ep = {s.name for s in ctx.servers if s.name not in unsynced and s.name not in endpoints}
        needed_types_by_server: dict[str, set[str]] = {}
        for _d, _g, done, media_kind in unlocated:
            types = {media_kind} if media_kind is not None else set(SUPPORTED_SECTION_TYPES)
            for name in server_names - done:
                needed_types_by_server.setdefault(name, set()).update(types)

        server_type_errors: dict[tuple[str, str], str] = {}
        discovered: dict[str, list[TrackedPlexFolder]] = {mp_dir: [] for mp_dir, _, _, _ in unlocated}

        for srv_name, lib in ctx.all_media_libraries():
            if should_stop():
                return False
            if lib.type not in needed_types_by_server.get(srv_name, ()):
                continue
            ep = endpoints.get(srv_name)
            if ep is None:
                missing_ep.add(srv_name)
                continue
            try:
                parts = self._client.fetch_section_active_parts(ep, lib.id, lib.type)
            except PlexClientError as exc:
                server_type_errors.setdefault(
                    (srv_name, lib.type), f"读取 Plex「{srv_name}」媒体库「{lib.title}」失败：{exc}"
                )
                continue
            if should_stop():
                return False

            local_parts = [p for p in parts if not p.part_file.lower().endswith(".strm")]
            key_to_dirs, parts_by_prefix = _build_section_folder_index(
                local_parts,
                section_type=lib.type,
                locations=lib.locations,
            )

            for mp_dir, _gen, done, media_kind in unlocated:
                if srv_name in done or (media_kind is not None and media_kind != lib.type):
                    continue
                folded_mp = _fold_parts(_parts(mp_dir))
                if not folded_mp:
                    continue
                matched_dirs: set[str] = set()
                if lib.type == "show":
                    if len(folded_mp) >= 2:
                        matched_dirs.update(key_to_dirs.get(folded_mp[-2:], ()))
                    matched_dirs.update(key_to_dirs.get(folded_mp[-1:], ()))
                else:
                    matched_dirs.update(key_to_dirs.get(folded_mp[-1:], ()))

                for plex_dir in sorted(matched_dirs):
                    hits = parts_by_prefix.get(plex_dir, ())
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

        if should_stop():
            return False

        base_reason = (
            f"尚未获取到 Plex（{'、'.join(sorted(unsynced))}）的媒体库列表，恢复后会自动继续"
            if unsynced
            else f"Plex（{'、'.join(sorted(missing_ep))}）当前不可用，恢复后会自动继续"
            if missing_ep
            else None
        )
        now = self._clock()
        with self._lock:
            for mp_dir, gen, done, media_kind in unlocated:
                live = self._pending.get(mp_dir)
                if live is None or live.generation != gen:
                    continue
                existing = {(tf.server_name, tf.section_id, tf.plex_dir) for tf in live.tracked_folders}
                for tf in discovered.get(mp_dir, ()):
                    if (tf.server_name, tf.section_id, tf.plex_dir) not in existing:
                        live.tracked_folders.append(tf)
                        existing.add((tf.server_name, tf.section_id, tf.plex_dir))
                entry_types = {media_kind} if media_kind is not None else set(SUPPORTED_SECTION_TYPES)
                entry_err = base_reason
                for srv_name in server_names - done:
                    if srv_name in unsynced or srv_name in missing_ep:
                        continue
                    err_for_srv = next(
                        (server_type_errors[(srv_name, t)] for t in sorted(entry_types) if (srv_name, t) in server_type_errors),
                        None,
                    )
                    if err_for_srv is not None:
                        entry_err = entry_err or err_for_srv
                    else:
                        live.located_servers.add(srv_name)
                if server_names.issubset(live.located_servers):
                    live.located_at = live.located_at if live.located_at is not None else now
                    live.last_error = None
                else:
                    live.last_error = entry_err
        return bool(unsynced)

    def _next_poll_delay_locked(
        self,
        e: _PendingEntry,
        server_names: set[str],
        all_readable: bool,
        now: float,
    ) -> float:
        located_all = server_names.issubset(e.located_servers)
        if not located_all:
            return _backoff_interval(max(0.0, now - e.recreated_at))

        if e.is_scan_only:
            return _backoff_interval(max(0.0, now - e.recreated_at))

        if not e.tracked_folders:
            elapsed = max(0.0, now - e.recreated_at)
            if not all_readable:
                return _backoff_interval(elapsed)
            if elapsed < self._unfound_settle_seconds:
                return max(_MIN_POLL_SECONDS, self._unfound_settle_seconds - elapsed)
            return _backoff_interval(elapsed - self._unfound_settle_seconds)

        unconfirmed = [tf for tf in e.tracked_folders if not tf.confirmed_gone]
        if not unconfirmed:
            return 2.0
        if any(tf.scan_sent_at is None for tf in unconfirmed):
            return _backoff_interval(max(0.0, now - e.recreated_at))

        latest_sent = max(tf.scan_sent_at for tf in unconfirmed if tf.scan_sent_at is not None)
        elapsed = max(0.0, now - latest_sent)
        if elapsed < self._settle_seconds:
            step = 2.0 if elapsed < 15.0 else (5.0 if elapsed < 60.0 else 10.0)
            return min(step, max(_MIN_POLL_SECONDS, self._settle_seconds - elapsed))
        return _backoff_interval(elapsed - self._settle_seconds)

    def process_pending_once(
        self,
        endpoints_by_name: dict[str, PlexServerEndpoint],
        *,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> ProcessRoundSummary:
        """
        推进全部待清理空文件夹与仅局部扫描待办一轮：
        1. 仅局部扫描待办：查库命中并成功发完局部扫描（或未命中）即刻移出；
        2. 补回文件夹且找到过并全部确认消失：立即 rmdir；
        3. 补回文件夹且找到过但未全部消失：扫描成功发出满 settle_seconds（2 分钟），相关 Plex 已结束扫描，
           且之后又成功查询过一次条目状态后 rmdir；扫描未发成或连不上则留着并在恢复后重发；
        4. 补回文件夹且一开始未找到：最后一次补回满 unfound_settle_seconds（30 秒），所有多目录库都已读到
           且整台 Plex 不在扫描时 rmdir。
        """
        if should_stop():
            return ProcessRoundSummary(None, False)
        self.flush_pending()

        ctx = self._context
        server_names = {s.name for s in ctx.servers}
        all_readable = not ctx.config_read_error and all(
            s.libraries_synced_at is not None and s.libraries_error is None for s in ctx.servers
        )
        multi_root_servers = {srv_name for srv_name, _lib in ctx.multi_root_libraries()}

        with self._lock:
            active: list[tuple[str, int]] = [(e.mp_dir, e.generation) for e in self._pending.values()]
            unlocated: list[tuple[str, int, frozenset[str], Optional[MediaKind]]] = [
                (e.mp_dir, e.generation, frozenset(e.located_servers), e.media_kind)
                for e in self._pending.values()
                if not server_names.issubset(e.located_servers)
            ]
            # 取走待定位清单时清空防抖起点，后续新到的事件重新按 2 秒窗口合并。
            if unlocated:
                self._first_unlocated_at = None

        if not active:
            return ProcessRoundSummary(None, False)

        needs_lib_refresh = (
            self._locate_batch(unlocated, ctx, endpoints_by_name, should_stop=should_stop)
            if unlocated
            else False
        )
        if not all_readable:
            needs_lib_refresh = True
        if should_stop():
            return ProcessRoundSummary(None, False)

        def _live() -> list[_PendingEntry]:
            return [e for d, g in active if (e := self._pending.get(d)) is not None and e.generation == g]

        with self._lock:
            scan_tasks = list(
                dict.fromkeys(
                    (tf.server_name, tf.section_id, tf.plex_dir)
                    for e in _live() for tf in e.tracked_folders
                    if not tf.confirmed_gone and tf.scan_sent_at is None
                )
            )
        scan_err: dict[tuple[str, str, str], Optional[str]] = {}
        scan_ts: dict[tuple[str, str, str], float] = {}
        for srv_name, sec_id, plex_dir in scan_tasks:
            if should_stop():
                return ProcessRoundSummary(None, False)
            ep = endpoints_by_name.get(srv_name)
            if ep is None:
                scan_err[(srv_name, sec_id, plex_dir)] = f"Plex「{srv_name}」当前不可用"
                continue
            try:
                self._client.refresh_section_path(ep, sec_id, plex_dir)
                scan_err[(srv_name, sec_id, plex_dir)] = None
                scan_ts[(srv_name, sec_id, plex_dir)] = self._clock()
            except PlexClientError as exc:
                scan_err[(srv_name, sec_id, plex_dir)] = f"通知 Plex「{srv_name}」局部扫描失败：{exc}"

        if should_stop():
            return ProcessRoundSummary(None, False)

        now = self._clock()
        with self._lock:
            watch_keys: dict[tuple[str, str, str], set[str]] = {}
            scan_check_servers: set[str] = set()
            for e in _live():
                for tf in e.tracked_folders:
                    skey = (tf.server_name, tf.section_id, tf.plex_dir)
                    if skey in scan_err:
                        if scan_err[skey] is None:
                            tf.scan_sent_at = scan_ts[skey]
                            tf.last_error = None
                        else:
                            tf.last_error = scan_err[skey]
                    if not e.is_scan_only and not tf.confirmed_gone and tf.scan_sent_at is not None:
                        watch_keys.setdefault((tf.server_name, tf.section_id, tf.section_type), set()).update(tf.watched_rating_keys)
                        if (now - tf.scan_sent_at) >= self._settle_seconds:
                            scan_check_servers.add(tf.server_name)
                if (
                    not e.is_scan_only
                    and all_readable
                    and server_names.issubset(e.located_servers)
                    and not e.tracked_folders
                    and (now - e.recreated_at) >= self._unfound_settle_seconds
                ):
                    scan_check_servers.update(multi_root_servers)

        # 先核对扫描是否已结束，再查询条目状态，确保拿到的条目快照严格晚于扫描完成。
        server_idle: dict[str, bool] = {}
        server_scan_err: dict[str, str] = {}
        for srv_name in sorted(scan_check_servers):
            if should_stop():
                return ProcessRoundSummary(None, False)
            ep = endpoints_by_name.get(srv_name)
            if ep is None:
                server_scan_err[srv_name] = f"Plex「{srv_name}」当前不可用"
                continue
            try:
                server_idle[srv_name] = not self._client.is_server_scanning(ep)
            except PlexClientError as exc:
                server_scan_err[srv_name] = f"查询 Plex「{srv_name}」扫描状态失败：{exc}"

        if should_stop():
            return ProcessRoundSummary(None, False)

        watch_data: dict[tuple[str, str], dict[str, list[ActivePlexPart]]] = {}
        watch_err: dict[tuple[str, str], str] = {}
        for (srv_name, sec_id, sec_type), rkeys in watch_keys.items():
            if should_stop():
                return ProcessRoundSummary(None, False)
            ep = endpoints_by_name.get(srv_name)
            if ep is None:
                watch_err[(srv_name, sec_id)] = f"Plex「{srv_name}」当前不可用"
                continue
            try:
                watch_data[(srv_name, sec_id)] = self._client.fetch_section_items_active_parts(ep, sec_id, sec_type, sorted(rkeys))
            except PlexClientError as exc:
                watch_err[(srv_name, sec_id)] = f"查询 Plex「{srv_name}」条目失败：{exc}"

        if should_stop():
            return ProcessRoundSummary(None, False)

        ready_to_clean: list[tuple[str, int]] = []
        now = self._clock()
        with self._lock:
            for e in _live():
                located_all = server_names.issubset(e.located_servers)
                if e.is_scan_only:
                    if (not server_names and not ctx.config_read_error) or (
                        located_all and all(tf.scan_sent_at is not None for tf in e.tracked_folders)
                    ):
                        self._pending.pop(e.mp_dir, None)
                    continue

                # 全部已定位后先清掉历史临时错误，仅保留本轮仍未解决的新错误。
                err = None if located_all else e.last_error
                for tf in e.tracked_folders:
                    if tf.confirmed_gone:
                        continue
                    if tf.scan_sent_at is None:
                        err = tf.last_error or err
                        continue
                    wkey = (tf.server_name, tf.section_id)
                    if wkey in watch_err:
                        # 查询期间连不上或出错时清掉发扫时间戳，恢复后重发一次以防 Plex 重启丢队列。
                        tf.scan_sent_at = None
                        tf.last_error = err = watch_err[wkey]
                        continue
                    active_map = watch_data.get(wkey, {})
                    tf.confirmed_gone = not any(
                        p.part_file in tf.watched_parts for rk in tf.watched_rating_keys for p in active_map.get(rk, ())
                    )
                    if not tf.confirmed_gone and tf.server_name in server_scan_err:
                        tf.scan_sent_at = None
                        tf.last_error = err = server_scan_err[tf.server_name]
                        continue
                    tf.last_error = None

                if not e.tracked_folders and err is None:
                    for srv_name in sorted(multi_root_servers):
                        if srv_name in server_scan_err:
                            err = server_scan_err[srv_name]
                            break

                all_found_confirmed = (
                    bool(server_names)
                    and located_all
                    and bool(e.tracked_folders)
                    and all(tf.confirmed_gone for tf in e.tracked_folders)
                )
                if not e.tracked_folders:
                    settled = (
                        all_readable
                        and located_all
                        and (now - e.recreated_at) >= self._unfound_settle_seconds
                        and all(server_idle.get(srv_name) is True for srv_name in multi_root_servers)
                    )
                else:
                    unconfirmed = [tf for tf in e.tracked_folders if not tf.confirmed_gone]
                    settled = (
                        all_readable
                        and located_all
                        and bool(unconfirmed)
                        and all(
                            tf.scan_sent_at is not None
                            and (now - tf.scan_sent_at) >= self._settle_seconds
                            and server_idle.get(tf.server_name) is True
                            and (tf.server_name, tf.section_id) not in watch_err
                            for tf in unconfirmed
                        )
                    )

                if all_found_confirmed or settled:
                    ready_to_clean.append((e.mp_dir, e.generation))
                elif e.last_error != err:
                    e.last_error = err
                    self._mark_dirty_locked()

        for mp_dir, gen in ready_to_clean:
            if should_stop():
                return ProcessRoundSummary(None, False)
            self._rmdir_entry(mp_dir, gen, should_stop=should_stop)

        if should_stop():
            return ProcessRoundSummary(None, False)
        self.flush_pending()

        now = self._clock()
        with self._lock:
            if not self._pending:
                next_poll: Optional[float] = None
            else:
                next_poll = min(
                    self._next_poll_delay_locked(e, server_names, all_readable, now)
                    for e in self._pending.values()
                )
        return ProcessRoundSummary(next_poll, needs_lib_refresh)

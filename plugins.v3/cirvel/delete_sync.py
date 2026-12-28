"""
整理历史删除保护混合库 STRM 与共享媒体库空目录 15s + 双次空闲脱钩收尾。

专职单线程 ThreadPoolExecutor(max_workers=1) 仅做 <5ms os.mkdir 补目录；
15s + 双次空闲确认收尾落入 pending_jobs 由 add_plugin_once_job(delay_seconds=15) 唤醒；
定位 Plex 目录经 HistoryDeleted 身份字段走 plex_gateway.find_work_items 点查（零整库扫描）。
"""

from __future__ import annotations

import os
import stat
import threading
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.sdk.logging import logger

from .plex_gateway import SUPPORTED_SECTION_TYPES, PlexClientError, PlexGateway, PlexServerEndpoint
from .schemas import DeleteSyncStatus, PendingCleanupStatus, PendingJob, PlexServerStatus
from .state_store import (
    EPISODE_FILE_RE,
    SEASON_DIR_RE,
    CirvelStateStore,
    as_mapping,
    dir_tree_has_media,
    fold_parts,
    host_video_extensions,
    is_local_storage,
    is_relative_to,
    is_strm_or_video,
    media_stem,
    normalize_posix_path,
    parent_dir,
    parse_optional_int,
    parse_positive_int,
    path_parts,
    split_title_year,
)

MediaKind = Literal["movie", "show"]
KEEP_STRM_JOB_ID = "keep_strm_finish"
DEFAULT_SETTLE_SECONDS = 15.0
IDLE_RECHECK_DELAY_SECONDS = 5.0
_COMPANION_EXTS = frozenset({".nfo", ".jpg", ".jpeg", ".png", ".webp", ".tbn", ".gif", ".bmp", ".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup", ".lrc", ".txt", ".xml", ".bif"})
_COMPANION_NAMES = frozenset({".plexmatch", ".ds_store", "thumbs.db", "desktop.ini"})

def history_deleted_fields() -> frozenset[str]:
    try:
        from app.schemas.event import HistoryDeletedEventData
        return frozenset(HistoryDeletedEventData.model_fields.keys())
    except ImportError:
        return frozenset()

def supports_history_deleted_dest() -> bool:
    return "dest" in history_deleted_fields()

def _sort_inner(paths: Sequence[str]) -> list[str]:
    return sorted({n for x in paths if (n := normalize_posix_path(x))}, key=lambda x: (-len(path_parts(x)), x))

def infer_media_kind(data: Mapping[str, Any], *, mp_dir: str, target_path: str, directory_media_types: Sequence[tuple[str, MediaKind]] = ()) -> Optional[MediaKind]:
    rt = str(data.get("type") or "").strip().lower()
    if rt in {"电影", "movie"}:
        return "movie"
    if rt in {"电视剧", "show", "episode", "tv"}:
        return "show"
    if matched := [(len(path_parts(r)), k) for r, k in directory_media_types if is_relative_to(mp_dir, r)]:
        return max(matched, key=lambda x: x[0])[1]
    if (ds := path_parts(mp_dir)) and SEASON_DIR_RE.match(ds[-1]):
        return "show"
    if (fs := path_parts(target_path)) and EPISODE_FILE_RE.search(fs[-1]):
        return "show"
    return None

def mkdir_recording_created(target_dir: str, stop_at: Optional[str] = None) -> list[str]:
    target = normalize_posix_path(target_dir)
    if not target or target == "/":
        return []
    boundary = normalize_posix_path(stop_at) if stop_at else None
    if boundary and (not is_relative_to(target, boundary, strict=True) or not os.path.isdir(boundary)):
        return []
    created: list[str] = []
    for _ in range(3):
        missing, cur = [], target
        while cur and cur != "/" and cur != boundary and not os.path.lexists(cur):
            missing.append(cur)
            if not (p := parent_dir(cur)) or p == cur:
                break
            cur = p
        if not missing:
            return _sort_inner(created) if os.path.isdir(target) else []
        if boundary is None and (not cur or cur == "/" or not os.path.isdir(cur) or len(missing) > 4):
            return []
        vanished = False
        for d in reversed(missing):
            try:
                os.mkdir(d)
                created.append(d)
            except FileExistsError:
                continue
            except FileNotFoundError:
                vanished = True
                break
            except OSError as exc:
                logger.warning(f"Cirvel 补回空文件夹失败（{d}）：{exc}")
                return _sort_inner(created) if os.path.isdir(target) else []
        if not vanished and os.path.isdir(target):
            return _sort_inner(created)
    return _sort_inner(created) if os.path.isdir(target) else []

def _unlink_companions(target_dir: str, *, video_exts: frozenset[str], only_stem: Optional[str] = None) -> tuple[list[str], int]:
    removed, freed = [], 0
    stem_f = unicodedata.normalize("NFC", only_stem).casefold() if only_stem else None
    try:
        entries = sorted(os.scandir(target_dir), key=lambda e: e.name)
    except OSError:
        return removed, freed
    if stem_f and any(e.is_file(follow_symlinks=False) and is_strm_or_video(e.name, video_exts) and unicodedata.normalize("NFC", media_stem(e.name, video_exts)).casefold() == stem_f for e in entries):
        return removed, freed
    for e in entries:
        low = e.name.lower()
        if not e.is_file(follow_symlinks=False) or is_strm_or_video(e.name, video_exts) or not (low in _COMPANION_NAMES or PurePosixPath(low).suffix in _COMPANION_EXTS):
            continue
        if stem_f and not (fn := unicodedata.normalize("NFC", e.name).casefold()).startswith((f"{stem_f}.", f"{stem_f}-")):
            continue
        try:
            st = os.lstat(e.path)
            if stat.S_ISREG(st.st_mode):
                os.unlink(e.path)
                removed.append(normalize_posix_path(e.path))
                if st.st_nlink <= 1:
                    freed += st.st_size
        except OSError:
            continue
    return removed, freed

def cleanup_media_library_folder(media_file_path: str, *, media_kind: Optional[MediaKind], roots: Sequence[str], delete_sync: Optional["DeleteSyncManager"] = None) -> tuple[list[str], int]:
    folder = parent_dir(normalize_posix_path(media_file_path))
    if not folder or not os.path.isdir(folder):
        return [], 0
    matched = [r for raw in roots if (r := normalize_posix_path(raw)) and r != "/" and is_relative_to(folder, r, strict=True)]
    if not matched:
        return [], 0
    stop_root, video_exts = max(matched, key=lambda r: len(path_parts(r))), host_video_extensions()
    if dir_tree_has_media(folder, video_exts):
        return _unlink_companions(folder, video_exts=video_exts, only_stem=PurePosixPath(media_file_path).stem)
    removed, freed = _unlink_companions(folder, video_exts=video_exts)
    dirs = [folder]
    if media_kind == "show" and (show_dir := parent_dir(folder)) and show_dir != stop_root and is_relative_to(show_dir, stop_root, strict=True) and os.path.isdir(show_dir) and not dir_tree_has_media(show_dir, video_exts):
        sf, inc = _unlink_companions(show_dir, video_exts=video_exts)
        removed.extend(sf)
        freed += inc
        dirs.append(show_dir)
    if delete_sync is not None:
        delete_sync.register_empty_dirs_for_cleanup(folder, dirs, mp_root=stop_root, media_kind=media_kind)
    return removed, freed

@dataclass(frozen=True, slots=True)
class RecreationPlan:
    target_path: str
    is_dir_target: bool
    mp_dir: str
    mp_root: Optional[str]
    allow_recreate: bool
    destination_status: str
    media_kind: Optional[MediaKind]
    title: Optional[str] = None
    year: Optional[int] = None
    media_source: Optional[str] = None
    media_id: Optional[str] = None
    season: Optional[int] = None

class DeleteSyncManager:
    """混合库删本地保 STRM 与空目录安全收尾管理器。"""

    def __init__(
        self, *, gateway: PlexGateway, store: CirvelStateStore,
        servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]],
        roots_provider: Callable[[], tuple[tuple[str, ...], tuple[tuple[str, MediaKind], ...]]],
        schedule_once: Callable[[str, Callable[[], Any], str, float], bool],
        clock: Callable[[], float] = time.time, settle_seconds: float = DEFAULT_SETTLE_SECONDS,
    ) -> None:
        self._gateway, self._store, self._servers_provider, self._roots_provider = gateway, store, servers_provider, roots_provider
        self._schedule_once, self._clock, self._settle = schedule_once, clock, max(0.0, float(settle_seconds))
        self._lock, self._active, self._fs_executor = threading.RLock(), False, None

    def start(self, *, active: bool) -> None:
        with self._lock:
            self._active = active
            if self._fs_executor is None:
                self._fs_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cirvel-mkdir")

    def stop(self) -> None:
        with self._lock:
            self._active, ex, self._fs_executor = False, self._fs_executor, None
        if ex is not None:
            ex.shutdown(wait=True, cancel_futures=False)

    @property
    def fs_executor(self) -> Optional[ThreadPoolExecutor]:
        with self._lock:
            return self._fs_executor

    def get_status(self) -> DeleteSyncStatus:
        items = [PendingCleanupStatus(mp_dir=e["mp_dir"], created_dirs=list(e.get("created_dirs") or ()), recreated_at=float(e.get("recreated_at") or 0.0), last_error=e.get("last_error")) for e in sorted(self._store.list_keep_strm_dirs(), key=lambda x: float(x.get("recreated_at") or 0.0)) if e.get("created_dirs")]
        with self._lock:
            return DeleteSyncStatus(active=self._active, pending_cleanups=items)

    def plan_event(self, event_data: Any) -> Optional[RecreationPlan]:
        with self._lock:
            if not self._active:
                return None
        data = as_mapping(event_data)
        dest_status, raw_dest = data.get("destination_status"), data.get("dest")
        if dest_status not in {"deleted", "failed"} or not isinstance(raw_dest, str) or not raw_dest.strip():
            return None
        dest_map = data.get("dest_fileitem") if isinstance(data.get("dest_fileitem"), Mapping) else {}
        if not is_local_storage(str(data.get("dest_storage") or dest_map.get("storage") or "").strip() or None):
            return None
        servers, _ = self._servers_provider()
        allow_recreate = bool(servers) and any(s.libraries_synced_at is None or s.libraries_error is not None or any(l.is_multi_root and l.type in SUPPORTED_SECTION_TYPES for l in s.libraries) for s in servers)
        if (dest_status == "failed" and not allow_recreate) or (dest_status == "deleted" and not allow_recreate and not servers):
            return None
        is_dir = dest_map.get("type") == "dir" or raw_dest.strip().endswith("/")
        target_path = normalize_posix_path(raw_dest)
        mp_dir = target_path if is_dir else parent_dir(target_path)
        if not target_path or not mp_dir or mp_dir == "/":
            return None
        roots, dir_types = self._roots_provider()
        mp_root = max((r for r in roots if is_relative_to(mp_dir, r, strict=True)), key=lambda r: len(path_parts(r)), default=None)
        fields = history_deleted_fields()
        title, year = split_title_year(str(data.get("title") or "").strip(), parse_positive_int(data.get("year")))
        season = parse_optional_int(str(data.get("seasons") or "").strip().lstrip("Ss")) if data.get("seasons") else None
        return RecreationPlan(
            target_path, is_dir, mp_dir, mp_root, allow_recreate, str(dest_status),
            infer_media_kind(data, mp_dir=mp_dir, target_path=target_path, directory_media_types=dir_types),
            title or None, year,
            str(data.get("media_source") or "").strip() or None if ("media_source" in fields or "media_source" in data) else None,
            str(data.get("media_id") or "").strip() or None if ("media_id" in fields or "media_id" in data) else None,
            season,
        )

    def execute_plan_on_mkdir_thread(self, plan: RecreationPlan) -> bool:
        """专职单线程仅做 <5ms mkdir 补目录；15s 收尾交 pending_jobs + once_job。"""
        missing = not os.path.lexists(plan.target_path)
        gone = missing if plan.is_dir_target else (missing and not os.path.lexists(plan.mp_dir))
        created = mkdir_recording_created(plan.mp_dir, stop_at=plan.mp_root) if (plan.allow_recreate and gone) else []
        if not created and plan.destination_status != "deleted":
            return False
        now = float(self._clock())
        ex = next((e for e in self._store.list_keep_strm_dirs() if e["mp_dir"] == plan.mp_dir), None) or {}
        merged = _sort_inner([*(ex.get("created_dirs") or ()), *created])
        self._store.upsert_keep_strm_dir(plan.mp_dir, {
            "mp_dir": plan.mp_dir, "mp_root": plan.mp_root or ex.get("mp_root"), "created_dirs": merged,
            "recreated_at": now, "last_error": None, "media_kind": plan.media_kind or ex.get("media_kind"),
            "title": plan.title or ex.get("title"), "year": plan.year if plan.year is not None else ex.get("year"),
            "media_source": plan.media_source or ex.get("media_source"), "media_id": plan.media_id or ex.get("media_id"),
            "season": plan.season if plan.season is not None else ex.get("season"), "target_path": plan.target_path,
            "scan_sent": False, "idle_checks": 0,
        })
        self._enqueue_finisher(delay_seconds=self._settle if merged else 2.0)
        return True

    def register_empty_dirs_for_cleanup(self, mp_dir: str, dirs_to_remove: Sequence[str], *, mp_root: Optional[str] = None, media_kind: Optional[MediaKind] = None) -> bool:
        norm, cleaned = normalize_posix_path(mp_dir), _sort_inner(dirs_to_remove)
        if not norm or not cleaned:
            return False
        self._store.upsert_keep_strm_dir(norm, {
            "mp_dir": norm, "mp_root": normalize_posix_path(mp_root) if mp_root else None, "created_dirs": cleaned,
            "recreated_at": float(self._clock()), "last_error": None, "media_kind": media_kind, "scan_sent": True, "idle_checks": 0,
        })
        self._enqueue_finisher(delay_seconds=self._settle)
        return True

    def _enqueue_finisher(self, *, delay_seconds: float) -> None:
        now = float(self._clock())
        self._store.put_job(PendingJob(job_id=KEEP_STRM_JOB_ID, kind="keep_strm_finish", title="空目录脱钩收尾", created_at=now, retry_after=now + max(0.0, delay_seconds)))
        self._schedule_once(KEEP_STRM_JOB_ID, self.process_pending_finisher, "护 STRM 空目录收尾", max(0.0, delay_seconds))

    def _trigger_scan(self, entry: dict[str, Any], servers: Sequence[PlexServerStatus], endpoints: Mapping[str, PlexServerEndpoint]) -> bool:
        mp_dir, mkind = entry["mp_dir"], entry.get("media_kind")
        kinds: tuple[Literal["movie", "show"], ...] = (mkind,) if mkind in {"movie", "show"} else ("movie", "show")
        title = entry.get("title") or split_title_year(PurePosixPath(mp_dir).name)[0]
        stem = PurePosixPath(entry.get("target_path") or mp_dir).stem
        segs = path_parts(mp_dir)
        tail = fold_parts(segs[-2:]) if (len(segs) >= 2 and SEASON_DIR_RE.match(segs[-1])) else fold_parts(segs[-1:])
        all_ok = True
        for srv in servers:
            if (ep := endpoints.get(srv.name)) is None:
                all_ok = False
                continue
            dirs = {(l.id, mp_dir) for l in srv.libraries if l.type in kinds and any(is_relative_to(mp_dir, loc) for loc in l.locations)}
            if not dirs:
                for k in kinds:
                    try:
                        items = self._gateway.find_work_items(ep, srv, media_type=k, title=title, year=entry.get("year"), media_source=entry.get("media_source"), media_id=entry.get("media_id"), season=entry.get("season"), filename_stem=stem)
                    except PlexClientError:
                        all_ok = False
                        continue
                    for it in items:
                        for pt in it.parts:
                            if not pt.is_strm and tail and fold_parts(path_parts(pt.plex_dir)[-len(tail):]) == tail:
                                dirs.add((it.section_id, pt.plex_dir))
            for sec_id, pdir in sorted(dirs):
                try:
                    self._gateway.refresh_section_path(ep, sec_id, pdir)
                except PlexClientError as exc:
                    entry["last_error"], all_ok = f"通知 Plex「{srv.name}」局部扫描失败：{exc}", False
        return all_ok

    def process_pending_finisher(self) -> None:
        entries = self._store.list_keep_strm_dirs()
        if not entries:
            self._store.remove_job(KEEP_STRM_JOB_ID)
            return
        servers, endpoints = self._servers_provider()
        now, all_idle, scan_err = float(self._clock()), True, None
        for srv in servers:
            if (ep := endpoints.get(srv.name)) is None:
                all_idle, scan_err = False, f"Plex「{srv.name}」当前不可用"
                break
            try:
                if self._gateway.is_server_scanning(ep):
                    all_idle = False
            except PlexClientError as exc:
                all_idle, scan_err = False, f"查询 Plex「{srv.name}」扫描状态失败：{exc}"

        next_delay: Optional[float] = None
        for entry in entries:
            mp_dir, created_dirs = entry["mp_dir"], _sort_inner(entry.get("created_dirs") or ())
            if not entry.get("scan_sent"):
                if self._trigger_scan(entry, servers, endpoints):
                    entry["scan_sent"], entry["last_error"] = True, None
                else:
                    self._store.upsert_keep_strm_dir(mp_dir, entry)
                    next_delay = IDLE_RECHECK_DELAY_SECONDS
                    continue
            if not created_dirs:
                self._store.remove_keep_strm_dir(mp_dir)
                continue
            elapsed = now - float(entry.get("recreated_at") or now)
            if elapsed < self._settle:
                rem = max(1.0, self._settle - elapsed)
                next_delay = rem if next_delay is None else min(next_delay, rem)
                continue
            if not all_idle:
                entry["idle_checks"], entry["last_error"] = 0, scan_err
                self._store.upsert_keep_strm_dir(mp_dir, entry)
                next_delay = IDLE_RECHECK_DELAY_SECONDS
                continue
            entry["idle_checks"] = int(entry.get("idle_checks") or 0) + 1
            entry["last_error"] = None
            if entry["idle_checks"] < 2:
                self._store.upsert_keep_strm_dir(mp_dir, entry)
                next_delay = IDLE_RECHECK_DELAY_SECONDS
                continue
            mp_root = normalize_posix_path(str(entry.get("mp_root") or ""))
            for d in created_dirs:
                if d and d != "/" and (not mp_root or is_relative_to(d, mp_root, strict=True)) and os.path.lexists(d):
                    try:
                        os.rmdir(d)
                    except OSError:
                        break
            self._store.remove_keep_strm_dir(mp_dir)

        if self._store.list_keep_strm_dirs():
            self._enqueue_finisher(delay_seconds=next_delay or IDLE_RECHECK_DELAY_SECONDS)
        else:
            self._store.remove_job(KEEP_STRM_JOB_ID)

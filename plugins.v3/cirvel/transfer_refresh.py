"""
整理完成后触发 Plex 局部扫描与一次性入库核对，并承载共享事件解析与待处理存储。

只处理整理到本地存储的电影与剧集，同一目录短时间内多次整理合并为一次局部扫描。
目录对应只走两步：同前缀直接命中（含平铺电影与同台多库）；否则按剧/影片层级相对库根的
同级本地目录命中数与末尾目录相同段数取唯一最高者，命中后在内存中记住该根目录对应关系。
核对默认在扫描 5 分钟后执行一次，优先只读按本批文件数放大的最近变动页（sort=updatedAt:desc），
若 Plex 仍在扫描则再等 5 分钟，不自动重试，支持用户手动点击重新检查。
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Optional

from app.schemas.types import MediaSource, MediaType
from app.sdk.logging import logger

from .cleanup_executor import AttentionStore, as_mapping, is_local_storage, parse_positive_int
from .client import (
    SUPPORTED_SECTION_TYPES,
    ActivePlexPart,
    CirvelHttpClient,
    PlexClientError,
    PlexServerEndpoint,
    fold_parts,
    is_relative_to,
    normalize_posix_path,
    path_parts,
)
from .delete_sync import _SEASON_DIR_RE, MediaKind, _infer_media_kind, _parent
from .schemas import AttentionItem, PlexLibraryInfo, PlexServerStatus, TransferRefreshStatus

DEFAULT_DEBOUNCE_SECONDS = 5.0
DEFAULT_MAX_DEBOUNCE_SECONDS = 20.0
DEFAULT_VERIFY_DELAY_SECONDS = 300.0
RECENT_PAGE_LIMIT = 100
MAX_RECENT_PAGE_LIMIT = 500


def field_of(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    return obj.get(name, default) if isinstance(obj, Mapping) else getattr(obj, name, default)


@dataclass(frozen=True, slots=True)
class ParsedTransferTarget:
    """本地整理完成事件的一次性解析结果，供刷新与 .plexmatch 共用。"""

    mp_dir: str
    target_path: str
    is_dir: bool
    mp_files: tuple[str, ...]
    media_kind: Optional[MediaKind]
    tmdb_id: Optional[int]
    title: str
    category: Optional[str] = None


def _extract_media_kind(
    mediainfo: Any, *, mp_dir: str, target_path: str, directory_media_types: Sequence[tuple[str, MediaKind]]
) -> tuple[bool, Optional[MediaKind]]:
    raw_type = field_of(mediainfo, "type")
    if raw_type is MediaType.MOVIE:
        return True, "movie"
    if raw_type is MediaType.TV:
        return True, "show"
    if raw_type is MediaType.MUSIC:
        return False, None
    text = str(raw_type.value if hasattr(raw_type, "value") else (raw_type or "")).strip().lower()
    if text in {"电影", "movie"}:
        return True, "movie"
    if text in {"电视剧", "show", "tv", "episode"}:
        return True, "show"
    if text in {"音乐", "music", "音频", "audio", "未知"}:
        return False, None
    return True, _infer_media_kind({}, mp_dir=mp_dir, target_path=target_path, directory_media_types=directory_media_types)


def _extract_tmdb_id(mediainfo: Any) -> Optional[int]:
    if (direct := parse_positive_int(field_of(mediainfo, "tmdb_id"))) is not None:
        return direct
    source = field_of(mediainfo, "media_source")
    if source == MediaSource.TMDB or str(source or "").strip().lower() == "themoviedb":
        return parse_positive_int(field_of(mediainfo, "media_id"))
    return None


def _display_title(mediainfo: Any, mp_dir: str) -> str:
    if title_year := str(field_of(mediainfo, "title_year") or "").strip():
        return title_year
    if title := str(field_of(mediainfo, "title") or "").strip():
        year = str(field_of(mediainfo, "year") or "").strip()
        return f"{title} ({year})" if year else title
    segs = path_parts(mp_dir)
    if len(segs) >= 2 and _SEASON_DIR_RE.match(segs[-1]):
        return f"{segs[-2]} / {segs[-1]}"
    return segs[-1] if segs else mp_dir


def parse_transfer_complete(
    event_data: Any, *, directory_media_types: Sequence[tuple[str, MediaKind]] = ()
) -> Optional[ParsedTransferTarget]:
    """统一解析 TransferComplete 事件；失败、非本地存储或非影视整理返回 None。"""
    data = as_mapping(event_data)
    transferinfo = data.get("transferinfo")
    if transferinfo is None or not bool(field_of(transferinfo, "success", False)):
        return None
    target_item, target_diritem = field_of(transferinfo, "target_item"), field_of(transferinfo, "target_diritem")
    storage = field_of(target_item, "storage") or field_of(target_diritem, "storage")
    if not is_local_storage(str(storage).strip() if storage is not None else None):
        return None

    raw_target = str(field_of(target_item, "path") or "").strip()
    raw_dir = str(field_of(target_diritem, "path") or "").strip()
    if raw_target:
        is_dir = field_of(target_item, "type") == "dir" or raw_target.endswith("/")
        target_path = normalize_posix_path(raw_target)
        mp_dir = target_path if is_dir else _parent(target_path)
    elif raw_dir:
        is_dir = True
        target_path = mp_dir = normalize_posix_path(raw_dir)
    else:
        return None
    if not mp_dir or mp_dir == "/":
        return None

    mediainfo = data.get("mediainfo")
    supported, media_kind = _extract_media_kind(
        mediainfo, mp_dir=mp_dir, target_path=target_path, directory_media_types=directory_media_types
    )
    if not supported:
        return None
    # 原盘目录按目录核对，不把目录内全部附属文件加入逐文件清单。
    mp_files = (target_path,) if (not is_dir and target_path) else ()
    category = str(field_of(mediainfo, "category") or "").strip() or None
    return ParsedTransferTarget(
        mp_dir=mp_dir, target_path=target_path, is_dir=is_dir, mp_files=mp_files,
        media_kind=media_kind, tmdb_id=_extract_tmdb_id(mediainfo), title=_display_title(mediainfo, mp_dir), category=category,
    )


def _shared_suffix_len(a: tuple[str, ...], b: tuple[str, ...]) -> int:
    count = 0
    for seg_a, seg_b in zip(reversed(a), reversed(b)):
        if seg_a != seg_b:
            break
        count += 1
    return count


def _candidate_root_ancestors(mp_dir: str, media_kind: Optional[MediaKind], configured_local_roots: Sequence[str]) -> list[str]:
    segs = path_parts(mp_dir)
    item_root = _parent(mp_dir) if (media_kind != "movie" and len(segs) >= 2 and _SEASON_DIR_RE.match(segs[-1])) else mp_dir
    if not item_root or item_root == "/":
        item_root = mp_dir
    configured = {n for raw in configured_local_roots if (n := normalize_posix_path(raw)) and n != "/"}
    ancestors: list[str] = []
    # 平铺电影目录恰好等于已配置的本地媒体库根目录时，允许该根目录参与前缀对应。
    if media_kind != "show" and mp_dir in configured:
        ancestors.append(mp_dir)
    cur = _parent(item_root)
    while cur and cur != "/":
        if cur not in ancestors:
            ancestors.append(cur)
        if not (nxt := _parent(cur)) or nxt == cur:
            break
        cur = nxt
    return [a for a in ancestors if a in configured] + [a for a in ancestors if a not in configured]


def _relative_item_parts(local_parts: Sequence[ActivePlexPart], location: str, section_type: str) -> dict[str, list[ActivePlexPart]]:
    """按剧集或影片目录相对库根的路径分组 Plex 本地文件（如 国产剧/狂飙 (2023)）。"""
    norm_loc = normalize_posix_path(location)
    if not norm_loc:
        return {}
    loc_path = PurePosixPath(norm_loc)
    grouped: dict[str, list[ActivePlexPart]] = {}
    for part in local_parts:
        if not is_relative_to(part.part_file, norm_loc, strict=True):
            continue
        item_dir = part.plex_dir
        if section_type == "show":
            segs = path_parts(item_dir)
            if len(segs) >= 2 and _SEASON_DIR_RE.match(segs[-1]):
                item_dir = _parent(item_dir)
            elif len(segs) >= 3 and _SEASON_DIR_RE.match(segs[-2]):
                item_dir = _parent(_parent(item_dir))
        if item_dir and is_relative_to(item_dir, norm_loc, strict=True):
            rel = PurePosixPath(item_dir).relative_to(loc_path).as_posix()
            if rel and rel != ".":
                grouped.setdefault(rel, []).append(part)
    return grouped


def _has_independent_local_match(
    mp_root: str,
    loc_path: PurePosixPath,
    rel_parts: Sequence[ActivePlexPart],
    entry: _PendingRefresh,
    entry_files_folded: set[tuple[str, ...]],
) -> bool:
    """仅当该目录在 Plex 已有不属于本次整理的文件且在 MoviePilot 同一相对路径实际存在时，才算对上。"""
    for part in rel_parts:
        part_rel = PurePosixPath(part.part_file).relative_to(loc_path).as_posix()
        mp_file = normalize_posix_path(f"{mp_root}/{part_rel}")
        if entry_files_folded:
            if fold_parts(path_parts(mp_file)) in entry_files_folded:
                continue
        elif is_relative_to(mp_file, entry.mp_dir):
            continue
        if os.path.lexists(mp_file):
            return True
    return False


def _join_plex_dir(base_loc: str, mp_root: str, mp_dir: str) -> str:
    rel = PurePosixPath(normalize_posix_path(mp_dir)).relative_to(PurePosixPath(normalize_posix_path(mp_root))).as_posix()
    return normalize_posix_path(base_loc) if (not rel or rel == ".") else normalize_posix_path(f"{base_loc}/{rel}")


def _map_file_pairs(mp_files: Sequence[str], mp_dir: str, plex_dir: str) -> dict[str, str]:
    norm_mp, norm_plex = normalize_posix_path(mp_dir), normalize_posix_path(plex_dir)
    return {
        nf: normalize_posix_path(f"{norm_plex}/{PurePosixPath(nf).relative_to(PurePosixPath(norm_mp)).as_posix()}")
        for f in sorted(set(mp_files))
        if (nf := normalize_posix_path(f)) and is_relative_to(nf, norm_mp, strict=True)
    }


def _server_lib_sig(server: PlexServerStatus) -> tuple[Any, ...]:
    return (server.host, tuple((lib.id, lib.type, tuple(lib.locations)) for lib in server.libraries))


@dataclass(slots=True)
class _PendingRefresh:
    mp_dir: str
    media_kind: Optional[MediaKind]
    title: str
    mp_files: set[str]
    first_at: float
    ready_at: float


@dataclass(slots=True)
class _PendingVerify:
    server_name: str
    section_id: str
    section_type: str
    mp_dir: str
    plex_dir: str
    title: str
    file_pairs: dict[str, str] = field(default_factory=dict)
    check_at: float = 0.0


@dataclass(frozen=True, slots=True)
class _ResolvedScanTarget:
    server_name: str
    section_id: str
    section_type: str
    plex_dir: str
    file_pairs: dict[str, str]


class TransferRefreshManager:
    """管理本地整理完成后的防抖局部扫描、一次性入库核对与用户手动重新检查。"""

    def __init__(
        self,
        *,
        client: CirvelHttpClient,
        save_log: Callable[[dict[str, Any]], None] = lambda _: None,
        wake_worker: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.time,
        debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
        max_debounce_seconds: float = DEFAULT_MAX_DEBOUNCE_SECONDS,
        verify_delay_seconds: float = DEFAULT_VERIFY_DELAY_SECONDS,
        recent_page_limit: int = RECENT_PAGE_LIMIT,
    ) -> None:
        self._client = client
        self._attention = AttentionStore(save_log=save_log, log_label="整理刷新提示")
        self._wake_worker, self._clock = wake_worker, clock
        self._debounce_seconds = max(0.0, float(debounce_seconds))
        self._max_debounce_seconds = max(self._debounce_seconds, float(max_debounce_seconds))
        self._verify_delay_seconds = max(0.0, float(verify_delay_seconds))
        self._recent_page_limit = max(1, int(recent_page_limit))
        self._lock = threading.RLock()
        self._enabled = True
        self._pending_refreshes: dict[str, _PendingRefresh] = {}
        self._pending_verifies: dict[tuple[str, str, str], _PendingVerify] = {}
        self._reported_unmatched_dirs: set[str] = set()
        self._root_cache: dict[tuple[str, str, Optional[MediaKind]], tuple[tuple[Any, ...], list[tuple[str, str, str]]]] = {}

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def configure(self, *, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            if not self._enabled:
                self._pending_refreshes.clear()
                self._pending_verifies.clear()
                self._root_cache.clear()

    def load_persisted(self, raw: Any) -> None:
        items = self._attention.load(raw)
        with self._lock:
            self._reported_unmatched_dirs = {a.location for a in items if a.item_id.startswith("refresh_unmatched:") and a.location}

    def ignore_attention(self, item_id: str) -> bool:
        return self._attention.ignore(item_id)

    def _add_notice(self, item_id: str, title: str, reason: str, location: str) -> None:
        self._attention.add(
            AttentionItem(item_id=item_id, title=title, reason=reason, location=location, retryable=True, created_at=self._clock())
        )

    def retry_attention(self, item_id: str) -> bool:
        """用户点击「重新检查」时将该目录重新放回待刷新队列，走同一条扫描与核对流程。"""
        if not self.enabled:
            return False
        att = self._attention.get(item_id)
        if att is None or not att.retryable or not att.location:
            return False
        mp_dir = normalize_posix_path(att.location)
        if not mp_dir or mp_dir == "/":
            return False
        now = self._clock()
        with self._lock:
            self._reported_unmatched_dirs.discard(mp_dir)
            self._pending_refreshes[mp_dir] = _PendingRefresh(mp_dir, None, att.title, set(), now, now)
        self._wake_worker()
        return True

    def get_status(self) -> TransferRefreshStatus:
        with self._lock:
            return TransferRefreshStatus(
                enabled=self._enabled,
                pending_count=len(self._pending_refreshes) + len(self._pending_verifies),
                attention_items=self._attention.list_items(),
            )

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._pending_refreshes or self._pending_verifies)

    def next_wait_seconds(self) -> Optional[float]:
        now = self._clock()
        with self._lock:
            deadlines = [r.ready_at for r in self._pending_refreshes.values()] + [v.check_at for v in self._pending_verifies.values()]
        return min((max(0.0, d - now) for d in deadlines), default=None)

    def enqueue_transfer_target(self, target: Optional[ParsedTransferTarget]) -> bool:
        if not self.enabled or target is None:
            return False
        now = self._clock()
        with self._lock:
            existing = self._pending_refreshes.get(target.mp_dir)
            if existing is None:
                self._pending_refreshes[target.mp_dir] = _PendingRefresh(
                    target.mp_dir, target.media_kind, target.title, set(target.mp_files), now, now + self._debounce_seconds
                )
            else:
                existing.mp_files.update(target.mp_files)
                existing.media_kind = existing.media_kind or target.media_kind
                existing.ready_at = min(existing.first_at + self._max_debounce_seconds, now + self._debounce_seconds)
        self._wake_worker()
        return True

    def _score_locations(
        self,
        entry: _PendingRefresh,
        ancestors: Sequence[str],
        candidate_libs: Sequence[PlexLibraryInfo],
        parts_by_lib: Mapping[str, Sequence[ActivePlexPart]],
    ) -> tuple[int, Optional[tuple[str, str, list[PlexLibraryInfo]]]]:
        """按剧/影片层级相对库根的同级命中数与末尾目录相同段数打分，唯一最高 (mp_root, loc) 返回全部共享该目录的库。"""
        entry_files_folded = {fold_parts(path_parts(f)) for f in entry.mp_files}
        by_pair: dict[tuple[str, str], tuple[tuple[int, int], list[PlexLibraryInfo]]] = {}
        for lib in candidate_libs:
            parts = parts_by_lib.get(lib.id, ())
            local_parts = [p for p in parts if not p.part_file.lower().endswith(".strm")]
            strm_parts = [p for p in parts if p.part_file.lower().endswith(".strm")]
            for loc in lib.locations:
                has_local = any(is_relative_to(p.part_file, loc, strict=True) for p in local_parts)
                if not has_local and any(is_relative_to(p.part_file, loc, strict=True) for p in strm_parts):
                    continue
                norm_loc = normalize_posix_path(loc)
                loc_path = PurePosixPath(norm_loc) if norm_loc else None
                rel_groups = _relative_item_parts(local_parts, loc, lib.type)
                loc_folded = fold_parts(path_parts(loc))
                for mp_root in ancestors:
                    siblings = (
                        sum(
                            1
                            for rel_parts in rel_groups.values()
                            if _has_independent_local_match(mp_root, loc_path, rel_parts, entry, entry_files_folded)
                        )
                        if loc_path is not None
                        else 0
                    )
                    suffix = _shared_suffix_len(fold_parts(path_parts(mp_root)), loc_folded) if loc_folded else 0
                    if siblings > 0 or suffix > 0:
                        pair = (mp_root, loc)
                        prev = by_pair.get(pair)
                        if prev is None:
                            by_pair[pair] = ((siblings, suffix), [lib])
                        else:
                            best_sc = max(prev[0], (siblings, suffix))
                            libs = prev[1] if lib in prev[1] else [*prev[1], lib]
                            by_pair[pair] = (best_sc, libs)
        if not by_pair:
            return 0, None
        max_score = max(v[0] for v in by_pair.values())
        top = [(pair, libs) for pair, (sc, libs) in by_pair.items() if sc == max_score]
        if len(top) != 1:
            return max_score[0], None
        (mp_root, best_loc), libs = top[0]
        return max_score[0], (mp_root, best_loc, libs)

    def _resolve_server_targets(
        self,
        entry: _PendingRefresh,
        server: PlexServerStatus,
        endpoint: PlexServerEndpoint,
        *,
        configured_local_roots: Sequence[str],
        recent_cache: dict[tuple[str, str], tuple[list[ActivePlexPart], bool]],
        full_cache: dict[tuple[str, str], list[ActivePlexPart]],
    ) -> list[_ResolvedScanTarget]:
        candidate_libs = [
            lib for lib in server.libraries
            if lib.type in SUPPORTED_SECTION_TYPES and (entry.media_kind is None or lib.type == entry.media_kind) and lib.locations
        ]
        if not candidate_libs:
            return []

        # 1. 同前缀直接命中（允许目标就是库根，同台多个库共用该目录时全部扫）。
        direct_targets: list[_ResolvedScanTarget] = []
        for lib in candidate_libs:
            matched_locs = [loc for loc in lib.locations if is_relative_to(entry.mp_dir, loc)]
            if matched_locs:
                pairs = _map_file_pairs(sorted(entry.mp_files), entry.mp_dir, entry.mp_dir)
                direct_targets.append(_ResolvedScanTarget(server.name, lib.id, lib.type, entry.mp_dir, pairs))
        if direct_targets:
            return direct_targets

        # 2. 前缀不同：先查内存根目录映射缓存（库列表变化时作废），未命中再读样本页打分。
        ancestors = _candidate_root_ancestors(entry.mp_dir, entry.media_kind, configured_local_roots)
        if not ancestors:
            return []
        lib_sig = _server_lib_sig(server)
        with self._lock:
            for k in [k for k, (sig, _) in self._root_cache.items() if k[0] == server.name and sig != lib_sig]:
                self._root_cache.pop(k, None)
            for mp_root in ancestors:
                cached = self._root_cache.get((server.name, mp_root, entry.media_kind))
                if cached is not None:
                    _, mapped_libs = cached
                    return [
                        _ResolvedScanTarget(
                            server.name, sec_id, sec_type,
                            (pdir := _join_plex_dir(plex_loc, mp_root, entry.mp_dir)),
                            _map_file_pairs(sorted(entry.mp_files), entry.mp_dir, pdir),
                        )
                        for sec_id, sec_type, plex_loc in mapped_libs
                    ]

        recent_by_lib: dict[str, list[ActivePlexPart]] = {}
        incomplete_libs: list[PlexLibraryInfo] = []
        for lib in candidate_libs:
            ckey = (server.name, lib.id)
            if ckey not in recent_cache:
                try:
                    recent_cache[ckey] = self._client.fetch_section_recent_parts(endpoint, lib.id, lib.type, limit=self._recent_page_limit)
                except PlexClientError as exc:
                    logger.warning(f"Cirvel 刷新前读取 Plex「{server.name}」媒体库「{lib.title}」样本失败：{exc}")
                    recent_cache[ckey] = ([], True)
            parts, is_complete = recent_cache[ckey]
            recent_by_lib[lib.id] = parts
            if not is_complete:
                incomplete_libs.append(lib)

        best_siblings, winner = self._score_locations(entry, ancestors, candidate_libs, recent_by_lib)
        if (winner is None or best_siblings == 0) and incomplete_libs:
            full_by_lib = dict(recent_by_lib)
            for lib in incomplete_libs:
                ckey = (server.name, lib.id)
                if ckey not in full_cache:
                    try:
                        full_cache[ckey] = self._client.fetch_section_active_parts(endpoint, lib.id, lib.type)
                    except PlexClientError as exc:
                        logger.warning(f"Cirvel 刷新前读取 Plex「{server.name}」媒体库「{lib.title}」失败：{exc}")
                        full_cache[ckey] = recent_by_lib[lib.id]
                full_by_lib[lib.id] = full_cache[ckey]
            best_siblings, winner = self._score_locations(entry, ancestors, candidate_libs, full_by_lib)

        if winner is None:
            return []
        mp_root, best_loc, winning_libs = winner
        # 仅当同级本地目录实际命中（siblings > 0）才缓存，凭末尾目录名猜中不记入缓存。
        if best_siblings > 0:
            with self._lock:
                self._root_cache[(server.name, mp_root, entry.media_kind)] = (
                    lib_sig,
                    [(lib.id, lib.type, best_loc) for lib in winning_libs],
                )
        plex_dir = _join_plex_dir(best_loc, mp_root, entry.mp_dir)
        pairs = _map_file_pairs(sorted(entry.mp_files), entry.mp_dir, plex_dir)
        return [_ResolvedScanTarget(server.name, lib.id, lib.type, plex_dir, pairs) for lib in winning_libs]

    def process_pending(
        self,
        *,
        servers: Sequence[PlexServerStatus],
        endpoints_by_name: Mapping[str, PlexServerEndpoint],
        configured_local_roots: Sequence[str] = (),
        should_stop: Callable[[], bool] = lambda: False,
    ) -> Optional[float]:
        if not self.enabled or should_stop():
            return None
        # 服务器列表尚未同步完成时不取出待办，也返回 None 避免后台线程空转。
        if not servers or all(s.libraries_synced_at is None and s.libraries_error is None for s in servers):
            return None
        now = self._clock()
        with self._lock:
            due_refresh_keys = [k for k, v in self._pending_refreshes.items() if v.ready_at <= now]
            due_verify_keys = [k for k, v in self._pending_verifies.items() if v.check_at <= now]
        if due_refresh_keys:
            self._process_due_refreshes(
                due_refresh_keys, servers=servers, endpoints_by_name=endpoints_by_name,
                configured_local_roots=configured_local_roots, should_stop=should_stop,
            )
        if due_verify_keys and not should_stop():
            self._process_due_verifies(due_verify_keys, endpoints_by_name=endpoints_by_name, should_stop=should_stop)
        return self.next_wait_seconds()

    def _process_due_refreshes(
        self,
        due_keys: Sequence[str],
        *,
        servers: Sequence[PlexServerStatus],
        endpoints_by_name: Mapping[str, PlexServerEndpoint],
        configured_local_roots: Sequence[str],
        should_stop: Callable[[], bool],
    ) -> None:
        synced = [s for s in servers if s.libraries_synced_at is not None and s.libraries_error is None and s.name in endpoints_by_name]
        recent_cache: dict[tuple[str, str], tuple[list[ActivePlexPart], bool]] = {}
        full_cache: dict[tuple[str, str], list[ActivePlexPart]] = {}

        for mp_dir in due_keys:
            if should_stop():
                return
            with self._lock:
                entry = self._pending_refreshes.pop(mp_dir, None)
            if entry is None:
                continue
            try:
                self._handle_single_refresh(
                    entry, synced=synced, endpoints_by_name=endpoints_by_name,
                    configured_local_roots=configured_local_roots, recent_cache=recent_cache, full_cache=full_cache,
                    should_stop=should_stop,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 处理整理后刷新「{entry.mp_dir}」出错：{exc}")

    def _handle_single_refresh(
        self,
        entry: _PendingRefresh,
        *,
        synced: Sequence[PlexServerStatus],
        endpoints_by_name: Mapping[str, PlexServerEndpoint],
        configured_local_roots: Sequence[str],
        recent_cache: dict[tuple[str, str], tuple[list[ActivePlexPart], bool]],
        full_cache: dict[tuple[str, str], list[ActivePlexPart]],
        should_stop: Callable[[], bool],
    ) -> None:
        if not synced:
            self._report_unmatched_once(entry, f"暂未读取到 Plex 媒体库列表，未对目录「{entry.mp_dir}」发起扫描，请核对 Plex 连接状态与媒体库目录配置")
            return
        targets: list[_ResolvedScanTarget] = []
        for srv in synced:
            if should_stop():
                return
            targets.extend(
                self._resolve_server_targets(
                    entry, srv, endpoints_by_name[srv.name],
                    configured_local_roots=configured_local_roots, recent_cache=recent_cache, full_cache=full_cache,
                )
            )
        if not targets:
            self._report_unmatched_once(
                entry,
                f"无法自动对应整理目录「{entry.mp_dir}」与 Plex 媒体库目录，未触发整库扫描，请核对 MoviePilot 目标目录与 Plex 媒体库挂载路径及目录命名是否一致",
            )
            return

        with self._lock:
            self._reported_unmatched_dirs.discard(entry.mp_dir)
        self._attention.clear(f"refresh_unmatched:{entry.mp_dir}")
        now = self._clock()
        for target in targets:
            if should_stop() or (ep := endpoints_by_name.get(target.server_name)) is None:
                continue
            scan_att_id = f"refresh_scan_failed:{target.server_name}:{entry.mp_dir}"
            try:
                self._client.refresh_section_path(ep, target.section_id, target.plex_dir)
            except PlexClientError as exc:
                logger.warning(f"Cirvel 通知 Plex「{target.server_name}」扫描「{target.plex_dir}」失败：{exc}")
                self._add_notice(scan_att_id, entry.title, f"通知 Plex「{target.server_name}」局部扫描失败（{exc}），请核对 Plex 服务状态", entry.mp_dir)
                continue

            self._attention.clear(scan_att_id)
            logger.info(f"Cirvel 已通知 Plex「{target.server_name}」局部扫描：{target.plex_dir}（来源目录 {entry.mp_dir}，共 {len(target.file_pairs)} 个文件）")
            vkey = (target.server_name, target.section_id, target.plex_dir)
            with self._lock:
                if (ev := self._pending_verifies.get(vkey)) is None:
                    self._pending_verifies[vkey] = _PendingVerify(
                        target.server_name, target.section_id, target.section_type, entry.mp_dir, target.plex_dir,
                        entry.title, dict(target.file_pairs), now + self._verify_delay_seconds,
                    )
                else:
                    if target.file_pairs:
                        ev.file_pairs.update(target.file_pairs)
                    ev.check_at = now + self._verify_delay_seconds

    def _report_unmatched_once(self, entry: _PendingRefresh, reason: str) -> None:
        with self._lock:
            if entry.mp_dir in self._reported_unmatched_dirs:
                return
            self._reported_unmatched_dirs.add(entry.mp_dir)
        logger.warning(f"Cirvel 整理后刷新跳过未对应目录：{entry.mp_dir}")
        self._add_notice(f"refresh_unmatched:{entry.mp_dir}", entry.title, reason, entry.mp_dir)

    def _filter_missing(self, srv_name: str, items: Sequence[_PendingVerify], parts: Sequence[ActivePlexPart]) -> list[tuple[_PendingVerify, list[str]]]:
        seen = {fold_parts(path_parts(p.part_file)) for p in parts}
        unconfirmed: list[tuple[_PendingVerify, list[str]]] = []
        for item in items:
            if item.file_pairs:
                missing = [pf for pf in sorted(item.file_pairs.values()) if fold_parts(path_parts(pf)) not in seen]
                entered = not missing
            else:
                missing, entered = [], any(is_relative_to(p.part_file, item.plex_dir) for p in parts)
            if entered:
                self._attention.clear(f"refresh_missing:{srv_name}:{item.mp_dir}")
            else:
                unconfirmed.append((item, missing))
        return unconfirmed

    def _defer_verifies(self, items: Sequence[_PendingVerify]) -> None:
        next_at = self._clock() + self._verify_delay_seconds
        with self._lock:
            for item in items:
                vkey = (item.server_name, item.section_id, item.plex_dir)
                item.check_at = next_at
                self._pending_verifies.setdefault(vkey, item)

    def _process_due_verifies(
        self, due_keys: Sequence[tuple[str, str, str]], *, endpoints_by_name: Mapping[str, PlexServerEndpoint], should_stop: Callable[[], bool]
    ) -> None:
        grouped: dict[tuple[str, str, str], list[_PendingVerify]] = {}
        for vkey in due_keys:
            if should_stop():
                return
            with self._lock:
                item = self._pending_verifies.pop(vkey, None)
            if item is None:
                continue
            if item.file_pairs:
                # 核对前去掉本地磁盘上已不在的文件（例如洗版换掉的旧文件）。
                item.file_pairs = {mp: pf for mp, pf in item.file_pairs.items() if os.path.lexists(mp)}
                if not item.file_pairs:
                    self._attention.clear(f"refresh_missing:{item.server_name}:{item.mp_dir}")
                    continue
            grouped.setdefault((item.server_name, item.section_id, item.section_type), []).append(item)

        for (srv_name, sec_id, sec_type), items in grouped.items():
            if should_stop() or (ep := endpoints_by_name.get(srv_name)) is None:
                continue
            try:
                batch_files = sum(max(1, len(it.file_pairs)) for it in items)
                page_limit = min(MAX_RECENT_PAGE_LIMIT, max(self._recent_page_limit, batch_files * 2))
                recent_parts, is_complete = self._client.fetch_section_recent_parts(ep, sec_id, sec_type, limit=page_limit)
            except PlexClientError as exc:
                logger.warning(f"Cirvel 核对 Plex「{srv_name}」媒体库入库状态失败：{exc}")
                for item in items:
                    self._add_notice(
                        f"refresh_missing:{srv_name}:{item.mp_dir}", item.title,
                        f"已发起扫描但无法向 Plex「{srv_name}」核对入库结果（{exc}），请核对目录「{item.mp_dir}」", item.mp_dir,
                    )
                continue
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 核对 Plex「{srv_name}」入库状态出错：{exc}")
                continue

            unconfirmed = self._filter_missing(srv_name, items, recent_parts)
            if not unconfirmed or should_stop():
                continue

            # 最近一页未找到时先确认 Plex 是否仍在扫描；正在扫描则再等 5 分钟，不读整库也不提示。
            try:
                if self._client.is_server_scanning(ep):
                    self._defer_verifies([item for item, _ in unconfirmed])
                    continue
            except PlexClientError as exc:
                logger.warning(f"Cirvel 检查 Plex「{srv_name}」扫描状态失败：{exc}")

            if not is_complete and not should_stop():
                try:
                    full_parts = self._client.fetch_section_active_parts(ep, sec_id, sec_type)
                except PlexClientError as exc:
                    logger.warning(f"Cirvel 补查 Plex「{srv_name}」完整媒体库失败：{exc}")
                else:
                    unconfirmed = self._filter_missing(srv_name, [item for item, _ in unconfirmed], full_parts)

            for item, missing in unconfirmed:
                detail = f"仍有 {len(missing)} 个新整理文件未入库" if len(missing) > 1 else "未在媒体库中看到新片入库"
                self._add_notice(
                    f"refresh_missing:{srv_name}:{item.mp_dir}", item.title,
                    f"已通知 Plex「{srv_name}」局部扫描，但{detail}，请核对文件夹「{item.mp_dir}」的命名、挂载路径或权限", item.mp_dir,
                )

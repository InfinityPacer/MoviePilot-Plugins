"""
网盘双向联动（独立双开关，共用目录对应）与只读目录试算。

- cloud_delete_enabled：Plex 删 STRM 时先严格单文件删网盘视频，再与本地同口径清理白名单附属文件，
  仅在受控作品/季目录真正变空时删空目录（仅调 StorageChain.delete_file 与 list_files_strict，严禁 delete_media_file、list_files 与 any_files）；
- cloud_strm_remove_enabled：整理历史删网盘视频后按 HistoryDeleted 的 media_source/media_id/episodes
  经 plex_api.find_work_items 点查移除 Plex STRM 版本（旧宿主降级 title+year+seasons+dest）。
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Optional

from app.application.directory import DirectoryHelper
from app.chain.storage import StorageChain
from app.schemas.file import FileItem
from app.sdk.logging import logger
from app.sdk.services import StorageHelper

from .history import fetch_newer_transfers_for_dest, fetch_transfers_by_guids
from .plex_api import (
    SUPPORTED_SECTION_TYPES,
    PlexApi,
    PlexClientError,
    PlexMediaItemInfo,
    PlexPartInfo,
    PlexServerEndpoint,
)
from .schemas import (
    AttentionCategory,
    AttentionItem,
    CleanupFileRecord,
    CloudDirectoryCandidate,
    CloudMappingCandidatesData,
    CloudMappingPreviewData,
    CloudMappingPreviewItem,
    CloudMappingPreviewRequest,
    CloudMappingsData,
    CloudPathMapping,
    CloudStorageInfo,
    IntegrationEvent,
    PendingJob,
    PlexDirectoryCandidate,
    PlexServerStatus,
    RecentCleanupActivity,
)
from .store import (
    DISC_DIR_RE,
    EPISODE_FILE_RE,
    RELEASE_GROUP_PREFIX_RE,
    SEASON_DIR_RE,
    WORK_YEAR_WITH_TITLE_RE,
    StateStore,
    activity_summary,
    as_mapping,
    extract_guids_with_path_fallback,
    fold_name,
    fold_parts,
    has_valid_size,
    host_video_extensions,
    is_companion_file,
    is_local_storage,
    is_record_newer_than,
    is_relative_to,
    is_strm_or_video,
    is_vlib_path,
    is_work_aux_dir,
    job_counted_item_key,
    matches_work_folder_name,
    media_stem,
    normalize_posix_path,
    parent_dir,
    parse_optional_int,
    parse_positive_int,
    path_parts,
    record_media_type,
    split_title_year,
    strip_strm_suffix,
)

_BACKOFF: tuple[float, ...] = (30.0, 60.0, 180.0, 600.0)
_EP_NUM_RE = re.compile(r"\d+")
_KNOWN_AUX_SUBDIRS = frozenset(
    {
        "subs",
        "sub",
        "subtitles",
        "字幕",
        "extrafanart",
        "extrathumbs",
        "actors",
        ".actors",
        "metadata",
    }
)
_TITLE_TAIL_SPLIT_RE = re.compile(r"\s*(?:\[\d{1,3}\]|【\d{1,3}】|\s-\s*(?:ep?\s*)?\d{1,4}\b)", re.IGNORECASE)


class CloudSyncError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        category: AttentionCategory = "manual_check",
        retryable: bool = True,
        manual_retry_only: bool = False,
        location: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.retryable = retryable
        self.manual_retry_only = manual_retry_only
        self.location = location


def _mapping_id(server_id: Optional[str], plex_prefix: str, storage: str, cloud_prefix: str) -> str:
    return hashlib.sha1(f"{server_id or ''}|{plex_prefix}|{storage}|{cloud_prefix}".encode()).hexdigest()[:12]


def _video_stem(filename: str, video_exts: frozenset[str]) -> Optional[str]:
    p = PurePosixPath(filename)
    return p.stem if p.suffix.lower() in video_exts else None


def _join_posix(prefix: str, rel: str) -> str:
    base, tail = normalize_posix_path(prefix), rel.strip("/")
    if tail in {"", "."}:
        return base or "/"
    return f"/{tail}" if base == "/" else f"{base}/{tail}"


class CloudStorage:
    """对宿主 StorageChain / StorageHelper / DirectoryHelper 的安全薄封装（严禁 delete_media_file）。"""

    def __init__(
        self,
        *,
        chain_factory: Callable[[], Any] = StorageChain,
        helper_factory: Callable[[], Any] = StorageHelper,
        directory_helper_factory: Callable[[], Any] = DirectoryHelper,
    ) -> None:
        self._chain_factory = chain_factory
        self._helper_factory = helper_factory
        self._directory_helper_factory = directory_helper_factory

    def list_cloud_storages(self) -> list[CloudStorageInfo]:
        out: list[CloudStorageInfo] = []
        for c in self._helper_factory().get_storagies() or ():
            sid = str(c.id or "").strip()
            st = str(c.type or "").strip()
            if sid and not is_local_storage(sid) and st != "local":
                out.append(CloudStorageInfo(id=sid, name=str(c.name or sid), type=st or sid))
        return out

    def get_storage_info(self, storage_id: str) -> Optional[CloudStorageInfo]:
        target = storage_id.strip()
        if not target or is_local_storage(target):
            return None
        c = self._helper_factory().get_storage(target)
        if c is None or is_local_storage(c.id) or c.type == "local":
            return None
        sid = str(c.id or target)
        return CloudStorageInfo(id=sid, name=str(c.name or sid), type=str(c.type or sid))

    def get_file_item_strict(self, storage: str, path: str) -> Optional[FileItem]:
        return self._chain_factory().get_file_item_strict(storage=storage, path=Path(path))

    def list_dir_once(
        self,
        storage: str,
        dir_path: str,
    ) -> tuple[Literal["ok", "not_found", "not_dir", "empty"], list[FileItem]]:
        norm = normalize_posix_path(dir_path) or "/"
        chain = self._chain_factory()
        if norm == "/":
            dir_item = FileItem(storage=storage, type="dir", path="/", name="/")
        else:
            found = chain.get_file_item_strict(storage=storage, path=Path(norm))
            if found is None:
                return "not_found", []
            if found.type != "dir":
                return "not_dir", []
            dir_item = found
        entries = chain.list_files_strict(dir_item)
        return ("empty", []) if not entries else ("ok", list(entries))

    def get_media_cleanup_root(self, item: FileItem) -> Optional[str]:
        try:
            root = self._directory_helper_factory().get_media_cleanup_root(item)
        except Exception:  # noqa: BLE001
            return None
        return normalize_posix_path(str(root)) if root is not None else None

    def delete_single_file(self, item: FileItem) -> bool:
        if item.type != "file":
            raise CloudSyncError("目标不是普通文件，拒绝删除网盘文件夹", retryable=False, location=item.path)
        return bool(self._chain_factory().delete_file(item))

    def delete_empty_dir(self, item: FileItem, *, stop_root: str) -> bool:
        """在确认边界、路径深度且严格复核目录已为空后删除网盘目录，绝不删除非空目录、根目录或边界本身。"""
        if item.type != "dir":
            raise CloudSyncError("目标不是文件夹，拒绝按目录删除", retryable=False, location=item.path)
        target = normalize_posix_path(item.path or "")
        root = normalize_posix_path(stop_root)
        if not target or len(path_parts(target)) < 2:
            raise CloudSyncError("根目录或一级目录不允许删除", retryable=False, location=target or item.path)
        if not root or not is_relative_to(target, root, strict=True):
            raise CloudSyncError("目录未严格位于清理边界之下，拒绝删除", retryable=False, location=target)
        chain = self._chain_factory()
        # 宿主网盘 delete_file 对目录均为递归删树，删前再执行一次严格列举确认剩余 0 项。
        if chain.list_files_strict(item):
            return False
        return bool(chain.delete_file(item))


class CloudCleaner:
    """网盘正向删视频、反向移 STRM 与只读目录对应试算。"""

    def __init__(
        self,
        *,
        store: StateStore,
        plex_api: PlexApi,
        servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]],
        storage: Optional[CloudStorage] = None,
        poster_resolver: Optional[Callable[[Sequence[str], Literal["movie", "tv"]], Optional[str]]] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._plex_api = plex_api
        self._servers_provider = servers_provider
        self._storage = storage or CloudStorage()
        self._poster_resolver = poster_resolver
        self._clock = clock
        self._lock = threading.RLock()
        self._exec_lock = threading.Lock()
        self.delete_enabled = False
        self.strm_remove_enabled = False
        self._mappings: list[CloudPathMapping] = []

    @property
    def mappings(self) -> list[CloudPathMapping]:
        with self._lock:
            return [m.model_copy(deep=True) for m in self._mappings]

    def get_status(self) -> CloudMappingsData:
        return CloudMappingsData(
            enabled=self.delete_enabled,
            strm_remove_enabled=self.strm_remove_enabled,
            mappings=self.mappings,
        )

    def attention_items(self) -> list[AttentionItem]:
        with self._lock:
            missing_mappings = (self.delete_enabled or self.strm_remove_enabled) and not self._mappings
        if not missing_mappings:
            return []
        return [
            AttentionItem(
                item_id="cloud_mappings_missing",
                title="待配置网盘目录对应",
                category="manual_check",
                reason="已开启网盘联动但尚未配置网盘目录对应，请前往设置添加并试算目录对应",
                retryable=False,
                created_at=float(self._clock()),
            )
        ]

    def normalize_mappings(self, raw_mappings: Any) -> list[CloudPathMapping]:
        out: list[CloudPathMapping] = []
        seen: set[tuple[str, str]] = set()
        for e in raw_mappings if isinstance(raw_mappings, list) else ():
            if not isinstance(e, dict):
                continue
            pp = normalize_posix_path(str(e.get("plex_prefix") or ""))
            cp = normalize_posix_path(str(e.get("cloud_prefix") or ""))
            sr = str(e.get("storage") or "").strip()
            sid = str(e.get("server_id") or "").strip() or None
            dkey = (sid or "", fold_name(pp))
            if not pp or not cp or not sr or is_local_storage(sr) or is_vlib_path(pp) or dkey in seen:
                continue
            seen.add(dkey)
            info = self._storage.get_storage_info(sr)
            st_id, st_name = (info.id, info.name) if info is not None else (sr, sr)
            out.append(
                CloudPathMapping(
                    mapping_id=str(e.get("mapping_id") or "") or _mapping_id(sid, pp, st_id, cp),
                    plex_prefix=pp,
                    storage=st_id,
                    storage_name=str(e.get("storage_name") or st_name),
                    cloud_prefix=cp,
                    server_id=sid,
                )
            )
        return out

    def configure(self, *, delete_enabled: bool, strm_remove_enabled: bool, raw_mappings: Any) -> None:
        norm = self.normalize_mappings(raw_mappings)
        with self._lock:
            self.delete_enabled = bool(delete_enabled)
            self.strm_remove_enabled = bool(strm_remove_enabled)
            self._mappings = norm

    def resolve_storage_id(self, storage_ref: Optional[str]) -> str:
        raw = str(storage_ref or "").strip()
        if not raw or is_local_storage(raw):
            return "local"
        info = self._storage.get_storage_info(raw)
        return info.id if info is not None else raw

    def resolve_storage_label(self, storage_ref: Optional[str], preferred_name: Optional[str] = None) -> str:
        pref = str(preferred_name or "").strip()
        if pref and not is_local_storage(pref) and not pref.startswith("storage-"):
            return pref
        raw = str(storage_ref or "").strip()
        if raw and (info := self._storage.get_storage_info(raw)) is not None:
            name = str(info.name or "").strip()
            if name and not is_local_storage(name):
                return name
        return pref if (pref and not is_local_storage(pref)) else (raw or "cloud")

    def match_mapping(self, strm_path: str, *, server_id: Optional[str] = None) -> Optional[CloudPathMapping]:
        norm = normalize_posix_path(strm_path)
        if not norm or is_vlib_path(norm):
            return None
        with self._lock:
            cands = [
                (len(path_parts(m.plex_prefix)), int(bool(m.server_id)), m)
                for m in self._mappings
                if (not m.server_id or m.server_id == server_id) and is_relative_to(norm, m.plex_prefix, strict=True)
            ]
        if not cands:
            return None
        cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
        tied = [c[2] for c in cands if c[0] == cands[0][0] and c[1] == cands[0][1]]
        if len(tied) > 1:
            raise CloudSyncError(
                f"同一 STRM 目录命中 {len(tied)} 条同等层级目录对应，未删除",
                category="cloud_ambiguous",
                retryable=False,
                location=norm,
            )
        return tied[0].model_copy(deep=True)

    @staticmethod
    def mapped_cloud_path(m: CloudPathMapping, strm_path: str) -> str:
        rel = PurePosixPath(normalize_posix_path(strm_path)).relative_to(PurePosixPath(m.plex_prefix)).as_posix()
        return _join_posix(m.cloud_prefix, strip_strm_suffix(rel))

    def match_reverse_mappings(
        self,
        storage: str,
        cloud_path: str,
        *,
        server_id: Optional[str] = None,
    ) -> list[CloudPathMapping]:
        sid = self.resolve_storage_id(storage)
        norm = normalize_posix_path(cloud_path)
        if is_local_storage(sid) or not norm or norm.lower().endswith(".strm"):
            return []
        by_srv: dict[str, list[tuple[int, CloudPathMapping]]] = {}
        with self._lock:
            for m in self._mappings:
                same_srv = not server_id or not m.server_id or m.server_id == server_id
                if same_srv and m.storage == sid and is_relative_to(norm, m.cloud_prefix, strict=True):
                    by_srv.setdefault(m.server_id or "", []).append((len(path_parts(m.cloud_prefix)), m))
        out: list[CloudPathMapping] = []
        for es in by_srv.values():
            top = max(d for d, _ in es)
            out.extend(m.model_copy(deep=True) for d, m in es if d == top)
        return out

    @staticmethod
    def reverse_strm_candidates(m: CloudPathMapping, cloud_path: str, *, video_exts: frozenset[str]) -> tuple[str, ...]:
        rel = PurePosixPath(normalize_posix_path(cloud_path)).relative_to(PurePosixPath(m.cloud_prefix)).as_posix()
        mp = PurePosixPath(_join_posix(m.plex_prefix, rel))
        alt = mp.with_suffix(".strm").as_posix() if _video_stem(mp.name, video_exts) is not None else None
        full = f"{mp.as_posix()}.strm"
        return (full, alt) if (alt and alt != full) else (full,)

    def list_candidates(
        self,
        *,
        plex_server: Optional[str] = None,
        plex_section_id: Optional[str] = None,
        plex_parent: Optional[str] = None,
        storage: Optional[str] = None,
        cloud_parent: Optional[str] = None,
    ) -> CloudMappingCandidatesData:
        servers, endpoints = self._servers_provider()
        plex_roots = [
            PlexDirectoryCandidate(
                server_name=s.name,
                server_id=s.server_id,
                library_id=lib.id,
                library_title=lib.title,
                library_type=lib.type,
                path=loc,
            )
            for s in servers
            for lib in s.libraries
            if lib.type in SUPPORTED_SECTION_TYPES
            for loc in lib.locations
        ]
        plex_subdirs, plex_error = [], None
        if plex_section_id and plex_parent and (np := normalize_posix_path(plex_parent)) and not is_vlib_path(np):
            srv = next(
                (
                    s
                    for s in servers
                    if (not plex_server or s.name == plex_server or s.server_id == plex_server)
                    and any(lib.id == plex_section_id for lib in s.libraries)
                ),
                None,
            )
            if srv is None or (ep := endpoints.get(srv.name)) is None:
                plex_error = "未找到对应的 Plex 服务器连接配置"
            elif (
                lib := next((x for x in srv.libraries if x.id == plex_section_id), None)
            ) and lib.type in SUPPORTED_SECTION_TYPES:
                try:
                    plex_subdirs = self._plex_api.sample_section_strm_subdirs(ep, lib.id, lib.type, parent=np)
                except PlexClientError as exc:
                    plex_error = f"读取 Plex 目录失败：{exc}"
        storages, cloud_dirs, cloud_error = self._storage.list_cloud_storages(), [], None
        if storage:
            if (info := self._storage.get_storage_info(storage)) is None:
                cloud_error = f"未找到非本地存储「{storage}」"
            else:
                tp = normalize_posix_path(cloud_parent or "/") or "/"
                try:
                    st, entries = self._storage.list_dir_once(info.id, tp)
                    if st == "ok":
                        cloud_dirs = sorted(
                            (
                                CloudDirectoryCandidate(
                                    name=it.name or PurePosixPath(normalize_posix_path(it.path or "")).name,
                                    path=normalize_posix_path(it.path or ""),
                                )
                                for it in entries
                                if it.type == "dir" and normalize_posix_path(it.path or "")
                            ),
                            key=lambda d: d.path,
                        )
                    elif st != "empty":
                        err_map = {
                            "not_found": f"网盘目录「{tp}」不存在",
                            "not_dir": f"网盘路径「{tp}」不是文件夹",
                        }
                        cloud_error = err_map[st]
                except Exception:  # noqa: BLE001
                    cloud_error = f"存储「{info.name}」列举目录失败，可直接输入路径或稍后重试"
        return CloudMappingCandidatesData(
            plex_roots=plex_roots,
            plex_subdirs=plex_subdirs,
            plex_error=plex_error,
            storages=storages,
            cloud_dirs=cloud_dirs,
            cloud_error=cloud_error,
        )

    def _resolve_by_mapping(
        self,
        m: CloudPathMapping,
        strm_path: str,
        *,
        video_exts: frozenset[str],
    ) -> Optional[FileItem]:
        mapped = self.mapped_cloud_path(m, strm_path)
        mp = PurePosixPath(mapped)
        if _video_stem(mp.name, video_exts) is not None:
            try:
                it = self._storage.get_file_item_strict(m.storage, mapped)
            except Exception as exc:  # noqa: BLE001
                raise CloudSyncError(
                    f"查询网盘文件「{mapped}」失败，稍后重试", category="disk_offline", location=mapped
                ) from exc
            if it is not None and it.type != "file":
                raise CloudSyncError(
                    f"网盘路径「{mapped}」是文件夹而不是文件，未删除", retryable=False, location=mapped
                )
            return it
        parent = normalize_posix_path(mp.parent.as_posix()) or "/"
        try:
            st, entries = self._storage.list_dir_once(m.storage, parent)
        except Exception as exc:  # noqa: BLE001
            raise CloudSyncError(
                f"列举网盘目录「{parent}」失败，稍后重试", category="disk_offline", location=parent
            ) from exc
        if st == "not_dir":
            raise CloudSyncError(f"网盘路径「{parent}」不是文件夹，未删除", retryable=False, location=parent)
        if st in {"not_found", "empty"}:
            return None
        tf, vids, mdir = fold_name(mp.name), [], None
        for e in entries:
            en = e.name or PurePosixPath(normalize_posix_path(e.path or "")).name
            if e.type == "dir" and fold_name(en) == tf:
                mdir = e
            elif e.type == "file" and (stem := _video_stem(en, video_exts)) is not None and fold_name(stem) == tf:
                vids.append(e)
        if len(vids) > 1:
            raise CloudSyncError(
                f"网盘目录里有 {len(vids)} 个同名视频，未删除，请手动核对",
                category="cloud_ambiguous",
                retryable=False,
                location=parent,
            )
        if len(vids) == 1:
            return vids[0]
        if mdir is not None:
            mdir_path = normalize_posix_path(mdir.path or "") or mapped
            raise CloudSyncError(
                f"网盘路径「{mdir_path}」是文件夹而不是文件，未删除", retryable=False, location=mdir_path
            )
        return None

    def preview_mapping(self, req: CloudMappingPreviewRequest) -> CloudMappingPreviewData:
        pp = normalize_posix_path(req.plex_prefix)
        cp = normalize_posix_path(req.cloud_prefix)
        if not pp or not pp.startswith("/") or is_vlib_path(pp):
            raise ValueError("Plex 目录路径无效或属于虚拟库")
        if not cp or not cp.startswith("/"):
            raise ValueError("网盘目录路径必须是有效的绝对路径")
        if (info := self._storage.get_storage_info(req.storage)) is None:
            raise ValueError(f"网盘存储「{req.storage or '空'}」不存在或不是非本地存储")
        sid = (req.server_id or "").strip() or None
        mapping = CloudPathMapping(
            mapping_id="preview",
            plex_prefix=pp,
            storage=info.id,
            storage_name=info.name,
            cloud_prefix=cp,
            server_id=sid,
        )
        servers, endpoints = self._servers_provider()
        samples, plex_errs = [], []
        for s in servers:
            if (sid and s.server_id != sid) or (ep := endpoints.get(s.name)) is None:
                continue
            for lib in s.libraries:
                if lib.type not in SUPPORTED_SECTION_TYPES or len(samples) >= req.sample_limit:
                    continue
                overlaps = any(
                    is_relative_to(pp, loc) or is_relative_to(loc, pp) for loc in lib.locations
                )
                if not overlaps:
                    continue
                try:
                    for p in self._plex_api.sample_section_strm_paths(
                        ep,
                        lib.id,
                        lib.type,
                        prefix=pp,
                        limit=req.sample_limit - len(samples),
                    ):
                        if p not in samples:
                            samples.append(p)
                except PlexClientError as exc:
                    plex_errs.append(f"读取 Plex「{s.name}」媒体库「{lib.title}」失败：{exc}")
        vexts, items, ok_cnt = host_video_extensions() - {".strm"}, [], 0
        for sp in samples:
            hint = self.mapped_cloud_path(mapping, sp)
            try:
                found = self._resolve_by_mapping(mapping, sp, video_exts=vexts)
                if found is None:
                    items.append(
                        CloudMappingPreviewItem(
                            plex_path=sp,
                            mapped_cloud_path=hint,
                            status="missing",
                            message="网盘里没有找到对应视频文件",
                        )
                    )
                else:
                    ok_cnt += 1
                    items.append(
                        CloudMappingPreviewItem(
                            plex_path=sp,
                            mapped_cloud_path=hint,
                            status="matched",
                            matched_path=normalize_posix_path(found.path or ""),
                            matched_size=parse_optional_int(found.size),
                            message="已唯一命中网盘文件",
                        )
                    )
            except CloudSyncError as exc:
                st: Literal["ambiguous", "is_dir", "error"] = (
                    "is_dir"
                    if "文件夹" in str(exc)
                    else ("ambiguous" if exc.category == "cloud_ambiguous" else "error")
                )
                items.append(CloudMappingPreviewItem(plex_path=sp, mapped_cloud_path=hint, status=st, message=str(exc)))
        return CloudMappingPreviewData(
            plex_prefix=pp,
            storage=info.id,
            storage_name=info.name,
            cloud_prefix=cp,
            sample_count=len(samples),
            matched_count=ok_cnt,
            items=items,
            plex_error="，".join(plex_errs) if plex_errs else None,
        )

    def build_forward_delete_jobs(self, server_key: str, event: IntegrationEvent) -> list[PendingJob]:
        if not self.delete_enabled or event.type != "media.deleted":
            return []
        now, ek = float(self._clock()), f"{server_key}:{event.event_id}"
        strms = [
            p
            for p in event.deleted_parts
            if p.path
            and not is_vlib_path(p.path)
            and (str(p.kind or "").strip().lower() == "strm" or p.path.lower().endswith(".strm"))
        ]
        rems = [
            {"path": p.path, "size": p.size}
            for p in event.remaining_parts
            if p.path
            and not is_vlib_path(p.path)
            and (str(p.kind or "").strip().lower() == "strm" or p.path.lower().endswith(".strm"))
        ]
        it = event.item
        raw_t = ((it.show_title or it.title) if it and it.type == "episode" else (it.title if it else "")) or ""
        mt, my = split_title_year(raw_t, it.year if it else None)
        mtype = "tv" if (it and it.type == "episode") else ("movie" if (it and it.type == "movie") else None)
        ev_time = float(event.time) if (event.time and event.time > 0) else now
        gkey = f"req:{server_key}:{event.request_id}" if event.request_id else f"ev:{ek}"
        return [
            PendingJob(
                job_id=f"cloud:{ek}:{idx}",
                kind="cloud_delete",
                title=mt or PurePosixPath(normalize_posix_path(sp.path)).stem or sp.path,
                year=my,
                media_type=mtype,  # type: ignore[arg-type]
                created_at=now,
                location=sp.path,
                size=sp.size,
                group_key=gkey,
                payload={
                    "server_key": server_key,
                    "part_path": sp.path,
                    "part_size": sp.size,
                    "event_time": ev_time,
                    "remaining_strms": rems,
                    "media_title": mt or None,
                    "guids": list(it.guids) if it else [],
                },
            )
            for idx, sp in enumerate(strms)
        ]

    def enqueue_reverse_strm_remove(self, event_data: Any) -> Optional[PendingJob]:
        if not self.strm_remove_enabled:
            return None
        data = as_mapping(event_data)
        if str(data.get("destination_status") or "").strip().lower() not in {"deleted", "already_missing"}:
            return None
        dest = normalize_posix_path(str(data.get("dest") or ""))
        ds = str(data.get("dest_storage") or "").strip()
        if not dest or not ds or is_local_storage(ds):
            return None
        sid = self.resolve_storage_id(ds)
        if not self.match_reverse_mappings(sid, dest):
            return None
        now = float(self._clock())
        hid = parse_optional_int(data.get("history_id"))
        title, year = split_title_year(
            str(data.get("title") or "").strip() or PurePosixPath(dest).stem,
            parse_positive_int(data.get("year")),
        )
        ep_nums = list(dict.fromkeys(int(n) for n in _EP_NUM_RE.findall(str(data.get("episodes") or "")) if int(n) > 0))
        single_ep = ep_nums[0] if len(ep_nums) == 1 else None
        raw_src = str(data.get("media_source") or "").strip() or None
        raw_mid = str(data.get("media_id") or "").strip() or None
        season = (
            parse_optional_int(str(data.get("seasons") or "").strip().lstrip("Ss")) if data.get("seasons") else None
        )
        job = PendingJob(
            job_id=f"revstrm:{hid or 0}:{int(now * 1000)}:{hashlib.sha1(f'{sid}:{dest}'.encode()).hexdigest()[:8]}",
            kind="cloud_strm_remove",
            title=title or PurePosixPath(dest).stem,
            year=year,
            media_type=record_media_type(data.get("type")),
            created_at=now,
            location=dest,
            payload={
                "cloud_storage": sid,
                "cloud_path": dest,
                "title": title or None,
                "year": year,
                "media_type": record_media_type(data.get("type")),
                "media_source": raw_src,
                "media_id": raw_mid,
                "season": season,
                "episode": single_ep,
                "poster": str(data.get("image") or "").strip() or None,
            },
        )
        self._store.put_job(job)
        return job

    @staticmethod
    def _same_cloud_stem(a_path: str, b_path: str, video_exts: frozenset[str]) -> bool:
        pa, pb = PurePosixPath(a_path), PurePosixPath(b_path)
        if fold_name(normalize_posix_path(pa.parent.as_posix())) != fold_name(
            normalize_posix_path(pb.parent.as_posix())
        ):
            return False
        sa = _video_stem(pa.name, video_exts) or pa.name
        sb = _video_stem(pb.name, video_exts) or pb.name
        return fold_name(sa) == fold_name(sb)

    def _has_newer_retransfer(
        self,
        *,
        dest_path: str,
        target_sid: str,
        ev_ts: float,
        guids: Any = None,
        title: Optional[str] = None,
        year: Optional[int] = None,
    ) -> bool:
        """优先按作品外部编号/片名索引查网盘新记录，未命中再用单条窄列 SQL 按 date > cutoff 且 dest = :dest 核对。"""
        if guids or title:
            for r in fetch_transfers_by_guids(
                guids, title=title, year=str(year) if year else None, dest_cloud_only=True
            ):
                if (
                    normalize_posix_path(str(r.dest or "")) == dest_path
                    and self.resolve_storage_id(r.dest_storage) == target_sid
                    and is_record_newer_than(r.date, ev_ts)
                ):
                    return True
        cutoff_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ev_ts))
        for _rid, dest_storage, raw_date in fetch_newer_transfers_for_dest(cutoff_str, dest_path):
            if (
                not is_local_storage(dest_storage)
                and self.resolve_storage_id(dest_storage) == target_sid
                and is_record_newer_than(raw_date, ev_ts)
            ):
                return True
        return False

    def _run_forward(self, job: PendingJob) -> bool:
        p = job.payload
        sp = normalize_posix_path(str(p.get("part_path") or ""))
        if not sp or is_vlib_path(sp):
            self._store.remove_job(job.job_id)
            return True
        sk = str(p.get("server_key") or "")
        sid = sk[3:] if sk.startswith("id:") else None
        vexts = host_video_extensions() - {".strm"}
        rems = p.get("remaining_strms") or ()
        mapping = self.match_mapping(sp, server_id=sid)
        if mapping is None:
            self._store.remove_job(job.job_id)
            self._record_act(job, kept_notes=["不在已配置的网盘目录对应范围内，未删除网盘文件"])
            return True
        mapped_full = self.mapped_cloud_path(mapping, sp)
        for rem in rems:
            if not isinstance(rem, dict) or not rem.get("path"):
                continue
            try:
                rm = self.match_mapping(str(rem["path"]), server_id=sid)
            except CloudSyncError:
                continue
            if rm is not None and rm.storage == mapping.storage:
                rem_mapped = self.mapped_cloud_path(rm, str(rem["path"]))
                if fold_name(rem_mapped) == fold_name(mapped_full) or self._same_cloud_stem(
                    mapped_full, rem_mapped, vexts
                ):
                    self._store.remove_job(job.job_id)
                    self._record_act(job, kept_notes=["另一个版本还在用这份网盘文件"])
                    return True
        t_storage = mapping.storage
        t_item = self._resolve_by_mapping(mapping, sp, video_exts=vexts)
        if t_item is None:
            storage_lbl = self.resolve_storage_label(t_storage, mapping.storage_name)
            cloud_dir = normalize_posix_path(PurePosixPath(mapped_full).parent.as_posix()) or "/"
            self._store.remove_job(job.job_id)
            self._record_act(
                job,
                kept_notes=[
                    f"在「{storage_lbl}」目录「{cloud_dir}」下未找到对应视频文件，"
                    "未改动网盘文件（请核对网盘目录对应）"
                ],
            )
            return True
        nt = normalize_posix_path(t_item.path or "")
        asz = parse_optional_int(t_item.size)
        if has_valid_size(p.get("part_size")) and has_valid_size(asz) and asz != p.get("part_size"):
            raise CloudSyncError(f"网盘文件「{nt}」大小不一致，未删除", retryable=False, location=nt)
        ev_ts = float(p.get("event_time") or job.created_at)
        if self._has_newer_retransfer(
            dest_path=nt,
            target_sid=self.resolve_storage_id(t_storage),
            ev_ts=ev_ts,
            guids=p.get("guids"),
            title=str(p.get("media_title") or "").strip() or None,
            year=job.year,
        ):
            self._store.remove_job(job.job_id)
            self._record_act(job, kept_notes=["已重新整理，未删除"])
            return True
        try:
            ok = self._storage.delete_single_file(t_item)
        except CloudSyncError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise CloudSyncError(f"删除网盘文件「{nt}」失败，稍后重试", category="disk_offline", location=nt) from exc
        if not ok:
            raise CloudSyncError(f"删除网盘文件「{nt}」未成功，稍后重试", category="disk_offline", location=nt)
        storage_lbl = self.resolve_storage_label(t_storage, mapping.storage_name)
        comp_records: list[CleanupFileRecord] = []
        removed_dirs: list[str] = []
        try:
            comp_records, removed_dirs = self._cleanup_after_video_delete(
                job=job,
                mapping=mapping,
                strm_path=sp,
                server_id=sid,
                deleted_item=t_item,
                deleted_path=nt,
                storage_label=storage_lbl,
                video_exts=vexts,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 清理网盘「{nt}」后续附属文件或空目录失败：{exc}")
        self._store.remove_job(job.job_id)
        del_rec = CleanupFileRecord(
            name=t_item.name or PurePosixPath(nt).name,
            path=nt,
            storage=storage_lbl,
            size=asz,
            freed_size=asz or 0,
        )
        self._record_act(job, deleted_files=[del_rec, *comp_records], removed_dirs=removed_dirs)
        return True

    @staticmethod
    def _entry_name(entry: FileItem) -> str:
        return entry.name or PurePosixPath(normalize_posix_path(entry.path or "")).name

    @staticmethod
    def _collect_work_titles(
        job: PendingJob,
        *,
        deleted_path: str,
        strm_path: str,
        video_exts: frozenset[str],
    ) -> set[str]:
        dname = PurePosixPath(deleted_path).name
        vstem = _video_stem(dname, video_exts) or PurePosixPath(dname).stem
        sstem = media_stem(PurePosixPath(strm_path).name, video_exts)
        out: set[str] = set()
        for raw in (job.title, job.payload.get("media_title"), vstem, sstem):
            text = str(raw or "").strip()
            if not text:
                continue
            variants = [text]
            if (ungrouped := RELEASE_GROUP_PREFIX_RE.sub("", text).strip()) and ungrouped != text:
                variants.append(ungrouped)
            for v in variants:
                base, _ = split_title_year(v)
                for item in (v, base):
                    if f := fold_name(item):
                        out.add(f)
                for pat in (EPISODE_FILE_RE, WORK_YEAR_WITH_TITLE_RE, _TITLE_TAIL_SPLIT_RE):
                    if (m := pat.search(base)) is not None:
                        if head := base[: m.start()].strip(" ._-([（【"):
                            if f := fold_name(split_title_year(head)[0]):
                                out.add(f)
        return out

    def _resolve_stop_root(
        self,
        *,
        mapping: CloudPathMapping,
        strm_path: str,
        server_id: Optional[str],
        deleted_item: FileItem,
        deleted_path: str,
        folder: str,
    ) -> Optional[str]:
        """计算不可越过的最深停止根边界，覆盖目录对应、命中的 Plex 子库与宿主目录配置。"""
        cands: list[str] = []
        cp = normalize_posix_path(mapping.cloud_prefix)
        if cp and is_relative_to(folder, cp):
            cands.append(cp)
        try:
            servers, _ = self._servers_provider()
        except Exception:  # noqa: BLE001
            servers = []
        for srv in servers:
            if server_id and srv.server_id != server_id:
                continue
            if mapping.server_id and srv.server_id != mapping.server_id:
                continue
            for lib in srv.libraries:
                for raw_loc in lib.locations:
                    loc = normalize_posix_path(raw_loc)
                    if (
                        loc
                        and not is_vlib_path(loc)
                        and is_relative_to(strm_path, loc, strict=True)
                        and is_relative_to(loc, mapping.plex_prefix)
                    ):
                        rel = PurePosixPath(loc).relative_to(PurePosixPath(mapping.plex_prefix)).as_posix()
                        mapped_loc = _join_posix(mapping.cloud_prefix, rel)
                        if mapped_loc and is_relative_to(folder, mapped_loc):
                            cands.append(mapped_loc)
        probe = deleted_item.model_copy(
            update={"storage": deleted_item.storage or mapping.storage, "path": deleted_path}
        )
        host_root = self._storage.get_media_cleanup_root(probe)
        # 宿主自动分类目录对根下散装文件会返回深于 folder 的路径，反向包含时同样保留为停止边界。
        if host_root and (is_relative_to(folder, host_root) or is_relative_to(host_root, folder)):
            cands.append(host_root)
        return max(cands, key=lambda r: len(path_parts(r))) if cands else None

    def _subdirs_confirmed_video_free(
        self,
        *,
        storage: str,
        folder: str,
        subdirs: Sequence[FileItem],
        video_exts: frozenset[str],
    ) -> bool:
        """单层核验已知附属或季子目录不含视频且无报错，遇到未知子目录或失败直接保守返回 False。"""
        for sd in subdirs:
            sd_name = self._entry_name(sd)
            if not sd_name or not (is_work_aux_dir(sd_name) or fold_name(sd_name) in _KNOWN_AUX_SUBDIRS):
                return False
            sd_path = normalize_posix_path(sd.path or "") or _join_posix(folder, sd_name)
            try:
                st, sub_entries = self._storage.list_dir_once(storage, sd_path)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 检查网盘子目录「{sd_path}」失败，保留目录：{exc}")
                return False
            if st == "not_dir":
                return False
            if st in {"not_found", "empty"}:
                continue
            for se in sub_entries:
                if se.type == "dir":
                    return False
                if se.type == "file" and is_strm_or_video(self._entry_name(se), video_exts):
                    return False
        return True

    def _delete_companion_entries(
        self,
        *,
        entries: Sequence[FileItem],
        folder: str,
        storage_label: str,
        video_exts: frozenset[str],
        only_stem: Optional[str],
    ) -> tuple[list[CleanupFileRecord], int, bool]:
        """按白名单逐个删除附属单文件，返回已删记录、失败次数以及是否存在未删普通文件。"""
        other_video_stems = (
            {
                fold_name(media_stem(en, video_exts))
                for e in entries
                if e.type == "file" and (en := self._entry_name(e)) and is_strm_or_video(en, video_exts)
            }
            if only_stem
            else set()
        )
        records: list[CleanupFileRecord] = []
        failed, has_unmatched_file = 0, False
        for e in entries:
            if e.type != "file":
                continue
            en = self._entry_name(e)
            if not is_companion_file(
                en,
                video_exts=video_exts,
                only_stem=only_stem,
                other_video_stems=other_video_stems,
            ):
                has_unmatched_file = True
                continue
            cpath = normalize_posix_path(e.path or "") or _join_posix(folder, en)
            try:
                if self._storage.delete_single_file(e):
                    csz = parse_optional_int(e.size)
                    records.append(
                        CleanupFileRecord(
                            name=en,
                            path=cpath,
                            storage=storage_label,
                            size=csz,
                            freed_size=csz or 0,
                        )
                    )
                else:
                    failed += 1
                    logger.warning(f"Cirvel 清理网盘附属文件「{cpath}」未成功")
            except Exception as exc:  # noqa: BLE001
                failed += 1
                logger.warning(f"Cirvel 清理网盘附属文件「{cpath}」失败：{exc}")
        return records, failed, has_unmatched_file

    def _try_delete_empty_dir(self, *, storage: str, dir_path: str, stop_root: str) -> bool:
        try:
            dir_item = self._storage.get_file_item_strict(storage, dir_path)
            if dir_item is None or dir_item.type != "dir":
                return False
            ok = self._storage.delete_empty_dir(dir_item, stop_root=stop_root)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 清理网盘空目录「{dir_path}」失败：{exc}")
            return False
        if not ok:
            logger.warning(f"Cirvel 清理网盘空目录「{dir_path}」未成功")
        return ok

    def _cleanup_after_video_delete(
        self,
        *,
        job: PendingJob,
        mapping: CloudPathMapping,
        strm_path: str,
        server_id: Optional[str],
        deleted_item: FileItem,
        deleted_path: str,
        storage_label: str,
        video_exts: frozenset[str],
    ) -> tuple[list[CleanupFileRecord], list[str]]:
        """视频主文件删完后的谨慎收尾：先删白名单附属文件，仅在目录真正变空且符合作品边界时删空目录。"""
        folder = parent_dir(deleted_path)
        if not folder:
            return [], []
        stop_root = self._resolve_stop_root(
            mapping=mapping,
            strm_path=strm_path,
            server_id=server_id,
            deleted_item=deleted_item,
            deleted_path=deleted_path,
            folder=folder,
        )
        if not stop_root:
            return [], []
        storage = mapping.storage
        try:
            st, entries = self._storage.list_dir_once(storage, folder)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 列举网盘目录「{folder}」失败，跳过后续清理：{exc}")
            return [], []
        if st in {"not_dir", "not_found"}:
            return [], []

        deleted_name = PurePosixPath(deleted_path).name
        deleted_stem = _video_stem(deleted_name, video_exts) or PurePosixPath(deleted_name).stem
        work_titles = self._collect_work_titles(
            job, deleted_path=deleted_path, strm_path=strm_path, video_exts=video_exts
        )

        def _is_work_folder(dir_name: str) -> bool:
            return matches_work_folder_name(
                dir_name, work_titles, allow_any_year=False, expected_year=job.year
            )

        folder_name = PurePosixPath(folder).name if folder != "/" else ""
        parent_work_dir = parent_dir(folder)
        parent_name = PurePosixPath(parent_work_dir).name if parent_work_dir and parent_work_dir != "/" else ""
        in_bounds = len(path_parts(folder)) >= 2 and is_relative_to(folder, stop_root, strict=True)
        # 季/分碟/OVA 等附属子目录仅在其直接父目录确认为该作品专属目录时才允许删空，避免误删散装 OVA/特别篇分类目录。
        aux_under_work = bool(folder_name and is_work_aux_dir(folder_name)) and bool(
            parent_name and _is_work_folder(parent_name)
        )
        folder_eligible = in_bounds and (_is_work_folder(folder_name) or aux_under_work)
        subdirs = [e for e in entries if e.type == "dir"]
        has_non_file_other = any(e.type not in {"file", "dir"} for e in entries)
        has_video = any(e.type == "file" and is_strm_or_video(self._entry_name(e), video_exts) for e in entries)
        if folder_eligible and not has_video and subdirs:
            if not self._subdirs_confirmed_video_free(
                storage=storage, folder=folder, subdirs=subdirs, video_exts=video_exts
            ):
                has_video = True

        # 仍有其他视频或非专属作品/季目录（例如分类目录、纯年份目录或边界目录）时，仅删同名附属单文件不删目录。
        if not folder_eligible or has_video:
            comp_records, _, _ = self._delete_companion_entries(
                entries=entries,
                folder=folder,
                storage_label=storage_label,
                video_exts=video_exts,
                only_stem=deleted_stem,
            )
            return comp_records, []

        comp_records, failed, has_unknown_file = self._delete_companion_entries(
            entries=entries,
            folder=folder,
            storage_label=storage_label,
            video_exts=video_exts,
            only_stem=None,
        )
        removed_dirs: list[str] = []
        if subdirs or has_non_file_other or has_unknown_file or failed:
            return comp_records, removed_dirs
        if not self._try_delete_empty_dir(storage=storage, dir_path=folder, stop_root=stop_root):
            return comp_records, removed_dirs
        removed_dirs.append(folder)

        # 第 2 步：仅当季目录（剧集）或分碟目录（电影）真正变空删掉后，检查其直接父作品目录并立即停止。
        can_check_parent = (job.media_type == "tv" and bool(SEASON_DIR_RE.match(folder_name))) or (
            job.media_type == "movie" and bool(DISC_DIR_RE.match(folder_name))
        )
        if not can_check_parent:
            return comp_records, removed_dirs
        if (
            not parent_work_dir
            or len(path_parts(parent_work_dir)) < 2
            or not is_relative_to(parent_work_dir, stop_root, strict=True)
            or not _is_work_folder(parent_name)
        ):
            return comp_records, removed_dirs
        try:
            st_p, p_entries = self._storage.list_dir_once(storage, parent_work_dir)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 列举网盘作品目录「{parent_work_dir}」失败，保留目录：{exc}")
            return comp_records, removed_dirs
        if st_p not in {"ok", "empty"}:
            return comp_records, removed_dirs
        if any(e.type != "file" for e in p_entries) or any(
            is_strm_or_video(self._entry_name(e), video_exts) for e in p_entries
        ):
            return comp_records, removed_dirs
        p_comps, p_failed, p_unknown = self._delete_companion_entries(
            entries=p_entries,
            folder=parent_work_dir,
            storage_label=storage_label,
            video_exts=video_exts,
            only_stem=None,
        )
        comp_records.extend(p_comps)
        if not p_failed and not p_unknown:
            if self._try_delete_empty_dir(storage=storage, dir_path=parent_work_dir, stop_root=stop_root):
                removed_dirs.append(parent_work_dir)
        return comp_records, removed_dirs

    def _has_same_stem_cloud_video(self, storage: str, cloud_path: str, *, video_exts: frozenset[str]) -> bool:
        cdir = parent_dir(cloud_path) or "/"
        cstem = fold_name(_video_stem(PurePosixPath(cloud_path).name, video_exts) or PurePosixPath(cloud_path).stem)
        try:
            st, entries = self._storage.list_dir_once(storage, cdir)
        except Exception as exc:  # noqa: BLE001
            raise CloudSyncError(
                f"列举网盘目录「{cdir}」失败，稍后重试", category="disk_offline", location=cdir
            ) from exc
        if st != "ok":
            return False
        for e in entries:
            if e.type != "file":
                continue
            en = e.name or PurePosixPath(normalize_posix_path(e.path or "")).name
            if (stem := _video_stem(en, video_exts)) is not None and fold_name(stem) == cstem:
                return True
        return False

    def _run_reverse(self, job: PendingJob) -> bool:
        p = job.payload
        storage = str(p.get("cloud_storage") or "").strip()
        cp = normalize_posix_path(str(p.get("cloud_path") or ""))
        if not (mappings := self.match_reverse_mappings(storage, cp)):
            self._store.remove_job(job.job_id)
            return True
        try:
            if self._storage.get_file_item_strict(storage, cp) is not None:
                self._store.remove_job(job.job_id)
                return True
        except Exception as exc:  # noqa: BLE001
            raise CloudSyncError("暂时无法确认网盘文件状态，稍后重试", category="disk_offline", location=cp) from exc
        servers, endpoints = self._servers_provider()
        if not servers:
            raise CloudSyncError("暂时读不到 Plex 服务器信息，恢复后自动继续", category="disk_offline")
        vexts = host_video_extensions() - {".strm"}
        mtype = p.get("media_type")
        kinds: tuple[Literal["movie", "show"], ...] = (
            ("show",) if mtype == "tv" else (("movie",) if mtype == "movie" else ("movie", "show"))
        )
        removed_count, note, peer_checked, has_peer_video = 0, "已从 Plex 移除 STRM 版本", False, False
        for srv in servers:
            if not (smaps := [m for m in mappings if not m.server_id or m.server_id == srv.server_id]):
                continue
            if (ep := endpoints.get(srv.name)) is None:
                raise CloudSyncError(f"暂时读不到 Plex「{srv.name}」，恢复后自动继续", category="disk_offline")
            folded = {
                fold_parts(path_parts(c)) for m in smaps for c in self.reverse_strm_candidates(m, cp, video_exts=vexts)
            }
            pairs: list[tuple[PlexMediaItemInfo, PlexPartInfo]] = []
            for k in kinds:
                try:
                    items = self._plex_api.find_work_items(
                        ep,
                        srv,
                        media_type=k,
                        title=p.get("title"),
                        year=p.get("year"),
                        media_source=p.get("media_source"),
                        media_id=p.get("media_id"),
                        season=p.get("season"),
                        episode=p.get("episode"),
                        filename_stem=PurePosixPath(cp).stem,
                    )
                except PlexClientError as exc:
                    raise CloudSyncError(f"查询 Plex「{srv.name}」失败：{exc}", category="disk_offline") from exc
                for it in items:
                    for pt in it.parts:
                        if pt.is_strm and pt.media_id is not None and fold_parts(path_parts(pt.part_file)) in folded:
                            pairs.append((it, pt))
            if not pairs:
                if not p.get("media_id") and not p.get("title"):
                    raise CloudSyncError(
                        "整理记录缺少媒体编号与片名，无法定位 STRM，请在 Plex 中手动核对", retryable=False, location=cp
                    )
                continue
            if len({fold_parts(path_parts(pt.part_file)) for _, pt in pairs}) > 1:
                raise CloudSyncError(
                    f"在 Plex「{srv.name}」找到多个匹配 STRM，未自动移除",
                    category="cloud_ambiguous",
                    retryable=False,
                    location=cp,
                )
            for item, part in pairs:
                assert part.media_id is not None
                if _video_stem(strip_strm_suffix(PurePosixPath(part.part_file).name), vexts) is None:
                    if not peer_checked:
                        peer_checked = True
                        has_peer_video = self._has_same_stem_cloud_video(storage, cp, video_exts=vexts)
                    if has_peer_video:
                        continue
                try:
                    out = self._plex_api.delete_media_version(ep, item.rating_key, part.media_id)
                except PlexClientError as exc:
                    raise CloudSyncError(
                        f"从 Plex「{srv.name}」移除 STRM 失败：{exc}", category="disk_offline", location=part.part_file
                    ) from exc
                if out == "forbidden":
                    raise CloudSyncError(
                        f"Plex「{srv.name}」未开启「允许删除媒体」，请开启后点重试或手动删除 STRM",
                        manual_retry_only=True,
                        location=part.part_file,
                    )
                if out == "bad_request":
                    raise CloudSyncError(
                        f"STRM 目录对 Plex「{srv.name}」只读，请调整权限后点重试",
                        manual_retry_only=True,
                        location=part.part_file,
                    )
                if out == "deleted":
                    removed_count += 1
                    others = [pt for pt in item.parts if pt.media_id != part.media_id]
                    kept = (["本地版本"] if any(not pt.is_strm for pt in others) else []) + (
                        [f"其余 {sum(1 for pt in others if pt.is_strm)} 个 STRM 版本"]
                        if any(pt.is_strm for pt in others)
                        else []
                    )
                    note = f"已从 Plex 移除 STRM 版本，保留{'与'.join(kept)}" if kept else "已从 Plex 移除 STRM 版本"
        self._store.remove_job(job.job_id)
        if removed_count:
            self._record_act(job, kept_notes=[note], removed_plex_versions=removed_count)
        return True

    def process_job(self, job: PendingJob) -> bool:
        with self._exec_lock:
            return self._process_job_locked(job)

    def _process_job_locked(self, job: PendingJob) -> bool:
        if (job.kind == "cloud_delete" and not self.delete_enabled) or (
            job.kind == "cloud_strm_remove" and not self.strm_remove_enabled
        ):
            return False
        try:
            if job.kind == "cloud_delete":
                return self._run_forward(job)
            if job.kind == "cloud_strm_remove":
                return self._run_reverse(job)
            return False
        except CloudSyncError as exc:
            return self._store.fail_job(
                job,
                reason=str(exc),
                category=exc.category,
                retryable=exc.retryable,
                backoff=_BACKOFF,
                manual_retry_only=exc.manual_retry_only,
                location=exc.location,
            )

    def process_due_jobs(self) -> None:
        with self._exec_lock:
            now = float(self._clock())
            for job in self._store.list_jobs(kinds=frozenset({"cloud_delete", "cloud_strm_remove"})):
                if not job.manual_retry_only and job.retry_after <= now:
                    self._process_job_locked(job)

    def _record_act(
        self,
        job: PendingJob,
        *,
        deleted_files: Sequence[CleanupFileRecord] = (),
        kept_notes: Sequence[str] = (),
        removed_dirs: Sequence[str] = (),
        removed_plex_versions: int = 0,
    ) -> None:
        now = float(self._clock())
        title, year = split_title_year(str(job.payload.get("media_title") or job.title or job.job_id), job.year)
        files = list(deleted_files)
        poster = str(job.payload.get("poster") or "").strip() or None
        if not poster and self._poster_resolver is not None and job.media_type in {"movie", "tv"}:
            c_guids = extract_guids_with_path_fallback(
                job.payload.get("guids"),
                str(job.payload.get("part_path") or ""),
                str(job.payload.get("cloud_path") or ""),
                *(f.path for f in files),
            )
            if c_guids:
                poster = self._poster_resolver(c_guids, job.media_type)
        act = RecentCleanupActivity(
            activity_id=job.group_key or f"cloud:{job.job_id}:{int(now * 1000)}",
            kind="cloud_delete",
            title=title,
            year=year,
            media_type=job.media_type,
            poster=poster,
            item_count=1,
            counted_item_keys=[job_counted_item_key(job)],
            summary="",
            deleted_files=files,
            kept_notes=[n for n in kept_notes if n],
            removed_dirs=list(dict.fromkeys(removed_dirs)),
            removed_plex_versions=removed_plex_versions,
            freed_bytes=sum(f.freed_size for f in files),
            completed_at=now,
        )
        self._store.add_recent(act.model_copy(update={"summary": activity_summary(act)}))

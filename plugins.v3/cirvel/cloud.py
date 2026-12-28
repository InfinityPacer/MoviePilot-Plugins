"""
网盘双向联动（独立双开关，共用目录对应）与只读目录试算。

- cloud_delete_enabled：Plex 删 STRM 时严格单文件删网盘视频（仅调 StorageChain.delete_file，严禁 delete_media_file）；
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

from app.chain.storage import StorageChain
from app.schemas.file import FileItem
from app.sdk.services import StorageHelper

from .delete_sync import history_deleted_fields
from .history import TransferRow, dedup_latest_by_dest, fetch_transfers_by_guids, iter_transfers_after_date
from .plex_api import SUPPORTED_SECTION_TYPES, PlexApi, PlexClientError, PlexMediaItemInfo, PlexPartInfo, PlexServerEndpoint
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
    StateStore,
    activity_summary,
    as_mapping,
    file_folder_tail,
    fold_name,
    fold_parts,
    has_valid_size,
    host_video_extensions,
    is_local_storage,
    is_record_newer_than,
    is_relative_to,
    is_vlib_path,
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


class CloudSyncError(RuntimeError):
    def __init__(
        self, message: str, *, category: AttentionCategory = "manual_check",
        retryable: bool = True, manual_retry_only: bool = False, location: Optional[str] = None,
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
    """对宿主 StorageChain / StorageHelper 的安全薄封装（仅单文件删除）。"""

    def __init__(self, *, chain_factory: Callable[[], Any] = StorageChain, helper_factory: Callable[[], Any] = StorageHelper) -> None:
        self._chain_factory = chain_factory
        self._helper_factory = helper_factory

    def list_cloud_storages(self) -> list[CloudStorageInfo]:
        out: list[CloudStorageInfo] = []
        for c in (self._helper_factory().get_storagies() or ()):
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
        self, storage: str, dir_path: str,
    ) -> tuple[Literal["ok", "not_found", "not_dir", "empty", "error"], list[FileItem]]:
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
        entries = chain.list_files(dir_item, recursion=False)
        if entries is None:
            return "error", []
        return ("empty", []) if not entries else ("ok", list(entries))

    def delete_single_file(self, item: FileItem) -> bool:
        if item.type != "file":
            raise CloudSyncError("目标不是普通文件，拒绝删除网盘文件夹", retryable=False, location=item.path)
        return bool(self._chain_factory().delete_file(item))


class CloudCleaner:
    """网盘正向删视频、反向移 STRM 与只读目录对应试算。"""

    def __init__(
        self, *, store: StateStore, plex_api: PlexApi,
        servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]],
        storage: Optional[CloudStorage] = None, clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._plex_api = plex_api
        self._servers_provider = servers_provider
        self._storage = storage or CloudStorage()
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

    def normalize_mappings(self, raw_mappings: Any) -> list[CloudPathMapping]:
        out: list[CloudPathMapping] = []
        seen: set[tuple[str, str]] = set()
        for e in (raw_mappings if isinstance(raw_mappings, list) else ()):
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
            out.append(CloudPathMapping(
                mapping_id=str(e.get("mapping_id") or "") or _mapping_id(sid, pp, st_id, cp),
                plex_prefix=pp,
                storage=st_id,
                storage_name=str(e.get("storage_name") or st_name),
                cloud_prefix=cp,
                server_id=sid,
            ))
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
                category="cloud_ambiguous", retryable=False, location=norm,
            )
        return tied[0].model_copy(deep=True)

    @staticmethod
    def mapped_cloud_path(m: CloudPathMapping, strm_path: str) -> str:
        rel = PurePosixPath(normalize_posix_path(strm_path)).relative_to(PurePosixPath(m.plex_prefix)).as_posix()
        return _join_posix(m.cloud_prefix, strip_strm_suffix(rel))

    def match_reverse_mappings(
        self, storage: str, cloud_path: str, *, server_id: Optional[str] = None,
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
        self, *, plex_server: Optional[str] = None, plex_section_id: Optional[str] = None,
        plex_parent: Optional[str] = None, storage: Optional[str] = None, cloud_parent: Optional[str] = None,
    ) -> CloudMappingCandidatesData:
        servers, endpoints = self._servers_provider()
        plex_roots = [
            PlexDirectoryCandidate(
                server_name=s.name, server_id=s.server_id, library_id=lib.id,
                library_title=lib.title, library_type=lib.type, path=n,
            )
            for s in servers
            for lib in s.libraries
            if lib.type in SUPPORTED_SECTION_TYPES
            for loc in lib.locations
            if (n := normalize_posix_path(loc)) and not is_vlib_path(n)
        ]
        plex_subdirs, plex_error = [], None
        if plex_section_id and plex_parent and (np := normalize_posix_path(plex_parent)) and not is_vlib_path(np):
            srv = next(
                (
                    s for s in servers
                    if (not plex_server or s.name == plex_server or s.server_id == plex_server)
                    and any(lib.id == plex_section_id for lib in s.libraries)
                ),
                None,
            )
            if srv is None or (ep := endpoints.get(srv.name)) is None:
                plex_error = "未找到对应的 Plex 服务器连接配置"
            elif (lib := next((x for x in srv.libraries if x.id == plex_section_id), None)) and lib.type in SUPPORTED_SECTION_TYPES:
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
                        cloud_error = err_map.get(st, f"存储「{info.name}」列举目录失败")
                except Exception as exc:  # noqa: BLE001
                    cloud_error = f"读取网盘目录失败：{type(exc).__name__}"
        return CloudMappingCandidatesData(
            plex_roots=plex_roots, plex_subdirs=plex_subdirs, plex_error=plex_error,
            storages=storages, cloud_dirs=cloud_dirs, cloud_error=cloud_error,
        )

    def _resolve_by_mapping(
        self, m: CloudPathMapping, strm_path: str, *, video_exts: frozenset[str],
    ) -> Optional[FileItem]:
        mapped = self.mapped_cloud_path(m, strm_path)
        mp = PurePosixPath(mapped)
        if _video_stem(mp.name, video_exts) is not None:
            try:
                it = self._storage.get_file_item_strict(m.storage, mapped)
            except Exception as exc:  # noqa: BLE001
                raise CloudSyncError(f"查询网盘文件「{mapped}」失败，稍后重试", category="disk_offline", location=mapped) from exc
            if it is not None and it.type != "file":
                raise CloudSyncError(f"网盘路径「{mapped}」是文件夹而不是文件，未删除", retryable=False, location=mapped)
            return it
        parent = normalize_posix_path(mp.parent.as_posix()) or "/"
        try:
            st, entries = self._storage.list_dir_once(m.storage, parent)
        except Exception as exc:  # noqa: BLE001
            raise CloudSyncError(f"列举网盘目录「{parent}」失败，稍后重试", category="disk_offline", location=parent) from exc
        if st == "error":
            raise CloudSyncError(f"列举网盘目录「{parent}」失败，稍后重试", category="disk_offline", location=parent)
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
                category="cloud_ambiguous", retryable=False, location=parent,
            )
        if len(vids) == 1:
            return vids[0]
        if mdir is not None:
            raise CloudSyncError(f"网盘路径「{mdir.path}」是文件夹而不是文件，未删除", retryable=False, location=mdir.path)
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
            mapping_id="preview", plex_prefix=pp, storage=info.id,
            storage_name=info.name, cloud_prefix=cp, server_id=sid,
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
                    (nl := normalize_posix_path(loc)) and not is_vlib_path(nl)
                    and (is_relative_to(pp, nl) or is_relative_to(nl, pp))
                    for loc in lib.locations
                )
                if not overlaps:
                    continue
                try:
                    for p in self._plex_api.sample_section_strm_paths(
                        ep, lib.id, lib.type, prefix=pp, limit=req.sample_limit - len(samples),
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
                    items.append(CloudMappingPreviewItem(
                        plex_path=sp, mapped_cloud_path=hint, status="missing", message="网盘里没有找到对应视频文件",
                    ))
                else:
                    ok_cnt += 1
                    items.append(CloudMappingPreviewItem(
                        plex_path=sp, mapped_cloud_path=hint, status="matched",
                        matched_path=normalize_posix_path(found.path or ""),
                        matched_size=parse_optional_int(found.size), message="已唯一命中网盘文件",
                    ))
            except CloudSyncError as exc:
                st: Literal["ambiguous", "is_dir", "error"] = (
                    "is_dir" if "文件夹" in str(exc) else ("ambiguous" if exc.category == "cloud_ambiguous" else "error")
                )
                items.append(CloudMappingPreviewItem(plex_path=sp, mapped_cloud_path=hint, status=st, message=str(exc)))
        return CloudMappingPreviewData(
            plex_prefix=pp, storage=info.id, storage_name=info.name, cloud_prefix=cp,
            sample_count=len(samples), matched_count=ok_cnt, items=items,
            plex_error="，".join(plex_errs) if plex_errs else None,
        )

    def build_forward_delete_jobs(self, server_key: str, event: IntegrationEvent) -> list[PendingJob]:
        if not self.delete_enabled or event.type != "media.deleted":
            return []
        now, ek = float(self._clock()), f"{server_key}:{event.event_id}"
        strms = [
            p for p in event.deleted_parts
            if p.path and not is_vlib_path(p.path)
            and (str(p.kind or "").strip().lower() == "strm" or p.path.lower().endswith(".strm"))
        ]
        rems = [
            {"path": p.path, "size": p.size}
            for p in event.remaining_parts
            if p.path and not is_vlib_path(p.path)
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
        fields = history_deleted_fields()
        title, year = split_title_year(
            str(data.get("title") or "").strip() or PurePosixPath(dest).stem,
            parse_positive_int(data.get("year")),
        )
        ep_m = _EP_NUM_RE.search(str(data.get("episodes") or "")) if ("episodes" in fields or "episodes" in data) else None
        raw_src = str(data.get("media_source") or "").strip() or None
        raw_mid = str(data.get("media_id") or "").strip() or None
        season = parse_optional_int(str(data.get("seasons") or "").strip().lstrip("Ss")) if data.get("seasons") else None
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
                "media_source": raw_src if ("media_source" in fields or "media_source" in data) else None,
                "media_id": raw_mid if ("media_id" in fields or "media_id" in data) else None,
                "season": season,
                "episode": int(ep_m.group(0)) if ep_m else None,
                "poster": str(data.get("image") or "").strip() or None,
            },
        )
        self._store.put_job(job)
        return job

    def _find_cloud_history(self, job: PendingJob, *, video_exts: frozenset[str]) -> list[TransferRow]:
        p = job.payload
        segs = path_parts(normalize_posix_path(str(p.get("part_path") or "")))
        if len(segs) < 2:
            return []
        rows = fetch_transfers_by_guids(
            p.get("guids"),
            title=str(p.get("media_title") or "").strip() or None,
            year=str(job.year) if job.year else None,
            dest_cloud_only=True,
        )
        leaf = strip_strm_suffix(segs[-1])
        has_ext = _video_stem(leaf, video_exts) is not None
        ftail, tf = file_folder_tail(segs), fold_name(leaf)
        matched = [
            r for r in rows
            if (dn := normalize_posix_path(str(r.dest or "")))
            and not dn.lower().endswith(".strm")
            and len(rs := path_parts(dn)) >= 2
            and file_folder_tail(rs) == ftail
            and fold_name(rs[-1] if has_ext else (_video_stem(rs[-1], video_exts) or "")) == tf
        ]
        return dedup_latest_by_dest(matched)

    @staticmethod
    def _same_cloud_stem(a_path: str, b_path: str, video_exts: frozenset[str]) -> bool:
        pa, pb = PurePosixPath(a_path), PurePosixPath(b_path)
        if fold_name(normalize_posix_path(pa.parent.as_posix())) != fold_name(normalize_posix_path(pb.parent.as_posix())):
            return False
        sa = _video_stem(pa.name, video_exts) or pa.name
        sb = _video_stem(pb.name, video_exts) or pb.name
        return fold_name(sa) == fold_name(sb)

    def _remaining_strm_conflicts_target(
        self, target_cloud_path: str, remaining_strms: Sequence[Any], *, video_exts: frozenset[str],
    ) -> bool:
        ts = path_parts(target_cloud_path)
        if len(ts) < 2:
            return False
        t_tail = file_folder_tail(ts)
        t_stem = fold_name(_video_stem(ts[-1], video_exts) or PurePosixPath(ts[-1]).stem)
        for rem in remaining_strms:
            if not isinstance(rem, dict) or not rem.get("path"):
                continue
            rs = path_parts(normalize_posix_path(str(rem["path"])))
            if len(rs) >= 2 and file_folder_tail(rs) == t_tail and fold_name(media_stem(rs[-1], video_exts)) == t_stem:
                return True
        return False

    def _has_newer_retransfer(
        self, *, dest_path: str, target_sid: str, ev_ts: float,
        guids: Any = None, title: Optional[str] = None, year: Optional[int] = None,
    ) -> bool:
        """优先按作品外部编号/片名索引查网盘新记录（0.5ms），未命中再按 (date, id) 游标翻页查全。"""
        if guids or title:
            for r in fetch_transfers_by_guids(guids, title=title, year=str(year) if year else None, dest_cloud_only=True):
                if (
                    normalize_posix_path(str(r.dest or "")) == dest_path
                    and self.resolve_storage_id(r.dest_storage) == target_sid
                    and is_record_newer_than(r.date, ev_ts)
                ):
                    return True
        cutoff_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ev_ts))
        for r in iter_transfers_after_date(cutoff_str):
            if (
                not is_local_storage(r.dest_storage)
                and normalize_posix_path(str(r.dest or "")) == dest_path
                and self.resolve_storage_id(r.dest_storage) == target_sid
                and is_record_newer_than(r.date, ev_ts)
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
        if mapping is not None:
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
                    if fold_name(rem_mapped) == fold_name(mapped_full) or self._same_cloud_stem(mapped_full, rem_mapped, vexts):
                        self._store.remove_job(job.job_id)
                        self._record_act(job, kept_notes=["另一个版本还在用这份网盘文件"])
                        return True
            t_storage = mapping.storage
            t_item = self._resolve_by_mapping(mapping, sp, video_exts=vexts)
            note = "按目录对应清理网盘文件"
        else:
            cands = self._find_cloud_history(job, video_exts=vexts)
            if not cands:
                self._store.remove_job(job.job_id)
                self._record_act(job, kept_notes=["未找到网盘整理记录或目录对应，未删除网盘文件"])
                return True
            existing = []
            for r in cands:
                st_id = self.resolve_storage_id(r.dest_storage)
                try:
                    if (it := self._storage.get_file_item_strict(st_id, normalize_posix_path(str(r.dest or "")))) is not None:
                        existing.append((st_id, it))
                except Exception as exc:  # noqa: BLE001
                    raise CloudSyncError("查询网盘文件失败，稍后重试", category="disk_offline", location=r.dest) from exc
            if not existing:
                self._store.remove_job(job.job_id)
                self._record_act(job, kept_notes=["网盘文件已不存在"])
                return True
            if len(existing) > 1:
                raise CloudSyncError(
                    "网盘上找到多个匹配文件，未删除，请配置目录对应",
                    category="cloud_ambiguous", retryable=False, location=sp,
                )
            t_storage, t_item, note = existing[0][0], existing[0][1], "按整理记录清理网盘文件"
            if self._remaining_strm_conflicts_target(normalize_posix_path(t_item.path or ""), rems, video_exts=vexts):
                self._store.remove_job(job.job_id)
                self._record_act(job, kept_notes=["另一个版本还在用这份网盘文件"])
                return True
        if t_item is None:
            self._store.remove_job(job.job_id)
            self._record_act(job, kept_notes=["网盘文件已不存在"])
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
        self._store.remove_job(job.job_id)
        del_rec = CleanupFileRecord(
            name=t_item.name or PurePosixPath(nt).name, path=nt,
            storage=t_storage, size=asz, freed_size=asz or 0,
        )
        self._record_act(job, deleted_files=[del_rec], kept_notes=[note])
        return True

    def _has_same_stem_cloud_video(self, storage: str, cloud_path: str, *, video_exts: frozenset[str]) -> bool:
        cdir = parent_dir(cloud_path) or "/"
        cstem = fold_name(_video_stem(PurePosixPath(cloud_path).name, video_exts) or PurePosixPath(cloud_path).stem)
        try:
            st, entries = self._storage.list_dir_once(storage, cdir)
        except Exception as exc:  # noqa: BLE001
            raise CloudSyncError(f"列举网盘目录「{cdir}」失败，稍后重试", category="disk_offline", location=cdir) from exc
        if st == "error":
            raise CloudSyncError(f"列举网盘目录「{cdir}」失败，稍后重试", category="disk_offline", location=cdir)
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
        removed_any, note, peer_checked, has_peer_video = False, "已从 Plex 移除 STRM 版本", False, False
        for srv in servers:
            if not (smaps := [m for m in mappings if not m.server_id or m.server_id == srv.server_id]):
                continue
            if (ep := endpoints.get(srv.name)) is None:
                raise CloudSyncError(f"暂时读不到 Plex「{srv.name}」，恢复后自动继续", category="disk_offline")
            folded = {fold_parts(path_parts(c)) for m in smaps for c in self.reverse_strm_candidates(m, cp, video_exts=vexts)}
            pairs: list[tuple[PlexMediaItemInfo, PlexPartInfo]] = []
            for k in kinds:
                try:
                    items = self._plex_api.find_work_items(
                        ep, srv, media_type=k, title=p.get("title"), year=p.get("year"),
                        media_source=p.get("media_source"), media_id=p.get("media_id"),
                        season=p.get("season"), episode=p.get("episode"), filename_stem=PurePosixPath(cp).stem,
                    )
                except PlexClientError as exc:
                    raise CloudSyncError(f"查询 Plex「{srv.name}」失败：{exc}", category="disk_offline") from exc
                for it in items:
                    for pt in it.parts:
                        if pt.is_strm and pt.media_id is not None and fold_parts(path_parts(pt.part_file)) in folded:
                            pairs.append((it, pt))
            if not pairs:
                if not p.get("media_id") and not p.get("title"):
                    raise CloudSyncError("整理记录缺少媒体编号与片名，无法定位 STRM，请在 Plex 中手动核对", retryable=False, location=cp)
                continue
            if len({fold_parts(path_parts(pt.part_file)) for _, pt in pairs}) > 1:
                raise CloudSyncError(
                    f"在 Plex「{srv.name}」找到多个匹配 STRM，未自动移除",
                    category="cloud_ambiguous", retryable=False, location=cp,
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
                    raise CloudSyncError(f"从 Plex「{srv.name}」移除 STRM 失败：{exc}", category="disk_offline", location=part.part_file) from exc
                if out == "forbidden":
                    raise CloudSyncError(
                        f"Plex「{srv.name}」未开启「允许删除媒体」，请开启后点重试或手动删除 STRM",
                        manual_retry_only=True, location=part.part_file,
                    )
                if out == "bad_request":
                    raise CloudSyncError(
                        f"STRM 目录对 Plex「{srv.name}」只读，请调整权限后点重试",
                        manual_retry_only=True, location=part.part_file,
                    )
                if out == "deleted":
                    removed_any = True
                    others = [pt for pt in item.parts if pt.media_id != part.media_id]
                    kept = (["本地版本"] if any(not pt.is_strm for pt in others) else []) + (
                        [f"其余 {sum(1 for pt in others if pt.is_strm)} 个 STRM 版本"] if any(pt.is_strm for pt in others) else []
                    )
                    note = f"已从 Plex 移除 STRM 版本，保留{'与'.join(kept)}" if kept else "已从 Plex 移除 STRM 版本"
        self._store.remove_job(job.job_id)
        if removed_any:
            self._record_act(job, kept_notes=[note])
        return True

    def process_job(self, job: PendingJob) -> bool:
        with self._exec_lock:
            return self._process_job_locked(job)

    def _process_job_locked(self, job: PendingJob) -> bool:
        if (job.kind == "cloud_delete" and not self.delete_enabled) or (job.kind == "cloud_strm_remove" and not self.strm_remove_enabled):
            return False
        try:
            if job.kind == "cloud_delete":
                return self._run_forward(job)
            if job.kind == "cloud_strm_remove":
                return self._run_reverse(job)
            return False
        except CloudSyncError as exc:
            if not exc.retryable:
                self._store.remove_job(job.job_id)
                self._store.add_attention(AttentionItem(
                    item_id=f"block:{job.job_id}",
                    title=job.title or job.job_id,
                    year=job.year,
                    category=exc.category,
                    reason=str(exc),
                    location=exc.location or job.location,
                    size=job.size,
                    retryable=False,
                    created_at=float(self._clock()),
                ))
                return True
            att = job.attempts + 1
            delay = 0.0 if exc.manual_retry_only else _BACKOFF[min(att - 1, len(_BACKOFF) - 1)]
            self._store.put_job(job.model_copy(update={
                "attempts": att,
                "category": exc.category,
                "last_reason": str(exc),
                "location": exc.location or job.location,
                "manual_retry_only": exc.manual_retry_only,
                "retry_after": 0.0 if exc.manual_retry_only else float(self._clock()) + delay,
            }))
            return False

    def process_due_jobs(self) -> None:
        with self._exec_lock:
            now = float(self._clock())
            for job in self._store.list_jobs(kinds=frozenset({"cloud_delete", "cloud_strm_remove"})):
                if not job.manual_retry_only and job.retry_after <= now:
                    self._process_job_locked(job)

    def _record_act(
        self, job: PendingJob, *, deleted_files: Sequence[CleanupFileRecord] = (), kept_notes: Sequence[str] = (),
    ) -> None:
        now = float(self._clock())
        title, year = split_title_year(str(job.payload.get("media_title") or job.title or job.job_id), job.year)
        files = list(deleted_files)
        act = RecentCleanupActivity(
            activity_id=job.group_key or f"cloud:{job.job_id}:{int(now * 1000)}",
            kind="cloud_delete",
            title=title,
            year=year,
            media_type=job.media_type,
            poster=job.payload.get("poster"),
            item_count=1,
            counted_item_keys=[f"job:{job.job_id}"],
            summary="",
            deleted_files=files,
            kept_notes=[n for n in kept_notes if n],
            freed_bytes=sum(f.freed_size for f in files),
            completed_at=now,
        )
        self._store.add_recent(act.model_copy(update={"summary": activity_summary(act)}))

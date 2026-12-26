"""
按整理记录或目录对应安全删除网盘视频文件（1F）。

职责与边界：
- 整理记录里已有非本地网盘路径的直接按记录精查并核对大小，不要求先配目录对应；
- 外部工具生成的 STRM 走用户确认保存的目录对应：带视频扩展名的用 get_file_item_strict，
  不带扩展名的仅列目标文件所在这一层目录（同一目录一批只列一次，绝不递归）；
- 严禁调用 StorageChain.delete_media_file，只用 StorageChain.delete_file 删除唯一命中的单个文件；
- 区分「确认不存在」与「查询出错 / 列表为空 / 限流」，遇限流立即停止同存储当批后续请求；
- 绝不打开 STRM 文件，过滤 /cirvel/vlib/ 虚拟库，向前端提供两边目录候选、保存前试算与保存。
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Optional

from app.chain.storage import StorageChain
from app.schemas.exception import StorageQueryError
from app.schemas.file import FileItem
from app.schemas.query import MAX_QUERY_PAGE_SIZE, QueryPageRequest, QuerySort, QuerySortDirection, QuerySortField, TransferHistoryFilter
from app.sdk.logging import logger
from app.sdk.services import StorageHelper

from .cleanup_executor import (
    RETRY_INTERVAL_SECONDS,
    PermanentBlockError,
    RetryableStepError,
    TaskInvalidatedError,
    build_task_activity,
    extract_fileitem_meta,
    has_valid_size,
    host_video_extensions,
    is_local_storage,
    parse_optional_int,
    sizes_match,
)
from .client import (
    SUPPORTED_SECTION_TYPES,
    CirvelHttpClient,
    PlexClientError,
    PlexServerEndpoint,
    fold_parts,
    is_relative_to,
    normalize_posix_path,
    path_parts,
)
from .schemas import (
    CleanupFileRecord,
    CleanupTask,
    CloudDirectoryCandidate,
    CloudMappingCandidatesData,
    CloudMappingPreviewData,
    CloudMappingPreviewItem,
    CloudMappingPreviewRequest,
    CloudPathMapping,
    CloudPathMappingInput,
    CloudStorageInfo,
    PlexDirectoryCandidate,
    PlexServerStatus,
    RecentCleanupActivity,
)

_VLIB_PREFIX = "/cirvel/vlib"
_SORT_DESC = QuerySort(field=QuerySortField.ID, direction=QuerySortDirection.DESC)
_RATE_LIMIT_RE = re.compile(
    r"(?:429|限流|风控|访问上限|too\s+many\s+requests|rate[\s_-]?limit|too\s+frequent|throttl)",
    re.IGNORECASE,
)


class CloudRateLimitError(RetryableStepError):
    """网盘接口触发限流或风控冷却，当批立即停手，稍后自动继续。"""

    def __init__(self, message: str, *, storage: str, location: Optional[str] = None, retry_delay_seconds: float = RETRY_INTERVAL_SECONDS) -> None:
        super().__init__(message, category="cloud_rate_limit", retry_delay_seconds=retry_delay_seconds, location=location)
        self.storage = storage


def is_vlib_path(path: str) -> bool:
    norm = normalize_posix_path(path)
    return norm == _VLIB_PREFIX or norm.startswith(f"{_VLIB_PREFIX}/")


def is_rate_limit_error(exc: BaseException) -> bool:
    return bool(_RATE_LIMIT_RE.search(str(exc or "")))


def compute_mappings_revision(mappings: Sequence[CloudPathMapping]) -> str:
    """计算目录对应集合的稳定修订号，任意增删改都会改变修订号。"""
    if not mappings:
        return ""
    canonical = sorted(
        (m.server_id or "", m.plex_prefix, m.storage, m.cloud_prefix)
        for m in mappings
    )
    return hashlib.sha256(json.dumps(canonical, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _mapping_id(server_id: Optional[str], plex_prefix: str, storage: str, cloud_prefix: str) -> str:
    raw = f"{server_id or ''}|{plex_prefix}|{storage}|{cloud_prefix}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _strip_strm_suffix(name: str) -> str:
    return name[:-5] if name.lower().endswith(".strm") else name


def _video_stem(filename: str, video_exts: frozenset[str]) -> Optional[str]:
    """仅当文件带已知视频扩展名时返回去掉扩展名后的主名，否则返回 None。"""
    p = PurePosixPath(filename)
    return p.stem if p.suffix.lower() in video_exts else None


def _fold_name(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _join_posix(prefix: str, rel: str) -> str:
    base = normalize_posix_path(prefix)
    tail = rel.strip("/")
    if not tail or tail == ".":
        return base or "/"
    return f"/{tail}" if base == "/" else f"{base}/{tail}"


class CloudStorageAdapter:
    """对宿主 StorageChain 与 StorageHelper 的薄封装，便于单测注入并强制约束调用面。"""

    def __init__(
        self,
        *,
        chain_factory: Callable[[], Any] = StorageChain,
        helper_factory: Callable[[], Any] = StorageHelper,
    ) -> None:
        self._chain_factory = chain_factory
        self._helper_factory = helper_factory

    def list_cloud_storages(self) -> list[CloudStorageInfo]:
        storages = self._helper_factory().get_storagies() or []
        out: list[CloudStorageInfo] = []
        for conf in storages:
            sid = str(conf.id or "").strip()
            stype = str(conf.type or "").strip()
            if not sid or is_local_storage(sid) or stype == "local":
                continue
            out.append(CloudStorageInfo(id=sid, name=str(conf.name or sid), type=stype or sid))
        return out

    def get_storage_info(self, storage_id: str) -> Optional[CloudStorageInfo]:
        target = storage_id.strip()
        if not target or is_local_storage(target):
            return None
        for item in self.list_cloud_storages():
            if item.id == target:
                return item
        conf = self._helper_factory().get_storage(target)
        if conf is None or is_local_storage(conf.id) or conf.type == "local":
            return None
        sid = str(conf.id or target)
        return CloudStorageInfo(id=sid, name=str(conf.name or sid), type=str(conf.type or sid))

    def get_file_item_strict(self, storage: str, path: str) -> Optional[FileItem]:
        return self._chain_factory().get_file_item_strict(storage=storage, path=Path(path))

    def list_dir_once(self, storage: str, dir_path: str) -> Optional[list[FileItem]]:
        """仅列举目标目录这一层（不递归）。"""
        norm = normalize_posix_path(dir_path) or "/"
        folder_path = "/" if norm == "/" else f"{norm}/"
        dir_item = FileItem(
            storage=storage,
            type="dir",
            path=folder_path,
            name=PurePosixPath(norm).name or "/",
        )
        return self._chain_factory().list_files(dir_item, recursion=False)

    def delete_single_file(self, item: FileItem) -> bool:
        """硬边界：只允许删除单个普通文件，绝不调用 delete_media_file，绝不删除文件夹。"""
        if item.type != "file":
            raise PermanentBlockError("目标不是普通文件，拒绝删除网盘文件夹，请手动核对", category="manual_check", location=item.path)
        return bool(self._chain_factory().delete_file(item))


class CloudDeleteBatchState:
    """单次 process_pending 批次内的网盘目录缓存与限流状态。"""

    def __init__(self) -> None:
        self.dir_cache: dict[tuple[str, str], list[FileItem]] = {}
        self.rate_limited_storages: set[str] = set()

    def evict_deleted(self, storage: str, deleted_path: str) -> None:
        norm = normalize_posix_path(deleted_path)
        parent = normalize_posix_path(PurePosixPath(norm).parent.as_posix()) or "/"
        key = (storage, parent)
        if key in self.dir_cache:
            self.dir_cache[key] = [it for it in self.dir_cache[key] if normalize_posix_path(it.path or "") != norm]


class CloudDeleteManager:
    """管理网盘目录对应配置、候选与试算、以及 STRM 删除时的网盘单文件安全清理。"""

    def __init__(
        self,
        *,
        storage_adapter: Optional[CloudStorageAdapter] = None,
        list_history_fn: Callable[..., Any],
        servers_provider: Callable[[], Sequence[PlexServerStatus]],
        endpoints_provider: Callable[[], dict[str, PlexServerEndpoint]],
        http_client: CirvelHttpClient,
        save_mappings: Callable[[dict[str, Any]], None] = lambda _: None,
        clock: Callable[[], float],
        retry_interval_seconds: float = RETRY_INTERVAL_SECONDS,
    ) -> None:
        self._storage = storage_adapter or CloudStorageAdapter()
        self._list_history_fn = list_history_fn
        self._servers_provider = servers_provider
        self._endpoints_provider = endpoints_provider
        self._http_client = http_client
        self._save_mappings = save_mappings
        self._clock = clock
        self._retry_interval = max(1.0, float(retry_interval_seconds))
        self._mappings: list[CloudPathMapping] = []
        self._revision: str = ""

    @property
    def revision(self) -> str:
        return self._revision

    @property
    def mappings(self) -> list[CloudPathMapping]:
        return [m.model_copy(deep=True) for m in self._mappings]

    def load_persisted(self, raw: Any) -> None:
        items_raw = raw.get("mappings") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        loaded: list[CloudPathMapping] = []
        for entry in items_raw or ():
            if not isinstance(entry, dict):
                continue
            try:
                m = CloudPathMapping.model_validate(entry)
            except Exception:  # noqa: BLE001
                continue
            plex_prefix = normalize_posix_path(m.plex_prefix)
            cloud_prefix = normalize_posix_path(m.cloud_prefix)
            storage = m.storage.strip()
            if not plex_prefix or not cloud_prefix or not storage or is_local_storage(storage) or is_vlib_path(plex_prefix):
                continue
            sid = (m.server_id or "").strip() or None
            loaded.append(CloudPathMapping(
                mapping_id=m.mapping_id or _mapping_id(sid, plex_prefix, storage, cloud_prefix),
                plex_prefix=plex_prefix,
                storage=storage,
                storage_name=m.storage_name or storage,
                cloud_prefix=cloud_prefix,
                server_id=sid,
            ))
        self._mappings = loaded
        self._revision = compute_mappings_revision(loaded)

    def save_mappings(self, inputs: Sequence[CloudPathMappingInput]) -> tuple[list[CloudPathMapping], str, bool]:
        """校验并保存完整目录对应列表，返回 (映射列表, 新版本号, 版本号是否变化)。"""
        normalized: list[CloudPathMapping] = []
        seen_keys: set[tuple[str, str]] = set()
        for raw in inputs:
            plex_prefix = normalize_posix_path(raw.plex_prefix)
            cloud_prefix = normalize_posix_path(raw.cloud_prefix)
            storage_ref = (raw.storage or "").strip()
            server_id = (raw.server_id or "").strip() or None
            if not plex_prefix or not plex_prefix.startswith("/"):
                raise ValueError("Plex 目录路径必须是有效的绝对路径")
            if is_vlib_path(plex_prefix):
                raise ValueError("虚拟库目录（/cirvel/vlib/）不支持配置网盘目录对应")
            if not cloud_prefix or not cloud_prefix.startswith("/"):
                raise ValueError("网盘目录路径必须是有效的绝对路径")
            storage_info = self._storage.get_storage_info(storage_ref)
            if storage_info is None:
                raise ValueError(f"网盘存储「{storage_ref or '空'}」不存在或不是非本地存储")
            dedup_key = (server_id or "", _fold_name(plex_prefix))
            if dedup_key in seen_keys:
                raise ValueError(f"Plex 目录「{plex_prefix}」存在重复的目录对应，请去掉重复项")
            seen_keys.add(dedup_key)
            normalized.append(CloudPathMapping(
                mapping_id=_mapping_id(server_id, plex_prefix, storage_info.id, cloud_prefix),
                plex_prefix=plex_prefix,
                storage=storage_info.id,
                storage_name=storage_info.name,
                cloud_prefix=cloud_prefix,
                server_id=server_id,
            ))

        new_rev = compute_mappings_revision(normalized)
        changed = new_rev != self._revision
        payload = {"revision": new_rev, "mappings": [m.model_dump(mode="json") for m in normalized]}
        self._save_mappings(payload)
        self._mappings = normalized
        self._revision = new_rev
        return self.mappings, new_rev, changed

    def list_candidates(
        self,
        *,
        plex_server: Optional[str] = None,
        plex_section_id: Optional[str] = None,
        plex_parent: Optional[str] = None,
        storage: Optional[str] = None,
        cloud_parent: Optional[str] = None,
    ) -> CloudMappingCandidatesData:
        """返回两边可选目录：Plex 根目录（排除虚拟库）、可选 Plex 子目录、网盘存储与可选网盘子目录。"""
        servers = list(self._servers_provider())
        plex_roots: list[PlexDirectoryCandidate] = []
        for srv in servers:
            for lib in srv.libraries:
                if lib.type not in SUPPORTED_SECTION_TYPES:
                    continue
                for loc in lib.locations:
                    norm = normalize_posix_path(loc)
                    if not norm or is_vlib_path(norm):
                        continue
                    plex_roots.append(PlexDirectoryCandidate(
                        server_name=srv.name,
                        server_id=srv.server_id,
                        library_id=lib.id,
                        library_title=lib.title,
                        library_type=lib.type,
                        path=norm,
                    ))

        plex_subdirs: list[str] = []
        if plex_section_id and plex_parent:
            norm_parent = normalize_posix_path(plex_parent)
            if norm_parent and not is_vlib_path(norm_parent):
                endpoints = self._endpoints_provider()
                target_srv = next(
                    (
                        s for s in servers
                        if (not plex_server or s.name == plex_server or s.server_id == plex_server)
                        and any(lib.id == plex_section_id for lib in s.libraries)
                    ),
                    None,
                )
                if target_srv is not None and (ep := endpoints.get(target_srv.name)) is not None:
                    lib_obj = next((lib for lib in target_srv.libraries if lib.id == plex_section_id), None)
                    if lib_obj is not None and lib_obj.type in SUPPORTED_SECTION_TYPES:
                        try:
                            plex_subdirs = self._http_client.list_section_strm_subdirs(
                                ep, lib_obj.id, lib_obj.type, parent_path=norm_parent
                            )
                        except PlexClientError as exc:
                            logger.warning(f"Cirvel 读取 Plex 子目录候选失败：{exc}")

        storages = self._storage.list_cloud_storages()
        cloud_dirs: list[CloudDirectoryCandidate] = []
        cloud_error: Optional[str] = None
        if storage:
            s_info = self._storage.get_storage_info(storage)
            if s_info is None:
                cloud_error = f"未找到非本地存储「{storage}」"
            else:
                target_parent = normalize_posix_path(cloud_parent or "/") or "/"
                try:
                    entries = self._storage.list_dir_once(s_info.id, target_parent)
                    if entries is None:
                        cloud_error = f"存储「{s_info.name}」不支持列举目录或当前不可用"
                    else:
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
                except Exception as exc:  # noqa: BLE001
                    cloud_error = f"读取网盘目录失败：{type(exc).__name__}"

        return CloudMappingCandidatesData(
            plex_roots=plex_roots,
            plex_subdirs=plex_subdirs,
            storages=storages,
            cloud_dirs=cloud_dirs,
            cloud_error=cloud_error,
        )

    def preview_mapping(self, req: CloudMappingPreviewRequest) -> CloudMappingPreviewData:
        """保存前抽取现有 STRM 样本并走同一套解析逻辑试算网盘对应结果，绝不打开 STRM、绝不删除。"""
        plex_prefix = normalize_posix_path(req.plex_prefix)
        cloud_prefix = normalize_posix_path(req.cloud_prefix)
        if not plex_prefix or not plex_prefix.startswith("/"):
            raise ValueError("Plex 目录路径必须是有效的绝对路径")
        if is_vlib_path(plex_prefix):
            raise ValueError("虚拟库目录（/cirvel/vlib/）不支持配置网盘目录对应")
        if not cloud_prefix or not cloud_prefix.startswith("/"):
            raise ValueError("网盘目录路径必须是有效的绝对路径")
        storage_info = self._storage.get_storage_info(req.storage)
        if storage_info is None:
            raise ValueError(f"网盘存储「{req.storage}」不存在或不是非本地存储")

        server_id = (req.server_id or "").strip() or None
        mapping = CloudPathMapping(
            mapping_id="preview",
            plex_prefix=plex_prefix,
            storage=storage_info.id,
            storage_name=storage_info.name,
            cloud_prefix=cloud_prefix,
            server_id=server_id,
        )

        # 从匹配该前缀的 Plex 媒体库抽样现有 STRM 路径
        samples: list[str] = []
        endpoints = self._endpoints_provider()
        for srv in self._servers_provider():
            if server_id and srv.server_id != server_id:
                continue
            ep = endpoints.get(srv.name)
            if ep is None:
                continue
            for lib in srv.libraries:
                if lib.type not in SUPPORTED_SECTION_TYPES:
                    continue
                if not any(
                    (nl := normalize_posix_path(loc)) and not is_vlib_path(nl)
                    and (is_relative_to(plex_prefix, nl) or is_relative_to(nl, plex_prefix))
                    for loc in lib.locations
                ):
                    continue
                remaining = req.sample_limit - len(samples)
                if remaining <= 0:
                    break
                try:
                    got = self._http_client.sample_section_strm_paths(
                        ep, lib.id, lib.type, prefix=plex_prefix, limit=remaining
                    )
                    for p in got:
                        if p not in samples:
                            samples.append(p)
                            if len(samples) >= req.sample_limit:
                                break
                except PlexClientError:
                    continue

        batch = CloudDeleteBatchState()
        video_exts = host_video_extensions()
        items: list[CloudMappingPreviewItem] = []
        matched_count = 0
        for strm_path in samples:
            mapped_hint = self._mapped_hint(mapping, strm_path, video_exts)
            try:
                found = self._resolve_by_mapping(mapping, strm_path, video_exts=video_exts, batch=batch)
                if found is None:
                    items.append(CloudMappingPreviewItem(
                        plex_path=strm_path, mapped_cloud_path=mapped_hint, status="missing",
                        message="网盘里没有找到对应视频文件",
                    ))
                else:
                    matched_count += 1
                    items.append(CloudMappingPreviewItem(
                        plex_path=strm_path, mapped_cloud_path=mapped_hint, status="matched",
                        matched_path=normalize_posix_path(found.path or ""),
                        matched_size=parse_optional_int(found.size),
                        message="已唯一命中网盘文件",
                    ))
            except PermanentBlockError as exc:
                st: Literal["ambiguous", "is_dir", "missing", "error"] = (
                    "is_dir" if "文件夹" in str(exc) else ("ambiguous" if exc.category == "cloud_ambiguous" else "error")
                )
                items.append(CloudMappingPreviewItem(
                    plex_path=strm_path, mapped_cloud_path=mapped_hint, status=st, message=str(exc),
                ))
            except RetryableStepError as exc:
                items.append(CloudMappingPreviewItem(
                    plex_path=strm_path, mapped_cloud_path=mapped_hint, status="error", message=str(exc),
                ))

        return CloudMappingPreviewData(
            plex_prefix=plex_prefix,
            storage=storage_info.id,
            storage_name=storage_info.name,
            cloud_prefix=cloud_prefix,
            sample_count=len(samples),
            matched_count=matched_count,
            items=items,
        )

    def match_mapping(self, strm_path: str, *, server_id: Optional[str] = None) -> Optional[CloudPathMapping]:
        """按最长目录前缀匹配；同一路径同深度若存在多条冲突映射，抛出歧义错误绝不猜测。"""
        norm = normalize_posix_path(strm_path)
        if not norm or is_vlib_path(norm):
            return None
        candidates: list[tuple[int, int, CloudPathMapping]] = []
        for m in self._mappings:
            if m.server_id and server_id and m.server_id != server_id:
                continue
            if m.server_id and not server_id:
                continue
            if is_relative_to(norm, m.plex_prefix, strict=True):
                depth = len(path_parts(m.plex_prefix))
                specificity = 1 if m.server_id else 0
                candidates.append((depth, specificity, m))
        if not candidates:
            return None
        candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
        top_depth, top_spec, best = candidates[0]
        tied = [c[2] for c in candidates if c[0] == top_depth and c[1] == top_spec]
        if len(tied) > 1:
            raise PermanentBlockError(
                f"同一 STRM 目录命中了 {len(tied)} 条同等层级的网盘目录对应，无法确定删哪一个，未删除，请检查目录对应配置",
                category="cloud_ambiguous", location=norm,
            )
        return best

    @staticmethod
    def _mapped_hint(mapping: CloudPathMapping, strm_path: str, video_exts: frozenset[str]) -> str:
        norm = normalize_posix_path(strm_path)
        rel = PurePosixPath(norm).relative_to(PurePosixPath(mapping.plex_prefix)).as_posix()
        stripped = _strip_strm_suffix(rel)
        return _join_posix(mapping.cloud_prefix, stripped)

    def _list_dir_cached(self, storage: str, parent_dir: str, *, batch: CloudDeleteBatchState) -> list[FileItem]:
        """不递归列目录，同一目录一批只列一次；列表为空或报错均按查询失败重试，识别限流并止步。"""
        norm_parent = normalize_posix_path(parent_dir) or "/"
        key = (storage, norm_parent)
        if key in batch.dir_cache:
            return batch.dir_cache[key]
        if storage in batch.rate_limited_storages:
            raise CloudRateLimitError(
                f"网盘存储「{storage}」已触发限流，本批暂停删除，稍后会自动继续",
                storage=storage, location=norm_parent, retry_delay_seconds=self._retry_interval,
            )
        try:
            entries = self._storage.list_dir_once(storage, norm_parent)
        except FileNotFoundError as exc:
            # 115 限流或列目录检索出错时会抛出 FileNotFoundError，一律按查询出错稍后重试。
            if is_rate_limit_error(exc) or "115" in str(exc):
                batch.rate_limited_storages.add(storage)
                raise CloudRateLimitError(
                    f"列举网盘目录「{norm_parent}」出错（可能触发网盘限流），已暂停本批，稍后会自动重试",
                    storage=storage, location=norm_parent, retry_delay_seconds=self._retry_interval,
                ) from exc
            raise RetryableStepError(
                f"列举网盘目录「{norm_parent}」出错，暂时无法确认文件，稍后会自动重试",
                category="disk_offline", location=norm_parent,
            ) from exc
        except Exception as exc:  # noqa: BLE001
            if is_rate_limit_error(exc):
                batch.rate_limited_storages.add(storage)
                raise CloudRateLimitError(
                    f"网盘存储「{storage}」触发限流，已暂停本批，稍后会自动继续",
                    storage=storage, location=norm_parent, retry_delay_seconds=self._retry_interval,
                ) from exc
            raise RetryableStepError(
                f"列举网盘目录「{norm_parent}」失败，暂时无法确认文件，稍后会自动重试",
                category="disk_offline", location=norm_parent,
            ) from exc

        # 列表为空算没读到：OpenList 与 rclone 列目录失败也会返回空列表，绝不误判为文件不存在。
        if not entries:
            raise RetryableStepError(
                f"网盘目录「{norm_parent}」列表为空或暂时读不到，无法确认文件，稍后会自动重试",
                category="disk_offline", location=norm_parent,
            )
        batch.dir_cache[key] = list(entries)
        return batch.dir_cache[key]

    def _get_strict_file(self, storage: str, cloud_path: str, *, batch: CloudDeleteBatchState) -> Optional[FileItem]:
        """精确查询单个网盘路径，区分不存在与查询出错/限流，并拒绝文件夹。"""
        norm = normalize_posix_path(cloud_path)
        if storage in batch.rate_limited_storages:
            raise CloudRateLimitError(
                f"网盘存储「{storage}」已触发限流，本批暂停删除，稍后会自动继续",
                storage=storage, location=norm, retry_delay_seconds=self._retry_interval,
            )
        try:
            item = self._storage.get_file_item_strict(storage, norm)
        except (StorageQueryError, Exception) as exc:  # noqa: BLE001
            if is_rate_limit_error(exc):
                batch.rate_limited_storages.add(storage)
                raise CloudRateLimitError(
                    f"网盘存储「{storage}」触发限流，已暂停本批，稍后会自动继续",
                    storage=storage, location=norm, retry_delay_seconds=self._retry_interval,
                ) from exc
            raise RetryableStepError(
                f"查询网盘文件「{norm}」失败，暂时无法确认状态，稍后会自动重试",
                category="disk_offline", location=norm,
            ) from exc
        if item is None:
            return None
        if item.type != "file":
            raise PermanentBlockError(
                f"网盘路径「{norm}」对应的是文件夹而不是文件，未删除，请手动核对",
                category="manual_check", location=norm,
            )
        return item

    def _resolve_by_mapping(
        self,
        mapping: CloudPathMapping,
        strm_path: str,
        *,
        video_exts: frozenset[str],
        batch: CloudDeleteBatchState,
    ) -> Optional[FileItem]:
        norm = normalize_posix_path(strm_path)
        rel = PurePosixPath(norm).relative_to(PurePosixPath(mapping.plex_prefix)).as_posix()
        rel_path = PurePosixPath(rel)
        stripped_leaf = _strip_strm_suffix(rel_path.name)
        rel_parent = "" if rel_path.parent.as_posix() == "." else rel_path.parent.as_posix()
        target_parent = _join_posix(mapping.cloud_prefix, rel_parent)

        if _video_stem(stripped_leaf, video_exts) is not None:
            full_cloud_path = _join_posix(target_parent, stripped_leaf)
            return self._get_strict_file(mapping.storage, full_cloud_path, batch=batch)

        entries = self._list_dir_cached(mapping.storage, target_parent, batch=batch)
        target_folded = _fold_name(stripped_leaf)
        matched_videos: list[FileItem] = []
        matched_dir: Optional[FileItem] = None
        for entry in entries:
            entry_name = entry.name or PurePosixPath(normalize_posix_path(entry.path or "")).name
            if not entry_name:
                continue
            if entry.type == "dir":
                if _fold_name(entry_name) == target_folded:
                    matched_dir = entry
                continue
            if entry.type != "file":
                continue
            stem = _video_stem(entry_name, video_exts)
            if stem is not None and _fold_name(stem) == target_folded:
                matched_videos.append(entry)

        if len(matched_videos) > 1:
            names = "、".join(it.name or it.path or "" for it in matched_videos[:4])
            raise PermanentBlockError(
                f"网盘目录里有 {len(matched_videos)} 个同名视频文件（{names}），无法确定删哪一个，未删除，请手动核对",
                category="cloud_ambiguous", location=target_parent,
            )
        if len(matched_videos) == 1:
            return matched_videos[0]
        if matched_dir is not None:
            raise PermanentBlockError(
                f"网盘路径「{matched_dir.path}」是文件夹而不是文件，未删除，请手动核对",
                category="manual_check", location=matched_dir.path,
            )
        return None

    def _query_cloud_history(self, task: CleanupTask, *, depth: int, video_exts: frozenset[str]) -> Optional[tuple[str, str, Optional[int], Optional[str], Optional[str], Optional[int]]]:
        """R8 补充：优先从成功整理记录里查网盘目标路径，正好 1 条返回 (storage, dest, expected_size, image, title, year)。"""
        part_segs = path_parts(task.part_path or "")
        if len(part_segs) < depth:
            return None
        leaf_stripped = _strip_strm_suffix(part_segs[-1])
        stem = _video_stem(leaf_stripped, video_exts) or leaf_stripped
        if not stem:
            return None

        nfc, nfd = unicodedata.normalize("NFC", stem), unicodedata.normalize("NFD", stem)
        seen_ids: set[int] = set()
        rows: list[Any] = []
        for qtext in (nfc, nfd) if nfd != nfc else (nfc,):
            page_num = 1
            while True:
                page = self._list_history_fn(
                    TransferHistoryFilter(status=True, text=qtext),
                    QueryPageRequest(page=page_num, count=MAX_QUERY_PAGE_SIZE, sort=_SORT_DESC),
                )
                for r in page.items:
                    if r.id not in seen_ids:
                        seen_ids.add(r.id)
                        rows.append(r)
                if not page.items or page_num * MAX_QUERY_PAGE_SIZE >= page.total:
                    break
                page_num += 1

        folder_tail = fold_parts(part_segs[-depth:-1])
        folded_stem = _fold_name(stem)
        latest_by_dest: dict[tuple[str, str], Any] = {}
        for rec in rows:
            if rec.status is not True or is_local_storage(rec.dest_storage):
                continue
            dest_norm = normalize_posix_path(str(rec.dest or ""))
            rs = path_parts(dest_norm)
            if len(rs) < depth or fold_parts(rs[-depth:-1]) != folder_tail:
                continue
            rec_stem = _video_stem(_strip_strm_suffix(rs[-1]), video_exts) or _strip_strm_suffix(rs[-1])
            if _fold_name(rec_stem) != folded_stem:
                continue
            dkey = (str(rec.dest_storage or "").strip(), dest_norm)
            latest_by_dest.setdefault(dkey, rec)

        matched: list[tuple[Any, Optional[int]]] = []
        for rec in latest_by_dest.values():
            dest_sz = extract_fileitem_meta(rec.dest_fileitem)[0]
            src_sz = extract_fileitem_meta(rec.src_fileitem)[0]
            rec_sz = dest_sz if has_valid_size(dest_sz) else src_sz
            if sizes_match(rec_sz, task.part_size):
                matched.append((rec, rec_sz))

        if not matched:
            return None
        if len(matched) > 1:
            locs = "、".join(f"{r.dest_storage}:{r.dest}" for r, _ in matched[:4])
            raise PermanentBlockError(
                f"找到 {len(matched)} 条匹配的网盘整理记录（{locs}），无法确定删哪一个，未删除，请手动核对",
                category="cloud_ambiguous", location=locs, size=task.part_size,
            )
        rec, rec_sz = matched[0]
        return (
            str(rec.dest_storage).strip(),
            normalize_posix_path(str(rec.dest or "")),
            rec_sz,
            str(rec.image or "").strip() or None,
            str(rec.title or "").strip() or None,
            parse_optional_int(rec.year),
        )

    def execute_cloud_task(
        self,
        task: CleanupTask,
        *,
        depth: int,
        batch: CloudDeleteBatchState,
        on_task_bound: Callable[[CleanupTask], None] = lambda _: None,
    ) -> Optional[RecentCleanupActivity]:
        """执行单条删网盘任务；返回最近动态表示已完成，或抛出 Retryable/Permanent/Invalidated 异常。"""
        strm_path = normalize_posix_path(task.part_path or "")
        if not strm_path or is_vlib_path(strm_path):
            return build_task_activity(task, now=self._clock(), kept_notes=["虚拟库或无效 STRM 路径，未删除网盘文件"])

        video_exts = host_video_extensions()
        target_storage: Optional[str] = None
        target_item: Optional[FileItem] = None
        expected_size: Optional[int] = task.part_size
        from_history = False

        # 1. R8 补充：已绑定的整理记录网盘路径直接复用（即使联动清理已先核销整理记录），否则查整理记录并立即绑定。
        if task.cloud_source == "history" and task.cloud_storage and task.cloud_path:
            from_history = True
            h_storage, h_dest = task.cloud_storage, task.cloud_path
            expected_size = task.last_size if has_valid_size(task.last_size) else task.part_size
            target_storage = h_storage
            target_item = self._get_strict_file(h_storage, h_dest, batch=batch)
            if target_item is None:
                raise PermanentBlockError(
                    f"网盘上没有找到整理记录对应的文件「{h_dest}」，未删除，请手动核对",
                    category="cloud_ambiguous", location=h_dest, size=expected_size,
                )
            actual_sz = parse_optional_int(target_item.size)
            if has_valid_size(expected_size) and (not has_valid_size(actual_sz) or actual_sz != expected_size):
                raise PermanentBlockError(
                    f"网盘文件「{h_dest}」大小与整理记录不一致，未删除，请手动核对",
                    category="manual_check", location=h_dest, size=actual_sz,
                )
        elif (hist_hit := self._query_cloud_history(task, depth=depth, video_exts=video_exts)) is not None:
            from_history = True
            h_storage, h_dest, h_size, h_img, h_title, h_year = hist_hit
            target_storage = h_storage
            if h_img and not task.poster:
                task.poster = h_img
            if h_title and not task.media_title:
                task.media_title = h_title
            if h_year is not None and task.year is None:
                task.year = h_year
            expected_size = h_size if has_valid_size(h_size) else task.part_size
            task.cloud_source = "history"
            task.cloud_storage = h_storage
            task.cloud_path = h_dest
            task.last_size = expected_size
            on_task_bound(task)
            target_item = self._get_strict_file(h_storage, h_dest, batch=batch)
            if target_item is None:
                raise PermanentBlockError(
                    f"网盘上没有找到整理记录对应的文件「{h_dest}」，未删除，请手动核对",
                    category="cloud_ambiguous", location=h_dest, size=expected_size,
                )
            actual_sz = parse_optional_int(target_item.size)
            if has_valid_size(expected_size) and (not has_valid_size(actual_sz) or actual_sz != expected_size):
                raise PermanentBlockError(
                    f"网盘文件「{h_dest}」大小与整理记录不一致，未删除，请手动核对",
                    category="manual_check", location=h_dest, size=actual_sz,
                )
        else:
            # 2. 按目录对应换算：若映射已修改，按旧映射记下的待办立即作废。
            if task.mapping_revision is not None and task.mapping_revision != self._revision:
                raise TaskInvalidatedError("网盘目录对应已修改，按旧对应记下的删网盘待办已取消，无需处理")
            task.cloud_source = "mapping"
            server_id = task.server_key[3:] if (task.server_key and task.server_key.startswith("id:")) else None
            mapping = self.match_mapping(strm_path, server_id=server_id)
            if mapping is None:
                return build_task_activity(
                    task, now=self._clock(),
                    kept_notes=["未找到网盘整理记录，也没有匹配的网盘目录对应，未删除网盘文件"],
                )
            target_storage = mapping.storage
            task.cloud_storage = target_storage
            on_task_bound(task)
            target_item = self._resolve_by_mapping(mapping, strm_path, video_exts=video_exts, batch=batch)
            if target_item is None:
                raise PermanentBlockError(
                    "网盘上没有找到对应的视频文件，未删除，请手动核对",
                    category="cloud_ambiguous", location=self._mapped_hint(mapping, strm_path, video_exts),
                )
            actual_sz = parse_optional_int(target_item.size)
            if has_valid_size(task.part_size) and has_valid_size(actual_sz) and actual_sz != task.part_size:
                raise PermanentBlockError(
                    f"网盘文件「{target_item.path}」大小与 STRM 记录不一致，未删除，请手动核对",
                    category="manual_check", location=target_item.path, size=actual_sz,
                )

        assert target_item is not None and target_storage is not None
        if target_item.type != "file":
            raise PermanentBlockError(
                f"网盘路径「{target_item.path}」是文件夹而不是文件，未删除，请手动核对",
                category="manual_check", location=target_item.path,
            )

        if target_storage in batch.rate_limited_storages:
            raise CloudRateLimitError(
                f"网盘存储「{target_storage}」已触发限流，本批暂停删除，稍后会自动继续",
                storage=target_storage, location=target_item.path, retry_delay_seconds=self._retry_interval,
            )

        try:
            ok = self._storage.delete_single_file(target_item)
        except PermanentBlockError:
            raise
        except Exception as exc:  # noqa: BLE001
            if is_rate_limit_error(exc):
                batch.rate_limited_storages.add(target_storage)
                raise CloudRateLimitError(
                    f"删除网盘文件时触发限流，已暂停本批，稍后会自动继续",
                    storage=target_storage, location=target_item.path, retry_delay_seconds=self._retry_interval,
                ) from exc
            raise RetryableStepError(
                f"删除网盘文件「{target_item.path}」失败，稍后会自动重试，请检查网盘连接",
                category="disk_offline", location=target_item.path,
            ) from exc

        if not ok:
            raise RetryableStepError(
                f"删除网盘文件「{target_item.path}」未成功，稍后会自动重试，请检查网盘连接与权限",
                category="disk_offline", location=target_item.path,
            )

        norm_target = normalize_posix_path(target_item.path or "")
        batch.evict_deleted(target_storage, norm_target)
        file_size = parse_optional_int(target_item.size)
        source_note = "按整理记录清理网盘文件" if from_history else "按目录对应清理网盘文件"
        return build_task_activity(
            task,
            now=self._clock(),
            deleted_files=[
                CleanupFileRecord(
                    name=target_item.name or PurePosixPath(norm_target).name or norm_target,
                    path=norm_target,
                    storage=target_storage,
                    size=file_size,
                    freed_size=file_size or 0,
                )
            ],
            kept_notes=[source_note],
        )

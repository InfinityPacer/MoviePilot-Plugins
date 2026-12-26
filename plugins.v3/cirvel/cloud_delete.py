"""
按目录对应或整理记录安全删除网盘视频文件。

职责与边界：
- 建任务时先用目录对应定下来源：命中目录对应的严格按该条对应执行，未命中的才走整理记录，定下后不切换；
- 带视频扩展名或整理记录走 get_file_item_strict，不带扩展名先严查目录项再列单层目录（同目录同批缓存，绝不递归）；
- 严禁调用 StorageChain.delete_media_file，只用 StorageChain.delete_file 删除唯一命中的单个普通文件；
- 排除 .strm 候选，核对同条目留存 STRM、文件大小与重新整理记录，遇连续查询或删除失败按存储维度冷却 10 分钟；
- 绝不打开 STRM 文件，过滤 /cirvel/vlib/ 虚拟库，提供两边目录候选、保存前试算与保存。
"""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal, NoReturn, Optional

from app.chain.storage import StorageChain
from app.schemas.file import FileItem
from app.schemas.query import TransferHistoryFilter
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
    is_record_newer_than,
    media_stem,
    parse_optional_int,
    query_transfer_history,
    query_transfer_history_by_text,
    split_title_year,
    strip_strm_suffix,
)
from .client import (
    SUPPORTED_SECTION_TYPES,
    CirvelHttpClient,
    PlexClientError,
    PlexServerEndpoint,
    fold_name,
    fold_parts,
    is_relative_to,
    is_vlib_path,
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
    IntegrationEventPart,
    PlexDirectoryCandidate,
    PlexServerStatus,
    RecentCleanupActivity,
)
from .subscribe_backfill import format_season_label

_PLEX_DIR_CACHE_TTL_SECONDS = 600.0
_EMPTY_DIR_MAX_ROUNDS = 2
_EMPTY_DIR_RETRY_SECONDS = 60.0
_STORAGE_FAIL_PAUSE_THRESHOLD = 2


def _server_matches_key(srv: PlexServerStatus, server_key: Optional[str]) -> bool:
    if not server_key:
        return True
    if server_key.startswith("id:"):
        return srv.server_id == server_key[3:]
    if server_key.startswith("name:"):
        return srv.name == server_key[5:]
    return False


class CloudRateLimitError(RetryableStepError):
    """网盘存储连续无法确认状态，按存储维度暂停 10 分钟，稍后自动继续。"""

    def __init__(
        self,
        message: str,
        *,
        storage: str,
        location: Optional[str] = None,
        retry_delay_seconds: float = RETRY_INTERVAL_SECONDS,
        paused_skip: bool = False,
    ) -> None:
        super().__init__(message, category="cloud_rate_limit", retry_delay_seconds=retry_delay_seconds, location=location)
        self.storage = storage
        self.paused_skip = paused_skip


def _mapping_id(server_id: Optional[str], plex_prefix: str, storage: str, cloud_prefix: str) -> str:
    raw = f"{server_id or ''}|{plex_prefix}|{storage}|{cloud_prefix}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _cloud_video_extensions() -> frozenset[str]:
    """网盘视频候选扩展名集合，固定排除 .strm 以免误删网盘里的 STRM 或触发重名冲突。"""
    return host_video_extensions() - {".strm"}


def _video_stem(filename: str, video_exts: frozenset[str]) -> Optional[str]:
    """仅当文件带真实视频扩展名时返回去掉扩展名后的主名，否则返回 None。"""
    p = PurePosixPath(filename)
    return p.stem if p.suffix.lower() in video_exts else None


def _join_posix(prefix: str, rel: str) -> str:
    base = normalize_posix_path(prefix)
    tail = rel.strip("/")
    if not tail or tail == ".":
        return base or "/"
    return f"/{tail}" if base == "/" else f"{base}/{tail}"


def _cloud_sizes_compatible(
    actual_size: Optional[int],
    *,
    strm_size: Optional[int],
    history_sizes: Sequence[int] = (),
) -> bool:
    """任一侧缺有效大小时放行；两侧都有时，网盘大小与 STRM 大小或记录源/目标大小任一相等即一致。"""
    if not has_valid_size(actual_size):
        return True
    expected = [sz for sz in (*history_sizes, strm_size) if has_valid_size(sz)]
    return not expected or actual_size in expected


@dataclass(frozen=True, slots=True)
class _CloudHistoryCandidate:
    storage: str
    dest: str
    sizes: tuple[int, ...]
    image: Optional[str]
    title: Optional[str]
    year: Optional[int]


class CloudStorageAdapter:
    """对宿主 StorageChain 与 StorageHelper 的薄封装，约束公开调用面。"""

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
        conf = self._helper_factory().get_storage(target)
        if conf is None or is_local_storage(conf.id) or conf.type == "local":
            return None
        sid = str(conf.id or target)
        return CloudStorageInfo(id=sid, name=str(conf.name or sid), type=str(conf.type or sid))

    def get_file_item_strict(self, storage: str, path: str) -> Optional[FileItem]:
        return self._chain_factory().get_file_item_strict(storage=storage, path=Path(path))

    def list_dir_once(
        self,
        storage: str,
        dir_path: str,
    ) -> tuple[Literal["ok", "not_found", "not_dir", "empty", "error"], list[FileItem]]:
        """
        列举单层目录（绝不递归）。

        非根目录先经 get_file_item_strict 取得带远端标识的目录项再交给 StorageChain.list_files，
        宿主返回 None 表示读取失败，返回空列表表示目录为空。
        """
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
        if not entries:
            return "empty", []
        return "ok", list(entries)

    def delete_single_file(self, item: FileItem) -> bool:
        """硬边界：只允许删除单个普通文件，绝不调用 delete_media_file，绝不删除文件夹。"""
        if item.type != "file":
            raise PermanentBlockError("目标不是普通文件，拒绝删除网盘文件夹，请手动核对", category="manual_check", location=item.path)
        return bool(self._chain_factory().delete_file(item))


class CloudDeleteBatchState:
    """单次 process_pending 批次内的网盘目录与反向清 STRM 列表缓存。"""

    def __init__(self) -> None:
        self.dir_cache: dict[tuple[str, str], tuple[Literal["ok", "not_found", "empty"], list[FileItem]]] = {}
        self.cloud_file_gone: dict[tuple[str, str], bool] = {}
        self.reverse_wanted: dict[tuple[str, str], set[tuple[str, ...]]] = {}
        self.plex_strm_cache: dict[tuple[str, str], tuple[Literal["ok", "error"], Any]] = {}
        self.deleted_plex_medias: set[tuple[str, str, int]] = set()

    def evict_deleted(self, storage: str, deleted_path: str) -> None:
        norm = normalize_posix_path(deleted_path)
        parent = normalize_posix_path(PurePosixPath(norm).parent.as_posix()) or "/"
        key = (storage, parent)
        if (cached := self.dir_cache.get(key)) is not None and cached[0] == "ok":
            self.dir_cache[key] = ("ok", [it for it in cached[1] if normalize_posix_path(it.path or "") != norm])


class CloudDeleteManager:
    """管理网盘目录对应配置、候选与试算，以及 STRM 删除时的网盘单文件安全清理。"""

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
        self._lock = threading.RLock()
        self._mappings: list[CloudPathMapping] = []
        # 连续失败计数与冷却截止时间保存在管理器中，跨逐条推送生效且按存储彼此隔离。
        self._storage_fail_streak: dict[str, int] = {}
        self._storage_paused_until: dict[str, float] = {}
        self._plex_dirs_cache: dict[tuple[str, str, str], tuple[float, frozenset[str]]] = {}

    @property
    def mappings(self) -> list[CloudPathMapping]:
        with self._lock:
            return [m.model_copy(deep=True) for m in self._mappings]

    def current_mapping_for_task(self, task: CleanupTask) -> tuple[bool, Optional[CloudPathMapping]]:
        """核对任务建单时的对应与当前 match_mapping 结果是否一致，返回 (是否有效, 当前对应)。"""
        expected_id = task.mapping_id if task.cloud_source == "mapping" else None
        sid = task.server_key[3:] if (task.server_key and task.server_key.startswith("id:")) else None
        try:
            current = self.match_mapping(task.part_path or "", server_id=sid)
        except PermanentBlockError:
            return False, None
        actual_id = current.mapping_id if current is not None else None
        return (actual_id == expected_id), current

    def resolve_storage_id(self, storage_ref: Optional[str]) -> str:
        raw = str(storage_ref or "").strip()
        if not raw or is_local_storage(raw):
            return "local"
        info = self._storage.get_storage_info(raw)
        return info.id if info is not None else raw

    def storage_paused_remaining(self, storage: Optional[str]) -> Optional[float]:
        if not storage:
            return None
        now = self._clock()
        with self._lock:
            until = self._storage_paused_until.get(storage)
            if until is None:
                return None
            if until > now:
                return max(1.0, until - now)
            self._storage_paused_until.pop(storage, None)
            self._storage_fail_streak.pop(storage, None)
            return None

    def _check_storage_paused(self, storage: str, *, location: Optional[str] = None) -> None:
        if (rem := self.storage_paused_remaining(storage)) is not None:
            raise CloudRateLimitError(
                f"网盘存储「{storage}」连续查询失败，已暂停 10 分钟，稍后会自动继续",
                storage=storage, location=location, retry_delay_seconds=rem, paused_skip=True,
            )

    def _record_storage_success(self, storage: str) -> None:
        with self._lock:
            self._storage_fail_streak.pop(storage, None)
            self._storage_paused_until.pop(storage, None)

    def _record_storage_failure(self, storage: str, *, reason: str, location: Optional[str] = None) -> NoReturn:
        now = self._clock()
        with self._lock:
            streak = self._storage_fail_streak.get(storage, 0) + 1
            if streak >= _STORAGE_FAIL_PAUSE_THRESHOLD:
                self._storage_fail_streak.pop(storage, None)
                self._storage_paused_until[storage] = now + self._retry_interval
                paused = True
            else:
                self._storage_fail_streak[storage] = streak
                paused = False
        if paused:
            raise CloudRateLimitError(
                f"网盘存储「{storage}」连续无法确认状态，已暂停 10 分钟，稍后会自动继续",
                storage=storage, location=location, retry_delay_seconds=self._retry_interval,
            )
        raise RetryableStepError(reason, category="disk_offline", location=location)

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
        with self._lock:
            self._mappings = loaded

    def _validate_mapping_input(
        self,
        *,
        plex_prefix: str,
        cloud_prefix: str,
        storage: str,
        server_id: Optional[str],
        require_server_if_multi: bool = False,
    ) -> tuple[str, str, CloudStorageInfo, Optional[str]]:
        norm_plex = normalize_posix_path(plex_prefix)
        norm_cloud = normalize_posix_path(cloud_prefix)
        storage_ref = (storage or "").strip()
        clean_sid = (server_id or "").strip() or None
        if not norm_plex or not norm_plex.startswith("/"):
            raise ValueError("Plex 目录路径必须是有效的绝对路径")
        if is_vlib_path(norm_plex):
            raise ValueError("虚拟库目录（/cirvel/vlib/）不支持配置网盘目录对应")
        if not norm_cloud or not norm_cloud.startswith("/"):
            raise ValueError("网盘目录路径必须是有效的绝对路径")
        storage_info = self._storage.get_storage_info(storage_ref)
        if storage_info is None:
            raise ValueError(f"网盘存储「{storage_ref or '空'}」不存在或不是非本地存储")
        if require_server_if_multi and not clean_sid:
            servers = list(self._servers_provider())
            if len(servers) >= 2:
                raise ValueError("当前配置了多台 Plex 服务器，保存目录对应时必须指定所属服务器")
            if len(servers) == 1 and servers[0].server_id:
                clean_sid = servers[0].server_id
        return norm_plex, norm_cloud, storage_info, clean_sid

    def save_mappings(self, inputs: Sequence[CloudPathMappingInput]) -> list[CloudPathMapping]:
        """校验并保存完整目录对应列表，单台 Plex 时自动补齐 server_id。"""
        normalized: list[CloudPathMapping] = []
        seen_keys: set[tuple[str, str]] = set()
        for raw in inputs:
            plex_prefix, cloud_prefix, storage_info, server_id = self._validate_mapping_input(
                plex_prefix=raw.plex_prefix,
                cloud_prefix=raw.cloud_prefix,
                storage=raw.storage,
                server_id=raw.server_id,
                require_server_if_multi=True,
            )
            dedup_key = (server_id or "", fold_name(plex_prefix))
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

        self._save_mappings({"mappings": [m.model_dump(mode="json") for m in normalized]})
        with self._lock:
            self._mappings = normalized
        return self.mappings

    def _get_cached_plex_strm_dirs(self, ep: PlexServerEndpoint, section_id: str, section_type: str) -> frozenset[str]:
        key = (ep.host, section_id, section_type)
        now = self._clock()
        with self._lock:
            cached = self._plex_dirs_cache.get(key)
            if cached is not None and (now - cached[0]) < _PLEX_DIR_CACHE_TTL_SECONDS:
                return cached[1]
        dirs = self._http_client.collect_section_strm_dirs(ep, section_id, section_type)
        with self._lock:
            self._plex_dirs_cache[key] = (self._clock(), dirs)
        return dirs

    def list_candidates(
        self,
        *,
        plex_server: Optional[str] = None,
        plex_section_id: Optional[str] = None,
        plex_parent: Optional[str] = None,
        storage: Optional[str] = None,
        cloud_parent: Optional[str] = None,
    ) -> CloudMappingCandidatesData:
        """返回两边可选目录：Plex 根目录（排除虚拟库）、按库缓存的 Plex 子目录、网盘存储与网盘子目录。"""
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
        plex_error: Optional[str] = None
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
                if target_srv is None or (ep := endpoints.get(target_srv.name)) is None:
                    plex_error = "未找到对应的 Plex 服务器连接配置"
                else:
                    lib_obj = next((lib for lib in target_srv.libraries if lib.id == plex_section_id), None)
                    if lib_obj is not None and lib_obj.type in SUPPORTED_SECTION_TYPES:
                        try:
                            all_dirs = self._get_cached_plex_strm_dirs(ep, lib_obj.id, lib_obj.type)
                            parent_len = len(path_parts(norm_parent))
                            found_sub: set[str] = set()
                            for d in all_dirs:
                                if is_relative_to(d, norm_parent, strict=True):
                                    segs = path_parts(d)
                                    if len(segs) >= parent_len + 1:
                                        found_sub.add("/" + "/".join(segs[: parent_len + 1]))
                            plex_subdirs = sorted(found_sub)
                        except PlexClientError as exc:
                            logger.warning(f"Cirvel 读取 Plex 子目录候选失败：{exc}")
                            plex_error = f"读取 Plex 目录失败：{exc}"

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
                    status, entries = self._storage.list_dir_once(s_info.id, target_parent)
                    if status == "not_found":
                        cloud_error = f"网盘目录「{target_parent}」不存在"
                    elif status == "not_dir":
                        cloud_error = f"网盘路径「{target_parent}」不是文件夹"
                    elif status == "error":
                        cloud_error = f"存储「{s_info.name}」列举目录失败或暂不可用"
                    elif status == "ok":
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
            plex_error=plex_error,
            storages=storages,
            cloud_dirs=cloud_dirs,
            cloud_error=cloud_error,
        )

    def preview_mapping(self, req: CloudMappingPreviewRequest) -> CloudMappingPreviewData:
        """保存前抽取现有 STRM 样本并按同一套解析逻辑试算网盘结果，绝不打开 STRM、绝不删除。"""
        plex_prefix, cloud_prefix, storage_info, server_id = self._validate_mapping_input(
            plex_prefix=req.plex_prefix,
            cloud_prefix=req.cloud_prefix,
            storage=req.storage,
            server_id=req.server_id,
            require_server_if_multi=False,
        )
        mapping = CloudPathMapping(
            mapping_id="preview",
            plex_prefix=plex_prefix,
            storage=storage_info.id,
            storage_name=storage_info.name,
            cloud_prefix=cloud_prefix,
            server_id=server_id,
        )

        samples: list[str] = []
        plex_errors: list[str] = []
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
                except PlexClientError as exc:
                    plex_errors.append(f"读取 Plex「{srv.name}」媒体库「{lib.title}」失败：{exc}")

        batch = CloudDeleteBatchState()
        video_exts = _cloud_video_extensions()
        items: list[CloudMappingPreviewItem] = []
        matched_count = 0
        for strm_path in samples:
            mapped_hint = self.mapped_cloud_path(mapping, strm_path)
            try:
                status, found = self._resolve_by_mapping(mapping, strm_path, video_exts=video_exts, batch=batch, track_cooldown=False)
                if status == "not_found":
                    items.append(CloudMappingPreviewItem(
                        plex_path=strm_path, mapped_cloud_path=mapped_hint, status="missing",
                        message="网盘里没有找到对应视频文件",
                    ))
                elif status == "empty_dir":
                    items.append(CloudMappingPreviewItem(
                        plex_path=strm_path, mapped_cloud_path=mapped_hint, status="error",
                        message="网盘目录列表为空或暂时读不到，无法确认文件",
                    ))
                else:
                    assert found is not None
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
            plex_error="，".join(plex_errors) if plex_errors else None,
        )

    def match_mapping(self, strm_path: str, *, server_id: Optional[str] = None) -> Optional[CloudPathMapping]:
        """按最长目录前缀匹配；同深度同特异性冲突时抛歧义错误，绝不猜测。"""
        norm = normalize_posix_path(strm_path)
        if not norm or is_vlib_path(norm):
            return None
        candidates: list[tuple[int, int, CloudPathMapping]] = []
        with self._lock:
            current = list(self._mappings)
        for m in current:
            if m.server_id and (not server_id or m.server_id != server_id):
                continue
            if is_relative_to(norm, m.plex_prefix, strict=True):
                candidates.append((len(path_parts(m.plex_prefix)), 1 if m.server_id else 0, m))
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
        return best.model_copy(deep=True)

    @staticmethod
    def mapped_cloud_path(mapping: CloudPathMapping, strm_path: str) -> str:
        """把 STRM 绝对路径按目录对应换算为网盘路径（去掉末尾 .strm，不发请求）。"""
        norm = normalize_posix_path(strm_path)
        rel = PurePosixPath(norm).relative_to(PurePosixPath(mapping.plex_prefix)).as_posix()
        return _join_posix(mapping.cloud_prefix, strip_strm_suffix(rel))

    def match_reverse_mappings(
        self,
        storage: str,
        cloud_path: str,
        *,
        server_key: Optional[str] = None,
    ) -> list[CloudPathMapping]:
        """按网盘存储与最长网盘目录前缀反查命中的目录对应（每台 Plex 取最深前缀）。"""
        sid, norm = self.resolve_storage_id(storage), normalize_posix_path(cloud_path)
        if is_local_storage(sid) or not norm or norm.lower().endswith(".strm"):
            return []
        target_sid = server_key[3:] if (server_key and server_key.startswith("id:")) else None
        by_srv: dict[str, list[tuple[int, CloudPathMapping]]] = {}
        with self._lock:
            for m in self._mappings:
                if target_sid and m.server_id and m.server_id != target_sid:
                    continue
                if m.storage == sid and is_relative_to(norm, m.cloud_prefix, strict=True):
                    by_srv.setdefault(m.server_id or "", []).append((len(path_parts(m.cloud_prefix)), m))
        return [m.model_copy(deep=True) for entries in by_srv.values() for top in (max(d for d, _ in entries),) for d, m in entries if d == top]

    def reverse_target_server_keys(self, mappings: Sequence[CloudPathMapping]) -> list[Optional[str]]:
        """按命中的目录对应拆出目标 Plex 服务器键，供每台服务器各自建单、独立判断与重试。"""
        keys: list[Optional[str]] = []
        if any(not m.server_id for m in mappings):
            servers = list(self._servers_provider())
            if not servers:
                return [None]
            for srv in servers:
                k = f"id:{srv.server_id}" if srv.server_id else f"name:{srv.name}"
                if k not in keys:
                    keys.append(k)
        for m in mappings:
            if m.server_id and (k := f"id:{m.server_id}") not in keys:
                keys.append(k)
        return keys or [None]

    @staticmethod
    def reverse_strm_candidates(mapping: CloudPathMapping, cloud_path: str, *, video_exts: frozenset[str]) -> tuple[str, ...]:
        """由网盘路径反算出两种 STRM 命名候选（片.mp4.strm 与 片.strm）。"""
        rel = PurePosixPath(normalize_posix_path(cloud_path)).relative_to(PurePosixPath(mapping.cloud_prefix)).as_posix()
        mapped = _join_posix(mapping.plex_prefix, rel)
        mp = PurePosixPath(mapped)
        alt = mp.with_suffix(".strm").as_posix() if _video_stem(mp.name, video_exts) is not None else None
        return (f"{mapped}.strm", alt) if (alt and alt != f"{mapped}.strm") else (f"{mapped}.strm",)

    def _list_dir_cached(
        self,
        storage: str,
        parent_dir: str,
        *,
        batch: CloudDeleteBatchState,
        track_cooldown: bool,
    ) -> tuple[Literal["ok", "not_found", "empty"], list[FileItem]]:
        """单层列目录并按批缓存：暂停检查先于读缓存；返回 None 按失败重试，空列表按空目录处理。"""
        norm_parent = normalize_posix_path(parent_dir) or "/"
        if track_cooldown:
            self._check_storage_paused(storage, location=norm_parent)
        key = (storage, norm_parent)
        if key in batch.dir_cache:
            return batch.dir_cache[key]
        try:
            status, entries = self._storage.list_dir_once(storage, norm_parent)
        except Exception as exc:  # noqa: BLE001
            reason = f"列举网盘目录「{norm_parent}」失败，暂时无法确认状态，稍后会自动重试"
            if track_cooldown:
                self._record_storage_failure(storage, reason=reason, location=norm_parent)
            raise RetryableStepError(reason, category="disk_offline", location=norm_parent) from exc

        if status == "error":
            reason = f"列举网盘目录「{norm_parent}」失败，暂时无法确认状态，稍后会自动重试"
            if track_cooldown:
                self._record_storage_failure(storage, reason=reason, location=norm_parent)
            raise RetryableStepError(reason, category="disk_offline", location=norm_parent)

        if track_cooldown:
            self._record_storage_success(storage)
        if status == "not_dir":
            raise PermanentBlockError(
                f"网盘路径「{norm_parent}」不是文件夹，未删除，请手动核对",
                category="manual_check", location=norm_parent,
            )
        batch.dir_cache[key] = (status, entries)
        return status, entries

    def _get_strict_file(
        self,
        storage: str,
        cloud_path: str,
        *,
        track_cooldown: bool,
    ) -> Optional[FileItem]:
        """精确查询单个网盘路径：正常返回即清零连续失败，返回 None 表示确认不存在，查到文件夹拒删。"""
        norm = normalize_posix_path(cloud_path)
        if track_cooldown:
            self._check_storage_paused(storage, location=norm)
        try:
            item = self._storage.get_file_item_strict(storage, norm)
        except Exception as exc:  # noqa: BLE001
            reason = f"查询网盘文件「{norm}」失败，暂时无法确认状态，稍后会自动重试"
            if track_cooldown:
                self._record_storage_failure(storage, reason=reason, location=norm)
            raise RetryableStepError(reason, category="disk_offline", location=norm) from exc
        if track_cooldown:
            self._record_storage_success(storage)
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
        track_cooldown: bool,
    ) -> tuple[Literal["found", "not_found", "empty_dir"], Optional[FileItem]]:
        mapped_path = self.mapped_cloud_path(mapping, strm_path)
        mapped_p = PurePosixPath(mapped_path)
        stripped_leaf = mapped_p.name
        target_parent = normalize_posix_path(mapped_p.parent.as_posix()) or "/"

        if _video_stem(stripped_leaf, video_exts) is not None:
            item = self._get_strict_file(mapping.storage, mapped_path, track_cooldown=track_cooldown)
            return ("not_found", None) if item is None else ("found", item)

        dir_status, entries = self._list_dir_cached(
            mapping.storage, target_parent, batch=batch, track_cooldown=track_cooldown
        )
        if dir_status == "not_found":
            return "not_found", None
        if dir_status == "empty":
            return "empty_dir", None

        target_folded = fold_name(stripped_leaf)
        matched_videos: list[FileItem] = []
        matched_dir: Optional[FileItem] = None
        for entry in entries:
            entry_name = entry.name or PurePosixPath(normalize_posix_path(entry.path or "")).name
            if not entry_name:
                continue
            if entry.type == "dir":
                if fold_name(entry_name) == target_folded:
                    matched_dir = entry
                continue
            if entry.type != "file":
                continue
            stem = _video_stem(entry_name, video_exts)
            if stem is not None and fold_name(stem) == target_folded:
                matched_videos.append(entry)

        if len(matched_videos) > 1:
            names = "、".join(it.name or it.path or "" for it in matched_videos[:4])
            raise PermanentBlockError(
                f"网盘目录里有 {len(matched_videos)} 个同名视频文件（{names}），无法确定删哪一个，未删除，请手动核对",
                category="cloud_ambiguous", location=target_parent,
            )
        if len(matched_videos) == 1:
            return "found", matched_videos[0]
        if matched_dir is not None:
            raise PermanentBlockError(
                f"网盘路径「{matched_dir.path}」是文件夹而不是文件，未删除，请手动核对",
                category="manual_check", location=matched_dir.path,
            )
        return "not_found", None

    def has_mapping_remaining_strm_conflict(
        self,
        mapping: CloudPathMapping,
        strm_path: str,
        remaining_strms: Sequence[IntegrationEventPart],
        *,
        server_id: Optional[str],
        video_exts: frozenset[str],
    ) -> bool:
        """纯路径换算判断留存 STRM 是否指向同一网盘文件，绝不发网盘请求。"""
        if not remaining_strms:
            return False
        target_full = self.mapped_cloud_path(mapping, strm_path)
        target_dir = fold_parts(path_parts(PurePosixPath(target_full).parent.as_posix()))
        target_leaf = PurePosixPath(target_full).name
        target_stem = _video_stem(target_leaf, video_exts)

        for rem in remaining_strms:
            if not rem.path or is_vlib_path(rem.path):
                continue
            try:
                rem_map = self.match_mapping(rem.path, server_id=server_id)
            except PermanentBlockError:
                continue
            if rem_map is None or rem_map.storage != mapping.storage:
                continue
            rem_full = self.mapped_cloud_path(rem_map, rem.path)
            rem_dir = fold_parts(path_parts(PurePosixPath(rem_full).parent.as_posix()))
            if rem_dir != target_dir:
                continue
            rem_leaf = PurePosixPath(rem_full).name
            rem_stem = _video_stem(rem_leaf, video_exts)
            if target_stem is not None and rem_stem is not None:
                if fold_name(target_leaf) == fold_name(rem_leaf):
                    return True
            else:
                if fold_name(target_stem or target_leaf) == fold_name(rem_stem or rem_leaf):
                    return True
        return False

    @staticmethod
    def check_history_remaining_conflict(
        target_dest: str,
        history_sizes: Sequence[int],
        task: CleanupTask,
        *,
        depth: int,
        video_exts: frozenset[str],
    ) -> None:
        """走整理记录时，若同条目留存 STRM 的末尾目录与主名也对得上且大小无明确差异，拒删并提示配目录对应。"""
        if not task.remaining_strms:
            return
        dest_segs = path_parts(target_dest)
        if len(dest_segs) < depth:
            return
        dest_folder = fold_parts(dest_segs[-depth:-1])
        dest_stem = fold_name(media_stem(dest_segs[-1], video_exts))
        expected_sizes = [sz for sz in (*history_sizes, task.part_size) if has_valid_size(sz)]

        for rem in task.remaining_strms:
            if not rem.path or is_vlib_path(rem.path):
                continue
            r_segs = path_parts(rem.path)
            if len(r_segs) < depth or fold_parts(r_segs[-depth:-1]) != dest_folder:
                continue
            if fold_name(media_stem(r_segs[-1], video_exts)) != dest_stem:
                continue
            if has_valid_size(rem.size) and expected_sizes and rem.size not in expected_sizes:
                continue
            raise PermanentBlockError(
                "同一条目下还留着同名 STRM，无法确认是否共用这份网盘文件，未删除，请配置网盘目录对应",
                category="cloud_ambiguous", location=target_dest, size=task.part_size,
            )

    def _query_cloud_history_candidates(
        self,
        task: CleanupTask,
        *,
        depth: int,
        video_exts: frozenset[str],
    ) -> list[_CloudHistoryCandidate]:
        """从成功整理记录里查全部匹配的网盘目标候选，排除 .strm 目标并保留完整文件名与多大小语义。"""
        part_segs = path_parts(task.part_path or "")
        if len(part_segs) < depth:
            return []
        leaf_stripped = strip_strm_suffix(part_segs[-1])
        if not leaf_stripped:
            return []
        has_explicit_ext = _video_stem(leaf_stripped, video_exts) is not None

        rows = query_transfer_history_by_text(self._list_history_fn, leaf_stripped)
        folder_tail = fold_parts(part_segs[-depth:-1])
        target_name_folded = fold_name(leaf_stripped)
        latest_by_dest: dict[tuple[str, str], Any] = {}
        for rec in rows:
            if rec.status is not True or is_local_storage(rec.dest_storage):
                continue
            dest_norm = normalize_posix_path(str(rec.dest or ""))
            if not dest_norm or dest_norm.lower().endswith(".strm"):
                continue
            rs = path_parts(dest_norm)
            if len(rs) < depth or fold_parts(rs[-depth:-1]) != folder_tail:
                continue
            if has_explicit_ext:
                if fold_name(rs[-1]) != target_name_folded:
                    continue
            else:
                rec_stem = _video_stem(rs[-1], video_exts)
                if rec_stem is None or fold_name(rec_stem) != target_name_folded:
                    continue
            storage_id = self.resolve_storage_id(rec.dest_storage)
            latest_by_dest.setdefault((storage_id, dest_norm), rec)

        candidates: list[_CloudHistoryCandidate] = []
        for (storage_id, dest_norm), rec in latest_by_dest.items():
            dest_sz = extract_fileitem_meta(rec.dest_fileitem)[0]
            src_sz = extract_fileitem_meta(rec.src_fileitem)[0]
            rec_sizes = tuple(dict.fromkeys(sz for sz in (src_sz, dest_sz) if has_valid_size(sz)))
            if has_valid_size(task.part_size) and rec_sizes and task.part_size not in rec_sizes:
                continue
            candidates.append(_CloudHistoryCandidate(
                storage=storage_id,
                dest=dest_norm,
                sizes=rec_sizes,
                image=str(rec.image or "").strip() or None,
                title=str(rec.title or "").strip() or None,
                year=parse_optional_int(rec.year),
            ))
        return candidates

    def _has_newer_transfer(self, *, storage: str, target_path: str, after_ts: float) -> bool:
        """检查同一网盘存储、同一目标路径是否存在晚于删除时刻的成功整理记录。"""
        norm_dest = normalize_posix_path(target_path)
        if not norm_dest:
            return False
        target_id = self.resolve_storage_id(storage)
        for rec in query_transfer_history(self._list_history_fn, TransferHistoryFilter(status=True, dest=norm_dest)):
            if rec.status is not True or is_local_storage(rec.dest_storage):
                continue
            if self.resolve_storage_id(rec.dest_storage) != target_id:
                continue
            if is_record_newer_than(rec.date, after_ts):
                return True
        return False

    @staticmethod
    def _bind_history_candidate(
        task: CleanupTask,
        cand: _CloudHistoryCandidate,
        *,
        on_task_bound: Callable[[CleanupTask], bool],
    ) -> bool:
        if cand.image and not task.poster:
            task.poster = cand.image
        if cand.title and not task.media_title:
            task.media_title = cand.title
        if cand.year is not None and task.year is None:
            task.year = cand.year
        task.cloud_source = "history"
        task.cloud_storage = cand.storage
        task.cloud_path = cand.dest
        task.cloud_history_sizes = list(cand.sizes)
        task.last_size = cand.sizes[0] if cand.sizes else task.part_size
        return on_task_bound(task)

    def execute_cloud_task(
        self,
        task: CleanupTask,
        *,
        depth: int,
        batch: CloudDeleteBatchState,
        on_task_bound: Callable[[CleanupTask], bool] = lambda _: True,
        should_stop: Callable[[], bool] = lambda: False,
        is_task_active: Callable[[str], bool] = lambda _: True,
    ) -> Optional[RecentCleanupActivity]:
        """
        执行单条删网盘任务。

        返回 RecentCleanupActivity 表示任务结束；返回 None 表示因停止信号或任务已被移除而提前中止；
        遇到可重试故障、永久阻断或作废条件时抛出对应异常。
        """
        strm_path = normalize_posix_path(task.part_path or "")
        if not strm_path or is_vlib_path(strm_path):
            return build_task_activity(task, now=self._clock(), kept_notes=["虚拟库或无效 STRM 路径，未删除网盘文件"])

        video_exts = _cloud_video_extensions()
        server_id = task.server_key[3:] if (task.server_key and task.server_key.startswith("id:")) else None

        mapping_ok, mapping = self.current_mapping_for_task(task)
        if not mapping_ok:
            raise TaskInvalidatedError("网盘目录对应已修改或删除，网盘文件未删除")

        target_storage: str
        target_item: Optional[FileItem] = None
        history_sizes: tuple[int, ...] = ()
        source_note: str

        if task.cloud_source == "mapping":
            assert mapping is not None
            if self.has_mapping_remaining_strm_conflict(mapping, strm_path, task.remaining_strms, server_id=server_id, video_exts=video_exts):
                return build_task_activity(task, now=self._clock(), kept_notes=["另一个版本还在用这份网盘文件"])
            target_storage = mapping.storage
            status, target_item = self._resolve_by_mapping(mapping, strm_path, video_exts=video_exts, batch=batch, track_cooldown=True)
            if status == "not_found":
                return build_task_activity(task, now=self._clock(), kept_notes=["网盘文件已不存在"])
            if status == "empty_dir":
                task.empty_dir_rounds += 1
                if task.empty_dir_rounds >= _EMPTY_DIR_MAX_ROUNDS:
                    return build_task_activity(task, now=self._clock(), kept_notes=["网盘文件已不存在"])
                on_task_bound(task.model_copy(update={
                    "retry_after": self._clock() + _EMPTY_DIR_RETRY_SECONDS,
                    "last_reason": None,
                }))
                return None
            task.empty_dir_rounds = 0
            source_note = "按目录对应清理网盘文件"
        else:
            cand_to_bind: Optional[_CloudHistoryCandidate] = None
            if not (task.cloud_storage and task.cloud_path):
                candidates = self._query_cloud_history_candidates(task, depth=depth, video_exts=video_exts)
                if not candidates:
                    return build_task_activity(
                        task, now=self._clock(),
                        kept_notes=["未找到网盘整理记录，也没有匹配的网盘目录对应，未删除网盘文件"],
                    )
                if len(candidates) == 1:
                    cand_to_bind = candidates[0]
                else:
                    if not has_valid_size(task.part_size):
                        unique_dirs = {
                            (c.storage, fold_parts(path_parts(PurePosixPath(c.dest).parent.as_posix())))
                            for c in candidates
                        }
                        if len(unique_dirs) > 1:
                            locs = "、".join(f"{c.storage}:{c.dest}" for c in candidates[:4])
                            raise PermanentBlockError(
                                f"找到 {len(candidates)} 条分属不同网盘或目录的整理记录，且 STRM 大小未知，无法确定删哪一个，未删除，请配置网盘目录对应",
                                category="cloud_ambiguous", location=locs,
                            )
                    existing: list[tuple[_CloudHistoryCandidate, FileItem]] = []
                    for cand in candidates:
                        item = self._get_strict_file(cand.storage, cand.dest, track_cooldown=True)
                        if item is not None:
                            existing.append((cand, item))
                    if not existing:
                        return build_task_activity(task, now=self._clock(), kept_notes=["网盘文件已不存在"])
                    if len(existing) > 1:
                        locs = "、".join(f"{c.storage}:{c.dest}" for c, _ in existing[:4])
                        raise PermanentBlockError(
                            f"网盘上仍有 {len(existing)} 个匹配整理记录的文件（{locs}），无法确定删哪一个，未删除，请手动核对",
                            category="cloud_ambiguous", location=locs, size=task.part_size,
                        )
                    cand_to_bind, target_item = existing[0]

            target_storage = cand_to_bind.storage if cand_to_bind is not None else (task.cloud_storage or "")
            target_dest = cand_to_bind.dest if cand_to_bind is not None else (task.cloud_path or "")
            history_sizes = cand_to_bind.sizes if cand_to_bind is not None else (
                tuple(task.cloud_history_sizes) if task.cloud_history_sizes else (
                    (task.last_size,) if has_valid_size(task.last_size) else ()
                )
            )
            self.check_history_remaining_conflict(target_dest, history_sizes, task, depth=depth, video_exts=video_exts)
            if cand_to_bind is not None and not self._bind_history_candidate(task, cand_to_bind, on_task_bound=on_task_bound):
                return None
            if target_item is None:
                target_item = self._get_strict_file(target_storage, target_dest, track_cooldown=True)
                if target_item is None:
                    return build_task_activity(task, now=self._clock(), kept_notes=["网盘文件已不存在"])
            source_note = "按整理记录清理网盘文件"

        assert target_item is not None
        norm_target = normalize_posix_path(target_item.path or "")
        actual_sz = parse_optional_int(target_item.size)
        if not _cloud_sizes_compatible(actual_sz, strm_size=task.part_size, history_sizes=history_sizes):
            raise PermanentBlockError(
                f"网盘文件「{norm_target}」大小不一致，未删除，请手动核对",
                category="manual_check", location=norm_target, size=actual_sz,
            )

        cutoff_ts = task.event_time if task.event_time is not None else task.created_at
        if self._has_newer_transfer(storage=target_storage, target_path=norm_target, after_ts=cutoff_ts):
            raise TaskInvalidatedError("已重新整理，未删除")

        if should_stop() or not is_task_active(task.task_id):
            return None
        if not self.current_mapping_for_task(task)[0]:
            raise TaskInvalidatedError("网盘目录对应已修改或删除，网盘文件未删除")

        try:
            ok = self._storage.delete_single_file(target_item)
        except PermanentBlockError:
            raise
        except Exception:  # noqa: BLE001
            self._record_storage_failure(
                target_storage,
                reason=f"删除网盘文件「{norm_target}」失败，稍后会自动重试，请检查网盘连接",
                location=norm_target,
            )

        if not ok:
            self._record_storage_failure(
                target_storage,
                reason=f"删除网盘文件「{norm_target}」未成功，稍后会自动重试，请检查网盘连接与权限",
                location=norm_target,
            )

        self._record_storage_success(target_storage)
        batch.evict_deleted(target_storage, norm_target)
        return build_task_activity(
            task,
            now=self._clock(),
            deleted_files=[
                CleanupFileRecord(
                    name=target_item.name or PurePosixPath(norm_target).name or norm_target,
                    path=norm_target,
                    storage=target_storage,
                    size=actual_sz,
                    freed_size=actual_sz or 0,
                )
            ],
            kept_notes=[source_note],
        )

    @staticmethod
    def _overlapping_libs(srv: PlexServerStatus, candidates: Sequence[str]) -> list[Any]:
        """仅返回包含反算出的 STRM 候选路径的媒体库，避免宽前缀映射扫无关库。"""
        return [
            lib for lib in srv.libraries
            if lib.type in SUPPORTED_SECTION_TYPES and any(
                (nl := normalize_posix_path(loc)) and not is_vlib_path(nl)
                and any(is_relative_to(cand, nl, strict=True) for cand in candidates)
                for loc in lib.locations
            )
        ]

    def _strm_still_backed_by_cloud(
        self,
        strm_path: str,
        *,
        server_id: Optional[str],
        deleted_storage: str,
        deleted_cloud_path: str,
        video_exts: frozenset[str],
        batch: CloudDeleteBatchState,
    ) -> bool:
        """移除前复用正向解析确认该 STRM 不属于其他映射且没有另一个仍在的网盘视频；网盘读不到时按可重试错误抛出。"""
        try:
            fwd_map = self.match_mapping(strm_path, server_id=server_id)
        except PermanentBlockError:
            return True
        if fwd_map is None or fwd_map.storage != deleted_storage:
            return True
        fwd_mapped = self.mapped_cloud_path(fwd_map, strm_path)
        del_parent = fold_parts(path_parts(PurePosixPath(deleted_cloud_path).parent.as_posix()))
        fwd_parent = fold_parts(path_parts(PurePosixPath(fwd_mapped).parent.as_posix()))
        if fwd_parent != del_parent:
            return True
        fwd_leaf = PurePosixPath(fwd_mapped).name
        if _video_stem(fwd_leaf, video_exts) is not None:
            if fold_name(fwd_leaf) != fold_name(PurePosixPath(deleted_cloud_path).name):
                return True
            return not batch.cloud_file_gone.get((deleted_storage, deleted_cloud_path), False)
        if fold_name(fwd_leaf) != fold_name(media_stem(PurePosixPath(deleted_cloud_path).name, video_exts)):
            return True
        try:
            status, _ = self._resolve_by_mapping(fwd_map, strm_path, video_exts=video_exts, batch=batch, track_cooldown=True)
        except PermanentBlockError:
            return True
        return status == "found"

    def prepare_reverse_batch(self, tasks: Sequence[CleanupTask], *, batch: CloudDeleteBatchState) -> None:
        """批次开始前汇总所有到期反向清 STRM 任务的候选路径，使每个相关库在本批只读一遍。"""
        video_exts, servers = _cloud_video_extensions(), list(self._servers_provider())
        for task in tasks:
            storage, cloud_path = (task.cloud_storage or "").strip(), normalize_posix_path(task.cloud_path or "")
            mappings = self.match_reverse_mappings(storage, cloud_path, server_key=task.server_key)
            if not mappings:
                continue
            for srv in servers:
                if not _server_matches_key(srv, task.server_key):
                    continue
                srv_maps = [m for m in mappings if not m.server_id or m.server_id == srv.server_id]
                if not srv_maps:
                    continue
                candidates = [c for m in srv_maps for c in self.reverse_strm_candidates(m, cloud_path, video_exts=video_exts)]
                folded = {fold_parts(path_parts(c)) for c in candidates}
                for lib in self._overlapping_libs(srv, candidates):
                    batch.reverse_wanted.setdefault((srv.name, lib.id), set()).update(folded)

    def execute_reverse_strm_task(
        self,
        task: CleanupTask,
        *,
        batch: CloudDeleteBatchState,
        should_stop: Callable[[], bool],
        is_task_active: Callable[[str], bool],
    ) -> tuple[bool, Optional[RecentCleanupActivity]]:
        """网盘文件在历史页删掉后，先确认网盘已不在，再按每台 Plex 独立判断唯一并移除 STRM 版本。"""
        storage, cloud_path = (task.cloud_storage or "").strip(), normalize_posix_path(task.cloud_path or "")
        mappings = self.match_reverse_mappings(storage, cloud_path, server_key=task.server_key)
        if not mappings:
            return True, None
        ckey = (storage, cloud_path)
        if ckey not in batch.cloud_file_gone:
            batch.cloud_file_gone[ckey] = self._get_strict_file(storage, cloud_path, track_cooldown=True) is None
        if not batch.cloud_file_gone[ckey]:
            return True, None
        if should_stop() or not is_task_active(task.task_id):
            return False, None

        video_exts, servers, endpoints = _cloud_video_extensions(), list(self._servers_provider()), self._endpoints_provider()
        target_entries = [
            (srv, srv_maps)
            for srv in servers
            if _server_matches_key(srv, task.server_key)
            and (srv_maps := [m for m in mappings if not m.server_id or m.server_id == srv.server_id])
        ]
        if not target_entries:
            if not servers or any(s.server_id is None for s in servers):
                raise RetryableStepError("暂时读不到 Plex 服务器信息，恢复后会自动继续", category="disk_offline")
            return True, None

        last_activity: Optional[RecentCleanupActivity] = None
        for srv, srv_maps in target_entries:
            ep = endpoints.get(srv.name)
            if ep is None or srv.libraries_synced_at is None or srv.libraries_error:
                raise RetryableStepError(f"暂时读不到 Plex「{srv.name}」的媒体库，恢复后会自动继续", category="disk_offline")
            candidates = [c for m in srv_maps for c in self.reverse_strm_candidates(m, cloud_path, video_exts=video_exts)]
            folded = {fold_parts(path_parts(c)) for c in candidates}
            matches: dict[tuple[str, str, int], tuple[Any, Any]] = {}
            for lib in self._overlapping_libs(srv, candidates):
                sec_key = (srv.name, lib.id)
                if sec_key not in batch.plex_strm_cache:
                    wanted = batch.reverse_wanted.get(sec_key, set()) | folded
                    hits: dict[tuple[str, ...], list[tuple[Any, Any]]] = {}
                    try:
                        for item in self._http_client.iter_section_media_items(ep, lib.id, lib.type, include_guids=False):
                            for part in item.parts:
                                if part.is_strm and part.media_id is not None and not is_vlib_path(part.part_file):
                                    if (fp := fold_parts(path_parts(part.part_file))) in wanted:
                                        hits.setdefault(fp, []).append((item, part))
                        batch.plex_strm_cache[sec_key] = ("ok", hits)
                    except PlexClientError as exc:
                        batch.plex_strm_cache[sec_key] = ("error", f"读取 Plex「{srv.name}」媒体库「{lib.title}」失败，稍后会自动继续（{exc}）")
                status, payload = batch.plex_strm_cache[sec_key]
                if status == "error":
                    raise RetryableStepError(str(payload), category="disk_offline")
                for fp in folded:
                    for item, part in payload.get(fp, ()):
                        if (srv.name, item.rating_key, part.media_id) not in batch.deleted_plex_medias:
                            matches[(srv.name, item.rating_key, part.media_id)] = (item, part)

            if not matches:
                continue
            by_path: dict[tuple[str, ...], list[tuple[Any, Any]]] = {}
            for item, part in matches.values():
                by_path.setdefault(fold_parts(path_parts(part.part_file)), []).append((item, part))
            if len(by_path) > 1:
                locs = "、".join(entries[0][1].part_file for entries in list(by_path.values())[:4])
                raise PermanentBlockError(
                    f"在 Plex「{srv.name}」里找到 {len(by_path)} 个匹配的 STRM 版本（{locs}），无法确定移除哪一个，未改动，请手动核对",
                    category="cloud_ambiguous", location=locs,
                )

            path_entries = next(iter(by_path.values()))
            if self._strm_still_backed_by_cloud(
                path_entries[0][1].part_file,
                server_id=srv.server_id,
                deleted_storage=storage,
                deleted_cloud_path=cloud_path,
                video_exts=video_exts,
                batch=batch,
            ):
                continue

            removed_entry: Optional[tuple[Any, Any]] = None
            for item, part in path_entries:
                if should_stop() or not is_task_active(task.task_id):
                    return False, None
                try:
                    outcome = self._http_client.delete_media_version(ep, item.rating_key, part.media_id)
                except PlexClientError as exc:
                    raise RetryableStepError(f"从 Plex「{srv.name}」移除 STRM 版本失败，稍后会自动继续（{exc}）", category="disk_offline", location=part.part_file) from exc

                manual_msgs = {
                    "forbidden": f"MoviePilot 已删掉网盘文件，但 Plex「{srv.name}」没开「允许删除媒体」，对应的 STRM 要手动删，或打开后点重试",
                    "bad_request": f"MoviePilot 已删掉网盘文件，但 STRM 目录对 Plex「{srv.name}」只读，对应的 STRM 要手动删，或调整写权限后点重试",
                }
                if (msg := manual_msgs.get(outcome)) is not None:
                    task.server_key, task.part_path = (f"id:{srv.server_id}" if srv.server_id else f"name:{srv.name}"), part.part_file
                    raise RetryableStepError(msg, category="manual_check", location=part.part_file, manual_retry_only=True)
                batch.deleted_plex_medias.add((srv.name, item.rating_key, part.media_id))
                if outcome != "not_found" and removed_entry is None:
                    removed_entry = (item, part)

            if removed_entry is None:
                continue
            item, part = removed_entry
            others = [p for p in item.parts if p.media_id != part.media_id and (srv.name, item.rating_key, p.media_id) not in batch.deleted_plex_medias]
            other_strms = sum(1 for p in others if p.is_strm)
            kept = (["本地版本"] if any(not p.is_strm for p in others) else []) + ([f"其余 {other_strms} 个 STRM 版本"] if other_strms else [])
            note = f"已从 Plex 移除 STRM 版本，保留{'与'.join(kept)}" if kept else "已从 Plex 移除 STRM 版本"
            rev_act_id: Optional[str] = None
            if item.section_type == "show":
                show_name, show_year = split_title_year(item.show_title or item.title or task.title, task.year if task.year is not None else item.year)
                label = format_season_label(item.season)
                task.media_title = f"{show_name} · {label}" if label else show_name
                task.year, task.media_type = show_year, "tv"
                if show_name and item.season is not None:
                    rev_act_id = f"win:rev:{task.server_key or srv.name}:{fold_name(show_name)}:{item.season}"
            else:
                mv_title, mv_year = split_title_year(item.title or task.title, task.year if task.year is not None else item.year)
                task.media_title, task.year, task.media_type = mv_title, mv_year, "movie"
            last_activity = build_task_activity(task, now=self._clock(), activity_id=rev_act_id, kept_notes=[note])
        return True, last_activity

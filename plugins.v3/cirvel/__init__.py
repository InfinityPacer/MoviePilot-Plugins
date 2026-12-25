"""
Cirvel MoviePilot V3 插件主入口。

复用 MoviePilot 现有 Plex 媒体服务器配置，自动探测服务器形态、推导目录映射、
提供 integration/v1 事件拉取骨架，并在整理历史删除后保护混合库中的 STRM 版本与元数据。
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from app import schemas as host_schemas
from app.schemas.system import MediaServerConf, TransferDirectoryConf
from app.schemas.types import EventType, SystemConfigKey
from app.sdk.events import Event, eventmanager
from app.sdk.logging import logger
from app.sdk.plugin import _PluginBase
from app.sdk.queries import (
    QueryPageRequest,
    QuerySort,
    QuerySortDirection,
    QuerySortField,
    TransferHistoryFilter,
    list_transfer_history,
)
from app.sdk.services import MediaServerHelper, StorageHelper

from .client import (
    CirvelHttpClient,
    PlexClientError,
    PlexFileSample,
    PlexServerEndpoint,
    normalize_host,
    normalize_posix_path,
)
from .delete_sync import (
    CachedLibraryContext,
    DeleteSyncManager,
    supports_history_deleted_dest,
)
from .event_poller import IntegrationEventPoller
from .path_mapping import (
    LocalFileSystem,
    ManualPathMapping,
    OsLocalFileSystem,
    infer_server_path_mappings,
    parse_manual_mappings,
)
from .schemas import (
    CirvelStatusData,
    HostCompatStatus,
    PathMappingStatus,
    PlexLibraryInfo,
    PlexServerStatus,
    ResolvedPathMapping,
    UnresolvedPathMapping,
)

_DATA_KEY_LIBRARY_CACHE = "library_cache"
_DATA_KEY_PENDING_CLEANUPS = "pending_cleanups"
_DATA_KEY_EVENT_CURSORS = "event_cursors"

_HISTORY_SAMPLE_PAGES = 5
_HISTORY_PAGE_SIZE = 200
_FAST_CLEANUP_INTERVAL_SECONDS = 0.5
_SLOW_CLEANUP_INTERVAL_SECONDS = 2.0
_STUCK_RECHECK_INTERVAL_SECONDS = 60.0
_UNKNOWN_RETRY_INITIAL_SECONDS = 30.0
_UNKNOWN_RETRY_MAX_SECONDS = 300.0
_HOURLY_REFRESH_SECONDS = 3600.0

_SERVER_KIND_LABELS: dict[str, str] = {
    "official_plex": "官方 Plex",
    "cirvel_legacy": "旧版 Cirvel（无 integration/v1）",
    "cirvel_integration": "Cirvel 0.1.55+（支持 integration/v1）",
    "unknown": "未知（稍后重试）",
}


class Cirvel(_PluginBase):
    """
    Cirvel 联动插件：复用 MoviePilot 现有 Plex 配置，在历史删除时保住混合库 STRM，并为后续双向同步提供基础能力。
    """

    plugin_name = "Cirvel"
    plugin_desc = "复用现有 Plex 配置，整理历史删除时保住混合库 STRM、观看进度与海报，并提供 Cirvel 服务探测与目录映射。"
    plugin_icon = "https://raw.githubusercontent.com/InfinityPacer/MoviePilot-Plugins/main/icons/Plex_A.png"
    plugin_version = "0.1.0"
    plugin_author = "InfinityPacer"
    author_url = "https://github.com/InfinityPacer"
    plugin_config_prefix = "cirvel_"
    plugin_order = 15
    auth_level = 1

    def __init__(
        self,
        *,
        http_client: Optional[CirvelHttpClient] = None,
        local_fs: Optional[LocalFileSystem] = None,
        clock: Any = time.time,
    ) -> None:
        super().__init__()
        self._clock = clock
        self._local_fs: LocalFileSystem = local_fs or OsLocalFileSystem()
        self._owns_client = http_client is None
        self._client = http_client or CirvelHttpClient()

        self._state_lock = threading.RLock()
        self._enabled = True
        self._manual_mappings_raw: Any = ""
        self._manual_mappings: list[ManualPathMapping] = []
        self._host_compat = HostCompatStatus(history_deleted_supported=False, message=None)

        self._servers: dict[str, PlexServerStatus] = {}
        self._endpoints: dict[str, PlexServerEndpoint] = {}
        self._resolved_mappings: list[ResolvedPathMapping] = []
        self._unresolved_mappings: list[UnresolvedPathMapping] = []

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._refresh_requested = False
        self._unknown_retry_delay = _UNKNOWN_RETRY_INITIAL_SECONDS
        self._next_unknown_retry_at: Optional[float] = None
        self._last_full_refresh_at: Optional[float] = None
        self._last_stuck_recheck_at: float = 0.0
        self._last_event_poll_at: float = 0.0

        self._poller = IntegrationEventPoller(
            client=self._client,
            save_cursors=lambda payload: self.save_data(_DATA_KEY_EVENT_CURSORS, payload),
            clock=self._clock,
        )
        self._delete_sync = DeleteSyncManager(
            client=self._client,
            save_pending=lambda payload: self.save_data(_DATA_KEY_PENDING_CLEANUPS, payload),
            wake_worker=self._wake_worker,
            clock=self._clock,
        )

    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        """
        加载配置与持久化状态，检查宿主事件契约并启动后台同步与收尾循环。

        首次安装无配置时默认启用，无需用户额外填写 Plex 地址与令牌即可直接生效。
        """
        self._stop_background()

        cfg = config if isinstance(config, dict) else {}
        self._enabled = True if not cfg else bool(cfg.get("enabled", True))
        self._manual_mappings_raw = cfg.get("manual_mappings", "")
        self._manual_mappings = parse_manual_mappings(self._manual_mappings_raw)

        supported = supports_history_deleted_dest()
        compat_msg = (
            None
            if supported
            else "当前 MoviePilot 版本的 HistoryDeletedEventData 缺少 dest 字段，已停用整理历史删除同步，请升级 MoviePilot。"
        )
        self._host_compat = HostCompatStatus(
            history_deleted_supported=supported,
            message=compat_msg,
        )
        if not supported:
            logger.warning(f"Cirvel: {compat_msg}")

        # 恢复持久化缓存（各库根目录、待收尾空目录、事件游标）。
        self._load_library_cache()
        self._delete_sync.load_pending(self.get_data(_DATA_KEY_PENDING_CLEANUPS))
        self._poller.load_cursors(self.get_data(_DATA_KEY_EVENT_CURSORS))
        # 本阶段尚无事件消费者，拉取默认不启动。
        self._poller.stop()

        # 先按宿主当前配置同步服务器列表与内存缓存快照（纯本地配置读取，不阻塞启动）。
        self._sync_configured_servers_metadata()
        self._publish_delete_sync_context()

        if not self._enabled:
            self._delete_sync.stop()
            return

        self._stop_event.clear()
        self._wake_event.clear()
        self._refresh_requested = True
        self._unknown_retry_delay = _UNKNOWN_RETRY_INITIAL_SECONDS
        self._next_unknown_retry_at = None
        self._delete_sync.start(active=supported)

        self._worker_thread = threading.Thread(
            target=self._background_loop,
            name=f"{self.__class__.__name__.lower()}-worker",
            daemon=True,
        )
        self._worker_thread.start()

    def get_state(self) -> bool:
        """
        返回插件是否启用。
        """
        return self._enabled

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        """
        当前不注册远程命令。
        """
        return []

    def get_api(self) -> List[Dict[str, Any]]:
        """
        暴露最简状态查询与手动刷新接口，供后续页面和诊断调用。
        """
        return [
            {
                "path": "/status",
                "endpoint": self.api_get_status,
                "methods": ["GET"],
                "auth": "bear",
                "summary": "获取 Cirvel 插件状态",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
            {
                "path": "/refresh",
                "endpoint": self.api_refresh,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "刷新 Plex 探测、媒体库根目录与目录映射",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
        ]

    def get_service(self) -> List[Dict[str, Any]]:
        """
        每小时更新一次 Plex 探测状态、各库根目录与目录映射。
        """
        if not self.get_state():
            return []
        return [
            {
                "id": f"{self.__class__.__name__}.refresh",
                "name": "Cirvel 媒体库目录与服务状态刷新",
                "trigger": "interval",
                "func": self.refresh_servers_and_libraries,
                "kwargs": {"hours": 1},
            }
        ]

    def get_form(self) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        返回最简配置表单：复用 MoviePilot 已有 Plex 配置，不让用户重复填写地址和令牌。
        """
        return [
            {
                "component": "VForm",
                "content": [
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "enabled",
                                            "label": "启用插件",
                                            "hint": "自动复用 MoviePilot 中已启用的全部 Plex 媒体服务器配置，无需重复填写地址和令牌",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12},
                                "content": [
                                    {
                                        "component": "VTextarea",
                                        "props": {
                                            "model": "manual_mappings",
                                            "label": "手动补充目录映射",
                                            "rows": 4,
                                            "placeholder": "/plex-media/hybrid/movies-local => /mp-data/media/hybrid/movies-local\nPlex名称 | /plex-media/tv => /mp-data/media/tv",
                                            "hint": "自动推导无法确定时在此补充，每行一条「Plex目录 => MoviePilot目录」。多台 Plex 同路径冲突时可在行首加「服务器名 | 」",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            }
                        ],
                    },
                ],
            }
        ], {
            "enabled": True,
            "manual_mappings": "",
        }

    def get_page(self) -> List[Dict[str, Any]]:
        """
        返回最简状态摘要页，展示宿主兼容性、Plex 探测结果、目录映射与待收尾空目录。
        """
        status = self.get_status()
        elements: List[Dict[str, Any]] = []

        if not status.host_compat.history_deleted_supported:
            elements.append(
                {
                    "component": "VAlert",
                    "props": {
                        "type": "warning",
                        "variant": "tonal",
                        "class": "mb-3",
                        "text": status.host_compat.message
                        or "当前 MoviePilot 版本不支持历史删除同步，请升级 MoviePilot。",
                    },
                }
            )

        if not status.servers:
            elements.append(
                {
                    "component": "VAlert",
                    "props": {
                        "type": "info",
                        "variant": "tonal",
                        "class": "mb-3",
                        "text": "当前未检测到启用的 Plex 媒体服务器，请先在 MoviePilot 系统设置中添加并启用 Plex。",
                    },
                }
            )
        else:
            for server in status.servers:
                label = _SERVER_KIND_LABELS.get(server.kind, server.kind)
                ver = f" {server.cirvel_version}" if server.cirvel_version else ""
                err = f"（{server.error}）" if server.error else ""
                lib_count = len(server.libraries)
                multi_count = sum(1 for lib in server.libraries if lib.is_multi_root)
                elements.append(
                    {
                        "component": "VAlert",
                        "props": {
                            "type": "info",
                            "variant": "tonal",
                            "class": "mb-3",
                            "text": f"{server.name}，{label}{ver}，媒体库 {lib_count} 个（多根目录 {multi_count} 个）{err}",
                        },
                    }
                )

        if status.path_mappings.unresolved:
            for item in status.path_mappings.unresolved:
                elements.append(
                    {
                        "component": "VAlert",
                        "props": {
                            "type": "warning",
                            "variant": "tonal",
                            "class": "mb-3",
                            "text": f"待补充目录映射：{item.server_name} {item.plex_root}，{item.detail}",
                        },
                    }
                )

        if status.delete_sync.stuck_cleanups:
            for item in status.delete_sync.stuck_cleanups:
                elements.append(
                    {
                        "component": "VAlert",
                        "props": {
                            "type": "warning",
                            "variant": "tonal",
                            "class": "mb-3",
                            "text": f"已保留未确认脱钩的空目录：{item.mp_dir}（{item.last_error or '暂未确认本地版本移除'}）",
                        },
                    }
                )

        return elements

    def stop_service(self) -> None:
        """
        释放后台工作线程、磁盘单线程与连接池，支持重复调用。
        """
        self._stop_background()
        if self._owns_client:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass

    def _stop_background(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        self._poller.stop()
        worker = self._worker_thread
        self._worker_thread = None
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=5.0)
        self._delete_sync.stop()

    def _wake_worker(self) -> None:
        self._wake_event.set()

    # ---------------- 公开接口与测试挂点 ----------------

    def get_status(self) -> CirvelStatusData:
        """
        构建当前插件脱敏运行状态快照。
        """
        with self._state_lock:
            servers = sorted(
                (item.model_copy(deep=True) for item in self._servers.values()),
                key=lambda item: item.name,
            )
            path_mappings = PathMappingStatus(
                resolved=[item.model_copy(deep=True) for item in self._resolved_mappings],
                unresolved=[item.model_copy(deep=True) for item in self._unresolved_mappings],
            )
            compat = self._host_compat.model_copy(deep=True)
            enabled = self._enabled

        return CirvelStatusData(
            plugin_version=self.plugin_version,
            enabled=enabled,
            host_compat=compat,
            servers=servers,
            path_mappings=path_mappings,
            event_polling=self._poller.get_status(),
            delete_sync=self._delete_sync.get_status(),
        )

    def api_get_status(self) -> host_schemas.Response[CirvelStatusData]:
        """
        HTTP 接口：返回当前状态快照。
        """
        return host_schemas.Response(success=True, message="", data=self.get_status())

    def api_refresh(self) -> host_schemas.Response[CirvelStatusData]:
        """
        HTTP 接口：立即执行一轮服务器探测、媒体库根目录同步与目录映射推导。
        """
        self.refresh_servers_and_libraries()
        return host_schemas.Response(success=True, message="已刷新", data=self.get_status())

    @property
    def event_poller(self) -> IntegrationEventPoller:
        """
        返回事件拉取骨架实例，供后续模块注册消费者与启停轮询。
        """
        return self._poller

    @property
    def delete_sync_manager(self) -> DeleteSyncManager:
        """
        返回历史删除同步管理器。
        """
        return self._delete_sync

    # ---------------- HistoryDeleted 异步事件入口 ----------------

    @eventmanager.register(EventType.HistoryDeleted)
    async def on_history_deleted(self, event: Event) -> None:
        """
        在主事件循环异步接收 HistoryDeleted，跳过宿主共享线程池，把磁盘补目录交给插件独立单线程。
        """
        if not self._enabled or not self._host_compat.history_deleted_supported:
            return
        plan = self._delete_sync.plan_event(event.event_data)
        if plan is None:
            return
        executor = self._delete_sync.fs_executor
        if executor is None:
            self._delete_sync.execute_plan_on_fs_thread(plan)
            return
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(executor, self._delete_sync.execute_plan_on_fs_thread, plan)

    # ---------------- Plex 配置读取、探测与目录映射 ----------------

    def _read_plex_configs(self) -> list[MediaServerConf]:
        """
        从 MoviePilot 现有媒体服务器配置读取全部已启用的 Plex 实例。
        """
        try:
            configs = MediaServerHelper().get_configs()
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 读取 MoviePilot 媒体服务器配置失败：{exc}")
            return []
        plex_configs: list[MediaServerConf] = []
        for conf in configs.values():
            if str(conf.type or "").strip().lower() == "plex" and conf.name:
                plex_configs.append(conf)
        plex_configs.sort(key=lambda item: item.name or "")
        return plex_configs

    def _read_local_storage_ids(self) -> frozenset[str]:
        ids = {"local"}
        try:
            for item in StorageHelper().get_storagies():
                if str(item.type or "").strip().lower() == "local" and item.id:
                    ids.add(str(item.id).strip())
        except Exception as exc:  # noqa: BLE001
            logger.debug(f"Cirvel 读取存储实例列表失败，沿用默认 local：{exc}")
        return frozenset(ids)

    def _read_configured_local_library_roots(self, local_storage_ids: frozenset[str]) -> list[str]:
        """
        读取 MoviePilot 目录设置中全部本地存储的媒体库路径。
        """
        try:
            raw_dirs = self.systemconfig.get(SystemConfigKey.Directories) or []
        except Exception as exc:  # noqa: BLE001
            logger.debug(f"Cirvel 读取目录配置失败：{exc}")
            return []
        roots: list[str] = []
        seen: set[str] = set()
        if not isinstance(raw_dirs, list):
            return roots
        for item in raw_dirs:
            try:
                conf = item if isinstance(item, TransferDirectoryConf) else TransferDirectoryConf(**item)
            except Exception:  # noqa: BLE001
                continue
            if not conf.library_path:
                continue
            storage = (conf.library_storage or "local").strip()
            if storage not in local_storage_ids:
                continue
            normalized = normalize_posix_path(conf.library_path)
            if normalized and normalized not in seen:
                seen.add(normalized)
                roots.append(normalized)
        return roots

    def _read_recent_local_history_dests(self, local_storage_ids: frozenset[str]) -> list[str]:
        """
        经只读查询 SDK 拉取近期成功的本地整理目标路径，用于辅助自动推导目录前缀。
        """
        dests: list[str] = []
        seen: set[str] = set()
        for page_num in range(1, _HISTORY_SAMPLE_PAGES + 1):
            try:
                page = list_transfer_history(
                    TransferHistoryFilter(status=True),
                    QueryPageRequest(
                        page=page_num,
                        count=_HISTORY_PAGE_SIZE,
                        sort=QuerySort(
                            field=QuerySortField.ID,
                            direction=QuerySortDirection.DESC,
                        ),
                    ),
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug(f"Cirvel 查询整理历史样本失败：{exc}")
                break
            for item in page.items:
                storage = (item.dest_storage or "local").strip()
                if storage not in local_storage_ids or not item.dest:
                    continue
                normalized = normalize_posix_path(item.dest)
                if normalized and normalized not in seen:
                    seen.add(normalized)
                    dests.append(normalized)
            if not page.has_next:
                break
        return dests

    def _sync_configured_servers_metadata(self) -> list[PlexServerEndpoint]:
        """
        将 MoviePilot 当前启用的 Plex 配置同步到内存服务器表，保留已有缓存字段并移除已停用项。
        """
        configs = self._read_plex_configs()
        endpoints: list[PlexServerEndpoint] = []
        active_names: set[str] = set()

        with self._state_lock:
            for conf in configs:
                name = str(conf.name)
                active_names.add(name)
                raw_cfg = conf.config if isinstance(conf.config, dict) else {}
                host = normalize_host(str(raw_cfg.get("host") or ""))
                token = str(raw_cfg.get("token") or "").strip()
                endpoint = PlexServerEndpoint(name=name, host=host, token=token)
                self._endpoints[name] = endpoint
                endpoints.append(endpoint)

                existing = self._servers.get(name)
                if existing is None:
                    self._servers[name] = PlexServerStatus(name=name, host=host)
                elif existing.host != host:
                    # 地址变更后清空旧探测与旧库缓存，等待新一轮同步。
                    self._servers[name] = PlexServerStatus(name=name, host=host)

            for stale_name in [key for key in self._servers if key not in active_names]:
                del self._servers[stale_name]
                self._endpoints.pop(stale_name, None)

        return endpoints

    def _load_library_cache(self) -> None:
        raw = self.get_data(_DATA_KEY_LIBRARY_CACHE)
        if not isinstance(raw, dict):
            return
        loaded_servers: dict[str, PlexServerStatus] = {}
        for item in raw.get("servers") or []:
            if not isinstance(item, dict):
                continue
            try:
                status = PlexServerStatus.model_validate(item)
            except Exception:  # noqa: BLE001
                continue
            loaded_servers[status.name] = status

        loaded_resolved: list[ResolvedPathMapping] = []
        for item in raw.get("resolved_mappings") or []:
            if not isinstance(item, dict):
                continue
            try:
                loaded_resolved.append(ResolvedPathMapping.model_validate(item))
            except Exception:  # noqa: BLE001
                continue

        loaded_unresolved: list[UnresolvedPathMapping] = []
        for item in raw.get("unresolved_mappings") or []:
            if not isinstance(item, dict):
                continue
            try:
                loaded_unresolved.append(UnresolvedPathMapping.model_validate(item))
            except Exception:  # noqa: BLE001
                continue

        with self._state_lock:
            self._servers = loaded_servers
            self._resolved_mappings = loaded_resolved
            self._unresolved_mappings = loaded_unresolved

    def _save_library_cache(self) -> None:
        with self._state_lock:
            payload = {
                "servers": [item.model_dump(mode="json") for item in self._servers.values()],
                "resolved_mappings": [item.model_dump(mode="json") for item in self._resolved_mappings],
                "unresolved_mappings": [item.model_dump(mode="json") for item in self._unresolved_mappings],
            }
        try:
            self.save_data(_DATA_KEY_LIBRARY_CACHE, payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存媒体库目录缓存失败：{exc}")

    def _publish_delete_sync_context(self) -> None:
        local_storage_ids = self._read_local_storage_ids()
        configured_roots = tuple(self._read_configured_local_library_roots(local_storage_ids))
        with self._state_lock:
            servers = tuple(item.model_copy(deep=True) for item in self._servers.values())
            libraries_by_server = {
                name: [lib.model_copy(deep=True) for lib in status.libraries]
                for name, status in self._servers.items()
                if status.libraries_synced_at is not None
            }
            resolved = tuple(item.model_copy(deep=True) for item in self._resolved_mappings)
            unresolved = tuple(item.model_copy(deep=True) for item in self._unresolved_mappings)

        self._delete_sync.update_context(
            CachedLibraryContext(
                servers=servers,
                libraries_by_server=libraries_by_server,
                resolved_mappings=resolved,
                unresolved_mappings=unresolved,
                configured_local_roots=configured_roots,
                local_storage_ids=local_storage_ids,
            )
        )

    def refresh_servers_and_libraries(self) -> CirvelStatusData:
        """
        探测全部 Plex 服务器形态、更新各媒体库根目录缓存并重新推导目录映射。
        """
        endpoints = self._sync_configured_servers_metadata()
        local_storage_ids = self._read_local_storage_ids()
        configured_local_roots = self._read_configured_local_library_roots(local_storage_ids)
        history_local_dests = self._read_recent_local_history_dests(local_storage_ids)
        now = self._clock()

        all_resolved: list[ResolvedPathMapping] = []
        all_unresolved: list[UnresolvedPathMapping] = []
        any_unknown_or_unsynced = False

        for endpoint in endpoints:
            probe = self._client.probe_server(endpoint)
            if probe.kind == "unknown":
                any_unknown_or_unsynced = True

            with self._state_lock:
                prev = self._servers.get(endpoint.name) or PlexServerStatus(
                    name=endpoint.name,
                    host=endpoint.host,
                )

            libraries = list(prev.libraries)
            libraries_synced_at = prev.libraries_synced_at
            libraries_error: Optional[str] = None
            samples_by_root: dict[str, list[PlexFileSample]] = {}

            if endpoint.host and endpoint.token:
                try:
                    libraries = self._client.fetch_libraries(endpoint)
                    libraries_synced_at = self._clock()
                    libraries_error = None
                except PlexClientError as exc:
                    libraries_error = str(exc)
                    any_unknown_or_unsynced = True
                    logger.warning(f"Cirvel 读取 Plex「{endpoint.name}」媒体库目录失败：{exc}")
                else:
                    for lib in libraries:
                        try:
                            lib_samples = self._client.fetch_section_samples(
                                endpoint,
                                lib.id,
                                lib.type,
                                lib.locations,
                            )
                        except PlexClientError as exc:
                            logger.debug(f"Cirvel 采样媒体库 {endpoint.name}/{lib.title} 失败：{exc}")
                            continue
                        for root, items in lib_samples.items():
                            bucket = samples_by_root.setdefault(root, [])
                            seen_files = {sample.plex_file for sample in bucket}
                            for sample in items:
                                if sample.plex_file not in seen_files:
                                    seen_files.add(sample.plex_file)
                                    bucket.append(sample)
            else:
                libraries_error = "Plex 地址或令牌未配置"
                any_unknown_or_unsynced = True

            updated_server = PlexServerStatus(
                name=endpoint.name,
                host=endpoint.host,
                kind=probe.kind,
                server_id=probe.server_id or prev.server_id,
                cirvel_version=probe.cirvel_version,
                plex_version=probe.plex_version or prev.plex_version,
                api_version=probe.api_version,
                boot_id=probe.boot_id,
                features=list(probe.features),
                last_probed_at=now,
                error=probe.error,
                libraries=libraries,
                libraries_synced_at=libraries_synced_at,
                libraries_error=libraries_error,
            )

            with self._state_lock:
                self._servers[endpoint.name] = updated_server
                manual_mappings = list(self._manual_mappings)

            if libraries:
                if libraries_error is None:
                    resolved, unresolved = infer_server_path_mappings(
                        server_name=endpoint.name,
                        libraries=libraries,
                        samples_by_root=samples_by_root,
                        configured_local_roots=configured_local_roots,
                        history_local_dests=history_local_dests,
                        manual_mappings=manual_mappings,
                        fs=self._local_fs,
                    )
                    all_resolved.extend(resolved)
                    all_unresolved.extend(unresolved)
                else:
                    # 本轮拉库失败时保留该服务器上一次已缓存的映射结果，避免瞬时抖动抹掉可用映射。
                    with self._state_lock:
                        all_resolved.extend(
                            item for item in self._resolved_mappings if item.server_name == endpoint.name
                        )
                        all_unresolved.extend(
                            item for item in self._unresolved_mappings if item.server_name == endpoint.name
                        )

        with self._state_lock:
            self._resolved_mappings = all_resolved
            self._unresolved_mappings = all_unresolved
            self._last_full_refresh_at = now
            if any_unknown_or_unsynced:
                self._next_unknown_retry_at = now + self._unknown_retry_delay
                self._unknown_retry_delay = min(
                    self._unknown_retry_delay * 2.0,
                    _UNKNOWN_RETRY_MAX_SECONDS,
                )
            else:
                self._unknown_retry_delay = _UNKNOWN_RETRY_INITIAL_SECONDS
                self._next_unknown_retry_at = None

        self._save_library_cache()
        self._publish_delete_sync_context()
        self._last_stuck_recheck_at = 0.0
        self._wake_worker()
        return self.get_status()

    # ---------------- 后台协调循环 ----------------

    def _poll_integration_events_once(self) -> None:
        if not self._poller.enabled:
            return
        with self._state_lock:
            targets = [
                (self._endpoints[name], server.server_id)
                for name, server in self._servers.items()
                if server.kind == "cirvel_integration" and name in self._endpoints
            ]
        for endpoint, server_id in targets:
            if self._stop_event.is_set():
                return
            self._poller.poll_server(endpoint, server_id=server_id)

    def _background_loop(self) -> None:
        """
        统一后台循环：启动与定期刷新 Plex 状态、驱动待收尾空目录轮询，以及按需驱动 10 秒事件拉取骨架。
        """
        while not self._stop_event.is_set():
            now = self._clock()
            need_refresh = self._refresh_requested
            if self._next_unknown_retry_at is not None and now >= self._next_unknown_retry_at:
                need_refresh = True
            if (
                self._last_full_refresh_at is not None
                and (now - self._last_full_refresh_at) >= _HOURLY_REFRESH_SECONDS
            ):
                need_refresh = True

            if need_refresh:
                self._refresh_requested = False
                try:
                    self.refresh_servers_and_libraries()
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 后台刷新 Plex 状态失败：{exc}")

            if self._stop_event.is_set():
                break

            # 推进待收尾空目录清理；stuck 条目每 60 秒复查一次以便服务恢复后自动收尾。
            include_stuck = (self._clock() - self._last_stuck_recheck_at) >= _STUCK_RECHECK_INTERVAL_SECONDS
            if self._delete_sync.has_pending():
                with self._state_lock:
                    endpoints = dict(self._endpoints)
                try:
                    self._delete_sync.process_pending_once(endpoints, include_stuck=include_stuck)
                    if include_stuck:
                        self._last_stuck_recheck_at = self._clock()
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 后台收尾空目录出错：{exc}")

            if self._stop_event.is_set():
                break

            # 事件拉取骨架默认关闭；开启后每 10 秒拉取一次。
            if self._poller.enabled:
                if (self._clock() - self._last_event_poll_at) >= self._poller.interval_seconds:
                    self._last_event_poll_at = self._clock()
                    try:
                        self._poll_integration_events_once()
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(f"Cirvel 拉取事件出错：{exc}")

            # 计算下次唤醒等待时长。
            wait_seconds = 30.0
            if self._delete_sync.has_active_pending():
                wait_seconds = min(wait_seconds, _FAST_CLEANUP_INTERVAL_SECONDS)
            elif self._delete_sync.has_pending():
                wait_seconds = min(wait_seconds, _SLOW_CLEANUP_INTERVAL_SECONDS)
            if self._poller.enabled:
                remaining_poll = max(
                    0.5,
                    self._poller.interval_seconds - (self._clock() - self._last_event_poll_at),
                )
                wait_seconds = min(wait_seconds, remaining_poll)
            if self._next_unknown_retry_at is not None:
                remaining_retry = max(0.5, self._next_unknown_retry_at - self._clock())
                wait_seconds = min(wait_seconds, remaining_retry)

            self._wake_event.wait(timeout=wait_seconds)
            self._wake_event.clear()

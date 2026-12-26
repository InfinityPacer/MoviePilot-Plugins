"""
Cirvel MoviePilot V3 插件主入口。

配合 Cirvel 使用，复用 MoviePilot 中已启用的全部 Plex 配置，
在整理历史删除后保护混合库中的 STRM 版本、观看进度、手选海报与自定义信息并触发局部扫描，
并在用户启用「联动清理」后同步清理整理记录、本地源文件与主辅种。
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Dict, List, Literal, Optional, Tuple

from app import schemas as host_schemas
from app.schemas.system import MediaServerConf, TransferDirectoryConf
from app.schemas.types import EventType, SystemConfigKey
from app.sdk.events import Event, eventmanager
from app.sdk.logging import logger
from app.sdk.plugin import _PluginBase
from app.sdk.services import DownloaderHelper, MediaServerHelper

from .client import (
    SUPPORTED_SECTION_TYPES,
    CirvelHttpClient,
    PlexClientError,
    PlexServerEndpoint,
    normalize_host,
    normalize_posix_path,
)
from .delete_sync import CachedLibraryContext, DeleteSyncManager, supports_history_deleted_dest
from .downloader_bridge import DownloaderBridge
from .event_poller import IntegrationEventPoller
from .linked_cleanup import DEFAULT_PROTECTED_TAGS, LinkedCleanupManager, format_size, parse_protected_tags
from .schemas import CirvelStatusData, CleanupTaskActionRequest, HostCompatStatus, IntegrationEvent, PlexServerStatus

_DATA_KEY_LIBRARY_CACHE = "library_cache"
_DATA_KEY_PENDING_CLEANUPS = "pending_cleanups"
_DATA_KEY_EVENT_CURSORS = "event_cursors"
_DATA_KEY_LINKED_CLEANUP_ACTIVE = "linked_cleanup_active"
_DATA_KEY_CLEANUP_TASKS = "cleanup_tasks"
_DATA_KEY_PROCESSED_EVENT_IDS = "processed_event_ids"
_DATA_KEY_DOWNLOAD_DELETED = "download_deleted_snapshots"
_DATA_KEY_CLEANUP_LOG = "cleanup_state_log"

_LOCATE_DEBOUNCE_SECONDS = 2.0
_CONFIG_CHECK_SECONDS = 60.0
_PENDING_LIB_REFRESH_COOLDOWN_SECONDS = 15.0
_PAGE_MAX_ITEMS = 10

_SERVER_KIND_LABELS: dict[str, str] = {
    "cirvel_legacy": "旧版 Cirvel",
    "cirvel_integration": "Cirvel",
    "not_cirvel": "非 Cirvel 服务",
    "unknown": "暂时无法识别",
}


class Cirvel(_PluginBase):
    """Cirvel 联动插件：配合 Cirvel 使用，复用现有 Plex 配置，无需填写任何目录。"""

    plugin_name = "Cirvel"
    plugin_desc = "配合 Cirvel 使用，复用现有 Plex 配置，整理历史删除时保住混合库 STRM 并触发局部扫描，支持可选联动清理记录、源文件与主辅种。"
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
        downloader_bridge: Optional[DownloaderBridge] = None,
        clock: Any = time.time,
    ) -> None:
        super().__init__()
        self._clock = clock
        self._client = http_client or CirvelHttpClient()

        self._state_lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._enabled = True
        self._linked_cleanup_enabled = False
        self._protected_tags: list[str] = list(DEFAULT_PROTECTED_TAGS)
        self._host_compat = HostCompatStatus(history_deleted_supported=False, message=None)
        self._servers: dict[str, PlexServerStatus] = {}
        self._endpoints: dict[str, PlexServerEndpoint] = {}
        self._configured_roots: tuple[str, ...] = ()
        self._download_roots: tuple[str, ...] = ()
        self._directory_media_types: tuple[tuple[str, Literal["movie", "show"]], ...] = ()
        self._config_read_error = False
        self._last_config_sig: Optional[tuple[Any, ...]] = None

        self._worker_stop: Optional[threading.Event] = None
        self._worker_wake: Optional[threading.Event] = None
        self._worker_thread: Optional[threading.Thread] = None

        self._poller = IntegrationEventPoller(
            client=self._client,
            save_cursors=lambda payload: self.save_data(_DATA_KEY_EVENT_CURSORS, payload),
        )
        self._delete_sync = DeleteSyncManager(
            client=self._client,
            save_pending=lambda payload: self.save_data(_DATA_KEY_PENDING_CLEANUPS, payload),
            wake_worker=self._wake_worker,
            clock=self._clock,
        )
        self._linked_cleanup = LinkedCleanupManager(
            downloader_bridge=downloader_bridge,
            servers_provider=self._get_servers_snapshot,
            roots_provider=self._get_cleanup_roots,
            exclude_words_provider=self._get_transfer_exclude_words,
            save_tasks=lambda payload: self.save_data(_DATA_KEY_CLEANUP_TASKS, payload),
            save_processed_events=lambda payload: self.save_data(_DATA_KEY_PROCESSED_EVENT_IDS, payload),
            save_download_deleted=lambda payload: self.save_data(_DATA_KEY_DOWNLOAD_DELETED, payload),
            save_state_log=lambda payload: self.save_data(_DATA_KEY_CLEANUP_LOG, payload),
            wake_worker=self._wake_worker,
            clock=self._clock,
        )
        self._poller.register_consumer(self._accept_cirvel_events)

    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        self._stop_background()
        if self.is_clone:
            self._enabled = False
            self._linked_cleanup_enabled = False
            self._linked_cleanup.configure(enabled=False, protected_tags=DEFAULT_PROTECTED_TAGS)
            logger.warning("Cirvel 插件不支持分身，已停止当前分身实例，请在主插件中使用")
            return

        cfg = config if isinstance(config, dict) else {}
        self._enabled = True if not cfg else bool(cfg.get("enabled", True))
        self._linked_cleanup_enabled = bool(cfg.get("linked_cleanup_enabled", False))
        raw_tags = cfg["protected_tags"] if "protected_tags" in cfg else None
        self._protected_tags = parse_protected_tags(raw_tags)

        supported = supports_history_deleted_dest()
        compat_msg = (
            None
            if supported
            else "当前 MoviePilot 版本较旧，暂不支持整理历史删除后的 STRM 保护，请升级 MoviePilot 到最新版本。"
        )
        self._host_compat = HostCompatStatus(history_deleted_supported=supported, message=compat_msg)
        if not supported:
            logger.warning(f"Cirvel: {compat_msg}")

        self._load_library_cache()
        self._delete_sync.load_pending(self.get_data(_DATA_KEY_PENDING_CLEANUPS))
        self._poller.load_cursors(self.get_data(_DATA_KEY_EVENT_CURSORS))
        self._linked_cleanup.load_persisted(
            raw_tasks=self.get_data(_DATA_KEY_CLEANUP_TASKS),
            raw_processed_events=self.get_data(_DATA_KEY_PROCESSED_EVENT_IDS),
            raw_download_deleted=self.get_data(_DATA_KEY_DOWNLOAD_DELETED),
            raw_state_log=self.get_data(_DATA_KEY_CLEANUP_LOG),
        )

        was_linked_active = bool(self.get_data(_DATA_KEY_LINKED_CLEANUP_ACTIVE))
        linked_active = self._enabled and self._linked_cleanup_enabled
        self._linked_cleanup.configure(enabled=linked_active, protected_tags=self._protected_tags)
        if linked_active:
            if not was_linked_active:
                self.save_data(_DATA_KEY_LINKED_CLEANUP_ACTIVE, True)
            self._poller.start()
        elif not self._linked_cleanup_enabled and was_linked_active:
            # 用户主动关闭「联动清理」，清空已存游标，下次重新开启时从最新位置开始。
            self._poller.disable()
            self.save_data(_DATA_KEY_LINKED_CLEANUP_ACTIVE, False)
        else:
            self._poller.stop()

        self._sync_configured_servers()
        self._publish_context()

        if not self._enabled:
            self._delete_sync.stop()
            if leftovers := self._delete_sync.pending_dirs():
                logger.warning(f"Cirvel 插件已停用，磁盘上仍有 {len(leftovers)} 个待清理空文件夹：{leftovers}")
            return

        stop_event, wake_event = threading.Event(), threading.Event()
        with self._state_lock:
            self._worker_stop, self._worker_wake = stop_event, wake_event

        self._delete_sync.start(active=supported)
        worker = threading.Thread(
            target=self._background_loop,
            args=(stop_event, wake_event),
            name=f"{self.__class__.__name__.lower()}-worker",
            daemon=True,
        )
        self._worker_thread = worker
        worker.start()

    def get_state(self) -> bool:
        return not self.is_clone and self._enabled

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        return []

    def get_api(self) -> List[Dict[str, Any]]:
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
                "summary": "立即刷新服务器识别与媒体库目录信息",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
            {
                "path": "/tasks/retry",
                "endpoint": self.api_retry_task,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "立即重试指定联动清理任务",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
            {
                "path": "/tasks/ignore",
                "endpoint": self.api_ignore_task,
                "methods": ["POST"],
                "auth": "bear",
                "summary": "忽略指定联动清理任务或待处理事项",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
        ]

    def get_service(self) -> List[Dict[str, Any]]:
        if not self.get_state():
            return []
        return [
            {
                "id": f"{self.__class__.__name__}.refresh",
                "name": "Cirvel 媒体库信息刷新",
                "trigger": "interval",
                "func": self.refresh_servers_and_libraries,
                "kwargs": {"hours": 1},
            }
        ]

    def get_form(self) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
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
                                            "hint": "自动读取 MoviePilot 中已启用的全部 Plex，无需填写地址、令牌或目录",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "linked_cleanup_enabled",
                                            "label": "联动清理",
                                            "hint": "在 Plex 删除本地版本或唯一 STRM 后清理整理记录、源文件与主辅种，在历史页删源文件时同步收尾相关辅种",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                        ],
                    },
                    {
                        "component": "VRow",
                        "content": [
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 6},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "protected_tags",
                                            "label": "保护标签",
                                            "placeholder": "H&R",
                                            "hint": "带有这些标签的种子及其文件不会被联动清理删除，多个标签用逗号分隔",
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
            "linked_cleanup_enabled": False,
            "protected_tags": "H&R",
        }

    def get_page(self) -> List[Dict[str, Any]]:
        alerts: List[Dict[str, Any]] = []

        def add(kind: str, text: str) -> None:
            alerts.append({"component": "VAlert", "props": {"type": kind, "variant": "tonal", "class": "mb-3", "text": text}})

        if self.is_clone:
            add("warning", "本插件不支持分身，请删除此分身并在主插件中使用。")
            return alerts

        status = self.get_status()
        if not status.host_compat.history_deleted_supported:
            add("warning", status.host_compat.message or "当前 MoviePilot 版本较旧，请升级 MoviePilot。")

        if not status.enabled:
            leftovers = [i.mp_dir for i in status.delete_sync.pending_cleanups]
            if leftovers:
                add("warning", f"插件已停用，磁盘上还有 {len(leftovers)} 个临时保留的空文件夹：{'、'.join(leftovers)}。重新启用插件后会自动清理。")
            else:
                add("info", "插件当前已停用，需要时可在配置页重新开启。")
            return alerts

        if not status.servers:
            if self._config_read_error:
                add("warning", "暂时未能读取 MoviePilot 的媒体服务器配置，稍后会自动重试，期间删除本地文件会先保留空文件夹以保护 STRM。")
            else:
                add("info", "尚未检测到启用的 Plex 服务器。请先在 MoviePilot 的「媒体服务器」设置里添加并启用 Plex，插件会自动识别。")
        else:
            for srv in status.servers:
                if srv.kind == "not_cirvel":
                    add("warning", f"{srv.name}：当前连接的不是 Cirvel，本插件需要配合 Cirvel 使用。")
                    continue
                label = _SERVER_KIND_LABELS.get(srv.kind, "暂时无法识别")
                ver = f" {srv.cirvel_version}" if srv.cirvel_version else ""
                multi = sum(1 for lib in srv.libraries if lib.is_multi_root and lib.type in SUPPORTED_SECTION_TYPES)
                lib_text = (
                    f"共 {len(srv.libraries)} 个媒体库，其中 {multi} 个包含多个目录"
                    if srv.libraries_synced_at is not None and not srv.libraries_error
                    else "媒体库列表暂未获取成功"
                )
                add("info", f"{srv.name}：{label}{ver}，{lib_text}。")
                if srv.error:
                    add("warning", f"服务器「{srv.name}」识别未完成：{srv.error}。请确认服务正常运行且配置无误，插件会自动重试。")
                if srv.libraries_error:
                    add("warning", f"读取服务器「{srv.name}」的媒体库失败：{srv.libraries_error}。恢复连接前删除本地文件时会保留空文件夹以防误删 STRM。")

        if pending := status.delete_sync.pending_cleanups:
            first_err = next((i.last_error for i in pending if i.last_error), None)
            if first_err:
                add("warning", f"有 {len(pending)} 个临时空文件夹正在等待确认：{first_err}。恢复后会自动清理。")
            else:
                add("info", f"有 {len(pending)} 个临时空文件夹正在等待 Plex 扫描确认，扫描结束后会自动清理。")

        if status.event_polling.enabled:
            for name, err in status.event_polling.pending_errors.items():
                add("warning", f"暂时无法获取「{name}」的最新事件位置：{err}。稍后会自动重试。")
            for cur in status.event_polling.cursors:
                if cur.notice:
                    add("info", f"{cur.server_name}：{cur.notice}。")
                if cur.last_error:
                    add("warning", f"读取「{cur.server_name}」的事件失败：{cur.last_error}。稍后会自动重试。")

        # 联动清理状态：只展示「需要处理的事」与「最近做了什么」两类内容
        lc = status.linked_cleanup
        for att in lc.attention_items[:_PAGE_MAX_ITEMS]:
            extra: list[str] = []
            if att.location:
                extra.append(f"位置 {att.location}")
            if att.size is not None:
                extra.append(f"大小 {format_size(att.size)}")
            detail = f"（{'，'.join(extra)}）" if extra else ""
            add("warning", f"需要处理：{att.title}{detail}，{att.reason}。")
        if len(lc.attention_items) > _PAGE_MAX_ITEMS:
            add("warning", f"还有 {len(lc.attention_items) - _PAGE_MAX_ITEMS} 条需要处理的事项未在此页显示，可在状态接口查看全部。")
        for act in lc.recent_activities[:_PAGE_MAX_ITEMS]:
            add("success", f"最近清理：{act.title}，{act.summary}。")
        if len(lc.recent_activities) > _PAGE_MAX_ITEMS:
            add("info", f"还有 {len(lc.recent_activities) - _PAGE_MAX_ITEMS} 条较早的清理记录未在此页显示。")
        return alerts

    def stop_service(self) -> None:
        self._stop_background()

    def _stop_background(self) -> None:
        with self._state_lock:
            stop_ev, wake_ev, worker = self._worker_stop, self._worker_wake, self._worker_thread
            self._worker_stop = self._worker_wake = self._worker_thread = None
        if stop_ev is not None:
            stop_ev.set()
        if wake_ev is not None:
            wake_ev.set()
        self._poller.stop()
        self._delete_sync.stop()
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=5.0)

    def _wake_worker(self) -> None:
        with self._state_lock:
            wake_ev = self._worker_wake
        if wake_ev is not None:
            wake_ev.set()

    def _get_servers_snapshot(self) -> tuple[PlexServerStatus, ...]:
        with self._state_lock:
            return tuple(s.model_copy(deep=True) for s in self._servers.values())

    def _get_cleanup_roots(self) -> tuple[str, ...]:
        with self._state_lock:
            combined = list(dict.fromkeys((*self._configured_roots, *self._download_roots)))
        try:
            for conf in DownloaderHelper().get_configs().values():
                for mapping in (conf.path_mapping or ()):
                    if isinstance(mapping, (list, tuple)) and mapping and isinstance(mapping[0], str):
                        raw = mapping[0].strip()
                        if raw.startswith("/") and (norm := normalize_posix_path(raw)) and norm not in combined:
                            combined.append(norm)
        except Exception:  # noqa: BLE001
            pass
        return tuple(combined)

    def _get_transfer_exclude_words(self) -> list[str]:
        try:
            raw = self.systemconfig.get(SystemConfigKey.TransferExcludeWords)
        except Exception:  # noqa: BLE001
            return []
        if isinstance(raw, list):
            return [str(w).strip() for w in raw if str(w or "").strip()]
        return []

    def _accept_cirvel_events(self, server_key: str, events: list[IntegrationEvent]) -> None:
        self._linked_cleanup.accept_events(server_key, events)

    def get_status(self) -> CirvelStatusData:
        with self._state_lock:
            servers = sorted((s.model_copy(deep=True) for s in self._servers.values()), key=lambda s: s.name)
            compat, enabled = self._host_compat.model_copy(deep=True), self._enabled
        return CirvelStatusData(
            plugin_version=self.plugin_version,
            enabled=enabled,
            host_compat=compat,
            servers=servers,
            event_polling=self._poller.get_status(),
            delete_sync=self._delete_sync.get_status(),
            linked_cleanup=self._linked_cleanup.get_status(),
        )

    def api_get_status(self) -> host_schemas.Response[CirvelStatusData]:
        return host_schemas.Response(success=True, message="", data=self.get_status())

    def api_refresh(self) -> host_schemas.Response[CirvelStatusData]:
        if not self.is_clone:
            self.refresh_servers_and_libraries()
        return host_schemas.Response(success=True, message="已刷新", data=self.get_status())

    def api_retry_task(self, request: CleanupTaskActionRequest) -> host_schemas.Response[CirvelStatusData]:
        if self.is_clone or not self._enabled or not self._linked_cleanup.enabled:
            return host_schemas.Response(success=False, message="联动清理未启用，无法重试", data=self.get_status())
        ok = self._linked_cleanup.retry_task_now(request.task_id)
        return host_schemas.Response(
            success=ok,
            message="已安排立即重试" if ok else "未找到对应的待处理任务",
            data=self.get_status(),
        )

    def api_ignore_task(self, request: CleanupTaskActionRequest) -> host_schemas.Response[CirvelStatusData]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作", data=self.get_status())
        ok = self._linked_cleanup.ignore_task(request.task_id)
        return host_schemas.Response(
            success=ok,
            message="已忽略该项" if ok else "未找到对应的待处理项",
            data=self.get_status(),
        )

    @eventmanager.register(EventType.DownloadDeleted)
    async def on_download_deleted(self, event: Event) -> None:
        if self.is_clone or not self._enabled or not self._linked_cleanup.enabled:
            return
        self._linked_cleanup.record_download_deleted(event.event_data)

    @eventmanager.register(EventType.HistoryDeleted)
    async def on_history_deleted(self, event: Event) -> None:
        if self.is_clone or not self._enabled:
            return
        executor = self._delete_sync.fs_executor
        if self._host_compat.history_deleted_supported:
            plan = self._delete_sync.plan_event(event.event_data)
            if plan is not None and executor is not None:
                try:
                    await asyncio.get_running_loop().run_in_executor(
                        executor, self._delete_sync.execute_plan_on_fs_thread, plan
                    )
                except RuntimeError:
                    return
        if self._linked_cleanup.enabled:
            try:
                if executor is not None:
                    await asyncio.get_running_loop().run_in_executor(
                        executor, self._linked_cleanup.enqueue_history_deleted, event.event_data
                    )
                else:
                    await asyncio.to_thread(self._linked_cleanup.enqueue_history_deleted, event.event_data)
            except RuntimeError:
                return

    def _snapshot_host_config(
        self,
    ) -> tuple[bool, list[PlexServerEndpoint], tuple[str, ...], tuple[str, ...], tuple[tuple[str, Literal["movie", "show"]], ...], tuple[Any, ...]]:
        ok = True
        try:
            raw_ms = MediaServerHelper().get_configs()
            plex_confs = sorted(
                (c for c in raw_ms.values() if isinstance(c, MediaServerConf) and str(c.type or "").strip().lower() == "plex" and c.name),
                key=lambda c: c.name or "",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 读取媒体服务器配置失败：{exc}")
            plex_confs, ok = [], False

        roots: list[str] = []
        dl_roots: list[str] = []
        dir_types: list[tuple[str, Literal["movie", "show"]]] = []
        try:
            raw_dirs = self.systemconfig.get(SystemConfigKey.Directories) or []
            for item in raw_dirs if isinstance(raw_dirs, list) else ():
                try:
                    conf = item if isinstance(item, TransferDirectoryConf) else TransferDirectoryConf(**item)
                except Exception:  # noqa: BLE001
                    continue
                if conf.library_path and (conf.library_storage or "local").strip() == "local":
                    norm = normalize_posix_path(conf.library_path)
                    if norm:
                        if norm not in roots:
                            roots.append(norm)
                        mt = str(conf.media_type or "").strip().lower()
                        if mt in {"电影", "movie"} and (norm, "movie") not in dir_types:
                            dir_types.append((norm, "movie"))
                        elif mt in {"电视剧", "show", "tv"} and (norm, "show") not in dir_types:
                            dir_types.append((norm, "show"))
                if conf.download_path and (conf.storage or "local").strip() == "local":
                    dnorm = normalize_posix_path(conf.download_path)
                    if dnorm and dnorm not in dl_roots:
                        dl_roots.append(dnorm)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 读取目录配置失败：{exc}")
            ok = False

        endpoints = [
            PlexServerEndpoint(
                str(c.name),
                normalize_host(str((c.config or {}).get("host") or "")) if isinstance(c.config, dict) else "",
                str((c.config or {}).get("token") or "").strip() if isinstance(c.config, dict) else "",
            )
            for c in plex_confs
        ]
        t_roots, t_dl_roots, t_dir_types = tuple(roots), tuple(dl_roots), tuple(dir_types)
        sig = (ok, tuple((ep.name, ep.host, ep.token) for ep in endpoints), t_roots, t_dl_roots, t_dir_types)
        return ok, endpoints, t_roots, t_dl_roots, t_dir_types, sig

    def _sync_configured_servers(self) -> tuple[bool, list[PlexServerEndpoint]]:
        ok, endpoints, roots, dl_roots, dir_types, sig = self._snapshot_host_config()
        with self._state_lock:
            self._config_read_error, self._last_config_sig = not ok, sig
            if not ok:
                return False, list(self._endpoints.values())
            self._configured_roots = roots
            self._download_roots = dl_roots
            self._directory_media_types = dir_types
            active = {ep.name for ep in endpoints}
            for ep in endpoints:
                self._endpoints[ep.name] = ep
                if ep.name not in self._servers or self._servers[ep.name].host != ep.host:
                    self._servers[ep.name] = PlexServerStatus(name=ep.name, host=ep.host)
            for stale in [k for k in self._servers if k not in active]:
                del self._servers[stale]
                self._endpoints.pop(stale, None)
        self._poller.prune_servers(active)
        return True, endpoints

    def _load_library_cache(self) -> None:
        raw = self.get_data(_DATA_KEY_LIBRARY_CACHE)
        if not isinstance(raw, dict):
            return
        loaded: dict[str, PlexServerStatus] = {}
        for item in raw.get("servers") or []:
            if isinstance(item, dict):
                try:
                    s = PlexServerStatus.model_validate(item)
                    loaded[s.name] = s.model_copy(update={"host": normalize_host(s.host)})
                except Exception:  # noqa: BLE001
                    continue
        with self._state_lock:
            self._servers = loaded

    def _save_library_cache(self) -> None:
        with self._state_lock:
            payload = {"servers": [s.model_dump(mode="json") for s in self._servers.values()]}
        try:
            self.save_data(_DATA_KEY_LIBRARY_CACHE, payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存媒体库缓存失败：{exc}")

    def _publish_context(self) -> None:
        with self._state_lock:
            servers = tuple(s.model_copy(deep=True) for s in self._servers.values())
            roots = self._configured_roots
            dir_types = self._directory_media_types
            cfg_err = self._config_read_error
        self._delete_sync.update_context(CachedLibraryContext(servers, roots, cfg_err, dir_types))

    def refresh_servers_and_libraries(self, *, should_stop: Any = lambda: False) -> CirvelStatusData:
        """串行刷新全部已启用 Plex 的识别与多目录概况；读完配置立即先发布快照消除空档。"""
        with self._refresh_lock:
            if should_stop():
                return self.get_status()
            ok, endpoints = self._sync_configured_servers()
            # 读完配置立刻先发布一次，让新加的 Plex（未同步态）或配置读错立即生效保护。
            self._publish_context()
            if ok:
                for ep in endpoints:
                    if should_stop():
                        return self.get_status()
                    probe = self._client.probe_server(ep)
                    if should_stop():
                        return self.get_status()
                    with self._state_lock:
                        prev = self._servers.get(ep.name) or PlexServerStatus(name=ep.name, host=ep.host)
                    libraries, synced_at, lib_err = list(prev.libraries), prev.libraries_synced_at, None
                    if ep.host and ep.token:
                        try:
                            libraries = self._client.fetch_libraries(ep)
                            synced_at = self._clock()
                        except PlexClientError as exc:
                            lib_err = str(exc)
                            logger.warning(f"Cirvel 读取 Plex「{ep.name}」媒体库列表失败：{exc}")
                    else:
                        lib_err = "Plex 地址或令牌未填写完整"

                    if should_stop():
                        return self.get_status()
                    updated = PlexServerStatus(
                        name=ep.name,
                        host=ep.host,
                        kind=probe.kind,
                        server_id=probe.server_id or prev.server_id,
                        cirvel_version=probe.cirvel_version,
                        error=probe.error,
                        libraries=libraries,
                        libraries_synced_at=synced_at,
                        libraries_error=lib_err,
                    )
                    with self._state_lock:
                        self._servers[ep.name] = updated
                if should_stop():
                    return self.get_status()
                self._save_library_cache()
            if should_stop():
                return self.get_status()
            self._publish_context()
            if threading.current_thread() is not self._worker_thread:
                self._wake_worker()
            return self.get_status()

    def _all_servers_readable(self) -> bool:
        with self._state_lock:
            return not self._config_read_error and all(
                s.libraries_synced_at is not None and s.libraries_error is None for s in self._servers.values()
            )

    def _advance_delete_sync_step(self, stop_event: threading.Event) -> None:
        """在联动清理各任务间隙让出执行权，优先推进空文件夹确认与清理。"""
        if stop_event.is_set() or not self._delete_sync.has_pending():
            return
        self._delete_sync.flush_pending()
        if self._delete_sync.unlocated_debounce_remaining(_LOCATE_DEBOUNCE_SECONDS) > 0.0:
            return
        with self._state_lock:
            endpoints = dict(self._endpoints)
        try:
            self._delete_sync.process_pending_once(endpoints, should_stop=stop_event.is_set)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 后台确认空文件夹状态失败：{exc}")

    def _background_loop(self, stop_event: threading.Event, wake_event: threading.Event) -> None:
        did_startup = False
        last_cfg_at = self._clock()
        last_lib_retry_at = 0.0
        last_poll_at = 0.0

        while not stop_event.is_set():
            wake_event.clear()
            if not did_startup:
                did_startup = True
                try:
                    self.refresh_servers_and_libraries(should_stop=stop_event.is_set)
                    last_cfg_at = last_lib_retry_at = self._clock()
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 启动刷新 Plex 信息失败：{exc}")
            elif (self._clock() - last_cfg_at) >= _CONFIG_CHECK_SECONDS:
                last_cfg_at = self._clock()
                try:
                    *_, sig = self._snapshot_host_config()
                    with self._state_lock:
                        changed = sig != self._last_config_sig
                    if changed:
                        self.refresh_servers_and_libraries(should_stop=stop_event.is_set)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 检查宿主配置变化失败：{exc}")
            if stop_event.is_set():
                break

            summary = None
            debounce_wait = 0.0
            if self._delete_sync.has_pending():
                self._delete_sync.flush_pending()
                debounce_wait = self._delete_sync.unlocated_debounce_remaining(_LOCATE_DEBOUNCE_SECONDS)
                if debounce_wait <= 0.0:
                    with self._state_lock:
                        endpoints = dict(self._endpoints)
                    try:
                        summary = self._delete_sync.process_pending_once(
                            endpoints, should_stop=stop_event.is_set
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(f"Cirvel 后台确认空文件夹状态失败：{exc}")
                    retry_cooldown = max(
                        _PENDING_LIB_REFRESH_COOLDOWN_SECONDS,
                        summary.next_poll_seconds if summary and summary.next_poll_seconds is not None else 0.0,
                    )
                    if (
                        summary is not None
                        and summary.needs_library_refresh
                        and not stop_event.is_set()
                        and (self._clock() - last_lib_retry_at) >= retry_cooldown
                    ):
                        was_readable = self._all_servers_readable()
                        last_lib_retry_at = self._clock()
                        try:
                            self.refresh_servers_and_libraries(should_stop=stop_event.is_set)
                        except Exception as exc:  # noqa: BLE001
                            logger.warning(f"Cirvel 补刷 Plex 媒体库列表失败：{exc}")
                        if not was_readable and self._all_servers_readable() and not stop_event.is_set():
                            continue
            if stop_event.is_set():
                break

            if self._linked_cleanup.enabled and self._linked_cleanup.has_pending_work():
                try:
                    self._linked_cleanup.process_pending(
                        should_stop=stop_event.is_set,
                        after_task=lambda: self._advance_delete_sync_step(stop_event),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 执行联动清理待办出错：{exc}")
            if stop_event.is_set():
                break

            if self._poller.enabled and (self._clock() - last_poll_at) >= self._poller.interval_seconds:
                last_poll_at = self._clock()
                with self._state_lock:
                    targets = [
                        (self._endpoints[n], s.server_id)
                        for n, s in self._servers.items()
                        if s.kind == "cirvel_integration" and n in self._endpoints
                    ]
                for ep, srv_id in targets:
                    if stop_event.is_set():
                        break
                    try:
                        self._poller.poll_server(ep, server_id=srv_id, should_stop=stop_event.is_set)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(f"Cirvel 拉取事件出错：{exc}")
                if self._linked_cleanup.enabled and self._linked_cleanup.has_pending_work() and not stop_event.is_set():
                    try:
                        self._linked_cleanup.process_pending(
                            should_stop=stop_event.is_set,
                            after_task=lambda: self._advance_delete_sync_step(stop_event),
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(f"Cirvel 执行联动清理待办出错：{exc}")

            wait_s = max(0.5, _CONFIG_CHECK_SECONDS - (self._clock() - last_cfg_at))
            if debounce_wait > 0.0:
                wait_s = min(wait_s, debounce_wait)
            elif summary is not None and summary.next_poll_seconds is not None:
                wait_s = min(wait_s, max(0.5, summary.next_poll_seconds))
            if self._linked_cleanup.enabled:
                lc_wait = self._linked_cleanup.next_retry_wait_seconds()
                if lc_wait is not None:
                    wait_s = min(wait_s, max(0.5, lc_wait))
            if self._poller.enabled:
                wait_s = min(wait_s, max(0.5, self._poller.interval_seconds - (self._clock() - last_poll_at)))
            wake_event.wait(timeout=wait_s)

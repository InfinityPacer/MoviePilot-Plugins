"""
Cirvel MoviePilot V3 插件主入口。

配合 Cirvel 使用，复用 MoviePilot 中已启用的全部 Plex 配置：
- 整理历史删除本地文件后保护混合库 STRM 并按需触发 Plex 局部扫描；
- 暴露匿名插件密钥鉴权接口（POST /status 与 POST /hook）接收 Cirvel 主动推送的删除事件，
  并在用户启用「联动清理」后同步清理整理记录、本地源文件与主辅种。
"""

from __future__ import annotations

import asyncio
import json
import secrets
import threading
import time
from collections.abc import Mapping
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from app import schemas as host_schemas
from app.chain.subscribe import SubscribeChain
from app.schemas.system import MediaServerConf, TransferDirectoryConf
from app.schemas.types import EventType, SystemConfigKey
from app.sdk.events import Event, eventmanager
from app.sdk.logging import logger
from app.sdk.notification import PluginNotificationType
from app.sdk.plugin import _PluginBase
from app.sdk.security import verify_token
from app.sdk.services import DownloaderHelper, MediaServerHelper

from .client import (
    SUPPORTED_SECTION_TYPES,
    CirvelHttpClient,
    PlexClientError,
    PlexServerEndpoint,
    normalize_host,
    normalize_posix_path,
)
from .cloud_delete import CloudStorageAdapter
from .delete_sync import CachedLibraryContext, DeleteSyncManager, supports_history_deleted_dest
from .downloader_bridge import DownloaderBridge
from .ingest_notify import (
    IngestNotifyManager,
    build_card_activity,
    build_plugin_notification_types,
    extract_card,
)
from .linked_cleanup import DEFAULT_PROTECTED_TAGS, LinkedCleanupManager, format_size, parse_protected_tags
from .plexmatch import PlexMatchManager
from .release_local import DEFAULT_RELEASE_MIN_DAYS, ReleaseLocalManager
from .schemas import (
    CirvelConnectionStatus,
    CirvelStatusData,
    CleanupTaskActionRequest,
    CloudMappingCandidatesData,
    CloudMappingPreviewData,
    CloudMappingPreviewRequest,
    CloudMappingsData,
    HostCompatStatus,
    IngestNotifyStatus,
    IntegrationEvent,
    PlexMatchBackfillSummary,
    PlexServerStatus,
    ReleaseConfirmRequest,
    ReleaseLocalStatus,
    ReleasePreviewData,
    ReleaseSmallDecisionRequest,
    SaveCloudMappingsRequest,
)
from .subscribe_backfill import SubscribeBackfillManager
from .transfer_refresh import (
    DEFAULT_DEBOUNCE_SECONDS,
    DEFAULT_VERIFY_DELAY_SECONDS,
    TransferRefreshManager,
    parse_transfer_complete,
)

_DATA_KEY_LIBRARY_CACHE = "library_cache"
_DATA_KEY_PENDING_CLEANUPS = "pending_cleanups"
_DATA_KEY_CLEANUP_TASKS = "cleanup_tasks"
_DATA_KEY_PROCESSED_EVENT_IDS = "processed_event_ids"
_DATA_KEY_DOWNLOAD_DELETED = "download_deleted_snapshots"
_DATA_KEY_CLEANUP_LOG = "cleanup_state_log"
_DATA_KEY_CONNECTION = "cirvel_connection"
_DATA_KEY_CLOUD_MAPPINGS = "cloud_mappings"
_DATA_KEY_RELEASE_STATE = "release_local_state"
_DATA_KEY_TRANSFER_REFRESH_LOG = "transfer_refresh_log"
_DATA_KEY_SUBSCRIBE_BACKFILL_LOG = "subscribe_backfill_log"
_DATA_KEY_SUBSCRIBE_BACKFILL_ACTIVE = "subscribe_backfill_active"
_DATA_KEY_PLEXMATCH_LOG = "plexmatch_log"

_LOCATE_DEBOUNCE_SECONDS = 2.0
_CONFIG_CHECK_SECONDS = 60.0
_PENDING_LIB_REFRESH_COOLDOWN_SECONDS = 15.0
_STATUS_REFRESH_TIMEOUT_SECONDS = 6.0
_CONN_PERSIST_MIN_INTERVAL = 5.0
_PAGE_MAX_ITEMS = 10


def require_admin(payload=Depends(verify_token)):
    """插件状态、密钥与任务管理接口仅允许管理员调用。"""
    if not payload.super_user:
        raise HTTPException(status_code=403, detail="用户权限不足")
    return payload


def _generate_plugin_key() -> str:
    """生成 48 位十六进制随机插件密钥（192 位熵，便于在只读框中双击全选复制）。"""
    return secrets.token_hex(24)


def _parse_hook_payload(payload: dict[str, Any]) -> tuple[str, str, Optional[str], str, Optional[IntegrationEvent]]:
    """校验并解析 Cirvel 推送的 Plex Webhook 兼容 JSON 载荷，畸形一律抛出 ValueError 映射为 400。"""
    if not isinstance(raw_et := payload.get("event"), str) or not (event_type := raw_et.strip()):
        raise ValueError("missing event")
    server_obj = payload.get("Server")
    if not isinstance(server_obj, dict) or not isinstance(raw_uuid := server_obj.get("uuid"), str) or not (server_uuid := raw_uuid.strip()):
        raise ValueError("missing Server.uuid")
    server_title = raw_t.strip() or None if isinstance(raw_t := server_obj.get("title"), str) else None
    extra_obj = payload.get("Extra")
    if not isinstance(extra_obj, dict) or not isinstance(raw_eid := extra_obj.get("event_id"), str) or not (event_id := raw_eid.strip()):
        raise ValueError("missing Extra.event_id")
    if event_type != "media.deleted":
        return event_type, server_uuid, server_title, event_id, None

    raw_req = extra_obj.get("request_id")
    request_id = (raw_req.strip() or None) if isinstance(raw_req, str) else raw_req
    try:
        event = IntegrationEvent.model_validate({
            "event_id": event_id,
            "type": event_type,
            "time": extra_obj.get("time"),
            "request_id": request_id,
            "item": extra_obj.get("item"),
            "deleted_parts": [] if extra_obj.get("deleted_parts") is None else extra_obj.get("deleted_parts"),
            "remaining_parts": [] if extra_obj.get("remaining_parts") is None else extra_obj.get("remaining_parts"),
        })
    except Exception as exc:  # noqa: BLE001
        raise ValueError("invalid event") from exc
    return event_type, server_uuid, server_title, event_id, event


class Cirvel(_PluginBase):
    """Cirvel 联动插件：配合 Cirvel 使用，复用现有 Plex 配置，无需填写任何目录。"""

    plugin_name = "Cirvel"
    plugin_desc = "为 Plex 提供入库追踪、富文本通知与媒体库联动。"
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
        cloud_storage_adapter: Optional[CloudStorageAdapter] = None,
        subscribe_chain_factory: Any = SubscribeChain,
        transfer_debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
        transfer_verify_delay_seconds: float = DEFAULT_VERIFY_DELAY_SECONDS,
        clock: Any = time.time,
    ) -> None:
        super().__init__()
        self._clock = clock
        self._client = http_client or CirvelHttpClient()

        self._state_lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._enabled = True
        self._ready = False
        self._initial_sync_done = False
        self._linked_cleanup_enabled = False
        self._cloud_delete_enabled = False
        self._release_local_enabled = False
        self._release_local_min_days = DEFAULT_RELEASE_MIN_DAYS
        self._transfer_refresh_enabled = True
        self._subscribe_backfill_enabled = True
        self._plexmatch_enabled = False
        self._ingest_notify_enabled = False
        self._protected_tags: list[str] = list(DEFAULT_PROTECTED_TAGS)
        self._plugin_key = ""
        self._raw_config: dict[str, Any] = {}
        self._last_message_at: Optional[float] = None
        self._last_server_uuid: Optional[str] = None
        self._last_server_name: Optional[str] = None
        self._last_conn_saved_at: float = 0.0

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

        self._delete_sync = DeleteSyncManager(
            client=self._client,
            save_pending=lambda payload: self.save_data(_DATA_KEY_PENDING_CLEANUPS, payload),
            wake_worker=self._wake_worker,
            clock=self._clock,
        )
        self._linked_cleanup = LinkedCleanupManager(
            downloader_bridge=downloader_bridge,
            cloud_storage_adapter=cloud_storage_adapter,
            http_client=self._client,
            servers_provider=self._get_servers_snapshot,
            endpoints_provider=self._get_endpoints_snapshot,
            roots_provider=self._get_cleanup_roots,
            media_roots_provider=self._get_media_roots,
            delete_sync=self._delete_sync,
            exclude_words_provider=self._get_transfer_exclude_words,
            save_tasks=lambda payload: self.save_data(_DATA_KEY_CLEANUP_TASKS, payload),
            save_processed_events=lambda payload: self.save_data(_DATA_KEY_PROCESSED_EVENT_IDS, payload),
            save_download_deleted=lambda payload: self.save_data(_DATA_KEY_DOWNLOAD_DELETED, payload),
            save_state_log=lambda payload: self.save_data(_DATA_KEY_CLEANUP_LOG, payload),
            save_cloud_mappings=lambda payload: self.save_data(_DATA_KEY_CLOUD_MAPPINGS, payload),
            wake_worker=self._wake_worker,
            clock=self._clock,
        )
        self._release_local = ReleaseLocalManager(
            http_client=self._client,
            downloader_bridge=self._linked_cleanup._downloaders,
            executor=self._linked_cleanup.executor,
            delete_sync=self._delete_sync,
            servers_provider=self._get_servers_snapshot,
            endpoints_provider=self._get_endpoints_snapshot,
            roots_provider=self._get_media_roots,
            download_roots_provider=self._get_cleanup_roots,
            exclude_words_provider=self._get_transfer_exclude_words,
            is_non_main_feature_fn=self._linked_cleanup.is_non_main_feature,
            resolve_source_and_torrents_fn=self._linked_cleanup.resolve_source_and_torrents,
            build_cleanup_plan_parts_fn=self._linked_cleanup.build_cleanup_plan_parts,
            save_state=lambda payload: self.save_data(_DATA_KEY_RELEASE_STATE, payload),
            wake_worker=self._wake_worker,
            clock=self._clock,
        )
        self._transfer_refresh = TransferRefreshManager(
            client=self._client,
            save_log=lambda payload: self.save_data(_DATA_KEY_TRANSFER_REFRESH_LOG, payload),
            wake_worker=self._wake_worker,
            clock=self._clock,
            debounce_seconds=transfer_debounce_seconds,
            verify_delay_seconds=transfer_verify_delay_seconds,
        )
        self._subscribe_backfill = SubscribeBackfillManager(
            client=self._client,
            subscribe_chain_factory=subscribe_chain_factory,
            mark_full_backfill_done=lambda: self.save_data(_DATA_KEY_SUBSCRIBE_BACKFILL_ACTIVE, True),
            save_log=lambda payload: self.save_data(_DATA_KEY_SUBSCRIBE_BACKFILL_LOG, payload),
            wake_worker=self._wake_worker,
            clock=self._clock,
        )
        self._plexmatch = PlexMatchManager(
            save_log=lambda payload: self.save_data(_DATA_KEY_PLEXMATCH_LOG, payload),
            clock=self._clock,
        )
        self._ingest_notify = IngestNotifyManager(
            post_message_fn=self.post_message,
            wake_worker=self._wake_worker,
        )

    def _persist_plugin_config(self, cfg: dict[str, Any]) -> bool:
        try:
            return self.update_config(cfg) is not False
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存插件配置失败：{type(exc).__name__}")
            return False

    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        self._stop_background()
        with self._state_lock:
            self._ready = False
            self._initial_sync_done = False
        if self.is_clone:
            self._enabled = False
            self._linked_cleanup_enabled = False
            self._cloud_delete_enabled = False
            self._release_local_enabled = False
            self._transfer_refresh_enabled = False
            self._subscribe_backfill_enabled = False
            self._plexmatch_enabled = False
            self._ingest_notify_enabled = False
            self._plugin_key = ""
            self._linked_cleanup.configure(enabled=False, protected_tags=DEFAULT_PROTECTED_TAGS, cloud_delete_enabled=False, plugin_enabled=False)
            self._release_local.configure(enabled=False, min_seeding_days=DEFAULT_RELEASE_MIN_DAYS)
            self._transfer_refresh.configure(enabled=False)
            self._subscribe_backfill.configure(enabled=False)
            self._plexmatch.configure(enabled=False)
            self._ingest_notify.configure(enabled=False)
            logger.warning("Cirvel 插件不支持分身，已停止当前分身实例，请在主插件中使用")
            return

        cfg = dict(config) if isinstance(config, dict) else {}
        self._enabled = bool(cfg.get("enabled", True))
        self._linked_cleanup_enabled = bool(cfg.get("linked_cleanup_enabled", False))
        self._cloud_delete_enabled = bool(cfg.get("cloud_delete_enabled", False))
        self._release_local_enabled = bool(cfg.get("release_local_enabled", cfg.get("release_local", False)))
        self._transfer_refresh_enabled = bool(cfg.get("transfer_refresh_enabled", True))
        self._subscribe_backfill_enabled = bool(cfg.get("subscribe_backfill_enabled", True))
        self._plexmatch_enabled = bool(cfg.get("plexmatch_enabled", False))
        self._ingest_notify_enabled = bool(cfg.get("ingest_notify_enabled", False))
        want_test_notify = bool(cfg.get("send_test_notify", False))
        raw_days = cfg.get("release_local_min_days", DEFAULT_RELEASE_MIN_DAYS)
        try:
            self._release_local_min_days = max(0, int(raw_days))
        except (TypeError, ValueError):
            self._release_local_min_days = DEFAULT_RELEASE_MIN_DAYS
        raw_tags = cfg["protected_tags"] if "protected_tags" in cfg else None
        self._protected_tags = parse_protected_tags(raw_tags)

        raw_key = str(cfg.get("plugin_key") or "").strip()
        want_regen = bool(cfg.get("regenerate_key", False))
        candidate_key = _generate_plugin_key() if (self._enabled and (not raw_key or want_regen)) else raw_key
        candidate_cfg = {
            **cfg,
            "enabled": self._enabled,
            "linked_cleanup_enabled": self._linked_cleanup_enabled,
            "cloud_delete_enabled": self._cloud_delete_enabled,
            "release_local_enabled": self._release_local_enabled,
            "release_local_min_days": self._release_local_min_days,
            "transfer_refresh_enabled": self._transfer_refresh_enabled,
            "subscribe_backfill_enabled": self._subscribe_backfill_enabled,
            "plexmatch_enabled": self._plexmatch_enabled,
            "ingest_notify_enabled": self._ingest_notify_enabled,
            "send_test_notify": False,
            "protected_tags": cfg.get("protected_tags", "H&R"),
            "plugin_key": candidate_key,
            "regenerate_key": False,
        }
        if candidate_key != raw_key or want_regen or want_test_notify:
            if self._persist_plugin_config(candidate_cfg):
                raw_key = candidate_key
            else:
                candidate_cfg["plugin_key"] = raw_key
        with self._state_lock:
            self._plugin_key = raw_key
            self._raw_config = candidate_cfg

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
        self._load_connection_state()
        self._delete_sync.load_pending(self.get_data(_DATA_KEY_PENDING_CLEANUPS))
        self._linked_cleanup.load_persisted(
            raw_tasks=self.get_data(_DATA_KEY_CLEANUP_TASKS),
            raw_processed_events=self.get_data(_DATA_KEY_PROCESSED_EVENT_IDS),
            raw_download_deleted=self.get_data(_DATA_KEY_DOWNLOAD_DELETED),
            raw_state_log=self.get_data(_DATA_KEY_CLEANUP_LOG),
            raw_cloud_mappings=self.get_data(_DATA_KEY_CLOUD_MAPPINGS),
        )
        self._release_local.load_persisted(self.get_data(_DATA_KEY_RELEASE_STATE))
        self._transfer_refresh.load_persisted(self.get_data(_DATA_KEY_TRANSFER_REFRESH_LOG))
        self._subscribe_backfill.load_persisted(self.get_data(_DATA_KEY_SUBSCRIBE_BACKFILL_LOG))
        self._plexmatch.load_persisted(self.get_data(_DATA_KEY_PLEXMATCH_LOG))

        linked_active = self._enabled and self._linked_cleanup_enabled
        cloud_active = self._enabled and self._cloud_delete_enabled
        release_active = self._enabled and self._release_local_enabled
        refresh_active = self._enabled and self._transfer_refresh_enabled
        backfill_active = self._enabled and self._subscribe_backfill_enabled
        plexmatch_active = self._enabled and self._plexmatch_enabled
        ingest_notify_active = self._enabled and self._ingest_notify_enabled
        was_backfill_active = bool(self.get_data(_DATA_KEY_SUBSCRIBE_BACKFILL_ACTIVE))
        self._linked_cleanup.configure(
            enabled=linked_active,
            protected_tags=self._protected_tags,
            cloud_delete_enabled=cloud_active,
            plugin_enabled=self._enabled,
        )
        self._release_local.configure(enabled=release_active, min_seeding_days=self._release_local_min_days)
        self._transfer_refresh.configure(enabled=refresh_active)
        self._subscribe_backfill.configure(enabled=backfill_active)
        self._plexmatch.configure(enabled=plexmatch_active)
        self._ingest_notify.configure(enabled=ingest_notify_active)
        if backfill_active and not was_backfill_active:
            # 真正跑完一轮补集后才持久化已执行标记，避免先装插件后配 Plex 时漏补。
            self._subscribe_backfill.request_full_backfill()
        elif not backfill_active and was_backfill_active:
            # 停用插件或关闭开关后清空标记，重新启用时自动补一次。
            self.save_data(_DATA_KEY_SUBSCRIBE_BACKFILL_ACTIVE, False)
        self._sync_configured_servers()
        self._publish_context()

        if not self._enabled:
            self._delete_sync.stop()
            if leftovers := self._delete_sync.pending_dirs():
                logger.warning(f"Cirvel 插件已停用，磁盘上仍有 {len(leftovers)} 个待清理空文件夹：{leftovers}")
            return

        if want_test_notify:
            try:
                self._ingest_notify.send_test(server_name=self._preferred_server_name())
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 发送测试通知失败：{exc}")

        stop_event, wake_event = threading.Event(), threading.Event()
        with self._state_lock:
            self._worker_stop, self._worker_wake = stop_event, wake_event
            self._ready = True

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
        admin = [Depends(require_admin)]
        return [
            {
                "path": "/status",
                "endpoint": self.api_get_status,
                "methods": ["GET"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "获取 Cirvel 插件状态",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
            {
                "path": "/status",
                "endpoint": self.api_cirvel_status,
                "methods": ["POST"],
                "allow_anonymous": True,
                "summary": "供 Cirvel 测试连接与查询插件开关状态",
            },
            {
                "path": "/hook",
                "endpoint": self.api_cirvel_hook,
                "methods": ["POST"],
                "allow_anonymous": True,
                "summary": "接收 Cirvel 主动推送的 Plex 兼容 Webhook 事件",
            },
            {
                "path": "/refresh",
                "endpoint": self.api_refresh,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "立即刷新 Plex 身份与媒体库目录信息",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
            {
                "path": "/key/regenerate",
                "endpoint": self.api_regenerate_key,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "重新生成插件密钥，旧密钥立即失效",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
            {
                "path": "/tasks/retry",
                "endpoint": self.api_retry_task,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "立即重试指定联动清理任务",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
            {
                "path": "/tasks/ignore",
                "endpoint": self.api_ignore_task,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "忽略指定联动清理任务或待处理事项",
                "response_model": host_schemas.Response[CirvelStatusData],
            },
            {
                "path": "/cloud-mappings",
                "endpoint": self.api_get_cloud_mappings,
                "methods": ["GET"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "获取当前网盘目录对应配置",
                "response_model": host_schemas.Response[CloudMappingsData],
            },
            {
                "path": "/cloud-mappings/candidates",
                "endpoint": self.api_get_cloud_mapping_candidates,
                "methods": ["GET"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "获取 Plex 与网盘两边的可选目录列表",
                "response_model": host_schemas.Response[CloudMappingCandidatesData],
            },
            {
                "path": "/cloud-mappings/preview",
                "endpoint": self.api_preview_cloud_mapping,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "用现有 STRM 样本试算网盘目录对应结果",
                "response_model": host_schemas.Response[CloudMappingPreviewData],
            },
            {
                "path": "/cloud-mappings",
                "endpoint": self.api_save_cloud_mappings,
                "methods": ["PUT"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "保存网盘目录对应并使旧对应待办作废",
                "response_model": host_schemas.Response[CloudMappingsData],
            },
            {
                "path": "/release/list",
                "endpoint": self.api_cirvel_release_list,
                "methods": ["POST"],
                "allow_anonymous": True,
                "summary": "供 Cirvel 拉取待校验的释放本地清单",
            },
            {
                "path": "/release/result",
                "endpoint": self.api_cirvel_release_result,
                "methods": ["POST"],
                "allow_anonymous": True,
                "summary": "接收 Cirvel 返回的释放本地 STRM 检查结果",
            },
            {
                "path": "/release/preview",
                "endpoint": self.api_release_preview,
                "methods": ["GET"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "获取释放本地首次清单与预计腾出空间（不访问网盘）",
                "response_model": host_schemas.Response[ReleasePreviewData],
            },
            {
                "path": "/release/confirm",
                "endpoint": self.api_release_confirm,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "确认首次释放本地清单并开启自动执行",
                "response_model": host_schemas.Response[ReleaseLocalStatus],
            },
            {
                "path": "/release/confirm-small",
                "endpoint": self.api_release_confirm_small,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "对网盘较小的释放条目选择仍然释放或保留本地",
                "response_model": host_schemas.Response[ReleaseLocalStatus],
            },
            {
                "path": "/plexmatch/backfill",
                "endpoint": self.api_backfill_plexmatch,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "按整理记录一次性补全现存本地剧集目录的 .plexmatch",
                "response_model": host_schemas.Response[PlexMatchBackfillSummary],
            },
            {
                "path": "/notify/test",
                "endpoint": self.api_send_test_notification,
                "methods": ["POST"],
                "auth": "bear",
                "dependencies": list(admin),
                "summary": "通过 MoviePilot 通知渠道发送一条示例入库通知",
                "response_model": host_schemas.Response[dict[str, str]],
            },
        ]

    def get_notification_types(self) -> List[PluginNotificationType]:
        """声明 Cirvel 通知类型，供 MoviePilot 通知模板设置与预览列出。"""
        return build_plugin_notification_types()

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
                                "props": {"cols": 12, "md": 8},
                                "content": [
                                    {
                                        "component": "VTextField",
                                        "props": {
                                            "model": "plugin_key",
                                            "label": "插件密钥",
                                            "readonly": True,
                                            "hint": "首次启用时自动生成，请双击全选复制后填到 Cirvel 侧边栏「集成」下的 MoviePilot 页",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "regenerate_key",
                                            "label": "重新生成密钥",
                                            "hint": "开启并保存后立即更换新密钥，旧密钥会立刻失效",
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
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "cloud_delete_enabled",
                                            "label": "同步删除网盘文件",
                                            "hint": "在 Plex 删除 STRM 后按整理记录或已确认的目录对应删除网盘里的单个视频文件，默认关闭",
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
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "release_local_enabled",
                                            "label": "释放本地（只留 STRM）",
                                            "hint": "本地视频做种满设定天数且网盘 STRM 可用时自动释放本地腾出空间，首次开启需先确认清单",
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
                                        "component": "VTextField",
                                        "props": {
                                            "model": "release_local_min_days",
                                            "label": "释放本地做种天数",
                                            "type": "number",
                                            "hint": "种子做种满或无种子整理满多少天后纳入释放清单，默认 7 天",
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
                                "props": {"cols": 12, "md": 4},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "transfer_refresh_enabled",
                                            "label": "整理后刷新 Plex",
                                            "hint": "本地整理完成后按目录触发 Plex 局部扫描并核对一次入库，开启后可停用「媒体库服务器刷新」",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "subscribe_backfill_enabled",
                                            "label": "已有集数补进订阅",
                                            "hint": "自动将 Plex 里已有的剧集补进订阅记录，避免重复下载",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                            {
                                "component": "VCol",
                                "props": {"cols": 12, "md": 4},
                                "content": [
                                    {
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "plexmatch_enabled",
                                            "label": "生成 .plexmatch",
                                            "hint": "剧集整理完成后在剧根目录写入 TMDB 编号辅助 Plex 识别，默认关闭",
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
                                        "component": "VSwitch",
                                        "props": {
                                            "model": "ingest_notify_enabled",
                                            "label": "入库通知",
                                            "hint": "电影和剧集入库就绪时经 MoviePilot 通知渠道发送，同一季多集自动合并。与 Cirvel 面板里的 Telegram、Webhook 各自独立，两边都开会收到两条。打开后可关掉「媒体库服务器通知」",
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
                                            "model": "send_test_notify",
                                            "label": "发一条测试",
                                            "hint": "开启并保存后立即经 MoviePilot 通知渠道发送一条入库通知样例，发送后自动复位",
                                            "persistent-hint": True,
                                        },
                                    }
                                ],
                            },
                        ],
                    },
                ],
            }
        ], {
            "enabled": True,
            "linked_cleanup_enabled": False,
            "cloud_delete_enabled": False,
            "release_local_enabled": False,
            "release_local_min_days": DEFAULT_RELEASE_MIN_DAYS,
            "transfer_refresh_enabled": True,
            "subscribe_backfill_enabled": True,
            "plexmatch_enabled": False,
            "ingest_notify_enabled": False,
            "send_test_notify": False,
            "plugin_key": self._plugin_key,
            "regenerate_key": False,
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

        conn = status.connection
        if conn.last_message_at is not None:
            ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(conn.last_message_at))
            srv_hint = f"（{conn.last_server_name}）" if conn.last_server_name else ""
            add("success", f"已收到 Cirvel 消息{srv_hint}，最近一次时间：{ts_str}。")
        else:
            add("info", "尚未收到 Cirvel 消息。请复制插件配置页里的「插件密钥」，打开 Cirvel 侧边栏「集成」下的 MoviePilot 页填写地址和密钥并测试连接。")

        if not status.servers:
            if self._config_read_error:
                add("warning", "暂时未能读取 MoviePilot 的媒体服务器配置，稍后会自动重试，期间删除本地文件会先保留空文件夹以保护 STRM。")
            else:
                add("info", "尚未检测到启用的 Plex 服务器。请先在 MoviePilot 的「媒体服务器」设置里添加并启用 Plex，插件会自动识别。")
        else:
            for srv in status.servers:
                multi = sum(1 for lib in srv.libraries if lib.is_multi_root and lib.type in SUPPORTED_SECTION_TYPES)
                lib_text = (
                    f"共 {len(srv.libraries)} 个媒体库，其中 {multi} 个包含多个目录"
                    if srv.libraries_synced_at is not None and not srv.libraries_error
                    else "媒体库列表暂未获取成功"
                )
                add("info", f"{srv.name}：{lib_text}。")
                if srv.error:
                    add("warning", f"读取服务器「{srv.name}」的身份标识失败：{srv.error}。请确认服务正常运行且配置无误，插件会自动重试。")
                if srv.libraries_error and srv.libraries_error != srv.error:
                    add("warning", f"读取服务器「{srv.name}」的媒体库失败：{srv.libraries_error}。恢复连接前删除本地文件时会保留空文件夹以防误删 STRM。")

        if pending := status.delete_sync.pending_cleanups:
            first_err = next((i.last_error for i in pending if i.last_error), None)
            if first_err:
                add("warning", f"有 {len(pending)} 个临时空文件夹正在等待确认：{first_err}。恢复后会自动清理。")
            else:
                add("info", f"有 {len(pending)} 个临时空文件夹正在等待 Plex 扫描确认，扫描结束后会自动清理。")

        lc = status.linked_cleanup
        all_att = sorted(
            [*lc.attention_items, *status.transfer_refresh.attention_items, *status.plexmatch.attention_items],
            key=lambda a: a.created_at,
            reverse=True,
        )
        for att in all_att[:_PAGE_MAX_ITEMS]:
            extra: list[str] = []
            if att.location:
                extra.append(f"位置 {att.location}")
            if att.size is not None:
                extra.append(f"大小 {format_size(att.size)}")
            detail = f"（{'，'.join(extra)}）" if extra else ""
            add("warning", f"需要处理：{att.title}{detail}，{att.reason}。")
        if len(all_att) > _PAGE_MAX_ITEMS:
            add("warning", f"还有 {len(all_att) - _PAGE_MAX_ITEMS} 条需要处理的事项未在此页显示，可在状态接口查看全部。")
        for act in lc.recent_activities[:_PAGE_MAX_ITEMS]:
            if act.kind == "library_new":
                add("success", f"最近入库：{act.title}，{act.summary}。")
            else:
                count_text = f"（共 {act.item_count} 项）" if act.item_count > 1 else ""
                add("success", f"最近清理：{act.title}{count_text}，{act.summary}。")
        if len(lc.recent_activities) > _PAGE_MAX_ITEMS:
            add("info", f"还有 {len(lc.recent_activities) - _PAGE_MAX_ITEMS} 条较早的动态未在此页显示。")
        for sb in status.subscribe_backfill.recent_activities[:_PAGE_MAX_ITEMS]:
            add("success", f"订阅补集：{sb.title}，{sb.summary}。")
        return alerts

    def stop_service(self) -> None:
        self._stop_background()

    def _stop_background(self) -> None:
        with self._state_lock:
            self._ready = False
            stop_ev, wake_ev, worker = self._worker_stop, self._worker_wake, self._worker_thread
            self._worker_stop = self._worker_wake = self._worker_thread = None
        if stop_ev is not None:
            stop_ev.set()
        if wake_ev is not None:
            wake_ev.set()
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

    def _get_endpoints_snapshot(self) -> dict[str, PlexServerEndpoint]:
        with self._state_lock:
            return dict(self._endpoints)

    def _get_media_roots(self) -> tuple[str, ...]:
        with self._state_lock:
            return tuple(self._configured_roots)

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
        return [str(w).strip() for w in raw if str(w or "").strip()] if isinstance(raw, list) else []

    def _load_connection_state(self) -> None:
        raw = self.get_data(_DATA_KEY_CONNECTION)
        if not isinstance(raw, dict):
            return
        ts = raw.get("last_message_at")
        with self._state_lock:
            self._last_message_at = float(ts) if isinstance(ts, (int, float)) and not isinstance(ts, bool) else None
            self._last_server_uuid = raw["last_server_uuid"] if isinstance(raw.get("last_server_uuid"), str) else None
            self._last_server_name = raw["last_server_name"] if isinstance(raw.get("last_server_name"), str) else None

    async def _record_cirvel_contact(
        self,
        server_uuid: Optional[str],
        server_name: Optional[str],
        *,
        force_persist: bool = False,
    ) -> None:
        now = float(self._clock())
        with self._state_lock:
            changed_srv = (server_uuid and server_uuid != self._last_server_uuid) or (server_name and server_name != self._last_server_name)
            first_msg = self._last_message_at is None
            self._last_message_at = now
            if server_uuid:
                self._last_server_uuid = server_uuid
            if server_name:
                self._last_server_name = server_name
            should_save = force_persist or first_msg or changed_srv or (now - self._last_conn_saved_at) >= _CONN_PERSIST_MIN_INTERVAL
            if should_save:
                self._last_conn_saved_at = now
                payload = {
                    "last_message_at": self._last_message_at,
                    "last_server_uuid": self._last_server_uuid,
                    "last_server_name": self._last_server_name,
                }
            else:
                payload = None
        if payload is not None:
            try:
                await self.async_save_data(_DATA_KEY_CONNECTION, payload)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 保存最近连接时间失败：{type(exc).__name__}")

    def _check_cirvel_request_auth(self, request: Request) -> Optional[JSONResponse]:
        """先判停用返回 404，再按 UTF-8 字节做固定时间比对 X-Cirvel-Key，空或错误返回 401。"""
        if self.is_clone or not self._enabled:
            return JSONResponse(status_code=404, content={"error": "plugin_disabled"})
        with self._state_lock:
            expected = self._plugin_key
        provided = (request.headers.get("X-Cirvel-Key") or "").strip()
        if not expected or not provided or not secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
            return JSONResponse(status_code=401, content={"error": "unauthorized"})
        return None

    async def api_cirvel_status(self, request: Request) -> JSONResponse:
        """POST /status：供 Cirvel 测试连接并返回插件版本、服务器匹配结果与四项功能开关。"""
        if err_resp := self._check_cirvel_request_auth(request):
            return err_resp
        try:
            raw_body = await request.body()
            payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except Exception:  # noqa: BLE001
            return JSONResponse(status_code=400, content={"error": "invalid_payload"})
        if not isinstance(payload, dict) or ((raw_uuid := payload.get("server_uuid")) is not None and not isinstance(raw_uuid, str)):
            return JSONResponse(status_code=400, content={"error": "invalid_payload"})
        server_uuid = (raw_uuid or "").strip()

        ok_cfg, *_, sig = await asyncio.to_thread(self._snapshot_host_config)
        with self._state_lock:
            cfg_changed = (not ok_cfg) or (sig != self._last_config_sig)
        servers = self._get_servers_snapshot()
        matched = next((s for s in servers if server_uuid and s.server_id == server_uuid), None)
        if cfg_changed or (server_uuid and matched is None):
            # 配置变动或未命中时刷新 Plex 身份，整体以 6 秒封顶，超时按已知快照回答。
            # 不用 asyncio.wait_for(to_thread)，因线程任务不可取消会导致 wait_for 死等线程结束。
            stop_refresh = threading.Event()
            refresh_fut = asyncio.get_running_loop().run_in_executor(
                None, lambda: self.refresh_servers_and_libraries(should_stop=stop_refresh.is_set)
            )
            refresh_fut.add_done_callback(lambda f: None if f.cancelled() else f.exception())
            done, _ = await asyncio.wait({refresh_fut}, timeout=_STATUS_REFRESH_TIMEOUT_SECONDS)
            if not done:
                stop_refresh.set()
            servers = self._get_servers_snapshot()
            matched = next((s for s in servers if server_uuid and s.server_id == server_uuid), None)

        await self._record_cirvel_contact(server_uuid or None, matched.name if matched is not None else None, force_persist=True)
        return JSONResponse(
            status_code=200,
            content={
                "version": self.plugin_version,
                "server_known": matched is not None,
                "features": {
                    "linked_cleanup": bool(self._enabled and self._linked_cleanup_enabled),
                    "cloud_delete": bool(self._enabled and self._cloud_delete_enabled),
                    "release_local": bool(self._enabled and self._release_local_enabled),
                    "ingest_notify": bool(self._enabled and self._ingest_notify_enabled),
                },
            },
        )

    async def api_cirvel_hook(self, request: Request) -> JSONResponse:
        """POST /hook：接收 Cirvel 推送的 multipart/form-data 事件，存好任务才回 200。"""
        if err_resp := self._check_cirvel_request_auth(request):
            return err_resp

        try:
            form = await request.form()
            raw_payload = form.get("payload")
            if not isinstance(raw_payload, str):
                return JSONResponse(status_code=400, content={"error": "invalid_payload"})
            payload = json.loads(raw_payload)
            if not isinstance(payload, dict):
                return JSONResponse(status_code=400, content={"error": "invalid_payload"})
            event_type, server_uuid, server_title, event_id, parsed_event = _parse_hook_payload(payload)
        except Exception:  # noqa: BLE001
            return JSONResponse(status_code=400, content={"error": "invalid_payload"})

        servers = self._get_servers_snapshot()
        matched = next((s for s in servers if s.server_id == server_uuid), None)
        server_label = matched.name if matched is not None else server_title
        if event_type == "library.new":
            with self._state_lock:
                ready = self._ready
            if not ready:
                return JSONResponse(status_code=503, content={"error": "plugin_not_ready"})
            await self._record_cirvel_contact(server_uuid, server_label)
            # 补订阅处理每一条逐条入库事件（汇总不进补订阅，也不看是否带 card）。
            if self._subscribe_backfill.enabled:
                self._subscribe_backfill.enqueue_library_new(payload)
            # 有 Extra.card 才写「入库」动态并按开关发通知，两处共用最近动态的 event_id 去重。
            if (card := extract_card(payload)) is not None:
                extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
                raw_ts = extra.get("time")
                completed_at = (
                    float(raw_ts)
                    if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool) and raw_ts > 0
                    else float(self._clock())
                )
                activity = build_card_activity(card, event_id=event_id, completed_at=completed_at)
                is_new = await asyncio.to_thread(self._linked_cleanup.executor.add_recent, activity)
                if is_new and self._ingest_notify.enabled:
                    self._ingest_notify.enqueue_card(event_type, card, fallback_server=server_label)
            return JSONResponse(status_code=200, content={"status": "accepted"})
        if event_type != "media.deleted" or parsed_event is None:
            await self._record_cirvel_contact(server_uuid, server_label)
            return JSONResponse(status_code=200, content={"status": "ignored", "reason": "unsupported_event"})
        if not self._linked_cleanup.any_delete_enabled:
            await self._record_cirvel_contact(server_uuid, server_label)
            return JSONResponse(status_code=200, content={"status": "ignored", "reason": "linked_cleanup_disabled"})

        with self._state_lock:
            ready = self._ready
        if not ready:
            return JSONResponse(status_code=503, content={"error": "plugin_not_ready"})

        if matched is None:
            ok_cfg, *_, sig = await asyncio.to_thread(self._snapshot_host_config)
            with self._state_lock:
                cfg_changed = (not ok_cfg) or (sig != self._last_config_sig)
            if cfg_changed:
                await asyncio.to_thread(self.refresh_servers_and_libraries)
                servers = self._get_servers_snapshot()
                matched = next((s for s in servers if s.server_id == server_uuid), None)
        if matched is None:
            with self._state_lock:
                initial_done = self._initial_sync_done
                cfg_err = self._config_read_error
            if not initial_done or cfg_err or any(s.server_id is None for s in servers):
                self._wake_worker()
                return JSONResponse(status_code=503, content={"error": "server_identity_pending"})
            await self._record_cirvel_contact(server_uuid, server_title)
            return JSONResponse(status_code=200, content={"status": "ignored", "reason": "server_unknown"})

        await self._record_cirvel_contact(server_uuid, matched.name or server_title)
        try:
            await asyncio.to_thread(self._linked_cleanup.accept_events, f"id:{server_uuid}", [parsed_event])
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 落盘删除事件任务失败：{type(exc).__name__}")
            return JSONResponse(status_code=503, content={"error": "storage_unavailable"})
        return JSONResponse(status_code=200, content={"status": "accepted"})

    async def api_cirvel_release_list(self, request: Request) -> JSONResponse:
        """POST /release/list：向 Cirvel 返回符合条件且已确认首次清单的待校验释放组。"""
        if err_resp := self._check_cirvel_request_auth(request):
            return err_resp
        try:
            raw_body = await request.body()
            payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except Exception:  # noqa: BLE001
            return JSONResponse(status_code=400, content={"error": "invalid_payload"})
        if not isinstance(payload, dict) or not isinstance(raw_uuid := payload.get("server_uuid"), str):
            return JSONResponse(status_code=400, content={"error": "invalid_payload"})
        server_uuid = raw_uuid.strip()

        with self._state_lock:
            ready = self._ready
        if not ready:
            return JSONResponse(status_code=503, content={"error": "plugin_not_ready"})

        servers = self._get_servers_snapshot()
        matched = next((s for s in servers if server_uuid and s.server_id == server_uuid), None)
        await self._record_cirvel_contact(server_uuid or None, matched.name if matched is not None else None)
        if not server_uuid or matched is None:
            return JSONResponse(status_code=200, content={"groups": []})
        body = await asyncio.to_thread(self._release_local.build_release_list, server_uuid)
        return JSONResponse(status_code=200, content=body)

    async def api_cirvel_release_result(self, request: Request) -> JSONResponse:
        """POST /release/result：接收 Cirvel 的 STRM 检查结果，校验并落盘后返回 200。"""
        if err_resp := self._check_cirvel_request_auth(request):
            return err_resp
        try:
            raw_body = await request.body()
            payload = json.loads(raw_body.decode("utf-8")) if raw_body else None
            if not isinstance(payload, dict):
                raise ValueError("not dict")
            server_uuid = payload.get("server_uuid")
            group_id = payload.get("group_id")
            checked_at = payload.get("checked_at")
            files = payload.get("files")
            if (
                not isinstance(server_uuid, str) or not (server_uuid := server_uuid.strip())
                or not isinstance(group_id, str) or not (group_id := group_id.strip())
                or not isinstance(checked_at, int) or isinstance(checked_at, bool)
                or not isinstance(files, list)
            ):
                raise ValueError("invalid fields")
            validated_files: list[dict[str, Any]] = []
            for entry in files:
                if not isinstance(entry, dict):
                    raise ValueError("invalid file item")
                pid = entry.get("strm_part_id")
                st = entry.get("status")
                sz = entry.get("size")
                if (
                    not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0
                    or st not in {"ok", "unavailable", "unsafe", "unknown"}
                    or (sz is not None and (not isinstance(sz, int) or isinstance(sz, bool) or sz < 0))
                ):
                    raise ValueError("invalid file item fields")
                validated_files.append({"strm_part_id": pid, "status": st, "size": sz})
        except Exception:  # noqa: BLE001
            return JSONResponse(status_code=400, content={"error": "invalid_payload"})

        with self._state_lock:
            ready = self._ready
        if not ready:
            return JSONResponse(status_code=503, content={"error": "plugin_not_ready"})

        servers = self._get_servers_snapshot()
        matched = next((s for s in servers if s.server_id == server_uuid), None)
        await self._record_cirvel_contact(server_uuid, matched.name if matched is not None else None)
        try:
            code, content = await asyncio.to_thread(
                self._release_local.handle_release_result,
                server_uuid=server_uuid,
                group_id=group_id,
                checked_at=checked_at,
                files_result=validated_files,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 落盘释放本地任务失败：{type(exc).__name__}")
            return JSONResponse(status_code=503, content={"error": "storage_unavailable"})
        return JSONResponse(status_code=code, content=content)

    def get_status(self) -> CirvelStatusData:
        with self._state_lock:
            servers = sorted((s.model_copy(deep=True) for s in self._servers.values()), key=lambda s: s.name)
            compat, enabled = self._host_compat.model_copy(deep=True), self._enabled
            conn = CirvelConnectionStatus(
                connected=self._last_message_at is not None,
                last_message_at=self._last_message_at,
                last_server_uuid=self._last_server_uuid,
                last_server_name=self._last_server_name,
                plugin_key=self._plugin_key,
            )
        lc_status = self._linked_cleanup.get_status()
        rel_att = self._release_local.attention_items()
        if rel_att:
            lc_status = lc_status.model_copy(
                update={"attention_items": sorted([*lc_status.attention_items, *rel_att], key=lambda a: a.created_at, reverse=True)}
            )
        return CirvelStatusData(
            plugin_version=self.plugin_version,
            enabled=enabled,
            host_compat=compat,
            connection=conn,
            servers=servers,
            delete_sync=self._delete_sync.get_status(),
            linked_cleanup=lc_status,
            cloud_delete=self._cloud_mappings_data(),
            release_local=self._release_local.get_status(),
            transfer_refresh=self._transfer_refresh.get_status(),
            subscribe_backfill=self._subscribe_backfill.get_status(),
            plexmatch=self._plexmatch.get_status(),
            ingest_notify=IngestNotifyStatus(enabled=self._ingest_notify.enabled),
        )

    def api_get_status(self) -> host_schemas.Response[CirvelStatusData]:
        return host_schemas.Response(success=True, message="", data=self.get_status())

    def api_refresh(self) -> host_schemas.Response[CirvelStatusData]:
        if not self.is_clone:
            self.refresh_servers_and_libraries()
        return host_schemas.Response(success=True, message="已刷新", data=self.get_status())

    def api_regenerate_key(self) -> host_schemas.Response[CirvelStatusData]:
        if self.is_clone or not self._enabled:
            return host_schemas.Response(success=False, message="插件未启用，无法更换密钥", data=self.get_status())
        new_key = _generate_plugin_key()
        with self._state_lock:
            candidate = {**self._raw_config, "plugin_key": new_key, "regenerate_key": False}
        if not self._persist_plugin_config(candidate):
            return host_schemas.Response(success=False, message="保存新密钥失败，仍保留原密钥，请稍后重试", data=self.get_status())
        with self._state_lock:
            self._plugin_key = new_key
            self._raw_config = candidate
        return host_schemas.Response(success=True, message="已生成新密钥，旧密钥立即失效", data=self.get_status())

    def api_retry_task(self, request: CleanupTaskActionRequest) -> host_schemas.Response[CirvelStatusData]:
        if self.is_clone or not self._enabled or not (
            self._linked_cleanup.any_delete_enabled or self._release_local.enabled or self._transfer_refresh.enabled
        ):
            return host_schemas.Response(success=False, message="联动清理、删网盘文件、释放本地与整理后刷新均未启用，无法重试", data=self.get_status())
        ok = (
            self._release_local.retry_item_now(request.task_id)
            or self._linked_cleanup.retry_task_now(request.task_id)
            or self._transfer_refresh.retry_attention(request.task_id)
        )
        return host_schemas.Response(
            success=ok,
            message="已安排立即重试" if ok else "未找到对应的待处理任务",
            data=self.get_status(),
        )

    def api_ignore_task(self, request: CleanupTaskActionRequest) -> host_schemas.Response[CirvelStatusData]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作", data=self.get_status())
        ok = (
            self._release_local.ignore_item(request.task_id)
            or self._linked_cleanup.ignore_task(request.task_id)
            or self._transfer_refresh.ignore_attention(request.task_id)
            or self._plexmatch.ignore_attention(request.task_id)
        )
        return host_schemas.Response(
            success=ok,
            message="已忽略该项" if ok else "未找到对应的待处理项",
            data=self.get_status(),
        )

    def api_backfill_plexmatch(self) -> host_schemas.Response[PlexMatchBackfillSummary]:
        if self.is_clone or not self._enabled:
            return host_schemas.Response(success=False, message="插件未启用，无法补全 .plexmatch", data=PlexMatchBackfillSummary())
        with self._state_lock:
            roots = self._configured_roots
        summary = self._plexmatch.backfill_from_transfer_history(configured_local_roots=roots)
        msg = f"已检查 {summary.checked_dirs} 个目录，新写入 {summary.written} 个、更新 {summary.updated} 个"
        return host_schemas.Response(success=True, message=msg, data=summary)

    def _preferred_server_name(self) -> Optional[str]:
        with self._state_lock:
            if self._last_server_name:
                return self._last_server_name
            if self._servers:
                return sorted(self._servers.keys())[0]
        return None

    async def api_send_test_notification(self) -> host_schemas.Response[dict[str, str]]:
        if self.is_clone or not self._enabled:
            return host_schemas.Response(success=False, message="插件未启用，无法发送测试通知", data={})
        server_name = self._preferred_server_name()
        try:
            title = await asyncio.to_thread(self._ingest_notify.send_test, server_name=server_name)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 发送测试通知失败：{exc}")
            return host_schemas.Response(success=False, message=f"发送测试通知失败：{exc}", data={})
        return host_schemas.Response(success=True, message=f"已发送测试通知：{title}", data={"title": title})

    async def api_release_preview(self) -> host_schemas.Response[ReleasePreviewData]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        data = await asyncio.to_thread(self._release_local.preview_candidates)
        return host_schemas.Response(success=True, message="", data=data)

    async def api_release_confirm(
        self,
        request: Optional[ReleaseConfirmRequest] = Body(default=None),
    ) -> host_schemas.Response[ReleaseLocalStatus]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        keep_ids = request.keep_local_group_ids if request is not None else ()
        status = await asyncio.to_thread(self._release_local.confirm_initial_list, keep_ids)
        return host_schemas.Response(success=True, message="已确认释放本地清单", data=status)

    async def api_release_confirm_small(
        self,
        request: ReleaseSmallDecisionRequest,
    ) -> host_schemas.Response[ReleaseLocalStatus]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        ok = await asyncio.to_thread(self._release_local.decide_small_group, request.group_id, request.action)
        msg = (
            ("已确认释放，等待下轮校验后执行" if request.action == "force_release" else "已保留本地，不再自动释放")
            if ok
            else "未找到对应的待确认项"
        )
        return host_schemas.Response(success=ok, message=msg, data=self._release_local.get_status())

    def _cloud_mappings_data(self) -> CloudMappingsData:
        cd = self._linked_cleanup.cloud_delete
        return CloudMappingsData(enabled=self._linked_cleanup.cloud_delete_enabled, mappings=cd.mappings)

    def api_get_cloud_mappings(self) -> host_schemas.Response[CloudMappingsData]:
        return host_schemas.Response(success=True, message="", data=self._cloud_mappings_data())

    async def api_get_cloud_mapping_candidates(
        self,
        plex_server: Optional[str] = None,
        plex_section_id: Optional[str] = None,
        plex_parent: Optional[str] = None,
        storage: Optional[str] = None,
        cloud_parent: Optional[str] = None,
    ) -> host_schemas.Response[CloudMappingCandidatesData]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        data = await asyncio.to_thread(
            self._linked_cleanup.cloud_delete.list_candidates,
            plex_server=plex_server,
            plex_section_id=plex_section_id,
            plex_parent=plex_parent,
            storage=storage,
            cloud_parent=cloud_parent,
        )
        return host_schemas.Response(success=True, message="", data=data)

    async def api_preview_cloud_mapping(
        self,
        request: CloudMappingPreviewRequest,
    ) -> host_schemas.Response[CloudMappingPreviewData]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        try:
            data = await asyncio.to_thread(self._linked_cleanup.cloud_delete.preview_mapping, request)
        except ValueError as exc:
            return host_schemas.Response(success=False, message=str(exc))
        return host_schemas.Response(success=True, message="", data=data)

    async def api_save_cloud_mappings(
        self,
        request: SaveCloudMappingsRequest,
    ) -> host_schemas.Response[CloudMappingsData]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        try:
            mappings = await asyncio.to_thread(
                self._linked_cleanup.cloud_delete.save_mappings, request.mappings
            )
            await asyncio.to_thread(self._linked_cleanup.invalidate_mapping_cloud_tasks)
        except ValueError as exc:
            return host_schemas.Response(success=False, message=str(exc), data=self._cloud_mappings_data())
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存网盘目录对应失败：{type(exc).__name__}")
            return host_schemas.Response(success=False, message="保存网盘目录对应失败，请稍后重试", data=self._cloud_mappings_data())
        return host_schemas.Response(
            success=True,
            message="已保存网盘目录对应",
            data=CloudMappingsData(enabled=self._linked_cleanup.cloud_delete_enabled, mappings=mappings),
        )

    @eventmanager.register(EventType.TransferComplete)
    async def on_transfer_complete(self, event: Event) -> None:
        if self.is_clone or not self._enabled:
            return
        if not self._plexmatch.enabled and not self._transfer_refresh.enabled:
            return
        with self._state_lock:
            roots, dir_types = self._configured_roots, self._directory_media_types
        target = parse_transfer_complete(event.event_data, directory_media_types=dir_types)
        if target is None:
            return
        # 先写 .plexmatch 再排局部扫描；写盘出错只记日志，不阻塞后续刷新。
        if self._plexmatch.enabled:
            try:
                await asyncio.to_thread(
                    self._plexmatch.handle_transfer_target,
                    target,
                    configured_local_roots=roots,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 写入 .plexmatch 出错：{exc}")
        if self._transfer_refresh.enabled:
            self._transfer_refresh.enqueue_transfer_target(target)

    @eventmanager.register(EventType.SubscribeAdded)
    async def on_subscribe_added(self, event: Event) -> None:
        if self.is_clone or not self._enabled or not self._subscribe_backfill.enabled:
            return
        self._subscribe_backfill.enqueue_subscribe_added(event.event_data)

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
        if self._linked_cleanup.any_delete_enabled:
            await asyncio.to_thread(self._linked_cleanup.enqueue_history_deleted, event.event_data)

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
        """串行刷新全部已启用 Plex 的 `/identity` 标识与多目录概况；读完配置立即先发布快照消除空档。"""
        with self._refresh_lock:
            if should_stop():
                return self.get_status()
            ok, endpoints = self._sync_configured_servers()
            self._publish_context()
            if ok:
                for ep in endpoints:
                    if should_stop():
                        return self.get_status()
                    ident = self._client.fetch_server_identity(ep)
                    if should_stop():
                        return self.get_status()
                    with self._state_lock:
                        prev = self._servers.get(ep.name) or PlexServerStatus(name=ep.name, host=ep.host)
                    libraries, synced_at, lib_err = list(prev.libraries), prev.libraries_synced_at, None
                    if not (ep.host and ep.token):
                        lib_err = "Plex 地址或令牌未填写完整"
                    elif ident.server_id:
                        try:
                            libraries = self._client.fetch_libraries(ep)
                            synced_at = self._clock()
                        except PlexClientError as exc:
                            lib_err = str(exc)
                            logger.warning(f"Cirvel 读取 Plex「{ep.name}」媒体库列表失败：{exc}")
                    else:
                        lib_err = ident.error or "无法读取 Plex 身份标识"

                    if should_stop():
                        return self.get_status()
                    updated = PlexServerStatus(
                        name=ep.name,
                        host=ep.host,
                        server_id=ident.server_id or prev.server_id,
                        error=ident.error,
                        libraries=libraries,
                        libraries_synced_at=synced_at,
                        libraries_error=lib_err,
                    )
                    with self._state_lock:
                        self._servers[ep.name] = updated
                if should_stop():
                    return self.get_status()
                with self._state_lock:
                    self._initial_sync_done = True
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

    def _has_missing_server_identity(self) -> bool:
        with self._state_lock:
            return self._config_read_error or not self._initial_sync_done or any(s.server_id is None for s in self._servers.values())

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
                    if changed or self._has_missing_server_identity():
                        self.refresh_servers_and_libraries(should_stop=stop_event.is_set)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 检查宿主配置变化失败：{exc}")
            elif self._has_missing_server_identity() and (self._clock() - last_lib_retry_at) >= _PENDING_LIB_REFRESH_COOLDOWN_SECONDS:
                last_lib_retry_at = self._clock()
                try:
                    self.refresh_servers_and_libraries(should_stop=stop_event.is_set)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 补刷 Plex 身份失败：{exc}")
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

            if self._linked_cleanup.any_delete_enabled and self._linked_cleanup.has_pending_work():
                try:
                    self._linked_cleanup.process_pending(
                        should_stop=stop_event.is_set,
                        after_task=lambda: self._advance_delete_sync_step(stop_event),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 执行联动清理待办出错：{exc}")
            if stop_event.is_set():
                break

            if self._release_local.has_pending_jobs():
                try:
                    self._release_local.process_active_jobs(should_stop=stop_event.is_set)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 执行释放本地待办出错：{exc}")
            if stop_event.is_set():
                break

            tr_wait: Optional[float] = None
            if self._transfer_refresh.enabled and self._transfer_refresh.has_pending():
                with self._state_lock:
                    tr_servers = tuple(s.model_copy(deep=True) for s in self._servers.values())
                    tr_endpoints = dict(self._endpoints)
                    tr_roots = self._configured_roots
                try:
                    tr_wait = self._transfer_refresh.process_pending(
                        servers=tr_servers,
                        endpoints_by_name=tr_endpoints,
                        configured_local_roots=tr_roots,
                        should_stop=stop_event.is_set,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 执行整理后刷新 Plex 出错：{exc}")
            if stop_event.is_set():
                break

            sb_wait: Optional[float] = None
            if self._subscribe_backfill.enabled and self._subscribe_backfill.has_pending():
                with self._state_lock:
                    sb_servers = tuple(s.model_copy(deep=True) for s in self._servers.values())
                    sb_endpoints = dict(self._endpoints)
                try:
                    sb_wait = self._subscribe_backfill.process_pending(
                        servers=sb_servers,
                        endpoints_by_name=sb_endpoints,
                        should_stop=stop_event.is_set,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 执行订阅已有集数补录出错：{exc}")
            if stop_event.is_set():
                break

            if self._ingest_notify.has_pending():
                try:
                    self._ingest_notify.process_pending(should_stop=stop_event.is_set)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Cirvel 发送入库通知出错：{exc}")
            if stop_event.is_set():
                break

            wait_s = max(0.5, _CONFIG_CHECK_SECONDS - (self._clock() - last_cfg_at))
            if debounce_wait > 0.0:
                wait_s = min(wait_s, debounce_wait)
            elif summary is not None and summary.next_poll_seconds is not None:
                wait_s = min(wait_s, max(0.5, summary.next_poll_seconds))
            if tr_wait is not None:
                wait_s = min(wait_s, max(0.05, tr_wait))
            if sb_wait is not None:
                wait_s = min(wait_s, max(0.05, sb_wait))
            if self._linked_cleanup.any_delete_enabled:
                lc_wait = self._linked_cleanup.next_retry_wait_seconds()
                if lc_wait is not None:
                    wait_s = min(wait_s, max(0.5, lc_wait))
            if (rel_wait := self._release_local.next_wait_seconds()) is not None:
                wait_s = min(wait_s, max(0.5, rel_wait))
            wake_event.wait(timeout=wait_s)

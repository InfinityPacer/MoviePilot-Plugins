"""
Cirvel MoviePilot V3 插件主入口。

复用宿主 MediaServerHelper、get_service()（「清理」600s）、add_plugin_once_job 与 ChainBase；
PluginData 仅保留 runtime_state 与 activity_log 两个键。
"""

from __future__ import annotations

import asyncio
import json
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask, BackgroundTasks

from app import schemas as host_schemas
from app.chain.subscribe import SubscribeChain
from app.schemas.system import TransferDirectoryConf
from app.schemas.types import EventType, SystemConfigKey
from app.sdk.events import Event, eventmanager
from app.sdk.logging import logger
from app.sdk.notification import PluginNotificationType
from app.sdk.plugin import _PluginBase
from app.sdk.scheduler import add_plugin_once_job
from app.sdk.security import verify_token
from app.sdk.services import DownloaderHelper

from .cleanup import LocalCleanup
from .cloud import CloudCleaner, CloudStorage
from .delete_sync import DEFAULT_SETTLE_SECONDS, DeleteSync, MediaKind, supports_history_deleted_dest
from .library import (
    DEFAULT_DEBOUNCE_SECONDS,
    DEFAULT_VERIFY_DELAY_SECONDS,
    JOB_ID_SUBSCRIBE_BACKFILL,
    PlexMatch,
    SubscribeBackfill,
    TransferRefresh,
    parse_transfer_complete,
)
from .notify import (
    Notifier,
    build_card_activity,
    build_plugin_notification_types,
    extract_card,
    extract_library_new_stat_key,
)
from .plex_api import PlexApi, PlexServerEndpoint
from .release_local import JOB_ID_RELEASE_MANUAL, ReleaseLocal
from .schemas import (
    CirvelStatusData,
    CleanupTaskActionRequest,
    CloudMappingCandidatesData,
    CloudMappingPreviewData,
    CloudMappingPreviewRequest,
    DownloaderStatusItem,
    HostCompatStatus,
    IngestNotifyStatus,
    IntegrationEvent,
    PlexMatchBackfillSummary,
    PlexServerStatus,
    RecentCleanupActivity,
    ReleaseConfirmRequest,
    ReleaseKeepLocalRequest,
    ReleaseLocalStatus,
    ReleasePreviewData,
    ReleaseRestoreKeptRequest,
    ReleaseSearchItem,
)
from .store import (
    DEFAULT_PROTECTED_TAGS,
    DEFAULT_RELEASE_MIN_DAYS,
    StateStore,
    normalize_posix_path,
    normalize_skip_collections,
    parse_optional_int,
    parse_protected_tags,
)
from .subscriptions import SubscriptionApiError, SubscriptionService
from .torrents import DownloaderClient

_STATUS_REFRESH_TIMEOUT = 6.0
_MAX_HOOK_THUMB_BYTES = 512 * 1024
_MAX_JSON_BODY_BYTES = 1024 * 1024
_JOB_ID_CLEANUP_NOW = "cleanup_pending"
_NAV_ICON = (
    "svg:M17.37 6.24A7.87 7.87 0 1 0 17.37 17.76A0.92 0.92 0 0 0 16.11 16.41"
    "A6.03 6.03 0 1 1 16.11 7.59A0.92 0.92 0 0 0 17.37 6.24Z"
    "M16.72 12a1.38 1.38 0 1 0 2.76 0a1.38 1.38 0 1 0 -2.76 0Z"
)
_DEFAULT_CFG: dict[str, Any] = {
    "enabled": True,
    "sidebar_nav_enabled": True,
    "plugin_key": "",
    "transfer_refresh_enabled": True,
    "subscribe_backfill_enabled": True,
    "delete_cancel_subscribe_enabled": False,
    "plexmatch_enabled": False,
    "linked_cleanup_enabled": False,
    "cloud_delete_enabled": False,
    "cloud_strm_remove_enabled": False,
    "cloud_mappings": [],
    "release_local_enabled": False,
    "release_local_min_days": DEFAULT_RELEASE_MIN_DAYS,
    "release_local_include_unseeded": False,
    "release_local_skip_favorites": False,
    "release_local_skip_collections": [],
    "protected_tags": "H&R",
    "ingest_notify_enabled": False,
    "play_notify_enabled": False,
    "delete_notify_enabled": False,
    "alert_notify_enabled": False,
}


def require_admin(payload=Depends(verify_token)):
    if not payload.super_user:
        raise HTTPException(status_code=403, detail="用户权限不足")
    return payload


def _parse_hook_payload(payload: dict[str, Any]) -> tuple[str, str, Optional[str], str, Optional[IntegrationEvent]]:
    if not isinstance(et := payload.get("event"), str) or not (event_type := et.strip()):
        raise ValueError("missing event")
    srv = payload.get("Server")
    if not isinstance(srv, dict) or not isinstance(uid := srv.get("uuid"), str) or not (server_uuid := uid.strip()):
        raise ValueError("missing Server.uuid")
    srv_title = t.strip() or None if isinstance(t := srv.get("title"), str) else None
    extra = payload.get("Extra")
    if (
        not isinstance(extra, dict)
        or not isinstance(eid := extra.get("event_id"), str)
        or not (event_id := eid.strip())
    ):
        raise ValueError("missing Extra.event_id")
    if event_type != "media.deleted" or str(extra.get("kind") or "").strip().lower() == "deleted_card":
        return event_type, server_uuid, srv_title, event_id, None
    req_id = (r.strip() or None) if isinstance(r := extra.get("request_id"), str) else r
    try:
        ev = IntegrationEvent.model_validate(
            {
                "event_id": event_id,
                "type": event_type,
                "time": extra.get("time"),
                "request_id": req_id,
                "item": extra.get("item"),
                "deleted_parts": extra.get("deleted_parts") or [],
                "remaining_parts": extra.get("remaining_parts") or [],
            }
        )
    except Exception as exc:  # noqa: BLE001
        raise ValueError("invalid event") from exc
    return event_type, server_uuid, srv_title, event_id, ev


class Cirvel(_PluginBase):
    """Cirvel 联动插件，连接 Cirvel 协同打理 Plex 媒体库。"""

    plugin_name = "Cirvel"
    plugin_desc = "连接 Cirvel，协同打理你的 Plex 媒体库。"
    plugin_icon = "https://raw.githubusercontent.com/InfinityPacer/MoviePilot-Plugins/main/icons/cirvel.png"
    plugin_version = "0.1.4"
    plugin_author = "InfinityPacer"
    author_url = "https://github.com/InfinityPacer"
    plugin_config_prefix = "cirvel_"
    plugin_order = 5
    auth_level = 1

    def __init__(
        self,
        *,
        plex_api: Optional[PlexApi] = None,
        downloader_client: Optional[DownloaderClient] = None,
        cloud_storage: Optional[CloudStorage] = None,
        subscribe_chain_factory: Any = SubscribeChain,
        schedule_once_fn: Optional[Callable[[str, Callable[[], Any], str, float], bool]] = None,
        transfer_debounce_seconds: float = DEFAULT_DEBOUNCE_SECONDS,
        transfer_verify_delay_seconds: float = DEFAULT_VERIFY_DELAY_SECONDS,
        delete_sync_settle_seconds: float = DEFAULT_SETTLE_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        super().__init__()
        orig_chain_post = self.chain.post_message
        self.chain.post_message = lambda msg, *a, **kw: orig_chain_post(
            msg.model_copy(update={"link": None}) if getattr(msg, "link", None) else msg,
            *a,
            **kw,
        )
        self._clock, self._plex_api, self._schedule_once_override = clock, plex_api or PlexApi(), schedule_once_fn
        self._state_lock = threading.RLock()
        self._cfg: dict[str, Any] = dict(_DEFAULT_CFG)
        self._host_compat = HostCompatStatus(history_deleted_supported=False, message=None)
        self._servers_cache: list[PlexServerStatus] = []
        self._endpoints_cache: dict[str, PlexServerEndpoint] = {}
        self._servers_sig: Optional[tuple[tuple[str, str, str], ...]] = None

        self._store = StateStore(
            get_data=lambda k: self.get_data(k), save_data=lambda k, v: self.save_data(k, v), clock=self._clock
        )
        self._downloaders = downloader_client or DownloaderClient(
            remove_torrents_fn=lambda **kw: self.chain.remove_torrents(**kw),
        )
        self._notifier = Notifier(
            post_message_fn=lambda **kw: self.post_message(**kw),
            obtain_specific_image_fn=lambda **kw: self.chain.obtain_specific_image(**kw),
            plex_api=self._plex_api,
        )
        self._delete_sync = DeleteSync(
            plex_api=self._plex_api,
            store=self._store,
            servers_provider=self._get_servers,
            cached_servers_provider=self._get_cached_servers,
            roots_provider=self._get_directory_roots,
            schedule_once=self._schedule_once,
            clock=self._clock,
            settle_seconds=delete_sync_settle_seconds,
        )
        self._cleanup = LocalCleanup(
            store=self._store,
            downloaders=self._downloaders,
            delete_sync=self._delete_sync,
            roots_provider=self._get_cleanup_roots,
            media_roots_provider=lambda: self._get_directory_roots()[0],
            exclude_words_provider=self._get_exclude_words,
            poster_resolver=self._notifier.obtain_poster_url,
            clock=self._clock,
        )
        self._cloud = CloudCleaner(
            store=self._store,
            plex_api=self._plex_api,
            servers_provider=self._get_servers,
            storage=cloud_storage,
            poster_resolver=self._notifier.obtain_poster_url,
            clock=self._clock,
        )
        self._release = ReleaseLocal(
            store=self._store,
            plex_api=self._plex_api,
            downloaders=self._downloaders,
            cleanup=self._cleanup,
            notifier=self._notifier,
            servers_provider=self._get_servers,
            media_roots_provider=lambda: self._get_directory_roots()[0],
            download_roots_provider=self._get_cleanup_roots,
            schedule_once=self._schedule_once,
            clock=self._clock,
        )
        self._transfer_refresh = TransferRefresh(
            plex_api=self._plex_api,
            store=self._store,
            servers_provider=self._get_servers,
            roots_provider=lambda: self._get_directory_roots()[0],
            schedule_once=self._schedule_once,
            clock=self._clock,
            debounce_seconds=transfer_debounce_seconds,
            verify_delay_seconds=transfer_verify_delay_seconds,
        )
        self._subscribe_backfill = SubscribeBackfill(
            plex_api=self._plex_api,
            store=self._store,
            servers_provider=self._get_servers,
            subscribe_chain_factory=subscribe_chain_factory,
            clock=self._clock,
        )
        self._subscriptions = SubscriptionService(
            plex_api=self._plex_api,
            servers_provider=self._get_servers,
            subscribe_chain_factory=subscribe_chain_factory,
            schedule_once=self._schedule_once,
            post_message_fn=lambda **kw: self.post_message(**kw),
            best_version_filter_groups_provider=self._get_best_version_filter_groups,
        )
        self._plexmatch = PlexMatch(store=self._store, clock=self._clock)

    def _run_once_callback(self, callback: Callable[[], Any]) -> Any:
        # 宿主通过绑定方法的 __self__ 判断保存设置时保留任务、重载插件时移除旧任务。
        return callback()

    def _schedule_once(self, job_id: str, func: Callable[[], Any], name: str, delay_seconds: float = 0.0) -> bool:
        if self._schedule_once_override is not None:
            return bool(self._schedule_once_override(job_id, func, name, delay_seconds))
        try:
            return bool(
                add_plugin_once_job(
                    plugin_id=self.__class__.__name__,
                    job_id=job_id,
                    func=self._run_once_callback,
                    func_kwargs={"callback": func},
                    name=name,
                    delay_seconds=max(0.0, float(delay_seconds)),
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug(f"Cirvel 调度一次性任务 {job_id} 暂未就绪：{exc}")
            return False

    def _get_cached_servers(self) -> list[PlexServerStatus]:
        with self._state_lock:
            return [s.model_copy(deep=True) for s in self._servers_cache]

    def _get_servers(
        self, *, force_refresh: bool = False
    ) -> tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]:
        sig = self._plex_api.read_config_signature()
        sig_changed = False
        with self._state_lock:
            sig_changed = sig is not None and self._servers_sig is not None and sig != self._servers_sig
            if not force_refresh and not sig_changed and self._servers_cache:
                return [s.model_copy(deep=True) for s in self._servers_cache], dict(self._endpoints_cache)
        ok, statuses, endpoints = self._plex_api.discover_servers(force_http=force_refresh or sig_changed)
        if ok:
            with self._state_lock:
                self._servers_cache, self._endpoints_cache, self._servers_sig = statuses, endpoints, sig
        with self._state_lock:
            return [s.model_copy(deep=True) for s in self._servers_cache], dict(self._endpoints_cache)

    def _parse_directories(self) -> tuple[tuple[str, ...], tuple[str, ...], tuple[tuple[str, MediaKind], ...]]:
        m_roots, d_roots, dtypes = [], [], []
        try:
            for item in self.systemconfig.get(SystemConfigKey.Directories) or ():
                conf = item if isinstance(item, TransferDirectoryConf) else TransferDirectoryConf(**item)
                if (
                    conf.library_path
                    and (conf.library_storage or "local").strip() == "local"
                    and (n := normalize_posix_path(conf.library_path))
                ):
                    if n not in m_roots:
                        m_roots.append(n)
                    mt = str(conf.media_type or "").strip().lower()
                    if mt in {"电影", "movie"} and (n, "movie") not in dtypes:
                        dtypes.append((n, "movie"))
                    elif mt in {"电视剧", "show", "tv"} and (n, "show") not in dtypes:
                        dtypes.append((n, "show"))
                if (
                    conf.download_path
                    and (conf.storage or "local").strip() == "local"
                    and (dn := normalize_posix_path(conf.download_path))
                    and dn not in d_roots
                ):
                    d_roots.append(dn)
        except Exception:  # noqa: BLE001
            pass
        return tuple(m_roots), tuple(d_roots), tuple(dtypes)

    def _get_directory_roots(self) -> tuple[tuple[str, ...], tuple[tuple[str, MediaKind], ...]]:
        m_roots, _, dtypes = self._parse_directories()
        return m_roots, dtypes

    def _get_cleanup_roots(self) -> tuple[str, ...]:
        m_roots, d_roots, _ = self._parse_directories()
        dl_maps: list[str] = []
        try:
            for conf in DownloaderHelper().get_configs().values():
                for m in conf.path_mapping or ():
                    if (
                        isinstance(m, (list, tuple))
                        and m
                        and isinstance(m[0], str)
                        and m[0].strip().startswith("/")
                        and (nm := normalize_posix_path(m[0]))
                    ):
                        dl_maps.append(nm)
        except Exception:  # noqa: BLE001
            pass
        return tuple(dict.fromkeys((*m_roots, *d_roots, *dl_maps)))

    def _get_exclude_words(self) -> list[str]:
        try:
            raw = self.systemconfig.get(SystemConfigKey.TransferExcludeWords)
            return [str(w).strip() for w in raw if str(w or "").strip()] if isinstance(raw, list) else []
        except Exception:  # noqa: BLE001
            return []

    def _get_best_version_filter_groups(self) -> list[str]:
        try:
            raw = self.systemconfig.get(SystemConfigKey.BestVersionFilterRuleGroups)
            return [str(g).strip() for g in raw if str(g or "").strip()] if isinstance(raw, list) else []
        except Exception:  # noqa: BLE001
            return []

    def _configure_subsystems(self, enabled: bool, cfg: dict[str, Any], raw_tags: Any) -> None:
        self._cleanup.configure(
            enabled=enabled and cfg["linked_cleanup_enabled"], protected_tags=parse_protected_tags(raw_tags)
        )
        self._cloud.configure(
            delete_enabled=enabled and cfg["cloud_delete_enabled"],
            strm_remove_enabled=enabled and cfg["cloud_strm_remove_enabled"],
            raw_mappings=cfg["cloud_mappings"],
        )
        self._release.configure(
            enabled=enabled and cfg["release_local_enabled"],
            min_seeding_days=cfg["release_local_min_days"],
            include_unseeded=cfg["release_local_include_unseeded"],
            skip_favorites=cfg["release_local_skip_favorites"],
            skip_collections=cfg["release_local_skip_collections"],
            release_flag=cfg["release_local_enabled"],
        )
        self._transfer_refresh.configure(enabled=enabled and cfg["transfer_refresh_enabled"])
        self._subscribe_backfill.configure(enabled=enabled and cfg["subscribe_backfill_enabled"])
        self._subscriptions.configure(delete_cancel_enabled=enabled and cfg["delete_cancel_subscribe_enabled"])
        self._plexmatch.configure(enabled=enabled and cfg["plexmatch_enabled"])
        self._notifier.configure(
            ingest=enabled and cfg["ingest_notify_enabled"],
            play=enabled and cfg["play_notify_enabled"],
            delete=enabled and cfg["delete_notify_enabled"],
            alert=enabled and cfg["alert_notify_enabled"],
        )

    def init_plugin(self, config: Optional[Dict[str, Any]] = None) -> None:
        """生效配置；遵循 init_plugins(90) < init_scheduler(100) 启动顺序，不在冷启动期直接调用 add_plugin_once_job。"""
        self._delete_sync.stop()
        if self.is_clone:
            self._cfg = {**_DEFAULT_CFG, "enabled": False}
            self._configure_subsystems(False, self._cfg, DEFAULT_PROTECTED_TAGS)
            logger.warning("Cirvel 插件不支持分身，已停止当前分身实例")
            return

        src = dict(config) if isinstance(config, dict) else {}
        self._store.load()
        self._notifier.cleanup_temp_images()
        enabled = bool(src.get("enabled", True))
        try:
            min_days = max(0, min(365, int(src.get("release_local_min_days", DEFAULT_RELEASE_MIN_DAYS))))
        except (TypeError, ValueError):
            min_days = DEFAULT_RELEASE_MIN_DAYS
        raw_key = str(src.get("plugin_key") or "").strip()
        cand_key = secrets.token_hex(24) if (enabled and not raw_key) else raw_key
        mappings = [m.model_dump(mode="json") for m in self._cloud.normalize_mappings(src.get("cloud_mappings") or [])]
        skip_collections = normalize_skip_collections(src.get("release_local_skip_collections"))
        cfg = {
            **src,
            "enabled": enabled,
            "plugin_key": cand_key,
            "cloud_mappings": mappings,
            "release_local_min_days": min_days,
            "release_local_skip_collections": skip_collections,
            "protected_tags": src.get("protected_tags", "H&R"),
            **{
                k: bool(src.get(k, _DEFAULT_CFG[k]))
                for k in (
                    "sidebar_nav_enabled",
                    "transfer_refresh_enabled",
                    "subscribe_backfill_enabled",
                    "delete_cancel_subscribe_enabled",
                    "plexmatch_enabled",
                    "linked_cleanup_enabled",
                    "cloud_delete_enabled",
                    "cloud_strm_remove_enabled",
                    "release_local_enabled",
                    "release_local_include_unseeded",
                    "release_local_skip_favorites",
                    "ingest_notify_enabled",
                    "play_notify_enabled",
                    "delete_notify_enabled",
                    "alert_notify_enabled",
                )
            },
        }
        if cand_key != raw_key:
            try:
                if self.update_config(cfg) is False:
                    cfg["plugin_key"] = raw_key
            except Exception:  # noqa: BLE001
                cfg["plugin_key"] = raw_key
        with self._state_lock:
            self._cfg, self._servers_cache, self._endpoints_cache, self._servers_sig = cfg, [], {}, None
        self._release.invalidate_collections_cache()

        supported = supports_history_deleted_dest()
        self._host_compat = HostCompatStatus(
            history_deleted_supported=supported,
            message=None
            if supported
            else "当前 MoviePilot 版本较旧，暂不支持整理历史删除后的 STRM 保护，请升级到最新版本。",
        )
        self._configure_subsystems(enabled, cfg, src["protected_tags"] if "protected_tags" in src else None)
        if not (enabled and cfg["subscribe_backfill_enabled"]) and self._store.is_subscribe_backfill_done():
            self._store.set_subscribe_backfill_done(False)
        if enabled:
            self._delete_sync.start(active=supported)

    def get_state(self) -> bool:
        return not self.is_clone and bool(self._cfg["enabled"])

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        return []

    def get_service(self) -> List[Dict[str, Any]]:
        return (
            []
            if not self.get_state()
            else [
                {
                    "id": f"{self.__class__.__name__}.cleanup",
                    "name": "清理",
                    "trigger": "interval",
                    "func": self.run_periodic_cleanup,
                    "kwargs": {"seconds": 600},
                }
            ]
        )

    def run_periodic_cleanup(self) -> None:
        if not self.get_state():
            return
        steps = (
            self._delete_sync.process_pending_finisher,
            self._cleanup.process_due_jobs,
            self._cloud.process_due_jobs,
            self._release.process_due_jobs,
            lambda: self._release.run_cycle(trigger="scheduled"),
        )
        for fn in steps:
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 周期清理步骤出错：{exc}")
        if self._subscribe_backfill.enabled and not self._store.is_subscribe_backfill_done():
            try:
                self._subscribe_backfill.backfill_subscriptions(None)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 周期补订阅出错：{exc}")

    def _run_pending_cleanup_now(self) -> None:
        if self.get_state():
            self._cleanup.process_due_jobs()
            self._cloud.process_due_jobs()

    def get_notification_types(self) -> List[PluginNotificationType]:
        return build_plugin_notification_types()

    @staticmethod
    def get_render_mode() -> Tuple[str, str]:
        return "vue", "frontend/dist/assets"

    def get_sidebar_nav(self) -> List[Dict[str, Any]]:
        return (
            []
            if not (self.get_state() and bool(self._cfg.get("sidebar_nav_enabled", True)))
            else [
                {
                    "nav_key": "main",
                    "title": "Cirvel",
                    "icon": _NAV_ICON,
                    "section": "start",
                    "permission": "admin",
                    "order": 20,
                }
            ]
        )

    def get_dashboard(
        self, key: Optional[str] = None, user_agent: Optional[str] = None
    ) -> Optional[Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]]:
        return (
            None
            if not self.get_state()
            else ({"cols": 12, "sm": 12, "md": 8}, {"title": "Cirvel", "refresh": 60, "rows": 17, "border": False}, [])
        )

    def get_form(self) -> Tuple[Optional[List[Dict[str, Any]]], Dict[str, Any]]:
        with self._state_lock:
            return None, {**_DEFAULT_CFG, **self._cfg}

    def get_page(self) -> Optional[List[Dict[str, Any]]]:
        return None

    def stop_service(self) -> None:
        self._delete_sync.stop()
        self._notifier.cleanup_temp_images()

    def get_api(self) -> List[Dict[str, Any]]:
        admin = [Depends(require_admin)]
        anon = [
            ("/status", self.api_cirvel_status, ["POST"], "供 Cirvel 测试连接与查询功能开关状态"),
            ("/hook", self.api_cirvel_hook, ["POST"], "接收 Cirvel 推送的 Webhook 事件"),
            ("/subscriptions/query", self.api_cirvel_subscriptions_query, ["POST"], "批量查询作品订阅状态"),
            ("/subscriptions/action", self.api_cirvel_subscriptions_action, ["POST"], "执行通用订阅联动动作"),
            ("/episode-groups", self.api_cirvel_episode_groups, ["POST"], "汇总剧集 TMDB 剧集组映射"),
        ]
        admin_specs: list[tuple[str, Any, list[str], str, Any]] = [
            ("/status", self.api_get_status, ["GET"], "获取 Cirvel 插件状态", host_schemas.Response[CirvelStatusData]),
            (
                "/downloaders",
                self.api_get_downloaders,
                ["GET"],
                "获取已启用下载器在线状态",
                host_schemas.Response[list[DownloaderStatusItem]],
            ),
            (
                "/refresh",
                self.api_refresh,
                ["POST"],
                "刷新 Plex 身份与媒体库信息",
                host_schemas.Response[CirvelStatusData],
            ),
            (
                "/key/regenerate",
                self.api_regenerate_key,
                ["POST"],
                "重新生成 48 位插件密钥",
                host_schemas.Response[CirvelStatusData],
            ),
            (
                "/tasks/retry",
                self.api_retry_task,
                ["POST"],
                "立即重试指定待办任务",
                host_schemas.Response[CirvelStatusData],
            ),
            (
                "/tasks/ignore",
                self.api_ignore_task,
                ["POST"],
                "忽略指定待办任务或提示",
                host_schemas.Response[CirvelStatusData],
            ),
            (
                "/cloud-mappings/candidates",
                self.api_get_cloud_mapping_candidates,
                ["GET"],
                "获取 Plex 与网盘可选目录",
                host_schemas.Response[CloudMappingCandidatesData],
            ),
            (
                "/cloud-mappings/preview",
                self.api_preview_cloud_mapping,
                ["POST"],
                "单页试算网盘目录对应（只读）",
                host_schemas.Response[CloudMappingPreviewData],
            ),
            (
                "/release/preview",
                self.api_release_preview,
                ["GET"],
                "后台单实例异步只读预览",
                host_schemas.Response[ReleasePreviewData],
            ),
            (
                "/release/keep",
                self.api_release_keep,
                ["POST"],
                "立即保存保留本地条目",
                host_schemas.Response[ReleaseLocalStatus],
            ),
            (
                "/release/confirm",
                self.api_release_confirm,
                ["POST"],
                "确认释放清单并立即开跑",
                host_schemas.Response[ReleaseLocalStatus],
            ),
            (
                "/release/restore-kept",
                self.api_release_restore_kept,
                ["POST"],
                "恢复单条或全部保留本地",
                host_schemas.Response[ReleaseLocalStatus],
            ),
            (
                "/release/search",
                self.api_release_search,
                ["GET"],
                "搜索 Plex 本地库电影与父剧供加入保留本地",
                host_schemas.Response[list[ReleaseSearchItem]],
            ),
            (
                "/plexmatch/backfill",
                self.api_backfill_plexmatch,
                ["POST"],
                "补写 .plexmatch",
                host_schemas.Response[PlexMatchBackfillSummary],
            ),
            (
                "/notify/test",
                self.api_send_test_notification,
                ["POST"],
                "发送示例测试通知",
                host_schemas.Response[dict[str, str]],
            ),
        ]
        return [
            *({"path": p, "endpoint": ep, "methods": m, "allow_anonymous": True, "summary": s} for p, ep, m, s in anon),
            *(
                {
                    "path": p,
                    "endpoint": ep,
                    "methods": m,
                    "auth": "bear",
                    "dependencies": list(admin),
                    "summary": s,
                    "response_model": rm,
                }
                for p, ep, m, s, rm in admin_specs
            ),
        ]

    def _check_cirvel_auth(self, request: Request) -> Optional[JSONResponse]:
        if not self.get_state():
            return JSONResponse(status_code=404, content={"error": "plugin_disabled"})
        expected = str(self._cfg.get("plugin_key") or "")
        provided = (request.headers.get("X-Cirvel-Key") or "").strip()
        if not expected or not provided or not secrets.compare_digest(provided.encode(), expected.encode()):
            return JSONResponse(status_code=401, content={"error": "unauthorized"})
        return None

    async def _read_json_object(self, request: Request) -> tuple[Optional[dict[str, Any]], Optional[JSONResponse]]:
        try:
            body = await request.body()
            if len(body) > _MAX_JSON_BODY_BYTES:
                return None, JSONResponse(status_code=400, content={"error": "invalid_payload"})
            payload = json.loads(body.decode("utf-8")) if body else {}
        except Exception:  # noqa: BLE001
            return None, JSONResponse(status_code=400, content={"error": "invalid_payload"})
        if not isinstance(payload, dict):
            return None, JSONResponse(status_code=400, content={"error": "invalid_payload"})
        return payload, None

    async def api_cirvel_status(self, request: Request) -> JSONResponse:
        if err := self._check_cirvel_auth(request):
            return err
        payload, body_err = await self._read_json_object(request)
        if body_err is not None or payload is None:
            return body_err or JSONResponse(status_code=400, content={"error": "invalid_payload"})
        if (raw_u := payload.get("server_uuid")) is not None and not isinstance(raw_u, str):
            return JSONResponse(status_code=400, content={"error": "invalid_payload"})
        suid = (raw_u or "").strip()
        servers, _ = await asyncio.to_thread(self._get_servers, force_refresh=False)
        matched = next((s for s in servers if suid and s.server_id == suid), None)
        if suid and matched is None:
            fut = asyncio.get_running_loop().run_in_executor(None, lambda: self._get_servers(force_refresh=True))
            fut.add_done_callback(lambda f: None if f.cancelled() else f.exception())
            await asyncio.wait({fut}, timeout=_STATUS_REFRESH_TIMEOUT)
            servers = self._get_cached_servers()
            matched = next((s for s in servers if suid and s.server_id == suid), None)
        await asyncio.to_thread(
            self._store.record_contact, suid or None, matched.name if matched else None, force_persist=True
        )
        on = self.get_state()
        features = {
            k: bool(on and self._cfg[f"{k}_enabled"])
            for k in (
                "linked_cleanup",
                "cloud_delete",
                "cloud_strm_remove",
                "release_local",
                "delete_cancel_subscribe",
                "ingest_notify",
                "play_notify",
                "delete_notify",
                "alert_notify",
            )
        }
        return JSONResponse(
            status_code=200,
            content={
                "app": "moviepilot",
                "version": self.plugin_version,
                "server_known": matched is not None,
                "features": features,
            },
        )

    async def api_cirvel_subscriptions_query(self, request: Request) -> JSONResponse:
        if err := self._check_cirvel_auth(request):
            return err
        payload, body_err = await self._read_json_object(request)
        if body_err is not None or payload is None:
            return body_err or JSONResponse(status_code=400, content={"error": "invalid_payload"})
        try:
            data = await asyncio.to_thread(self._subscriptions.query_subscriptions, payload)
        except SubscriptionApiError as exc:
            content = {"error": exc.error, **({"message": exc.message} if exc.message else {})}
            return JSONResponse(status_code=exc.status_code, content=content)
        return JSONResponse(status_code=200, content=data)

    async def api_cirvel_subscriptions_action(self, request: Request) -> JSONResponse:
        if err := self._check_cirvel_auth(request):
            return err
        payload, body_err = await self._read_json_object(request)
        if body_err is not None or payload is None:
            return JSONResponse(status_code=400, content={"error": "invalid_payload", "message": "请求格式无效"})
        try:
            data = await asyncio.to_thread(self._subscriptions.execute_action, payload)
        except SubscriptionApiError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"error": exc.error, "message": exc.message or exc.error},
            )
        return JSONResponse(status_code=200, content=data)

    async def api_cirvel_episode_groups(self, request: Request) -> JSONResponse:
        if err := self._check_cirvel_auth(request):
            return err
        payload, body_err = await self._read_json_object(request)
        if body_err is not None or payload is None:
            return body_err or JSONResponse(status_code=400, content={"error": "invalid_payload"})
        data = await asyncio.to_thread(self._subscriptions.list_episode_groups)
        return JSONResponse(status_code=200, content=data)

    def _backfill_ingest_activity_media(
        self,
        act: RecentCleanupActivity,
        payload: Mapping[str, Any],
        card: Mapping[str, Any],
        extra: Mapping[str, Any],
        *,
        is_summary: bool,
    ) -> None:
        """应答后按同一活动编号补齐入库拼贴海报或横版剧照，失败不影响动态与通知。"""
        try:
            if is_summary:
                if sum_posters := self._notifier.obtain_summary_posters(extra, limit=4):
                    self._store.add_recent(act.model_copy(update={"posters": sum_posters}))
            elif fallback_bd := self._notifier.obtain_backdrop_url(payload, card):
                self._store.add_recent(act.model_copy(update={"backdrop": fallback_bd}))
        except Exception as exc:  # noqa: BLE001
            logger.debug(f"Cirvel 后台补齐入库图片失败：{exc}")

    async def api_cirvel_hook(self, request: Request) -> JSONResponse:
        if err := self._check_cirvel_auth(request):
            return err
        thumb_bytes: Optional[bytes] = None
        try:
            form = await request.form(max_part_size=4 * 1024 * 1024)
            raw_p = form.get("payload")
            if not isinstance(raw_p, str) or not isinstance(payload := json.loads(raw_p), dict):
                return JSONResponse(status_code=400, content={"error": "invalid_payload"})
            event_type, suid, stitle, eid, parsed_ev = _parse_hook_payload(payload)
            if (rt := form.get("thumb")) is not None and hasattr(rt, "read"):
                data = await rt.read()
                if isinstance(data, bytes) and 0 < len(data) <= _MAX_HOOK_THUMB_BYTES:
                    thumb_bytes = data
        except Exception:  # noqa: BLE001
            return JSONResponse(status_code=400, content={"error": "invalid_payload"})

        if self._store.is_hook_seen(suid, eid):
            return JSONResponse(status_code=200, content={"status": "accepted"})
        servers, endpoints = await asyncio.to_thread(self._get_servers, force_refresh=False)
        matched = next((s for s in servers if s.server_id == suid), None)
        srv_lbl, ep = (matched.name if matched else stitle), (endpoints.get(matched.name) if matched else None)
        await asyncio.to_thread(self._store.record_contact, suid, srv_lbl)
        extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
        meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
        ev_time = (
            float(extra["time"])
            if isinstance(extra.get("time"), (int, float))
            and not isinstance(extra.get("time"), bool)
            and extra["time"] > 0
            else float(self._clock())
        )

        is_deleted_card = (
            event_type == "media.deleted"
            and parsed_ev is None
            and str(extra.get("kind") or "").strip().lower() == "deleted_card"
        )
        if event_type in {"library.new", "media.play", "media.stop", "server.alert"} or is_deleted_card:
            card = extract_card(payload)
            should_deliver = False
            backfill_act: Optional[RecentCleanupActivity] = None
            backfill_summary = False
            if event_type == "library.new":
                if self._subscribe_backfill.enabled:
                    await asyncio.to_thread(self._subscribe_backfill.handle_library_new, payload)
                if self._release.enabled:
                    await asyncio.to_thread(self._release.notify_library_new, payload)
                if skey := extract_library_new_stat_key(payload):
                    await asyncio.to_thread(self._store.record_added_titles, [skey])
                if card is not None:
                    act = build_card_activity(
                        card,
                        event_id=eid,
                        completed_at=ev_time,
                        extra=extra,
                        year=parse_optional_int(meta.get("year")),
                    )
                    is_sum = (
                        str(card.get("kind") or "").strip().lower() == "summary"
                        or str(extra.get("kind") or "").strip().lower() == "summary"
                    )
                    await asyncio.to_thread(self._store.add_recent, act)
                    if is_sum and not act.posters:
                        backfill_act = act
                        backfill_summary = True
                    elif not is_sum and act.backdrop is None:
                        backfill_act = act
                    should_deliver = self._notifier.ingest_enabled
            elif event_type == "server.alert":
                # 故障事件先写入状态页动态，再按 alert_notify_enabled 决定是否推送消息
                if card is not None:
                    act = build_card_activity(card, event_id=eid, completed_at=ev_time, kind="server_alert")
                    await asyncio.to_thread(self._store.add_recent, act)
                    should_deliver = self._notifier.alert_enabled
            else:
                should_deliver = card is not None and self._notifier.is_event_enabled(event_type)
            # 状态页动态可能在上次请求时已写入。只有事件标记决定哪次请求在应答后发信与补图。
            try:
                claimed = await asyncio.to_thread(self._store.mark_hook_seen, suid, eid)
            except Exception:  # noqa: BLE001
                return JSONResponse(status_code=503, content={"error": "storage_unavailable"})
            bg = BackgroundTasks()
            if claimed and should_deliver:
                bg.add_task(
                    self._notifier.deliver_card,
                    event_type,
                    payload,
                    fallback_server=srv_lbl,
                    thumb_bytes=thumb_bytes,
                    endpoint=ep,
                )
            if claimed and backfill_act is not None and card is not None:
                bg.add_task(
                    self._backfill_ingest_activity_media,
                    backfill_act,
                    payload,
                    card,
                    extra,
                    is_summary=backfill_summary,
                )
            return JSONResponse(
                status_code=200,
                content={"status": "accepted"},
                background=bg if bg.tasks else None,
            )

        if event_type != "media.deleted" or parsed_ev is None:
            return JSONResponse(status_code=200, content={"status": "ignored", "reason": "unsupported_event"})
        if not (self._cleanup.enabled or self._cloud.delete_enabled or self._subscriptions.delete_cancel_enabled):
            return JSONResponse(status_code=200, content={"status": "ignored", "reason": "linked_cleanup_disabled"})
        jobs = [
            *self._cleanup.build_plex_delete_jobs(f"id:{suid}", parsed_ev),
            *self._cloud.build_forward_delete_jobs(f"id:{suid}", parsed_ev),
        ]
        try:
            claimed = await asyncio.to_thread(self._store.put_jobs, jobs, seen_hook=(suid, eid))
        except Exception:  # noqa: BLE001
            return JSONResponse(status_code=503, content={"error": "storage_unavailable"})
        if claimed and jobs:
            self._schedule_once(_JOB_ID_CLEANUP_NOW, self._run_pending_cleanup_now, "执行联动清理待办", 0.0)
        cancel_bg = (
            BackgroundTask(self._subscriptions.handle_plex_deleted_cancel, suid, parsed_ev)
            if (claimed and self._subscriptions.delete_cancel_enabled and not parsed_ev.remaining_parts)
            else None
        )
        return JSONResponse(status_code=200, content={"status": "accepted"}, background=cancel_bg)

    def get_status(self) -> CirvelStatusData:
        servers, endpoints = self._get_servers(force_refresh=False)
        lc = self._cleanup.get_status()
        extra_att = [*self._release.attention_items(), *self._cloud.attention_items()]
        if extra_att:
            lc = lc.model_copy(
                update={
                    "attention_items": sorted(
                        [*lc.attention_items, *extra_att],
                        key=lambda a: a.created_at,
                        reverse=True,
                    )
                }
            )
        return CirvelStatusData(
            plugin_version=self.plugin_version,
            enabled=bool(self._cfg["enabled"]),
            sidebar_nav_enabled=bool(self._cfg.get("sidebar_nav_enabled", True)),
            host_compat=self._host_compat.model_copy(deep=True),
            connection=self._store.get_connection(str(self._cfg.get("plugin_key") or "")),
            stats=self._store.get_stats(),
            servers=sorted(servers, key=lambda s: s.name),
            delete_sync=self._delete_sync.get_status(),
            linked_cleanup=lc,
            cloud_delete=self._cloud.get_status(),
            release_local=self._release.get_status(
                servers=servers, endpoints=endpoints, refresh_collections=self._release.enabled
            ),
            transfer_refresh=self._transfer_refresh.get_status(),
            subscribe_backfill=self._subscribe_backfill.get_status().model_copy(
                update={"delete_cancel_subscribe_enabled": self._subscriptions.delete_cancel_enabled}
            ),
            plexmatch=self._plexmatch.get_status(),
            ingest_notify=IngestNotifyStatus(
                enabled=self._notifier.ingest_enabled,
                play_enabled=self._notifier.play_enabled,
                delete_enabled=self._notifier.delete_enabled,
                alert_enabled=self._notifier.alert_enabled,
            ),
        )

    async def _admin_call(self, fn: Callable[[], Any], *, require_enabled: bool = False) -> host_schemas.Response[Any]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        if require_enabled and not self.get_state():
            return host_schemas.Response(success=False, message="插件未启用")
        try:
            return host_schemas.Response(success=True, message="", data=await asyncio.to_thread(fn))
        except ValueError as exc:
            return host_schemas.Response(success=False, message=str(exc))

    def api_get_status(self) -> host_schemas.Response[CirvelStatusData]:
        return host_schemas.Response(success=True, message="", data=self.get_status())

    async def api_get_downloaders(self) -> host_schemas.Response[list[DownloaderStatusItem]]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作", data=[])
        try:
            rows = await asyncio.to_thread(self._downloaders.list_statuses)
        except Exception:  # noqa: BLE001
            return host_schemas.Response(success=False, message="暂时读不到下载器状态", data=[])
        return host_schemas.Response(
            success=True, message="", data=[DownloaderStatusItem(name=n, type=t, online=o) for n, t, o in rows]
        )

    def api_refresh(self) -> host_schemas.Response[CirvelStatusData]:
        if not self.is_clone:
            self._get_servers(force_refresh=True)
            self._release.invalidate_collections_cache()
        return host_schemas.Response(success=True, message="已刷新", data=self.get_status())

    def api_regenerate_key(self) -> host_schemas.Response[CirvelStatusData]:
        if not self.get_state():
            return host_schemas.Response(success=False, message="插件未启用，无法更换密钥", data=self.get_status())
        cand = {**self._cfg, "plugin_key": secrets.token_hex(24)}
        try:
            if self.update_config(cand) is False:
                return host_schemas.Response(success=False, message="保存新密钥失败", data=self.get_status())
        except Exception:  # noqa: BLE001
            return host_schemas.Response(success=False, message="保存新密钥失败", data=self.get_status())
        self._cfg = cand
        return host_schemas.Response(success=True, message="已生成新密钥，旧密钥立即失效", data=self.get_status())

    def api_retry_task(self, request: CleanupTaskActionRequest) -> host_schemas.Response[CirvelStatusData]:
        if not self.get_state():
            return host_schemas.Response(success=False, message="插件未启用，无法重试", data=self.get_status())
        tid = request.task_id.strip()
        if tid in {
            "release_admin_required",
            "release_unsupported_server",
            "release_unclaimed",
            "release_secure_required",
        } or tid.startswith(("release_delete_forbidden:", "release_delete_readonly:")):
            self._get_servers(force_refresh=True)
            self._store.clear_attention(
                "release_admin_required",
                "release_unsupported_server",
                "release_unclaimed",
                "release_secure_required",
                tid,
            )
            self._release.reset_cooldown()
            self._schedule_once(
                JOB_ID_RELEASE_MANUAL,
                lambda: self._release.run_cycle(trigger="manual"),
                "重新核验并执行释放本地",
                0.0,
            )
            return host_schemas.Response(success=True, message="已刷新 Plex 配置并安排重新核验", data=self.get_status())
        if (job := self._store.retry_job_now(tid)) is not None:
            if job.kind == "release_cleanup":
                self._schedule_once(
                    job.job_id,
                    lambda jid=job.job_id: self._release.process_cleanup_job(jid, allow_resume_plex_delete=True),
                    "重试释放本地任务",
                    0.0,
                )
            elif job.kind.startswith("release_"):
                self._schedule_once(job.job_id, self._release.process_due_jobs, "重试待办", 0.0)
            else:
                self._schedule_once(_JOB_ID_CLEANUP_NOW, self._run_pending_cleanup_now, "重试待办", 0.0)
            return host_schemas.Response(success=True, message="已安排立即重试", data=self.get_status())
        ok = self._transfer_refresh.retry_attention(tid)
        return host_schemas.Response(
            success=ok, message="已安排立即重试" if ok else "未找到对应的待处理任务", data=self.get_status()
        )

    def api_ignore_task(self, request: CleanupTaskActionRequest) -> host_schemas.Response[CirvelStatusData]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作", data=self.get_status())
        ok = self._store.ignore_job_or_attention(request.task_id.strip())
        return host_schemas.Response(
            success=ok, message="已忽略该项" if ok else "未找到对应的待处理项", data=self.get_status()
        )

    async def api_get_cloud_mapping_candidates(
        self,
        plex_server: Optional[str] = None,
        plex_section_id: Optional[str] = None,
        plex_parent: Optional[str] = None,
        storage: Optional[str] = None,
        cloud_parent: Optional[str] = None,
    ) -> host_schemas.Response[CloudMappingCandidatesData]:
        return await self._admin_call(
            lambda: self._cloud.list_candidates(
                plex_server=plex_server,
                plex_section_id=plex_section_id,
                plex_parent=plex_parent,
                storage=storage,
                cloud_parent=cloud_parent,
            )
        )

    async def api_preview_cloud_mapping(
        self, request: CloudMappingPreviewRequest
    ) -> host_schemas.Response[CloudMappingPreviewData]:
        return await self._admin_call(lambda: self._cloud.preview_mapping(request))

    async def api_release_preview(
        self,
        min_seeding_days: Optional[int] = Query(default=None, ge=0, le=365),
        protected_tags: Optional[str] = Query(default=None),
        include_unseeded: Optional[bool] = Query(default=None),
        skip_favorites: Optional[bool] = Query(default=None),
        skip_collections: Optional[list[str]] = Query(default=None),
        cursor: Optional[str] = Query(default=None),
        limit: int = Query(default=500, ge=1, le=500),
    ) -> host_schemas.Response[ReleasePreviewData]:
        return await self._admin_call(
            lambda: self._release.get_preview(
                min_seeding_days=min_seeding_days,
                protected_tags=protected_tags,
                include_unseeded=include_unseeded,
                skip_favorites=skip_favorites,
                skip_collections=skip_collections,
                cursor=cursor,
                limit=limit,
            )
        )

    async def api_release_search(
        self,
        q: str = Query(default=""),
        limit: int = Query(default=20, ge=1, le=20),
    ) -> host_schemas.Response[list[ReleaseSearchItem]]:
        return await self._admin_call(lambda: self._release.search_local_works(q, limit=limit))

    async def api_release_keep(
        self, request: ReleaseKeepLocalRequest = Body(...)
    ) -> host_schemas.Response[ReleaseLocalStatus]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        data = await asyncio.to_thread(
            self._release.keep_local,
            items=request.items,
            unit_keys=request.unit_keys,
        )
        return host_schemas.Response(success=True, message="已设为保留本地", data=data)

    async def api_release_confirm(
        self, request: ReleaseConfirmRequest = Body(...)
    ) -> host_schemas.Response[ReleaseLocalStatus]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        try:
            data = await asyncio.to_thread(
                self._release.confirm_release,
                min_seeding_days=request.min_seeding_days,
                include_unseeded=request.include_unseeded,
                skip_favorites=request.skip_favorites,
                skip_collections=request.skip_collections,
                keep_local_unit_keys=request.keep_local_unit_keys,
            )
            return host_schemas.Response(success=True, message="已确认释放本地清单", data=data)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    async def api_release_restore_kept(
        self, request: Optional[ReleaseRestoreKeptRequest] = Body(default=None)
    ) -> host_schemas.Response[ReleaseLocalStatus]:
        if self.is_clone:
            return host_schemas.Response(success=False, message="不支持分身操作")
        cnt, st = await asyncio.to_thread(self._release.restore_kept, request.unit_keys if request else None)
        return host_schemas.Response(
            success=True, message=f"已恢复 {cnt} 项保留本地记录" if cnt else "当前没有可恢复的保留本地项", data=st
        )

    def api_backfill_plexmatch(self) -> host_schemas.Response[PlexMatchBackfillSummary]:
        if not self.get_state():
            return host_schemas.Response(
                success=False, message="插件未启用，无法补全 .plexmatch", data=PlexMatchBackfillSummary()
            )
        s = self._plexmatch.backfill_from_transfer_history(configured_local_roots=self._get_directory_roots()[0])
        return host_schemas.Response(
            success=True, message=f"已检查 {s.checked_dirs} 个目录，新写入 {s.written} 个、更新 {s.updated} 个", data=s
        )

    async def api_send_test_notification(self) -> host_schemas.Response[dict[str, str]]:
        if not self.get_state():
            return host_schemas.Response(success=False, message="插件未启用，无法发送测试通知", data={})
        sn = self._store.get_connection("").last_server_name or (
            self._servers_cache[0].name if self._servers_cache else None
        )
        try:
            title = await asyncio.to_thread(self._notifier.send_test, server_name=sn)
            return host_schemas.Response(success=True, message=f"已发送测试通知：{title}", data={"title": title})
        except Exception as exc:  # noqa: BLE001
            return host_schemas.Response(success=False, message=f"发送测试通知失败：{exc}", data={})

    @eventmanager.register(EventType.TransferComplete)
    async def on_transfer_complete(self, event: Event) -> None:
        if not self.get_state() or not (self._plexmatch.enabled or self._transfer_refresh.enabled):
            return
        roots, dtypes = self._get_directory_roots()
        if (target := parse_transfer_complete(event.event_data, directory_media_types=dtypes)) is None:
            return
        if self._plexmatch.enabled:
            try:
                await asyncio.to_thread(self._plexmatch.handle_transfer_target, target, configured_local_roots=roots)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 写入 .plexmatch 出错：{exc}")
        if self._transfer_refresh.enabled:
            self._transfer_refresh.enqueue_target(target)

    @eventmanager.register(EventType.SubscribeAdded)
    async def on_subscribe_added(self, event: Event) -> None:
        if not self.get_state() or not self._subscribe_backfill.enabled:
            return
        ed = event.event_data
        sid = parse_optional_int(
            ed.get("subscribe_id") if isinstance(ed, Mapping) else getattr(ed, "subscribe_id", None)
        )
        if sid and sid > 0:
            self._schedule_once(
                f"{JOB_ID_SUBSCRIBE_BACKFILL}_{sid}",
                lambda s=sid: self._subscribe_backfill.backfill_subscriptions([s]),
                "新订阅补集",
                0.0,
            )

    @eventmanager.register(EventType.DownloadDeleted)
    async def on_download_deleted(self, event: Event) -> None:
        if self.get_state() and self._cleanup.enabled:
            self._cleanup.record_download_deleted(event.event_data)

    @eventmanager.register(EventType.HistoryDeleted)
    async def on_history_deleted(self, event: Event) -> None:
        if not self.get_state():
            return
        if (
            self._host_compat.history_deleted_supported
            and (ex := self._delete_sync.fs_executor) is not None
            and (plan := self._delete_sync.plan_event(event.event_data)) is not None
        ):
            try:
                mkdir_res = await asyncio.get_running_loop().run_in_executor(ex, self._delete_sync.mkdir_for_plan, plan)
                await asyncio.to_thread(self._delete_sync.record_mkdir_result, plan, mkdir_res)
            except RuntimeError:
                pass
        sched = False
        if self._cleanup.enabled and await asyncio.to_thread(
            self._cleanup.enqueue_history_source_deleted, event.event_data
        ):
            sched = True
        if self._cloud.strm_remove_enabled and await asyncio.to_thread(
            self._cloud.enqueue_reverse_strm_remove, event.event_data
        ):
            sched = True
        if sched:
            self._schedule_once(_JOB_ID_CLEANUP_NOW, self._run_pending_cleanup_now, "执行联动清理待办", 0.0)

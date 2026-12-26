"""
Cirvel integration/v1 事件拉取骨架。

默认不启动；每次启用都从最新游标开始，首次取游标失败不落盘，boot_id 变化时从 0 重拉。
"""

from __future__ import annotations

import threading
from typing import Callable, Optional

from app.sdk.logging import logger

from .client import CirvelHttpClient, PlexClientError, PlexServerEndpoint
from .schemas import EventCursorStatus, EventPollingStatus, IntegrationEvent

EventConsumer = Callable[[str, list[IntegrationEvent]], None]


class IntegrationEventPoller:
    """管理 Cirvel 0.1.55+ 事件流拉取与游标持久化。"""

    DEFAULT_INTERVAL_SECONDS = 10
    DEFAULT_LIMIT = 100
    MAX_PAGES_PER_POLL = 50

    def __init__(
        self,
        *,
        client: CirvelHttpClient,
        save_cursors: Callable[[dict[str, dict]], None],
        interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
    ) -> None:
        self._client = client
        self._save_cursors = save_cursors
        self._interval_seconds = max(1, int(interval_seconds))
        self._lock = threading.RLock()
        self._persist_lock = threading.Lock()
        self._enabled = False
        self._cursors: dict[str, EventCursorStatus] = {}
        self._init_errors: dict[str, str] = {}
        self._consumers: list[EventConsumer] = []

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def interval_seconds(self) -> int:
        return self._interval_seconds

    def start(self) -> None:
        """从停用切到启用时清空旧游标，确保每次启用都从最新位置开始。"""
        need_clear = False
        with self._lock:
            if self._enabled:
                return
            self._enabled = True
            need_clear = bool(self._cursors)
            self._cursors.clear()
            self._init_errors.clear()
        if need_clear:
            self._persist({})

    def stop(self) -> None:
        """停止事件拉取；关停进程时保留磁盘游标，下次主动启用由 start() 重置。"""
        with self._lock:
            self._enabled = False

    def register_consumer(self, consumer: EventConsumer) -> None:
        with self._lock:
            if consumer not in self._consumers:
                self._consumers.append(consumer)

    def load_cursors(self, raw: object) -> None:
        loaded: dict[str, EventCursorStatus] = {}
        if isinstance(raw, dict):
            for key, value in raw.items():
                if isinstance(key, str) and isinstance(value, dict):
                    try:
                        loaded[key] = EventCursorStatus.model_validate(value)
                    except Exception:  # noqa: BLE001
                        continue
        with self._lock:
            self._cursors = loaded

    def get_status(self) -> EventPollingStatus:
        with self._lock:
            cursors = sorted(
                (item.model_copy(deep=True) for item in self._cursors.values()),
                key=lambda item: (item.server_name, item.server_key),
            )
            return EventPollingStatus(
                enabled=self._enabled,
                interval_seconds=self._interval_seconds,
                cursors=cursors,
                pending_errors=dict(self._init_errors),
            )

    @staticmethod
    def cursor_key(server_name: str, server_id: Optional[str]) -> str:
        if server_id and server_id.strip():
            return f"id:{server_id.strip()}"
        return f"name:{server_name}"

    def _persist(self, snapshot: Optional[dict[str, dict]] = None) -> None:
        with self._persist_lock:
            if snapshot is None:
                with self._lock:
                    snapshot = {k: v.model_dump(mode="json") for k, v in self._cursors.items()}
            try:
                self._save_cursors(snapshot)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 保存事件游标失败：{exc}")

    def _dispatch(self, server_key: str, events: list[IntegrationEvent]) -> None:
        with self._lock:
            consumers = list(self._consumers)
        for consumer in consumers:
            consumer(server_key, events)

    def poll_server(
        self,
        endpoint: PlexServerEndpoint,
        *,
        server_id: Optional[str] = None,
        limit: int = DEFAULT_LIMIT,
    ) -> list[IntegrationEvent]:
        """对单个 Cirvel 服务器拉取一次事件；取初始游标失败不落盘，稍后重试。"""
        key = self.cursor_key(endpoint.name, server_id)
        with self._lock:
            state = self._cursors.get(key)

        if state is None:
            try:
                info = self._client.fetch_integration_info(endpoint)
            except PlexClientError as exc:
                with self._lock:
                    self._init_errors[endpoint.name] = str(exc)
                return []
            resolved_id = info.server_id or server_id
            resolved_key = self.cursor_key(endpoint.name, resolved_id)
            initial = EventCursorStatus(
                server_key=resolved_key,
                server_name=endpoint.name,
                server_id=resolved_id,
                boot_id=info.boot_id,
                cursor=info.latest_cursor,
            )
            with self._lock:
                self._cursors[resolved_key] = initial
                self._init_errors.pop(endpoint.name, None)
            self._persist()
            return []

        collected: list[IntegrationEvent] = []
        boot_resets = 0

        for _ in range(self.MAX_PAGES_PER_POLL):
            try:
                page = self._client.fetch_integration_events(endpoint, after=state.cursor, limit=limit)
            except PlexClientError as exc:
                with self._lock:
                    if key in self._cursors:
                        self._cursors[key] = self._cursors[key].model_copy(
                            update={"server_name": endpoint.name, "last_error": str(exc)}
                        )
                return collected

            if state.boot_id and page.boot_id != state.boot_id:
                logger.warning(f"Cirvel 服务器「{endpoint.name}」已重启，事件游标重置为 0 重新拉取")
                state = state.model_copy(
                    update={
                        "server_name": endpoint.name,
                        "boot_id": page.boot_id,
                        "cursor": 0,
                        "truncated": False,
                        "notice": "Cirvel 最近重启过，重启前未同步的删除记录可能已遗漏，不会影响已有文件",
                        "last_error": None,
                    }
                )
                with self._lock:
                    self._cursors[key] = state
                self._persist()
                # 首次重启立即从 0 重拉；单轮连续重启则退出，绝不落穿消费旧游标页。
                if boot_resets == 0:
                    boot_resets += 1
                    continue
                break

            events = list(page.events)
            if events:
                try:
                    self._dispatch(key, events)
                except Exception as exc:  # noqa: BLE001
                    with self._lock:
                        if key in self._cursors:
                            self._cursors[key] = self._cursors[key].model_copy(
                                update={"server_name": endpoint.name, "last_error": f"处理删除事件时出错：{exc}"}
                            )
                    return collected
                collected.extend(events)
                new_cursor = max(ev.cursor for ev in events)
            else:
                new_cursor = page.latest_cursor if page.truncated else state.cursor

            new_notice = (
                "Cirvel 事件缓存发生遗漏，部分较早的删除记录未能同步，不会影响已有文件"
                if page.truncated
                else state.notice
            )
            changed = (
                new_cursor != state.cursor
                or page.boot_id != state.boot_id
                or page.truncated != state.truncated
                or new_notice != state.notice
                or state.server_name != endpoint.name
            )
            state = state.model_copy(
                update={
                    "server_name": endpoint.name,
                    "boot_id": page.boot_id,
                    "cursor": new_cursor,
                    "truncated": page.truncated,
                    "notice": new_notice,
                    "last_error": None,
                }
            )
            with self._lock:
                self._cursors[key] = state
            if changed:
                self._persist()

            if len(events) < limit or new_cursor >= page.latest_cursor:
                break

        return collected

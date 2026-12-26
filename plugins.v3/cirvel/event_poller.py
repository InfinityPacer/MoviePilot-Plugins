"""
Cirvel integration/v1 事件拉取骨架。

默认不启动；首次取游标失败不落盘，重启保留已存游标，主动关闭后再启用从最新位置开始，
boot_id 变化时从 0 重拉。
"""

from __future__ import annotations

import threading
from typing import Callable, Optional

from app.sdk.logging import logger

from .client import CirvelHttpClient, PlexClientError, PlexServerEndpoint
from .schemas import EventCursorStatus, EventPollingStatus, IntegrationEvent

EventConsumer = Callable[[str, list[IntegrationEvent]], None]


class PollInterruptedError(RuntimeError):
    """消费事件中途收到插件停机或重载信号时抛出，使游标停在安全位置且不记错误。"""


class IntegrationEventPoller:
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
        """启动或恢复事件拉取，保留已加载的持久化游标；无游标时再从最新位置起步。"""
        with self._lock:
            self._enabled = True

    def stop(self) -> None:
        """进程停机或重载时暂停拉取，不清空持久化游标。"""
        with self._lock:
            self._enabled = False

    def disable(self) -> None:
        """用户主动关闭事件拉取并清空已保存游标，下次重新启用时从最新位置开始。"""
        with self._lock:
            self._enabled = False
            need_clear = bool(self._cursors)
            self._cursors.clear()
            self._init_errors.clear()
        if need_clear:
            self._persist({})

    def prune_servers(self, active_names: set[str]) -> None:
        with self._lock:
            for stale in [name for name in self._init_errors if name not in active_names]:
                del self._init_errors[stale]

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
        return f"id:{server_id.strip()}" if server_id and server_id.strip() else f"name:{server_name}"

    def _find_state_locked(self, server_name: str, server_id: Optional[str]) -> tuple[str, Optional[EventCursorStatus]]:
        key = self.cursor_key(server_name, server_id)
        if key in self._cursors:
            return key, self._cursors[key]
        # 未传入 server_id 时按 server_name 找回先前按 id 存下的游标，避免反复重取 /info。
        if not (server_id and server_id.strip()):
            for existing_key, existing in self._cursors.items():
                if existing.server_name == server_name:
                    return existing_key, existing
        return key, None

    def _persist(self, snapshot: Optional[dict[str, dict]] = None) -> None:
        with self._persist_lock:
            if snapshot is None:
                with self._lock:
                    snapshot = {k: v.model_dump(mode="json") for k, v in self._cursors.items()}
            try:
                self._save_cursors(snapshot)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 保存事件游标失败：{exc}")

    def _set_cursor_error(self, key: str, server_name: str, error: str) -> None:
        with self._lock:
            if key in self._cursors:
                self._cursors[key] = self._cursors[key].model_copy(
                    update={"server_name": server_name, "last_error": error}
                )

    def poll_server(
        self,
        endpoint: PlexServerEndpoint,
        *,
        server_id: Optional[str] = None,
        limit: int = DEFAULT_LIMIT,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> list[IntegrationEvent]:
        """对单个 Cirvel 服务器拉取一次事件；首次取游标失败不落盘，稍后重试。"""
        if should_stop():
            return []
        with self._lock:
            key, state = self._find_state_locked(endpoint.name, server_id)

        if state is None:
            try:
                info = self._client.fetch_integration_info(endpoint)
            except PlexClientError as exc:
                with self._lock:
                    self._init_errors[endpoint.name] = str(exc)
                return []
            if should_stop():
                return []
            resolved_id = info.server_id or server_id
            resolved_key = self.cursor_key(endpoint.name, resolved_id)
            with self._lock:
                self._cursors[resolved_key] = EventCursorStatus(
                    server_key=resolved_key,
                    server_name=endpoint.name,
                    server_id=resolved_id,
                    boot_id=info.boot_id,
                    cursor=info.latest_cursor,
                )
                self._init_errors.pop(endpoint.name, None)
            self._persist()
            return []

        collected: list[IntegrationEvent] = []
        boot_resets = 0
        for _ in range(self.MAX_PAGES_PER_POLL):
            if should_stop():
                break
            try:
                page = self._client.fetch_integration_events(endpoint, after=state.cursor, limit=limit)
            except PlexClientError as exc:
                self._set_cursor_error(key, endpoint.name, str(exc))
                return collected
            if should_stop():
                break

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
                if boot_resets == 0:
                    boot_resets += 1
                    continue
                break

            events = list(page.events)
            if events:
                try:
                    with self._lock:
                        consumers = list(self._consumers)
                    for consumer in consumers:
                        consumer(key, events)
                except PollInterruptedError:
                    return collected
                except Exception as exc:  # noqa: BLE001
                    self._set_cursor_error(key, endpoint.name, f"处理删除事件时出错：{exc}")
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
            changed = (new_cursor, page.boot_id, page.truncated, new_notice, endpoint.name) != (
                state.cursor, state.boot_id, state.truncated, state.notice, state.server_name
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

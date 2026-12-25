"""
Cirvel integration/v1 事件拉取骨架。

默认不启动；提供每 10 秒轮询、boot_id 变化重置、truncated 标记记录、
游标持久化以及面向后续阶段的事件消费者回调接口。
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from app.sdk.logging import logger

from .client import CirvelHttpClient, PlexClientError, PlexServerEndpoint
from .schemas import EventCursorStatus, EventPollingStatus, IntegrationEvent

EventConsumer = Callable[[str, list[IntegrationEvent]], None]


class IntegrationEventPoller:
    """
    管理 Cirvel 0.1.55+ integration/v1 事件流拉取与游标持久化。
    """

    DEFAULT_INTERVAL_SECONDS = 10
    DEFAULT_LIMIT = 100
    MAX_PAGES_PER_POLL = 50

    def __init__(
        self,
        *,
        client: CirvelHttpClient,
        save_cursors: Callable[[dict[str, dict]], None],
        interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client = client
        self._save_cursors = save_cursors
        self._interval_seconds = max(1, int(interval_seconds))
        self._clock = clock
        self._lock = threading.RLock()
        self._enabled = False
        self._cursors: dict[str, EventCursorStatus] = {}
        self._consumers: list[EventConsumer] = []

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def interval_seconds(self) -> int:
        return self._interval_seconds

    def start(self) -> None:
        """
        标记允许事件拉取（需外部调度或后台循环按间隔驱动 poll_server）。
        """
        with self._lock:
            self._enabled = True

    def stop(self) -> None:
        """
        停止事件拉取。
        """
        with self._lock:
            self._enabled = False

    def register_consumer(self, consumer: EventConsumer) -> None:
        """
        注册事件消费者；同一回调不会重复添加。
        """
        with self._lock:
            if consumer not in self._consumers:
                self._consumers.append(consumer)

    def clear_consumers(self) -> None:
        """
        清空全部已注册消费者。
        """
        with self._lock:
            self._consumers.clear()

    def load_cursors(self, raw: object) -> None:
        """
        从插件数据恢复游标快照，忽略损坏条目。
        """
        loaded: dict[str, EventCursorStatus] = {}
        if isinstance(raw, dict):
            for key, value in raw.items():
                if not isinstance(key, str) or not isinstance(value, dict):
                    continue
                try:
                    item = EventCursorStatus.model_validate(value)
                except Exception:  # noqa: BLE001
                    continue
                loaded[key] = item
        with self._lock:
            self._cursors = loaded

    def dump_cursors(self) -> dict[str, dict]:
        """
        导出可写入插件数据的游标字典。
        """
        with self._lock:
            return {
                key: item.model_dump(mode="json")
                for key, item in self._cursors.items()
            }

    def get_status(self) -> EventPollingStatus:
        """
        返回脱敏的事件拉取状态摘要。
        """
        with self._lock:
            cursors = sorted(
                (item.model_copy(deep=True) for item in self._cursors.values()),
                key=lambda item: (item.server_name, item.server_key),
            )
            return EventPollingStatus(
                enabled=self._enabled,
                interval_seconds=self._interval_seconds,
                cursors=cursors,
            )

    @staticmethod
    def cursor_key(server_name: str, server_id: Optional[str]) -> str:
        """
        优先使用 Plex machineIdentifier 作为持久化游标键，缺失时退回配置名称。
        """
        if server_id and server_id.strip():
            return f"id:{server_id.strip()}"
        return f"name:{server_name}"

    def _persist_locked(self) -> None:
        snapshot = {
            key: item.model_dump(mode="json")
            for key, item in self._cursors.items()
        }
        try:
            self._save_cursors(snapshot)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存事件游标失败：{exc}")

    def _dispatch_events(self, server_key: str, events: list[IntegrationEvent]) -> None:
        if not events:
            return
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
        start_from_latest: bool = True,
    ) -> list[IntegrationEvent]:
        """
        对单个支持 integration/v1 的 Cirvel 服务器执行一轮拉取。

        首次未记录游标且 start_from_latest=True 时，从 /info 获取最新游标落盘而不补拉历史；
        拉取过程中若 boot_id 变化则按契约从 0 重新拉取，遇到 truncated 记录告警并继续消费当前缓冲。
        """
        key = self.cursor_key(endpoint.name, server_id)
        now = self._clock()

        with self._lock:
            state = self._cursors.get(key)
            if state is None and server_id:
                # 之前尚无 server_id 时可能按 name 存过游标，拿到 server_id 后平滑迁移。
                legacy = self._cursors.pop(f"name:{endpoint.name}", None)
                if legacy is not None:
                    state = legacy.model_copy(
                        update={"server_key": key, "server_id": server_id}
                    )
                    self._cursors[key] = state

        if state is None:
            try:
                info = self._client.fetch_integration_info(endpoint)
            except PlexClientError as exc:
                self._record_error(key, endpoint.name, server_id, str(exc), now)
                return []
            initial_cursor = info.latest_cursor if start_from_latest else 0
            resolved_server_id = info.server_id or server_id
            resolved_key = self.cursor_key(endpoint.name, resolved_server_id)
            state = EventCursorStatus(
                server_key=resolved_key,
                server_name=endpoint.name,
                server_id=resolved_server_id,
                boot_id=info.boot_id,
                cursor=initial_cursor,
                last_poll_at=now,
                last_error=None,
            )
            with self._lock:
                self._cursors[resolved_key] = state
                self._persist_locked()
            if start_from_latest:
                return []
            key = resolved_key

        collected: list[IntegrationEvent] = []
        boot_reset_done = False

        for _ in range(self.MAX_PAGES_PER_POLL):
            try:
                page = self._client.fetch_integration_events(
                    endpoint,
                    after=state.cursor,
                    limit=limit,
                )
            except PlexClientError as exc:
                self._record_error(key, endpoint.name, state.server_id or server_id, str(exc), self._clock())
                return collected

            poll_ts = self._clock()
            if state.boot_id and page.boot_id != state.boot_id:
                logger.warning(
                    f"Cirvel 服务器「{endpoint.name}」启动标识已变化（{state.boot_id} -> {page.boot_id}），"
                    "重启前未拉取的事件可能已丢失，游标重置为 0 重新拉取"
                )
                state = state.model_copy(
                    update={
                        "server_name": endpoint.name,
                        "boot_id": page.boot_id,
                        "cursor": 0,
                        "boot_change_count": state.boot_change_count + 1,
                        "last_boot_change_at": poll_ts,
                        "last_poll_at": poll_ts,
                        "last_error": None,
                    }
                )
                with self._lock:
                    self._cursors[key] = state
                    self._persist_locked()
                if not boot_reset_done:
                    boot_reset_done = True
                    continue

            truncated_count = state.truncated_count
            last_truncated_at = state.last_truncated_at
            if page.truncated:
                truncated_count += 1
                last_truncated_at = poll_ts
                logger.warning(
                    f"Cirvel 服务器「{endpoint.name}」事件缓冲发生截断（after={state.cursor}, latest={page.latest_cursor}），"
                    "中间可能存在遗漏事件"
                )

            events = list(page.events)
            if events:
                try:
                    self._dispatch_events(key, events)
                except Exception as exc:  # noqa: BLE001
                    self._record_error(
                        key,
                        endpoint.name,
                        state.server_id or server_id,
                        f"事件消费者处理失败：{exc}",
                        poll_ts,
                    )
                    return collected
                collected.extend(events)
                new_cursor = max(ev.cursor for ev in events)
                last_event_at = poll_ts
            else:
                new_cursor = page.latest_cursor if page.truncated else state.cursor
                last_event_at = state.last_event_at

            state = state.model_copy(
                update={
                    "server_name": endpoint.name,
                    "boot_id": page.boot_id,
                    "cursor": new_cursor,
                    "last_poll_at": poll_ts,
                    "last_event_at": last_event_at,
                    "truncated_count": truncated_count,
                    "last_truncated_at": last_truncated_at,
                    "last_error": None,
                }
            )
            with self._lock:
                self._cursors[key] = state
                self._persist_locked()

            if len(events) < limit or new_cursor >= page.latest_cursor:
                break

        return collected

    def _record_error(
        self,
        key: str,
        server_name: str,
        server_id: Optional[str],
        error: str,
        now: float,
    ) -> None:
        with self._lock:
            existing = self._cursors.get(key)
            if existing is None:
                self._cursors[key] = EventCursorStatus(
                    server_key=key,
                    server_name=server_name,
                    server_id=server_id,
                    last_poll_at=now,
                    last_error=error,
                )
            else:
                self._cursors[key] = existing.model_copy(
                    update={
                        "server_name": server_name,
                        "last_poll_at": now,
                        "last_error": error,
                    }
                )
            self._persist_locked()

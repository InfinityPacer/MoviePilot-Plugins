"""
Cirvel integration/v1 事件拉取骨架单测。

覆盖：默认不启动、首次取游标失败不落盘、停机重载保留游标、主动关闭后再启从最新开始、
server_id 为空不死循环重取 /info、boot_id 重置与双重启不落穿、无变化不写库与消费者异常不推进游标。
"""

from __future__ import annotations

from typing import Any

from app.plugins.cirvel.client import PlexClientError, PlexServerEndpoint
from app.plugins.cirvel.event_poller import IntegrationEventPoller
from app.plugins.cirvel.schemas import IntegrationEvent, IntegrationEventsPage, IntegrationInfo


class _FakeClient:
    def __init__(self) -> None:
        self.info_queue: list[IntegrationInfo | Exception] = []
        self.events_queue: list[IntegrationEventsPage | Exception] = []
        self.info_calls = 0
        self.events_calls: list[dict[str, Any]] = []

    def fetch_integration_info(self, _ep: PlexServerEndpoint) -> IntegrationInfo:
        self.info_calls += 1
        item = self.info_queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def fetch_integration_events(
        self,
        _ep: PlexServerEndpoint,
        *,
        after: int,
        limit: int = 100,
    ) -> IntegrationEventsPage:
        self.events_calls.append({"after": after, "limit": limit})
        item = self.events_queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _ev(cursor: int) -> IntegrationEvent:
    return IntegrationEvent(cursor=cursor, event_id=f"ev-{cursor}", type="media.deleted")


def test_default_stopped_and_initial_info_failure_does_not_persist_zero() -> None:
    client = _FakeClient()
    saves: list[dict[str, dict]] = []
    poller = IntegrationEventPoller(client=client, save_cursors=lambda p: saves.append(p))  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    assert poller.enabled is False
    assert poller.interval_seconds == 10

    client.info_queue.append(PlexClientError("暂时无法连接"))
    assert poller.poll_server(ep, server_id="srv-1") == []
    assert saves == []
    assert poller.get_status().cursors == []
    assert "MainCirvel" in poller.get_status().pending_errors

    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=42))
    assert poller.poll_server(ep, server_id="srv-1") == []
    assert len(saves) == 1
    assert poller.get_status().cursors[0].cursor == 42
    assert poller.get_status().pending_errors == {}
    assert client.events_calls == []


def test_disable_clears_cursor_while_stop_preserves_cursor_across_restart() -> None:
    client = _FakeClient()
    store: dict[str, Any] = {}
    poller = IntegrationEventPoller(client=client, save_cursors=lambda p: store.__setitem__("c", p))  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    poller.start()
    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=42))
    poller.poll_server(ep, server_id="srv-1")
    assert store["c"]["id:srv-1"]["cursor"] == 42

    # 进程停机（stop）后重建并走 load_cursors -> start()，游标必须保留在 42
    poller.stop()
    restarted = IntegrationEventPoller(client=client, save_cursors=lambda p: store.__setitem__("c", p))  # type: ignore[arg-type]
    restarted.load_cursors(store["c"])
    restarted.start()
    client.events_queue.append(IntegrationEventsPage(boot_id="b1", latest_cursor=43, truncated=False, events=[_ev(43)]))
    got = restarted.poll_server(ep, server_id="srv-1")
    assert [e.cursor for e in got] == [43]
    assert client.info_calls == 1
    assert client.events_calls[-1]["after"] == 42

    # 主动关闭（disable）后再启用：清空旧游标，从最新位置 55 开始
    restarted.disable()
    assert store["c"] == {}
    restarted.start()
    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=55))
    assert restarted.poll_server(ep, server_id="srv-1") == []
    assert restarted.get_status().cursors[0].cursor == 55


def test_empty_server_id_reuses_stored_cursor_instead_of_looping_info() -> None:
    client = _FakeClient()
    store: dict[str, Any] = {}
    poller = IntegrationEventPoller(client=client, save_cursors=lambda p: store.__setitem__("c", p))  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    poller.start()
    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=10))
    assert poller.poll_server(ep, server_id=None) == []
    assert client.info_calls == 1

    # 后续调用仍未传 server_id 时，必须命中已保存游标并拉取 /events，绝不能死循环再调 /info
    client.events_queue.append(IntegrationEventsPage(boot_id="b1", latest_cursor=11, truncated=False, events=[_ev(11)]))
    got = poller.poll_server(ep, server_id=None)
    assert [e.cursor for e in got] == [11]
    assert client.info_calls == 1
    assert client.events_calls == [{"after": 10, "limit": 100}]


def test_idle_poll_does_not_write_database_and_consumer_error_preserves_cursor() -> None:
    client = _FakeClient()
    saves: list[dict[str, dict]] = []
    poller = IntegrationEventPoller(client=client, save_cursors=lambda p: saves.append(p))  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=10))
    poller.poll_server(ep, server_id="srv-1")
    assert len(saves) == 1

    client.events_queue.append(IntegrationEventsPage(boot_id="b1", latest_cursor=10, truncated=False, events=[]))
    assert poller.poll_server(ep, server_id="srv-1") == []
    assert len(saves) == 1

    received: list[int] = []
    should_fail = {"v": True}

    def consumer(_key: str, events: list[IntegrationEvent]) -> None:
        if should_fail["v"]:
            raise RuntimeError("disk busy")
        received.extend(ev.cursor for ev in events)

    poller.register_consumer(consumer)
    client.events_queue.append(IntegrationEventsPage(boot_id="b1", latest_cursor=12, truncated=False, events=[_ev(11), _ev(12)]))
    assert poller.poll_server(ep, server_id="srv-1") == []
    assert poller.get_status().cursors[0].cursor == 10
    assert len(saves) == 1

    should_fail["v"] = False
    client.events_queue.append(IntegrationEventsPage(boot_id="b1", latest_cursor=12, truncated=False, events=[_ev(11), _ev(12)]))
    got = poller.poll_server(ep, server_id="srv-1")
    assert [ev.cursor for ev in got] == [11, 12]
    assert received == [11, 12]
    assert poller.get_status().cursors[0].cursor == 12
    assert len(saves) == 2


def test_boot_id_change_resets_to_zero_and_double_restart_does_not_fall_through() -> None:
    client = _FakeClient()
    poller = IntegrationEventPoller(client=client, save_cursors=lambda _: None)  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=30))
    poller.poll_server(ep, server_id="srv-1")

    client.events_queue.extend(
        [
            IntegrationEventsPage(boot_id="b2", latest_cursor=5, truncated=True, events=[]),
            IntegrationEventsPage(boot_id="b2", latest_cursor=1, truncated=False, events=[_ev(1)]),
        ]
    )
    got = poller.poll_server(ep, server_id="srv-1")
    assert [ev.cursor for ev in got] == [1]
    assert [c["after"] for c in client.events_calls] == [30, 0]

    # 单轮连续两次重启：直接退出并保持 cursor=0，绝不落穿消费旧游标页
    client.events_calls.clear()
    received: list[int] = []
    poller.register_consumer(lambda _k, evs: received.extend(e.cursor for e in evs))
    client.events_queue.extend(
        [
            IntegrationEventsPage(boot_id="b3", latest_cursor=20, truncated=False, events=[_ev(20)]),
            IntegrationEventsPage(boot_id="b4", latest_cursor=50, truncated=False, events=[_ev(50)]),
        ]
    )
    assert poller.poll_server(ep, server_id="srv-1") == []
    assert received == []
    assert poller.get_status().cursors[0].boot_id == "b4"
    assert poller.get_status().cursors[0].cursor == 0

    client.events_queue.append(IntegrationEventsPage(boot_id="b4", latest_cursor=2, truncated=False, events=[_ev(1), _ev(2)]))
    got3 = poller.poll_server(ep, server_id="srv-1")
    assert [ev.cursor for ev in got3] == [1, 2]
    assert client.events_calls[-1]["after"] == 0


def test_poll_server_stops_immediately_when_should_stop_is_set() -> None:
    client = _FakeClient()
    saves: list[dict[str, dict]] = []
    poller = IntegrationEventPoller(client=client, save_cursors=lambda p: saves.append(p))  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    # 停止标志已置位：不发任何请求也不落盘
    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=10))
    assert poller.poll_server(ep, server_id="srv-1", should_stop=lambda: True) == []
    assert client.info_calls == 0
    assert saves == []

    # 正常拿初始游标后，翻页中途置位停止标志：立即退出不再拉下一页
    assert poller.poll_server(ep, server_id="srv-1", should_stop=lambda: False) == []
    stop_flag = {"v": False}

    def stop_after_first_consumer(_key: str, _events: list[IntegrationEvent]) -> None:
        stop_flag["v"] = True

    poller.register_consumer(stop_after_first_consumer)
    client.events_queue.extend(
        [
            IntegrationEventsPage(boot_id="b1", latest_cursor=3, truncated=False, events=[_ev(11)]),
            IntegrationEventsPage(boot_id="b1", latest_cursor=3, truncated=False, events=[_ev(12)]),
        ]
    )
    got = poller.poll_server(ep, server_id="srv-1", limit=1, should_stop=lambda: stop_flag["v"])
    assert [e.cursor for e in got] == [11]
    assert len(client.events_calls) == 1

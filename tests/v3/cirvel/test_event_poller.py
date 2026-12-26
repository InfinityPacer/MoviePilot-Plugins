"""
Cirvel integration/v1 事件拉取骨架单测。

覆盖：默认不启动、首次取游标失败不落盘、每次启用从最新开始、boot_id 重置与双重启不落穿、
无变化不写库、消费者失败不推进游标与重启续拉。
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
        self.events_calls: list[dict[str, Any]] = []

    def fetch_integration_info(self, _ep: PlexServerEndpoint) -> IntegrationInfo:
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

    # 首次取 /info 失败：不落盘，不存 cursor=0。
    client.info_queue.append(PlexClientError("暂时无法连接"))
    assert poller.poll_server(ep, server_id="srv-1") == []
    assert saves == []
    assert poller.get_status().cursors == []
    assert "MainCirvel" in poller.get_status().pending_errors

    # 下一次取 /info 成功：直接记录最新游标 42，不消费 1..42。
    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=42))
    assert poller.poll_server(ep, server_id="srv-1") == []
    assert len(saves) == 1
    assert poller.get_status().cursors[0].cursor == 42
    assert poller.get_status().pending_errors == {}
    assert client.events_calls == []


def test_disable_then_reenable_starts_from_latest_cursor() -> None:
    client = _FakeClient()
    saves: list[dict[str, dict]] = []
    poller = IntegrationEventPoller(client=client, save_cursors=lambda p: saves.append(p))  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    poller.start()
    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=42))
    poller.poll_server(ep, server_id="srv-1")
    assert poller.get_status().cursors[0].cursor == 42

    # 停用后再启用：应清空旧游标，从最新位置 55 重新开始，不补消费 43..55。
    poller.stop()
    poller.start()
    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=55))
    assert poller.poll_server(ep, server_id="srv-1") == []
    assert poller.get_status().cursors[0].cursor == 55
    assert client.events_calls == []


def test_idle_poll_does_not_write_database_and_consumer_error_preserves_cursor() -> None:
    client = _FakeClient()
    saves: list[dict[str, dict]] = []
    poller = IntegrationEventPoller(client=client, save_cursors=lambda p: saves.append(p))  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=10))
    poller.poll_server(ep, server_id="srv-1")
    assert len(saves) == 1

    # 空拉取：不触发写库。
    client.events_queue.append(IntegrationEventsPage(boot_id="b1", latest_cursor=10, truncated=False, events=[]))
    assert poller.poll_server(ep, server_id="srv-1") == []
    assert len(saves) == 1

    # 消费者抛错：游标停在 10 不推进。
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

    # 消费者恢复：再次拉取 11、12 成功并写库。
    should_fail["v"] = False
    client.events_queue.append(IntegrationEventsPage(boot_id="b1", latest_cursor=12, truncated=False, events=[_ev(11), _ev(12)]))
    got = poller.poll_server(ep, server_id="srv-1")
    assert [ev.cursor for ev in got] == [11, 12]
    assert received == [11, 12]
    assert poller.get_status().cursors[0].cursor == 12
    assert len(saves) == 2


def test_boot_id_change_resets_to_zero_and_double_restart_does_not_fall_through() -> None:
    client = _FakeClient()
    saves: list[dict[str, dict]] = []
    poller = IntegrationEventPoller(client=client, save_cursors=lambda p: saves.append(p))  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=30))
    poller.poll_server(ep, server_id="srv-1")

    # 单次重启：b1 -> b2，重置为 0 后立刻以 after=0 重拉，消费事件 1。
    client.events_queue.extend(
        [
            IntegrationEventsPage(boot_id="b2", latest_cursor=5, truncated=True, events=[]),
            IntegrationEventsPage(boot_id="b2", latest_cursor=1, truncated=False, events=[_ev(1)]),
        ]
    )
    got = poller.poll_server(ep, server_id="srv-1")
    assert [ev.cursor for ev in got] == [1]
    assert [c["after"] for c in client.events_calls] == [30, 0]
    assert poller.get_status().cursors[0].boot_id == "b2"
    assert poller.get_status().cursors[0].cursor == 1

    # 单轮内连续两次重启：b2 -> b3（带旧游标），再重拉时又变 b4 且带事件 50。
    # 必须直接 break 并保持 cursor=0，绝不能落穿消费带旧 after 拉回的页！
    client.events_calls.clear()
    received: list[int] = []
    poller.register_consumer(lambda _k, evs: received.extend(e.cursor for e in evs))
    client.events_queue.extend(
        [
            IntegrationEventsPage(boot_id="b3", latest_cursor=20, truncated=False, events=[_ev(20)]),
            IntegrationEventsPage(boot_id="b4", latest_cursor=50, truncated=False, events=[_ev(50)]),
        ]
    )
    got2 = poller.poll_server(ep, server_id="srv-1")
    assert got2 == []
    assert received == []
    assert poller.get_status().cursors[0].boot_id == "b4"
    assert poller.get_status().cursors[0].cursor == 0

    # 下一轮从 after=0 干净消费。
    client.events_queue.append(IntegrationEventsPage(boot_id="b4", latest_cursor=2, truncated=False, events=[_ev(1), _ev(2)]))
    got3 = poller.poll_server(ep, server_id="srv-1")
    assert [ev.cursor for ev in got3] == [1, 2]
    assert client.events_calls[-1]["after"] == 0


def test_load_cursors_resumes_after_restart_and_records_truncation() -> None:
    client = _FakeClient()
    persisted: dict[str, dict] = {}
    poller = IntegrationEventPoller(client=client, save_cursors=lambda p: persisted.update(p))  # type: ignore[arg-type]
    ep = PlexServerEndpoint("MainCirvel", "http://127.0.0.1:32400", "tok")

    client.info_queue.append(IntegrationInfo(api_version=1, server_id="srv-1", boot_id="b1", latest_cursor=20))
    poller.poll_server(ep, server_id="srv-1")

    restarted = IntegrationEventPoller(client=client, save_cursors=lambda p: persisted.update(p))  # type: ignore[arg-type]
    restarted.load_cursors(persisted)
    client.events_queue.append(IntegrationEventsPage(boot_id="b1", latest_cursor=5000, truncated=True, events=[_ev(4999), _ev(5000)]))
    got = restarted.poll_server(ep, server_id="srv-1")
    assert [ev.cursor for ev in got] == [4999, 5000]
    cur = restarted.get_status().cursors[0]
    assert cur.cursor == 5000
    assert cur.truncated is True
    assert cur.notice and "遗漏" in cur.notice

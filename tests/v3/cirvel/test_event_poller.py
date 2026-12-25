"""
Cirvel integration/v1 事件拉取骨架单测：默认不启动、10 秒间隔、游标持久化、boot_id 变化与 truncated 处理。
"""

from __future__ import annotations

import httpx2

from app.plugins.cirvel.client import CirvelHttpClient, PlexServerEndpoint
from app.plugins.cirvel.event_poller import IntegrationEventPoller


def _sample_event(cursor: int, event_id: str) -> dict:
    return {
        "cursor": cursor,
        "event_id": event_id,
        "type": "media.deleted",
        "time": 1766700000 + cursor,
        "request_id": f"req-{cursor}",
        "item": {
            "type": "movie",
            "title": "Interstellar",
            "show_title": None,
            "year": 2014,
            "season": None,
            "episode": None,
            "guids": ["tmdb://157336"],
            "library_id": "5",
            "unknown_item_field": True,
        },
        "deleted_parts": [{"path": "/plex-media/hybrid/movies-local/Interstellar (2014)/Interstellar.mp4", "kind": "local", "size": 123}],
        "remaining_parts": [{"path": "/plex-media/hybrid/movies-strm/Interstellar (2014)/Interstellar.strm", "kind": "strm", "size": None}],
        "future_extra_field": "ignored",
    }


def test_poller_defaults_disabled_and_initializes_from_latest_without_backfill() -> None:
    saved_snapshots: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/cirvel/api/runtime/integration/v1/info":
            return httpx2.Response(
                200,
                json={
                    "api_version": 1,
                    "server_id": "srv-1",
                    "version": "0.1.55",
                    "boot_id": "boot-1",
                    "latest_cursor": 15,
                    "features": ["media.deleted"],
                },
            )
        raise AssertionError(f"首次初始化从最新位置开始不应立刻拉取历史事件：{request.url}")

    client = CirvelHttpClient(transport=httpx2.MockTransport(handler))
    poller = IntegrationEventPoller(client=client, save_cursors=lambda data: saved_snapshots.append(data))
    try:
        assert poller.enabled is False
        assert poller.interval_seconds == 10

        ep = PlexServerEndpoint(name="CirvelA", host="http://[::1]:32400", token="tok")
        events = poller.poll_server(ep, server_id="srv-1")
        assert events == []
        assert len(saved_snapshots) == 1
        assert saved_snapshots[-1]["id:srv-1"]["boot_id"] == "boot-1"
        assert saved_snapshots[-1]["id:srv-1"]["cursor"] == 15
    finally:
        client.close()


def test_poller_handles_boot_id_change_truncated_and_persists_cursor() -> None:
    persisted: dict = {}
    received: list[tuple[str, list[int]]] = []
    calls: list[tuple[str, str]] = []
    phase = {"step": 0}

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append((request.url.path, str(request.url.params)))
        if request.url.path == "/cirvel/api/runtime/integration/v1/info":
            return httpx2.Response(
                200,
                json={
                    "api_version": 1,
                    "server_id": "srv-1",
                    "version": "0.1.55",
                    "boot_id": "boot-1",
                    "latest_cursor": 10,
                    "features": ["media.deleted"],
                },
            )
        if request.url.path == "/cirvel/api/runtime/integration/v1/events":
            after = int(request.url.params["after"])
            if phase["step"] == 1:
                # 正常增量两事件。
                assert after == 10
                return httpx2.Response(
                    200,
                    json={
                        "boot_id": "boot-1",
                        "latest_cursor": 12,
                        "truncated": False,
                        "events": [_sample_event(11, "e11"), _sample_event(12, "e12")],
                    },
                )
            if phase["step"] == 2:
                # 发生截断：仍返回最早存活事件并标记 truncated=True。
                assert after == 12
                return httpx2.Response(
                    200,
                    json={
                        "boot_id": "boot-1",
                        "latest_cursor": 500,
                        "truncated": True,
                        "events": [_sample_event(500, "e500")],
                    },
                )
            if phase["step"] == 3:
                # Cirvel 重启：boot_id 变为 boot-2，首次带旧游标 500 返回新 boot_id，随后必须带 after=0 重拉。
                if after == 500:
                    return httpx2.Response(
                        200,
                        json={
                            "boot_id": "boot-2",
                            "latest_cursor": 2,
                            "truncated": True,
                            "events": [],
                        },
                    )
                assert after == 0
                return httpx2.Response(
                    200,
                    json={
                        "boot_id": "boot-2",
                        "latest_cursor": 2,
                        "truncated": False,
                        "events": [_sample_event(1, "b2-e1"), _sample_event(2, "b2-e2")],
                    },
                )
        return httpx2.Response(404)

    client = CirvelHttpClient(transport=httpx2.MockTransport(handler))
    poller = IntegrationEventPoller(client=client, save_cursors=lambda data: persisted.update(data))
    poller.register_consumer(lambda key, evs: received.append((key, [e.cursor for e in evs])))
    ep = PlexServerEndpoint(name="CirvelA", host="http://[::1]:32400", token="tok")
    try:
        # 1. 初始化游标到 10。
        assert poller.poll_server(ep, server_id="srv-1") == []

        # 2. 正常增量拉取 11, 12。
        phase["step"] = 1
        got1 = poller.poll_server(ep, server_id="srv-1")
        assert [e.cursor for e in got1] == [11, 12]
        assert persisted["id:srv-1"]["cursor"] == 12

        # 3. 截断拉取。
        phase["step"] = 2
        got2 = poller.poll_server(ep, server_id="srv-1")
        assert [e.cursor for e in got2] == [500]
        assert persisted["id:srv-1"]["cursor"] == 500
        assert persisted["id:srv-1"]["truncated_count"] == 1

        # 4. 重建 poller 模拟 MoviePilot 重启，恢复游标后遇 boot_id 变化自动从 0 拉取。
        poller2 = IntegrationEventPoller(client=client, save_cursors=lambda data: persisted.update(data))
        poller2.load_cursors(persisted)
        poller2.register_consumer(lambda key, evs: received.append((key, [e.cursor for e in evs])))

        phase["step"] = 3
        got3 = poller2.poll_server(ep, server_id="srv-1")
        assert [e.cursor for e in got3] == [1, 2]
        status = poller2.get_status()
        assert len(status.cursors) == 1
        cur = status.cursors[0]
        assert cur.boot_id == "boot-2"
        assert cur.cursor == 2
        assert cur.boot_change_count == 1
        assert cur.truncated_count == 1
        assert received == [
            ("id:srv-1", [11, 12]),
            ("id:srv-1", [500]),
            ("id:srv-1", [1, 2]),
        ]
    finally:
        client.close()


def test_poller_does_not_advance_cursor_when_consumer_raises() -> None:
    persisted: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/cirvel/api/runtime/integration/v1/events":
            return httpx2.Response(
                200,
                json={"boot_id": "boot-1", "latest_cursor": 5, "truncated": False, "events": [_sample_event(5, "e5")]},
            )
        return httpx2.Response(404)

    client = CirvelHttpClient(transport=httpx2.MockTransport(handler))
    poller = IntegrationEventPoller(client=client, save_cursors=lambda data: persisted.update(data))
    poller.load_cursors(
        {
            "id:srv-1": {
                "server_key": "id:srv-1",
                "server_name": "CirvelA",
                "server_id": "srv-1",
                "boot_id": "boot-1",
                "cursor": 4,
            }
        }
    )

    def broken_consumer(_key, _events) -> None:
        raise RuntimeError("boom")

    poller.register_consumer(broken_consumer)
    try:
        ep = PlexServerEndpoint(name="CirvelA", host="http://[::1]:32400", token="tok")
        got = poller.poll_server(ep, server_id="srv-1")
        assert got == []
        assert persisted["id:srv-1"]["cursor"] == 4
        assert "boom" in (persisted["id:srv-1"]["last_error"] or "")
    finally:
        client.close()

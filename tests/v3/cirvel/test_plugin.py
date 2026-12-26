"""
Cirvel 插件端到端单测：从宿主 eventmanager 派发进入，验证开箱即用、异步线程隔离、
全程不调用条目详情接口、状态页通俗文案与错误显示、单套定时任务、重载不留双线程及 Plex 离线恢复。
"""

from __future__ import annotations

import asyncio
import inspect
import json
import threading
import time
from pathlib import Path
from typing import Any, Callable
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import requests
from requests.adapters import BaseAdapter

from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.client import CirvelHttpClient
from app.runtime.event.binding import EventHandlerBinding
from app.runtime.loop import main_loop_registry
from app.schemas.event import HistoryDeletedEventData
from app.schemas.system import MediaServerConf, TransferDirectoryConf
from app.schemas.types import EventType, SystemConfigKey
from app.sdk.events import eventmanager


class _FakeAdapter(BaseAdapter):
    def __init__(self, handler: Callable[[str, str, dict[str, str], dict[str, Any]], tuple[int, Any]]) -> None:
        super().__init__()
        self._handler = handler
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        parts = urlsplit(request.url or "")
        query = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(parts.query).items()}
        self.calls.append((parts.hostname or "", parts.path, query))
        status, body = self._handler(parts.hostname or "", parts.path, dict(request.headers), query)
        resp = requests.Response()
        resp.status_code = status
        resp.url = request.url or ""
        resp._content = json.dumps(body, ensure_ascii=False).encode("utf-8") if isinstance(body, (dict, list)) else str(body).encode("utf-8")
        return resp

    def close(self) -> None:
        pass


def _make_plugin(
    handler: Callable[[str, str, dict[str, str], dict[str, Any]], tuple[int, Any]],
) -> tuple[Cirvel, _FakeAdapter, dict[str, Any]]:
    adapter = _FakeAdapter(handler)

    def factory() -> requests.Session:
        session = requests.Session()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    store: dict[str, Any] = {}
    plugin = Cirvel(http_client=CirvelHttpClient(session_factory=factory))
    plugin.save_data = lambda key, val, plugin_id=None: store.__setitem__(key, val)
    plugin.get_data = lambda key=None, plugin_id=None: store.get(key) if key else dict(store)
    return plugin, adapter, store


def _wait_until(pred: Callable[[], bool], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.03)
    return False


def _start_event_bus(plugin: Cirvel, resolver_name: str):
    loop = asyncio.new_event_loop()
    loop_ready = threading.Event()
    owner_box: list[object] = []

    def run_loop() -> None:
        asyncio.set_event_loop(loop)
        owner_box.append(main_loop_registry.register(loop))
        loop_ready.set()
        loop.run_forever()

    thread = threading.Thread(target=run_loop, daemon=True)
    thread.start()
    assert loop_ready.wait(timeout=2.0)

    eventmanager.register_handler_instance_resolver(
        resolver_name,
        lambda owner_cls: EventHandlerBinding(instance=plugin, owner_name="Cirvel")
        if owner_cls is Cirvel
        else None,
    )
    eventmanager.start()

    def stop_bus() -> None:
        eventmanager.unregister_handler_instance_resolver(resolver_name)
        eventmanager.stop()
        if owner_box:
            main_loop_registry.release(owner_box[0])
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=2.0)
        loop.close()

    return stop_bus


def test_out_of_box_multi_plex_status_page_errors_and_plain_language() -> None:
    def handler(host: str, path: str, _headers: dict[str, str], _query: dict[str, Any]):
        if host == "plex-ok":
            if path == "/identity":
                return 200, {"MediaContainer": {"machineIdentifier": "id-ok"}}
            if path == "/library/sections":
                return 200, {
                    "MediaContainer": {
                        "Directory": [
                            {"key": "5", "title": "Hybrid", "type": "movie", "Location": [{"path": "/a"}, {"path": "/b"}]}
                        ]
                    }
                }
            return 404, {}
        if host == "plex-bad-sections":
            if path == "/cirvel/health":
                return 200, {"status": "ok"}
            if path == "/identity":
                return 200, {"MediaContainer": {"machineIdentifier": "id-bad"}}
            if path == "/library/sections":
                return 401, {}
            return 404, {}
        return 404, {}

    plugin, _adapter, _store = _make_plugin(handler)
    ms_configs = {
        "OfficialPlex": MediaServerConf(
            name="OfficialPlex",
            type="plex",
            enabled=True,
            config={"host": "http://plex-ok:32400/web?X-Plex-Token=URL_SECRET", "token": "SECRET_1"},
        ),
        "LegacyCirvel": MediaServerConf(
            name="LegacyCirvel",
            type="plex",
            enabled=True,
            config={"host": "http://plex-bad-sections:32400", "token": "SECRET_2"},
        ),
        "EmbyIgnored": MediaServerConf(
            name="EmbyIgnored",
            type="emby",
            enabled=True,
            config={"host": "http://emby:8096", "apikey": "k"},
        ),
    }

    with (
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch("app.plugins.cirvel.StorageHelper") as mock_st,
    ):
        mock_ms.return_value.get_configs.return_value = ms_configs
        mock_st.return_value.get_storagies.return_value = []
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin(None)
        try:
            form, defaults = plugin.get_form()
            assert defaults == {"enabled": True}
            assert "manual_mappings" not in str(form)
            assert "token" not in str(form).lower()

            services = plugin.get_service()
            assert len(services) == 1
            assert services[0]["kwargs"] == {"hours": 1}

            resp = plugin.api_refresh()
            assert resp.success is True and resp.data is not None
            raw_json = resp.model_dump_json()
            assert "SECRET_1" not in raw_json
            assert "SECRET_2" not in raw_json
            assert "URL_SECRET" not in raw_json

            by_name = {s.name: s for s in resp.data.servers}
            assert set(by_name) == {"OfficialPlex", "LegacyCirvel"}
            assert by_name["OfficialPlex"].host == "http://plex-ok:32400"
            assert by_name["OfficialPlex"].kind == "official_plex"
            assert by_name["LegacyCirvel"].kind == "cirvel_legacy"
            assert by_name["LegacyCirvel"].libraries_error is not None

            page_text = "\n".join(el["props"]["text"] for el in plugin.get_page())
            assert "LegacyCirvel" in page_text
            assert "令牌" in page_text
            for forbidden in ("脱钩", "not_found_locally", "HistoryDeletedEventData", "stuck_cleanups", "boot_id", "；", ";"):
                assert forbidden not in page_text
        finally:
            plugin.stop_service()


def test_real_eventmanager_dispatch_protects_and_cleans_using_plex_path(tmp_path: Path) -> None:
    """从宿主 eventmanager.send_event 派发进入，验证异步入口、专属单线程、Plex 路径与零详情请求。"""
    assert inspect.iscoroutinefunction(Cirvel.on_history_deleted)

    mp_movies = tmp_path / "mp-mount" / "movies"
    mp_movies.mkdir(parents=True)
    deleted_dir = mp_movies / "Inception (2010)"

    state = {"active": True}

    def handler(_host: str, path: str, _headers: dict[str, str], query: dict[str, Any]):
        assert not path.startswith("/library/metadata/"), f"禁止调用条目详情接口：{path}"
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "id-1"}}
        if path == "/library/sections":
            return 200, {
                "MediaContainer": {
                    "Directory": [
                        {
                            "key": "5",
                            "title": "Hybrid Movies",
                            "type": "movie",
                            "Location": [{"path": "/plex-mount/local"}, {"path": "/plex-mount/strm"}],
                        }
                    ]
                }
            }
        if path == "/library/sections/5/all":
            media_list = [{"id": 2, "Part": [{"file": "/plex-mount/strm/Inception (2010)/Inception (2010).strm"}]}]
            if state["active"]:
                media_list.insert(0, {"id": 1, "Part": [{"file": "/plex-mount/local/Inception (2010)/Inception (2010).mp4"}]})
            meta = [{"ratingKey": "42", "Media": media_list}]
            if "id" in query:
                wanted = set(str(query["id"]).split(","))
                meta = [item for item in meta if item["ratingKey"] in wanted]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if path == "/library/sections/5/refresh":
            if query.get("path") == "/plex-mount/local/Inception (2010)":
                state["active"] = False
            return 200, {}
        return 404, {}

    plugin, adapter, _store = _make_plugin(handler)
    ms_configs = {
        "LabPlex": MediaServerConf(
            name="LabPlex",
            type="plex",
            enabled=True,
            config={"host": "http://127.0.0.1:32400", "token": "tok"},
        )
    }
    stop_bus = _start_event_bus(plugin, "test-cirvel-instance")

    with (
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch("app.plugins.cirvel.StorageHelper") as mock_st,
    ):
        mock_ms.return_value.get_configs.return_value = ms_configs
        mock_st.return_value.get_storagies.return_value = []
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.side_effect = lambda key: (
            [TransferDirectoryConf(library_storage="local", library_path=str(mp_movies)).model_dump()]
            if key == SystemConfigKey.Directories
            else []
        )

        plugin.init_plugin({"enabled": True})
        try:
            assert _wait_until(lambda: bool(plugin.get_status().servers and plugin.get_status().servers[0].libraries_synced_at))

            observed_threads: list[str] = []
            orig_exec = plugin.delete_sync_manager.execute_plan_on_fs_thread

            def spy_exec(plan):
                observed_threads.append(threading.current_thread().name)
                return orig_exec(plan)

            plugin.delete_sync_manager.execute_plan_on_fs_thread = spy_exec

            eventmanager.send_event(
                EventType.HistoryDeleted,
                HistoryDeletedEventData(
                    history_id=7,
                    dest=str(deleted_dir / "Inception (2010).mp4"),
                    dest_storage="local",
                    delete_destination=True,
                    destination_status="deleted",
                ),
            )
            assert _wait_until(lambda: len(observed_threads) == 1, timeout=5.0)
            assert observed_threads[0].startswith("cirvel-fs")

            assert _wait_until(
                lambda: any(
                    p == "/library/sections/5/refresh" and q.get("path") == "/plex-mount/local/Inception (2010)"
                    for _h, p, q in adapter.calls
                ),
                timeout=5.0,
            )
            assert _wait_until(
                lambda: not deleted_dir.exists() and plugin.get_status().delete_sync.pending_cleanups == [],
                timeout=5.0,
            )
            assert mp_movies.is_dir()
            assert not any(p.startswith("/library/metadata/") for _h, p, _q in adapter.calls)
            assert any(p == "/library/sections/5/all" and q.get("id") == "42" for _h, p, q in adapter.calls)
        finally:
            plugin.stop_service()
            stop_bus()


def test_eventmanager_plex_offline_then_recovers_and_slow_db_does_not_block(tmp_path: Path) -> None:
    """Plex 停着时经 eventmanager 删除并遇到慢数据库写入：不阻塞补目录，Plex 恢复后自动扫描并清理。"""
    mp_movies = tmp_path / "mp-mount" / "movies"
    mp_movies.mkdir(parents=True)
    deleted_dir = mp_movies / "Arrival (2016)"

    plex_state = {"online": False, "active": True}

    def handler(_host: str, path: str, _headers: dict[str, str], query: dict[str, Any]):
        assert not path.startswith("/library/metadata/"), f"禁止调用条目详情接口：{path}"
        if not plex_state["online"]:
            raise requests.exceptions.ConnectionError("connection refused")
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "id-1"}}
        if path == "/library/sections":
            return 200, {
                "MediaContainer": {
                    "Directory": [
                        {
                            "key": "5",
                            "title": "Hybrid Movies",
                            "type": "movie",
                            "Location": [{"path": "/plex-mount/local"}, {"path": "/plex-mount/strm"}],
                        }
                    ]
                }
            }
        if path == "/library/sections/5/all":
            meta = (
                [{"ratingKey": "88", "Media": [{"id": 1, "Part": [{"file": "/plex-mount/local/Arrival (2016)/Arrival (2016).mp4"}]}]}]
                if plex_state["active"]
                else []
            )
            if "id" in query:
                wanted = set(str(query["id"]).split(","))
                meta = [item for item in meta if item["ratingKey"] in wanted]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if path == "/library/sections/5/refresh":
            if query.get("path") == "/plex-mount/local/Arrival (2016)":
                plex_state["active"] = False
            return 200, {}
        return 404, {}

    plugin, adapter, store = _make_plugin(handler)
    db_blocked = threading.Event()
    db_release = threading.Event()
    orig_save = plugin.save_data

    def slow_save(key: str, val: Any, plugin_id: Any = None) -> None:
        if key == "pending_cleanups" and not db_blocked.is_set():
            db_blocked.set()
            db_release.wait(timeout=5.0)
        orig_save(key, val, plugin_id)

    plugin.save_data = slow_save
    ms_configs = {
        "LabPlex": MediaServerConf(
            name="LabPlex",
            type="plex",
            enabled=True,
            config={"host": "http://127.0.0.1:32400", "token": "tok"},
        )
    }
    stop_bus = _start_event_bus(plugin, "test-cirvel-offline-instance")

    with (
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch("app.plugins.cirvel.StorageHelper") as mock_st,
    ):
        mock_ms.return_value.get_configs.return_value = ms_configs
        mock_st.return_value.get_storagies.return_value = []
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = [
            TransferDirectoryConf(library_storage="local", library_path=str(mp_movies)).model_dump()
        ]

        plugin.init_plugin({"enabled": True})
        try:
            assert _wait_until(lambda: bool(plugin.get_status().servers and plugin.get_status().servers[0].libraries_error))

            dir_one = mp_movies / "SlowFirst (2015)"
            eventmanager.send_event(
                EventType.HistoryDeleted,
                {"dest": str(dir_one / "SlowFirst (2015).mp4"), "dest_storage": "local", "destination_status": "deleted"},
            )
            assert db_blocked.wait(timeout=3.0)

            t0 = time.monotonic()
            eventmanager.send_event(
                EventType.HistoryDeleted,
                {"dest": str(deleted_dir / "Arrival (2016).mp4"), "dest_storage": "local", "destination_status": "deleted"},
            )
            assert _wait_until(lambda: deleted_dir.is_dir(), timeout=1.0)
            assert (time.monotonic() - t0) < 0.5

            db_release.set()
            assert deleted_dir.is_dir()

            plex_state["online"] = True
            plugin.api_refresh()
            assert _wait_until(
                lambda: not deleted_dir.exists() and not dir_one.exists() and plugin.get_status().delete_sync.pending_cleanups == [],
                timeout=6.0,
            )
            assert any(
                p == "/library/sections/5/refresh" and q.get("path") == "/plex-mount/local/Arrival (2016)"
                for _h, p, q in adapter.calls
            )
            assert not any(p.startswith("/library/metadata/") for _h, p, _q in adapter.calls)
            assert store.get("pending_cleanups") == []
        finally:
            db_release.set()
            plugin.stop_service()
            stop_bus()


def test_full_lifecycle_including_duplicate_local_show_never_requests_metadata_detail(tmp_path: Path) -> None:
    """整个删除保护流程（含两个本地目录同名剧）绝不发出 /library/metadata/{id} 条目详情请求。"""
    mp_dual_a = tmp_path / "mp-dual-a"
    mp_dual_a.mkdir(parents=True)
    deleted_season = mp_dual_a / "Chernobyl (2019)" / "Season 1"

    state = {"dual_a_active": True}

    def handler(_host: str, path: str, _headers: dict[str, str], query: dict[str, Any]):
        assert not path.startswith("/library/metadata/"), f"不应发出条目详情请求：{path}"
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "id-1"}}
        if path == "/library/sections":
            return 200, {
                "MediaContainer": {
                    "Directory": [
                        {
                            "key": "6",
                            "title": "DualLocal TV",
                            "type": "show",
                            "Location": [
                                {"path": "/plex/dual-a"},
                                {"path": "/plex/dual-b"},
                                {"path": "/plex/dual-strm"},
                            ],
                        }
                    ]
                }
            }
        if path == "/library/sections/6/all":
            media_list = [
                {"id": 2, "Part": [{"file": "/plex/dual-b/Chernobyl (2019)/Season 1/S01E01.mp4"}]},
                {"id": 3, "Part": [{"file": "/plex/dual-strm/Chernobyl (2019)/Season 1/S01E01.strm"}]},
            ]
            if state["dual_a_active"]:
                media_list.insert(0, {"id": 1, "Part": [{"file": "/plex/dual-a/Chernobyl (2019)/Season 1/S01E01.mp4"}]})
            meta = [{"ratingKey": "501", "Media": media_list}]
            if "id" in query:
                wanted = set(str(query["id"]).split(","))
                meta = [item for item in meta if item["ratingKey"] in wanted]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if path == "/library/sections/6/refresh":
            if query.get("path") == "/plex/dual-a/Chernobyl (2019)/Season 1":
                state["dual_a_active"] = False
            return 200, {}
        return 404, {}

    plugin, adapter, _store = _make_plugin(handler)
    ms_configs = {
        "LabPlex": MediaServerConf(
            name="LabPlex",
            type="plex",
            enabled=True,
            config={"host": "http://127.0.0.1:32400", "token": "tok"},
        )
    }
    stop_bus = _start_event_bus(plugin, "test-cirvel-no-detail")

    with (
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch("app.plugins.cirvel.StorageHelper") as mock_st,
    ):
        mock_ms.return_value.get_configs.return_value = ms_configs
        mock_st.return_value.get_storagies.return_value = []
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = [
            TransferDirectoryConf(library_storage="local", library_path=str(mp_dual_a)).model_dump()
        ]

        plugin.init_plugin({"enabled": True})
        try:
            assert _wait_until(lambda: bool(plugin.get_status().servers and plugin.get_status().servers[0].libraries_synced_at))
            eventmanager.send_event(
                EventType.HistoryDeleted,
                HistoryDeletedEventData(
                    history_id=9,
                    dest=str(deleted_season / "S01E01.mp4"),
                    dest_storage="local",
                    delete_destination=True,
                    destination_status="deleted",
                ),
            )
            assert _wait_until(
                lambda: any(
                    p == "/library/sections/6/refresh" and q.get("path") == "/plex/dual-a/Chernobyl (2019)/Season 1"
                    for _h, p, q in adapter.calls
                ),
                timeout=5.0,
            )
            assert _wait_until(
                lambda: not (mp_dual_a / "Chernobyl (2019)").exists()
                and plugin.get_status().delete_sync.pending_cleanups == [],
                timeout=6.0,
            )
            assert adapter.calls
            assert all(not p.startswith("/library/metadata/") for _h, p, _q in adapter.calls)
            assert any(p == "/library/sections/6/all" and q.get("id") == "501" for _h, p, q in adapter.calls)
        finally:
            plugin.stop_service()
            stop_bus()


def test_reload_never_leaves_duplicate_workers_and_disable_warns_leftover_dirs(tmp_path: Path) -> None:
    """重载时旧后台线程持独立 stop_event 必退出不留双线程；停用且有遗留空目录时状态页明确提示。"""
    enter_http = threading.Event()
    release_http = threading.Event()

    def handler(_host: str, path: str, _headers: dict[str, str], _query: dict[str, Any]):
        if not enter_http.is_set():
            enter_http.set()
            release_http.wait(timeout=5.0)
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "id-1"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    plugin, _adapter, store = _make_plugin(handler)
    ms_configs = {
        "LabPlex": MediaServerConf(
            name="LabPlex",
            type="plex",
            enabled=True,
            config={"host": "http://127.0.0.1:32400", "token": "tok"},
        )
    }

    with (
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch("app.plugins.cirvel.StorageHelper") as mock_st,
    ):
        mock_ms.return_value.get_configs.return_value = ms_configs
        mock_st.return_value.get_storagies.return_value = []
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin({"enabled": True})
        first_worker = plugin._worker_thread
        first_stop = plugin._worker_stop
        assert first_worker is not None and first_stop is not None
        assert enter_http.wait(timeout=2.0)

        orig_join = first_worker.join
        first_worker.join = lambda timeout=None: orig_join(timeout=0.05)  # type: ignore[method-assign]
        plugin.init_plugin({"enabled": True})
        second_worker = plugin._worker_thread
        second_stop = plugin._worker_stop
        assert second_worker is not None and second_stop is not None
        assert second_stop is not first_stop
        assert first_stop.is_set() is True
        assert second_stop.is_set() is False

        release_http.set()
        orig_join(timeout=3.0)
        assert not first_worker.is_alive()

        leftover = tmp_path / "Leftover (2020)"
        leftover.mkdir()
        store["pending_cleanups"] = [
            {
                "mp_dir": str(leftover),
                "created_dirs": [str(leftover)],
                "deleted_files": [{"mp_path": str(leftover / "Leftover.mp4"), "is_dir": False}],
                "state": "pending",
                "created_at": 100.0,
            }
        ]
        plugin.init_plugin({"enabled": False})
        try:
            page_text = "\n".join(el["props"]["text"] for el in plugin.get_page())
            assert str(leftover) in page_text
            assert "重新启用" in page_text
        finally:
            plugin.stop_service()


def test_disables_section4_when_host_lacks_dest_field() -> None:
    plugin, _adapter, _store = _make_plugin(lambda *_a: (404, {}))
    with (
        patch("app.plugins.cirvel.supports_history_deleted_dest", return_value=False),
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch("app.plugins.cirvel.StorageHelper") as mock_st,
    ):
        mock_ms.return_value.get_configs.return_value = {}
        mock_st.return_value.get_storagies.return_value = []
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin({})
        try:
            status = plugin.get_status()
            assert status.host_compat.history_deleted_supported is False
            assert status.delete_sync.active is False
            page_text = "\n".join(el["props"]["text"] for el in plugin.get_page())
            assert "升级 MoviePilot" in page_text
            assert "HistoryDeletedEventData" not in page_text
        finally:
            plugin.stop_service()

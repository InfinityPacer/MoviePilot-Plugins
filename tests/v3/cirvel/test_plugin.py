"""
Cirvel 插件端到端单测：经宿主 eventmanager 派发与真实启动流程验证。

覆盖：开箱即用、状态页文案边界、插件分身禁用、配置变化自动检测、零条目详情请求、
真实重启保留事件游标、重载不留双线程与停用遗留目录提示。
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

import app.plugins.cirvel as cirvel_mod
from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.client import CirvelHttpClient
from app.plugins.cirvel.schemas import CleanupTaskActionRequest, IntegrationEvent, IntegrationEventItem, IntegrationEventPart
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
    *,
    store: dict[str, Any] | None = None,
    clock: Any = time.time,
) -> tuple[Cirvel, _FakeAdapter, dict[str, Any]]:
    adapter = _FakeAdapter(handler)

    def factory() -> requests.Session:
        session = requests.Session()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    data_store = store if store is not None else {}
    plugin = Cirvel(http_client=CirvelHttpClient(session_factory=factory), clock=clock)
    plugin.save_data = lambda key, val, plugin_id=None: data_store.__setitem__(key, val)
    plugin.get_data = lambda key=None, plugin_id=None: data_store.get(key) if key else dict(data_store)
    return plugin, adapter, data_store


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


def test_out_of_box_status_page_copy_and_clone_rejection() -> None:
    def handler(host: str, path: str, _headers: dict[str, str], _query: dict[str, Any]):
        if host == "plex-ok":
            if path == "/cirvel/api/runtime/integration/v1/info":
                return 200, {"api_version": 1, "server_id": "id-c", "version": "0.1.55", "boot_id": "b1", "latest_cursor": 0, "features": []}
            if path == "/library/sections":
                return 200, {"MediaContainer": {"Directory": [{"key": "5", "title": "Hybrid", "type": "movie", "Location": [{"path": "/a"}, {"path": "/b"}]}]}}
            return 404, {}
        if host == "plex-bad":
            if path == "/cirvel/health":
                return 200, {"status": "ok"}
            if path == "/identity":
                return 200, {"MediaContainer": {"machineIdentifier": "id-bad"}}
            if path == "/library/sections":
                return 401, {}
            return 404, {}
        if host == "plex-plain":
            if path == "/identity":
                return 200, {"MediaContainer": {"machineIdentifier": "id-plain"}}
            if path == "/library/sections":
                return 200, {"MediaContainer": {"Directory": []}}
            return 404, {}
        return 404, {}

    plugin, _adapter, _store = _make_plugin(handler)
    ms_configs = {
        "CirvelSrv": MediaServerConf(name="CirvelSrv", type="plex", enabled=True, config={"host": "http://plex-ok:32400/web?X-Plex-Token=URL_SECRET", "token": "SECRET_1"}),
        "LegacySrv": MediaServerConf(name="LegacySrv", type="plex", enabled=True, config={"host": "http://plex-bad:32400", "token": "SECRET_2"}),
        "PlainPlex": MediaServerConf(name="PlainPlex", type="plex", enabled=True, config={"host": "http://plex-plain:32400", "token": "SECRET_3"}),
    }

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin(None)
        try:
            resp = plugin.api_refresh()
            assert resp.success is True and resp.data is not None
            raw_json = resp.model_dump_json()
            assert "SECRET_1" not in raw_json and "SECRET_2" not in raw_json and "SECRET_3" not in raw_json and "URL_SECRET" not in raw_json

            page_text = "\n".join(el["props"]["text"] for el in plugin.get_page())
            assert "LegacySrv" in page_text and "令牌" in page_text
            assert "PlainPlex" in page_text and "需要配合 Cirvel 使用" in page_text
            for forbidden in ("官方 Plex", "支持事件同步", "请刷新", "点击刷新", "重新刷新", "刷新状态", "手动删除", "脱钩", "卡住", "24 小时", "；", ";"):
                assert forbidden not in page_text
        finally:
            plugin.stop_service()

    # 分身实例不启动后台并在状态页明确提示不支持分身
    clone, _a2, _s2 = _make_plugin(handler)
    clone.is_clone = True
    clone.init_plugin({"enabled": True})
    assert clone.get_state() is False
    assert clone.get_service() == []
    assert clone._worker_thread is None
    assert "不支持分身" in "\n".join(el["props"]["text"] for el in clone.get_page())


def test_real_startup_flow_preserves_event_cursor_across_restart() -> None:
    """经过真实的 init_plugin -> poll -> stop_service -> init_plugin 重启流程后，事件位置依然保留。"""
    events_calls: list[dict[str, Any]] = []
    info_calls = {"n": 0}

    def handler(_host: str, path: str, _headers: dict[str, str], query: dict[str, Any]):
        if path == "/cirvel/api/runtime/integration/v1/info":
            info_calls["n"] += 1
            return 200, {"api_version": 1, "server_id": "srv-1", "version": "0.1.55", "boot_id": "b1", "latest_cursor": 42, "features": ["media.deleted"]}
        if path == "/cirvel/api/runtime/integration/v1/events":
            events_calls.append(dict(query))
            return 200, {"boot_id": "b1", "latest_cursor": 43, "truncated": False, "events": [{"cursor": 43, "event_id": "e43", "type": "media.deleted"}]}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    shared_store: dict[str, Any] = {}
    ms_configs = {"MainCirvel": MediaServerConf(name="MainCirvel", type="plex", enabled=True, config={"host": "http://127.0.0.1:32400", "token": "tok"})}

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs

        p1, _, _ = _make_plugin(handler, store=shared_store)
        p1.systemconfig = MagicMock()
        p1.systemconfig.get.return_value = []
        p1.init_plugin({"enabled": True})
        try:
            assert _wait_until(lambda: bool(p1.get_status().servers and p1.get_status().servers[0].server_id == "srv-1"))
            ep = p1._endpoints["MainCirvel"]
            p1._poller.start()
            p1._poller.poll_server(ep, server_id="srv-1")
            assert shared_store["event_cursors"]["id:srv-1"]["cursor"] == 42
        finally:
            p1.stop_service()

        # 真实重启：新实例走 init_plugin -> start() 后必须接着从 42 拉取，不能清空重取 /info
        p2, _, _ = _make_plugin(handler, store=shared_store)
        p2.systemconfig = MagicMock()
        p2.systemconfig.get.return_value = []
        p2.init_plugin({"enabled": True})
        try:
            assert _wait_until(lambda: info_calls["n"] >= 3, timeout=5.0)
            ep2 = p2._endpoints["MainCirvel"]
            info_before_poll = info_calls["n"]
            p2._poller.start()
            got = p2._poller.poll_server(ep2, server_id="srv-1")
            assert [ev.cursor for ev in got] == [43]
            assert events_calls == [{"after": "42", "limit": "100"}]
            assert shared_store["event_cursors"]["id:srv-1"]["cursor"] == 43
            assert info_calls["n"] == info_before_poll
        finally:
            p2.stop_service()


def test_real_eventmanager_dispatch_zero_metadata_detail_and_config_change_refresh(tmp_path: Path, monkeypatch) -> None:
    """经 eventmanager 派发进入，验证异步专属单线程、零条目详情请求、?id= 分页参数及配置变更自动生效。"""
    assert inspect.iscoroutinefunction(Cirvel.on_history_deleted)
    monkeypatch.setattr(cirvel_mod, "_LOCATE_DEBOUNCE_SECONDS", 0.05)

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
                    "Directory": [{"key": "5", "title": "Hybrid Movies", "type": "movie", "Location": [{"path": "/plex-mount/local"}, {"path": "/plex-mount/strm"}]}]
                }
            }
        if path == "/library/sections/5/all":
            media_list = [{"id": 2, "Part": [{"file": "/plex-mount/strm/Inception (2010)/Inception (2010).strm"}]}]
            if state["active"]:
                media_list.insert(0, {"id": 1, "Part": [{"file": "/plex-mount/local/Inception (2010)/Inception (2010).mp4"}]})
            meta = [{"ratingKey": "42", "Media": media_list}]
            if "id" in query:
                assert query.get("X-Plex-Container-Start") == "0"
                assert query.get("X-Plex-Container-Size") == "1"
                wanted = set(str(query["id"]).split(","))
                meta = [item for item in meta if item["ratingKey"] in wanted]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if path == "/library/sections/5/refresh":
            if query.get("path") == "/plex-mount/local/Inception (2010)":
                state["active"] = False
            return 200, {}
        return 404, {}

    # 模拟先装插件、后配置 Plex：启动时为空，随后新增 Plex 配置并由后台检测刷新生效
    ms_holder: dict[str, Any] = {"configs": {}}
    monkeypatch.setattr(cirvel_mod, "_CONFIG_CHECK_SECONDS", 0.05)

    plugin, adapter, _store = _make_plugin(handler)
    stop_bus = _start_event_bus(plugin, "test-cirvel-dispatch-v2")

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.side_effect = lambda: dict(ms_holder["configs"])
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.side_effect = lambda key: (
            [TransferDirectoryConf(library_storage="local", library_path=str(mp_movies)).model_dump()]
            if key == SystemConfigKey.Directories
            else []
        )

        plugin.init_plugin({"enabled": True})
        try:
            assert plugin.get_status().servers == []
            # 后配置 Plex，后台配置比对自动发现并拉库
            ms_holder["configs"] = {
                "LabPlex": MediaServerConf(name="LabPlex", type="plex", enabled=True, config={"host": "http://127.0.0.1:32400", "token": "tok"})
            }
            assert _wait_until(lambda: bool(plugin.get_status().servers and plugin.get_status().servers[0].libraries_synced_at), timeout=5.0)

            observed_threads: list[str] = []
            enqueue_threads: list[str] = []
            orig_exec = plugin._delete_sync.execute_plan_on_fs_thread
            orig_enq = plugin._linked_cleanup.enqueue_history_deleted

            def spy_exec(plan):
                observed_threads.append(threading.current_thread().name)
                return orig_exec(plan)

            def spy_enq(ev_data):
                enqueue_threads.append(threading.current_thread().name)
                return orig_enq(ev_data)

            plugin._delete_sync.execute_plan_on_fs_thread = spy_exec
            plugin._linked_cleanup.enqueue_history_deleted = spy_enq  # type: ignore[method-assign]
            plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"])

            eventmanager.send_event(
                EventType.HistoryDeleted,
                HistoryDeletedEventData(
                    history_id=7,
                    src=str(tmp_path / "dl" / "Inception (2010).mp4"),
                    src_storage="local",
                    source_status="deleted",
                    dest=str(deleted_dir / "Inception (2010).mp4"),
                    dest_storage=None,
                    delete_destination=True,
                    destination_status="deleted",
                ),
            )
            assert _wait_until(lambda: len(observed_threads) == 1 and len(enqueue_threads) == 1, timeout=5.0)
            assert observed_threads[0].startswith("cirvel-fs")
            assert not enqueue_threads[0].startswith("cirvel-fs"), "存任务不得占用补文件夹专属线程"
            assert _wait_until(
                lambda: any(p == "/library/sections/5/refresh" and q.get("path") == "/plex-mount/local/Inception (2010)" for _h, p, q in adapter.calls),
                timeout=5.0,
            )
            assert _wait_until(
                lambda: not deleted_dir.exists() and plugin.get_status().delete_sync.pending_cleanups == [],
                timeout=5.0,
            )
            assert not any(p.startswith("/library/metadata/") for _h, p, _q in adapter.calls)
            assert any(p == "/library/sections/5/all" and q.get("id") == "42" for _h, p, q in adapter.calls)
        finally:
            plugin.stop_service()
            stop_bus()


def test_reload_never_leaves_duplicate_workers_and_disable_warns_leftover_dirs(tmp_path: Path) -> None:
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
    ms_configs = {"LabPlex": MediaServerConf(name="LabPlex", type="plex", enabled=True, config={"host": "http://127.0.0.1:32400", "token": "tok"})}

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin({"enabled": True})
        first_worker, first_stop = plugin._worker_thread, plugin._worker_stop
        assert first_worker is not None and first_stop is not None
        assert enter_http.wait(timeout=2.0)

        orig_join = first_worker.join
        first_worker.join = lambda timeout=None: orig_join(timeout=0.05)  # type: ignore[method-assign]
        plugin.init_plugin({"enabled": True})
        second_worker, second_stop = plugin._worker_thread, plugin._worker_stop
        assert second_worker is not None and second_stop is not None
        assert second_stop is not first_stop and first_stop.is_set() and not second_stop.is_set()

        release_http.set()
        orig_join(timeout=3.0)
        assert not first_worker.is_alive()

        leftover = tmp_path / "Leftover (2020)"
        leftover.mkdir()
        store["pending_cleanups"] = [{"mp_dir": str(leftover), "created_dirs": [str(leftover)], "recreated_at": 100.0}]
        plugin.init_plugin({"enabled": False})
        try:
            page_text = "\n".join(el["props"]["text"] for el in plugin.get_page())
            assert str(leftover) in page_text and "重新启用" in page_text and "手动删除" not in page_text
        finally:
            plugin.stop_service()


def test_disables_delete_protection_when_host_lacks_dest_field() -> None:
    plugin, _adapter, _store = _make_plugin(lambda *_a: (404, {}))
    with (
        patch("app.plugins.cirvel.supports_history_deleted_dest", return_value=False),
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
    ):
        mock_ms.return_value.get_configs.return_value = {}
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin({})
        try:
            status = plugin.get_status()
            assert status.host_compat.history_deleted_supported is False
            assert status.delete_sync.active is False
            page_text = "\n".join(el["props"]["text"] for el in plugin.get_page())
            assert "升级 MoviePilot" in page_text and "HistoryDeletedEventData" not in page_text
        finally:
            plugin.stop_service()


def test_new_plex_protects_before_probe_finishes_directories_error_protects_and_stop_aborts() -> None:
    """覆盖：新加 Plex 探测未完成前立即保护、读目录配置出错视为不确定、停用后事件入口不走同步磁盘操作与探测中止。"""
    probe_entered = threading.Event()
    probe_release = threading.Event()

    def slow_handler(_host: str, path: str, _headers: dict[str, str], _query: dict[str, Any]):
        probe_entered.set()
        probe_release.wait(timeout=5.0)
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "id-new"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    plugin, _adapter, store = _make_plugin(slow_handler)
    ms_holder: dict[str, Any] = {"configs": {}}

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.side_effect = lambda: dict(ms_holder["configs"])
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin({"enabled": True})
        try:
            # 1. 启动时无 Plex，跳过保护
            assert plugin._delete_sync.plan_event({"dest": "/mp/m/A/A.mp4", "destination_status": "deleted"}) is None

            # 2. 新增一台 Plex：在 HTTP 探测仍阻塞期间，必须已先发布快照并开启保护！
            ms_holder["configs"] = {
                "NewPlex": MediaServerConf(name="NewPlex", type="plex", enabled=True, config={"host": "http://127.0.0.1:32400", "token": "tok"})
            }
            stop_flag = threading.Event()
            t = threading.Thread(target=lambda: plugin.refresh_servers_and_libraries(should_stop=stop_flag.is_set))
            t.start()
            assert probe_entered.wait(timeout=2.0)
            assert plugin._delete_sync.plan_event({"dest": "/mp/m/A/A.mp4", "destination_status": "deleted"}) is not None

            # 3. 探测中途置位停止标志：退出且不得落盘新缓存
            stop_flag.set()
            probe_release.set()
            t.join(timeout=3.0)
            assert "library_cache" not in store or not store["library_cache"].get("servers")

            # 4. 读目录配置（SystemConfigKey.Directories）抛异常：按不确定照补保护
            ms_holder["configs"] = {}
            plugin.systemconfig.get.side_effect = RuntimeError("db unavailable")
            ok, *_ = plugin._snapshot_host_config()
            assert ok is False
            plugin._sync_configured_servers()
            plugin._publish_context()
            assert plugin._delete_sync.plan_event({"dest": "/mp/m/B/B.mp4", "destination_status": "deleted"}) is not None
        finally:
            probe_release.set()
            plugin.stop_service()

    # 5. 停用后 fs_executor 为空，事件入口直接返回绝不退回事件循环同步建目录
    called = {"exec": False}
    plugin._delete_sync.execute_plan_on_fs_thread = lambda _plan: called.__setitem__("exec", True) or True  # type: ignore[method-assign]
    plugin._enabled = True
    plugin._delete_sync._active = True
    asyncio.run(
        plugin.on_history_deleted(
            MagicMock(event_data={"dest": "/mp/m/C/C.mp4", "destination_status": "deleted"})
        )
    )
    assert called["exec"] is False


def test_linked_cleanup_toggle_cursor_lifecycle_dedup_and_async_callbacks() -> None:
    """联动清理默认关；开启后从最新游标起步，重启续读且不重复消费同一 event_id，主动关闭再开从最新起步。"""
    assert inspect.iscoroutinefunction(Cirvel.on_history_deleted)
    assert inspect.iscoroutinefunction(Cirvel.on_download_deleted)

    state = {"latest_cursor": 10, "events": []}
    events_queries: list[dict[str, Any]] = []

    def handler(_host: str, path: str, _headers: dict[str, str], query: dict[str, Any]):
        if path == "/cirvel/api/runtime/integration/v1/info":
            return 200, {
                "api_version": 1,
                "server_id": "srv-lc",
                "version": "0.1.55",
                "boot_id": "boot-1",
                "latest_cursor": state["latest_cursor"],
                "features": ["media.deleted"],
            }
        if path == "/cirvel/api/runtime/integration/v1/events":
            events_queries.append(dict(query))
            return 200, {
                "boot_id": "boot-1",
                "latest_cursor": state["latest_cursor"],
                "truncated": False,
                "events": list(state["events"]),
            }
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    shared_store: dict[str, Any] = {}
    ms_configs = {
        "MainCirvel": MediaServerConf(
            name="MainCirvel", type="plex", enabled=True, config={"host": "http://127.0.0.1:32400", "token": "tok"}
        )
    }

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs

        # 1. 默认配置：联动清理关闭，不拉事件
        p0, _, _ = _make_plugin(handler, store=shared_store)
        p0.systemconfig = MagicMock()
        p0.systemconfig.get.return_value = []
        p0.init_plugin({"enabled": True})
        try:
            assert p0.get_status().linked_cleanup.enabled is False
            assert p0.get_status().event_polling.enabled is False
            assert p0.get_status().linked_cleanup.protected_tags == ["H&R"]
        finally:
            p0.stop_service()

        # 2. 打开联动清理：从最新游标 10 开始，不补做旧删除
        p1, _, _ = _make_plugin(handler, store=shared_store)
        p1.systemconfig = MagicMock()
        p1.systemconfig.get.return_value = []
        p1.init_plugin({"enabled": True, "linked_cleanup_enabled": True, "protected_tags": "H&R, keep"})
        try:
            assert _wait_until(
                lambda: shared_store.get("event_cursors", {}).get("id:srv-lc", {}).get("cursor") == 10,
                timeout=5.0,
            )
            assert p1.get_status().linked_cleanup.protected_tags == ["H&R", "keep"]
        finally:
            p1.stop_service()

        # 3. 模拟重启后收到同一事件两次（例如崩溃未落盘游标）：只处理一次
        marked_keys: list[str] = []
        state["latest_cursor"] = 11
        state["events"] = [
            {
                "cursor": 11,
                "event_id": "ev-once-11",
                "type": "media.deleted",
                "time": 1766700000,
                "item": {"type": "movie", "title": "Once"},
                "deleted_parts": [{"path": "/plex/Once (2020)/Once (2020).strm", "kind": "strm", "size": 100}],
                "remaining_parts": [],
            }
        ]
        p2, _, _ = _make_plugin(handler, store=shared_store)
        p2.systemconfig = MagicMock()
        p2.systemconfig.get.return_value = []
        orig_mark = p2._linked_cleanup.executor.mark_event_processed

        def spy_mark(event_key):
            if event_key:
                marked_keys.append(event_key)
            return orig_mark(event_key)

        p2._linked_cleanup.executor.mark_event_processed = spy_mark  # type: ignore[method-assign]
        p2.init_plugin({"enabled": True, "linked_cleanup_enabled": True})
        try:
            assert _wait_until(
                lambda: shared_store.get("event_cursors", {}).get("id:srv-lc", {}).get("cursor") == 11
                and "id:srv-lc:ev-once-11" in marked_keys,
                timeout=5.0,
            )
            assert marked_keys == ["id:srv-lc:ev-once-11"]
            # 重放同一条 event_id 不得二次处理
            replay_ev = p2._poller._client.fetch_integration_events(p2._endpoints["MainCirvel"], after=10).events[0]
            p2._linked_cleanup.accept_events("id:srv-lc", [replay_ev])
            p2._linked_cleanup.process_pending()
            assert marked_keys == ["id:srv-lc:ev-once-11"]
        finally:
            p2.stop_service()

        # 4. 主动关闭联动清理：清空已存游标，再次打开时从最新 25 起步
        state["latest_cursor"] = 25
        state["events"] = []
        p3, _, _ = _make_plugin(handler, store=shared_store)
        p3.systemconfig = MagicMock()
        p3.systemconfig.get.return_value = []
        p3.init_plugin({"enabled": True, "linked_cleanup_enabled": False})
        try:
            assert shared_store.get("event_cursors") == {}
        finally:
            p3.stop_service()

        p4, _, _ = _make_plugin(handler, store=shared_store)
        p4.systemconfig = MagicMock()
        p4.systemconfig.get.return_value = []
        p4.init_plugin({"enabled": True, "linked_cleanup_enabled": True})
        try:
            assert _wait_until(
                lambda: shared_store.get("event_cursors", {}).get("id:srv-lc", {}).get("cursor") == 25,
                timeout=5.0,
            )
            p4._linked_cleanup.executor.add_attention(
                item_id="att-size-fmt",
                title="BigMovie",
                reason="发现疑似改名的种子，未自动清理",
                location="/downloads/BigMovie.mkv",
                size=2 * 1024 * 1024 * 1024 + 512 * 1024 * 1024,
                retryable=False,
            )
            page_text = "\n".join(el["props"]["text"] for el in p4.get_page())
            assert "2.50 GB" in page_text and "字节" not in page_text
            assert "；" not in page_text and ";" not in page_text
        finally:
            p4.stop_service()


def test_task_retry_now_and_ignore_api_endpoints(tmp_path: Path) -> None:
    """插件暴露 /tasks/retry 与 /tasks/ignore 接口，支持单条与同组同原因整组立即重试与忽略。"""
    from app.db.oper.downloadhistory import DownloadHistoryOper
    from app.db.oper.transferhistory import TransferHistoryOper
    from app.plugins.cirvel.downloader_bridge import DownloaderBridge
    from tests.v3.cirvel.test_linked_cleanup import _FakeDownloaderHelper, _FakeQbClient, _seed_history, _write_file

    TransferHistoryOper().truncate()
    DownloadHistoryOper().truncate_files()
    DownloadHistoryOper().truncate()

    dl_root, lib_root = tmp_path / "dl", tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    # 同一删除请求（同 request_id）下 3 集被 H&R 拦住 -> 合并为一条并整组重试
    s_eps = []
    d_eps = []
    h_eps = []
    qb_files = []
    for ep in range(1, 4):
        sp = dl_root / "show" / f"Show.S01E0{ep}.mp4"
        dp = lib_root / "Show (2025)" / "Season 01" / f"Show - S01E0{ep}.mp4"
        _write_file(sp, f"show-ep-{ep}".encode() * 100)
        _write_file(dp, sp.read_bytes())
        h_eps.append(_seed_history(src=sp, dest=dp, mtype="电视剧", title="Show", seasons="S01", episodes=f"E0{ep}", downloader="qb", download_hash="h-grp"))
        dp.unlink()
        s_eps.append(sp)
        d_eps.append(dp)
        qb_files.append({"id": ep - 1, "name": f"Show.S01E0{ep}.mp4", "size": sp.stat().st_size, "priority": 1})

    # 另一条历史页删源（2 集共享同一 history_hash）被 H&R 拦住 -> 合并为一条并整组忽略
    hs1, hs2 = dl_root / "hshow" / "HShow.S01E01.mp4", dl_root / "hshow" / "HShow.S01E02.mp4"
    (dl_root / "hshow").mkdir(parents=True)
    (dl_root / "hshow" / "keep.bin").write_bytes(b"alive")

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-grp", name="Show.S01", save_path=(dl_root / "show").as_posix(), files=qb_files, tags="H&R")
    qb.add_torrent(thash="h-hgrp", name="HShow.S01", save_path=(dl_root / "hshow").as_posix(), files=[{"id": 0, "name": "HShow.S01E01.mp4", "size": 500, "priority": 1}, {"id": 1, "name": "HShow.S01E02.mp4", "size": 500, "priority": 1}], tags="H&R")
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)

    clock_box = [1000.0]
    store: dict[str, Any] = {}
    plugin = Cirvel(downloader_bridge=DownloaderBridge(helper_factory=lambda: helper), clock=lambda: clock_box[0])  # type: ignore[arg-type]
    plugin.save_data = lambda k, v, plugin_id=None: store.__setitem__(k, v)
    plugin.get_data = lambda k=None, plugin_id=None: store.get(k) if k else dict(store)

    apis = {a["path"]: a for a in plugin.get_api()}
    assert apis["/tasks/retry"]["methods"] == ["POST"] and apis["/tasks/retry"]["auth"] == "bear"
    assert apis["/tasks/ignore"]["methods"] == ["POST"] and apis["/tasks/ignore"]["auth"] == "bear"

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = {}
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": True})
        try:
            plex_evs = [
                IntegrationEvent(
                    cursor=ep, event_id=f"ev-grp-{ep}", type="media.deleted", time=1766700000, request_id="req-season-hr",
                    item=IntegrationEventItem(type="episode", title=f"E0{ep}", show_title="Show", season=1, episode=ep),
                    deleted_parts=[IntegrationEventPart(path=f"/plex/Show (2025)/Season 01/Show - S01E0{ep}.mp4", kind="local", size=s_eps[ep - 1].stat().st_size)],
                )
                for ep in range(1, 4)
            ]
            plugin._linked_cleanup.accept_events("id:srv1", plex_evs)
            plugin._linked_cleanup.enqueue_history_deleted({"history_id": 801, "src": hs1.as_posix(), "src_storage": "local", "download_hash": "h-hgrp", "source_status": "deleted"})
            plugin._linked_cleanup.enqueue_history_deleted({"history_id": 802, "src": hs2.as_posix(), "src_storage": "local", "download_hash": "h-hgrp", "source_status": "deleted"})
            plugin._linked_cleanup.process_pending()

            st_before = plugin.get_status().linked_cleanup
            assert len(st_before.tasks) == 5
            # 3 集 Plex 同请求同原因合成 1 条，2 集历史页同主种哈希同原因合成 1 条
            assert len(st_before.attention_items) == 2
            plex_att = next(a for a in st_before.attention_items if "Show" in a.title and "HShow" not in a.title)
            hist_att = next(a for a in st_before.attention_items if "HShow" in a.title)
            assert "3 集" in plex_att.title and "2 集" in hist_att.title

            # 1. 整组立即重试：去掉 H&R 后对合并条点一次重试，3 集全部清完
            qb.torrents["h-grp"]["tags"] = ""
            res_retry = plugin.api_retry_task(CleanupTaskActionRequest(task_id=plex_att.item_id))
            assert res_retry.success is True
            assert _wait_until(lambda: all(not p.exists() for p in s_eps) and all(TransferHistoryOper().get(h) is None for h in h_eps), timeout=5.0)
            assert "h-grp" not in qb.torrents

            # 2. 整组忽略：对合并条点一次忽略，2 集历史页待办一并移出，种子保留
            res_ignore = plugin.api_ignore_task(CleanupTaskActionRequest(task_id=hist_att.item_id))
            assert res_ignore.success is True
            assert plugin.get_status().linked_cleanup.tasks == []
            assert "h-hgrp" in qb.torrents

            # 3. 忽略非任务提示与未知标识
            plugin._linked_cleanup.executor.add_attention(item_id="block:manual", title="手动核对", reason="测试", retryable=False)
            assert plugin.api_ignore_task(CleanupTaskActionRequest(task_id="block:manual")).success is True
            assert plugin.api_retry_task(CleanupTaskActionRequest(task_id="missing-id")).success is False
            assert plugin.api_ignore_task(CleanupTaskActionRequest(task_id="missing-id")).success is False
        finally:
            plugin.stop_service()


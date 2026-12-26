"""
Cirvel 插件端到端单测：经宿主 eventmanager 派发与真实启动流程验证。

覆盖：开箱即用、插件密钥生命周期与换钥、连接状态持久化、状态页文案边界、插件分身禁用、
配置变化自动检测、零条目详情请求、重载不留双线程与停用遗留目录提示。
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

import app.plugins.cirvel as cirvel_mod
from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.schemas import CleanupTaskActionRequest, IntegrationEvent, IntegrationEventItem, IntegrationEventPart
from app.runtime.event.binding import EventHandlerBinding
from app.runtime.loop import main_loop_registry
from app.schemas.event import HistoryDeletedEventData
from app.schemas.system import MediaServerConf, TransferDirectoryConf
from app.schemas.types import EventType, SystemConfigKey
from app.sdk.events import eventmanager
from tests.v3.cirvel._helpers import FakePlexAdapter, make_test_client


def _make_plugin(
    handler: Callable[[str, str, dict[str, str], dict[str, Any]], tuple[int, Any]],
    *,
    store: dict[str, Any] | None = None,
    clock: Any = time.time,
) -> tuple[Cirvel, FakePlexAdapter, dict[str, Any]]:
    client, adapter = make_test_client(handler, include_headers=True)

    data_store = store if store is not None else {}
    plugin = Cirvel(http_client=client, clock=clock)
    plugin.save_data = lambda key, val, plugin_id=None: data_store.__setitem__(key, val)
    async def _async_save(key: str, val: Any, plugin_id: Any = None) -> None:
        data_store[key] = val
    plugin.async_save_data = _async_save  # type: ignore[method-assign]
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
            if path == "/identity":
                return 200, {"MediaContainer": {"machineIdentifier": "id-c"}}
            if path == "/library/sections":
                return 200, {"MediaContainer": {"Directory": [{"key": "5", "title": "Hybrid", "type": "movie", "Location": [{"path": "/a"}, {"path": "/b"}]}]}}
            return 404, {}
        if host == "plex-bad":
            if path == "/identity":
                return 200, {"MediaContainer": {"machineIdentifier": "id-bad"}}
            if path == "/library/sections":
                return 401, {}
            return 404, {}
        return 404, {}

    plugin, _adapter, _store = _make_plugin(handler)
    saved_cfgs: list[dict[str, Any]] = []
    plugin.update_config = lambda cfg, plugin_id=None: saved_cfgs.append(dict(cfg)) or True
    ms_configs = {
        "MainPlex": MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex-ok:32400/web?X-Plex-Token=URL_SECRET", "token": "SECRET_1"}),
        "BadTokenPlex": MediaServerConf(name="BadTokenPlex", type="plex", enabled=True, config={"host": "http://plex-bad:32400", "token": "SECRET_2"}),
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
            assert "SECRET_1" not in raw_json and "SECRET_2" not in raw_json and "URL_SECRET" not in raw_json
            assert len(resp.data.connection.plugin_key) == 48
            assert resp.data.connection.connected is False
            assert saved_cfgs and saved_cfgs[-1]["plugin_key"] == resp.data.connection.plugin_key
            assert Cirvel.plugin_desc == "删片联动清理、释放本地空间、入库同步与通知"
            assert Cirvel.get_render_mode() == ("vue", "frontend/dist/assets")
            assert plugin.get_page() is None
            from app.foundation.reflection import ObjectUtils

            assert ObjectUtils.check_method(plugin.get_page) is True
            nav = plugin.get_sidebar_nav()
            assert len(nav) == 1 and nav[0]["section"] == "start" and nav[0]["nav_key"] == "main" and nav[0]["permission"] == "admin"
            dash = plugin.get_dashboard()
            assert dash is not None and dash[1]["title"] == "Cirvel" and dash[2] == []
            srv_by_name = {s.name: s for s in resp.data.servers}
            assert "BadTokenPlex" in srv_by_name and srv_by_name["BadTokenPlex"].libraries_error and "令牌" in srv_by_name["BadTokenPlex"].libraries_error
            assert resp.data.connection.connected is False
        finally:
            plugin.stop_service()

    # 停用实例与分身实例不启动后台，侧栏入口与仪表盘小组件自动收起
    clone, _a2, _s2 = _make_plugin(handler)
    clone.is_clone = True
    clone.init_plugin({"enabled": True})
    assert clone.get_state() is False
    assert clone.get_service() == []
    assert clone.get_sidebar_nav() == []
    assert clone.get_dashboard() is None
    assert clone._worker_thread is None
    assert clone.get_page() is None
    assert clone.api_regenerate_key().success is False


def test_plugin_key_lifecycle_auto_generate_persist_and_regenerate() -> None:
    """首次启用自动生成密钥并持久化，重启保持不变，配置页换钥开关与接口换钥均立即生效且旧密钥作废。"""
    def handler(_host: str, path: str, _headers: dict[str, str], _query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "srv-1"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    persisted_cfg: dict[str, Any] = {}
    shared_store: dict[str, Any] = {}
    ms_configs = {"MainPlex": MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://127.0.0.1:32400", "token": "tok"})}

    def save_cfg(cfg: dict[str, Any], plugin_id: Any = None) -> bool:
        persisted_cfg.clear()
        persisted_cfg.update(cfg)
        return True

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs

        # 1. 首次启用自动生成并保存
        p1, _, _ = _make_plugin(handler, store=shared_store)
        p1.update_config = save_cfg
        p1.systemconfig = MagicMock()
        p1.systemconfig.get.return_value = []
        p1.init_plugin({"enabled": True})
        try:
            key1 = p1.get_status().connection.plugin_key
            assert len(key1) == 48 and persisted_cfg["plugin_key"] == key1
            assert "regenerate_key" not in persisted_cfg and "send_test_notify" not in persisted_cfg
            form_elements, form_model = p1.get_form()
            assert form_elements is None
            assert form_model["plugin_key"] == key1
            assert form_model["enabled"] is True
            assert form_model["ingest_notify_enabled"] is False
            assert form_model["play_notify_enabled"] is False
            assert form_model["alert_notify_enabled"] is False
            assert "regenerate_key" not in form_model and "send_test_notify" not in form_model
        finally:
            p1.stop_service()

        # 2. 真实重启：已有密钥保持不变；旧开关 regenerate_key 与旧键 release_local 不再生效，换钥仅走接口
        p2, _, _ = _make_plugin(handler, store=shared_store)
        p2.update_config = save_cfg
        p2.systemconfig = MagicMock()
        p2.systemconfig.get.return_value = []
        p2.init_plugin({**persisted_cfg, "regenerate_key": True, "release_local": True})
        try:
            assert p2.get_status().connection.plugin_key == key1
            assert p2.get_status().release_local.enabled is False
            # 3. 通过接口换密钥
            res = p2.api_regenerate_key()
            assert res.success is True and res.data is not None
            key2 = res.data.connection.plugin_key
            assert len(key2) == 48 and key2 != key1 and persisted_cfg["plugin_key"] == key2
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
            # 身份已在但媒体库读取失败时，后台按现有周期自动补刷并在恢复后立刻清空 libraries_error
            monkeypatch.setattr(cirvel_mod, "_PENDING_LIB_REFRESH_COOLDOWN_SECONDS", 0.05)
            plugin._servers["LabPlex"] = plugin._servers["LabPlex"].model_copy(update={"libraries_error": "暂不可达"})
            assert plugin._needs_server_refresh() is True
            plugin._wake_worker()
            assert _wait_until(lambda: plugin.get_status().servers[0].libraries_error is None, timeout=5.0)
            assert plugin._needs_server_refresh() is False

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
            st_off = plugin.get_status()
            assert st_off.enabled is False and plugin.get_page() is None
            assert [i.mp_dir for i in st_off.delete_sync.pending_cleanups] == [str(leftover)]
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
            assert status.host_compat.message and "升级 MoviePilot" in status.host_compat.message
            assert "HistoryDeletedEventData" not in status.host_compat.message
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


def test_connection_contact_persisted_across_restart_and_async_callbacks() -> None:
    """事件处理器保持异步；最近收到 Cirvel 消息的时间落盘并在重启后展示；联动清理默认关，大小格式化无分号。"""
    assert inspect.iscoroutinefunction(Cirvel.on_history_deleted)
    assert inspect.iscoroutinefunction(Cirvel.on_download_deleted)

    def handler(_host: str, path: str, _headers: dict[str, str], _query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "srv-lc"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    shared_store: dict[str, Any] = {}
    clock_box = [1766700000.0]
    ms_configs = {
        "MainPlex": MediaServerConf(
            name="MainPlex", type="plex", enabled=True, config={"host": "http://127.0.0.1:32400", "token": "tok"}
        )
    }

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs

        p1, _, _ = _make_plugin(handler, store=shared_store, clock=lambda: clock_box[0])
        p1.systemconfig = MagicMock()
        p1.systemconfig.get.return_value = []
        p1.init_plugin({"enabled": True, "plugin_key": "k" * 48})
        try:
            assert p1.get_status().linked_cleanup.enabled is False
            assert p1.get_status().linked_cleanup.protected_tags == ["H&R"]
            assert p1.get_status().connection.connected is False
            asyncio.run(p1._record_cirvel_contact("srv-lc", "MainPlex", force_persist=True))
            assert p1.get_status().connection.connected is True
            assert p1.get_status().connection.last_message_at == 1766700000.0
        finally:
            p1.stop_service()

        # 重启后最近连接时间与服务器名称仍在；容量格式统一一位小数且整数不带尾零
        from app.plugins.cirvel.cleanup_executor import format_size

        assert format_size(512) == "512 B"
        assert format_size(1024) == "1 KB"
        assert format_size(4 * 1024**3) == "4 GB"
        assert format_size(2 * 1024**3 + 512 * 1024**2) == "2.5 GB"
        assert format_size(int(4.2 * 1024**3)) == "4.2 GB"
        assert format_size(int(16.1 * 1024**3)) == "16.1 GB"

        p2, _, _ = _make_plugin(handler, store=shared_store, clock=lambda: clock_box[0])
        p2.systemconfig = MagicMock()
        p2.systemconfig.get.return_value = []
        p2.init_plugin({"enabled": True, "linked_cleanup_enabled": True, "protected_tags": "H&R, keep", "plugin_key": "k" * 48})
        try:
            st = p2.get_status()
            assert st.linked_cleanup.protected_tags == ["H&R", "keep"]
            assert st.connection.connected is True
            assert st.connection.last_message_at == 1766700000.0
            assert st.connection.last_server_name == "MainPlex"
            assert p2.get_page() is None
        finally:
            p2.stop_service()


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
                    event_id=f"ev-grp-{ep}", type="media.deleted", time=1766700000, request_id="req-season-hr",
                    item=IntegrationEventItem(type="episode", title=f"E0{ep}", show_title="Show", season=1, episode=ep),
                    deleted_parts=[IntegrationEventPart(path=f"/plex/Show (2025)/Season 01/Show - S01E0{ep}.mp4", kind="local", size=s_eps[ep - 1].stat().st_size)],
                )
                for ep in range(1, 4)
            ]
            plugin._linked_cleanup.accept_events("id:srv1", plex_evs)
            plugin._linked_cleanup.enqueue_history_deleted({"history_id": 801, "src": hs1.as_posix(), "src_storage": "local", "download_hash": "h-hgrp", "source_status": "deleted"})
            plugin._linked_cleanup.enqueue_history_deleted({"history_id": 802, "src": hs2.as_posix(), "src_storage": "local", "download_hash": "h-hgrp", "source_status": "deleted"})
            assert _wait_until(
                lambda: len(plugin.get_status().linked_cleanup.attention_items) == 2
                and all(t.last_reason for t in plugin.get_status().linked_cleanup.tasks),
                timeout=5.0,
            )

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


def test_api_get_downloaders_reports_online_offline_and_skips_disabled():
    from app.schemas.system import DownloaderConf, ServiceInfo
    from app.plugins.cirvel.downloader_bridge import DownloaderBridge

    class _ProbeClient:
        def __init__(self, *, transfer_result: Any = None, raise_err: bool = False):
            self._transfer_result = transfer_result
            self._raise_err = raise_err
            self.reconnect_called = False
            self.torrents_called = False

        def transfer_info(self):
            if self._raise_err:
                raise RuntimeError("boom")
            return self._transfer_result

        def reconnect(self):
            self.reconnect_called = True

        def get_torrents(self, *args, **kwargs):
            self.torrents_called = True
            return [], False

    qb_online = _ProbeClient(transfer_result={"dl_info_speed": 0})
    tr_offline = _ProbeClient(transfer_result=None)
    rt_error = _ProbeClient(raise_err=True)
    disabled_client = _ProbeClient(transfer_result={"dl_info_speed": 1})

    class _Helper:
        def get_configs(self, include_disabled: bool = False):
            confs = {
                "qBittorrent": DownloaderConf(name="qBittorrent", type="qbittorrent", enabled=True, config={}),
                "Transmission": DownloaderConf(name="Transmission", type="transmission", enabled=True, config={}),
                "rTorrent": DownloaderConf(name="rTorrent", type="rtorrent", enabled=True, config={}),
                "备用停用": DownloaderConf(name="备用停用", type="qbittorrent", enabled=False, config={}),
            }
            return confs if include_disabled else {k: v for k, v in confs.items() if v.enabled}

        def get_services(self):
            return {
                "qBittorrent": ServiceInfo(name="qBittorrent", type="qbittorrent", instance=qb_online, module=None, config=None),
                "Transmission": ServiceInfo(name="Transmission", type="transmission", instance=tr_offline, module=None, config=None),
                "rTorrent": ServiceInfo(name="rTorrent", type="rtorrent", instance=rt_error, module=None, config=None),
                "备用停用": ServiceInfo(name="备用停用", type="qbittorrent", instance=disabled_client, module=None, config=None),
            }

    plugin = Cirvel(downloader_bridge=DownloaderBridge(helper_factory=_Helper))  # type: ignore[arg-type]
    apis = {a["path"]: a for a in plugin.get_api()}
    assert apis["/downloaders"]["methods"] == ["GET"]
    assert apis["/downloaders"]["auth"] == "bear"

    res = asyncio.run(plugin.api_get_downloaders())
    assert res.success is True
    assert [(item.name, item.type, item.online) for item in (res.data or [])] == [
        ("qBittorrent", "qbittorrent", True),
        ("Transmission", "transmission", False),
        ("rTorrent", "rtorrent", False),
    ]
    for client in (qb_online, tr_offline, rt_error, disabled_client):
        assert client.reconnect_called is False
        assert client.torrents_called is False


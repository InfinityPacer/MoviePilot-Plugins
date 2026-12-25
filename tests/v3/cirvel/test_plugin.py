"""
Cirvel 插件主类单测：开箱即用、多 Plex 复用、宿主契约兼容降级、async def + 专属单线程、API 与生命周期。
"""

from __future__ import annotations

import asyncio
import inspect
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx2

from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.client import CirvelHttpClient
from app.schemas.system import MediaServerConf, TransferDirectoryConf
from app.schemas.types import EventType, SystemConfigKey
from app.sdk.events import Event


def _create_test_plugin(transport: httpx2.BaseTransport) -> tuple[Cirvel, dict]:
    store: dict = {}
    client = CirvelHttpClient(transport=transport)
    plugin = Cirvel(http_client=client)
    plugin.save_data = lambda key, val, plugin_id=None: store.__setitem__(key, val)
    plugin.get_data = lambda key=None, plugin_id=None: store.get(key) if key else dict(store)
    plugin.del_data = lambda key, plugin_id=None: store.pop(key, None)
    return plugin, store


def test_plugin_works_out_of_box_with_multiple_plex_servers_and_no_credential_leak(tmp_path: Path) -> None:
    mp_movies = tmp_path / "mp" / "movies"
    mp_movies.mkdir(parents=True)
    sample_file = mp_movies / "Inception (2010)/Inception (2010).mp4"
    sample_file.parent.mkdir(parents=True)
    sample_file.write_bytes(b"0" * 500)

    def handler(request: httpx2.Request) -> httpx2.Response:
        host = request.url.host
        if host == "plex-official":
            if request.url.path in {"/cirvel/api/runtime/integration/v1/info", "/cirvel/health"}:
                return httpx2.Response(404)
            if request.url.path == "/identity":
                return httpx2.Response(200, json={"MediaContainer": {"machineIdentifier": "id-official", "version": "1.43.6"}})
            if request.url.path == "/library/sections":
                return httpx2.Response(
                    200,
                    json={
                        "MediaContainer": {
                            "Directory": [
                                {"key": "1", "title": "Movies", "type": "movie", "Location": [{"path": "/plex-a/movies"}]}
                            ]
                        }
                    },
                )
            if request.url.path == "/library/sections/1/all":
                return httpx2.Response(
                    200,
                    json={
                        "MediaContainer": {
                            "totalSize": 1,
                            "Metadata": [
                                {"ratingKey": "1", "Media": [{"id": 1, "Part": [{"file": "/plex-a/movies/Inception (2010)/Inception (2010).mp4", "size": 500}]}]}
                            ],
                        }
                    },
                )
        if host == "plex-cirvel":
            if request.url.path == "/cirvel/api/runtime/integration/v1/info":
                return httpx2.Response(
                    200,
                    json={
                        "api_version": 1,
                        "server_id": "id-cirvel",
                        "version": "0.1.55",
                        "boot_id": "boot-99",
                        "latest_cursor": 7,
                        "features": ["media.deleted"],
                    },
                )
            if request.url.path == "/library/sections":
                return httpx2.Response(
                    200,
                    json={
                        "MediaContainer": {
                            "Directory": [
                                {"key": "2", "title": "Empty", "type": "movie", "Location": [{"path": "/plex-b/empty"}]}
                            ]
                        }
                    },
                )
            if request.url.path == "/library/sections/2/all":
                return httpx2.Response(200, json={"MediaContainer": {"totalSize": 0}})
        return httpx2.Response(404)

    plugin, _store = _create_test_plugin(httpx2.MockTransport(handler))
    ms_configs = {
        "OfficialPlex": MediaServerConf(
            name="OfficialPlex",
            type="plex",
            enabled=True,
            config={"host": "http://plex-official:32400", "token": "TOP_SECRET_1"},
        ),
        "CirvelPlex": MediaServerConf(
            name="CirvelPlex",
            type="plex",
            enabled=True,
            config={"host": "http://plex-cirvel:32400", "token": "TOP_SECRET_2"},
        ),
        "OtherEmby": MediaServerConf(
            name="OtherEmby",
            type="emby",
            enabled=True,
            config={"host": "http://emby:8096", "apikey": "emby-key"},
        ),
    }

    with (
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch("app.plugins.cirvel.StorageHelper") as mock_storage,
        patch("app.plugins.cirvel.list_transfer_history") as mock_hist,
    ):
        mock_ms.return_value.get_configs.return_value = ms_configs
        mock_storage.return_value.get_storagies.return_value = []
        mock_hist.return_value = MagicMock(items=[], has_next=False)
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.side_effect = lambda key: (
            [TransferDirectoryConf(library_storage="local", library_path=str(mp_movies)).model_dump()]
            if key == SystemConfigKey.Directories
            else []
        )

        # 不传任何配置即启用，表单里不包含地址与令牌字段。
        plugin.init_plugin(None)
        try:
            assert plugin.get_state() is True
            form_elements, defaults = plugin.get_form()
            assert defaults["enabled"] is True
            form_text = str(form_elements)
            assert "token" not in form_text.lower()
            assert "host" not in form_text.lower()

            resp = plugin.api_refresh()
            assert resp.success is True
            assert resp.data is not None
            raw_json = resp.model_dump_json()
            assert "TOP_SECRET_1" not in raw_json
            assert "TOP_SECRET_2" not in raw_json

            by_name = {srv.name: srv for srv in resp.data.servers}
            assert set(by_name.keys()) == {"OfficialPlex", "CirvelPlex"}
            assert by_name["OfficialPlex"].kind == "official_plex"
            assert by_name["CirvelPlex"].kind == "cirvel_integration"
            assert by_name["CirvelPlex"].cirvel_version == "0.1.55"

            # 自动推导成功 + 空目录列为待补充。
            assert len(resp.data.path_mappings.resolved) == 1
            assert resp.data.path_mappings.resolved[0].mp_root == str(mp_movies)
            assert len(resp.data.path_mappings.unresolved) == 1
            assert resp.data.path_mappings.unresolved[0].plex_root == "/plex-b/empty"
            # 事件拉取默认不启动。
            assert resp.data.event_polling.enabled is False
            assert resp.data.event_polling.interval_seconds == 10
        finally:
            plugin.stop_service()


def test_disables_section4_and_prompts_upgrade_when_host_lacks_dest_field() -> None:
    plugin, _ = _create_test_plugin(httpx2.MockTransport(lambda _r: httpx2.Response(404)))

    with (
        patch("app.plugins.cirvel.supports_history_deleted_dest", return_value=False),
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch("app.plugins.cirvel.StorageHelper") as mock_storage,
    ):
        mock_ms.return_value.get_configs.return_value = {}
        mock_storage.return_value.get_storagies.return_value = []
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin({})
        try:
            status = plugin.get_status()
            assert status.host_compat.history_deleted_supported is False
            assert status.host_compat.message and "升级 MoviePilot" in status.host_compat.message
            assert status.delete_sync.active is False

            page = plugin.get_page()
            assert any("升级 MoviePilot" in str(el) for el in page)
        finally:
            plugin.stop_service()


def test_on_history_deleted_is_async_and_runs_disk_io_on_dedicated_single_thread(tmp_path: Path) -> None:
    assert inspect.iscoroutinefunction(Cirvel.on_history_deleted)

    mp_hybrid = tmp_path / "hybrid" / "movies-local"
    mp_hybrid.mkdir(parents=True)

    plex_has_local = {"active": True}

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path in {"/cirvel/api/runtime/integration/v1/info", "/cirvel/health"}:
            return httpx2.Response(404)
        if request.url.path == "/identity":
            return httpx2.Response(200, json={"MediaContainer": {"machineIdentifier": "id-1"}})
        if request.url.path == "/library/sections":
            return httpx2.Response(
                200,
                json={
                    "MediaContainer": {
                        "Directory": [
                            {
                                "key": "5",
                                "title": "Hybrid Movies",
                                "type": "movie",
                                "Location": [
                                    {"path": "/plex/hybrid/movies-local"},
                                    {"path": "/plex/hybrid/movies-strm"},
                                ],
                            }
                        ]
                    }
                },
            )
        if request.url.path.endswith("/refresh"):
            return httpx2.Response(200)
        if plex_has_local["active"]:
            return httpx2.Response(
                200,
                json={
                    "MediaContainer": {
                        "totalSize": 1,
                        "Metadata": [
                            {
                                "ratingKey": "1",
                                "Media": [
                                    {"id": 1, "Part": [{"file": "/plex/hybrid/movies-local/Interstellar (2014)/Interstellar (2014).mp4"}]}
                                ],
                            }
                        ],
                    }
                },
            )
        return httpx2.Response(200, json={"MediaContainer": {"totalSize": 0}})

    plugin, _ = _create_test_plugin(httpx2.MockTransport(handler))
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
        patch("app.plugins.cirvel.StorageHelper") as mock_storage,
        patch("app.plugins.cirvel.list_transfer_history") as mock_hist,
    ):
        mock_ms.return_value.get_configs.return_value = ms_configs
        mock_storage.return_value.get_storagies.return_value = []
        mock_hist.return_value = MagicMock(items=[], has_next=False)
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin({"enabled": True, "manual_mappings": f"/plex/hybrid/movies-local => {mp_hybrid}"})
        try:
            plugin.refresh_servers_and_libraries()
            observed_threads: list[str] = []
            orig_execute = plugin.delete_sync_manager.execute_plan_on_fs_thread

            def spy_execute(plan):
                observed_threads.append(threading.current_thread().name)
                return orig_execute(plan)

            plugin.delete_sync_manager.execute_plan_on_fs_thread = spy_execute

            deleted_dir = mp_hybrid / "Interstellar (2014)"
            event = Event(
                event_type=EventType.HistoryDeleted.value,
                event_data={
                    "history_id": 1,
                    "dest": str(deleted_dir / "Interstellar (2014).mp4"),
                    "dest_storage": "local",
                    "delete_destination": True,
                    "destination_status": "deleted",
                },
            )
            asyncio.run(plugin.on_history_deleted(event))
            assert len(observed_threads) == 1
            assert observed_threads[0].startswith("cirvel-fs")
            assert deleted_dir.is_dir()

            # Plex 摘除本地版本后，后台收尾线程自动清空补回目录。
            plex_has_local["active"] = False
            plugin._wake_worker()
            import time

            deadline = time.monotonic() + 5.0
            while deleted_dir.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert not deleted_dir.exists()
            assert mp_hybrid.is_dir()
        finally:
            plugin.stop_service()
            # 确认 stop_service 可安全重复调用。
            plugin.stop_service()

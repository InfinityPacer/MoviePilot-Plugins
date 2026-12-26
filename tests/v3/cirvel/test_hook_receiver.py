"""
Cirvel 插件匿名接收接口（POST /status、POST /hook）与结构化界面数据单测。

直接加载双仓共享契约样本 fixtures/moviepilot-hook-v1.json，并通过宿主真实的
FastAPIDynamicRouteRegistry 挂载路由与 TestClient 验证鉴权、状态码、去重、落盘重发与界面数据。
"""

from __future__ import annotations

import copy
import json
import logging
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import app.plugins.cirvel as cirvel_mod
from app.adapters.web.plugin.routes import FastAPIDynamicRouteRegistry
from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.plugins.cirvel import Cirvel, _parse_hook_payload
from app.plugins.cirvel.downloader_bridge import DownloaderBridge
from app.schemas.system import MediaServerConf
from app.schemas.types import MediaSource
from app.sdk.logging import logger as host_logger
from app.sdk.security import verify_token

from tests.v3.cirvel._helpers import make_test_client
from tests.v3.cirvel.test_linked_cleanup import (
    _FakeDownloaderHelper,
    _FakeQbClient,
    _FakeTrClient,
    _FakeTrFile,
    _seed_history,
    _write_file,
)
from tests.v3.cirvel.test_subscribe_backfill import _InMemorySubscribeRepo, _make_real_subscribe_chain, _sub

_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "moviepilot-hook-v1.json"
_FIXTURE: dict[str, Any] = json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))
_LIBRARY_NEW_SAMPLES_PATH = Path(__file__).parent / "fixtures" / "library-new-samples.json"


def _mount_plugin(plugin: Cirvel, *, token_user: Any = None) -> TestClient:
    """用宿主真实动态路由注册器挂载插件全部接口，核对 allow_anonymous 与管理员鉴权边界。"""
    app = FastAPI()

    def reject_apikey() -> None:
        raise HTTPException(status_code=403, detail="apikey_required")

    if token_user is not None:
        app.dependency_overrides[verify_token] = lambda: token_user
    else:
        def _reject_token() -> None:
            raise HTTPException(status_code=403, detail="bear_required")
        app.dependency_overrides[verify_token] = _reject_token

    registry = FastAPIDynamicRouteRegistry(
        app=app,
        plugin_ids=lambda: ["Cirvel"],
        plugin_apis=lambda _pid: [
            {**api, "path": f"/Cirvel{api['path']}"}
            for api in plugin.get_api()
        ],
        verify_token=verify_token,
        verify_apikey=reject_apikey,
        prefix="/api/v1/plugin",
        log=logging.getLogger("test.cirvel.routes"),
    )
    registry.update("Cirvel", "add")
    return TestClient(app)


def _wait_until(pred: Callable[[], bool], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    return False


def _make_runtime_plugin(
    plex_handler: Callable[[str, str], tuple[int, Any]],
    *,
    helper: _FakeDownloaderHelper | None = None,
    store: dict[str, Any] | None = None,
    subscribe_chain_factory: Any = None,
    clock: Any = time.time,
) -> tuple[Cirvel, dict[str, Any], list[dict[str, Any]]]:
    http_client, _ = make_test_client(lambda h, p, _q: plex_handler(h, p))

    data_store = store if store is not None else {}
    saved_cfgs: list[dict[str, Any]] = []
    bridge = DownloaderBridge(helper_factory=lambda: helper) if helper is not None else None  # type: ignore[arg-type]
    kwargs: dict[str, Any] = {"http_client": http_client, "downloader_bridge": bridge, "clock": clock}
    if subscribe_chain_factory is not None:
        kwargs["subscribe_chain_factory"] = subscribe_chain_factory
    plugin = Cirvel(**kwargs)
    plugin.save_data = lambda k, v, plugin_id=None: data_store.__setitem__(k, v)
    async def _async_save(k: str, v: Any, plugin_id: Any = None) -> None:
        data_store[k] = v
    plugin.async_save_data = _async_save  # type: ignore[method-assign]
    plugin.get_data = lambda k=None, plugin_id=None: data_store.get(k) if k else dict(data_store)
    plugin.update_config = lambda cfg, plugin_id=None: saved_cfgs.append(dict(cfg)) or True
    return plugin, data_store, saved_cfgs


def _post_hook_multipart(
    client: TestClient,
    payload: dict[str, Any] | str,
    *,
    headers: dict[str, str] | None = None,
    field_name: str = "payload",
) -> Any:
    """按共享样例约定构造不带 filename 的 multipart/form-data 表单字段。"""
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return client.post(
        _FIXTURE["hook"]["path"],
        files={field_name: (None, text)},
        headers=headers or {},
    )


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    TransferHistoryOper().truncate()
    DownloadHistoryOper().truncate_files()
    DownloadHistoryOper().truncate()


def test_status_auth_known_unknown_rotate_disabled_and_no_key_in_logs() -> None:
    """POST /status：正确密钥、错/空/缺密钥 401、换密钥后旧密钥失效、停用 404、增删 Plex 立即反映、日志无密钥。"""
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    header_name = _FIXTURE["header"]
    status_path = _FIXTURE["status"]["path"]

    def plex_handler(_host: str, path: str) -> tuple[int, Any]:
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    ms_holder: dict[str, MediaServerConf] = {
        "HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})
    }
    plugin, _store, _saved = _make_runtime_plugin(plex_handler)
    client = _mount_plugin(plugin)

    log_records: list[str] = []
    with (
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch.object(host_logger, "info", side_effect=lambda m, *a, **kw: log_records.append(str(m))),
        patch.object(host_logger, "warning", side_effect=lambda m, *a, **kw: log_records.append(str(m))),
        patch.object(host_logger, "error", side_effect=lambda m, *a, **kw: log_records.append(str(m))),
    ):
        mock_ms.return_value.get_configs.side_effect = lambda: dict(ms_holder)
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": True})
        try:
            key1 = plugin.get_status().connection.plugin_key
            assert len(key1) == 48

            # GET /status 仍受 bear 鉴权保护，POST /status 走匿名路由由插件自验 X-Cirvel-Key
            assert client.get(status_path).status_code == 403

            # 1. 缺头 / 空头 / 错密钥 -> 401
            assert client.post(status_path, json={"server_uuid": known_uuid}).status_code == _FIXTURE["auth"]["missing_or_empty_key_status"]
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: ""}).status_code == 401
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: "wrong-key"}).status_code == _FIXTURE["auth"]["wrong_key_status"]

            # 2. 正确密钥 + 已知 Plex -> 200，结构与共享样例兼容且包含 play_notify/alert_notify 默认关
            r_ok = client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: key1})
            assert r_ok.status_code == _FIXTURE["status"]["responses"]["ok"]["status"]
            body_ok = r_ok.json()
            expected_ok = copy.deepcopy(_FIXTURE["status"]["responses"]["ok"]["body"])
            expected_ok["features"]["play_notify"] = False
            expected_ok["features"]["alert_notify"] = False
            assert body_ok == expected_ok
            assert plugin.get_status().connection.connected is True
            assert plugin.get_status().connection.last_server_name == "HomePlex"

            # 3. 未知服务器 uuid -> 200 server_known=False
            r_unk = client.post(status_path, json={"server_uuid": "other-uuid"}, headers={header_name: key1})
            assert r_unk.status_code == 200
            assert r_unk.json()["server_known"] is False

            # 4. 从 MoviePilot 移除该 Plex 后再测连接 -> 立即返回 server_known=False（不返回陈旧缓存）
            ms_holder.clear()
            r_removed = client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: key1})
            assert r_removed.status_code == 200 and r_removed.json()["server_known"] is False

            # 5. 重新加回 Plex 后再测连接 -> 立即返回 server_known=True
            ms_holder["HomePlex"] = MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})
            r_readded = client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: key1})
            assert r_readded.status_code == 200 and r_readded.json()["server_known"] is True

            # 6. 非法 JSON -> 400
            assert client.post(status_path, content=b"{bad", headers={header_name: key1}).status_code == 400
            assert client.post(status_path, json={"server_uuid": 123}, headers={header_name: key1}).status_code == 400

            # 7. 换密钥后旧密钥立刻 401，新密钥 200
            regen = plugin.api_regenerate_key()
            assert regen.success is True and regen.data is not None
            key2 = regen.data.connection.plugin_key
            assert key2 != key1
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: key1}).status_code == 401
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: key2}).status_code == 200

            # 8. 插件里密钥为空 -> 一律 401（哪怕对方也传空头）
            plugin._plugin_key = ""
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: ""}).status_code == 401
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: key2}).status_code == 401
            plugin._plugin_key = key2

            # 9. 插件停用 -> 优先返回 404（即便没带密钥或密钥错误，也不误报 401）
            plugin.init_plugin({"enabled": False, "plugin_key": key2})
            assert client.post(status_path, json={"server_uuid": known_uuid}).status_code == _FIXTURE["auth"]["plugin_disabled_or_uninstalled_status"]
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: "wrong"}).status_code == 404
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: key2}).status_code == 404

            joined_logs = "\n".join(log_records)
            assert key1 not in joined_logs and key2 not in joined_logs
        finally:
            plugin.stop_service()


def test_hook_fixture_samples_dedup_ignores_503_persist_retry_400_and_404(tmp_path: Path) -> None:
    """POST /hook 完整覆盖共享样本、重复事件、三种 200 忽略、两种 503、落盘失败重发补上、400 与停用 404。"""
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    header_name = _FIXTURE["header"]
    samples = _FIXTURE["hook"]["samples"]

    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    (lib_root / "movies").mkdir(parents=True)
    (lib_root / "shows").mkdir(parents=True)

    # 准备 Interstellar（对应 media_deleted_movie 样本）与 The Office S01E01（对应 media_deleted_episode 样本）
    mv_bytes = b"interstellar-local-bytes"
    mv_src = dl_root / "qb" / "Interstellar.2014" / "Interstellar.mkv"
    mv_dest = lib_root / "movies" / "Interstellar (2014)" / "Interstellar.mkv"
    _write_file(mv_src, mv_bytes)
    _write_file(mv_dest, mv_bytes)
    hid_mv = _seed_history(src=mv_src, dest=mv_dest, title="Interstellar", year="2014", downloader="qb", download_hash="h-interstellar", image="https://img/interstellar.jpg")
    mv_dest.unlink()

    ep_bytes = b"office-pilot-bytes"
    ep_src = dl_root / "qb" / "The.Office.S01" / "S01E01.mkv"
    ep_dest = lib_root / "shows" / "The Office" / "Season 01" / "S01E01.mkv"
    _write_file(ep_src, ep_bytes)
    _write_file(ep_dest, ep_bytes)
    hid_ep = _seed_history(src=ep_src, dest=ep_dest, mtype="电视剧", title="The Office", year="2005", seasons="S01", episodes="E01", downloader="qb", download_hash="h-office", image="https://img/office.jpg")
    ep_dest.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-interstellar", name="Interstellar.2014", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "Interstellar.2014/Interstellar.mkv", "size": len(mv_bytes), "priority": 1}])
    qb.add_torrent(thash="h-office", name="The.Office.S01", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "The.Office.S01/S01E01.mkv", "size": len(ep_bytes), "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)

    plex_state = {"identity_ok": True}

    def plex_handler(_host: str, path: str) -> tuple[int, Any]:
        if path == "/identity":
            if not plex_state["identity_ok"]:
                return 503, {}
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    ms_configs = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}
    plugin, store, _ = _make_runtime_plugin(plex_handler, helper=helper)
    client = _mount_plugin(plugin)

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": True})
        try:
            key = plugin.get_status().connection.plugin_key
            auth = {header_name: key}
            assert _wait_until(lambda: plugin._initial_sync_done and any(s.server_id == known_uuid for s in plugin.get_status().servers))

            # 1. 鉴权失败 -> 401
            assert _post_hook_multipart(client, samples["media_deleted_movie"]).status_code == 401
            assert _post_hook_multipart(client, samples["media_deleted_movie"], headers={header_name: "bad"}).status_code == 401

            # 2. 畸形请求 -> 全部 400，绝不 500
            assert client.post(_FIXTURE["hook"]["path"], content=b"not-multipart", headers={**auth, "Content-Type": "application/json"}).status_code == 400
            assert _post_hook_multipart(client, samples["media_deleted_movie"], headers=auth, field_name="wrong_field").status_code == 400
            assert _post_hook_multipart(client, "{bad json", headers=auth).status_code == 400
            assert _post_hook_multipart(client, "[]", headers=auth).status_code == 400
            for mutate in (
                lambda p: p.pop("event"),
                lambda p: p["Server"].pop("uuid"),
                lambda p: p["Extra"].pop("event_id"),
                lambda p: p["Extra"].__setitem__("deleted_parts", "not-a-list"),
                lambda p: p["Extra"].__setitem__("deleted_parts", [{"bad": 1}]),
            ):
                bad = copy.deepcopy(samples["media_deleted_movie"])
                mutate(bad)
                assert _post_hook_multipart(client, bad, headers=auth).status_code == 400

            # 3. 两种 503：(a) 插件尚未就绪 (_ready=False)；(b) 已配 Plex 未读到身份 (server_id=None)
            plugin._ready = False
            assert _post_hook_multipart(client, samples["media_deleted_movie"], headers=auth).status_code == 503
            plugin._ready = True

            plugin._servers["HomePlex"] = plugin._servers["HomePlex"].model_copy(update={"server_id": None})
            assert _post_hook_multipart(client, samples["media_deleted_movie"], headers=auth).status_code == 503
            plugin._servers["HomePlex"] = plugin._servers["HomePlex"].model_copy(update={"server_id": known_uuid})

            # 4. 三种 200 忽略：未知服务器、不认识的事件类型、联动清理关闭
            other_srv = copy.deepcopy(samples["media_deleted_movie"])
            other_srv["Server"]["uuid"] = "confirmed-unknown-uuid"
            r_ig1 = _post_hook_multipart(client, other_srv, headers=auth)
            assert r_ig1.status_code == 200 and r_ig1.json()["reason"] == "server_unknown"

            unknown_ev = copy.deepcopy(samples["media_deleted_movie"])
            unknown_ev["event"] = "media.scrobble"
            r_ig2 = _post_hook_multipart(client, unknown_ev, headers=auth)
            assert r_ig2.status_code == 200 and r_ig2.json()["reason"] == "unsupported_event"

            plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"])
            r_ig3 = _post_hook_multipart(client, samples["media_deleted_movie"], headers=auth)
            assert r_ig3.status_code == 200 and r_ig3.json()["reason"] == "linked_cleanup_disabled"
            assert mv_src.exists() and TransferHistoryOper().get(hid_mv) is not None
            plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"])

            # 5. 任务落盘失败 -> 503 且不删文件；恢复后重发同一事件 -> 200 并清理完成
            mv_payload = copy.deepcopy(samples["media_deleted_movie"])
            mv_payload["Extra"]["deleted_parts"][0]["size"] = len(mv_bytes)
            orig_save = plugin.save_data

            def fail_tasks(k: str, v: Any, plugin_id: Any = None) -> None:
                if k == "cleanup_tasks":
                    raise OSError("disk full")
                orig_save(k, v, plugin_id)

            plugin.save_data = fail_tasks  # type: ignore[method-assign]
            assert _post_hook_multipart(client, mv_payload, headers=auth).status_code == 503
            assert mv_src.exists() and TransferHistoryOper().get(hid_mv) is not None and plugin.get_status().linked_cleanup.tasks == []

            plugin.save_data = orig_save  # type: ignore[method-assign]
            r_mv = _post_hook_multipart(client, mv_payload, headers=auth)
            assert r_mv.status_code == 200 and r_mv.json()["status"] == "accepted"
            assert _wait_until(lambda: not mv_src.exists() and "h-interstellar" not in qb.torrents and TransferHistoryOper().get(hid_mv) is None)

            # 6. 重复推送同一 event_id -> 200 且绝不二次执行（重新放回文件验证）
            _write_file(mv_src, mv_bytes)
            _write_file(mv_dest, mv_bytes)
            hid_mv_again = _seed_history(src=mv_src, dest=mv_dest, title="Interstellar", year="2014", downloader=None, download_hash=None)
            mv_dest.unlink()
            assert _post_hook_multipart(client, mv_payload, headers=auth).status_code == 200
            time.sleep(0.15)
            assert mv_src.exists() and TransferHistoryOper().get(hid_mv_again) is not None

            # 7. 验证另外两个共享样本：剧集本地删除 + 未匹配 STRM（size=null, year=null）
            ep_payload = copy.deepcopy(samples["media_deleted_episode"])
            ep_payload["Extra"]["deleted_parts"][0]["size"] = len(ep_bytes)
            assert _post_hook_multipart(client, ep_payload, headers=auth).status_code == 200
            assert _wait_until(lambda: not ep_src.exists() and "h-office" not in qb.torrents and TransferHistoryOper().get(hid_ep) is None)

            strm_res = _post_hook_multipart(client, samples["media_deleted_strm_unmatched"], headers=auth)
            assert strm_res.status_code == 200
            assert _wait_until(lambda: any(a.title == "Unmatched Cut" for a in plugin.get_status().linked_cleanup.recent_activities))

            # 8. 插件停用 -> 404
            plugin.init_plugin({"enabled": False, "plugin_key": key})
            assert _post_hook_multipart(client, mv_payload, headers=auth).status_code == 404
            assert _post_hook_multipart(client, mv_payload).status_code == 404
        finally:
            plugin.stop_service()


def test_structured_ui_data_all_five_attention_categories_and_merged_recent_activity(tmp_path: Path) -> None:
    """正式页面数据结构：五类待处理精准分类，同次删除合成一条最近动态（海报来自记录无联网、结构化文件与种子）。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    (lib_root / "movies").mkdir(parents=True)
    (lib_root / "tv").mkdir(parents=True)
    empty_drop = tmp_path / "dropped-disk"
    empty_drop.mkdir()

    qb = _FakeQbClient()
    tr = _FakeTrClient()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)

    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    net_calls: list[str] = []

    def plex_handler(_host: str, path: str) -> tuple[int, Any]:
        net_calls.append(path)
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    clock_box = [10000.0]
    plugin, _store, _ = _make_runtime_plugin(plex_handler, helper=helper, clock=lambda: clock_box[0])
    ms_configs = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin._download_roots = (dl_root.as_posix(), empty_drop.as_posix())
        plugin._configured_roots = ((lib_root / "movies").as_posix(), (lib_root / "tv").as_posix())
        plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"])

        # A. 同一 request_id 删整季 2 集 + 伴随海报 -> 合并为 1 条结构化最近动态，种子从 kept 升级为 removed
        pack = dl_root / "qb" / "Office.S01"
        e1, e2, nfo = pack / "E01.mkv", pack / "E02.mkv", pack / "tvshow.nfo"
        _write_file(e1, b"1" * 1200)
        _write_file(e2, b"2" * 1800)
        _write_file(nfo, b"<tvshow/>")
        d1 = lib_root / "tv" / "The Office (2005)" / "Season 01" / "The Office - S01E01.mkv"
        d2 = lib_root / "tv" / "The Office (2005)" / "Season 01" / "The Office - S01E02.mkv"
        _write_file(d1, b"1" * 1200)
        _write_file(d2, b"2" * 1800)
        _seed_history(src=e1, dest=d1, mtype="电视剧", title="The Office", year="2005", seasons="S01", episodes="E01", downloader="qb", download_hash="h-pack", image="https://image.tmdb.org/office.jpg")
        _seed_history(src=e2, dest=d2, mtype="电视剧", title="The Office", year="2005", seasons="S01", episodes="E02", downloader="qb", download_hash="h-pack", image="https://image.tmdb.org/office.jpg")
        d1.unlink()
        d2.unlink()
        qb.add_torrent(
            thash="h-pack", name="Office.S01", save_path=(dl_root / "qb").as_posix(),
            files=[
                {"id": 0, "name": "Office.S01/E01.mkv", "size": 1200, "priority": 1},
                {"id": 1, "name": "Office.S01/E02.mkv", "size": 1800, "priority": 1},
                {"id": 2, "name": "Office.S01/tvshow.nfo", "size": nfo.stat().st_size, "priority": 1},
            ],
        )

        from app.plugins.cirvel.schemas import IntegrationEvent, IntegrationEventItem, IntegrationEventPart

        req_id = "req-batch-office"
        ev1 = IntegrationEvent(
            event_id="ev-ui-1", type="media.deleted", time=1766700000, request_id=req_id,
            item=IntegrationEventItem(type="episode", title="Pilot", show_title="The Office", year=2005, season=1, episode=1),
            deleted_parts=[IntegrationEventPart(path="/plex/The Office (2005)/Season 01/The Office - S01E01.mkv", kind="local", size=1200)],
        )
        ev2 = IntegrationEvent(
            event_id="ev-ui-2", type="media.deleted", time=1766700001, request_id=req_id,
            item=IntegrationEventItem(type="episode", title="Diversity Day", show_title="The Office", year=2005, season=1, episode=2),
            deleted_parts=[IntegrationEventPart(path="/plex/The Office (2005)/Season 01/The Office - S01E02.mkv", kind="local", size=1800)],
        )

        # 第 1 集删完：种子暂留在 kept_torrents，带下载器名与原因
        plugin._linked_cleanup.accept_events(f"id:{known_uuid}", [ev1])
        plugin._linked_cleanup.process_pending()
        acts1 = plugin.get_status().linked_cleanup.recent_activities
        assert len(acts1) == 1
        a1 = acts1[0]
        assert a1.title == "The Office" and a1.year == 2005 and a1.media_type == "tv"
        assert a1.poster == "https://image.tmdb.org/office.jpg" and net_calls == []
        assert a1.item_count == 1 and a1.freed_bytes == 1200
        assert [(f.name, f.size) for f in a1.deleted_files] == [("E01.mkv", 1200)]
        assert len(a1.kept_torrents) == 1 and a1.kept_torrents[0].name == "Office.S01" and a1.kept_torrents[0].downloader == "qb"
        assert a1.kept_torrents[0].reason and "E02.mkv" in a1.kept_torrents[0].reason

        # 第 2 集删完：同 request_id 合并为同一条动态，种子从 kept_torrents 移入 removed_torrents，含伴随文件大小
        plugin._linked_cleanup.accept_events(f"id:{known_uuid}", [ev2])
        plugin._linked_cleanup.process_pending()
        acts2 = plugin.get_status().linked_cleanup.recent_activities
        assert len(acts2) == 1
        a2 = acts2[0]
        assert a2.item_count == 2 and a2.deleted_history_count == 2 and len(a2.deleted_history_ids) == 2
        assert a2.freed_bytes == 1200 + 1800 + len(b"<tvshow/>")
        assert {f.name: f.size for f in a2.deleted_files} == {"E01.mkv": 1200, "E02.mkv": 1800, "tvshow.nfo": len(b"<tvshow/>")}
        assert [(t.name, t.downloader) for t in a2.removed_torrents] == [("Office.S01", "qb")]
        assert a2.kept_torrents == []
        assert "h-pack" not in a2.summary and plugin.get_page() is None

        # B. 触发全部 5 种待处理类别：protected_tag, torrent_active, disk_offline, manual_check, downloader_offline
        def _ev(eid: str, title: str, sz: int) -> IntegrationEvent:
            return IntegrationEvent(
                event_id=eid, type="media.deleted", time=1766700010, request_id=f"r-{eid}",
                item=IntegrationEventItem(type="movie", title=title, year=2024),
                deleted_parts=[IntegrationEventPart(path=f"/plex/{title} (2024)/{title} (2024).mkv", kind="local", size=sz)],
            )

        # 1. protected_tag
        s_tag, d_tag = dl_root / "t1" / "TagM.mkv", lib_root / "movies" / "TagM (2024)" / "TagM (2024).mkv"
        _write_file(s_tag, b"tag-data")
        _write_file(d_tag, b"tag-data")
        _seed_history(src=s_tag, dest=d_tag, title="TagM", year="2024", downloader="qb", download_hash="h-tag")
        d_tag.unlink()
        qb.add_torrent(thash="h-tag", name="TagM.mkv", save_path=(dl_root / "t1").as_posix(), files=[{"id": 0, "name": "TagM.mkv", "size": s_tag.stat().st_size, "priority": 1}], tags="H&R")

        # 2. torrent_active
        s_act, d_act = dl_root / "t2" / "ActM.mkv", lib_root / "movies" / "ActM (2024)" / "ActM (2024).mkv"
        _write_file(s_act, b"act-data")
        _write_file(d_act, b"act-data")
        _seed_history(src=s_act, dest=d_act, title="ActM", year="2024", downloader="qb", download_hash="h-act")
        d_act.unlink()
        qb.add_torrent(thash="h-act", name="ActM.mkv", save_path=(dl_root / "t2").as_posix(), files=[{"id": 0, "name": "ActM.mkv", "size": s_act.stat().st_size, "priority": 1}], state="downloading", progress=0.4, amount_left=10, completion_on=-1)

        # 3. disk_offline
        s_disk, d_disk = empty_drop / "DiskM.mkv", lib_root / "movies" / "DiskM (2024)" / "DiskM (2024).mkv"
        _write_file(d_disk, b"disk-data")
        _seed_history(src=s_disk, dest=d_disk, src_fileitem={"storage": "local", "path": s_disk.as_posix(), "size": 9}, title="DiskM", year="2024", downloader=None, download_hash=None, add_download_file=False)
        d_disk.unlink()

        # 4. manual_check（源文件大小变化）
        s_man, d_man = dl_root / "t4" / "ManM.mkv", lib_root / "movies" / "ManM (2024)" / "ManM (2024).mkv"
        _write_file(s_man, b"man-data")
        _write_file(d_man, b"man-data")
        _seed_history(src=s_man, dest=d_man, title="ManM", year="2024", downloader=None, download_hash=None)
        d_man.unlink()
        _write_file(s_man, b"man-data-changed")

        # 5. downloader_offline（主下载器 tr 离线）
        s_dl, d_dl = dl_root / "t5" / "DlOffM.mkv", lib_root / "movies" / "DlOffM (2024)" / "DlOffM (2024).mkv"
        _write_file(s_dl, b"dloff-data")
        _write_file(d_dl, b"dloff-data")
        _seed_history(src=s_dl, dest=d_dl, title="DlOffM", year="2024", downloader="tr", download_hash="h-dloff")
        d_dl.unlink()
        tr.error_flag = True

        plugin._linked_cleanup.accept_events(
            f"id:{known_uuid}",
            [
                _ev("ev-cat-1", "TagM", s_tag.stat().st_size),
                _ev("ev-cat-2", "ActM", s_act.stat().st_size),
                _ev("ev-cat-3", "DiskM", 9),
                _ev("ev-cat-4", "ManM", len(b"man-data")),
                _ev("ev-cat-5", "DlOffM", s_dl.stat().st_size),
            ],
        )
        plugin._linked_cleanup.process_pending()

        items_by_title = {item.title: item for item in plugin.get_status().linked_cleanup.attention_items}
        assert items_by_title["TagM"].category == "protected_tag" and items_by_title["TagM"].year == 2024
        assert items_by_title["ActM"].category == "torrent_active" and items_by_title["ActM"].year == 2024
        assert items_by_title["DiskM"].category == "disk_offline" and items_by_title["DiskM"].year == 2024
        assert items_by_title["ManM"].category == "manual_check" and items_by_title["ManM"].year == 2024
        assert items_by_title["DlOffM"].category == "downloader_offline" and items_by_title["DlOffM"].year == 2024


def test_admin_only_routes_reject_regular_user_and_allow_admin() -> None:
    """五个登录接口仅允许管理员访问，普通用户一律 403，管理员全部放行。"""
    plugin, _store, _ = _make_runtime_plugin(lambda _h, _p: (404, {}))
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = {}
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin.init_plugin({"enabled": True})
        try:
            regular_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=False))
            admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=True))

            cases = [
                ("GET", "/api/v1/plugin/Cirvel/status", None),
                ("POST", "/api/v1/plugin/Cirvel/refresh", None),
                ("POST", "/api/v1/plugin/Cirvel/key/regenerate", None),
                ("POST", "/api/v1/plugin/Cirvel/tasks/retry", {"task_id": "t1"}),
                ("POST", "/api/v1/plugin/Cirvel/tasks/ignore", {"task_id": "t1"}),
                ("POST", "/api/v1/plugin/Cirvel/plexmatch/backfill", None),
                ("POST", "/api/v1/plugin/Cirvel/notify/test", None),
            ]
            for method, url, body in cases:
                r_user = regular_client.request(method, url, json=body)
                assert r_user.status_code == 403, f"regular user must get 403 on {method} {url}"
                r_admin = admin_client.request(method, url, json=body)
                assert r_admin.status_code == 200, f"admin must get 200 on {method} {url}"
        finally:
            plugin.stop_service()


def test_contact_uses_async_save_data_and_non_ascii_key_returns_401() -> None:
    """最近连接时间走 async_save_data 而非同步 save_data；非 ASCII 密钥请求头返回 401 而非 500。"""
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    header_name = _FIXTURE["header"]
    status_path = _FIXTURE["status"]["path"]

    def plex_handler(_h: str, path: str) -> tuple[int, Any]:
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    plugin, store, _ = _make_runtime_plugin(plex_handler)
    sync_keys: list[str] = []
    async_keys: list[str] = []
    plugin.save_data = lambda k, v, plugin_id=None: (sync_keys.append(k), store.__setitem__(k, v))

    async def spy_async_save(k: str, v: Any, plugin_id: Any = None) -> None:
        async_keys.append(k)
        store[k] = v

    plugin.async_save_data = spy_async_save  # type: ignore[method-assign]
    client = _mount_plugin(plugin)

    ms_configs = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": False})
        try:
            key = plugin.get_status().connection.plugin_key
            # 带非 ASCII 字节的密钥请求头必须回 401，不能触发 compare_digest TypeError 变 500
            non_ascii_hdr = [(header_name.encode("ascii"), "密钥".encode("utf-8"))]
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers=non_ascii_hdr).status_code == 401
            assert client.post(
                _FIXTURE["hook"]["path"],
                files={"payload": (None, json.dumps(_FIXTURE["hook"]["samples"]["media_deleted_movie"]))},
                headers=non_ascii_hdr,
            ).status_code == 401

            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: key}).status_code == 200
            assert "cirvel_connection" in async_keys
            assert "cirvel_connection" not in sync_keys
        finally:
            plugin.stop_service()


def test_identity_failure_skips_libraries_and_status_refresh_caps_timeout(monkeypatch) -> None:
    """身份没读到的 Plex 不再读媒体库；测试连接刷新超时按已知快照快速返回 200。"""
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    header_name = _FIXTURE["header"]
    status_path = _FIXTURE["status"]["path"]
    monkeypatch.setattr(cirvel_mod, "_STATUS_REFRESH_TIMEOUT_SECONDS", 0.15)

    calls: list[tuple[str, str]] = []
    slow_gate = threading.Event()

    def plex_handler(host: str, path: str) -> tuple[int, Any]:
        calls.append((host, path))
        if host == "plex-dead":
            return 503, {}
        if host == "plex-slow":
            slow_gate.wait(timeout=3.0)
            return 503, {}
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    ms_holder = {
        "DeadPlex": MediaServerConf(name="DeadPlex", type="plex", enabled=True, config={"host": "http://plex-dead:32400", "token": "tok"}),
        "GoodPlex": MediaServerConf(name="GoodPlex", type="plex", enabled=True, config={"host": "http://plex-good:32400", "token": "tok"}),
    }
    plugin, _store, _ = _make_runtime_plugin(plex_handler)

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms, _mount_plugin(plugin) as client:
        mock_ms.return_value.get_configs.side_effect = lambda: dict(ms_holder)
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin.init_plugin({"enabled": True})
        try:
            assert _wait_until(lambda: plugin._initial_sync_done)
            # 1. DeadPlex /identity 失败后，绝不请求其 /library/sections
            assert ("plex-dead", "/identity") in calls
            assert ("plex-dead", "/library/sections") not in calls

            # 2. 新增一台会阻塞的慢 Plex：测试连接对已知在线 Plex 应在超时封顶内按已知缓存返回 200
            ms_holder["SlowPlex"] = MediaServerConf(name="SlowPlex", type="plex", enabled=True, config={"host": "http://plex-slow:32400", "token": "tok"})
            key = plugin.get_status().connection.plugin_key
            t0 = time.monotonic()
            resp = client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: key})
            elapsed = time.monotonic() - t0
            assert resp.status_code == 200 and resp.json()["server_known"] is True
            assert elapsed < 1.0
        finally:
            slow_gate.set()
            plugin.stop_service()


def test_regenerate_key_persists_before_activating_and_logs_only_error_type() -> None:
    """换密钥先落盘成功再生效；落盘失败保留旧密钥、告知用户且日志只记录错误类型不带出参数。"""
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    header_name = _FIXTURE["header"]
    status_path = _FIXTURE["status"]["path"]

    def plex_handler(_h: str, path: str) -> tuple[int, Any]:
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        return 200, {"MediaContainer": {"Directory": []}}

    plugin, _store, _ = _make_runtime_plugin(plex_handler)
    client = _mount_plugin(plugin)
    warn_logs: list[str] = []

    with (
        patch("app.plugins.cirvel.MediaServerHelper") as mock_ms,
        patch.object(host_logger, "warning", side_effect=lambda m, *a, **kw: warn_logs.append(str(m))),
    ):
        mock_ms.return_value.get_configs.return_value = {
            "HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})
        }
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin.init_plugin({"enabled": True})
        try:
            old_key = plugin.get_status().connection.plugin_key
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: old_key}).status_code == 200

            # 模拟落盘返回 False -> 失败且保留旧密钥
            plugin.update_config = lambda _cfg, plugin_id=None: False
            r_false = plugin.api_regenerate_key()
            assert r_false.success is False and plugin.get_status().connection.plugin_key == old_key
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: old_key}).status_code == 200

            # 模拟落盘抛含敏感参数的异常 -> 失败、保留旧密钥、日志只写异常类型
            def fail_with_secret(cfg: dict[str, Any], plugin_id: Any = None) -> bool:
                raise RuntimeError(f"db error params=LEAK_SENTINEL_{cfg.get('plugin_key')}")

            plugin.update_config = fail_with_secret
            r_exc = plugin.api_regenerate_key()
            assert r_exc.success is False and plugin.get_status().connection.plugin_key == old_key
            assert client.post(status_path, json={"server_uuid": known_uuid}, headers={header_name: old_key}).status_code == 200
            assert any("RuntimeError" in line for line in warn_logs)
            assert all("LEAK_SENTINEL" not in line and old_key not in line for line in warn_logs)
        finally:
            plugin.stop_service()


def test_same_name_torrents_counted_separately_and_hardlink_freed_bytes_once(tmp_path: Path) -> None:
    """同下载器同名不同哈希辅种按种子本身计数，页面只显示名称；硬链接只在删最后一份时计入释放空间。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    (lib_root / "tv").mkdir(parents=True)
    (lib_root / "movies").mkdir(parents=True)

    qb = _FakeQbClient()
    tr = _FakeTrClient()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)

    plugin, _store, _ = _make_runtime_plugin(lambda _h, _p: (404, {}), helper=helper)
    plugin._download_roots = (dl_root.as_posix(),)
    plugin._configured_roots = ((lib_root / "tv").as_posix(), (lib_root / "movies").as_posix())
    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"])

    from app.plugins.cirvel.schemas import IntegrationEvent, IntegrationEventItem, IntegrationEventPart

    # A. 同下载器 qb 下两个同名不同 hash 的跨站整季辅种 -> 删 2 集后移除 2 个种子，页面只显名字不显 hash
    pack = dl_root / "shared" / "CrossPack.S01"
    e1, e2 = pack / "E01.mp4", pack / "E02.mp4"
    _write_file(e1, b"A" * 1024)
    _write_file(e2, b"B" * 1536)
    d1 = lib_root / "tv" / "CrossPack (2025)" / "Season 01" / "CrossPack - S01E01.mp4"
    d2 = lib_root / "tv" / "CrossPack (2025)" / "Season 01" / "CrossPack - S01E02.mp4"
    _write_file(d1, b"A" * 1024)
    _write_file(d2, b"B" * 1536)
    _seed_history(src=e1, dest=d1, mtype="电视剧", title="CrossPack", year="2025", seasons="S01", episodes="E01", downloader="qb", download_hash="h-site-a")
    _seed_history(src=e2, dest=d2, mtype="电视剧", title="CrossPack", year="2025", seasons="S01", episodes="E02", downloader="qb", download_hash="h-site-a")
    d1.unlink()
    d2.unlink()
    files_spec = [
        {"id": 0, "name": "CrossPack.S01/E01.mp4", "size": 1024, "priority": 1},
        {"id": 1, "name": "CrossPack.S01/E02.mp4", "size": 1536, "priority": 1},
    ]
    qb.add_torrent(thash="h-site-a", name="CrossPack.S01", save_path=(dl_root / "shared").as_posix(), files=files_spec)
    qb.add_torrent(thash="h-site-b", name="CrossPack.S01", save_path=(dl_root / "shared").as_posix(), files=files_spec)

    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-dup-1", type="media.deleted", time=1766700000, request_id="req-dup-t",
            item=IntegrationEventItem(type="episode", title="E01", show_title="CrossPack", year=2025, season=1, episode=1),
            deleted_parts=[IntegrationEventPart(path="/plex/CrossPack (2025)/Season 01/CrossPack - S01E01.mp4", kind="local", size=1024)],
        ),
    ])
    plugin._linked_cleanup.process_pending()
    act_mid = plugin.get_status().linked_cleanup.recent_activities[0]
    assert len(act_mid.kept_torrents) == 2

    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-dup-2", type="media.deleted", time=1766700001, request_id="req-dup-t",
            item=IntegrationEventItem(type="episode", title="E02", show_title="CrossPack", year=2025, season=1, episode=2),
            deleted_parts=[IntegrationEventPart(path="/plex/CrossPack (2025)/Season 01/CrossPack - S01E02.mp4", kind="local", size=1536)],
        ),
    ])
    plugin._linked_cleanup.process_pending()
    act_done = plugin.get_status().linked_cleanup.recent_activities[0]
    assert len(act_done.removed_torrents) == 2 and act_done.kept_torrents == []
    assert "移除 2 个种子" in act_done.summary
    assert "h-site-a" not in act_done.summary and "h-site-b" not in act_done.summary

    # B. 硬链接空间释放：2 份硬链接全删 -> 只计 1 份（2048 字节）；若有第 3 份未删 -> 计 0 字节
    payload = b"H" * 2048
    hl1 = dl_root / "hl1" / "HardMovie" / "HardMovie.mp4"
    hl2 = dl_root / "hl2" / "HardMovieCopy" / "hl.mp4"
    _write_file(hl1, payload)
    hl2.parent.mkdir(parents=True)
    os.link(hl1, hl2)
    dm1 = lib_root / "movies" / "HardMovie (2025)" / "HardMovie (2025).mp4"
    dm1.parent.mkdir(parents=True)
    os.link(hl1, dm1)
    _seed_history(src=hl1, dest=dm1, title="HardMovie", year="2025", downloader="qb", download_hash="h-hl-1")
    dm1.unlink()
    qb.add_torrent(thash="h-hl-1", name="HardMovie", save_path=(dl_root / "hl1").as_posix(), files=[{"id": 0, "name": "HardMovie/HardMovie.mp4", "size": 2048, "priority": 1}])
    tr.add_torrent(thash="h-hl-2", name="HardMovieCopy", download_dir=(dl_root / "hl2").as_posix(), files=[_FakeTrFile(id=0, name="HardMovieCopy/hl.mp4", size=2048)])

    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-hl-all", type="media.deleted", time=1766700010, request_id="req-hl-all",
            item=IntegrationEventItem(type="movie", title="HardMovie", year=2025),
            deleted_parts=[IntegrationEventPart(path="/plex/HardMovie (2025)/HardMovie (2025).mp4", kind="local", size=2048)],
        ),
    ])
    plugin._linked_cleanup.process_pending()
    act_hl = plugin.get_status().linked_cleanup.recent_activities[0]
    assert len(act_hl.deleted_files) == 2
    assert act_hl.freed_bytes == 2048

    # 额外留第 3 份硬链接在别处 -> 删掉主辅两份后并未真正释放空间，freed_bytes 必须为 0
    hl_a = dl_root / "hl3a" / "ThirdLink" / "ThirdLink.mp4"
    hl_b = dl_root / "hl3b" / "ThirdCopy" / "hl.mp4"
    hl_keep = dl_root / "keep" / "still_pinned.mp4"
    _write_file(hl_a, payload)
    hl_b.parent.mkdir(parents=True)
    hl_keep.parent.mkdir(parents=True)
    os.link(hl_a, hl_b)
    os.link(hl_a, hl_keep)
    dm2 = lib_root / "movies" / "ThirdLink (2025)" / "ThirdLink (2025).mp4"
    dm2.parent.mkdir(parents=True)
    os.link(hl_a, dm2)
    _seed_history(src=hl_a, dest=dm2, title="ThirdLink", year="2025", downloader="qb", download_hash="h-hl-3a")
    dm2.unlink()
    qb.add_torrent(thash="h-hl-3a", name="ThirdLink", save_path=(dl_root / "hl3a").as_posix(), files=[{"id": 0, "name": "ThirdLink/ThirdLink.mp4", "size": 2048, "priority": 1}])
    tr.add_torrent(thash="h-hl-3b", name="ThirdCopy", download_dir=(dl_root / "hl3b").as_posix(), files=[_FakeTrFile(id=0, name="ThirdCopy/hl.mp4", size=2048)])

    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-hl-keep", type="media.deleted", time=1766700020, request_id="req-hl-keep",
            item=IntegrationEventItem(type="movie", title="ThirdLink", year=2025),
            deleted_parts=[IntegrationEventPart(path="/plex/ThirdLink (2025)/ThirdLink (2025).mp4", kind="local", size=2048)],
        ),
    ])
    plugin._linked_cleanup.process_pending()
    act_keep = plugin.get_status().linked_cleanup.recent_activities[0]
    assert len(act_keep.deleted_files) == 2
    assert act_keep.freed_bytes == 0 and hl_keep.exists()


def test_hook_event_type_and_switch_checked_before_plex_identity_and_no_metadata_fallback() -> None:
    """事件类型与联动清理开关在查 Plex 身份之前判断（身份未就绪也回 200 忽略）；不再从 Metadata 拼条目，上传文件字段回 400。"""
    header_name = _FIXTURE["header"]
    sample = _FIXTURE["hook"]["samples"]["media_deleted_movie"]

    # 1. 不再从 Metadata 拼条目：缺少 Extra.item 时 parsed.item 为 None
    no_item = copy.deepcopy(sample)
    no_item["Extra"].pop("item")
    _, _, _, _, parsed = _parse_hook_payload(no_item)
    assert parsed is not None and parsed.item is None

    # 2. Plex 身份未读到（server_id=None）：非 media.deleted 与联动清理关闭均直接 200 忽略而非 503
    plugin, _store, _ = _make_runtime_plugin(lambda _h, _p: (503, {}))
    client = _mount_plugin(plugin)
    ms_configs = {"DeadPlex": MediaServerConf(name="DeadPlex", type="plex", enabled=True, config={"host": "http://dead:32400", "token": "tok"})}
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": False})
        try:
            key = plugin.get_status().connection.plugin_key
            auth = {header_name: key}
            assert _wait_until(lambda: plugin._initial_sync_done)
            assert plugin.get_status().servers[0].server_id is None

            # 带 filename 的上传文件字段 -> 400
            r_upload = client.post(
                _FIXTURE["hook"]["path"],
                files={"payload": ("hook.json", json.dumps(sample), "application/json")},
                headers=auth,
            )
            assert r_upload.status_code == 400

            # 联动清理关闭 + Plex 身份未读到 -> 200 忽略（不能回 503 导致事后补做）
            r_off = _post_hook_multipart(client, sample, headers=auth)
            assert r_off.status_code == 200 and r_off.json()["reason"] == "linked_cleanup_disabled"

            # 打开联动清理：不认识的事件类型依然直接 200 忽略，media.deleted 才回 503
            plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"])
            other_ev = copy.deepcopy(sample)
            other_ev["event"] = "media.scrobble"
            r_other = _post_hook_multipart(client, other_ev, headers=auth)
            assert r_other.status_code == 200 and r_other.json()["reason"] == "unsupported_event"

            r_pending = _post_hook_multipart(client, sample, headers=auth)
            assert r_pending.status_code == 503 and r_pending.json()["error"] == "server_identity_pending"
        finally:
            plugin.stop_service()


def test_hook_library_new_enqueues_backfill_and_records_ingest_activity() -> None:
    """/hook 收到 library.new 立即返回 200、后台入队补订阅集数并写入面向界面的「入库」动态，重复 event_id 去重。"""
    samples = json.loads(_LIBRARY_NEW_SAMPLES_PATH.read_text(encoding="utf-8"))
    known_uuid = samples["library_new_movie"]["Server"]["uuid"]
    header_name = _FIXTURE["header"]
    repo = _InMemorySubscribeRepo(
        [_sub(41, name="神探夏洛克", year="2010", season=1, total_episode=3, note=[], media_source=MediaSource.TMDB, media_id="19885")]
    )

    def plex_handler(_h: str, path: str) -> tuple[int, Any]:
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    plugin, _store, _ = _make_runtime_plugin(
        plex_handler,
        subscribe_chain_factory=lambda: _make_real_subscribe_chain(repo),
    )
    ms_confs = {
        "客厅 Plex": MediaServerConf(name="客厅 Plex", type="plex", enabled=True, config={"host": "http://plex-home:32400", "token": "t"}),
    }
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_confs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        # 联动清理关闭、补订阅开启：library.new 依然正常入队补集并写「入库」动态。
        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": False, "subscribe_backfill_enabled": True})
        try:
            assert _wait_until(lambda: plugin._initial_sync_done)
            client = _mount_plugin(plugin)
            auth = {header_name: plugin.get_status().connection.plugin_key}

            # 1. 未就绪时返回 503
            plugin._ready = False
            mv_ev = copy.deepcopy(samples["library_new_movie"])
            mv_ev["Extra"]["card"] = {
                "kind": "movie",
                "title": "星际穿越 (2014)",
                "subtitle": "新增科幻电影 · 评分 8.5 · 2 小时 49 分",
                "rows": [{"label": "画质", "value": "4K · 杜比视界 · HEVC"}],
                "quotes": [],
                "footer": "客厅 Plex",
            }
            tv_ev = copy.deepcopy(samples["library_new_season"])
            tv_ev["Extra"]["card"] = {
                "kind": "season",
                "title": "神探夏洛克 · 第 1 季",
                "subtitle": "新增第 1 至 3 集",
                "rows": [{"label": "画质", "value": "1080p · H.264"}],
                "quotes": [],
                "footer": "客厅 Plex",
            }
            assert _post_hook_multipart(client, mv_ev, headers=auth).status_code == 503
            plugin._ready = True

            # 2. 电影入库（带 Extra.card）：写入 kind=library_new 动态；重复 event_id 去重不重复写两条。
            r_mv = _post_hook_multipart(client, mv_ev, headers=auth)
            assert r_mv.status_code == 200 and r_mv.json()["status"] == "accepted"
            r_mv_dup = _post_hook_multipart(client, mv_ev, headers=auth)
            assert r_mv_dup.status_code == 200 and r_mv_dup.json()["status"] == "accepted"

            # 3. 剧集整季入库（带 Extra.card）：入口立刻返回 200，后台线程自动补进订阅 [1, 2, 3] 并记一条「入库」动态。
            r_tv = _post_hook_multipart(client, tv_ev, headers=auth)
            assert r_tv.status_code == 200 and r_tv.json()["status"] == "accepted"
            assert _wait_until(lambda: repo.get(41).note == [1, 2, 3])

            recent = plugin.get_status().linked_cleanup.recent_activities
            ingest_acts = [a for a in recent if a.kind == "library_new"]
            assert len(ingest_acts) == 2
            by_title = {a.title: a for a in ingest_acts}
            assert "星际穿越" in by_title and by_title["星际穿越"].year == 2014 and by_title["星际穿越"].media_type == "movie"
            assert "新增科幻电影" in by_title["星际穿越"].summary and "4K · 杜比视界 · HEVC" in by_title["星际穿越"].summary
            assert "神探夏洛克 · 第 1 季" in by_title and by_title["神探夏洛克 · 第 1 季"].year == 2010 and by_title["神探夏洛克 · 第 1 季"].media_type == "tv"
            assert "新增第 1 至 3 集" in by_title["神探夏洛克 · 第 1 季"].summary
        finally:
            plugin.stop_service()

"""
插件生命周期、双键 PluginData 守门、宿主服务/冷启动约束、8 项开关与 /status /hook 契约单测。
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from starlette.requests import Request

from app.plugins.cirvel.schemas import CloudMappingPreviewRequest
from app.plugins.cirvel.state_store import DATA_KEY_ACTIVITY_LOG, DATA_KEY_RUNTIME_STATE
from app.schemas.system import MediaServerConf, ServiceInfo
from tests.v3.cirvel._helpers import FakeClock, make_plugin


def _json_request(body: dict[str, Any], *, key: str = "") -> Request:
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = [(b"content-type", b"application/json")]
    if key:
        headers.append((b"x-cirvel-key", key.encode("utf-8")))
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request({"type": "http", "method": "POST", "path": "/status", "headers": headers}, receive)


def _multipart_request(payload: dict[str, Any], *, key: str, thumb: bytes | None = None) -> Request:
    boundary = "----CirvelTestBoundary"
    chunks = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"payload\"\r\nContent-Type: application/json\r\n\r\n".encode(),
        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        b"\r\n",
    ]
    if thumb is not None:
        chunks.extend([
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"thumb\"; filename=\"thumb.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n".encode(),
            thumb,
            b"\r\n",
        ])
    chunks.append(f"--{boundary}--\r\n".encode())
    raw = b"".join(chunks)
    headers = [
        (b"content-type", f"multipart/form-data; boundary={boundary}".encode()),
        (b"x-cirvel-key", key.encode("utf-8")),
    ]
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request({"type": "http", "method": "POST", "path": "/hook", "headers": headers}, receive)


def _ms_helper(server_id: str = "uuid-main"):
    sec = SimpleNamespace(key="1", title="Movies", type="movie", locations=["/media/movies", "/media/strm"])
    inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier=server_id), _libraries=[sec])
    conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
    svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
    return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})


def test_lifecycle_two_plugindata_keys_single_cleanup_service_and_cold_start_guard() -> None:
    """
    验证：
    - init_plugin 绝不直接调用 add_plugin_once_job（init_plugins=90 < init_scheduler=100）；
    - get_service 仅注册一个名为「清理」(600s) 的任务；
    - PluginData 仅使用 runtime_state 与 activity_log 两个键；
    - 16 项配置字段齐全且已删除 /release/{list,result} 与 PUT /cloud-mappings。
    """
    plugin, _, store, sched = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    plugin.init_plugin({"enabled": True, "plugin_key": "a" * 48, "cloud_strm_remove_enabled": True, "delete_notify_enabled": True})

    # 冷启动守门：init_plugin 期间严禁直接调 add_plugin_once_job
    assert sched == []

    # 宿主服务：唯一周期任务名为「清理」，600s
    services = plugin.get_service()
    assert len(services) == 1
    assert services[0]["name"] == "清理"
    assert services[0]["kwargs"] == {"seconds": 600}

    # 16 个配置字段齐全
    _, form_defaults = plugin.get_form()
    expected_keys = {
        "enabled", "plugin_key", "transfer_refresh_enabled", "subscribe_backfill_enabled",
        "plexmatch_enabled", "linked_cleanup_enabled", "cloud_delete_enabled", "cloud_strm_remove_enabled",
        "cloud_mappings", "release_local_enabled", "release_local_min_days", "protected_tags",
        "ingest_notify_enabled", "play_notify_enabled", "delete_notify_enabled", "alert_notify_enabled",
    }
    assert set(form_defaults.keys()) == expected_keys

    # 已删除旧路由
    routes = {(r["path"], tuple(r["methods"])) for r in plugin.get_api()}
    assert ("/release/list", ("POST",)) not in routes
    assert ("/release/result", ("POST",)) not in routes
    assert ("/cloud-mappings", ("PUT",)) not in routes
    assert ("/cloud-mappings", ("GET",)) not in routes

    # PluginData 仅允许 runtime_state 与 activity_log 两个键
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}
    plugin.stop_service()


def test_post_status_returns_8_features_and_auth_boundaries() -> None:
    plugin, _, store, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    key = "b" * 48
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "linked_cleanup_enabled": True, "cloud_delete_enabled": False,
        "cloud_strm_remove_enabled": True, "release_local_enabled": False,
        "ingest_notify_enabled": True, "play_notify_enabled": False,
        "delete_notify_enabled": True, "alert_notify_enabled": True,
    })

    # 错误密钥 -> 401
    resp_unauth = asyncio.run(plugin.api_cirvel_status(_json_request({"server_uuid": "uuid-main"}, key="wrong")))
    assert resp_unauth.status_code == 401

    # 正确密钥 -> 200 + 8 项开关
    resp_ok = asyncio.run(plugin.api_cirvel_status(_json_request({"server_uuid": "uuid-main"}, key=key)))
    assert resp_ok.status_code == 200
    body = json.loads(resp_ok.body)
    assert body["server_known"] is True
    assert body["features"] == {
        "linked_cleanup": True,
        "cloud_delete": False,
        "cloud_strm_remove": True,
        "release_local": False,
        "ingest_notify": True,
        "play_notify": False,
        "delete_notify": True,
        "alert_notify": True,
    }
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}

    # 停用插件 -> 404 plugin_disabled，但目录试算/候选仍可用
    plugin.init_plugin({"enabled": False, "plugin_key": key})
    resp_off = asyncio.run(plugin.api_cirvel_status(_json_request({"server_uuid": "uuid-main"}, key=key)))
    assert resp_off.status_code == 404
    cands = asyncio.run(plugin.api_get_cloud_mapping_candidates())
    assert cands.success is True
    plugin.stop_service()


def test_bug4_server_alert_records_activity_even_when_notify_disabled() -> None:
    """Bug ④：server.alert 关闭故障通知时，仍先写入 activity_log，再按开关决定是否推送。"""
    plugin, _, store, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    sent_msgs: list[dict[str, Any]] = []
    plugin.post_message = lambda **kw: sent_msgs.append(kw)
    key = "c" * 48
    plugin.init_plugin({"enabled": True, "plugin_key": key, "alert_notify_enabled": False})

    alert_payload = {
        "event": "server.alert",
        "Server": {"title": "MainPlex", "uuid": "uuid-main"},
        "Extra": {
            "event_id": "alert-ev-1",
            "time": 1766700100,
            "kind": "cloud_pause",
            "card": {
                "kind": "cloud_pause",
                "title": "网盘触发限流",
                "subtitle": "已暂停播放，预计 18:30 恢复",
                "rows": [{"label": "范围", "value": "影响 STRM 播放"}],
                "quotes": [],
                "footer": "MainPlex",
            },
        },
    }
    resp = asyncio.run(plugin.api_cirvel_hook(_multipart_request(alert_payload, key=key)))
    assert resp.status_code == 200
    assert sent_msgs == []  # 开关关闭不推送
    recent = plugin.get_status().linked_cleanup.recent_activities
    assert any(a.kind == "server_alert" and a.title == "网盘触发限流" for a in recent)

    # 开启故障通知开关后收到新故障 -> 既写动态也推送
    plugin.init_plugin({"enabled": True, "plugin_key": key, "alert_notify_enabled": True})
    alert_payload2 = {**alert_payload, "Extra": {**alert_payload["Extra"], "event_id": "alert-ev-2"}}
    resp2 = asyncio.run(plugin.api_cirvel_hook(_multipart_request(alert_payload2, key=key)))
    assert resp2.status_code == 200
    assert len(sent_msgs) == 1
    assert sent_msgs[0]["notice_type"] == "server_alert"
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}
    plugin.stop_service()


def test_bug5_deleted_card_notification_and_thumb_attachment(tmp_path) -> None:
    """Bug ⑤：media.deleted 合并删除通知卡经 delete_notify_enabled 推送，支持 thumb 临时文件原图用完即删。"""
    plugin, _, store, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    plugin._notify._temp_dir = lambda: tmp_path
    captured: list[dict[str, Any]] = []

    def _capture_msg(**kw: Any) -> None:
        img = kw.get("image")
        captured.append({**kw, "file_exists_during_send": bool(img and (tmp_path / img.split("/")[-1]).exists())})

    plugin.post_message = _capture_msg
    key = "d" * 48
    plugin.init_plugin({"enabled": True, "plugin_key": key, "delete_notify_enabled": True})

    del_card = {
        "event": "media.deleted",
        "Server": {"title": "MainPlex", "uuid": "uuid-main"},
        "Extra": {
            "event_id": "del-card-1",
            "time": 1766700200,
            "kind": "deleted_card",
            "card": {
                "kind": "deleted",
                "title": "家庭录像 (2024)",
                "subtitle": "张三删除了 1 部电影",
                "rows": [{"label": "删除", "value": "1 部电影"}],
                "quotes": [],
                "footer": "MainPlex",
            },
        },
    }
    resp = asyncio.run(plugin.api_cirvel_hook(_multipart_request(del_card, key=key, thumb=b"\xff\xd8\xffFAKEJPG")))
    assert resp.status_code == 200
    assert len(captured) == 1
    assert captured[0]["notice_type"] == "media_deleted"
    assert captured[0]["native_image"] is True
    assert captured[0]["file_exists_during_send"] is True
    # 临时文件发送完毕后立即删除
    assert list(tmp_path.glob("cirvel-notify-*.jpg")) == []
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}
    plugin.stop_service()


def test_hook_dedup_storage_failure_503_and_history_deleted_independent_switches() -> None:
    """验证 /hook 落盘失败回 503 且不标记已读、重复 event_id 去重，以及 on_history_deleted 双开关独立。"""
    plugin, _, store, sched = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    key = "e" * 48
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "linked_cleanup_enabled": True, "cloud_delete_enabled": False, "cloud_strm_remove_enabled": True,
        "cloud_mappings": [{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}],
    })

    del_payload = {
        "event": "media.deleted",
        "Server": {"title": "MainPlex", "uuid": "uuid-main"},
        "Extra": {
            "event_id": "del-ev-1", "request_id": "req-1", "time": 1766700500,
            "item": {"type": "movie", "title": "Interstellar", "year": 2014, "guids": ["tmdb://157336"]},
            "deleted_parts": [{"path": "/media/movies/Interstellar (2014)/Interstellar.mkv", "kind": "local", "size": 1000}],
            "remaining_parts": [],
        },
    }

    # 1. 模拟落盘失败 -> 回 503 且内存 seen_hooks 回滚，不丢事件
    orig_save = plugin.save_data
    plugin.save_data = lambda k, v, plugin_id=None: (_ for _ in ()).throw(RuntimeError("db down")) if k == DATA_KEY_RUNTIME_STATE else orig_save(k, v, plugin_id)
    r_fail = asyncio.run(plugin.api_cirvel_hook(_multipart_request(del_payload, key=key)))
    assert r_fail.status_code == 503
    assert plugin._store.is_hook_seen("uuid-main", "del-ev-1") is False

    # 2. 恢复落盘 -> 200 并原子写入 pending_jobs + seen_hooks，再次重推直接幂等返回 200 不重复建单
    plugin.save_data = orig_save
    r_ok = asyncio.run(plugin.api_cirvel_hook(_multipart_request(del_payload, key=key)))
    assert r_ok.status_code == 200
    assert len(plugin._store.list_jobs(kinds=frozenset({"plex_delete"}))) == 1
    r_dup = asyncio.run(plugin.api_cirvel_hook(_multipart_request(del_payload, key=key)))
    assert r_dup.status_code == 200
    assert len(plugin._store.list_jobs(kinds=frozenset({"plex_delete"}))) == 1

    # 3. on_history_deleted：关掉 linked_cleanup 和 cloud_delete，仅开 cloud_strm_remove_enabled -> 仅建 cloud_strm_remove
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "linked_cleanup_enabled": False, "cloud_delete_enabled": False, "cloud_strm_remove_enabled": True,
        "cloud_mappings": [{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}],
    })
    ev_obj = SimpleNamespace(event_data={
        "history_id": 88, "title": "Interstellar", "year": "2014", "type": "电影",
        "media_source": "themoviedb", "media_id": "157336",
        "src": "/dl/a.mkv", "src_storage": "local", "source_status": "deleted",
        "dest": "/cloud/movies/Interstellar (2014)/Interstellar.mkv", "dest_storage": "115", "destination_status": "deleted",
    })
    asyncio.run(plugin.on_history_deleted(ev_obj))
    assert len(plugin._store.list_jobs(kinds=frozenset({"cloud_strm_remove"}))) == 1
    assert len(plugin._store.list_jobs(kinds=frozenset({"history_source_cleanup"}))) == 0
    plugin.stop_service()

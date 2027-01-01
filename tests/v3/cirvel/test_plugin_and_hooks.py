"""
插件生命周期、双键 PluginData 守门、宿主服务/冷启动约束、8 项开关与 /status /hook 契约单测。
"""

from __future__ import annotations

import asyncio
import copy
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from starlette.requests import Request

from app.plugins.cirvel import Cirvel, _MAX_HOOK_THUMB_BYTES
from app.plugins.cirvel.schemas import PendingJob
from app.plugins.cirvel.store import DATA_KEY_ACTIVITY_LOG, DATA_KEY_RUNTIME_STATE, MAX_SEEN_HOOKS, StateStore
from app.schemas.system import MediaServerConf, ServiceInfo
from app.schemas.types import MediaType
from tests.v3.cirvel._helpers import FakeClock, make_plugin

HOOK_FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "moviepilot-hook-v1.json"


def _build_plugin_app(plugin: Cirvel) -> FastAPI:
    """按宿主 app/adapters/web/plugin/routes.py 方式挂载插件匿名路由，用于实码 ASGI / BackgroundTask 验证。"""
    app = FastAPI()
    for spec in plugin.get_api():
        api = dict(spec)
        allow_anonymous = api.pop("allow_anonymous", False)
        api.pop("auth", None)
        if allow_anonymous:
            app.router.add_api_route(**api)
    return app


def _build_multipart_body(payload: dict[str, Any], *, thumb: bytes | None = None) -> tuple[bytes, str]:
    boundary = "----CirvelTestBoundary"
    chunks = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="payload"\r\nContent-Type: application/json\r\n\r\n'.encode(),
        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        b"\r\n",
    ]
    if thumb is not None:
        chunks.extend([
            f'--{boundary}\r\nContent-Disposition: form-data; name="thumb"; filename="thumb.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode(),
            thumb,
            b"\r\n",
        ])
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), boundary


async def _asgi_post_hook(
    app: FastAPI,
    payload: dict[str, Any],
    *,
    key: str,
    thumb: bytes | None = None,
    on_response_sent: asyncio.Event | None = None,
) -> SimpleNamespace:
    """经真实 FastAPI/Starlette ASGI 发送 POST /hook，并在响应体送出瞬间通知 on_response_sent。"""
    raw, boundary = _build_multipart_body(payload, thumb=thumb)
    headers = [
        (b"content-type", f"multipart/form-data; boundary={boundary}".encode()),
        (b"x-cirvel-key", key.encode("utf-8")),
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/hook",
        "raw_path": b"/hook",
        "query_string": b"",
        "headers": headers,
    }
    sent_req = False

    async def receive() -> dict[str, Any]:
        nonlocal sent_req
        if sent_req:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent_req = True
        return {"type": "http.request", "body": raw, "more_body": False}

    status_code = 0
    body_chunks: list[bytes] = []

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
        elif message["type"] == "http.response.body":
            body_chunks.append(bytes(message.get("body") or b""))
            if not message.get("more_body", False) and on_response_sent is not None:
                on_response_sent.set()

    await app(scope, receive, send)
    return SimpleNamespace(status_code=status_code, body=b"".join(body_chunks))


def _post_hook(plugin: Cirvel, payload: dict[str, Any], *, key: str, thumb: bytes | None = None) -> SimpleNamespace:
    return asyncio.run(_asgi_post_hook(_build_plugin_app(plugin), payload, key=key, thumb=thumb))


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
    assert Cirvel.plugin_order == 5
    plugin, _, store, sched = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    plugin.init_plugin({"enabled": True, "plugin_key": "a" * 48, "cloud_strm_remove_enabled": True, "delete_notify_enabled": True})

    assert sched == []
    services = plugin.get_service()
    assert len(services) == 1
    assert services[0]["name"] == "清理"
    assert services[0]["kwargs"] == {"seconds": 600}

    # 一次性任务须按宿主公开 SDK 签名注册。普通假调度器会绕过这层调用。
    with patch("app.plugins.cirvel.add_plugin_once_job", autospec=True, return_value=True) as schedule:
        plugin._schedule_once_override = None
        calls = []
        assert plugin._schedule_once("test-cleanup", lambda: calls.append("called"), "清理")
        schedule.assert_called_once()
        job = schedule.call_args.kwargs
        assert job["plugin_id"] == "Cirvel" and job["job_id"] == "test-cleanup"
        assert job["name"] == "清理" and job["delay_seconds"] == 0
        assert job["func"].__self__ is plugin
        job["func"](**job["func_kwargs"])
        assert calls == ["called"]

        schedule.return_value = False
        with pytest.raises(ValueError, match="调度器"):
            plugin._release.get_preview()
        schedule.return_value = True
        assert plugin._release.get_preview().state == "building"
        assert schedule.call_count == 3

    _, form_defaults = plugin.get_form()
    expected_keys = {
        "enabled", "sidebar_nav_enabled", "plugin_key", "transfer_refresh_enabled", "subscribe_backfill_enabled",
        "delete_cancel_subscribe_enabled", "plexmatch_enabled", "linked_cleanup_enabled", "cloud_delete_enabled",
        "cloud_strm_remove_enabled", "cloud_mappings", "release_local_enabled", "release_local_min_days",
        "release_local_include_unseeded", "release_local_skip_favorites", "release_local_skip_collections",
        "protected_tags", "ingest_notify_enabled", "play_notify_enabled", "delete_notify_enabled",
        "alert_notify_enabled",
    }
    assert set(form_defaults.keys()) == expected_keys

    routes = {(r["path"], tuple(r["methods"])) for r in plugin.get_api()}
    assert ("/subscriptions/query", ("POST",)) in routes
    assert ("/subscriptions/action", ("POST",)) in routes
    assert ("/episode-groups", ("POST",)) in routes
    assert ("/release/search", ("GET",)) in routes
    assert ("/release/list", ("POST",)) not in routes
    assert ("/release/result", ("POST",)) not in routes
    assert ("/release/confirm-small", ("POST",)) not in routes
    assert ("/cloud-mappings", ("PUT",)) not in routes
    assert ("/cloud-mappings", ("GET",)) not in routes
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}
    plugin.stop_service()


def test_post_status_returns_8_features_and_auth_boundaries() -> None:
    plugin, _, store, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    key = "b" * 48
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "linked_cleanup_enabled": True, "cloud_delete_enabled": False,
        "cloud_strm_remove_enabled": True, "release_local_enabled": False,
        "delete_cancel_subscribe_enabled": True,
        "ingest_notify_enabled": True, "play_notify_enabled": False,
        "delete_notify_enabled": True, "alert_notify_enabled": True,
    })

    resp_unauth = asyncio.run(plugin.api_cirvel_status(_json_request({"server_uuid": "uuid-main"}, key="wrong")))
    assert resp_unauth.status_code == 401

    resp_ok = asyncio.run(plugin.api_cirvel_status(_json_request({"server_uuid": "uuid-main"}, key=key)))
    assert resp_ok.status_code == 200
    body = json.loads(resp_ok.body)
    assert body["app"] == "moviepilot"
    assert body["version"] == plugin.plugin_version
    assert body["server_known"] is True
    assert body["features"] == {
        "linked_cleanup": True,
        "cloud_delete": False,
        "cloud_strm_remove": True,
        "release_local": False,
        "delete_cancel_subscribe": True,
        "ingest_notify": True,
        "play_notify": False,
        "delete_notify": True,
        "alert_notify": True,
    }
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}

    plugin.init_plugin({"enabled": False, "plugin_key": key})
    resp_off = asyncio.run(plugin.api_cirvel_status(_json_request({"server_uuid": "uuid-main"}, key=key)))
    assert resp_off.status_code == 404
    cands = asyncio.run(plugin.api_get_cloud_mapping_candidates())
    assert cands.success is True
    plugin.stop_service()


def test_server_alert_records_activity_even_when_notify_disabled() -> None:
    """server.alert 关闭故障通知时先写入 activity_log，再按开关决定是否推送。"""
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
    resp = _post_hook(plugin, alert_payload, key=key)
    assert resp.status_code == 200
    assert sent_msgs == []
    recent = plugin.get_status().linked_cleanup.recent_activities
    assert any(a.kind == "server_alert" and a.title == "网盘触发限流" for a in recent)

    plugin.init_plugin({"enabled": True, "plugin_key": key, "alert_notify_enabled": True})
    alert_payload2 = {**alert_payload, "Extra": {**alert_payload["Extra"], "event_id": "alert-ev-2"}}
    resp2 = _post_hook(plugin, alert_payload2, key=key)
    assert resp2.status_code == 200
    assert len(sent_msgs) == 1
    assert sent_msgs[0]["notice_type"] == "server_alert"
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}
    plugin.stop_service()


def test_deleted_card_notification_and_thumb_attachment(tmp_path) -> None:
    """media.deleted 合并删除通知卡经 delete_notify_enabled 推送，临时图保留供免打扰队列，过期图在 init/stop 清理。"""
    import os
    import time

    plugin, _, store, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    plugin._notifier._temp_dir = lambda: tmp_path
    captured: list[dict[str, Any]] = []

    def _capture_msg(**kw: Any) -> None:
        img = kw.get("image")
        captured.append({**kw, "file_exists_during_send": bool(img and (tmp_path / img.split("/")[-1]).exists())})

    plugin.post_message = _capture_msg
    key = "d" * 48
    stale = tmp_path / "cirvel-notify-stale.jpg"
    stale.write_bytes(b"\xff\xd8\xffOLD")
    old_ts = time.time() - 25 * 3600.0
    os.utime(stale, (old_ts, old_ts))

    plugin.init_plugin({"enabled": True, "plugin_key": key, "delete_notify_enabled": True})
    assert not stale.exists(), "init_plugin 应清理超过 24h 的旧通知临时图"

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
    resp = _post_hook(plugin, del_card, key=key, thumb=b"\xff\xd8\xffFAKEJPG")
    assert resp.status_code == 200
    assert len(captured) == 1
    assert captured[0]["notice_type"] == "media_deleted"
    assert captured[0]["native_image"] is True
    assert captured[0]["file_exists_during_send"] is True
    # 临时图不立即 unlink，兼容宿主免打扰异步队列；且字段标签无重名
    saved_imgs = list(tmp_path.glob("cirvel-notify-*.jpg"))
    assert len(saved_imgs) == 1
    field_labels = [f.label for f in captured[0]["rich_content"].fields]
    assert field_labels == ["删除"]
    assert captured[0]["rich_content"].blocks[0].text == "张三删除了 1 部电影"
    # 模拟超过 24h 后 stop_service 清理过期临时图
    os.utime(saved_imgs[0], (old_ts, old_ts))
    plugin.stop_service()
    assert list(tmp_path.glob("cirvel-notify-*.jpg")) == []
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}


def test_hook_dedup_storage_failure_503_and_history_deleted_independent_switches() -> None:
    """验证 /hook 落盘失败回 503 回滚、重复 event_id 去重及 on_history_deleted 独立双开关。"""
    plugin, _, store, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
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

    orig_save = plugin.save_data
    plugin.save_data = lambda k, v, plugin_id=None: (_ for _ in ()).throw(RuntimeError("db down")) if k == DATA_KEY_RUNTIME_STATE else orig_save(k, v, plugin_id)
    r_fail = asyncio.run(plugin.api_cirvel_hook(_multipart_request(del_payload, key=key)))
    assert r_fail.status_code == 503
    assert plugin._store.is_hook_seen("uuid-main", "del-ev-1") is False

    plugin.save_data = orig_save
    r_ok = asyncio.run(plugin.api_cirvel_hook(_multipart_request(del_payload, key=key)))
    assert r_ok.status_code == 200
    assert len(plugin._store.list_jobs(kinds=frozenset({"plex_delete"}))) == 1
    r_dup = asyncio.run(plugin.api_cirvel_hook(_multipart_request(del_payload, key=key)))
    assert r_dup.status_code == 200
    assert len(plugin._store.list_jobs(kinds=frozenset({"plex_delete"}))) == 1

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


def test_store_put_jobs_single_save_rollback_and_single_job_reuse() -> None:
    """
    StateStore.put_jobs 批提交、失败全量回滚、重投成功，以及 put_job / mark_hook_seen 复用同一原子路径：
    1. 一次提交多个任务 + seen_hook 仅触发 1 次 runtime_state 保存；
    2. 保存失败时，新增任务、被覆盖的既有任务与满容量 seen_hooks 淘汰均完全撤销；
    3. 存储恢复后重投 1 次保存全部落盘；put_job 与 mark_hook_seen 失败同样完整回滚。
    """
    persisted: dict[str, Any] = {}
    rt_saves = [0]
    fail_rt = [False]

    def _save(key: str, val: Any) -> None:
        if key == DATA_KEY_RUNTIME_STATE:
            rt_saves[0] += 1
            if fail_rt[0]:
                raise RuntimeError("disk full")
        persisted[key] = val

    store = StateStore(get_data=persisted.get, save_data=_save, clock=FakeClock())
    keep_job = PendingJob(job_id="keep-1", kind="plex_delete", title="Keep", created_at=1.0)
    orig_update = PendingJob(job_id="upd-1", kind="plex_delete", title="Before", created_at=2.0)
    store.put_jobs([keep_job, orig_update])
    assert rt_saves[0] == 1

    # 填满 MAX_SEEN_HOOKS，验证回滚时被淘汰的最老 seen_hook 也能完整恢复
    for i in range(MAX_SEEN_HOOKS):
        store._seen_hooks[("u-old", f"e-{i}")] = None
    assert store.is_hook_seen("u-old", "e-0") is True

    batch = [
        PendingJob(job_id="upd-1", kind="plex_delete", title="After", created_at=3.0),
        PendingJob(job_id="new-1", kind="plex_delete", title="New1", created_at=4.0),
        PendingJob(job_id="new-2", kind="cloud_delete", title="New2", created_at=5.0),
    ]
    fail_rt[0] = True
    with pytest.raises(RuntimeError, match="disk full"):
        store.put_jobs(batch, seen_hook=("u-new", "ev-batch"))
    assert store.get_job("keep-1") is not None and store.get_job("keep-1").title == "Keep"
    assert store.get_job("upd-1") is not None and store.get_job("upd-1").title == "Before"
    assert store.get_job("new-1") is None and store.get_job("new-2") is None
    assert store.is_hook_seen("u-new", "ev-batch") is False
    assert store.is_hook_seen("u-old", "e-0") is True

    # mark_hook_seen 与 put_job 复用 put_jobs，失败同样完整回滚
    with pytest.raises(RuntimeError, match="disk full"):
        store.mark_hook_seen("u-new", "ev-only-seen")
    assert store.is_hook_seen("u-new", "ev-only-seen") is False
    assert store.is_hook_seen("u-old", "e-0") is True
    with pytest.raises(RuntimeError, match="disk full"):
        store.put_job(PendingJob(job_id="single-1", kind="plex_delete", title="S1", created_at=6.0))
    assert store.get_job("single-1") is None

    # 恢复后重投整批：仅 1 次保存全部提交，且重复 seen_hook 原子跳过不重存
    fail_rt[0] = False
    before_saves = rt_saves[0]
    assert store.put_jobs(batch, seen_hook=("u-new", "ev-batch")) is True
    assert rt_saves[0] - before_saves == 1
    assert store.put_jobs(batch, seen_hook=("u-new", "ev-batch")) is False
    assert store.mark_hook_seen("u-new", "ev-batch") is False
    assert rt_saves[0] - before_saves == 1
    assert store.get_job("upd-1") is not None and store.get_job("upd-1").title == "After"
    assert store.get_job("new-1") is not None and store.get_job("new-2") is not None
    assert store.is_hook_seen("u-new", "ev-batch") is True
    assert store.is_hook_seen("u-old", "e-0") is False


def test_hook_card_background_delivery_dedups_slow_retry_concurrency_and_failure_rollback() -> None:
    """
    经真实 FastAPI/Starlette ASGI 路由验证响应后后台补图与先落去重（零 sleep）：
    1. 播放与删除卡片补图慢于 10s（用 threading.Event 阻塞）时，/hook 先落去重并立即返回 200，
       在补图尚未结束期间收到同 event_id 重投也只补图并推送一次；
    2. 两个同 event_id 并发请求同时越过 is_hook_seen 竞态进入 mark_hook_seen，也仅落盘并推送一次；
    3. 去重落盘失败返回 503，不触发后台补图/推送且不记去重，存储恢复后重投正常推送一次。
    """
    fixture = json.loads(HOOK_FIXTURE_PATH.read_text(encoding="utf-8"))
    samples = fixture["hook"]["samples"]
    server_uuid = fixture["status"]["request"]["server_uuid"]
    key = "z" * 48

    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=lambda: _ms_helper(server_uuid))
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "play_notify_enabled": True, "delete_notify_enabled": True,
    })
    # 先建立联系，排除 record_contact 首次保存对计数的影响
    assert asyncio.run(plugin.api_cirvel_status(_json_request({"server_uuid": server_uuid}, key=key))).status_code == 200
    app = _build_plugin_app(plugin)

    sent_msgs: list[dict[str, Any]] = []
    obtain_calls: list[dict[str, Any]] = []
    plugin.post_message = lambda **kw: sent_msgs.append(kw)

    # 1. 慢补图期间收到重投：分别覆盖播放卡（剧集）与删除卡
    for case_name, sample_key, expected_notice in (
        ("slow-play", "media_play", "media_play"),
        ("slow-del", "media_deleted_card", "media_deleted"),
    ):
        sent_msgs.clear()
        obtain_calls.clear()
        img_started = threading.Event()
        img_release = threading.Event()

        def _slow_obtain(**kw: Any) -> str:
            obtain_calls.append(kw)
            img_started.set()
            assert img_release.wait(timeout=5.0), "测试等待释放慢补图超时"
            return "https://image.tmdb.org/t/p/w1280/slow-ok.jpg"

        plugin._notifier._obtain_img = _slow_obtain
        ev = copy.deepcopy(samples[sample_key])
        ev["Extra"]["event_id"] = f"{case_name}-ev-1"
        ev["Extra"]["card"].pop("image_url", None)

        async def _run_slow_retry() -> None:
            resp1_sent = asyncio.Event()
            task1 = asyncio.create_task(_asgi_post_hook(app, ev, key=key, on_response_sent=resp1_sent))
            # HTTP 200 必须在慢补图结束前就已经发出
            await asyncio.wait_for(resp1_sent.wait(), timeout=5.0)
            assert await asyncio.to_thread(img_started.wait, 5.0) is True
            assert sent_msgs == []
            assert plugin._store.is_hook_seen(server_uuid, ev["Extra"]["event_id"]) is True

            # 模拟 Cirvel 10s 超时后重投同一事件：此时第一次后台补图仍阻塞在 img_release
            r_retry = await _asgi_post_hook(app, ev, key=key)
            assert r_retry.status_code == 200

            img_release.set()
            r_first = await task1
            assert r_first.status_code == 200

        asyncio.run(_run_slow_retry())
        assert len(obtain_calls) == 1
        assert len(sent_msgs) == 1
        assert sent_msgs[0]["notice_type"] == expected_notice
        assert sent_msgs[0]["image"] == "https://image.tmdb.org/t/p/w1280/slow-ok.jpg"

    # 2. 并发同事件竞态：两个请求同时越过 is_hook_seen 并在 _get_servers 屏障对齐后同时抢占 mark_hook_seen
    sent_msgs.clear()
    obtain_calls.clear()
    plugin._notifier._obtain_img = lambda **kw: (obtain_calls.append(kw), "https://image.tmdb.org/t/p/w1280/race.jpg")[1]
    barrier = threading.Barrier(2, timeout=5.0)
    orig_get_servers = plugin._get_servers

    def _barrier_get_servers(*, force_refresh: bool = False):
        barrier.wait()
        return orig_get_servers(force_refresh=force_refresh)

    rt_saves = [0]
    orig_save = plugin.save_data

    def _counting_save(k: str, v: Any, plugin_id: Any = None) -> None:
        if k == DATA_KEY_RUNTIME_STATE:
            rt_saves[0] += 1
        orig_save(k, v, plugin_id)

    race_ev = copy.deepcopy(samples["media_play"])
    race_ev["Extra"]["event_id"] = "race-ev-1"
    race_ev["Extra"]["card"].pop("image_url", None)

    plugin._get_servers = _barrier_get_servers
    plugin.save_data = _counting_save

    async def _run_race():
        return await asyncio.gather(
            _asgi_post_hook(app, race_ev, key=key),
            _asgi_post_hook(app, race_ev, key=key),
        )

    try:
        r_a, r_b = asyncio.run(_run_race())
    finally:
        plugin._get_servers = orig_get_servers
        plugin.save_data = orig_save

    assert r_a.status_code == 200 and r_b.status_code == 200
    assert rt_saves[0] == 1
    assert len(obtain_calls) == 1
    assert len(sent_msgs) == 1

    # 3. 去重落盘失败：返回 503、不补图也不投递、不记去重；恢复后重投恰好投递一次
    def fail_runtime_save(k, v, plugin_id=None):
        if k == DATA_KEY_RUNTIME_STATE:
            raise RuntimeError("storage down")
        orig_save(k, v, plugin_id)

    for sample_key, ev_id in (("media_play", "fail-play-1"), ("media_deleted_card", "fail-del-1")):
        sent_msgs.clear()
        obtain_calls.clear()
        fail_ev = copy.deepcopy(samples[sample_key])
        fail_ev["Extra"]["event_id"] = ev_id
        fail_ev["Extra"]["card"].pop("image_url", None)

        plugin.save_data = fail_runtime_save
        r_fail = asyncio.run(_asgi_post_hook(app, fail_ev, key=key))
        assert r_fail.status_code == 503
        assert json.loads(r_fail.body) == {"error": "storage_unavailable"}
        assert obtain_calls == []
        assert sent_msgs == []
        assert plugin._store.is_hook_seen(server_uuid, ev_id) is False

        plugin.save_data = orig_save
        r_ok = asyncio.run(_asgi_post_hook(app, fail_ev, key=key))
        assert r_ok.status_code == 200
        assert plugin._store.is_hook_seen(server_uuid, ev_id) is True
        assert len(obtain_calls) == 1
        assert len(sent_msgs) == 1

    # 4. library.new 持久业务（如 handle_library_new）抛错时绝不提前记去重，修复后重投仍能完整处理并推送一次
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "subscribe_backfill_enabled": True, "ingest_notify_enabled": True,
    })
    sent_msgs.clear()
    obtain_calls.clear()
    backfill_calls = [0]
    fail_backfill = [True]

    def _flaky_backfill(p: dict[str, Any]) -> None:
        backfill_calls[0] += 1
        if fail_backfill[0]:
            raise RuntimeError("subscribe db busy")

    plugin._subscribe_backfill.handle_library_new = _flaky_backfill
    ln_ev = copy.deepcopy(samples["library_new_movie"])
    ln_ev["Extra"]["event_id"] = "ln-flaky-1"
    ln_ev["Extra"]["card"] = {
        "kind": "movie",
        "title": "星际穿越 (2014)",
        "subtitle": "新增科幻电影",
        "rows": [],
        "quotes": [],
        "footer": "Home Plex",
    }

    with pytest.raises(RuntimeError, match="subscribe db busy"):
        asyncio.run(_asgi_post_hook(app, ln_ev, key=key))
    assert backfill_calls[0] == 1
    assert plugin._store.is_hook_seen(server_uuid, "ln-flaky-1") is False
    assert sent_msgs == []
    assert plugin._store.get_stats().week_added_titles == 0

    fail_backfill[0] = False
    # 动态已写入、事件标记落盘失败时，重投仍须发信，状态页仅显示一条。
    plugin.save_data = fail_runtime_save
    try:
        assert asyncio.run(_asgi_post_hook(app, ln_ev, key=key)).status_code == 503
    finally:
        plugin.save_data = orig_save
    assert sent_msgs == []
    assert not plugin._store.is_hook_seen(server_uuid, "ln-flaky-1")
    r_ln_ok = asyncio.run(_asgi_post_hook(app, ln_ev, key=key))
    assert len([a for a in plugin._store.list_recent() if "ln-flaky-1" in a.activity_id]) == 1
    assert r_ln_ok.status_code == 200
    assert backfill_calls[0] == 3
    assert plugin._store.is_hook_seen(server_uuid, "ln-flaky-1") is True
    assert plugin._store.get_stats().week_added_titles == 1
    assert len(sent_msgs) == 1 and sent_msgs[0]["notice_type"] == "ingest_library"

    plugin.stop_service()


def test_hook_multi_job_batch_single_save_rollback_and_redelivery() -> None:
    """同一次 /hook 派生多任务（2 集 STRM x plex_delete/cloud_delete = 4 任务）整批一次保存，失败全滚，重投成功。"""
    plugin, _, data_store, sched = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    key = "m" * 48
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "linked_cleanup_enabled": True, "cloud_delete_enabled": True,
        "cloud_mappings": [{"plex_prefix": "/media/strm", "storage": "115", "cloud_prefix": "/cloud"}],
    })
    # 先建立联系记录，避免首次 record_contact 的连接保存干扰本轮批量提交计数
    r_st = asyncio.run(plugin.api_cirvel_status(_json_request({"server_uuid": "uuid-main"}, key=key)))
    assert r_st.status_code == 200

    multi_payload = {
        "event": "media.deleted",
        "Server": {"title": "MainPlex", "uuid": "uuid-main"},
        "Extra": {
            "event_id": "multi-ev-1", "request_id": "req-multi-1", "time": 1766700900,
            "item": {"type": "episode", "show_title": "The Office", "year": 2005, "season": 1, "episode": 1, "guids": ["tmdb://2316"]},
            "deleted_parts": [
                {"path": "/media/strm/The Office/Season 01/S01E01.strm", "kind": "strm", "size": 1000},
                {"path": "/media/strm/The Office/Season 01/S01E02.strm", "kind": "strm", "size": 2000},
            ],
            "remaining_parts": [],
        },
    }

    rt_saves = [0]
    fail_rt = [True]
    orig_save = plugin.save_data

    def _counting_save(k: str, v: Any, plugin_id: Any = None) -> None:
        if k == DATA_KEY_RUNTIME_STATE:
            rt_saves[0] += 1
            if fail_rt[0]:
                raise RuntimeError("storage down")
        orig_save(k, v, plugin_id)

    plugin.save_data = _counting_save

    # 1. 保存失败：503、4 个任务全部撤销、seen_hook 未写入、不调度执行
    r_fail = asyncio.run(plugin.api_cirvel_hook(_multipart_request(multi_payload, key=key)))
    assert r_fail.status_code == 503
    assert rt_saves[0] == 1
    assert plugin._store.list_jobs() == []
    assert plugin._store.is_hook_seen("uuid-main", "multi-ev-1") is False
    assert sched == []

    # 2. 存储恢复后重投：精确 1 次保存落盘全部 4 个任务与去重标记，调度一次
    fail_rt[0] = False
    rt_saves[0] = 0
    r_ok = asyncio.run(plugin.api_cirvel_hook(_multipart_request(multi_payload, key=key)))
    assert r_ok.status_code == 200
    assert rt_saves[0] == 1
    assert len(plugin._store.list_jobs(kinds=frozenset({"plex_delete"}))) == 2
    assert len(plugin._store.list_jobs(kinds=frozenset({"cloud_delete"}))) == 2
    assert plugin._store.is_hook_seen("uuid-main", "multi-ev-1") is True
    assert len(data_store[DATA_KEY_RUNTIME_STATE]["pending_jobs"]) == 4
    assert ["uuid-main", "multi-ev-1"] in data_store[DATA_KEY_RUNTIME_STATE]["seen_hooks"]
    assert len(sched) == 1

    # 3. 重复重投：幂等返回 200，0 次额外保存、不重复建任务
    rt_saves[0] = 0
    r_dup = asyncio.run(plugin.api_cirvel_hook(_multipart_request(multi_payload, key=key)))
    assert r_dup.status_code == 200
    assert rt_saves[0] == 0
    assert len(plugin._store.list_jobs()) == 4
    plugin.stop_service()


def test_moviepilot_hook_v1_fixture_contract(tmp_path: Path) -> None:
    """对照同步后的 tests/v3/cirvel/fixtures/moviepilot-hook-v1.json 真实调用插件接口并逐字段校验。"""
    fixture = json.loads(HOOK_FIXTURE_PATH.read_text(encoding="utf-8"))
    assert fixture["header"] == "X-Cirvel-Key"
    hook_spec = fixture["hook"]
    assert "no_image" not in hook_spec
    assert hook_spec["optional_thumb_field"] == "thumb"
    assert hook_spec["thumb_filename"] == "thumb.jpg"
    assert hook_spec["thumb_content_type"] == "image/jpeg"
    assert hook_spec["thumb_max_bytes"] == _MAX_HOOK_THUMB_BYTES == 524288

    server_uuid = fixture["status"]["request"]["server_uuid"]
    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=lambda: _ms_helper(server_uuid))
    plugin._notifier._temp_dir = lambda: tmp_path
    sent_msgs: list[dict[str, Any]] = []
    obtain_calls: list[dict[str, Any]] = []
    plugin.post_message = lambda **kw: sent_msgs.append(kw)
    plugin._notifier._obtain_img = lambda **kw: (obtain_calls.append(kw), "https://image.tmdb.org/t/p/w1280/tv.jpg")[1]

    key = "x" * 48
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "linked_cleanup_enabled": True, "cloud_delete_enabled": False,
        "ingest_notify_enabled": True, "play_notify_enabled": True,
        "delete_notify_enabled": True, "alert_notify_enabled": True,
    })

    # 1. /status 契约与 8 项开关、auth 与 server_unknown
    auth = fixture["auth"]
    assert asyncio.run(plugin.api_cirvel_status(_json_request(fixture["status"]["request"], key=""))).status_code == auth["missing_or_empty_key_status"]
    assert asyncio.run(plugin.api_cirvel_status(_json_request(fixture["status"]["request"], key="bad"))).status_code == auth["wrong_key_status"]

    r_ok = asyncio.run(plugin.api_cirvel_status(_json_request(fixture["status"]["request"], key=key)))
    ok_spec = fixture["status"]["responses"]["ok"]
    assert r_ok.status_code == ok_spec["status"]
    ok_body = json.loads(r_ok.body)
    assert ok_body["app"] == "moviepilot"
    assert ok_body["version"] == plugin.plugin_version
    assert ok_body["server_known"] is True
    assert set(ok_spec["body"]["features"].keys()) <= set(ok_body["features"].keys())
    assert ok_body["features"]["delete_cancel_subscribe"] is False

    r_unk = asyncio.run(plugin.api_cirvel_status(_json_request({"server_uuid": "0" * 32}, key=key)))
    assert r_unk.status_code == fixture["status"]["responses"]["server_unknown"]["status"]
    unk_body = json.loads(r_unk.body)
    assert unk_body["app"] == "moviepilot"
    assert unk_body["server_known"] is False

    # 2. hook samples 逐项校验（经真实 FastAPI/Starlette ASGI 路由执行响应与后台投递）
    app = _build_plugin_app(plugin)
    samples = hook_spec["samples"]
    r_del_movie = asyncio.run(_asgi_post_hook(app, samples["media_deleted_movie"], key=key))
    assert r_del_movie.status_code == hook_spec["responses"]["ok"]
    r_del_ep = asyncio.run(_asgi_post_hook(app, samples["media_deleted_episode"], key=key))
    assert r_del_ep.status_code == hook_spec["responses"]["ok"]
    r_del_strm = asyncio.run(_asgi_post_hook(app, samples["media_deleted_strm_unmatched"], key=key))
    assert r_del_strm.status_code == hook_spec["responses"]["ok"]

    jobs = plugin._store.list_jobs(kinds=frozenset({"plex_delete"}))
    assert len(jobs) == 3
    by_path = {j.payload["part_path"]: j for j in jobs}
    jm = by_path["/media/movies/Interstellar (2014)/Interstellar.mkv"]
    assert jm.payload["part_kind"] == "local" and jm.payload["part_size"] == 9876543210
    assert jm.payload["media_title"] == "Interstellar" and jm.year == 2014
    assert jm.payload["guids"] == ["imdb://tt0816692", "tmdb://157336"]
    je = by_path["/media/shows/The Office/Season 01/S01E01.mkv"]
    assert je.payload["item_type"] == "episode" and je.payload["media_title"] == "The Office" and je.year == 2005
    js = by_path["/media/strm/Unmatched Cut/Unmatched Cut.strm"]
    assert js.payload["part_kind"] == "strm"
    assert js.payload["has_remaining_local"] is False and js.payload["paired_deleted_local"] is False
    assert js.payload["guids"] == [] and js.payload["part_size"] is None

    # 3. media_deleted_card 样例：发删除通知不建 plex_delete 任务
    r_del_card = asyncio.run(_asgi_post_hook(app, samples["media_deleted_card"], key=key))
    assert r_del_card.status_code == hook_spec["responses"]["ok"]
    assert len(plugin._store.list_jobs(kinds=frozenset({"plex_delete"}))) == 3
    del_msg = sent_msgs[-1]
    del_card_spec = samples["media_deleted_card"]["Extra"]["card"]
    assert del_msg["notice_type"] == "media_deleted"
    assert del_msg["title"] == del_card_spec["title"] == "张三移除了《星际穿越》的本地版本"
    assert del_msg["image"] == del_card_spec["image_url"] and del_msg["native_image"] is False
    assert del_msg["rich_content"].fields == []
    assert del_msg["rich_content"].blocks[0].text == del_card_spec["subtitle"] == "媒体库里还有 STRM 版本"
    assert del_msg["rich_content"].footer == del_card_spec["footer"]

    # 4. media_play 样例：发播放通知并核对所有字段；去掉 image_url 时按剧集补图
    r_play = asyncio.run(_asgi_post_hook(app, samples["media_play"], key=key))
    assert r_play.status_code == hook_spec["responses"]["ok"]
    play_msg = sent_msgs[-1]
    play_card_spec = samples["media_play"]["Extra"]["card"]
    assert play_msg["notice_type"] == "media_play"
    assert play_msg["title"] == play_card_spec["title"]
    assert play_msg["image"] == play_card_spec["image_url"] and play_msg["native_image"] is False
    assert [(f.label, f.value) for f in play_msg["rich_content"].fields] == [
        ("设备", "Apple TV · Infuse"),
        ("位置", "广东深圳 · 联通"),
        ("播放", "1080p 原画 · 网盘直连"),
    ]
    assert play_msg["rich_content"].blocks[0].text == play_card_spec["subtitle"]
    assert play_msg["rich_content"].footer == play_card_spec["footer"]

    play_no_img = copy.deepcopy(samples["media_play"])
    play_no_img["Extra"]["event_id"] = "play-fallback-tv-1"
    play_no_img["Extra"]["card"].pop("image_url", None)
    assert asyncio.run(_asgi_post_hook(app, play_no_img, key=key)).status_code == 200
    assert obtain_calls[-1]["mediaid"] == 19885 and obtain_calls[-1]["mtype"] == MediaType.TV

    # 5. thumb 大小边界：超出 thumb_max_bytes (512 KiB) 被忽略，不超过则落临时文件
    del_thumb_over = copy.deepcopy(samples["media_deleted_card"])
    del_thumb_over["Extra"]["event_id"] = "thumb-over-1"
    del_thumb_over["Extra"]["guids"] = []
    del_thumb_over["Metadata"]["Guid"] = []
    del_thumb_over["Extra"]["card"].pop("image_url", None)
    assert asyncio.run(
        _asgi_post_hook(app, del_thumb_over, key=key, thumb=b"0" * (hook_spec["thumb_max_bytes"] + 1))
    ).status_code == 200
    assert sent_msgs[-1]["image"] is None and sent_msgs[-1]["native_image"] is False

    del_thumb_ok = copy.deepcopy(del_thumb_over)
    del_thumb_ok["Extra"]["event_id"] = "thumb-ok-1"
    assert asyncio.run(
        _asgi_post_hook(app, del_thumb_ok, key=key, thumb=b"\xff\xd8\xffOK")
    ).status_code == 200
    assert sent_msgs[-1]["native_image"] is True and Path(str(sent_msgs[-1]["image"])).exists()

    # 6. 超 1 MiB 的大批入库汇总（6000 部明细 > 1.2 MiB）不被 Starlette 默认表单字段上限拒绝
    huge_sum = copy.deepcopy(samples["library_new_summary"])
    huge_sum["Extra"]["event_id"] = "huge-summary-6000"
    huge_sum["Extra"]["movie_count"] = 6000
    huge_sum["Extra"]["card"] = {
        "kind": "summary",
        "title": "新增 6000 部影视",
        "rows": [],
        "quotes": [{"heading": "电影 6000 部", "lines": ["Large Batch Movie Title 00001 等"], "expandable": False}],
        "footer": "Home Plex",
    }
    huge_sum["Extra"]["movies"] = [
        {
            "item_id": i,
            "title": f"Large Batch Movie Title {i:05d}",
            "year": 2024,
            "library_id": "1",
            "library_name": "电影媒体库",
            "guids": [f"tmdb://{100000 + i}", f"imdb://tt{1000000 + i}"],
            "source": "strm",
            "size": 10737418240,
        }
        for i in range(1, 6001)
    ]
    assert len(json.dumps(huge_sum).encode("utf-8")) > 1024 * 1024
    r_huge = asyncio.run(_asgi_post_hook(app, huge_sum, key=key))
    assert r_huge.status_code == 200
    assert sent_msgs[-1]["notice_type"] == "ingest_summary"

    # 6. library_new 4 份样例 + duplicate_event_id + unknown_event + disabled 404
    for sname in ("library_new_movie", "library_new_episode", "library_new_season", "library_new_summary"):
        r_ln = asyncio.run(_asgi_post_hook(app, samples[sname], key=key))
        assert r_ln.status_code == hook_spec["responses"]["ok"]
    assert asyncio.run(_asgi_post_hook(app, samples["media_play"], key=key)).status_code == hook_spec["plugin_behavior"]["duplicate_event_id"]
    unknown_ev = {"event": "media.scrobble", "Server": {"title": "Home Plex", "uuid": server_uuid}, "Extra": {"event_id": "unk-1"}}
    assert asyncio.run(_asgi_post_hook(app, unknown_ev, key=key)).status_code == hook_spec["plugin_behavior"]["unknown_event"]

    plugin.init_plugin({"enabled": False, "plugin_key": key})
    assert asyncio.run(_asgi_post_hook(app, samples["media_play"], key=key)).status_code == hook_spec["plugin_behavior"]["plugin_disabled_or_uninstalled"]
    plugin.stop_service()


def test_clear_attention_removes_all_ids_and_status_timeout_never_blocks_loop() -> None:
    """
    回归 D1 & P-BE1：
    1. StateStore.clear_attention 必须清除传入的全部提醒 ID，不得被 any() 短路只删第一个；
    2. api_cirvel_status 后台强刷超时后只读内存缓存，不得在事件循环线程同步调 _get_servers 阻塞。
    """
    from app.plugins.cirvel import schemas as cirvel_schemas

    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    for iid in ("att-1", "att-2", "att-3"):
        store.add_attention(
            cirvel_schemas.AttentionItem(item_id=iid, title=iid, reason=iid, created_at=100.0)
        )
    assert store.clear_attention("att-1", "att-2", "att-3") is True
    assert store.list_attention() == []

    # P-BE1：强刷阻塞超时时仅返回缓存，绝不二次同步发 HTTP 阻塞事件循环
    started = threading.Event()
    release = threading.Event()
    calls: list[bool] = []

    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    key = "p" * 48
    plugin.init_plugin({"enabled": True, "plugin_key": key})
    orig_get = plugin._get_servers

    def _slow_get(*, force_refresh: bool = False):
        calls.append(force_refresh)
        if force_refresh:
            started.set()
            release.wait(timeout=5.0)
            return [], {}
        return [], {}

    plugin._get_servers = _slow_get  # type: ignore[method-assign]
    try:
        async def _call_and_release():
            try:
                return await plugin.api_cirvel_status(_json_request({"server_uuid": "uuid-slow"}, key=key))
            finally:
                release.set()

        with patch("app.plugins.cirvel._STATUS_REFRESH_TIMEOUT", 0.05):
            resp = asyncio.run(_call_and_release())
        assert resp.status_code == 200
        timeout_body = json.loads(resp.body)
        assert timeout_body["app"] == "moviepilot"
        assert timeout_body["server_known"] is False
        # 仅发生过 1 次初始非强刷 + 1 次后台强刷，绝没有超时后的第 3 次同步调用
        assert calls == [False, True]
    finally:
        release.set()
        plugin._get_servers = orig_get  # type: ignore[method-assign]
        plugin.stop_service()


def test_sidebar_nav_enabled_and_store_save_lock_serialization() -> None:
    """sidebar_nav_enabled 控制侧栏入口与状态回显；StateStore 并发落盘串行保序且无死锁。"""
    from app.plugins.cirvel import schemas as cirvel_schemas

    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    key = "s" * 48

    # 默认开启侧栏入口
    plugin.init_plugin({"enabled": True, "plugin_key": key})
    assert len(plugin.get_sidebar_nav()) == 1
    assert plugin.get_status().sidebar_nav_enabled is True
    assert plugin.api_get_status().data.sidebar_nav_enabled is True

    # 关闭侧栏入口后返回空数组，但插件保持启用
    plugin.init_plugin({"enabled": True, "sidebar_nav_enabled": False, "plugin_key": key})
    assert plugin.get_state() is True
    assert plugin.get_sidebar_nav() == []
    assert plugin.get_status().sidebar_nav_enabled is False

    # 停用插件时无论 sidebar_nav_enabled 为何均返回空数组
    plugin.init_plugin({"enabled": False, "sidebar_nav_enabled": True, "plugin_key": key})
    assert plugin.get_sidebar_nav() == []
    assert plugin.get_status().sidebar_nav_enabled is True
    plugin.stop_service()

    # StateStore 并发 save_runtime_state（经 add_attention）与 put_jobs 串行落盘，不死锁也不让旧快照覆盖新状态
    persisted: dict[str, Any] = {}
    save_order: list[tuple[int, int]] = []
    first_entered = threading.Event()
    allow_first_finish = threading.Event()

    def _ordered_save(k: str, val: Any) -> None:
        if k == DATA_KEY_RUNTIME_STATE:
            snap = (len(val["attention_items"]), len(val["pending_jobs"]))
            save_order.append(snap)
            if len(save_order) == 1:
                first_entered.set()
                assert allow_first_finish.wait(timeout=5.0)
        persisted[k] = copy.deepcopy(val)

    store = StateStore(get_data=persisted.get, save_data=_ordered_save, clock=FakeClock())
    errors: list[BaseException] = []

    def _t_att() -> None:
        try:
            store.add_attention(cirvel_schemas.AttentionItem(item_id="a1", title="A1", reason="r", created_at=1.0))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def _t_job() -> None:
        try:
            assert first_entered.wait(timeout=5.0)
            store.put_jobs([PendingJob(job_id="j1", kind="plex_delete", title="J1", created_at=2.0)])
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=_t_att)
    t2 = threading.Thread(target=_t_job)
    t1.start()
    t2.start()
    assert first_entered.wait(timeout=5.0)
    allow_first_finish.set()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)
    assert not t1.is_alive() and not t2.is_alive() and not errors
    assert save_order == [(1, 0), (1, 1)]
    assert "a1" in persisted[DATA_KEY_RUNTIME_STATE]["attention_items"]
    assert "j1" in persisted[DATA_KEY_RUNTIME_STATE]["pending_jobs"]


def test_single_strm_delete_shared_item_count_and_concise_multi_note_summary() -> None:
    """
    删 1 条 STRM 同时触发 plex_delete + cloud_delete：
    1. 同一被删路径共用规范计数键，合并后 item_count == 1（不再虚报为 2）；
    2. 未改动任何文件/记录且有 2 条说明时，生成简明单句摘要且不吞掉 kept_notes 供详情展开；
    3. 同一请求删 3 集不同 STRM 仍准确合并为 item_count == 3；
    4. 仅有单条说明时保持原有摘要行为不变。
    """
    from app.plugins.cirvel.cloud import CloudStorage
    from app.plugins.cirvel.store import activity_summary

    fake_helper = lambda: SimpleNamespace(
        get_storagies=lambda: [SimpleNamespace(id="115", name="115网盘", type="u115")],
        get_storage=lambda sid: SimpleNamespace(id="115", name="115网盘", type="u115") if sid == "115" else None,
    )
    fake_chain = SimpleNamespace(
        get_file_item_strict=lambda **kw: None,
        list_files_strict=lambda fileitem: [],
        delete_file=lambda *a, **kw: True,
    )
    storage = CloudStorage(chain_factory=lambda: fake_chain, helper_factory=fake_helper)
    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper, cloud_storage=storage)
    key = "s" * 48
    plugin.init_plugin({
        "enabled": True,
        "plugin_key": key,
        "linked_cleanup_enabled": True,
        "cloud_delete_enabled": True,
        "cloud_mappings": [{"plex_prefix": "/strm/mapped", "storage": "115", "cloud_prefix": "/cloud/mapped"}],
    })

    # 1. 删除 1 部未映射且无整理记录的 STRM 电影 -> plex_delete + cloud_delete 合并为 item_count=1 + 简明摘要
    single_payload = {
        "event": "media.deleted",
        "Server": {"title": "MainPlex", "uuid": "uuid-main"},
        "Extra": {
            "event_id": "single-strm-1",
            "request_id": "req-single-strm-1",
            "time": 1766701000,
            "item": {"type": "movie", "title": "SoloFilm", "year": 2024, "guids": ["tmdb://70001"]},
            "deleted_parts": [
                {"path": "/strm/unmapped/SoloFilm (2024)/SoloFilm.strm", "kind": "strm", "size": 2048},
            ],
            "remaining_parts": [],
        },
    }
    res = asyncio.run(plugin.api_cirvel_hook(_multipart_request(single_payload, key=key)))
    assert res.status_code == 200
    plugin._run_pending_cleanup_now()

    acts = [a for a in plugin._store.list_recent() if a.activity_id == "req:id:uuid-main:req-single-strm-1"]
    assert len(acts) == 1
    solo = acts[0]
    assert solo.item_count == 1
    assert len(solo.counted_item_keys) == 1
    assert len(solo.kept_notes) == 2
    assert solo.summary == "未匹配到关联目录或整理记录，未改动网盘、本地源文件与种子"
    assert all(note not in solo.summary for note in solo.kept_notes)

    # 2. 同一请求删除 3 集不同 STRM -> 6 个子任务（3 plex_delete + 3 cloud_delete）合并为 item_count == 3
    for ep in (1, 2, 3):
        ep_payload = {
            "event": "media.deleted",
            "Server": {"title": "MainPlex", "uuid": "uuid-main"},
            "Extra": {
                "event_id": f"batch-ep-{ep}",
                "request_id": "req-batch-3ep",
                "time": 1766701100 + ep,
                "item": {
                    "type": "episode",
                    "show_title": "BatchShow",
                    "year": 2025,
                    "season": 1,
                    "episode": ep,
                    "guids": [f"tmdb://7010{ep}"],
                },
                "deleted_parts": [
                    {"path": f"/strm/unmapped/BatchShow/S01E0{ep}.strm", "kind": "strm", "size": 1024},
                ],
                "remaining_parts": [],
            },
        }
        assert asyncio.run(plugin.api_cirvel_hook(_multipart_request(ep_payload, key=key))).status_code == 200
    plugin._run_pending_cleanup_now()

    batch_acts = [a for a in plugin._store.list_recent() if a.activity_id == "req:id:uuid-main:req-batch-3ep"]
    assert len(batch_acts) == 1
    batch = batch_acts[0]
    assert batch.item_count == 3
    assert len(batch.counted_item_keys) == 3
    assert batch.summary == "未匹配到关联目录或整理记录，未改动网盘、本地源文件与种子"
    assert any("共 3 个文件没有找到对应的整理记录，未改动本地源文件和种子" == n for n in batch.kept_notes)
    assert any("不在已配置的网盘目录对应范围内" in n for n in batch.kept_notes)

    # 2b. 整季 24 集命中网盘映射但网盘目录下未找到视频文件 + 无整理记录：同父目录自动合并计数为 1 条，外层摘要不含长路径
    for ep in range(1, 25):
        ep_payload = {
            "event": "media.deleted",
            "Server": {"title": "MainPlex", "uuid": "uuid-main"},
            "Extra": {
                "event_id": f"season-miss-{ep:02d}",
                "request_id": "req-season-24ep-miss",
                "time": 1766701150 + ep,
                "item": {
                    "type": "episode",
                    "show_title": "SeasonMiss",
                    "year": 2025,
                    "season": 1,
                    "episode": ep,
                    "guids": [f"tmdb://702{ep:02d}"],
                },
                "deleted_parts": [
                    {
                        "path": f"/strm/mapped/SeasonMiss (2025)/Season 01/SeasonMiss.S01E{ep:02d}.strm",
                        "kind": "strm",
                        "size": 1024,
                    },
                ],
                "remaining_parts": [],
            },
        }
        assert asyncio.run(plugin.api_cirvel_hook(_multipart_request(ep_payload, key=key))).status_code == 200
    plugin._run_pending_cleanup_now()

    miss_acts = [a for a in plugin._store.list_recent() if a.activity_id == "req:id:uuid-main:req-season-24ep-miss"]
    assert len(miss_acts) == 1
    miss24 = miss_acts[0]
    assert miss24.item_count == 24
    assert miss24.summary == "网盘对应目录下未找到视频文件，且无整理记录，未改动网盘、本地源文件与种子"
    assert "/cloud/mapped" not in miss24.summary
    assert len(miss24.kept_notes) == 2
    assert (
        "共 24 个文件在「115网盘」目录「/cloud/mapped/SeasonMiss (2025)/Season 01」下未找到对应视频文件，"
        "未改动网盘文件（请核对网盘目录对应）"
    ) in miss24.kept_notes
    assert "共 24 个文件没有找到对应的整理记录，未改动本地源文件和种子" in miss24.kept_notes

    # 3. 历史旧句式兼容合并、仅网盘未命中、带实际清理效果短摘要、通用多说明与单说明分别验证
    from app.plugins.cirvel.schemas import CleanupFileRecord, RecentCleanupActivity
    from app.plugins.cirvel.store import _merge_activities

    legacy_pair = RecentCleanupActivity(
        activity_id="req:legacy",
        kind="plex_delete",
        title="Legacy",
        summary="",
        kept_notes=["网盘文件已不存在", "没有找到对应的整理记录，未改动源文件和种子"],
        completed_at=1766701200.0,
    )
    assert activity_summary(legacy_pair) == "网盘对应目录下未找到视频文件，且无整理记录，未改动网盘、本地源文件与种子"

    legacy_single = legacy_pair.model_copy(update={"kept_notes": ["网盘文件已不存在"]})
    assert activity_summary(legacy_single) == "网盘对应目录下未找到视频文件，未改动网盘"

    multi_dir_miss = legacy_pair.model_copy(
        update={
            "kept_notes": [
                "在「115网盘」目录「/cloud/tv/Show/Season 01」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）",
                "在「115网盘」目录「/cloud/tv/Show/Season 02」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）",
            ]
        }
    )
    assert activity_summary(multi_dir_miss) == "网盘对应目录下未找到视频文件，未改动网盘"

    # 新旧无整理记录句式混合合并，计数相加并产出新句式
    mixed_old = legacy_pair.model_copy(update={"kept_notes": ["没有找到对应的整理记录，未改动源文件和种子"]})
    mixed_new = legacy_pair.model_copy(update={"kept_notes": ["共 2 个文件没有找到对应的整理记录，未改动本地源文件和种子"]})
    merged_hist = _merge_activities(mixed_old, mixed_new)
    assert merged_hist.kept_notes == ["共 3 个文件没有找到对应的整理记录，未改动本地源文件和种子"]

    # 有实际本地清理效果时，带长路径的网盘未命中在摘要中替换为短句，详情保留原路径
    with_local_del = legacy_pair.model_copy(
        update={
            "deleted_files": [
                CleanupFileRecord(name="Film.mkv", path="/downloads/Film.mkv", storage="local", size=100, freed_size=100)
            ],
            "kept_notes": [
                "在「115网盘」目录「/cloud/movies/Very/Long/Path」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）"
            ],
        }
    )
    with_local_summary = activity_summary(with_local_del)
    assert with_local_summary == "删除 1 个本地文件，网盘对应目录下未找到视频文件"
    assert "/cloud/movies/Very/Long/Path" not in with_local_summary

    two_other = legacy_pair.model_copy(update={"kept_notes": ["另一个版本还在用这份网盘文件", "已重新整理，未删除"]})
    two_summary = activity_summary(two_other)
    assert two_summary == "已完成核对，未改动文件与种子（共 2 项说明）"
    assert all(note not in two_summary for note in two_other.kept_notes)

    single_other = legacy_pair.model_copy(update={"kept_notes": ["另一个版本还在用这份网盘文件"]})
    assert activity_summary(single_other) == "另一个版本还在用这份网盘文件"

    # 4. 已无整理记录时在 Plex 删唯一 STRM 且命中网盘映射：保留 TMDB 海报（含路径 {tmdb-xxx} 回退）、展示网盘名而非 storage-uuid、摘要不啰嗦
    from app.schemas.file import FileItem

    uuid_sid = "storage-8e3066cec5195687be28fc5f90bb2cbe"
    cloud_dir_path = "/Link/3-PT-Movie/速度与激情10 (2023){tmdb-385687}/"
    cloud_vid_path = f"{cloud_dir_path}速度与激情10 (2023) - 2160p.mkv"
    cloud_dir_item = FileItem(storage=uuid_sid, type="dir", path=cloud_dir_path, name="速度与激情10 (2023){tmdb-385687}")
    cloud_file_item = FileItem(
        storage=uuid_sid,
        type="file",
        path=cloud_vid_path,
        name="速度与激情10 (2023) - 2160p.mkv",
        size=27812345678,
    )
    cloud_entries = {
        (uuid_sid, cloud_dir_path.rstrip("/")): cloud_dir_item,
        (uuid_sid, cloud_dir_path): cloud_dir_item,
        (uuid_sid, cloud_vid_path): cloud_file_item,
    }
    fake_helper_uuid = lambda: SimpleNamespace(
        get_storagies=lambda: [SimpleNamespace(id=uuid_sid, name="OpenList网盘", type="alist")],
        get_storage=lambda sid: SimpleNamespace(id=uuid_sid, name="OpenList网盘", type="alist") if sid == uuid_sid else None,
    )
    fake_chain_uuid = SimpleNamespace(
        get_file_item_strict=lambda storage, path: cloud_entries.get((storage, str(path))),
        list_files_strict=lambda fileitem: [cloud_file_item] if fileitem.type == "dir" else [],
        delete_file=lambda item: True,
    )
    storage_uuid = CloudStorage(chain_factory=lambda: fake_chain_uuid, helper_factory=fake_helper_uuid)
    plugin2, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper, cloud_storage=storage_uuid)
    plugin2._notifier._obtain_img = (
        lambda **kw: f"https://image.tmdb.org/t/p/w500/fastx_{kw['mediaid']}.jpg"
    )
    plugin2.init_plugin({
        "enabled": True,
        "plugin_key": key,
        "linked_cleanup_enabled": True,
        "cloud_delete_enabled": True,
        "cloud_mappings": [{"plex_prefix": "/strm/pt", "storage": uuid_sid, "cloud_prefix": "/Link/3-PT-Movie"}],
    })
    fastx_payload = {
        "event": "media.deleted",
        "Server": {"title": "MainPlex", "uuid": "uuid-main"},
        "Extra": {
            "event_id": "fastx-del-1",
            "request_id": "req-fastx-del-1",
            "time": 1766701300,
            "item": {"type": "movie", "title": "速度与激情10", "year": 2023, "guids": []},
            "deleted_parts": [
                {
                    "path": "/strm/pt/速度与激情10 (2023){tmdb-385687}/速度与激情10 (2023) - 2160p.strm",
                    "kind": "strm",
                    "size": 27812345678,
                }
            ],
            "remaining_parts": [],
        },
    }
    assert asyncio.run(plugin2.api_cirvel_hook(_multipart_request(fastx_payload, key=key))).status_code == 200
    plugin2._run_pending_cleanup_now()
    fastx_acts = [a for a in plugin2._store.list_recent() if a.activity_id == "req:id:uuid-main:req-fastx-del-1"]
    assert len(fastx_acts) == 1
    fastx = fastx_acts[0]
    assert fastx.item_count == 1
    assert fastx.poster == "https://image.tmdb.org/t/p/w500/fastx_385687.jpg"
    assert len(fastx.deleted_files) == 1
    assert fastx.deleted_files[0].storage == "OpenList网盘"
    assert fastx.summary == "删除 1 个网盘文件"
    assert fastx.kept_notes == ["没有找到对应的整理记录，未改动本地源文件和种子"]

    # 5. get_form 返回当前已生效的保存配置（非默认全关）；且 post_message 清除默认 MP_DOMAIN 详情链接以不渲染「查看详情」
    _, form_model = plugin2.get_form()
    assert form_model["linked_cleanup_enabled"] is True
    assert form_model["cloud_delete_enabled"] is True
    assert len(form_model["cloud_mappings"]) == 1

    from app.sdk.config import settings as host_settings
    from app.sdk.plugin import PluginChain

    captured_chain_msgs: list[Any] = []
    orig_domain = host_settings.APP_DOMAIN
    orig_pc_post = PluginChain.post_message
    try:
        host_settings.APP_DOMAIN = "https://mp.example.com"
        PluginChain.post_message = lambda _self, msg, *a, **kw: captured_chain_msgs.append(msg)  # type: ignore[method-assign]
        plugin3, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
        try:
            plugin3.init_plugin({"enabled": True, "plugin_key": key, "play_notify_enabled": True})
            plugin3._notifier.send_test(server_name="Ranzhi-Plex")
        finally:
            plugin3.stop_service()
    finally:
        PluginChain.post_message = orig_pc_post  # type: ignore[method-assign]
        host_settings.APP_DOMAIN = orig_domain
    assert len(captured_chain_msgs) == 1
    assert captured_chain_msgs[0].link is None

    plugin2.stop_service()
    plugin.stop_service()


def test_library_new_summary_hook_populates_interleaved_posters_and_respects_existing() -> None:
    """/hook 收到 library.new summary 且未带 posters 时自动交错补齐 4 张海报；已带白名单 posters 时不重复补拉。"""
    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    key = "s" * 48
    obtain_calls: list[tuple[MediaType, int]] = []

    def _obtain(*, mediaid: int, mtype: MediaType, image_type: MediaImageType) -> str:
        obtain_calls.append((mtype, mediaid))
        return f"https://image.tmdb.org/t/p/w500/{mtype.name.lower()}-{mediaid}.jpg"

    plugin._notifier._obtain_img = _obtain
    plugin.init_plugin({"enabled": True, "plugin_key": key, "ingest_notify_enabled": False})
    try:
        payload_auto = {
            "event": "library.new",
            "Server": {"title": "客厅 Plex", "uuid": "uuid-main"},
            "Metadata": {"type": "movie", "title": "新增 5 部影视"},
            "Extra": {
                "event_id": "sum-hook-auto-1",
                "time": 1766702000,
                "kind": "summary",
                "movie_count": 3,
                "show_count": 2,
                "movies": [
                    {"title": "电影一", "guids": ["tmdb://11"]},
                    {"title": "电影二", "guids": ["tmdb://12"]},
                    {"title": "电影三", "guids": ["tmdb://13"]},
                ],
                "shows": [
                    {"title": "剧集一", "guids": ["tmdb://21"]},
                    {"title": "剧集二", "guids": ["tmdb://22"]},
                ],
                "card": {
                    "kind": "summary",
                    "title": "新增 5 部影视",
                    "rows": [],
                    "quotes": [{"heading": "电影 3 部", "lines": ["电影一 等"], "expandable": False}],
                },
            },
        }
        app = _build_plugin_app(plugin)
        r1 = asyncio.run(_asgi_post_hook(app, payload_auto, key=key))
        assert r1.status_code == 200
        by_id = {a.activity_id: a for a in plugin._store.list_recent()}
        assert by_id["ingest:sum-hook-auto-1"].posters == [
            "https://image.tmdb.org/t/p/w500/movie-11.jpg",
            "https://image.tmdb.org/t/p/w500/tv-21.jpg",
            "https://image.tmdb.org/t/p/w500/movie-12.jpg",
            "https://image.tmdb.org/t/p/w500/tv-22.jpg",
        ]
        assert by_id["ingest:sum-hook-auto-1"].item_count == 5
        assert by_id["ingest:sum-hook-auto-1"].summary == "电影 3 部"
        assert len(obtain_calls) == 4

        # 若上游已在 card.posters 提供白名单海报，直接沿用不再外调 obtain_summary_posters
        obtain_calls.clear()
        payload_preset = copy.deepcopy(payload_auto)
        payload_preset["Extra"]["event_id"] = "sum-hook-preset-2"
        payload_preset["Extra"]["card"]["posters"] = [
            "https://image.tmdb.org/t/p/w500/pre-1.jpg",
            "https://image.tmdb.org/t/p/w500/pre-2.jpg",
        ]
        r2 = asyncio.run(_asgi_post_hook(app, payload_preset, key=key))
        assert r2.status_code == 200
        by_id2 = {a.activity_id: a for a in plugin._store.list_recent()}
        assert by_id2["ingest:sum-hook-preset-2"].posters == [
            "https://image.tmdb.org/t/p/w500/pre-1.jpg",
            "https://image.tmdb.org/t/p/w500/pre-2.jpg",
        ]
        assert obtain_calls == []
    finally:
        plugin.stop_service()


def test_library_new_hook_backfills_media_after_response_without_blocking_or_duplicating() -> None:
    """
    回归 B1（零 sleep，使用真实阻塞事件与屏障）：
    1. summary 慢取图阻塞期间：HTTP 200 已返回、动态已写入、事件已标记、汇总通知已投递；
       重发同事件直接命中去重不重复取图/发信/建动态；取图放行后海报合并进同一条动态且保留 item_count 与 summary；
    2. 取图抛错失败时，已落动态与汇总通知均不受影响；
    3. 单片 library.new 缺 image_url 走 obtain_backdrop_url 同样在应答后后台回填，不阻塞应答与重发去重；
    4. 并发重发与后台回填交错时，绝不产生重复动态、不丢海报且不打乱更新事件顺序。
    """
    from app.schemas.types import MediaImageType

    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper)
    key = "b" * 48
    sent_msgs: list[dict[str, Any]] = []
    plugin.post_message = lambda **kw: sent_msgs.append(kw)
    plugin.init_plugin({"enabled": True, "plugin_key": key, "ingest_notify_enabled": True})
    app = _build_plugin_app(plugin)

    def _summary_payload(event_id: str, ts: int = 1766703000) -> dict[str, Any]:
        return {
            "event": "library.new",
            "Server": {"title": "客厅 Plex", "uuid": "uuid-main"},
            "Metadata": {"type": "movie", "title": "新增 5 部影视"},
            "Extra": {
                "event_id": event_id,
                "time": ts,
                "kind": "summary",
                "movie_count": 3,
                "show_count": 2,
                "movies": [
                    {"title": "电影一", "guids": ["tmdb://11"]},
                    {"title": "电影二", "guids": ["tmdb://12"]},
                    {"title": "电影三", "guids": ["tmdb://13"]},
                ],
                "shows": [
                    {"title": "剧集一", "guids": ["tmdb://21"]},
                    {"title": "剧集二", "guids": ["tmdb://22"]},
                ],
                "card": {
                    "kind": "summary",
                    "title": "新增 5 部影视",
                    "rows": [],
                    "quotes": [{"heading": "电影 3 部，剧集 2 部", "lines": ["电影一 等"], "expandable": False}],
                    "footer": "客厅 Plex",
                },
            },
        }

    try:
        # 1. summary 慢取图阻塞：应答/动态/标记/通知均先于取图完成，重发去重，放行后海报补进同一条动态
        obtain_calls: list[tuple[MediaType, int]] = []
        img_started = threading.Event()
        img_release = threading.Event()

        def _blocking_summary_obtain(*, mediaid: int, mtype: MediaType, image_type: MediaImageType) -> str:
            obtain_calls.append((mtype, mediaid))
            img_started.set()
            assert img_release.wait(timeout=5.0), "测试等待释放 summary 慢取图超时"
            return f"https://image.tmdb.org/t/p/w500/{mtype.name.lower()}-{mediaid}.jpg"

        plugin._notifier._obtain_img = _blocking_summary_obtain
        sum_ev = _summary_payload("b1-sum-slow-1", ts=1766703000)

        async def _run_slow_summary() -> None:
            resp_sent = asyncio.Event()
            task1 = asyncio.create_task(_asgi_post_hook(app, sum_ev, key=key, on_response_sent=resp_sent))
            try:
                assert await asyncio.to_thread(img_started.wait, 5.0) is True
                # 取图刚开始且尚未放行时，HTTP 200、动态写入、事件去重标记与汇总通知均必须已完成
                assert resp_sent.is_set() is True
                assert plugin._store.is_hook_seen("uuid-main", "b1-sum-slow-1") is True
                matches = [a for a in plugin._store.list_recent() if a.activity_id == "ingest:b1-sum-slow-1"]
                assert len(matches) == 1
                assert matches[0].posters == []
                assert matches[0].item_count == 5
                assert matches[0].summary == "电影 3 部，剧集 2 部"
                assert len(sent_msgs) == 1 and sent_msgs[0]["notice_type"] == "ingest_summary"

                # 取图阻塞期间重发同一事件：直接返回 200，不重复处理
                r_dup = await _asgi_post_hook(app, sum_ev, key=key)
                assert r_dup.status_code == 200
                assert len(obtain_calls) == 1
                assert len(sent_msgs) == 1
                assert len([a for a in plugin._store.list_recent() if a.activity_id == "ingest:b1-sum-slow-1"]) == 1

                # 取图期间又到达一条更新的入库事件，验证稍后回填旧汇总海报时不打乱新旧顺序
                newer_ev = _summary_payload("b1-sum-newer-2", ts=1766703100)
                newer_ev["Extra"]["card"]["posters"] = ["https://image.tmdb.org/t/p/w500/newer-1.jpg"]
                r_newer = await _asgi_post_hook(app, newer_ev, key=key)
                assert r_newer.status_code == 200
            finally:
                img_release.set()
            r1 = await task1
            assert r1.status_code == 200

        asyncio.run(_run_slow_summary())
        recent_after = plugin._store.list_recent()
        matches_after = [a for a in recent_after if a.activity_id == "ingest:b1-sum-slow-1"]
        assert len(matches_after) == 1
        assert matches_after[0].posters == [
            "https://image.tmdb.org/t/p/w500/movie-11.jpg",
            "https://image.tmdb.org/t/p/w500/tv-21.jpg",
            "https://image.tmdb.org/t/p/w500/movie-12.jpg",
            "https://image.tmdb.org/t/p/w500/tv-22.jpg",
        ]
        assert matches_after[0].item_count == 5
        assert matches_after[0].summary == "电影 3 部，剧集 2 部"
        assert [a.activity_id for a in recent_after[:2]] == ["ingest:b1-sum-newer-2", "ingest:b1-sum-slow-1"]
        assert len(obtain_calls) == 4
        assert len(sent_msgs) == 2

        # 2. 取图失败（抛出异常）：动态与通知均不受影响
        sent_msgs.clear()

        def _failing_obtain(**_kw: Any) -> str:
            raise RuntimeError("tmdb connection reset")

        plugin._notifier._obtain_img = _failing_obtain
        fail_ev = _summary_payload("b1-sum-fail-3", ts=1766703200)
        r_fail_img = asyncio.run(_asgi_post_hook(app, fail_ev, key=key))
        assert r_fail_img.status_code == 200
        assert plugin._store.is_hook_seen("uuid-main", "b1-sum-fail-3") is True
        fail_acts = [a for a in plugin._store.list_recent() if a.activity_id == "ingest:b1-sum-fail-3"]
        assert len(fail_acts) == 1
        assert fail_acts[0].posters == []
        assert fail_acts[0].item_count == 5
        assert fail_acts[0].summary == "电影 3 部，剧集 2 部"
        assert len(sent_msgs) == 1 and sent_msgs[0]["notice_type"] == "ingest_summary"

        # 3. 单片 library.new 补横图（obtain_backdrop_url）同样放应答后后台任务
        plugin.init_plugin({"enabled": True, "plugin_key": key, "ingest_notify_enabled": False})
        bd_calls: list[tuple[MediaType, int, MediaImageType]] = []
        bd_started = threading.Event()
        bd_release = threading.Event()

        def _blocking_backdrop_obtain(*, mediaid: int, mtype: MediaType, image_type: MediaImageType) -> str:
            bd_calls.append((mtype, mediaid, image_type))
            bd_started.set()
            assert bd_release.wait(timeout=5.0), "测试等待释放单片横图超时"
            return f"https://image.tmdb.org/t/p/w1280/bd-{mediaid}.jpg"

        plugin._notifier._obtain_img = _blocking_backdrop_obtain
        single_ev = {
            "event": "library.new",
            "Server": {"title": "客厅 Plex", "uuid": "uuid-main"},
            "Metadata": {"type": "movie", "title": "星际穿越", "year": 2014},
            "Extra": {
                "event_id": "b1-single-bd-1",
                "time": 1766703300,
                "kind": "movie",
                "guids": ["tmdb://157336"],
                "card": {
                    "kind": "movie",
                    "title": "星际穿越 (2014)",
                    "subtitle": "新增科幻电影",
                    "rows": [{"label": "画质", "value": "4K"}],
                    "quotes": [],
                    "footer": "客厅 Plex",
                },
            },
        }

        async def _run_slow_single() -> None:
            resp_sent = asyncio.Event()
            task = asyncio.create_task(_asgi_post_hook(app, single_ev, key=key, on_response_sent=resp_sent))
            try:
                assert await asyncio.to_thread(bd_started.wait, 5.0) is True
                assert resp_sent.is_set() is True
                assert plugin._store.is_hook_seen("uuid-main", "b1-single-bd-1") is True
                cur = [a for a in plugin._store.list_recent() if a.activity_id == "ingest:b1-single-bd-1"]
                assert len(cur) == 1
                assert cur[0].backdrop is None
                assert cur[0].item_count == 1
                assert cur[0].summary == "新增科幻电影（4K）"

                r_dup = await _asgi_post_hook(app, single_ev, key=key)
                assert r_dup.status_code == 200
                assert len(bd_calls) == 1
            finally:
                bd_release.set()
            r_done = await task
            assert r_done.status_code == 200

        asyncio.run(_run_slow_single())
        single_after = [a for a in plugin._store.list_recent() if a.activity_id == "ingest:b1-single-bd-1"]
        assert len(single_after) == 1
        assert single_after[0].backdrop == "https://image.tmdb.org/t/p/w1280/bd-157336.jpg"
        assert single_after[0].item_count == 1
        assert single_after[0].summary == "新增科幻电影（4K）"
        assert bd_calls == [(MediaType.MOVIE, 157336, MediaImageType.Backdrop)]

        # 4. 并发重复请求与后台取图竞态：双请求同时越过 is_hook_seen 也不产生重复动态、不重复取图、不丢海报
        plugin.init_plugin({"enabled": True, "plugin_key": key, "ingest_notify_enabled": True})
        sent_msgs.clear()
        race_calls: list[tuple[MediaType, int]] = []
        race_started = threading.Event()
        race_release = threading.Event()
        barrier = threading.Barrier(2, timeout=5.0)
        orig_get_servers = plugin._get_servers

        def _barrier_get_servers(*, force_refresh: bool = False):
            barrier.wait()
            return orig_get_servers(force_refresh=force_refresh)

        def _race_obtain(*, mediaid: int, mtype: MediaType, image_type: MediaImageType) -> str:
            race_calls.append((mtype, mediaid))
            race_started.set()
            assert race_release.wait(timeout=5.0), "测试等待释放并发取图超时"
            return f"https://image.tmdb.org/t/p/w500/race-{mtype.name.lower()}-{mediaid}.jpg"

        plugin._get_servers = _barrier_get_servers  # type: ignore[method-assign]
        plugin._notifier._obtain_img = _race_obtain
        race_ev = _summary_payload("b1-sum-race-1", ts=1766703400)

        async def _run_concurrent_race() -> None:
            t1 = asyncio.create_task(_asgi_post_hook(app, race_ev, key=key))
            t2 = asyncio.create_task(_asgi_post_hook(app, race_ev, key=key))
            try:
                assert await asyncio.to_thread(race_started.wait, 5.0) is True
                assert len([a for a in plugin._store.list_recent() if a.activity_id == "ingest:b1-sum-race-1"]) == 1
            finally:
                race_release.set()
            ra, rb = await asyncio.gather(t1, t2)
            assert ra.status_code == 200 and rb.status_code == 200

        try:
            asyncio.run(_run_concurrent_race())
        finally:
            plugin._get_servers = orig_get_servers  # type: ignore[method-assign]

        race_acts = [a for a in plugin._store.list_recent() if a.activity_id == "ingest:b1-sum-race-1"]
        assert len(race_acts) == 1
        assert len(race_acts[0].posters) == 4
        assert race_acts[0].item_count == 5
        assert race_acts[0].summary == "电影 3 部，剧集 2 部"
        assert len(race_calls) == 4
        assert len(sent_msgs) == 1

        # 晚到的无图副本 add_recent 也不得抹掉已回填的海报或制造重复动态
        stale_copy = race_acts[0].model_copy(update={"posters": []})
        plugin._store.add_recent(stale_copy)
        race_acts_after = [a for a in plugin._store.list_recent() if a.activity_id == "ingest:b1-sum-race-1"]
        assert len(race_acts_after) == 1
        assert race_acts_after[0].posters == race_acts[0].posters
        assert race_acts_after[0].item_count == 5
        assert race_acts_after[0].summary == "电影 3 部，剧集 2 部"
    finally:
        plugin.stop_service()

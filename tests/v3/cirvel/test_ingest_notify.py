"""
Cirvel 3C 入库通知（经 MoviePilot 宿主渠道发送）与 3C 跨仓契约行为单测。

覆盖：Extra.notify 门控与缺省按 false、电影/合并一季/大批汇总三种结构化通知、
第 0 季写「特别篇」、无意义集名隐藏、多语种截断、公网图透传与安全过滤、
三类宿主渲染格式（rich_html/markdown/plain）、get_notification_types 声明与模板覆盖、
异步入队不阻塞 /hook、失败记日志不重试、「发一条测试」接口与表单复位、
以及删掉 handle_cirvel_library_new 后的契约守卫。
"""

from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

from app.application.messaging.template.plugin import plugin_notice_variables
from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.ingest_notify import (
    NOTICE_TYPE_INGEST,
    NOTICE_TYPE_INGEST_SUMMARY,
    IngestNotifyManager,
    build_library_new_activity,
    build_library_new_notification,
    sample_library_new_payload,
)
from app.plugins.cirvel.subscribe_backfill import SubscribeBackfillManager
from app.schemas.message import Message, NotificationContent, PluginNoticeRef
from app.schemas.notification import NotificationTextFormat
from app.schemas.system import MediaServerConf
from app.schemas.types import ContentType, MediaSource, MessageType
from tests.v3.cirvel._helpers import make_test_client
from tests.v3.cirvel.test_hook_receiver import (
    _FIXTURE,
    _make_runtime_plugin,
    _mount_plugin,
    _post_hook_multipart,
    _wait_until,
)
from tests.v3.cirvel.test_subscribe_backfill import _InMemorySubscribeRepo, _make_real_subscribe_chain, _sub

_LIBRARY_NEW_SAMPLES_PATH = Path(__file__).parent / "fixtures" / "library-new-samples.json"


def _summary_payload(*, notify: Any = True, image_url: str | None = "https://image.tmdb.org/t/p/w1280/sum.jpg") -> dict[str, Any]:
    extra: dict[str, Any] = {
        "event_id": "44445555666677778888999900001111",
        "time": 1766700500,
        "kind": "summary",
        "movie_count": 84,
        "show_count": 42,
        "episode_count": 913,
        "movies": [
            {"item_id": 700, "title": "星际穿越", "year": 2014, "library_id": "1", "source": "mixed"},
            {"item_id": 701, "title": "千与千寻", "year": 2001, "library_id": "1", "source": "strm"},
            {"item_id": 702, "title": "盗梦空间", "year": 2010, "library_id": "1", "source": "local"},
            {"item_id": 703, "title": "寄生虫", "year": 2019, "library_id": "1", "source": "strm"},
            {"item_id": 704, "title": "让子弹飞", "year": 2010, "library_id": "1", "source": "local"},
            {"item_id": 705, "title": "卧虎藏龙", "year": 2000, "library_id": "1", "source": "local"},
        ],
        "shows": [
            {"show_id": 500, "season_id": 501, "title": "神探夏洛克", "year": 2010, "season": 1, "episodes": [1, 2, 3], "episode_count": 3, "library_id": "2", "source": "strm"},
            {"show_id": 510, "season_id": 511, "title": "绝命毒师", "year": 2008, "season": 1, "episodes": [1, 2, 3, 4, 5, 6, 7], "episode_count": 7, "library_id": "2", "source": "local"},
            {"show_id": 520, "season_id": 521, "title": "琅琊榜", "year": 2015, "season": 1, "episode_count": 54, "library_id": "2", "source": "strm"},
            {"show_id": 530, "season_id": 531, "title": "漫长的季节", "year": 2023, "season": 1, "episode_count": 12, "library_id": "2", "source": "strm"},
            {"show_id": 540, "season_id": 541, "title": "黑镜", "year": 2011, "season": 1, "episodes": [1, 2, 3], "episode_count": 3, "library_id": "2", "source": "local"},
        ],
    }
    if notify is not None:
        extra["notify"] = notify
    if image_url is not None:
        extra["image_url"] = image_url
    return {
        "event": "library.new",
        "Server": {"title": "客厅 Plex", "uuid": "a1b2c3d4e5f60708090a0b0c0d0e0f10"},
        "Metadata": {"type": "movie", "ratingKey": "700", "key": "/library/metadata/700", "title": "新增 126 部影视", "year": 2014},
        "Extra": extra,
    }


def test_build_movie_season_special_and_summary_notifications_match_card_rules():
    """电影、一季（含第 0 季特别篇与占位集名过滤）、大批汇总的措辞、字段、折叠、公网图与三渠道渲染全部准确。"""
    # 1. 电影入库
    mv_payload = sample_library_new_payload("movie", server_name="客厅 Plex")
    mv_payload["Extra"]["audio"] = [
        "英语 TrueHD Atmos 7.1",
        "英语 AC3 5.1",
        "粤语 AAC 2.0",
        "国语 AAC 2.0",
        "日语 DTS-HD MA 5.1",
        "法语 AC3 5.1",
    ]
    mv_payload["Extra"]["subtitles"] = ["简中", "繁中", "英文", "日文", "法文"]
    mv = build_library_new_notification(mv_payload)
    assert mv is not None
    assert mv.notice_type == NOTICE_TYPE_INGEST
    assert mv.title == "星际穿越 (2014)"
    assert mv.image == "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg"
    assert mv.content.links == []
    assert mv.content.footer == "客厅 Plex"
    assert [(f.label, f.value, f.full_width) for f in mv.content.fields] == [
        ("入库", "新增科幻电影 · 评分 8.5 · 2 小时 49 分", True),
        ("画质", "4K · 杜比视界 · HEVC", True),
        ("音轨", "国语 · 粤语 · 英语 Atmos 等 5 种", True),
        ("字幕", "简体中文 · 繁体中文 · 英文 等 5 种", True),
        ("文件", "62.4 GB · 本地 + STRM", True),
    ]
    assert len(mv.content.blocks) == 1 and mv.content.blocks[0].title == "简介" and mv.content.blocks[0].collapsed is True

    # 宿主三种渲染格式均能完整输出且无断层
    html_out = mv.content.render(NotificationTextFormat.RICH_HTML)
    md_out = mv.content.render(NotificationTextFormat.MARKDOWN)
    plain_out = mv.content.plain_text()
    assert "<h3>星际穿越 (2014)</h3>" in html_out and "<blockquote expandable>" in html_out and "<footer>客厅 Plex</footer>" in html_out
    assert "**画质**：4K · 杜比视界 · HEVC" in md_out and "客厅 Plex" in md_out
    assert "入库：新增科幻电影 · 评分 8.5 · 2 小时 49 分" in plain_out and "简介\n近未来的地球" in plain_out and "客厅 Plex" in plain_out

    # 不安全或缺失图片不透传
    no_img_payload = copy.deepcopy(mv_payload)
    no_img_payload["Extra"]["image_url"] = "https://user:pass@example.com/a.jpg"
    assert build_library_new_notification(no_img_payload).image is None
    del no_img_payload["Extra"]["image_url"]
    assert build_library_new_notification(no_img_payload).image is None

    # 2. 一季合并（3 集不折叠；>3 集折叠；全占位集名不显示；第 0 季写「特别篇」）
    s3 = build_library_new_notification(sample_library_new_payload("season", server_name="客厅 Plex"))
    assert s3 is not None and s3.title == "神探夏洛克 · 第 1 季"
    assert s3.content.fields[0].value == "新增第 1 至 3 集"
    assert len(s3.content.blocks) == 1 and s3.content.blocks[0].collapsed is False
    assert "1. 粉色的研究\n2. 盲眼银行家\n3. 致命游戏" == s3.content.blocks[0].text

    s4_payload = sample_library_new_payload("season", server_name="客厅 Plex")
    s4_payload["Extra"]["season"] = 0
    s4_payload["Extra"]["episodes"] = [1, 2, 3, 4]
    s4_payload["Extra"]["episode_titles"].append({"index": 4, "title": "可恶的新娘"})
    s0 = build_library_new_notification(s4_payload)
    assert s0 is not None and s0.title == "神探夏洛克 · 特别篇"
    assert "第 0 季" not in s0.title
    assert len(s0.content.blocks) == 1 and s0.content.blocks[0].collapsed is True

    placeholder_payload = copy.deepcopy(s4_payload)
    placeholder_payload["Extra"]["episode_titles"] = [
        {"index": 1, "title": "第 1 集"},
        {"index": 2, "title": "Episode 2"},
        {"index": 3, "title": "S00E03"},
    ]
    assert build_library_new_notification(placeholder_payload).content.blocks == []

    # 3. 大批入库汇总
    sm = build_library_new_notification(_summary_payload(notify=True))
    assert sm is not None and sm.notice_type == NOTICE_TYPE_INGEST_SUMMARY
    assert sm.title == "新增 126 部影视"
    assert sm.content.fields == []
    assert [(b.title, b.text) for b in sm.content.blocks] == [
        ("电影 84 部", "星际穿越 · 千与千寻 · 盗梦空间 · 寄生虫 · 让子弹飞 等"),
        ("电视剧 42 部 · 913 集", "神探夏洛克 · 绝命毒师 · 琅琊榜 · 漫长的季节 · 黑镜 等"),
    ]
    assert sm.content.footer == "客厅 Plex"


def test_season_zero_displays_as_special_in_ingest_and_subscribe_activities():
    """第 0 季在「入库」动态和「订阅补集」动态里一律写「特别篇」，不出现「第 0 季」。"""
    sp_payload = sample_library_new_payload("season", server_name="客厅 Plex")
    sp_payload["Extra"]["season"] = 0
    sp_payload["Extra"]["episodes"] = [1]
    act = build_library_new_activity(sp_payload, event_id="sp-ev-1", server_name="客厅 Plex", now=1000.0)
    assert act.title == "神探夏洛克 特别篇" and "第 0 季" not in act.title

    repo = _InMemorySubscribeRepo(
        [_sub(77, name="神探夏洛克", year="2010", season=0, total_episode=2, note=[], media_source=MediaSource.TMDB, media_id="19885")]
    )
    client, _ = make_test_client(lambda *_: (200, {}))
    sb = SubscribeBackfillManager(client=client, subscribe_chain_factory=lambda: _make_real_subscribe_chain(repo))
    assert sb.enqueue_library_new(sp_payload) is True
    sb.process_pending(servers=[], endpoints_by_name={})
    sb_acts = sb.get_status().recent_activities
    assert len(sb_acts) == 1 and sb_acts[0].title == "神探夏洛克 特别篇" and "第 0 季" not in sb_acts[0].title


def test_hook_contract_notify_gating_summary_and_nonblocking_send_no_retry():
    """
    通过真实 /hook 验证 3C 契约：
    - 默认关闭入库通知且 /status.features.ingest_notify=False；开启后为 True；
    - notify=false 或缺省：不发通知也不写「入库」动态，但补订阅照常处理每条逐条事件；
    - summary + notify=true：发汇总通知、写 1 条汇总动态、不进补订阅；
    - 收到推送入队即回 200 不阻塞；同一 event_id 去重；宿主发送抛错只记日志不重试。
    """
    samples = json.loads(_LIBRARY_NEW_SAMPLES_PATH.read_text(encoding="utf-8"))
    known_uuid = samples["library_new_movie"]["Server"]["uuid"]
    header_name = _FIXTURE["header"]
    repo = _InMemorySubscribeRepo(
        [_sub(81, name="神探夏洛克", year="2010", season=1, total_episode=5, note=[], media_source=MediaSource.TMDB, media_id="19885")]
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
    assert not hasattr(Cirvel, "handle_cirvel_library_new")

    sent: list[dict[str, Any]] = []
    block_send = threading.Event()
    fail_once = {"flag": False}

    def fake_post_message(**kwargs: Any) -> None:
        block_send.wait(timeout=2.0)
        if fail_once["flag"]:
            fail_once["flag"] = False
            raise RuntimeError("channel down")
        sent.append(kwargs)

    plugin.post_message = fake_post_message  # type: ignore[method-assign]
    plugin._ingest_notify._post_message_fn = fake_post_message
    block_send.set()

    ms_confs = {"客厅 Plex": MediaServerConf(name="客厅 Plex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "t"})}
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_confs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        # 1. 默认关闭：/status 报 ingest_notify=False；notify=True 写动态但不发通知。
        plugin.init_plugin({"enabled": True})
        try:
            assert _wait_until(lambda: plugin._initial_sync_done)
            client = _mount_plugin(plugin)
            auth = {header_name: plugin.get_status().connection.plugin_key}
            r_st = client.post(_FIXTURE["status"]["path"], json={"server_uuid": known_uuid}, headers=auth)
            assert r_st.status_code == 200 and r_st.json()["features"]["ingest_notify"] is False

            mv_on = copy.deepcopy(samples["library_new_movie"])
            mv_on["Extra"]["notify"] = True
            assert _post_hook_multipart(client, mv_on, headers=auth).status_code == 200
            assert sent == []
            assert len([a for a in plugin.get_status().linked_cleanup.recent_activities if a.kind == "library_new"]) == 1
        finally:
            plugin.stop_service()

        # 2. 开启入库通知：/status 报 ingest_notify=True
        plugin.init_plugin({"enabled": True, "ingest_notify_enabled": True, "subscribe_backfill_enabled": True})
        try:
            assert _wait_until(lambda: plugin._initial_sync_done)
            client = _mount_plugin(plugin)
            auth = {header_name: plugin.get_status().connection.plugin_key}
            r_st = client.post(_FIXTURE["status"]["path"], json={"server_uuid": known_uuid}, headers=auth)
            assert r_st.status_code == 200 and r_st.json()["features"]["ingest_notify"] is True

            # 2a. notify=False 与缺 notify：不发通知也不写「入库」动态，但补订阅仍处理第 1、2 集！
            ep_false = copy.deepcopy(samples["library_new_episode"])
            ep_false["Extra"]["event_id"] = "ev-notify-false"
            ep_false["Extra"]["notify"] = False
            ep_false["Extra"]["episodes"] = [1]
            assert _post_hook_multipart(client, ep_false, headers=auth).status_code == 200

            ep_missing = copy.deepcopy(samples["library_new_episode"])
            ep_missing["Extra"]["event_id"] = "ev-notify-missing"
            ep_missing["Extra"].pop("notify", None)
            ep_missing["Extra"]["episodes"] = [2]
            assert _post_hook_multipart(client, ep_missing, headers=auth).status_code == 200

            assert _wait_until(lambda: repo.get(81).note == [1, 2])
            assert sent == []
            # 只有步骤 1 留下的那 1 条电影动态，不会新增这 2 条
            assert len([a for a in plugin.get_status().linked_cleanup.recent_activities if a.kind == "library_new"]) == 1

            # 2b. 汇总 notify=True：先卡住后台发送确认 /hook 立即返回，再放行确认发出 1 条汇总通知 + 1 条汇总动态且不进补订阅。
            block_send.clear()
            sum_ev = _summary_payload(notify=True)
            r_sum = _post_hook_multipart(client, sum_ev, headers=auth)
            assert r_sum.status_code == 200 and r_sum.json()["status"] == "accepted"
            # 重复 event_id 去重
            assert _post_hook_multipart(client, sum_ev, headers=auth).status_code == 200
            block_send.set()
            assert _wait_until(lambda: len(sent) == 1)
            assert sent[0]["mtype"] == MessageType.MediaServer
            assert sent[0]["notice_type"] == NOTICE_TYPE_INGEST_SUMMARY
            assert sent[0]["title"] == "新增 126 部影视"
            assert sent[0]["image"] == "https://image.tmdb.org/t/p/w1280/sum.jpg"
            assert isinstance(sent[0]["rich_content"], NotificationContent)
            assert "rich_message" not in sent[0] and "buttons" not in sent[0] and "link" not in sent[0]
            assert repo.get(81).note == [1, 2]
            ingest_acts = [a for a in plugin.get_status().linked_cleanup.recent_activities if a.kind == "library_new"]
            assert any(a.title == "新增 126 部影视" and a.item_count == 126 for a in ingest_acts)

            # 2c. 发送失败仅记日志，绝不重试
            fail_once["flag"] = True
            ep_fail = copy.deepcopy(samples["library_new_episode"])
            ep_fail["Extra"]["event_id"] = "ev-send-fail"
            ep_fail["Extra"]["notify"] = True
            ep_fail["Extra"]["episodes"] = [3]
            assert _post_hook_multipart(client, ep_fail, headers=auth).status_code == 200
            assert _wait_until(lambda: not fail_once["flag"] and not plugin._ingest_notify.has_pending())
            assert len(sent) == 1
        finally:
            plugin.stop_service()


def test_notification_types_declaration_template_vars_and_test_send_endpoints():
    """声明通知类型在插件停用时也可读取并兼容宿主模板变量；「发一条测试」支持接口与表单开关复位。"""
    plugin, _store, saved_cfgs = _make_runtime_plugin(lambda _h, _p: (404, {}))
    # 插件停用状态仍可静态返回声明类型，供通知模板页展示
    declared = plugin.get_notification_types()
    assert [t.type for t in declared] == [NOTICE_TYPE_INGEST, NOTICE_TYPE_INGEST_SUMMARY]
    for item in declared:
        assert item.sample is not None and isinstance(item.sample.content, NotificationContent)
        msg = Message(
            ctype=ContentType.PluginMessage,
            mtype=MessageType.MediaServer,
            title=item.sample.title,
            text=item.sample.text,
            image=item.sample.image,
            rich_content=item.sample.content,
            plugin_notice=PluginNoticeRef(plugin_id="Cirvel", instance_id="Cirvel", plugin_name="Cirvel", type=item.type),
        )
        vars_dict = plugin_notice_variables(msg)
        assert vars_dict["type"] == item.type and vars_dict["plugin_id"] == "Cirvel"

    sent: list[dict[str, Any]] = []
    plugin.post_message = lambda **kw: sent.append(kw)  # type: ignore[method-assign]
    plugin._ingest_notify._post_message_fn = plugin.post_message

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = {}
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        # 开启 send_test_notify 表单开关：自动复位为 False 并异步发一条测试通知
        plugin.init_plugin({"enabled": True, "ingest_notify_enabled": False, "send_test_notify": True})
        try:
            assert any(c.get("send_test_notify") is False for c in saved_cfgs)
            assert _wait_until(lambda: len(sent) == 1)
            assert sent[0]["title"] == "星际穿越 (2014)"

            # 接口 POST /notify/test 仅管理员可调，支持 movie / season / summary
            user_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=False))
            admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=True))
            assert user_client.post("/api/v1/plugin/Cirvel/notify/test", json={"sample": "season"}).status_code == 403
            r_ok = admin_client.post("/api/v1/plugin/Cirvel/notify/test", json={"sample": "season"})
            assert r_ok.status_code == 200 and r_ok.json()["success"] is True
            assert sent[-1]["title"] == "神探夏洛克 · 第 1 季"
            r_default = admin_client.post("/api/v1/plugin/Cirvel/notify/test")
            assert r_default.status_code == 200 and r_default.json()["success"] is True
            assert sent[-1]["title"] == "星际穿越 (2014)"
        finally:
            plugin.stop_service()

"""
Cirvel 3C 卡片通知与新契约（Extra.card）行为单测。

覆盖：Extra.card 存在即通知与写动态（无 card 不发不写、补订阅仍处理逐条但不接汇总）、
电影/一季（含折叠与无图）/大批汇总三类 NotifyCard -> NotificationContent 通用转换、
仅凭 card 构造「入库」动态（不解析 Metadata）、公网图安全过滤、
三种宿主渲染格式（rich_html/markdown/plain）、动态与通知共用一份 event_id 去重、
异步入队不阻塞 /hook、失败记日志不重试、get_notification_types（电影+汇总两份样本）、
以及「发一条测试」（无参接口与表单开关共用同一条 send_test 路径）。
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
    build_card_activity,
    card_to_notification,
    extract_card,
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

_MOVIE_CARD: dict[str, Any] = {
    "kind": "movie",
    "image_url": "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
    "title": "星际穿越 (2014)",
    "subtitle": "新增科幻电影 · 评分 8.5 · 2 小时 49 分",
    "rows": [
        {"label": "画质", "value": "4K · 杜比视界 · HEVC"},
        {"label": "音轨", "value": "国语 · 英语 Atmos"},
        {"label": "字幕", "value": "简体中文"},
        {"label": "文件", "value": "62.4 GB · 本地 + STRM"},
    ],
    "quotes": [
        {
            "lines": ["近未来的地球已不适合耕种。前宇航员库珀告别女儿，穿过土星旁的虫洞，为人类寻找新的家园。"],
            "expandable": True,
        }
    ],
    "footer": "客厅 Plex",
}

_SEASON_CARD: dict[str, Any] = {
    "kind": "season",
    "title": "神探夏洛克 · 特别篇",
    "subtitle": "新增第 1 至 4 集",
    "rows": [
        {"label": "画质", "value": "1080p · H.264"},
        {"label": "字幕", "value": "简体中文 · 英文"},
        {"label": "文件", "value": "12.6 GB · STRM"},
    ],
    "quotes": [
        {
            "lines": ["1. 粉色的研究", "2. 盲眼银行家", "3. 致命游戏", "4. 可恶的新娘"],
            "expandable": True,
        }
    ],
    "footer": "客厅 Plex",
}

_SUMMARY_CARD: dict[str, Any] = {
    "kind": "summary",
    "image_url": "https://image.tmdb.org/t/p/w1280/sum.jpg",
    "title": "新增 126 部影视",
    "rows": [],
    "quotes": [
        {"heading": "电影 84 部", "lines": ["星际穿越 · 千与千寻 · 盗梦空间 · 寄生虫 · 让子弹飞 等"], "expandable": False},
        {"heading": "电视剧 42 部 · 913 集", "lines": ["神探夏洛克 · 绝命毒师 · 琅琊榜 · 漫长的季节 · 黑镜 等"], "expandable": False},
    ],
    "footer": "客厅 Plex",
}


def _summary_payload(*, with_card: bool = True) -> dict[str, Any]:
    extra: dict[str, Any] = {
        "event_id": "44445555666677778888999900001111",
        "time": 1766700500,
        "kind": "summary",
        "movie_count": 84,
        "show_count": 42,
        "episode_count": 913,
    }
    if with_card:
        extra["card"] = copy.deepcopy(_SUMMARY_CARD)
    return {
        "event": "library.new",
        "Server": {"title": "客厅 Plex", "uuid": "a1b2c3d4e5f60708090a0b0c0d0e0f10"},
        "Metadata": {"type": "movie", "title": "SHOULD_NOT_BE_READ"},
        "Extra": extra,
    }


def test_card_to_notification_and_activity_only_use_extra_card():
    """电影、一季（含特别篇与折叠）、汇总仅由 Extra.card 转换，不读取 Metadata，三格式渲染完整。"""
    # 1. 电影卡片
    mv = card_to_notification(_MOVIE_CARD, notice_type=NOTICE_TYPE_INGEST)
    assert mv is not None
    assert mv.title == "星际穿越 (2014)"
    assert mv.image == "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg"
    assert mv.content.links == []
    assert mv.content.footer == "客厅 Plex"
    assert [(f.label, f.value, f.full_width) for f in mv.content.fields] == [
        ("入库", "新增科幻电影 · 评分 8.5 · 2 小时 49 分", True),
        ("画质", "4K · 杜比视界 · HEVC", True),
        ("音轨", "国语 · 英语 Atmos", True),
        ("字幕", "简体中文", True),
        ("文件", "62.4 GB · 本地 + STRM", True),
    ]
    assert len(mv.content.blocks) == 1 and mv.content.blocks[0].collapsed is True

    html_out = mv.content.render(NotificationTextFormat.RICH_HTML)
    md_out = mv.content.render(NotificationTextFormat.MARKDOWN)
    plain_out = mv.content.plain_text()
    assert "<h3>星际穿越 (2014)</h3>" in html_out and "<blockquote expandable>" in html_out and "<footer>客厅 Plex</footer>" in html_out
    assert "**画质**：4K · 杜比视界 · HEVC" in md_out
    assert "入库：新增科幻电影 · 评分 8.5 · 2 小时 49 分" in plain_out and "客厅 Plex" in plain_out

    # 带凭据的不安全图被过滤，无图不带图
    unsafe = {**_MOVIE_CARD, "image_url": "https://user:pass@example.com/a.jpg"}
    assert card_to_notification(unsafe, notice_type=NOTICE_TYPE_INGEST).image is None
    assert card_to_notification(_SEASON_CARD, notice_type=NOTICE_TYPE_INGEST).image is None

    # 2. 合并一季（折叠透传、页脚缺省走 fallback_footer）
    season_no_footer = {k: v for k, v in _SEASON_CARD.items() if k != "footer"}
    sn = card_to_notification(season_no_footer, notice_type=NOTICE_TYPE_INGEST, fallback_footer="卧室 Plex")
    assert sn is not None and sn.title == "神探夏洛克 · 特别篇" and sn.content.footer == "卧室 Plex"
    assert sn.content.blocks[0].collapsed is True and "4. 可恶的新娘" in sn.content.blocks[0].text

    # 3. 汇总卡片（含空 lines 仅 heading 不触发 HTML 分节）
    sm = card_to_notification(_SUMMARY_CARD, notice_type=NOTICE_TYPE_INGEST_SUMMARY)
    assert sm is not None and sm.title == "新增 126 部影视" and sm.content.fields == []
    assert [(b.title, b.text) for b in sm.content.blocks] == [
        ("电影 84 部", "星际穿越 · 千与千寻 · 盗梦空间 · 寄生虫 · 让子弹飞 等"),
        ("电视剧 42 部 · 913 集", "神探夏洛克 · 绝命毒师 · 琅琊榜 · 漫长的季节 · 黑镜 等"),
    ]
    heading_only = card_to_notification(
        {"kind": "summary", "title": "新增 5 部电影", "rows": [], "quotes": [{"heading": "电影 5 部", "lines": [], "expandable": False}]},
        notice_type=NOTICE_TYPE_INGEST_SUMMARY,
    )
    assert heading_only.content.blocks[0].title is None and heading_only.content.blocks[0].text == "电影 5 部"

    # 4. 动态只看 card（标题、副行、画质行），完全不读 Metadata
    mv_act = build_card_activity(_MOVIE_CARD, event_id="e1", completed_at=1000.0)
    assert mv_act.title == "星际穿越 (2014)" and mv_act.media_type == "movie"
    assert mv_act.summary == "新增科幻电影 · 评分 8.5 · 2 小时 49 分（4K · 杜比视界 · HEVC）"
    sum_act = build_card_activity(_SUMMARY_CARD, event_id="e2", completed_at=1001.0)
    assert sum_act.title == "新增 126 部影视" and sum_act.summary == "电影 84 部，电视剧 42 部 · 913 集"
    assert extract_card({"Extra": {"event_id": "x"}}) is None


def test_subscribe_activity_season_zero_displays_as_special():
    """订阅补集动态里第 0 季写「特别篇」，不出现「第 0 季」。"""
    samples = json.loads(_LIBRARY_NEW_SAMPLES_PATH.read_text(encoding="utf-8"))
    sp_payload = copy.deepcopy(samples["library_new_episode"])
    sp_payload["Extra"]["season"] = 0
    sp_payload["Extra"]["episodes"] = [1]
    repo = _InMemorySubscribeRepo(
        [_sub(77, name="神探夏洛克", year="2010", season=0, total_episode=2, note=[], media_source=MediaSource.TMDB, media_id="19885")]
    )
    client, _ = make_test_client(lambda *_: (200, {}))
    sb = SubscribeBackfillManager(client=client, subscribe_chain_factory=lambda: _make_real_subscribe_chain(repo))
    assert sb.enqueue_library_new(sp_payload) is True
    sb.process_pending(servers=[], endpoints_by_name={})
    sb_acts = sb.get_status().recent_activities
    assert len(sb_acts) == 1 and sb_acts[0].title == "神探夏洛克 特别篇" and "第 0 季" not in sb_acts[0].title


def test_hook_extra_card_gating_shared_dedup_nonblocking_and_no_retry():
    """
    通过真实 /hook 验证 Extra.card 契约：
    - 默认关闭且 /status.features.ingest_notify=False，开启后为 True；
    - 不带 card：不发通知也不写「入库」动态，但补订阅仍处理逐条事件；
    - 带 card（含汇总）：写 1 条动态并发 1 条通知，汇总不进补订阅；
    - 重发同一 event_id 共用最近动态去重，通知和动态都不重复；
    - 入队立刻回 200 不阻塞；发送失败仅记日志不重试。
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

        # 1. 默认关闭：/status 报 ingest_notify=False；带 card 写动态但不发通知。
        plugin.init_plugin({"enabled": True})
        try:
            assert _wait_until(lambda: plugin._initial_sync_done)
            client = _mount_plugin(plugin)
            auth = {header_name: plugin.get_status().connection.plugin_key}
            r_st = client.post(_FIXTURE["status"]["path"], json={"server_uuid": known_uuid}, headers=auth)
            assert r_st.status_code == 200 and r_st.json()["features"]["ingest_notify"] is False

            mv_ev = copy.deepcopy(samples["library_new_movie"])
            mv_ev["Extra"]["card"] = copy.deepcopy(_MOVIE_CARD)
            assert _post_hook_multipart(client, mv_ev, headers=auth).status_code == 200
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

            # 2a. 不带 card（即使旧字段 notify=True 也不认）：不发通知不写动态，但补订阅照常补第 1 集。
            ep_no_card = copy.deepcopy(samples["library_new_episode"])
            ep_no_card["Extra"]["event_id"] = "ev-no-card"
            ep_no_card["Extra"]["notify"] = True
            ep_no_card["Extra"]["episodes"] = [1]
            assert _post_hook_multipart(client, ep_no_card, headers=auth).status_code == 200
            assert _wait_until(lambda: repo.get(81).note == [1])
            assert sent == []
            assert len([a for a in plugin.get_status().linked_cleanup.recent_activities if a.kind == "library_new"]) == 1

            # 2b. 带汇总 card：先卡住发送确认 /hook 立即返回；重发同一 event_id 共用动态去重只发 1 次；不进补订阅。
            block_send.clear()
            sum_ev = _summary_payload(with_card=True)
            assert _post_hook_multipart(client, sum_ev, headers=auth).status_code == 200
            assert _post_hook_multipart(client, sum_ev, headers=auth).status_code == 200
            block_send.set()
            assert _wait_until(lambda: len(sent) == 1)
            assert sent[0]["mtype"] == MessageType.MediaServer
            assert sent[0]["notice_type"] == NOTICE_TYPE_INGEST_SUMMARY
            assert sent[0]["title"] == "新增 126 部影视"
            assert sent[0]["image"] == "https://image.tmdb.org/t/p/w1280/sum.jpg"
            assert isinstance(sent[0]["rich_content"], NotificationContent)
            assert "rich_message" not in sent[0] and "buttons" not in sent[0] and "link" not in sent[0]
            assert repo.get(81).note == [1]
            ingest_acts = [a for a in plugin.get_status().linked_cleanup.recent_activities if a.kind == "library_new"]
            assert len([a for a in ingest_acts if a.title == "新增 126 部影视"]) == 1

            # 2c. 发送失败仅记日志不重试
            fail_once["flag"] = True
            ep_fail = copy.deepcopy(samples["library_new_episode"])
            ep_fail["Extra"]["event_id"] = "ev-send-fail"
            ep_fail["Extra"]["card"] = copy.deepcopy(_SEASON_CARD)
            assert _post_hook_multipart(client, ep_fail, headers=auth).status_code == 200
            assert _wait_until(lambda: not fail_once["flag"] and not plugin._ingest_notify.has_pending())
            assert len(sent) == 1
        finally:
            plugin.stop_service()


def test_notification_types_declaration_and_single_test_send_path():
    """声明两类通知（电影+汇总卡片样本）；接口与表单开关共用唯一 send_test 路径且接口不带样例参数。"""
    plugin, _store, saved_cfgs = _make_runtime_plugin(lambda _h, _p: (404, {}))
    assert not hasattr(plugin._ingest_notify, "enqueue_test")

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
        plugin.init_plugin({"enabled": True, "ingest_notify_enabled": False, "send_test_notify": True})
        try:
            assert any(c.get("send_test_notify") is False for c in saved_cfgs)
            assert len(sent) == 1 and sent[0]["title"] == "星际穿越 (2014)"

            user_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=False))
            admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=True))
            assert user_client.post("/api/v1/plugin/Cirvel/notify/test").status_code == 403
            r_ok = admin_client.post("/api/v1/plugin/Cirvel/notify/test")
            assert r_ok.status_code == 200 and r_ok.json()["success"] is True
            assert len(sent) == 2 and sent[-1]["title"] == "星际穿越 (2014)"
        finally:
            plugin.stop_service()

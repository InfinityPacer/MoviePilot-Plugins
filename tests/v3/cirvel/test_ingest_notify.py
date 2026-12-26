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
    NOTICE_TYPE_ALERT,
    NOTICE_TYPE_INGEST,
    NOTICE_TYPE_INGEST_SUMMARY,
    NOTICE_TYPE_PLAY,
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
_SHARED_LIBRARY_NEW_V1_PATH = Path(__file__).parent / "fixtures" / "moviepilot-library-new-v1.json"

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

    # 4. 动态只看 card（标题剥离年份、横图进 backdrop 不放 poster、汇总写真实部数且无单片图）
    mv_act = build_card_activity(_MOVIE_CARD, event_id="e1", completed_at=1000.0)
    assert mv_act.title == "星际穿越" and mv_act.year == 2014 and mv_act.media_type == "movie"
    assert mv_act.backdrop == "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg" and mv_act.poster is None
    assert mv_act.summary == "新增科幻电影 · 评分 8.5 · 2 小时 49 分（4K · 杜比视界 · HEVC）"
    sum_act = build_card_activity(_SUMMARY_CARD, event_id="e2", completed_at=1001.0, extra={"movie_count": 84, "show_count": 42})
    assert sum_act.title == "新增 126 部影视" and sum_act.item_count == 126 and sum_act.backdrop is None and sum_act.poster is None
    assert sum_act.summary == "电影 84 部，电视剧 42 部 · 913 集"
    assert extract_card({"Extra": {"event_id": "x"}}) is None


def test_subscribe_activity_season_zero_displays_as_special():
    """订阅补集动态统一「剧名 · 特别篇」格式，带上订阅已有海报与年份，不出现「第 0 季」。"""
    samples = json.loads(_LIBRARY_NEW_SAMPLES_PATH.read_text(encoding="utf-8"))
    sp_payload = copy.deepcopy(samples["library_new_episode"])
    sp_payload["Extra"]["season"] = 0
    sp_payload["Extra"]["episodes"] = [1]
    from dataclasses import replace as dc_replace

    sub_obj = dc_replace(
        _sub(77, name="神探夏洛克", year="2010", season=0, total_episode=2, note=[], media_source=MediaSource.TMDB, media_id="19885"),
        poster="https://image.tmdb.org/t/p/w500/sherlock.jpg",
    )
    repo = _InMemorySubscribeRepo([sub_obj])
    client, _ = make_test_client(lambda *_: (200, {}))
    sb = SubscribeBackfillManager(client=client, subscribe_chain_factory=lambda: _make_real_subscribe_chain(repo))
    assert sb.enqueue_library_new(sp_payload) is True
    sb.process_pending(servers=[], endpoints_by_name={})
    sb_acts = sb.get_status().recent_activities
    assert len(sb_acts) == 1
    assert sb_acts[0].title == "神探夏洛克 · 特别篇" and "第 0 季" not in sb_acts[0].title
    assert sb_acts[0].year == 2010 and sb_acts[0].poster == "https://image.tmdb.org/t/p/w500/sherlock.jpg"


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
    assert [t.type for t in declared] == [NOTICE_TYPE_INGEST, NOTICE_TYPE_INGEST_SUMMARY, NOTICE_TYPE_PLAY, NOTICE_TYPE_ALERT]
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
            # 配置开关 send_test_notify 已移除，不触发发送；仅通过管理员接口 /notify/test 发送
            assert sent == []

            user_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=False))
            admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=True))
            assert user_client.post("/api/v1/plugin/Cirvel/notify/test").status_code == 403
            r_ok = admin_client.post("/api/v1/plugin/Cirvel/notify/test")
            assert r_ok.status_code == 200 and r_ok.json()["success"] is True
            assert len(sent) == 1 and sent[-1]["title"] == "星际穿越 (2014)"
        finally:
            plugin.stop_service()


def test_play_alert_notifications_and_shared_library_new_v1_fixture_contract():
    """
    覆盖：
    1) 播放与故障通知开关（默认关回 200 ignored；开后按 Extra.card 走既有路径发通知；播放不写动态、故障写动态；status.features 上报）；
    2) Cirvel 共用样本 moviepilot-library-new-v1.json（movie/season/summary）完整契约、backdrop/poster 分离、汇总 item_count 与 stats 去重累加。
    """
    shared = json.loads(_SHARED_LIBRARY_NEW_V1_PATH.read_text(encoding="utf-8"))
    assert shared["schema"] == 1 and set(shared["samples"].keys()) == {"movie", "season", "summary"}
    known_uuid = shared["samples"]["movie"]["Server"]["uuid"]
    header_name = _FIXTURE["header"]

    from dataclasses import replace as dc_replace
    sub = dc_replace(
        _sub(91, name="神探夏洛克", year="2010", season=1, total_episode=5, note=[], media_source=MediaSource.TMDB, media_id="19885"),
        poster="https://image.tmdb.org/t/p/w500/sherlock-poster.jpg",
    )
    repo = _InMemorySubscribeRepo([sub])

    def plex_handler(_h: str, path: str) -> tuple[int, Any]:
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": []}}
        return 404, {}

    clock_box = [1_790_000_000.0]
    plugin, store, _ = _make_runtime_plugin(
        plex_handler,
        subscribe_chain_factory=lambda: _make_real_subscribe_chain(repo),
        clock=lambda: clock_box[0],
    )
    sent: list[dict[str, Any]] = []
    plugin.post_message = lambda **kw: sent.append(kw)  # type: ignore[method-assign]
    plugin._ingest_notify._post_message_fn = plugin.post_message

    play_ev = {
        "event": "media.play",
        "Server": {"title": "客厅 Plex", "uuid": known_uuid},
        "Extra": {
            "event_id": "play-ev-1",
            "time": int(clock_box[0]),
            "card": {
                "kind": "play",
                "title": "星际穿越 (2014)",
                "subtitle": "小明开始播放",
                "rows": [{"label": "方式", "value": "直接播放 · 4K"}],
                "quotes": [],
                "footer": "客厅 Plex",
            },
        },
    }
    stop_ev = {
        "event": "media.stop",
        "Server": {"title": "客厅 Plex", "uuid": known_uuid},
        "Extra": {
            "event_id": "stop-ev-1",
            "time": int(clock_box[0] + 60),
            "card": {
                "kind": "play",
                "title": "星际穿越 (2014)",
                "subtitle": "小明停止播放",
                "rows": [],
                "quotes": [],
                "footer": "客厅 Plex",
            },
        },
    }
    alert_ev = {
        "event": "server.alert",
        "Server": {"title": "客厅 Plex", "uuid": known_uuid},
        "Extra": {
            "event_id": "alert-ev-1",
            "time": int(clock_box[0] + 120),
            "card": {
                "kind": "alert",
                "title": "网盘触发限流",
                "subtitle": "已暂停播放，预计 18:30 恢复",
                "rows": [{"label": "范围", "value": "影响 STRM 播放"}],
                "quotes": [],
                "footer": "客厅 Plex",
            },
        },
    }

    ms_confs = {"客厅 Plex": MediaServerConf(name="客厅 Plex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "t"})}
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_confs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []

        # 1. 默认关：status.features 与 GET /status 均为 False，推送全部回 200 ignored 且不发不写动态
        plugin.init_plugin({"enabled": True})
        try:
            assert _wait_until(lambda: plugin._initial_sync_done)
            client = _mount_plugin(plugin)
            auth = {header_name: plugin.get_status().connection.plugin_key}
            st_post = client.post(_FIXTURE["status"]["path"], json={"server_uuid": known_uuid}, headers=auth).json()
            assert st_post["features"]["play_notify"] is False and st_post["features"]["alert_notify"] is False
            st_get = plugin.get_status()
            assert st_get.ingest_notify.play_enabled is False and st_get.ingest_notify.alert_enabled is False
            assert st_get.stats.since == clock_box[0]

            r_p = _post_hook_multipart(client, play_ev, headers=auth)
            r_s = _post_hook_multipart(client, stop_ev, headers=auth)
            r_a = _post_hook_multipart(client, alert_ev, headers=auth)
            assert r_p.status_code == 200 and r_p.json() == {"status": "ignored", "reason": "play_notify_disabled"}
            assert r_s.status_code == 200 and r_s.json() == {"status": "ignored", "reason": "play_notify_disabled"}
            assert r_a.status_code == 200 and r_a.json() == {"status": "ignored", "reason": "alert_notify_disabled"}
            assert sent == [] and plugin.get_status().linked_cleanup.recent_activities == []
        finally:
            plugin.stop_service()

        # 2. 开启三项通知：验证播放/故障路由、最近动态规则与共享样本 moviepilot-library-new-v1.json 契约
        plugin.init_plugin({
            "enabled": True,
            "ingest_notify_enabled": True,
            "play_notify_enabled": True,
            "alert_notify_enabled": True,
            "subscribe_backfill_enabled": True,
        })
        try:
            assert _wait_until(lambda: plugin._initial_sync_done)
            client = _mount_plugin(plugin)
            auth = {header_name: plugin.get_status().connection.plugin_key}
            st_post = client.post(_FIXTURE["status"]["path"], json={"server_uuid": known_uuid}, headers=auth).json()
            assert st_post["features"]["play_notify"] is True and st_post["features"]["alert_notify"] is True
            assert plugin.get_status().ingest_notify.play_enabled is True and plugin.get_status().ingest_notify.alert_enabled is True

            # 播放开始与停止（含重复 event_id 去重与无 card 忽略）：发通知、绝不写最近动态
            assert _post_hook_multipart(client, play_ev, headers=auth).status_code == 200
            assert _post_hook_multipart(client, play_ev, headers=auth).status_code == 200
            assert _post_hook_multipart(client, stop_ev, headers=auth).status_code == 200
            play_no_card = {"event": "media.play", "Server": {"title": "客厅 Plex", "uuid": known_uuid}, "Extra": {"event_id": "play-nocard"}}
            r_nc = _post_hook_multipart(client, play_no_card, headers=auth)
            assert r_nc.status_code == 200 and r_nc.json() == {"status": "ignored", "reason": "no_card"}

            # 故障（含重复 event_id 去重）：发通知并写 kind=server_alert 动态
            assert _post_hook_multipart(client, alert_ev, headers=auth).status_code == 200
            assert _post_hook_multipart(client, alert_ev, headers=auth).status_code == 200

            assert _wait_until(lambda: len(sent) == 3)
            assert [s["notice_type"] for s in sent] == [NOTICE_TYPE_PLAY, NOTICE_TYPE_PLAY, NOTICE_TYPE_ALERT]
            acts_now = plugin.get_status().linked_cleanup.recent_activities
            assert len(acts_now) == 1 and acts_now[0].kind == "server_alert" and acts_now[0].title == "网盘触发限流"

            # 共享样本 movie + season + summary 全部经 /hook
            for sample_key in ("movie", "season", "summary"):
                resp = _post_hook_multipart(client, shared["samples"][sample_key], headers=auth)
                assert resp.status_code == 200 and resp.json()["status"] == "accepted"

            assert _wait_until(lambda: len(sent) == 6 and repo.get(91).note == [1, 2, 3])
            assert [s["notice_type"] for s in sent[3:]] == [NOTICE_TYPE_INGEST, NOTICE_TYPE_INGEST, NOTICE_TYPE_INGEST_SUMMARY]

            st_final = plugin.get_status()
            ingest_by_title = {a.title: a for a in st_final.linked_cleanup.recent_activities if a.kind == "library_new"}
            assert ingest_by_title["星际穿越"].year == 2014
            assert ingest_by_title["星际穿越"].backdrop == "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg"
            assert ingest_by_title["星际穿越"].poster is None
            assert ingest_by_title["神探夏洛克 · 第 1 季"].year == 2010
            assert ingest_by_title["神探夏洛克 · 第 1 季"].backdrop == "https://image.tmdb.org/t/p/w1280/8rvLEmdI4gLrMO1rLqbNdnNcPFE.jpg"
            assert ingest_by_title["神探夏洛克 · 第 1 季"].poster is None
            assert ingest_by_title["新增 3 部影视"].item_count == 3
            assert ingest_by_title["新增 3 部影视"].backdrop is None and ingest_by_title["新增 3 部影视"].poster is None

            # 补订阅动态：统一中点与竖版海报
            sb_acts = st_final.subscribe_backfill.recent_activities
            assert len(sb_acts) == 1 and sb_acts[0].title == "神探夏洛克 · 第 1 季" and sb_acts[0].poster == "https://image.tmdb.org/t/p/w500/sherlock-poster.jpg"

            # stats：仅单条入库按「类型/片名/年份/季」去重计数（movie + season = 2），汇总不再重复加数；同片再推不增
            assert st_final.stats.week_added_titles == 2
            dup_movie_new_eid = copy.deepcopy(shared["samples"]["movie"])
            dup_movie_new_eid["Extra"]["event_id"] = "dup-movie-other-id"
            assert _post_hook_multipart(client, dup_movie_new_eid, headers=auth).status_code == 200
            assert plugin.get_status().stats.week_added_titles == 2
            assert all("added_extra" not in d for d in store["cleanup_state_log"]["stats"]["daily"].values())
            assert st_final.stats.week_cleaned_count == 0 and st_final.stats.total_cleaned_count == 0
            assert st_final.stats.since == clock_box[0]
        finally:
            plugin.stop_service()


def test_stats_upgrade_no_backfill_daily_dedup_7d_window_and_30d_retention():
    """status.stats：升级不回填旧动态、since 稳定、一季算一部且跨天同片去重、合并清理不重复计数、7 天滚动与 30 天裁剪。"""
    from app.plugins.cirvel.cleanup_executor import CleanupExecutor
    from app.plugins.cirvel.downloader_bridge import DownloaderBridge
    from app.plugins.cirvel.schemas import CleanupFileRecord, RecentCleanupActivity

    clock_box = [1_790_000_000.0]
    saved_logs: list[dict[str, Any]] = []
    ex = CleanupExecutor(
        downloader_bridge=DownloaderBridge(),
        save_state_log=saved_logs.append,
        clock=lambda: clock_box[0],
    )

    # 1. 模拟升级前已有 1 条旧清理动态但无 stats -> 不回填，load_persisted 自动写入当前时间作为 since
    legacy_log = {
        "attention_items": [],
        "recent_activities": [
            RecentCleanupActivity(
                activity_id="req:old:1", kind="plex_delete", title="OldMovie", summary="旧记录",
                deleted_files=[CleanupFileRecord(name="a.mkv", path="/a.mkv", size=9999, freed_size=9999)],
                freed_bytes=9999, completed_at=clock_box[0] - 3600.0,
            ).model_dump(mode="json")
        ],
    }
    ex.load_persisted(raw_state_log=legacy_log)
    s0 = ex.get_stats()
    assert s0.total_freed_bytes == 0 and s0.total_cleaned_count == 0 and s0.week_added_titles == 0 and s0.since == clock_box[0]
    assert saved_logs and saved_logs[-1]["stats"]["since"] == clock_box[0]

    # 2. Day 0：入库电影 A、剧集 S1，清理一次分两集同 req 合并（释放 1000 + 2000 = 3000），另加一条未命中不计清理次数
    ex.record_added_titles(["movie:interstellar:2014", "show:sherlock:2010:1"])
    ex.add_recent(RecentCleanupActivity(
        activity_id="req:srv:r1", kind="plex_delete", title="ShowA", summary="删1",
        deleted_files=[CleanupFileRecord(name="e1.mkv", path="/e1.mkv", size=1000, freed_size=1000)],
        freed_bytes=1000, completed_at=clock_box[0],
    ))
    ex.add_recent(RecentCleanupActivity(
        activity_id="req:srv:r1", kind="plex_delete", title="ShowA", summary="删2",
        deleted_files=[CleanupFileRecord(name="e2.mkv", path="/e2.mkv", size=2000, freed_size=2000)],
        freed_bytes=2000, completed_at=clock_box[0] + 1.0,
    ))
    ex.add_recent(RecentCleanupActivity(
        activity_id="done:noop", kind="plex_delete", title="NoMatch", summary="没有找到对应的整理记录，未改动源文件和种子",
        kept_notes=["没有找到对应的整理记录，未改动源文件和种子"], completed_at=clock_box[0] + 2.0,
    ))
    s1 = ex.get_stats()
    assert s1.week_added_titles == 2 and s1.week_freed_bytes == 3000 and s1.week_cleaned_count == 1
    assert s1.total_freed_bytes == 3000 and s1.total_cleaned_count == 1

    # 3. Day 2：同一部电影重复推送 + 同一季新集不增加部数；第 2 季才 +1
    clock_box[0] += 2 * 86400.0
    ex.record_added_titles(["movie:interstellar:2014", "show:sherlock:2010:1"])
    assert ex.get_stats().week_added_titles == 2
    ex.record_added_titles(["show:sherlock:2010:2"])
    assert ex.get_stats().week_added_titles == 3

    # 4. Day 10（超过 7 天）：近 7 天归零，累计值不变
    clock_box[0] += 8 * 86400.0
    s_old = ex.get_stats()
    assert s_old.week_added_titles == 0 and s_old.week_freed_bytes == 0 and s_old.week_cleaned_count == 0
    assert s_old.total_freed_bytes == 3000 and s_old.total_cleaned_count == 1

    # 5. Day 45（超过 30 天）：新写一条后按天字典裁剪到 30 天内，重启读回保留 since 与累计值；数据损坏则从头统计
    clock_box[0] += 35 * 86400.0
    ex.record_added_titles(["movie:dune:2021"])
    persisted = saved_logs[-1]
    assert len(persisted["stats"]["daily"]) == 1

    ex2 = CleanupExecutor(downloader_bridge=DownloaderBridge(), clock=lambda: clock_box[0])
    ex2.load_persisted(raw_state_log=persisted)
    s_reloaded = ex2.get_stats()
    assert s_reloaded.since == 1_790_000_000.0
    assert s_reloaded.total_freed_bytes == 3000 and s_reloaded.total_cleaned_count == 1 and s_reloaded.week_added_titles == 1

    ex3 = CleanupExecutor(downloader_bridge=DownloaderBridge(), clock=lambda: clock_box[0])
    ex3.load_persisted(raw_state_log={"stats": {"since": "bad"}})
    assert ex3.get_stats().total_freed_bytes == 0 and ex3.get_stats().since == clock_box[0]

"""订阅助手结构化通知与通知类型声明测试。"""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.plugins.subscribeassistantenhanced import SubscribeAssistantEnhanced
from app.plugins.subscribeassistantenhanced.best_version.converter import BestVersionConverter
from app.plugins.subscribeassistantenhanced.best_version.orchestrator import BestVersionOrchestrator
from app.plugins.subscribeassistantenhanced.cleanup.subscription import SubscriptionCleanup
from app.plugins.subscribeassistantenhanced.download.cleanup import TorrentCleanup
from app.plugins.subscribeassistantenhanced.engine.types import PauseRecord
from app.plugins.subscribeassistantenhanced.events import EventProxy
from app.plugins.subscribeassistantenhanced.pause.manager import PauseManager
from app.plugins.subscribeassistantenhanced.pending.judge import PendingJudge
from app.plugins.subscribeassistantenhanced.postcheck.verifier import CompletionVerifier
from app.plugins.subscribeassistantenhanced.recognition import RecognitionGuard, RecognitionSettings
from app.plugins.subscribeassistantenhanced.shared import notification as notif
from app.plugins.subscribeassistantenhanced.shared.config import PluginConfig
from app.schemas.types import MediaSource, MediaType
from app.sdk.notification import (
    ContentType,
    NotificationContent,
    PluginNotificationSample,
    PluginNotificationType,
)

_EMOJI_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0000FE0F\U0001F1E6-\U0001F1FF]"
)


def _sub(**kwargs):
    defaults = {
        "id": 10,
        "name": "测试剧",
        "year": "2026",
        "media_source": "themoviedb",
        "media_id": "100",
        "season": 1,
        "episode_group": None,
        "type": "电视剧",
        "state": "R",
        "best_version": 0,
        "best_version_full": 0,
        "total_episode": 12,
        "start_episode": 1,
        "lack_episode": 2,
        "manual_total_episode": False,
        "note": [],
        "episode_priority": {},
        "current_priority": 0,
        "username": "tester",
        "filter": None,
        "filter_groups": [],
        "save_path": None,
        "sites": None,
        "backdrop": "",
        "poster": "",
        "date": None,
        "last_update": None,
        "to_dict": lambda: {"id": 10, "name": "测试剧"},
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _mediainfo(**kwargs):
    defaults = {
        "tmdb_id": 100,
        "media_source": "themoviedb",
        "media_id": "100",
        "episode_group": None,
        "title": "测试剧",
        "year": "2026",
        "title_year": "测试剧 (2026)",
        "vote_average": 8.4,
        "overview": "测试简介",
        "type": MediaType.TV,
        "get_poster_image": lambda: "https://example.com/poster.jpg",
        "get_backdrop_image": lambda: "https://example.com/backdrop.jpg",
        "get_message_image": lambda: "https://example.com/poster.jpg",
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _assert_exact_json_primitives(value):
    """递归断言模板变量仅包含精确 JSON 基础类型（拒绝枚举与 str/int 子类）。"""
    vtype = type(value)
    if value is None or vtype in (bool, int, str, float):
        return
    if vtype is list:
        for item in value:
            _assert_exact_json_primitives(item)
        return
    if vtype is dict:
        for k, v in value.items():
            assert type(k) is str
            _assert_exact_json_primitives(v)
        return
    raise AssertionError(f"不允许的模板变量类型：{vtype!r}")


def test_structured_notification_fields_and_plain_text_fallback():
    """结构化通知按顺序输出非空短字段、整行字段和外部链接，且 text 由 plain_text 生成。"""
    plugin = SubscribeAssistantEnhanced()
    plugin.init_plugin({"notify": True})
    plugin.post_message = MagicMock()

    sub = _sub(id=42, season=0, username="alice", type="电视剧", total_episode=12)
    media = _mediainfo(
        vote_average=8.6,
        type=MediaType.TV,
        networks=[{"name": "iQiyi"}, {"name": "Tencent Video"}],
        douban_id="3541415",
    )

    plugin._notify_subscribe(
        "测试剧 (2026) S0 播出满足订阅暂停，已标记暂停",
        image="https://example.com/poster.jpg",
        link="#/subscribe/tv?tab=mysub",
        reason="第一行\n第二行",
        action="已标记暂停",
        follow_up="等待开播",
        notice_type=notif.NOTICE_PAUSE,
        subscribe=sub,
        mediainfo=media,
        template_vars={"reason_code": "pre_air"},
    )

    plugin.post_message.assert_called_once()
    kwargs = plugin.post_message.call_args.kwargs
    content = kwargs["rich_content"]
    assert content.title == "测试剧 (2026) S0 播出满足订阅暂停，已标记暂停"
    assert [(f.label, f.value, f.full_width) for f in content.fields] == [
        ("类型", "电视剧", False),
        ("季号", "S0", False),
        ("集数", "共 12 集", False),
        ("评分", "8.6", False),
        ("平台", "爱奇艺 · 腾讯视频", False),
        ("用户", "alice", False),
        ("原因", "第一行；第二行", True),
        ("处理", "已标记暂停", True),
        ("后续", "等待开播", True),
    ]
    assert [(item.label, item.url) for item in content.links] == [
        ("TMDB:100", "https://www.themoviedb.org/tv/100"),
        ("豆瓣:3541415", "https://movie.douban.com/subject/3541415"),
    ]
    assert content.blocks == []
    assert content.footer is None
    assert kwargs["text"] == content.plain_text()
    assert kwargs["notice_type"] == "pause"
    assert kwargs["mediainfo"] is media
    assert kwargs["meta"] is not None
    assert kwargs["meta"].begin_season == 0
    assert kwargs["image"] == "https://example.com/poster.jpg"
    assert "disable_web_page_preview" not in kwargs
    assert kwargs["template_vars"] == {
        "subscribe_id": 42,
        "subscribe_name": "测试剧",
        "username": "alice",
        "media_type": "电视剧",
        "season": 0,
        "reason_code": "pre_air",
    }
    _assert_exact_json_primitives(kwargs["template_vars"])


def test_structured_notification_omits_empty_fields_and_sets_footer_without_image():
    """电影无季号、无集数、无评分无用户时不输出空字段；无图时来源写入 footer 并关闭网页预览。"""
    plugin = SubscribeAssistantEnhanced()
    plugin.init_plugin({"notify": True})
    plugin.post_message = MagicMock()

    movie_sub = _sub(id=7, name="测试电影", type="电影", season=None, username="")
    plugin._notify_subscribe(
        "测试电影 已达顶档，跳过洗版订阅",
        notice_type=notif.NOTICE_BEST_VERSION,
        subscribe=movie_sub,
    )

    kwargs = plugin.post_message.call_args.kwargs
    content = kwargs["rich_content"]
    assert [(f.label, f.value) for f in content.fields] == [("类型", "电影")]
    assert [(item.label, item.url) for item in content.links] == [
        ("TMDB:100", "https://www.themoviedb.org/movie/100"),
    ]
    assert content.blocks == []
    assert content.footer == f"来源：{plugin.plugin_name}"
    assert kwargs["text"] == content.plain_text()
    assert kwargs["text"].endswith(f"来源：{plugin.plugin_name}")
    assert kwargs["disable_web_page_preview"] is True
    assert "season" not in kwargs["template_vars"]


def test_diagnostic_notification_uses_collapsed_block_and_truncates_long_text():
    """diagnostic=True 时明细放折叠段落并限制长度，避免消息过长。"""
    plugin = SubscribeAssistantEnhanced()
    plugin.init_plugin({"notify": True})
    plugin.post_message = MagicMock()

    long_detail = "行内容-" * 900
    plugin._notify_subscribe(
        "测试剧 S1 超时无进度，已删除",
        text=long_detail,
        follow_up="将在 3.00 分钟后触发搜索补全",
        diagnostic=True,
        image="https://example.com/poster.jpg",
        notice_type=notif.NOTICE_DOWNLOAD,
        subscribe=_sub(),
    )

    kwargs = plugin.post_message.call_args.kwargs
    content = kwargs["rich_content"]
    assert len(content.blocks) == 1
    block = content.blocks[0]
    assert block.title == "诊断明细"
    assert block.collapsed is True
    assert len(block.text) <= notif.MAX_DIAGNOSTIC_TEXT_LENGTH
    assert block.text.endswith("…（明细已截断）")
    assert kwargs["text"] == content.plain_text()


def test_template_vars_sanitization_and_omission_without_notice_type():
    """模板变量过滤保留名、下划线名、子类、非有限浮点与业务对象，无 notice_type 时不传。"""

    class _SubStr(str):
        pass

    cleaned = notif.sanitize_template_vars({
        "ok_str": "hello",
        "ok_int": 3,
        "ok_bool": False,
        "ok_float": 1.5,
        "ok_list": [1, "a", True],
        "ok_dict": {"nested": "v"},
        "notice": "reserved",
        "meta": "reserved",
        "mediainfo": "reserved",
        "instance_name": "reserved",
        "_private": "skip",
        "bad-name": "skip",
        "none_val": None,
        "subclass_str": _SubStr("bad"),
        "enum_val": MediaType.TV,
        "nan_val": float("nan"),
        "inf_val": float("inf"),
        "obj_val": object(),
        "bad_list": [object()],
        "bad_dict_key": {_SubStr("k"): "v"},
        "bad_dict_val": {"k": object()},
        "too_deep": [[[[[["deep"]]]]]],
    })
    assert cleaned == {
        "ok_str": "hello",
        "ok_int": 3,
        "ok_bool": False,
        "ok_float": 1.5,
        "ok_list": [1, "a", True],
        "ok_dict": {"nested": "v"},
    }
    _assert_exact_json_primitives(cleaned)

    plugin = SubscribeAssistantEnhanced()
    plugin.init_plugin({"notify": True})
    plugin.post_message = MagicMock()
    plugin._notify_subscribe("无类型测试", subscribe=_sub(), template_vars={"extra": 1})
    kwargs = plugin.post_message.call_args.kwargs
    assert "notice_type" not in kwargs
    assert "template_vars" not in kwargs


def test_normalize_helpers_handle_edge_cases():
    """媒体类型、季号与 MetaInfo 辅助函数正确处理边界输入。"""
    assert notif.normalize_media_type(MediaType.MOVIE) == "电影"
    assert notif.normalize_media_type("tv") == "电视剧"
    assert notif.normalize_media_type("movie") == "电影"
    assert notif.normalize_media_type(" 动画 ") == "动画"
    assert notif.normalize_media_type("  ") is None
    assert notif.normalize_media_type(SimpleNamespace(value="电视剧")) == "电视剧"
    assert notif.normalize_media_type(123) is None

    assert notif.format_season_label(0) == "S0"
    assert notif.format_season_label("2") == "S2"
    assert notif.format_season_label("S01") == "S1"
    assert notif.format_season_label("s0") == "S0"
    assert notif.format_season_label(None) is None
    assert notif.format_season_label(True) is None
    assert notif.format_season_label("bad") is None
    assert notif.normalize_season_number("S03") == 3
    assert notif.normalize_season_number(True) is None
    assert notif.normalize_season_number("bad") is None

    assert notif.build_notification_meta(None) is None
    assert notif.build_notification_meta(SimpleNamespace(name="", type="电视剧")) is None
    assert notif.build_notification_meta(SimpleNamespace(name="未知", type="音乐")) is None
    assert notif.truncate_diagnostic_text("短文本", max_length=10) == "短文本"


def test_structured_notification_plain_text_fallback_matches_content():
    """统一走结构化路径发送，并用 plain_text() 生成无富文本渠道和历史记录的纯文本回退。"""
    plugin = SubscribeAssistantEnhanced()
    plugin.init_plugin({"notify": True})
    plugin.post_message = MagicMock()

    plugin._notify_subscribe(
        "测试剧 S1 上映满足订阅暂停，已标记暂停",
        score=8.0,
        user="tester",
        reason="尚未开播",
        notice_type=notif.NOTICE_PAUSE,
        subscribe=_sub(),
        mediainfo=_mediainfo(),
        template_vars={"days": 7},
    )

    kwargs = plugin.post_message.call_args.kwargs
    content = kwargs["rich_content"]
    assert isinstance(content, NotificationContent)
    assert kwargs["title"] == "测试剧 S1 上映满足订阅暂停，已标记暂停"
    assert _EMOJI_RE.search(kwargs["title"]) is None
    assert kwargs["text"] == content.plain_text()
    assert kwargs["text"] == (
        "类型：电视剧\n季号：S1\n集数：共 12 集\n评分：8.0\n用户：tester\n原因：尚未开播\n\n"
        "TMDB:100：https://www.themoviedb.org/tv/100\n\n"
        "来源：订阅助手（增强版）"
    )
    assert kwargs["disable_web_page_preview"] is True
    assert kwargs["notice_type"] == notif.NOTICE_PAUSE
    assert kwargs["template_vars"]["days"] == 7


def test_get_notification_types_is_pure_and_valid():
    """get_notification_types 未启用且未调用 init_plugin 时可直接声明全部 9 类通知。"""
    plugin = SubscribeAssistantEnhanced()
    plugin.get_data = MagicMock(side_effect=AssertionError("纯声明不应读取插件数据"))

    declared = plugin.get_notification_types()
    assert [item.type for item in declared] == list(notif.ALL_NOTICE_TYPES)
    assert len({item.type for item in declared}) == 9

    allowed_scenes = {
        ContentType.SubscribeAdded,
        ContentType.SubscribeComplete,
        ContentType.DownloadAdded,
        ContentType.OrganizeSuccess,
    }
    for item in declared:
        assert isinstance(item, PluginNotificationType)
        assert isinstance(item.name, str) and item.name.strip()
        assert isinstance(item.description, str) and item.description.strip()
        assert isinstance(item.sample, PluginNotificationSample)
        assert isinstance(item.sample.content, NotificationContent)
        assert _EMOJI_RE.search(item.sample.title) is None
        assert item.sample.text == item.sample.content.plain_text()
        _assert_exact_json_primitives(item.sample.variables)
        if item.type == notif.NOTICE_MAINTENANCE:
            assert item.sample.media_scene is None
            assert [(f.label, f.value, f.full_width) for f in item.sample.content.fields] == [
                ("扫描", "5 个订阅", False),
                ("成功回填", "2 个", False),
                ("跳过", "3 个", False),
                ("累计补写", "6 集", False),
            ]
            assert item.sample.content.footer == "来源：订阅助手（增强版）"
            assert item.sample.content.blocks == []
        else:
            assert item.sample.media_scene in allowed_scenes
            assert any(link.label.startswith("TMDB:") for link in item.sample.content.links)

    by_type = {item.type: item for item in declared}
    download_content = by_type[notif.NOTICE_DOWNLOAD].sample.content
    assert ("种子", "Example.S01E01.1080p.WEB-DL", True) in [
        (f.label, f.value, f.full_width) for f in download_content.fields
    ]
    assert ("处理", "已删除", True) in [
        (f.label, f.value, f.full_width) for f in download_content.fields
    ]
    assert ("集数", "共 12 集", False) in [
        (f.label, f.value, f.full_width) for f in download_content.fields
    ]
    assert all(not block.collapsed for block in download_content.blocks)

    cleanup_content = by_type[notif.NOTICE_CLEANUP].sample.content
    assert cleanup_content.blocks[0].title == "清理路径"
    assert cleanup_content.blocks[0].collapsed is True

    recognition_content = by_type[notif.NOTICE_RECOGNITION].sample.content
    assert recognition_content.blocks[0].title == "候选明细"
    assert recognition_content.blocks[0].collapsed is True

    postcheck_content = by_type[notif.NOTICE_POSTCHECK].sample.content
    assert ("集数变化", "12 → 15", False) in [
        (f.label, f.value, f.full_width) for f in postcheck_content.fields
    ]


def test_real_backend_notification_types_and_post_message_contract():
    """真实新宿主环境下校验声明合法性与 post_message 端到端契约。"""
    from app.application.messaging.template.plugin import validate_plugin_template_vars

    plugin = SubscribeAssistantEnhanced()
    declared = plugin.get_notification_types()
    assert len(declared) == 9
    for item in declared:
        assert isinstance(item, PluginNotificationType)
        validated = validate_plugin_template_vars(item.sample.variables)
        assert validated == item.sample.variables

    plugin.init_plugin({"notify": True})
    plugin.chain.post_message = MagicMock()
    plugin._notify_subscribe(
        "测试剧 (2026) S1 已添加洗版订阅",
        score=8.5,
        user="tester",
        image="https://example.com/poster.jpg",
        notice_type=notif.NOTICE_BEST_VERSION,
        subscribe=_sub(id=99),
        template_vars={"new_subscribe_id": 100},
    )
    plugin.chain.post_message.assert_called_once()
    sent_message = plugin.chain.post_message.call_args.args[0]
    sent_kwargs = plugin.chain.post_message.call_args.kwargs
    assert sent_message.ctype == ContentType.PluginMessage
    assert sent_message.plugin_notice.type == notif.NOTICE_BEST_VERSION
    assert sent_message.rich_content is not None
    assert sent_message.text == sent_message.rich_content.plain_text()
    assert sent_kwargs["_plugin_template_vars"]["subscribe_id"] == 99
    assert sent_kwargs["_plugin_template_vars"]["new_subscribe_id"] == 100


def test_all_call_sites_emit_expected_notice_types():
    """覆盖各业务域调用点，确认每个场景都传入预期 notice_type。"""
    sub = _sub(id=12, name="示例剧", season=1, best_version=1, best_version_full=0)
    media = _mediainfo()

    # 1. pending
    pending_notify = MagicMock()
    judge = PendingJudge(
        config=PluginConfig({}),
        evidence_pipeline=MagicMock(),
        subscribe_oper=MagicMock(),
        timeout_manager=MagicMock(),
        task_data_read=lambda _k: {},
        task_data_update=lambda _k, _fn: None,
        notify_fn=pending_notify,
    )
    judge._notify_status(sub, "剧集信息待确认，订阅已进入待定", detail="集数不足")
    assert pending_notify.call_args.kwargs["notice_type"] == notif.NOTICE_PENDING

    # 2. pause (PauseManager pause / resume + EventProxy download resume)
    pause_notify = MagicMock()
    pause_mgr = PauseManager(
        task_data_read=lambda _k: {},
        task_data_update=lambda _k, _fn: None,
        notify_fn=pause_notify,
    )
    pause_mgr._notify_pause(sub, PauseRecord(reason="pre_air", since=1.0, detail="未开播"))
    assert pause_notify.call_args.kwargs["notice_type"] == notif.NOTICE_PAUSE
    pause_mgr._notify_resume(sub, PauseRecord(reason="pre_air", since=1.0, detail="已开播"))
    assert pause_notify.call_args.kwargs["notice_type"] == notif.NOTICE_PAUSE

    event_notify = MagicMock()
    proxy = EventProxy(notify_fn=event_notify)
    proxy._notify_download_resume(sub, "pre_air", mediainfo=media)
    assert event_notify.call_args.kwargs["notice_type"] == notif.NOTICE_PAUSE
    assert event_notify.call_args.kwargs["subscribe"] is sub

    # 3. no_download
    plugin = SubscribeAssistantEnhanced()
    plugin.init_plugin({"notify": True, "tv_no_download_days": 30})
    plugin.post_message = MagicMock()
    plugin._send_no_download_notification(sub, media, "pause", reason="无下载超期")
    assert plugin.post_message.call_args.kwargs["notice_type"] == notif.NOTICE_NO_DOWNLOAD

    # 4. best_version (orchestrator skip/add/fail + converter success/fail)
    orch_notify = MagicMock()
    writer = MagicMock()
    writer.add.return_value = (88, "")
    orch = BestVersionOrchestrator(
        priority_manager=MagicMock(),
        notify_fn=orch_notify,
        best_version_type="all",
        subscribe_writer=writer,
    )
    orch.start_best_version(
        _sub(best_version=0, type="电影", season=None, current_priority=100),
        _mediainfo(type=MediaType.MOVIE),
    )
    assert orch_notify.call_args.kwargs["notice_type"] == notif.NOTICE_BEST_VERSION
    orch.start_best_version(_sub(best_version=0), media)
    assert orch_notify.call_args.kwargs["notice_type"] == notif.NOTICE_BEST_VERSION
    writer.add.return_value = (None, "创建失败")
    orch.start_best_version(_sub(best_version=0), media)
    assert orch_notify.call_args.kwargs["notice_type"] == notif.NOTICE_BEST_VERSION

    conv_notify = MagicMock()
    converter = BestVersionConverter(notify_fn=conv_notify)
    converter._notify_success(sub, "示例剧 S1", media)
    assert conv_notify.call_args.kwargs["notice_type"] == notif.NOTICE_BEST_VERSION
    converter._notify_failure(sub, "示例剧 S1", "失败原因", mediainfo=media)
    assert conv_notify.call_args.kwargs["notice_type"] == notif.NOTICE_BEST_VERSION

    # 5. download (TorrentCleanup deleted & manual review)
    dl_notify = MagicMock()
    t_cleanup = TorrentCleanup(
        priority_manager=MagicMock(),
        clear_download_pending_fn=MagicMock(),
        task_data_update=lambda _k, _fn: None,
        task_data_read=lambda _k: {},
        notify_fn=dl_notify,
    )
    t_cleanup._notify_deleted(sub, {"title": "Test.Torrent"}, "timeout")
    assert dl_notify.call_args.kwargs["notice_type"] == notif.NOTICE_DOWNLOAD
    t_cleanup.handle_timeout_manual_review(sub, "h1", "连续低进度", ignore_hours=48)
    assert dl_notify.call_args.kwargs["notice_type"] == notif.NOTICE_DOWNLOAD

    # 6. cleanup (SubscriptionCleanup skipped / source / dest)
    cl_notify = MagicMock()
    s_cleanup = SubscriptionCleanup(
        task_data_read=lambda _k: {},
        task_data_update=lambda _k, _fn: None,
        notify_fn=cl_notify,
    )
    s_cleanup._notify_history_clear_skipped(sub, None, [1, 2], [1], "meta")
    assert cl_notify.call_args.kwargs["notice_type"] == notif.NOTICE_CLEANUP
    s_cleanup.clear_transfer_src_histories(
        sub,
        [{"id": 1, "src": "/dl/ep1.mkv", "src_fileitem": None, "dest": "/lib/ep1.mkv"}],
        media_type=MediaType.TV,
        season="S01",
        scene="best_version",
        target_episodes=[1],
    )
    assert cl_notify.call_args.kwargs["notice_type"] == notif.NOTICE_CLEANUP
    s_cleanup.clear_transfer_dest_histories(
        {"subscribe_id": 12, "subscribe_desc": "示例剧 S1", "type": "电视剧", "season": "S01", "histories": []},
        mediainfo=media,
    )
    assert cl_notify.call_args.kwargs["notice_type"] == notif.NOTICE_CLEANUP

    # 7. postcheck (CompletionVerifier)
    pc_notify = MagicMock()
    verifier = CompletionVerifier(
        task_data_read=lambda _k: {
            "list": [{
                "media_source": "themoviedb",
                "media_id": "100",
                "season": 1,
                "episode_group_id": None,
                "total_at_completion": 12,
                "completed_at": 10**12,
                "subscribe_config": {"name": "示例剧", "season": 1, "type": "电视剧"},
            }]
        },
        task_data_update=lambda _k, _fn: None,
        tmdb_episodes_fn=lambda *_a, **_kw: [SimpleNamespace(episode_number=i) for i in range(1, 15)],
        subscribe_oper=MagicMock(list=MagicMock(return_value=[])),
        notify_fn=pc_notify,
        rebuild_subscribe_fn=lambda _snap, _cfg: True,
    )
    verifier.verify_all()
    assert pc_notify.call_args.kwargs["notice_type"] == notif.NOTICE_POSTCHECK

    # 8. recognition (EventProxy)
    rec_notify = MagicMock()
    guard = MagicMock()
    guard.filter.return_value = []
    guard.notification_payload.return_value = ("识别增强：示例剧 候选风险", "拦截 1 条")
    rec_proxy = EventProxy(
        subscribe_oper=MagicMock(get=MagicMock(return_value=sub)),
        recognition_guard=guard,
        notify_fn=rec_notify,
    )
    rec_proxy.on_resource_selection(SimpleNamespace(event_data=SimpleNamespace(
        origin='Subscribe|{"id": 12}',
        contexts=[SimpleNamespace()],
        updated=False,
        updated_contexts=None,
        source="",
    )))
    assert rec_notify.call_args.kwargs["notice_type"] == notif.NOTICE_RECOGNITION

    # 9. maintenance (_reset_task_data + _run_backfill_now)
    plugin.post_message.reset_mock()
    plugin._modules["lifecycle"] = MagicMock(
        restore_owned_states_before_reset=MagicMock(
            return_value=SimpleNamespace(changed=True, message="已恢复 1 个待定订阅", reason="reset")
        )
    )
    plugin.save_data = MagicMock()
    plugin._reset_task_data()
    assert plugin.post_message.call_args.kwargs["notice_type"] == notif.NOTICE_MAINTENANCE

    plugin.post_message.reset_mock()
    plugin._subscribe_oper = MagicMock(list=MagicMock(return_value=[]))
    plugin._run_backfill_now()
    assert plugin.post_message.call_args.kwargs["notice_type"] == notif.NOTICE_MAINTENANCE


def test_media_metadata_helpers_episodes_platform_and_links():
    """集数、播出平台与外部链接辅助函数仅读取已有字段并覆盖边界输入。"""
    # 集数仅针对电视剧且订阅总集数优先于媒体总集数
    assert notif.format_episodes_label(
        subscribe=_sub(total_episode=16, type="电视剧"),
        mediainfo=_mediainfo(number_of_episodes=24, type=MediaType.TV),
    ) == "共 16 集"
    assert notif.format_episodes_label(
        subscribe=_sub(total_episode=0, type="电视剧"),
        mediainfo=_mediainfo(number_of_episodes=24, type=MediaType.TV),
    ) == "共 24 集"
    assert notif.format_episodes_label(
        subscribe=_sub(total_episode=12, type="电影"),
        mediainfo=_mediainfo(number_of_episodes=12, type=MediaType.MOVIE),
    ) is None
    assert notif.format_episodes_label(
        subscribe=_sub(total_episode=True, type="电视剧"),
        mediainfo=_mediainfo(number_of_episodes=-3, type=MediaType.TV),
    ) is None

    # 播出平台兼容 dict、字符串与对象，做英文映射、去重并截断前 2 个
    assert notif.extract_platform_label(
        SimpleNamespace(networks=[{"name": "iQiyi"}, "Tencent Video", {"name": "Youku"}])
    ) == "爱奇艺 · 腾讯视频"
    assert notif.extract_platform_label(
        SimpleNamespace(networks=[SimpleNamespace(name="Mango TV"), {"name": "MGTV"}, "bilibili"])
    ) == "芒果TV · B站"
    assert notif.extract_platform_label(
        SimpleNamespace(networks=["Amazon Prime Video", {"name": "Disney+"}])
    ) == "Prime Video · Disney+"
    assert notif.extract_platform_label(SimpleNamespace(networks=[{"name": " "}])) is None
    assert notif.extract_platform_label(None) is None

    # 外部链接提取：TMDB 区分 movie/tv，兼容直接 ID 与 media_source/media_id
    tv_links = notif.build_media_links(
        subscribe=_sub(type="电视剧", media_source="themoviedb", media_id="202"),
        mediainfo=SimpleNamespace(
            type=MediaType.TV,
            tmdb_id=101,
            douban_id="1292052",
            bangumi_id=45678,
            imdb_id="TT1234567",
        ),
    )
    assert tv_links == [
        ("TMDB:101", "https://www.themoviedb.org/tv/101"),
        ("豆瓣:1292052", "https://movie.douban.com/subject/1292052"),
        ("Bangumi:45678", "https://bgm.tv/subject/45678"),
        ("IMDb:tt1234567", "https://www.imdb.com/title/tt1234567"),
    ]
    movie_links = notif.build_media_links(
        subscribe=_sub(type="电影", media_source=MediaSource.TMDB, media_id="550"),
        mediainfo=SimpleNamespace(
            type=MediaType.MOVIE,
            media_source="douban",
            media_id="1292000",
            imdb_id="invalid-id",
        ),
    )
    assert movie_links == [
        ("TMDB:550", "https://www.themoviedb.org/movie/550"),
        ("豆瓣:1292000", "https://movie.douban.com/subject/1292000"),
    ]


def test_build_notification_content_field_ordering_links_and_footer():
    """验证成对短字段排布、宿主链接安全校验去重、自定义折叠标题和来源页脚。"""
    content = notif.build_notification_content(
        title="测试通知",
        media_type="电视剧",
        season=1,
        episodes=12,
        score=8.5,
        platform="Netflix",
        user="alice",
        torrent="Show.S01E01.2160p",
        reason="原因说明",
        action="已处理",
        follow_up="等待复查",
        extra_fields=[
            ("短项A", "1 个", False),
            ("短项B", "2 个", False),
            ("长项", "补充说明", True),
            ("空项", "", False),
        ],
        links=[
            ("TMDB:101", "https://www.themoviedb.org/tv/101"),
            ("重复", "https://www.themoviedb.org/tv/101"),
            ("非法协议", "javascript:alert(1)"),
            ("含凭据", "https://user:pass@example.com/a"),
            ("空链接", ""),
            ("", "https://example.com"),
        ],
        text="明细行 1\n明细行 2",
        diagnostic=True,
        diagnostic_title="候选明细",
        plugin_source="订阅助手（增强版）",
    )

    assert [(f.label, f.value, f.full_width) for f in content.fields] == [
        ("类型", "电视剧", False),
        ("季号", "S1", False),
        ("集数", "共 12 集", False),
        ("评分", "8.5", False),
        ("平台", "Netflix", False),
        ("用户", "alice", False),
        ("短项A", "1 个", False),
        ("短项B", "2 个", False),
        ("种子", "Show.S01E01.2160p", True),
        ("原因", "原因说明", True),
        ("处理", "已处理", True),
        ("后续", "等待复查", True),
        ("长项", "补充说明", True),
    ]
    assert [(link.label, link.url) for link in content.links] == [
        ("TMDB:101", "https://www.themoviedb.org/tv/101"),
    ]
    assert len(content.blocks) == 1
    assert content.blocks[0].title == "候选明细"
    assert content.blocks[0].collapsed is True
    assert content.footer == "来源：订阅助手（增强版）"
    plain = content.plain_text()
    assert "TMDB:101：https://www.themoviedb.org/tv/101" in plain
    assert "javascript:alert(1)" not in plain
    assert "user:pass" not in plain
    assert plain.endswith("来源：订阅助手（增强版）")


def test_maintenance_backfill_4_metrics_and_plain_text():
    """存量回填通知输出 4 个成对短字段与 footer，plain_text 回退内容完整一致。"""
    plugin = SubscribeAssistantEnhanced()
    plugin.init_plugin({"notify": True})
    plugin.post_message = MagicMock()
    sub = _sub(id=5, best_version=1, best_version_full=0, episode_priority={})
    plugin._subscribe_oper = MagicMock(list=MagicMock(return_value=[sub]))
    priority = plugin._modules["priority_manager"]
    priority.can_backfill = MagicMock(return_value=True)
    priority.backfill_existing = MagicMock(return_value=True)
    plugin._detect_backfill_episodes = MagicMock(return_value=[1, 2, 3])

    plugin._run_backfill_now()

    kwargs = plugin.post_message.call_args.kwargs
    content = kwargs["rich_content"]
    assert [(f.label, f.value, f.full_width) for f in content.fields] == [
        ("扫描", "1 个订阅", False),
        ("成功回填", "1 个", False),
        ("跳过", "0 个", False),
        ("累计补写", "3 集", False),
    ]
    assert content.blocks == []
    assert content.footer == "来源：订阅助手（增强版）"
    assert kwargs["text"] == content.plain_text()
    assert kwargs["text"] == (
        "扫描：1 个订阅\n成功回填：1 个\n跳过：0 个\n累计补写：3 集\n\n来源：订阅助手（增强版）"
    )
    assert kwargs["disable_web_page_preview"] is True
    assert kwargs["notice_type"] == notif.NOTICE_MAINTENANCE


def test_recognition_guard_structured_notification_and_payload_contract():
    """识别增强保留原始 notification_payload 契约，并在 EventProxy 拆成 4 格短字段与候选明细折叠块。"""
    plugin = SubscribeAssistantEnhanced()
    plugin.init_plugin({"notify": True})
    plugin.post_message = MagicMock()

    sub = _sub(id=12, name="将夜", season=1, total_episode=60, poster="https://example.com/p.jpg")
    guard = RecognitionGuard(RecognitionSettings(mode="balanced", notify_mode="detail", notify_interval=1800))
    guard.filter_candidate_dicts(
        {"name": "将夜", "media_type": "电视剧", "tmdb_id": 100, "target_episodes": [1, 2], "range_confidence": "high"},
        [{"title": "将夜.Other.S01E01", "tmdb_id": 999, "episodes": [1]}],
        [object()],
        selection_original_count=1,
    )
    # 先校验原始 payload 契约不变
    preview_guard = RecognitionGuard(RecognitionSettings(mode="balanced", notify_mode="detail", notify_interval=1800))
    preview_guard.last_batch = guard.last_batch
    payload = preview_guard.notification_payload(sub)
    assert payload is not None
    raw_title, raw_text = payload
    assert raw_title == "识别增强：将夜 候选风险"
    assert raw_text.startswith("拦截 1 条，软拦截 0 条，观察 0 条\n- ")

    # 通过 EventProxy + _notify_subscribe 验证结构化通知
    guard.filter = MagicMock(return_value=[])
    proxy = EventProxy(
        subscribe_oper=MagicMock(get=MagicMock(return_value=sub)),
        recognition_guard=guard,
        notify_fn=plugin._notify_subscribe,
        notification_image_fn=plugin._resolve_notification_image,
    )
    proxy.on_resource_selection(SimpleNamespace(event_data=SimpleNamespace(
        origin='Subscribe|{"id": 12}',
        contexts=[SimpleNamespace()],
        updated=False,
        updated_contexts=None,
        source="",
    )))

    kwargs = plugin.post_message.call_args.kwargs
    content = kwargs["rich_content"]
    assert _EMOJI_RE.search(content.title) is None
    assert kwargs["image"] == "https://example.com/p.jpg"
    assert [(f.label, f.value, f.full_width) for f in content.fields] == [
        ("类型", "电视剧", False),
        ("季号", "S1", False),
        ("集数", "共 60 集", False),
        ("用户", "tester", False),
        ("拦截", "1 条", False),
        ("软拦截", "0 条", False),
        ("观察", "0 条", False),
        ("限频", "1800 秒", False),
    ]
    assert len(content.blocks) == 1
    assert content.blocks[0].title == "候选明细"
    assert content.blocks[0].collapsed is True
    assert content.blocks[0].text.startswith("- ")
    assert [(link.label, link.url) for link in content.links] == [
        ("TMDB:100", "https://www.themoviedb.org/tv/100"),
    ]


def test_real_backend_footer_renders_in_rich_html_and_plain():
    """真实新宿主下 NotificationContent.footer 同时参与 HTML footer、Markdown 与 plain_text 渲染。"""
    from app.schemas.notification import NotificationTextFormat

    content = notif.build_notification_content(
        title="洗版下载事实回填完成",
        extra_fields=[
            ("扫描", "5 个订阅", False),
            ("成功回填", "2 个", False),
            ("跳过", "3 个", False),
            ("累计补写", "6 集", False),
        ],
        plugin_source="订阅助手（增强版）",
    )
    assert content.footer == "来源：订阅助手（增强版）"
    assert content.blocks == []
    html_output = content.render(NotificationTextFormat.RICH_HTML)
    assert "<footer>来源：订阅助手（增强版）</footer>" in html_output
    assert "<td>扫描</td><td><b>5 个订阅</b></td><td>成功回填</td><td><b>2 个</b></td>" in html_output
    assert "<td>跳过</td><td><b>3 个</b></td><td>累计补写</td><td><b>6 集</b></td>" in html_output
    markdown_output = content.render(NotificationTextFormat.MARKDOWN)
    assert "**扫描**：5 个订阅" in markdown_output
    assert markdown_output.endswith("来源：订阅助手（增强版）")
    mrkdwn_output = content.render(NotificationTextFormat.MRKDWN)
    assert "*扫描*：5 个订阅" in mrkdwn_output
    assert mrkdwn_output.endswith("来源：订阅助手（增强版）")
    assert content.plain_text().endswith("来源：订阅助手（增强版）")


def test_reset_task_and_domain_call_sites_structured_end_to_end():
    """覆盖重置恢复、下载删种、订阅清理与增集纠错调用点经 _notify_subscribe 的结构化输出。"""
    plugin = SubscribeAssistantEnhanced()
    plugin.init_plugin({"notify": True})
    plugin.post_message = MagicMock()
    plugin.save_data = MagicMock()

    # 1. 重置恢复：含计数明细拆分出成对短字段并保留明细正文
    plugin._modules["lifecycle"] = MagicMock(
        restore_owned_states_before_reset=MagicMock(
            return_value=SimpleNamespace(
                changed=True,
                message="已将 2 个待定订阅恢复为启用：剧A S1、剧B S2\n已将 1 个自动暂停订阅恢复为启用：剧C S1",
                reason="插件任务重置",
            )
        )
    )
    plugin._reset_task_data()
    reset_content = plugin.post_message.call_args.kwargs["rich_content"]
    assert [(f.label, f.value, f.full_width) for f in reset_content.fields] == [
        ("待定恢复", "2 个", False),
        ("暂停恢复", "1 个", False),
        ("处理", "已恢复为启用", True),
    ]
    assert len(reset_content.blocks) == 1
    assert "剧A S1" in reset_content.blocks[0].text
    assert reset_content.footer == "来源：订阅助手（增强版）"

    # 2. 下载删种：单行描述不折叠，多行描述折叠
    sub = _sub(id=12, name="示例剧", season=1, total_episode=12, poster="https://example.com/p.jpg")
    t_cleanup = TorrentCleanup(
        priority_manager=MagicMock(),
        clear_download_pending_fn=MagicMock(),
        task_data_update=lambda _k, _fn: None,
        task_data_read=lambda _k: {},
        notify_fn=plugin._notify_subscribe,
        get_subscribe_image_fn=plugin._get_subscribe_image,
    )
    plugin.post_message.reset_mock()
    t_cleanup._notify_deleted(
        sub,
        {"title": "Show.S01E01.1080p", "description": "第一集简短说明"},
        "timeout",
        search_delay_seconds=180,
    )
    dl_content = plugin.post_message.call_args.kwargs["rich_content"]
    assert ("种子", "Show.S01E01.1080p", True) in [(f.label, f.value, f.full_width) for f in dl_content.fields]
    assert ("处理", "已删除", True) in [(f.label, f.value, f.full_width) for f in dl_content.fields]
    assert len(dl_content.blocks) == 1 and dl_content.blocks[0].collapsed is False

    plugin.post_message.reset_mock()
    t_cleanup._notify_deleted(
        sub,
        {"title": "Show.S01E02.1080p", "description": "第一行描述\n第二行描述"},
        "timeout",
    )
    dl_multi_content = plugin.post_message.call_args.kwargs["rich_content"]
    assert len(dl_multi_content.blocks) == 1 and dl_multi_content.blocks[0].collapsed is True

    # 3. 订阅清理：跳过历史清理与单集路径折叠
    s_cleanup = SubscriptionCleanup(
        task_data_read=lambda _k: {},
        task_data_update=lambda _k, _fn: None,
        notify_fn=plugin._notify_subscribe,
        get_subscribe_image_fn=plugin._get_subscribe_image,
    )
    plugin.post_message.reset_mock()
    s_cleanup._notify_history_clear_skipped(
        sub,
        SimpleNamespace(torrent_info=SimpleNamespace(title="Show.S01E01-E02.1080p")),
        [1, 2, 3, 4],
        [1, 2],
        "下载事件",
    )
    skip_content = plugin.post_message.call_args.kwargs["rich_content"]
    assert ("目标集数", "E01-E04", False) in [(f.label, f.value, f.full_width) for f in skip_content.fields]
    assert ("资源集数", "E01-E02", False) in [(f.label, f.value, f.full_width) for f in skip_content.fields]
    assert ("种子", "Show.S01E01-E02.1080p", True) in [(f.label, f.value, f.full_width) for f in skip_content.fields]
    assert ("处理", "已跳过历史清理", True) in [(f.label, f.value, f.full_width) for f in skip_content.fields]
    assert skip_content.blocks == []

    plugin.post_message.reset_mock()
    s_cleanup.clear_transfer_src_histories(
        sub,
        [{"id": 1, "src": "/downloads/tv/Show.S01E01.mkv", "src_fileitem": None}],
        media_type=MediaType.TV,
        season="S01",
        scene="normal",
        target_episodes=[1],
    )
    src_content = plugin.post_message.call_args.kwargs["rich_content"]
    assert ("处理", "已处理 1 条整理记录", True) in [(f.label, f.value, f.full_width) for f in src_content.fields]
    assert ("清理范围", "源文件", True) in [(f.label, f.value, f.full_width) for f in src_content.fields]
    assert len(src_content.blocks) == 1
    assert src_content.blocks[0].title == "清理路径"
    assert src_content.blocks[0].collapsed is True
    assert src_content.blocks[0].text == "/downloads/tv/Show.S01E01.mkv"

    # 4. 增集纠错：集数变化短字段 + 处理整行字段 + TMDB 链接
    plugin.post_message.reset_mock()
    verifier = CompletionVerifier(
        task_data_read=lambda _k: {
            "list": [{
                "media_source": "themoviedb",
                "media_id": "100",
                "season": 1,
                "episode_group_id": None,
                "total_at_completion": 12,
                "completed_at": 10**12,
                "subscribe_image": "https://example.com/p.jpg",
                "subscribe_config": {"name": "示例剧", "season": 1, "type": "电视剧"},
            }]
        },
        task_data_update=lambda _k, _fn: None,
        tmdb_episodes_fn=lambda *_a, **_kw: [SimpleNamespace(episode_number=i) for i in range(1, 16)],
        subscribe_oper=MagicMock(list=MagicMock(return_value=[])),
        notify_fn=plugin._notify_subscribe,
        rebuild_subscribe_fn=lambda _snap, _cfg: True,
    )
    verifier.verify_all()
    pc_content = plugin.post_message.call_args.kwargs["rich_content"]
    assert [(f.label, f.value, f.full_width) for f in pc_content.fields] == [
        ("类型", "电视剧", False),
        ("季号", "S1", False),
        ("集数", "共 15 集", False),
        ("集数变化", "12 → 15", False),
        ("处理", "已自动重建订阅", True),
    ]
    assert [(link.label, link.url) for link in pc_content.links] == [
        ("TMDB:100", "https://www.themoviedb.org/tv/100"),
    ]


def test_package_v3_version_and_readme_minimum_system_version():
    """package.v3.json 版本号、最低主程序版本与 README 同步，且更新日志无分号和装饰性冒号。"""
    repo_root = Path(__file__).resolve().parents[3]
    package = json.loads((repo_root / "package.v3.json").read_text(encoding="utf-8"))
    entry = package["SubscribeAssistantEnhanced"]

    assert entry["version"] == SubscribeAssistantEnhanced.plugin_version
    assert entry["system_version"] == ">=3.3.6"
    for version_key in ("v0.8.0", "v0.8.1"):
        log_text = entry["history"][version_key]
        assert "；" not in log_text and ";" not in log_text
        assert "：" not in log_text and ":" not in log_text
    v080_log = entry["history"]["v0.8.0"]
    v081_log = entry["history"]["v0.8.1"]
    assert "v3.3.6" in v080_log

    readme = (repo_root / "plugins.v3" / "subscribeassistantenhanced" / "README.md").read_text(encoding="utf-8")
    assert "> 兼容 MoviePilot v3.3.6 及以上主程序版本" in readme
    assert f"- v0.8.0：{v080_log.replace('notice.type', '`notice.type`')}" in readme
    assert f"- v0.8.1：{v081_log}" in readme

"""插件入口集成层契约：_PluginBase 基类、真实数据层、依赖注入。

这些断言保护"集成层"不被退回占位原型——继承缺失会导致数据层/生命周期全部失效；
PriorityManager 缺 subscribe_oper 注入会让洗版优先级写入静默 no-op。
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.sdk.events import eventmanager, Event
from app.plugins import _PluginBase
from app.schemas.event import PluginDataResetEventData
from app.schemas.types import ChainEventType, EventType

import app.plugins.subscribeassistantenhanced as plugin_module
from app.plugins.subscribeassistantenhanced import SubscribeAssistantEnhanced
from app.plugins.subscribeassistantenhanced.lifecycle import LifecycleResult
from app.plugins.subscribeassistantenhanced.shared.config import PluginConfig
from app.plugins.subscribeassistantenhanced.shared.subscribe import subscribe_from_source

# 13 个事件处理器必须定义在插件类上（主程序按 __qualname__ 首段解析运行实例分发）
_EVENT_HANDLERS = (
    "on_completion_check", "on_episodes_refresh", "on_subscribe_added",
    "on_subscribe_deleted", "on_subscribe_modified", "on_subscribe_complete",
    "on_download_added", "on_transfer_complete", "on_resource_selection",
    "on_resource_download", "on_resource_submit", "on_transfer_intercept", "on_plugin_action",
    "on_plugin_data_reset",
)


class TestPluginEntry:
    """插件入口集成层：继承、数据持久化、依赖注入。"""

    def test_inherits_plugin_base(self):
        """增强版必须是 _PluginBase 子类，否则数据层/生命周期全部失效。"""
        assert issubclass(SubscribeAssistantEnhanced, _PluginBase)

    def test_name_alias_matches_plugin_name_for_event_error_logging(self):
        """主程序事件错误处理读取 name 时，应得到插件展示名。"""
        plugin = SubscribeAssistantEnhanced()

        assert plugin.name == plugin.plugin_name

    def test_data_layer_roundtrip(self):
        """get_data/save_data 由 _PluginBase 真实落盘，不再是返回 {} 的占位。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({"completion_guard_mode": "strict"})
        plugin.save_data("subscribes", {"1": {"flag": 1}})
        assert plugin.get_data("subscribes") == {"1": {"flag": 1}}

    def test_priority_manager_has_subscribe_oper(self):
        """PriorityManager 必须注入 subscribe_oper，否则优先级写入是 no-op。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({})
        pm = plugin._modules["priority_manager"]
        assert pm._subscribe_oper is not None

    def test_init_plugin_registers_recognition_guard_when_mode_is_balanced(self):
        """识别增强模式为 balanced 时接入 ResourceSelection 事件链。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({
            "recognition_guard_mode": "balanced",
            "recognition_guard_notify": "detail",
            "recognition_guard_notify_interval": 7200,
            "recognition_guard_tmdb_recheck_mode": "all",
            "recognition_guard_cache_maxsize": 2048,
            "recognition_guard_custom_config": "actions:\n  missing_year: block\n",
        })

        guard = plugin._modules["recognition_guard"]
        assert guard is not None
        assert plugin._event_proxy.get("recognition_guard") is guard
        assert guard.settings.mode == "balanced"
        assert guard.settings.notify_mode == "detail"
        assert guard.settings.notify_interval == 7200
        assert guard.settings.tmdb_recheck_mode == "all"
        assert guard.settings.cache_maxsize == 2048
        assert "missing_year: block" in guard.settings.custom_config

    def test_init_plugin_does_not_register_recognition_guard_when_off(self):
        """识别增强关闭时保留模块快照，但不参与事件链过滤。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({"recognition_guard_mode": "off"})

        assert plugin._modules["recognition_guard"] is not None
        assert plugin._event_proxy.get("recognition_guard") is None

    def test_init_plugin_does_not_register_retired_progress_diagnostic_module(self):
        """下线后的无进展诊断不再进入模块表。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({})

        assert "progress_diagnostic" not in plugin._modules

    def test_plugin_initializes_lifecycle_coordinator(self):
        """插件入口持有生命周期协调器，并把同一实例交给事件代理。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({"enabled": True})

        assert "lifecycle" in plugin._modules
        assert plugin._event_proxy.get("lifecycle") is plugin._modules["lifecycle"]

    def test_recognition_external_failure_logs_are_sanitized(self, monkeypatch):
        """识别增强外部识别异常日志不得泄漏令牌或本地路径。"""
        messages = []
        plugin = SubscribeAssistantEnhanced()
        plugin.chain = SimpleNamespace(
            recognize_media=MagicMock(side_effect=RuntimeError(
                "request failed token=SECRET /Users/example/媒体库/测试剧.mkv"
            ))
        )
        monkeypatch.setattr(plugin_module.logger, "warning", messages.append)

        assert plugin._recognize_by_meta_for_recognition(SimpleNamespace(type=None)) is None

        joined = "\n".join(messages)
        assert "SECRET" not in joined
        assert "/Users/" not in joined
        assert "媒体库" not in joined
        assert "[redacted" in joined

    def test_invalid_recognition_mode_warning_is_visible_in_startup_summary(self, monkeypatch):
        """非法识别增强模式回退关闭时，启动摘要保留稳定告警码。"""
        messages = []
        monkeypatch.setattr(plugin_module.logger, "info", messages.append)

        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({"recognition_guard_mode": "bad"})

        joined = "\n".join(messages)
        assert "识别增强=off" in joined
        assert "识别增强告警=invalid_mode" in joined

    def test_site_cache_candidates_degrades_when_main_helper_missing(self, monkeypatch):
        """旧主程序缺少缓存候选 helper 时，站点证据扫描应跳过而不是中断巡检。"""
        warnings = []

        class _OldTorrentsChain:
            pass

        monkeypatch.setattr(plugin_module, "TorrentsChain", _OldTorrentsChain)
        monkeypatch.setattr(plugin_module.logger, "warning", warnings.append)
        monkeypatch.setattr(SubscribeAssistantEnhanced, "_site_cache_candidate_helper_warned", False)

        first = SubscribeAssistantEnhanced._site_cache_candidates(SimpleNamespace(id=1), allow_title_match=True)
        second = SubscribeAssistantEnhanced._site_cache_candidates(SimpleNamespace(id=1), allow_title_match=True)

        assert first == []
        assert second == []
        assert len(warnings) == 1
        assert "缺少站点缓存候选读取能力" in warnings[0]

    def test_site_cache_candidates_delegates_to_main_helper(self, monkeypatch):
        """主程序 helper 存在时，插件只透传订阅和参数，不自行读取或刷新缓存。"""
        calls = []

        class _TorrentsChain:
            def get_subscribe_cache_candidates(self, subscribe, **kwargs):
                calls.append((subscribe, kwargs))
                return ["ctx"]

        subscribe = SimpleNamespace(id=1)
        monkeypatch.setattr(plugin_module, "TorrentsChain", _TorrentsChain)

        result = SubscribeAssistantEnhanced._site_cache_candidates(subscribe, allow_title_match=True)

        assert result == ["ctx"]
        assert calls == [(subscribe, {"allow_title_match": True})]

    def test_torrent_exists_returns_true_when_any_downloader_contains_hash(self):
        """跨下载器查询任一命中 hash 时返回 True。"""
        plugin = SubscribeAssistantEnhanced()
        found = SimpleNamespace(instance=MagicMock())
        absent = SimpleNamespace(instance=MagicMock())
        found.instance.get_torrents.return_value = ([{"hash": "abc"}], False)
        absent.instance.get_torrents.return_value = ([], False)
        plugin._downloader_helper = MagicMock()
        plugin._downloader_helper.get_services.return_value = {
            "下载器A": absent,
            "下载器B": found,
        }

        assert plugin._torrent_exists("abc") is True

    def test_torrent_exists_returns_false_when_all_downloaders_confirm_absent(self):
        """全部下载器查询成功且均无 hash 时返回 False。"""
        plugin = SubscribeAssistantEnhanced()
        service = SimpleNamespace(instance=MagicMock())
        service.instance.get_torrents.return_value = ([], False)
        plugin._downloader_helper = MagicMock()
        plugin._downloader_helper.get_services.return_value = {"下载器A": service}

        assert plugin._torrent_exists("abc") is False

    def test_torrent_exists_returns_none_when_absent_result_includes_query_failure(self):
        """未命中 hash 且任一下载器查询失败时返回 None，不能误判为不存在。"""
        plugin = SubscribeAssistantEnhanced()
        failed = SimpleNamespace(instance=MagicMock())
        absent = SimpleNamespace(instance=MagicMock())
        failed.instance.get_torrents.return_value = ([], True)
        absent.instance.get_torrents.return_value = ([], False)
        plugin._downloader_helper = MagicMock()
        plugin._downloader_helper.get_services.return_value = {
            "下载器A": failed,
            "下载器B": absent,
        }

        assert plugin._torrent_exists("abc") is None

    def test_detect_existing_episodes_returns_existing_side_of_coverage_tuple(self):
        """媒体库已有集检测只暴露主程序缺集探测返回的已存在集。"""
        plugin = SubscribeAssistantEnhanced()
        plugin._detect_episode_coverage = MagicMock(return_value=([1, 2], [3]))

        assert plugin._detect_existing_episodes(SimpleNamespace(id=1)) == [1, 2]

    def test_detect_backfill_episodes_includes_note_below_current_start(self):
        """洗版回填候选合并 note 与媒体库已有集，保留 start_episode 前的历史下载记录。"""
        plugin = SubscribeAssistantEnhanced()
        plugin._detect_existing_episodes = MagicMock(return_value=[2, 3, 4])
        subscribe = SimpleNamespace(
            id=1,
            start_episode=2,
            total_episode=4,
            note=[1, "2", 3, 4, 5, 0, -1, "x"],
        )

        assert plugin._detect_backfill_episodes(subscribe) == [1, 2, 3, 4]

    def test_detect_backfill_episodes_ignores_candidates_when_total_is_invalid(self):
        """总集数异常时不回填，避免 note 或媒体库探测结果越过订阅目标边界。"""
        plugin = SubscribeAssistantEnhanced()
        plugin._detect_existing_episodes = MagicMock(return_value=[1, 2])
        subscribe = SimpleNamespace(
            id=1,
            start_episode=1,
            total_episode="unknown",
            note=[1, "2"],
        )

        assert plugin._detect_backfill_episodes(subscribe) == []

    def test_downloader_torrent_present_distinguishes_absent_and_unknown(self):
        """手动删种监听需要区分确删、仍存在和下载器不可判定。"""
        plugin = SubscribeAssistantEnhanced()
        service = SimpleNamespace(instance=MagicMock())
        plugin._downloader_helper = MagicMock()
        plugin._downloader_helper.get_service.return_value = service
        service.instance.get_torrents.return_value = ([], False)

        assert plugin._downloader_torrent_present("qb", "hash") is False

        service.instance.get_torrents.return_value = ([{"hash": "hash"}], False)
        assert plugin._downloader_torrent_present("qb", "hash") is True

        service.instance.get_torrents.return_value = ([], True)
        assert plugin._downloader_torrent_present("qb", "hash") is None

    def test_locate_other_downloader_torrent_covers_found_absent_and_unknown(self):
        """跨下载器探测应跳过原下载器，区分命中、均不存在和查询失败。"""
        plugin = SubscribeAssistantEnhanced()
        assert plugin._locate_other_downloader_torrent("qb", "h1") == ("absent", None, None)

        qb = SimpleNamespace(type="qbittorrent", instance=MagicMock())
        tr = SimpleNamespace(type="transmission", instance=MagicMock())
        plugin._downloader_helper = MagicMock()
        plugin._downloader_helper.get_services.return_value = {}
        assert plugin._locate_other_downloader_torrent("qb", "h1") == ("absent", None, None)

        # 其他下载器命中已完成种子
        plugin._downloader_helper.get_services.return_value = {"qb": qb, "tr": tr}
        tr.instance.get_torrents.return_value = (
            [SimpleNamespace(hashString="h1", percent_done=1.0, status="seeding", tracker_stats=[], labels=[])],
            False,
        )
        status, matched_dl, info = plugin._locate_other_downloader_torrent("qb", "h1")
        assert status == "found"
        assert matched_dl == "tr"
        assert info.hash == "h1"
        assert info.completed is True
        qb.instance.get_torrents.assert_not_called()

        # 其他下载器均可达且无此种子
        tr.instance.get_torrents.return_value = ([], False)
        assert plugin._locate_other_downloader_torrent("qb", "h1") == ("absent", None, None)

        # 其他下载器返回错误标志
        tr.instance.get_torrents.return_value = ([], True)
        assert plugin._locate_other_downloader_torrent("qb", "h1") == ("unknown", None, None)

        # 其他下载器抛出异常或实例缺失
        tr.instance.get_torrents.side_effect = RuntimeError("timeout")
        assert plugin._locate_other_downloader_torrent("qb", "h1") == ("unknown", None, None)

        plugin._downloader_helper.get_services.return_value = {
            "qb": qb,
            "tr": SimpleNamespace(type="transmission", instance=None),
        }
        assert plugin._locate_other_downloader_torrent("qb", "h1") == ("unknown", None, None)

    def test_fetch_downloader_torrent_maps_download_item(self):
        """下载器返回种子时应转换为统一 TorrentInfo，供超时巡检判断进度。"""
        plugin = SubscribeAssistantEnhanced()
        service = SimpleNamespace(type="qbittorrent", instance=MagicMock())
        service.instance.get_torrents.return_value = ([{"hash": "abc", "state": "uploading", "progress": 1.0}], False)
        plugin._downloader_helper = MagicMock()
        plugin._downloader_helper.get_service.return_value = service

        info = plugin._fetch_downloader_torrent("qb", "abc")

        assert info.hash == "abc"
        assert info.completed is True

    def test_delete_downloader_torrent_delegates_delete_with_files(self):
        """删除巡检确认需要删种时，应要求下载器同时删除源文件。"""
        plugin = SubscribeAssistantEnhanced()
        service = SimpleNamespace(instance=MagicMock())
        plugin._downloader_helper = MagicMock()
        plugin._downloader_helper.get_service.return_value = service

        plugin._delete_downloader_torrent("qb", "abc")

        service.instance.delete_torrents.assert_called_once_with(delete_file=True, ids="abc")

    def test_delete_media_file_uses_storage_chain_fileitem(self):
        """订阅清理删除旧媒体文件时经 storage_chain 统一执行。"""
        plugin = SubscribeAssistantEnhanced()
        plugin._storage_chain = MagicMock()
        plugin._storage_chain.delete_media_file.return_value = True

        assert plugin._delete_media_file({"path": "/media/old.mkv", "type": "file"}) is True
        assert plugin._storage_chain.delete_media_file.call_args.args[0].path == "/media/old.mkv"

    def test_get_subscribe_image_prefers_backdrop_then_poster(self):
        """订阅通知图片优先背景图，缺失时回退海报图。"""
        assert SubscribeAssistantEnhanced._get_subscribe_image(
            SimpleNamespace(backdrop="https://img/original/back.jpg", poster="https://img/original/poster.jpg")
        ) == "https://img/w500/back.jpg"
        assert SubscribeAssistantEnhanced._get_subscribe_image(
            SimpleNamespace(backdrop="", poster="https://img/original/poster.jpg")
        ) == "https://img/w500/poster.jpg"
        assert SubscribeAssistantEnhanced._get_subscribe_image(SimpleNamespace(backdrop="", poster="")) == ""


class TestEventRegistration:
    """事件注册机制：handler 必须在插件类上、且被装饰器注册进 eventmanager。"""

    def test_handlers_defined_on_plugin_class(self):
        """handler 须为插件类方法（qualname 首段=类名），否则主程序分发拿不到运行实例。"""
        for name in _EVENT_HANDLERS:
            method = getattr(SubscribeAssistantEnhanced, name, None)
            assert method is not None, f"缺少事件处理器 {name}"
            assert method.__qualname__.split(".")[0] == "SubscribeAssistantEnhanced"

    def test_handlers_registered_in_eventmanager(self):
        """装饰器在导入期把 handler 注册进 eventmanager（按 module.Class.method 标识）。"""
        identifiers = {h["handler_identifier"] for h in eventmanager.visualize_handlers()}
        for name in ("on_subscribe_added", "on_episodes_refresh", "on_resource_download",
                     "on_resource_submit", "on_transfer_intercept", "on_plugin_action",
                     "on_plugin_data_reset"):
            assert any(f"SubscribeAssistantEnhanced.{name}" in ident for ident in identifiers), \
                f"事件处理器 {name} 未注册到 eventmanager"

    def test_plugin_class_event_handlers_delegate_to_event_proxy(self):
        """插件类事件入口必须转发到 EventProxy，保持主程序分发与业务逻辑解耦。"""
        handlers = (
            "on_completion_check", "on_episodes_refresh", "on_subscribe_added",
            "on_subscribe_modified", "on_subscribe_complete", "on_download_added",
            "on_resource_selection", "on_resource_download", "on_resource_submit",
            "on_transfer_intercept", "on_plugin_action",
        )
        plugin = SubscribeAssistantEnhanced()
        plugin._event_proxy = MagicMock()
        event = object()

        for name in handlers:
            getattr(plugin, name)(event)

        for name in handlers:
            getattr(plugin._event_proxy, name).assert_called_once_with(event)

    def test_plugin_data_reset_event_runs_pre_clear_recovery(self, monkeypatch):
        """主程序清空插件数据前会调用现有任务重置逻辑恢复订阅状态。"""
        plugin = SubscribeAssistantEnhanced()
        reset_task_data = MagicMock()
        monkeypatch.setattr(plugin, "_reset_task_data", reset_task_data)
        plugin._event_proxy = MagicMock()
        event = Event(
            ChainEventType.PluginDataReset,
            PluginDataResetEventData(plugin_id="SubscribeAssistantEnhanced", reset_data=True),
        )

        plugin.on_plugin_data_reset(event)

        reset_task_data.assert_called_once_with()
        plugin._event_proxy.assert_not_called()

    def test_plugin_data_reset_event_ignores_other_plugins(self, monkeypatch):
        """只处理自身插件数据重置事件，避免其他插件重置时误清本插件任务。"""
        plugin = SubscribeAssistantEnhanced()
        reset_task_data = MagicMock()
        monkeypatch.setattr(plugin, "_reset_task_data", reset_task_data)
        event = Event(
            ChainEventType.PluginDataReset,
            PluginDataResetEventData(plugin_id="OtherPlugin", reset_data=True),
        )

        plugin.on_plugin_data_reset(event)

        reset_task_data.assert_not_called()

    def test_plugin_data_reset_event_notifies_recovery_summary_when_notify_enabled(self, monkeypatch):
        """重置前恢复了待定/暂停状态时，按通知开关推送汇总。"""
        summary = "已将 1 个待定订阅恢复为启用：待定剧 S1\n已将 1 个自动暂停订阅恢复为启用：暂停剧 S2"
        plugin = SubscribeAssistantEnhanced()
        plugin._config = PluginConfig({"notify": True})
        lifecycle = MagicMock()
        lifecycle.restore_owned_states_before_reset.return_value = LifecycleResult(
            changed=True,
            state="R",
            message=summary,
        )
        plugin._modules = {"lifecycle": lifecycle}
        plugin._notify_subscribe = MagicMock()
        saved = {}
        monkeypatch.setattr(plugin, "save_data", lambda key, value: saved.__setitem__(key, value))

        plugin.on_plugin_data_reset(Event(
            ChainEventType.PluginDataReset,
            PluginDataResetEventData(plugin_id="SubscribeAssistantEnhanced", reset_data=True),
        ))

        lifecycle.restore_owned_states_before_reset.assert_called_once_with()
        plugin._notify_subscribe.assert_called_once()
        kwargs = plugin._notify_subscribe.call_args.kwargs
        assert plugin._notify_subscribe.call_args.args[0] == "订阅助手数据重置前已恢复订阅状态"
        assert "已将 1 个待定订阅恢复为启用：待定剧 S1" in kwargs["text"]
        assert "已将 1 个自动暂停订阅恢复为启用：暂停剧 S2" in kwargs["text"]
        assert set(saved) == {
            "subscribes", "torrents", "blocks", "releases", "snapshots",
            "deletes", "volatility", "site_evidence",
            "subscription_cleanup_histories",
        }

    def test_plugin_data_reset_event_logs_without_notify_when_nothing_recovered(self, monkeypatch):
        """重置前没有恢复任何状态时只记录日志，不发送通知。"""
        plugin = SubscribeAssistantEnhanced()
        plugin._config = PluginConfig({"notify": True})
        lifecycle = MagicMock()
        lifecycle.restore_owned_states_before_reset.return_value = LifecycleResult()
        plugin._modules = {"lifecycle": lifecycle}
        plugin._notify_subscribe = MagicMock()
        logger_info = MagicMock()
        monkeypatch.setattr(plugin_module.logger, "info", logger_info)
        monkeypatch.setattr(plugin, "save_data", lambda key, value: None)

        plugin.on_plugin_data_reset(Event(
            ChainEventType.PluginDataReset,
            PluginDataResetEventData(plugin_id="SubscribeAssistantEnhanced", reset_data=True),
        ))

        lifecycle.restore_owned_states_before_reset.assert_called_once_with()
        plugin._notify_subscribe.assert_not_called()
        assert any("未发现需要恢复的订阅状态" in call.args[0] for call in logger_info.call_args_list)

    def test_plugin_data_reset_stops_paused_probe_coordinator(self, monkeypatch):
        """重置任务数据前先失效待执行 probe Timer。"""
        plugin = SubscribeAssistantEnhanced()
        plugin._config = PluginConfig({})
        coordinator = MagicMock()
        plugin._paused_probe_coordinator = coordinator
        lifecycle = MagicMock()
        lifecycle.restore_owned_states_before_reset.return_value = LifecycleResult()
        plugin._modules = {"lifecycle": lifecycle}
        monkeypatch.setattr(plugin, "save_data", lambda key, value: None)

        plugin._reset_task_data()

        coordinator.stop.assert_called_once_with()
        lifecycle.restore_owned_states_before_reset.assert_called_once_with()

    def test_stop_service_stops_paused_probe_coordinator(self):
        """插件停止或热重载时取消待执行 probe Timer。"""
        plugin = SubscribeAssistantEnhanced()
        coordinator = MagicMock()
        plugin._paused_probe_coordinator = coordinator

        plugin.stop_service()

        coordinator.stop.assert_called_once_with()
        assert plugin._paused_probe_coordinator is None

    def test_initial_pending_search_uses_timer_without_waiting(self, monkeypatch):
        """新增待定补搜只安排 Timer；测试显式触发回调，不等待真实延迟。"""
        timers = []

        class FakeTimer:
            def __init__(self, delay, callback):
                self.delay = delay
                self.callback = callback
                self.started = False
                timers.append(self)

            def start(self):
                self.started = True

        monkeypatch.setattr(plugin_module.random, "uniform", lambda _start, _end: 3.25)
        monkeypatch.setattr(plugin_module.threading, "Timer", FakeTimer)
        plugin = SubscribeAssistantEnhanced()
        plugin._subscribe_chain = MagicMock()
        subscribe = SimpleNamespace(id=42, name="测试剧", season=1)

        delay = plugin._schedule_initial_pending_search(subscribe)

        assert delay == 195
        assert timers[0].delay == 195
        assert timers[0].started is True
        plugin._subscribe_chain.search.assert_not_called()

        timers[0].callback()

        plugin._subscribe_chain.search.assert_called_once_with(sid=42)


class TestScheduler:
    """get_service 按域开关声明定时任务。"""

    def test_get_service_declares_jobs_by_domain(self):
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({
            "enabled": True,
            "download_monitor_enabled": True,
            "best_version_type": "all",
        })
        services = plugin.get_service()
        ids = {s["id"] for s in services}
        assert any(i.endswith("_download") for i in ids)
        assert any(i.endswith("_best_version") for i in ids)
        for service in services:
            assert callable(service["func"])
            assert service.get("trigger")

    def test_service_names_do_not_repeat_provider_prefix(self):
        """任务名称只描述动作；提供者列已经展示插件名，不再重复订阅助手前缀。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({
            "enabled": True,
            "download_monitor_enabled": True,
            "verify_enabled": True,
            "pause_enhanced_enabled": True,
            "best_version_type": "tv",
        })
        services = plugin.get_service()
        names = [service["name"] for service in services]
        assert len(services) == 5
        assert "下载任务检查" in names
        assert "洗版订阅检查" in names
        assert "下载超时检查" not in names
        assert "洗版完成检查" not in names
        assert "通用巡检" in names
        assert "自动纠错" in names
        assert "完成后自验证" not in names
        assert "无下载处理" not in names
        assert "删除记录清理" not in names
        assert all(not name.startswith("订阅助手-") for name in names)

    def test_disabled_domains_keep_only_meta_check_scheduled(self):
        """业务域关闭时仍保留元数据检查和统一的通用巡检。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({
            "enabled": True,
            "download_monitor_enabled": False,
            "pending_download_enabled": False,
            "verify_enabled": False,
            "pause_enhanced_enabled": False,
        })
        assert {service["id"] for service in plugin.get_service()} == {
            "SubscribeAssistantEnhanced_meta_check",
            "SubscribeAssistantEnhanced_common_check",
        }

    def test_pending_download_registers_download_check_service(self):
        """只开启下载待定时也要注册下载任务检查，用于释放下载待定。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({
            "enabled": True,
            "download_monitor_enabled": False,
            "pending_download_enabled": True,
        })

        service_ids = {service["id"] for service in plugin.get_service()}
        assert "SubscribeAssistantEnhanced_download" in service_ids

    def test_verify_service_uses_configured_hour_interval(self):
        """完成后验证服务必须使用唯一公开的小时级周期配置。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({"enabled": True, "verify_enabled": True, "verify_interval_hours": 6})
        service = next(item for item in plugin.get_service()
                       if item["id"].endswith("_verify"))
        assert service["kwargs"] == {"hours": 6}

    def test_run_download_timeout_check_delegates_to_monitor_with_cleanup(self):
        """下载任务定时入口应把清理服务传给监控模块。"""
        plugin = SubscribeAssistantEnhanced()
        monitor = MagicMock()
        cleanup = MagicMock()
        plugin._config = SimpleNamespace(download_monitor_enabled=True)
        plugin._modules = {"download_monitor": monitor, "torrent_cleanup": cleanup}

        plugin.run_download_timeout_check()

        monitor.run_timeout_check.assert_called_once_with(cleanup)

    def test_run_download_timeout_check_pending_only_omits_cleanup(self):
        """只开启下载待定时，下载任务检查不得拿到删种善后服务。"""
        plugin = SubscribeAssistantEnhanced()
        monitor = MagicMock()
        cleanup = MagicMock()
        plugin._config = SimpleNamespace(download_monitor_enabled=False)
        plugin._modules = {"download_monitor": monitor, "torrent_cleanup": cleanup}

        plugin.run_download_timeout_check()

        monitor.run_timeout_check.assert_called_once_with(None)

    def test_run_completion_verify_delegates_to_verifier(self):
        """完成后验证定时入口应触发 verifier 全量巡检。"""
        plugin = SubscribeAssistantEnhanced()
        verifier = MagicMock()
        plugin._modules = {"verifier": verifier}

        plugin.run_completion_verify()

        verifier.verify_all.assert_called_once_with()

    def test_run_cleanup_wrappers_delegate_to_owned_modules(self):
        """各类清理定时入口只调用对应模块，清理策略由模块内部维护。"""
        plugin = SubscribeAssistantEnhanced()
        verifier = MagicMock()
        subscription_cleanup = MagicMock()
        deletes_store = MagicMock()
        verifier.cleanup_expired.return_value = 2
        subscription_cleanup.cleanup_expired_clear_histories.return_value = 3
        deletes_store.cleanup_expired.return_value = 4
        plugin._config = SimpleNamespace(delete_record_retention_hours=72)
        plugin._modules = {
            "verifier": verifier,
            "subscription_cleanup": subscription_cleanup,
            "deletes_store": deletes_store,
        }

        plugin.run_completion_snapshot_cleanup()
        plugin.run_subscription_cleanup_expired()
        plugin.run_deletes_cleanup()

        verifier.cleanup_expired.assert_called_once_with()
        subscription_cleanup.cleanup_expired_clear_histories.assert_called_once_with()
        deletes_store.cleanup_expired.assert_called_once_with(72)

    def test_send_download_file_deleted_emits_event(self, monkeypatch):
        """订阅清理删除旧下载时必须通知主程序移除下载历史。"""
        send_event = MagicMock()
        monkeypatch.setattr(plugin_module.eventmanager, "send_event", send_event)
        plugin = SubscribeAssistantEnhanced()

        plugin._send_download_file_deleted("src", "hash")

        send_event.assert_called_once_with(EventType.DownloadFileDeleted, {"src": "src", "hash": "hash"})


class TestSubscribeFromSource:
    """origin/source 解析：仅 ``Subscribe|<json>`` 前缀被解析，其余安全跳过。"""

    class _Oper:
        """最小 subscribe_oper 桩：按 id 返回标记对象。"""
        def get(self, sid):
            return {"resolved_id": sid}

    def test_valid_source_resolves(self):
        sub_dict, sub = subscribe_from_source('Subscribe|{"id": 7}', self._Oper())
        assert sub_dict == {"id": 7}
        assert sub == {"resolved_id": 7}

    def test_wrong_prefix_returns_none(self):
        assert subscribe_from_source('Manual|{"id": 7}', self._Oper()) == (None, None)

    def test_no_pipe_returns_none(self):
        assert subscribe_from_source("Subscribe", self._Oper()) == (None, None)

    def test_bad_json_returns_none(self):
        assert subscribe_from_source("Subscribe|not-json", self._Oper()) == (None, None)


class TestIssue504And505EntryBehavior:
    """Issue #504（空名称巡检隔离与 V2 完成快照启动迁移）与 Issue #505（洗版保存路径校验注入）。"""

    def test_recognize_mediainfo_handles_empty_name_and_builder_exception(self, monkeypatch):
        """空名称或构造 MetaInfo 异常时 _recognize_mediainfo 返回 None 且不抛异常。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.chain = SimpleNamespace(recognize_media=MagicMock())
        bad_sub = SimpleNamespace(
            id=1, name=None, year=None, season=1, type="电视剧",
            media_source=None, media_id=None, episode_group=None,
        )

        assert plugin._recognize_mediainfo(bad_sub) is None
        plugin.chain.recognize_media.assert_not_called()

        monkeypatch.setattr(
            plugin_module,
            "build_subscribe_meta",
            MagicMock(side_effect=RuntimeError("meta broken")),
        )
        normal_sub = SimpleNamespace(
            id=2, name="正常剧", year="2026", season=1, type="电视剧",
            media_source="themoviedb", media_id="100", episode_group=None,
        )
        assert plugin._recognize_mediainfo(normal_sub) is None

    def test_periodic_checks_skip_empty_name_subscription_and_continue(self):
        """空名称/缺身份订阅排在正常订阅之前时，无下载、元数据、洗版三类巡检均继续处理后续正常订阅。"""
        broken = SimpleNamespace(
            id=1, name=None, year=None, season=1, type="电视剧", state="R",
            media_source=None, media_id=None, episode_group=None,
            best_version=1, best_version_full=1, total_episode=12, lack_episode=0,
            username="tester", date="2025-01-01 00:00:00", last_update=None,
            backdrop="", poster="",
        )
        normal = SimpleNamespace(
            id=2, name="正常剧", year="2026", season=1, type="电视剧", state="R",
            media_source="themoviedb", media_id="200", episode_group=None,
            best_version=1, best_version_full=1, total_episode=12, lack_episode=0,
            username="tester", date="2025-01-01 00:00:00", last_update=None,
            backdrop="", poster="",
            to_dict=lambda: {"id": 2, "name": "正常剧"},
        )
        fake_media = SimpleNamespace(
            title_year="正常剧 (2026)",
            vote_average=8.0,
            type=SimpleNamespace(value="电视剧"),
            get_message_image=lambda: None,
        )

        # 1) run_no_download_check
        plugin = SubscribeAssistantEnhanced()
        plugin._config = PluginConfig({"enabled": True, "notify": False})
        plugin._subscribe_oper = MagicMock()
        plugin._subscribe_oper.list.return_value = [broken, normal]
        plugin._subscribe_history_oper = MagicMock()
        plugin._task_manager = MagicMock()
        plugin.chain = SimpleNamespace(recognize_media=MagicMock(return_value=fake_media))
        policy = MagicMock()
        policy.evaluate_detail.return_value = SimpleNamespace(action="delete", reason="超期无下载")
        plugin._modules = {"no_download_policy": policy, "lifecycle": MagicMock()}

        plugin.run_no_download_check()

        policy.evaluate_detail.assert_called_once()
        assert policy.evaluate_detail.call_args.args[0] is normal
        plugin._subscribe_oper.delete.assert_called_once_with(2)

        # 2) run_meta_check
        plugin_meta = SubscribeAssistantEnhanced()
        plugin_meta.init_plugin({"enabled": True, "notify": False})
        plugin_meta._subscribe_oper = MagicMock()
        plugin_meta._subscribe_oper.list.return_value = [broken, normal]
        plugin_meta.chain = SimpleNamespace(recognize_media=MagicMock(return_value=fake_media))
        recognized_ids = []
        orig_recognize = plugin_meta._recognize_mediainfo

        def spy_recognize(sub):
            res = orig_recognize(sub)
            if res is not None:
                recognized_ids.append(sub.id)
            return res

        plugin_meta._recognize_mediainfo = spy_recognize
        plugin_meta.run_meta_check()
        assert recognized_ids == [2]

        # 3) run_best_version_check
        plugin_bv = SubscribeAssistantEnhanced()
        plugin_bv._config = PluginConfig({
            "enabled": True,
            "notify": False,
            "best_version_type": "all",
            "best_version_tv_remaining_days": 7,
        })
        plugin_bv._subscribe_oper = MagicMock()
        plugin_bv._subscribe_oper.list.return_value = [broken, normal]
        plugin_bv._task_manager = MagicMock()
        plugin_bv._task_manager.read.return_value = {}
        plugin_bv._best_version_overdue = MagicMock(return_value=True)
        plugin_bv.chain = SimpleNamespace(recognize_media=MagicMock(return_value=fake_media))
        priority = MagicMock()
        plugin_bv._modules = {"priority_manager": priority, "converter": MagicMock()}

        plugin_bv.run_best_version_check()

        priority.mark_full_best_version_complete.assert_called_once_with(normal)

    def test_init_plugin_migrates_legacy_completion_snapshots_and_logs(self, monkeypatch):
        """启动初始化时自动迁移 V2 完成快照并记录 info 日志。"""
        info_logs = []
        monkeypatch.setattr(plugin_module.logger, "info", info_logs.append)
        plugin = SubscribeAssistantEnhanced()
        plugin.save_data("snapshots", {"list": [{
            "tmdbid": 555,
            "season": 1,
            "episode_group_id": None,
            "total_at_completion": 10,
            "completed_at": 1000.0,
            "subscribe_config": {"name": "启动迁移剧", "tmdbid": 555},
        }]})

        plugin.init_plugin({})

        snaps = plugin.get_data("snapshots")["list"]
        assert snaps[0]["media_source"] == "themoviedb"
        assert snaps[0]["media_id"] == "555"
        assert "tmdbid" not in snaps[0]
        assert snaps[0]["subscribe_config"]["media_id"] == "555"
        assert "tmdbid" not in snaps[0]["subscribe_config"]
        assert any("已迁移 1 条 V2 完成快照的媒体身份" in msg for msg in info_logs)

    def test_resolve_best_version_save_path_validates_and_downgrades_on_error(self, monkeypatch):
        """保存路径解析：空白返回 None，合法值走主程序校验规范化，失败或异常记告警并降级返回 None。"""
        warnings = []
        validator = MagicMock(
            side_effect=[
                "/downloads/norm",
                ValueError("不在允许目录"),
                RuntimeError("目录配置读取失败"),
            ]
        )
        monkeypatch.setattr(plugin_module, "validate_download_save_path", validator)
        monkeypatch.setattr(plugin_module.logger, "warning", warnings.append)

        plugin = SubscribeAssistantEnhanced()

        assert plugin._resolve_best_version_save_path("   ", "电影洗版") is None
        validator.assert_not_called()

        assert plugin._resolve_best_version_save_path("  电影洗版目录  ", "电影洗版") == "/downloads/norm"
        validator.assert_called_once_with("电影洗版目录")

        assert plugin._resolve_best_version_save_path("/bad/path", "剧集洗版") is None
        assert plugin._resolve_best_version_save_path("/broken/storage", "分集转全集洗版") is None
        assert len(warnings) == 2
        assert "剧集洗版" in warnings[0]
        assert "/bad/path" in warnings[0]
        assert "不在允许目录" in warnings[0]
        assert "分集转全集洗版" in warnings[1]
        assert "/broken/storage" in warnings[1]
        assert "目录配置读取失败" in warnings[1]

    def test_format_subscribe_desc_falls_back_to_format_subscribe_on_empty_title(self):
        """mediainfo 缺失或 title_year 为空时，_format_subscribe_desc 回退 format_subscribe 避免输出 None。"""
        plugin = SubscribeAssistantEnhanced()
        empty_sub = SimpleNamespace(name=None, season=1)
        blank_sub = SimpleNamespace(name="   ", season=None)

        assert plugin._format_subscribe_desc(empty_sub, mediainfo=None) == "未命名订阅 S1"
        assert plugin._format_subscribe_desc(blank_sub, mediainfo=SimpleNamespace(title_year="  ")) == "未命名订阅"
        assert plugin._format_subscribe_desc(
            empty_sub,
            mediainfo=SimpleNamespace(title_year="正常剧 (2026)"),
        ) == "正常剧 (2026) S1"

    def test_init_plugin_injects_best_version_save_paths_into_orchestrator_and_converter(self):
        """init_plugin 应将电影/剧集洗版保存路径与校验函数注入 orchestrator 与 converter。"""
        plugin = SubscribeAssistantEnhanced()
        plugin.init_plugin({
            "best_version_movie_save_path": "  /downloads/best_movie  ",
            "best_version_tv_save_path": "  /downloads/best_tv  ",
        })

        orchestrator = plugin._modules["orchestrator"]
        converter = plugin._modules["converter"]
        assert orchestrator._movie_save_path == "/downloads/best_movie"
        assert orchestrator._tv_save_path == "/downloads/best_tv"
        assert orchestrator._resolve_save_path_fn == plugin._resolve_best_version_save_path
        assert converter._tv_save_path == "/downloads/best_tv"
        assert converter._resolve_save_path_fn == plugin._resolve_best_version_save_path

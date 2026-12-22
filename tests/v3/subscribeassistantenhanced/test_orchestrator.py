"""best_version/orchestrator.py 洗版编排单测。"""
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec

from app.application.subscription.contract import (
    SubscriptionIdentity,
    SubscriptionPatch,
    SubscriptionWritePort,
)
from app.schemas.types import MediaType

from app.plugins.subscribeassistantenhanced.best_version.orchestrator import BestVersionOrchestrator
from app.plugins.subscribeassistantenhanced.best_version.priority import PriorityManager


def _mediainfo():
    """构造洗版通知需要的媒体信息替身。"""
    return SimpleNamespace(
        media_source="themoviedb",
        media_id="100",
        episode_group=None,
        title="测试剧",
        year="2026",
        type=SimpleNamespace(value="电视剧"),
        overview="测试简介",
        vote_average=8.8,
        get_poster_image=lambda: "poster.jpg",
        get_backdrop_image=lambda: "backdrop.jpg",
        get_message_image=lambda: "poster.jpg",
        to_dict=lambda: {"title": "测试剧"},
    )


def _sub(ep_priority=None, episode_group=None, **kwargs):
    defaults = dict(
        id=1, name="测试剧", media_source="themoviedb", media_id="100", season=1,
        episode_priority=ep_priority or {}, current_priority=0,
        episode_group=episode_group,
        save_path="/media", sites="site1", filter="rule1", filter_groups=["group1"],
        best_version=1, best_version_full=1, type="电视剧",
        start_episode=1, total_episode=12, lack_episode=0, username="tester",
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _writer(result=(5, "")):
    """构造符合正式订阅新增端口的测试替身。"""
    writer = create_autospec(SubscriptionWritePort, instance=True)
    writer.add.return_value = result
    return writer


class TestBuildPayload:

    def test_preserves_episode_group(self):
        """payload 保留 episode_group。"""
        orch = BestVersionOrchestrator(priority_manager=MagicMock(spec=PriorityManager))
        payload = orch.build_payload(_sub(episode_group="eg-abc"))
        assert payload["episode_group"] == "eg-abc"
        assert payload["best_version"] == 1
        assert payload["manual_total_episode"] == 0

    def test_includes_subscribe_fields(self):
        orch = BestVersionOrchestrator(priority_manager=MagicMock(spec=PriorityManager))
        payload = orch.build_payload(_sub())
        assert "name" in payload
        assert payload["media_source"] == "themoviedb"
        assert payload["media_id"] == "100"
        assert "tmdbid" not in payload
        assert "season" in payload
        assert "save_path" in payload
        assert payload["filter"] == "rule1"
        assert payload["filter_groups"] == ["group1"]

    def test_no_episode_group(self):
        orch = BestVersionOrchestrator(priority_manager=MagicMock(spec=PriorityManager))
        payload = orch.build_payload(_sub(episode_group=None))
        assert "episode_group" not in payload or payload.get("episode_group") is None


class TestModeLabel:
    """洗版模式标签只描述真实洗版订阅。"""

    def test_non_best_version_returns_empty_label(self):
        """普通订阅不是洗版形态，标签应为空避免日志误标。"""
        assert BestVersionOrchestrator._mode_label(_sub(best_version=0)) == ""

    def test_episode_and_full_best_version_labels(self):
        """真正洗版和分集洗版使用不同标签。"""
        assert BestVersionOrchestrator._mode_label(_sub(best_version=1, best_version_full=0)) == "分集洗版"
        assert BestVersionOrchestrator._mode_label(_sub(best_version=1, best_version_full=1)) == "洗版"

    def test_movie_best_version_uses_wash_label(self):
        """电影洗版使用真正洗版标签，不使用剧集分集洗版标签。"""
        assert BestVersionOrchestrator._mode_label(
            _sub(type=MediaType.MOVIE, best_version=1, best_version_full=0)
        ) == "洗版"


class TestStartBestVersion:
    """订阅完成后按洗版类型自动创建洗版订阅。"""

    def _orch(self, writer, best_version_type="all", related_downloads_fn=None):
        """构造带自动洗版类型范围的编排器。"""
        return BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer, best_version_type=best_version_type,
            related_downloads_fn=related_downloads_fn)

    def test_creates_best_version_when_type_enabled(self):
        """创建洗版订阅成功时应由正式 writer 持久化并发送订阅通知。"""
        writer = _writer()
        notify = MagicMock()
        orch = BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer,
            best_version_type="all",
            notify_fn=notify,
        )
        sub = _sub(best_version=0, season=1, save_path="/m", sites="s",
                   filter="r", filter_groups=["g1"], episode_group=None)
        sid = orch.start_best_version(sub, mediainfo=_mediainfo())

        assert sid == 5
        notify.assert_called_once()
        assert notify.call_args.args[0].endswith("已添加洗版订阅")
        assert "reason" not in notify.call_args.kwargs
        assert notify.call_args.kwargs["user"] == "tester"
        _args, kwargs = writer.add.call_args
        identity = kwargs["identity"]
        patch = kwargs["payload"]
        assert isinstance(identity, SubscriptionIdentity)
        assert identity.media_id == "100"
        assert isinstance(patch, SubscriptionPatch)
        payload = patch.to_payload()
        assert payload["best_version"] == 1 and payload["season"] == 1
        assert payload["best_version_full"] == 1
        assert payload["manual_total_episode"] == 0
        assert payload["filter"] == "r"
        assert payload["filter_groups"] == ["g1"]

    def test_uses_subscription_writer_contract(self):
        """自动洗版应通过正式 writer 传递明确身份和字段补丁。"""
        writer = _writer()

        assert self._orch(writer).start_best_version(_sub(best_version=0), _mediainfo()) == 5

        writer.add.assert_called_once()
        _args, kwargs = writer.add.call_args
        assert set(kwargs) >= {"identity", "payload", "username"}
        assert isinstance(kwargs["identity"], SubscriptionIdentity)
        assert isinstance(kwargs["payload"], SubscriptionPatch)

    def test_create_failure_notifies_error_and_image(self):
        """自动创建洗版订阅失败时应推送主程序返回的错误原因。"""
        writer = _writer((None, "订阅已存在"))
        notify = MagicMock()
        orch = BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer,
            best_version_type="all",
            notify_fn=notify,
        )
        sub = _sub(best_version=0)

        sid = orch.start_best_version(sub, mediainfo=_mediainfo())

        assert sid is None
        notify.assert_called_once()
        assert notify.call_args.args[0].endswith("添加洗版订阅失败")
        assert notify.call_args.kwargs["reason"] == "订阅已存在"
        assert "action" not in notify.call_args.kwargs
        assert notify.call_args.kwargs["follow_up"] == "请检查订阅创建错误"
        assert notify.call_args.kwargs["diagnostic"] is True
        assert notify.call_args.kwargs["image"] == "poster.jpg"
        assert notify.call_args.kwargs["user"] == "tester"

    def test_skips_when_already_best_version(self):
        writer = _writer()
        self._orch(writer).start_best_version(_sub(best_version=1), object())
        writer.add.assert_not_called()

    def test_skips_without_mediainfo(self):
        writer = _writer()
        self._orch(writer).start_best_version(_sub(best_version=0), None)
        writer.add.assert_not_called()

    def test_tv_type_skips_movie_subscription(self):
        """剧集洗版范围不应为电影订阅创建洗版。"""
        writer = _writer()
        sub = _sub(best_version=0, type="电影")

        sid = self._orch(writer, best_version_type="tv").start_best_version(sub, object())

        assert sid is None
        writer.add.assert_not_called()

    def test_movie_type_creates_movie_subscription(self):
        """电影洗版范围应为电影订阅创建洗版。"""
        writer = _writer((6, ""))
        sub = _sub(best_version=0, type=MediaType.MOVIE)

        sid = self._orch(writer, best_version_type="movie").start_best_version(sub, _mediainfo())

        assert sid == 6
        writer.add.assert_called_once()
        _args, kwargs = writer.add.call_args
        assert "best_version_full" not in kwargs["payload"].to_payload()

    def test_movie_best_version_inherits_movie_current_priority(self):
        """电影自动洗版应继承普通订阅本次完成资源的优先级。"""
        writer = _writer((6, ""))
        sub = _sub(best_version=0, type=MediaType.MOVIE, current_priority=95)

        sid = self._orch(writer, best_version_type="movie").start_best_version(sub, _mediainfo())

        assert sid == 6
        _args, kwargs = writer.add.call_args
        assert kwargs["payload"].to_payload()["current_priority"] == 95

    def test_movie_best_version_invalid_current_priority_defaults_to_zero(self):
        """电影完成快照里的异常优先级按未建立质量基线处理。"""
        writer = _writer((6, ""))
        sub = _sub(best_version=0, type=MediaType.MOVIE, current_priority="invalid")

        sid = self._orch(writer, best_version_type="movie").start_best_version(sub, _mediainfo())

        assert sid == 6
        _args, kwargs = writer.add.call_args
        assert kwargs["payload"].to_payload()["current_priority"] == 0

    def test_movie_best_version_skips_when_movie_current_priority_is_top(self):
        """电影普通订阅已达顶档时不应再创建洗版订阅，并推送提示。"""
        writer = _writer()
        notify = MagicMock()
        orch = BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer,
            best_version_type="movie",
            notify_fn=notify,
        )
        sub = _sub(best_version=0, type=MediaType.MOVIE, current_priority=100)

        sid = orch.start_best_version(sub, mediainfo=_mediainfo())

        assert sid is None
        writer.add.assert_not_called()
        notify.assert_called_once()
        assert notify.call_args.args[0].endswith("已达顶档，跳过洗版订阅")
        assert "reason" not in notify.call_args.kwargs
        assert "follow_up" not in notify.call_args.kwargs
        assert notify.call_args.kwargs["image"] == "poster.jpg"
        assert notify.call_args.kwargs["user"] == "tester"

    def test_unknown_media_type_skips_all_scope(self):
        """未知媒体类型不能被 all 范围误当成剧集创建洗版。"""
        writer = _writer()
        sub = _sub(best_version=0, type=MediaType.UNKNOWN)

        sid = self._orch(writer, best_version_type="all").start_best_version(sub, object())

        assert sid is None
        writer.add.assert_not_called()

    def test_no_type_skips_all_subscriptions(self):
        """关闭洗版类型范围时不应创建任何洗版订阅。"""
        writer = _writer()
        sub = _sub(best_version=0, type="电影")

        sid = self._orch(writer, best_version_type="no").start_best_version(sub, object())

        assert sid is None
        writer.add.assert_not_called()

    def test_tv_episode_skips_without_related_episode_downloads(self):
        """分集洗版：没有关联分集下载历史时不自动创建洗版订阅。"""
        writer = _writer()
        sub = _sub(best_version=0, type="电视剧")
        related = MagicMock(return_value=[])

        sid = self._orch(
            writer,
            best_version_type="tv_episode",
            related_downloads_fn=related,
        ).start_best_version(sub, _mediainfo())

        assert sid is None
        related.assert_called_once_with(sub)
        writer.add.assert_not_called()

    def test_tv_episode_skips_single_related_episode_download(self):
        """分集洗版：只有 1 条关联下载历史视为合集/单次下载，不自动洗版。"""
        writer = _writer()
        sub = _sub(best_version=0, type="电视剧")

        sid = self._orch(
            writer,
            best_version_type="tv_episode",
            related_downloads_fn=MagicMock(return_value=[object()]),
        ).start_best_version(sub, object())

        assert sid is None
        writer.add.assert_not_called()

    def test_tv_episode_creates_when_multiple_related_episode_downloads(self):
        """分集洗版：存在多条关联分集下载历史时创建洗版订阅。"""
        writer = _writer((7, ""))
        sub = _sub(best_version=0, type="电视剧")

        sid = self._orch(
            writer,
            best_version_type="tv_episode",
            related_downloads_fn=MagicMock(return_value=[object(), object()]),
        ).start_best_version(sub, _mediainfo())

        assert sid == 7
        writer.add.assert_called_once()
        _args, kwargs = writer.add.call_args
        assert kwargs["payload"].to_payload()["best_version_full"] == 1


class TestBestVersionSavePath:
    """Issue #505 方案 A：洗版自动创建订阅时的下载保存路径覆盖与降级。"""

    def test_movie_best_version_uses_configured_movie_save_path(self, monkeypatch):
        """电影自动洗版配置了有效路径时覆盖 save_path 并在创建日志中记录。"""
        import app.plugins.subscribeassistantenhanced.best_version.orchestrator as orch_mod

        logs = []
        monkeypatch.setattr(orch_mod.logger, "info", logs.append)
        writer = _writer((11, ""))
        resolver = MagicMock(return_value="/downloads/best_movie")
        orch = BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer,
            best_version_type="all",
            movie_save_path="电影洗版",
            tv_save_path="/downloads/best_tv",
            resolve_save_path_fn=resolver,
        )
        sub = _sub(best_version=0, type=MediaType.MOVIE, save_path="/downloads/origin")

        sid = orch.start_best_version(sub, _mediainfo())

        assert sid == 11
        resolver.assert_called_once_with("电影洗版", "电影洗版")
        payload = writer.add.call_args.kwargs["payload"].to_payload()
        assert payload["save_path"] == "/downloads/best_movie"
        assert any("保存路径=/downloads/best_movie" in msg for msg in logs)

    def test_movie_best_version_keeps_origin_save_path_when_blank_or_invalid(self):
        """电影洗版保存路径留空或校验降级时沿用原订阅 save_path。"""
        sub = _sub(best_version=0, type=MediaType.MOVIE, save_path="/downloads/origin")

        writer_blank = _writer((12, ""))
        orch_blank = BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer_blank,
            best_version_type="movie",
            movie_save_path="",
        )
        assert orch_blank.start_best_version(sub, _mediainfo()) == 12
        assert writer_blank.add.call_args.kwargs["payload"].to_payload()["save_path"] == "/downloads/origin"

        writer_invalid = _writer((13, ""))
        resolver = MagicMock(return_value=None)
        orch_invalid = BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer_invalid,
            best_version_type="movie",
            movie_save_path="/invalid/path",
            resolve_save_path_fn=resolver,
        )
        assert orch_invalid.start_best_version(sub, _mediainfo()) == 13
        resolver.assert_called_once_with("/invalid/path", "电影洗版")
        assert writer_invalid.add.call_args.kwargs["payload"].to_payload()["save_path"] == "/downloads/origin"

    def test_tv_best_version_uses_configured_tv_save_path_and_downgrades_on_failure(self, monkeypatch):
        """普通剧集自动新增全集洗版按剧集保存路径覆盖，留空或校验失败沿用原路径。"""
        import app.plugins.subscribeassistantenhanced.best_version.orchestrator as orch_mod

        logs = []
        monkeypatch.setattr(orch_mod.logger, "info", logs.append)
        sub = _sub(best_version=0, type=MediaType.TV, save_path="/downloads/origin_tv")

        writer = _writer((21, ""))
        resolver = MagicMock(return_value="u115:/best_tv")
        orch = BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer,
            best_version_type="all",
            movie_save_path="/downloads/best_movie",
            tv_save_path="u115:/best_tv",
            resolve_save_path_fn=resolver,
        )
        assert orch.start_best_version(sub, _mediainfo()) == 21
        resolver.assert_called_once_with("u115:/best_tv", "剧集洗版")
        assert writer.add.call_args.kwargs["payload"].to_payload()["save_path"] == "u115:/best_tv"
        assert any("保存路径=u115:/best_tv" in msg for msg in logs)

        # 校验降级沿用原路径
        writer_downgrade = _writer((22, ""))
        orch_downgrade = BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer_downgrade,
            best_version_type="tv",
            tv_save_path="/removed/dir",
            resolve_save_path_fn=MagicMock(return_value=None),
        )
        assert orch_downgrade.start_best_version(sub, _mediainfo()) == 22
        assert writer_downgrade.add.call_args.kwargs["payload"].to_payload()["save_path"] == "/downloads/origin_tv"

    def test_movie_best_version_without_custom_resolver_uses_trimmed_path(self):
        """未注入路径校验器时，直接使用裁剪后的电影洗版保存路径。"""
        writer = _writer((23, ""))
        orch = BestVersionOrchestrator(
            priority_manager=MagicMock(spec=PriorityManager),
            subscribe_writer=writer,
            best_version_type="movie",
            movie_save_path="  /downloads/direct_movie  ",
        )
        sub = _sub(best_version=0, type=MediaType.MOVIE, save_path="/downloads/origin")

        assert orch.start_best_version(sub, _mediainfo()) == 23
        assert writer.add.call_args.kwargs["payload"].to_payload()["save_path"] == "/downloads/direct_movie"

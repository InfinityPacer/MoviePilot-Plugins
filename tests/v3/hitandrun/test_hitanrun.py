"""HitAndRun V3 的公开边界、索引和配置模型合同测试。"""

import ast
import json
from pathlib import Path
from types import SimpleNamespace

from app.plugins.hitandrun import HitAndRun
from app.plugins.hitandrun.helper import TorrentHelper


REPO_ROOT = Path(__file__).parents[3]
PLUGIN_SOURCE = REPO_ROOT / "plugins.v3/hitandrun/__init__.py"


def test_v3_source_uses_public_boundaries_and_relative_modules():
    """V3 实现不依赖旧兼容路径或插件包的宿主内部导入。"""
    source = PLUGIN_SOURCE.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(PLUGIN_SOURCE))
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }

    assert {
        "app.sdk.config",
        "app.sdk.events",
        "app.sdk.logging",
        "app.sdk.media",
        "app.sdk.network",
        "app.sdk.plugins",
        "app.sdk.services",
        "app.sdk.utilities",
    } <= imported_modules
    assert "app.db.oper.site" in imported_modules
    assert not any(
        module.startswith(("app.compat", "app.core", "app.helper", "app.log", "app.utils", "app.db.models"))
        for module in imported_modules
    )
    assert "app.plugins.hitandrun" not in source


def test_v3_metadata_and_empty_capabilities_are_explicit():
    """V3 版本索引与插件元数据一致，空能力直接返回空列表。"""
    package_v3 = json.loads((REPO_ROOT / "package.v3.json").read_text(encoding="utf-8"))
    package_v2 = json.loads((REPO_ROOT / "package.v2.json").read_text(encoding="utf-8"))

    assert HitAndRun.plugin_version == "2.0.3"
    assert package_v3["HitAndRun"]["version"] == HitAndRun.plugin_version
    assert package_v3["HitAndRun"]["system_version"] == ">=3.0.0"
    assert package_v2["HitAndRun"]["v3"] is False
    assert HitAndRun.get_command() == []
    assert HitAndRun().get_api() == []


def test_v3_supports_pydantic_v2_model_serialization():
    """配置模型可在 Pydantic V2 下完成 JSON 序列化。"""
    from app.plugins.hitandrun.hnrconfig import HNRConfig

    config = HNRConfig()

    assert config.model_dump()
    assert config.model_dump_json()


def test_transmission_hash_prefers_current_rpc_field():
    """Transmission 新字段优先读取，避免 V3 运行时触发旧属性告警。"""
    torrent = SimpleNamespace(hash_string="new-hash", hashString="legacy-hash")

    assert TorrentHelper._get_transmission_hash(torrent) == "new-hash"


class _FakeDownloader:
    """最小下载器替身，仅提供属性绑定判断所需的成员。"""

    def __init__(self):
        self.qbc = object()

    def is_inactive(self) -> bool:
        return False

    def get_torrents(self, ids=None):
        return [], None


def _patch_service(plugin: HitAndRun, state: dict):
    """把下载器服务查询替换为可控替身，便于模拟下载器就绪/重连。"""
    plugin._hnr_config = SimpleNamespace(downloader="QB", enabled=True)
    plugin.downloader_helper = SimpleNamespace(get_service=lambda **_kwargs: state["service"])


def test_torrent_helper_binds_and_rebinds_to_current_downloader():
    """加载时下载器未就绪不应固化空引用；下载器重连后 helper 自动重新绑定。"""
    plugin = HitAndRun()
    state = {"service": None}
    _patch_service(plugin, state)

    # 插件加载阶段下载器尚未就绪
    assert plugin.torrent_helper is None

    first = _FakeDownloader()
    state["service"] = SimpleNamespace(name="QB", instance=first)
    helper = plugin.torrent_helper
    assert helper is not None
    assert helper.downloader is first
    assert helper.dl_type == "qbittorrent"

    # 同一实例继续复用，不重复创建
    assert plugin.torrent_helper is helper

    # 下载器重连后被替换为新实例，helper 需跟随
    second = _FakeDownloader()
    state["service"] = SimpleNamespace(name="QB", instance=second)
    assert plugin.torrent_helper is not helper
    assert plugin.torrent_helper.downloader is second


def test_torrent_helper_keeps_cache_when_downloader_goes_offline():
    """下载器掉线时返回缓存 helper，由调用方判空决定是否跳过本轮。"""
    plugin = HitAndRun()
    state = {"service": None}
    _patch_service(plugin, state)

    downloader = _FakeDownloader()
    state["service"] = SimpleNamespace(name="QB", instance=downloader)
    helper = plugin.torrent_helper

    # 服务查询失败（下载器未连接）时 service_info 为 None
    state["service"] = None
    assert plugin.torrent_helper is helper


def test_torrent_helper_get_torrents_without_downloader_returns_none():
    """下载器缺失时 get_torrents 安静返回 None，不再抛 AttributeError。"""
    assert TorrentHelper(None).get_torrents() is None


class _LegacyMediaInfo:
    """模拟旧版本缓存反序列化后的 MediaInfo：缺少 keywords 字段，repr 会抛错。"""

    def __init__(self, title: str):
        self.title = title

    def __repr__(self) -> str:
        raise AttributeError("'MediaInfo' object has no attribute 'keywords'")


def test_event_log_uses_safe_brief_for_legacy_media_info():
    """旧缓存对象 repr 抛错时，事件日志摘要仍可正常生成且不泄露敏感字段。"""
    context = SimpleNamespace(
        media_info=_LegacyMediaInfo("逆天邪神"),
        torrent_info=SimpleNamespace(
            title="Against the Gods S01E68 2160p WEB-DL DDP2.0 H265-Pure@HDSWEB",
            site_name="天空",
            site_cookie="uid=1; passkey=secret-cookie",
            enclosure="https://example.com/download?id=1&passkey=secret-passkey",
        ),
    )
    event = SimpleNamespace(
        event_type="DownloadAdded",
        event_data={
            "hash": "db503d7a543ebae25431cc872b30661c0398db48",
            "downloader": "QB",
            "context": context,
        },
    )

    brief = HitAndRun._HitAndRun__format_event_brief(event)

    assert brief == (
        "hash=db503d7a543ebae25431cc872b30661c0398db48 | 站点=天空 | "
        "种子=Against the Gods S01E68 2160p WEB-DL DDP2.0 H265-Pure@HDSWEB | 媒体=逆天邪神 | 下载器=QB"
    )
    assert "secret-cookie" not in brief
    assert "secret-passkey" not in brief
    assert HitAndRun._HitAndRun__validate_and_log_event(event, "下载任务") is True


def test_event_log_brief_supports_brushflow_payload():
    """刷流事件使用 data 字典携带种子信息，摘要同样不展开完整对象。"""
    event = SimpleNamespace(
        event_type="PluginTriggered",
        event_data={
            "event_name": "brushflow_download_added",
            "hash": "abc123",
            "downloader": "TR",
            "data": {
                "title": "示例种子",
                "site_name": "示例站点",
                "site_cookie": "secret-cookie",
            },
        },
    )

    assert HitAndRun._HitAndRun__validate_and_log_event(
        event, "刷流下载任务", event_name="brushflow_download_added"
    ) is True
    assert HitAndRun._HitAndRun__format_event_brief(event) == (
        "event_name=brushflow_download_added | hash=abc123 | 站点=示例站点 | 种子=示例种子 | 下载器=TR"
    )


def test_detail_page_hr_duration_parsing_supports_h3_and_h5():
    """详情页H&R字段可区分H3(3day)/H5(5day)，不误匹配顶部H&R入口链接。"""
    parse = HitAndRun._HitAndRun__parse_hr_duration_from_detail
    row = (
        '<td class="rowfollow"><b>制作组:&nbsp;</b>SampleGroup&nbsp;&nbsp;&nbsp;'
        '<b>H&amp;R:&nbsp;</b>{}</td></tr>'
    )
    header = "<a href='hnr.php?id=10001'><font class = 'color_bonus'>H&R:</font></a>2<br />"

    assert parse(row.format("5day")) == 120.0
    assert parse(row.format("3day")) == 72.0
    assert parse(header + row.format("3day")) == 72.0
    assert parse(header) is None
    assert parse(row.format("31day")) is None
    assert parse("") is None
    # 兼容字段后由其它标签闭合的结构
    assert parse("<span>H&amp;R:</span>3day") == 72.0
    assert parse("<b>H&amp;R:</b>&nbsp;5day") == 120.0


def test_init_hr_status_prefers_detail_duration_and_falls_back_to_site_config():
    """初始化只处理本地状态：优先使用传入的详情页时长，缺失时回退站点配置。"""
    from app.plugins.hitandrun.entities import HNRStatus, TorrentTask
    from app.plugins.hitandrun.hnrconfig import SiteConfig

    def _task():
        return TorrentTask(
            site=1,
            site_name="示例站",
            title="Example Movie 2024",
            hit_and_run=True,
            page_url="https://example.com/details.php?id=10001",
        )

    plugin = HitAndRun()
    site_config = SiteConfig(
        site_name="示例站",
        hr_duration=120.0,
        hr_deadline_days=20,
        hr_ratio=99.0,
        hr_active=False,
        auto_hr_duration=True,
    )
    plugin._hnr_config = SimpleNamespace(get_site_config=lambda site_name: site_config, site_infos={})

    resolved_task = _task()
    plugin._HitAndRun__init_hr_status(resolved_task, detail_hr_duration=72.0)
    assert resolved_task.hr_duration == 72.0
    assert resolved_task.hr_duration_source == "detail"
    assert resolved_task.hr_status == HNRStatus.IN_PROGRESS

    fallback_task = _task()
    plugin._HitAndRun__init_hr_status(fallback_task, detail_hr_duration=None)
    assert fallback_task.hr_duration == 120.0
    assert fallback_task.hr_duration_source == "site"
    assert fallback_task.hr_status == HNRStatus.IN_PROGRESS

    pending_task = _task()
    plugin._HitAndRun__init_hr_status(pending_task, allow_pending=True)
    assert pending_task.hr_duration == 120.0
    assert pending_task.hr_duration_source == "pending"

    no_page_task = TorrentTask(
        site=1,
        site_name="示例站",
        title="Example Movie 2024",
        hit_and_run=True,
    )
    plugin._HitAndRun__init_hr_status(no_page_task, allow_pending=True)
    assert no_page_task.hr_duration == 120.0
    assert no_page_task.hr_duration_source == "site"


def test_site_config_inherits_global_auto_hr_duration_when_omitted():
    """站点独立配置未设置 auto_hr_duration 时应继承全局开关，而不是覆盖为 False。"""
    from app.plugins.hitandrun.hnrconfig import HNRConfig, SiteConfig

    assert SiteConfig().auto_hr_duration is None
    assert HNRConfig().auto_hr_duration is False

    enabled = HNRConfig(
        enable_site_config=True,
        auto_hr_duration=True,
        site_config_str="- site_name: '示例站'\n  hr_duration: 72.0\n",
    )
    assert enabled.site_configs["示例站"].auto_hr_duration is True

    disabled = HNRConfig(
        enable_site_config=True,
        auto_hr_duration=False,
        site_config_str="- site_name: '示例站'\n  hr_duration: 72.0\n",
    )
    assert disabled.site_configs["示例站"].auto_hr_duration is False


def test_resolve_hr_duration_from_detail_fetches_page_with_site_cookie(monkeypatch):
    """自动识别使用站点Cookie请求种子详情页，并拒绝携带Cookie跨域名请求。"""
    import importlib

    hitandrun_module = importlib.import_module("app.plugins.hitandrun")

    captured = {}

    class _FakeResponse:
        status_code = 200
        text = '<b>H&amp;R:&nbsp;</b>3day'
        content = b""

    class _FakeRequestUtils:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def get_res(self, url):
            captured["url"] = url
            return _FakeResponse()

    monkeypatch.setattr(hitandrun_module, "RequestUtils", _FakeRequestUtils)

    site = SimpleNamespace(
        cookie="uid=1; passkey=secret",
        ua="test-ua",
        proxy=0,
        timeout=15,
        domain="example.com",
        url="https://example.com/",
    )
    plugin = HitAndRun()
    plugin._hnr_config = None
    plugin.site_oper = SimpleNamespace(get=lambda site_id: site)

    from app.plugins.hitandrun.entities import TorrentTask

    task = TorrentTask(
        site=1,
        site_name="示例站",
        title="Example Movie 2024",
        page_url="https://example.com/details.php?id=10001",
    )
    assert plugin._HitAndRun__resolve_hr_duration_from_detail(task) == 72.0
    assert captured["url"] == "https://example.com/details.php?id=10001"
    assert captured["cookies"] == "uid=1; passkey=secret"

    captured.clear()
    other_site_task = TorrentTask(
        site=1,
        site_name="示例站",
        title="Example Movie 2024",
        page_url="https://other.example.org/details.php?id=10001",
    )
    assert plugin._HitAndRun__resolve_hr_duration_from_detail(other_site_task) is None
    assert captured == {}

    # 仅允许同域或其子域，父域与非 http(s) 协议均拒绝
    site_subdomain = SimpleNamespace(
        cookie="uid=1; passkey=secret",
        ua="test-ua",
        proxy=0,
        timeout=15,
        domain="sub.example.com",
        url="https://sub.example.com/",
    )
    plugin.site_oper = SimpleNamespace(get=lambda site_id: site_subdomain)
    parent_domain_task = TorrentTask(
        site=1,
        site_name="示例站",
        title="Example Movie 2024",
        page_url="https://example.com/details.php?id=10001",
    )
    assert plugin._HitAndRun__resolve_hr_duration_from_detail(parent_domain_task) is None
    assert captured == {}

    scheme_task = TorrentTask(
        site=1,
        site_name="示例站",
        title="Example Movie 2024",
        page_url="ftp://example.com/details.php?id=10001",
    )
    assert plugin._HitAndRun__resolve_hr_duration_from_detail(scheme_task) is None
    assert captured == {}


def test_process_event_resolves_detail_outside_lock(monkeypatch):
    """下载事件在进入全局锁之前完成详情页解析，避免网络请求阻塞其他流程。"""
    import importlib

    hitandrun_module = importlib.import_module("app.plugins.hitandrun")

    order = []

    class _FakeLock:
        def __enter__(self):
            order.append("lock_enter")
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            order.append("lock_exit")
            return False

    monkeypatch.setattr(hitandrun_module, "lock", _FakeLock())
    plugin = HitAndRun()
    plugin._hnr_config = SimpleNamespace(sites=[1], site_infos={}, downloader=None,
                                         get_site_config=lambda site_name: None)
    plugin.downloader_helper = SimpleNamespace(get_service=lambda **kwargs: None)
    plugin.__dict__["_HitAndRun__resolve_detail_hr_duration_for_task"] = (
        lambda torrent_task: order.append("resolve") or 72.0
    )

    plugin._HitAndRun__process_event(
        "abc123",
        {"site": 1, "site_name": "示例站", "title": "Example Movie 2024", "hit_and_run": True},
        None,
    )

    assert order == ["resolve", "lock_enter", "lock_exit"]

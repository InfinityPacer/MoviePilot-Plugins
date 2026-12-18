"""订阅助手结构化通知构造与通知类型声明。"""

import re
from collections.abc import Mapping, Sequence
from math import isfinite
from typing import Any, Dict, List, Optional

from app.schemas.types import MediaSource, MediaType
from app.sdk.media import MetaInfo
from app.sdk.notification import (
    ContentType,
    NotificationBlock,
    NotificationContent,
    NotificationField,
    NotificationLink,
    PluginNotificationSample,
    PluginNotificationType,
)

from .subscribe import resolve_subscribe_media_type

NOTICE_PENDING = "pending"
NOTICE_PAUSE = "pause"
NOTICE_NO_DOWNLOAD = "no_download"
NOTICE_BEST_VERSION = "best_version"
NOTICE_DOWNLOAD = "download"
NOTICE_CLEANUP = "cleanup"
NOTICE_POSTCHECK = "postcheck"
NOTICE_RECOGNITION = "recognition"
NOTICE_MAINTENANCE = "maintenance"

ALL_NOTICE_TYPES = (
    NOTICE_PENDING,
    NOTICE_PAUSE,
    NOTICE_NO_DOWNLOAD,
    NOTICE_BEST_VERSION,
    NOTICE_DOWNLOAD,
    NOTICE_CLEANUP,
    NOTICE_POSTCHECK,
    NOTICE_RECOGNITION,
    NOTICE_MAINTENANCE,
)

# 诊断明细上限，避免折叠块或单条消息超出渠道限制。
MAX_DIAGNOSTIC_TEXT_LENGTH = 3000
_TRUNCATED_SUFFIX = "\n…（明细已截断）"

# 宿主插件通知模板保留顶层变量名，不允许插件覆盖。
_RESERVED_TEMPLATE_VARS = frozenset({
    "notice",
    "message",
    "meta",
    "mediainfo",
    "torrentinfo",
    "transferinfo",
    "file_extension",
    "episodes_info",
    "include_raw_objects",
    "aggregate_music_album",
    "instance_name",
})
_MAX_TEMPLATE_VAR_DEPTH = 4
_PLUGIN_DISPLAY_NAME = "订阅助手（增强版）"
_IMDB_ID_PATTERN = re.compile(r"^tt\d+$", re.IGNORECASE)

# 常见英文播出平台映射为简洁中文或规范名称，未收录平台保留原名。
_PLATFORM_NAME_MAP = {
    "iqiyi": "爱奇艺",
    "tencent video": "腾讯视频",
    "wetv": "腾讯视频",
    "youku": "优酷",
    "mango tv": "芒果TV",
    "mgtv": "芒果TV",
    "mangotv": "芒果TV",
    "bilibili": "B站",
    "netflix": "Netflix",
    "disney+": "Disney+",
    "apple tv+": "Apple TV+",
    "amazon prime video": "Prime Video",
    "prime video": "Prime Video",
    "hbo": "HBO",
    "hbo max": "HBO Max",
    "cctv": "CCTV",
}


def normalize_media_type(value: Any) -> Optional[str]:
    """将媒体类型枚举或字符串归一化为精确 ``str``，空值返回 ``None``。"""
    if value is None:
        return None
    if isinstance(value, MediaType):
        return str(value.value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        lowered = text.lower()
        if lowered in {"tv", "电视剧"}:
            return "电视剧"
        if lowered in {"movie", "电影"}:
            return "电影"
        return str(text)
    raw_value = getattr(value, "value", None)
    if isinstance(raw_value, str) and raw_value.strip():
        return normalize_media_type(raw_value)
    return None


def format_season_label(season: Any) -> Optional[str]:
    """将有效季号格式化为 ``S<n>``；支持整数和 ``S01`` 文本，特别季 S0 视为有效值。"""
    number = normalize_season_number(season)
    return f"S{number}" if number is not None else None


def normalize_season_number(season: Any) -> Optional[int]:
    """将有效季号归一化为精确 ``int``；支持 ``S01`` 等前缀形式，无效值返回 ``None``。"""
    if season is None or season == "" or isinstance(season, bool):
        return None
    if isinstance(season, str):
        text = season.strip()
        if text.startswith(("S", "s")) and len(text) > 1:
            text = text[1:]
        try:
            return int(text)
        except ValueError:
            return None
    try:
        return int(season)
    except (TypeError, ValueError):
        return None


def truncate_diagnostic_text(text: str, max_length: int = MAX_DIAGNOSTIC_TEXT_LENGTH) -> str:
    """限制诊断明细字符长度，超限时保留前缀并追加截断提示。"""
    content = str(text)
    if len(content) <= max_length:
        return content
    keep = max(0, max_length - len(_TRUNCATED_SUFFIX))
    return content[:keep].rstrip() + _TRUNCATED_SUFFIX


def build_notification_meta(subscribe: Any) -> Optional[Any]:
    """从订阅对象构造只读 ``MetaInfo``，无有效名称或媒体类型时返回 ``None``。"""
    if subscribe is None:
        return None
    name = getattr(subscribe, "name", None)
    if not isinstance(name, str) or not name.strip():
        return None
    media_type = resolve_subscribe_media_type(subscribe)
    if media_type not in (MediaType.MOVIE, MediaType.TV):
        return None
    meta = MetaInfo(name)
    meta.year = getattr(subscribe, "year", None)
    meta.begin_season = normalize_season_number(getattr(subscribe, "season", None))
    meta.type = media_type
    meta.media_source = getattr(subscribe, "media_source", None)
    meta.media_id = getattr(subscribe, "media_id", None)
    return meta


def _sanitize_json_value(value: Any, depth: int = 0) -> tuple[bool, Any]:
    """校验并复制 JSON 基础类型，拒绝枚举、自定义子类和非有限浮点数。"""
    if depth > _MAX_TEMPLATE_VAR_DEPTH:
        return False, None
    value_type = type(value)
    if value is None or value_type in (bool, int, str):
        return True, value
    if value_type is float:
        return (True, value) if isfinite(value) else (False, None)
    if value_type in (list, tuple):
        items = []
        for item in value:
            ok, cleaned = _sanitize_json_value(item, depth + 1)
            if not ok:
                return False, None
            items.append(cleaned)
        return True, items
    if isinstance(value, Mapping):
        cleaned_dict: Dict[str, Any] = {}
        for key, item in value.items():
            if type(key) is not str:
                return False, None
            ok, cleaned = _sanitize_json_value(item, depth + 1)
            if not ok:
                return False, None
            cleaned_dict[key] = cleaned
        return True, cleaned_dict
    return False, None


def sanitize_template_vars(values: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """过滤并复制插件模板顶层变量，确保名称合法且取值只含精确 JSON 基础类型。"""
    if not values:
        return None
    result: Dict[str, Any] = {}
    for key, value in values.items():
        if (
            type(key) is not str
            or not key.isidentifier()
            or key.startswith("_")
            or key in _RESERVED_TEMPLATE_VARS
            or value is None
        ):
            continue
        ok, cleaned = _sanitize_json_value(value, 0)
        if ok:
            result[key] = cleaned
    return result or None


def build_subscribe_template_vars(
    subscribe: Any = None,
    media_type: Any = None,
    season: Any = None,
    extra: Optional[Mapping[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """从订阅上下文和调用方附加变量拼装合法的插件模板顶层变量。"""
    raw: Dict[str, Any] = {}
    if subscribe is not None:
        sub_id = getattr(subscribe, "id", None)
        if sub_id is not None and not isinstance(sub_id, bool):
            try:
                raw["subscribe_id"] = int(sub_id)
            except (TypeError, ValueError):
                pass
        sub_name = getattr(subscribe, "name", None)
        if isinstance(sub_name, str) and sub_name.strip():
            raw["subscribe_name"] = str(sub_name)
        username = getattr(subscribe, "username", None)
        if isinstance(username, str) and username.strip():
            raw["username"] = str(username)
    resolved_media_type = normalize_media_type(media_type)
    if resolved_media_type:
        raw["media_type"] = resolved_media_type
    resolved_season = normalize_season_number(season)
    if resolved_season is not None:
        raw["season"] = resolved_season
    if extra:
        for key, value in extra.items():
            if value is not None:
                raw[key] = value
    return sanitize_template_vars(raw)


def _clean_field_value(value: Any) -> Optional[str]:
    """清理字段值文本，空值返回 ``None``，换行折叠为中文分号。"""
    if value in (None, ""):
        return None
    cleaned = str(value).strip().replace("\n", "；")
    return cleaned or None


def _parse_positive_int(value: Any) -> Optional[int]:
    """解析正整数；布尔值、零、负数和非法文本返回 ``None``。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        value = text
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _format_episodes_field(value: Any) -> Optional[str]:
    """格式化集数字段值：正整数或纯正数字文本转为 ``共 N 集``，已格式化文本保留原样。"""
    if value in (None, "") or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return f"共 {value} 集" if value > 0 else None
    cleaned = _clean_field_value(value)
    if cleaned is None:
        return None
    if cleaned.isdigit():
        number = int(cleaned)
        return f"共 {number} 集" if number > 0 else None
    return cleaned


def _normalize_media_source(value: Any) -> Optional[str]:
    """归一化媒体来源标识，兼容 ``MediaSource`` 枚举与常见别名。"""
    if value is None:
        return None
    raw = value.value if isinstance(value, MediaSource) else getattr(value, "value", value)
    if not isinstance(raw, str):
        return None
    lowered = raw.strip().lower()
    if lowered in {"themoviedb", "tmdb"}:
        return "themoviedb"
    if lowered in {"douban", "bangumi", "imdb"}:
        return lowered
    return None


def format_episodes_label(subscribe=None, mediainfo=None, media_type=None) -> Optional[str]:
    """仅对电视剧在存在正整数总集数时返回 ``共 N 集``（优先订阅总集数，其次媒体信息）。"""
    resolved_type = normalize_media_type(media_type)
    if resolved_type is None and mediainfo is not None:
        resolved_type = normalize_media_type(getattr(mediainfo, "type", None))
    if resolved_type is None and subscribe is not None:
        resolved_type = normalize_media_type(getattr(subscribe, "type", None))
    if resolved_type != "电视剧":
        return None
    total = None
    if subscribe is not None:
        total = _parse_positive_int(getattr(subscribe, "total_episode", None))
    if total is None and mediainfo is not None:
        total = _parse_positive_int(getattr(mediainfo, "number_of_episodes", None))
    return f"共 {total} 集" if total is not None else None


def extract_platform_label(mediainfo=None) -> Optional[str]:
    """从 ``mediainfo.networks`` 提取前 2 个播出平台名称并用 `` · `` 连接。"""
    if mediainfo is None:
        return None
    networks = getattr(mediainfo, "networks", None)
    if not networks or isinstance(networks, (str, bytes, Mapping)):
        return None
    names: List[str] = []
    seen = set()
    for item in networks:
        if isinstance(item, str):
            raw_name = item
        elif isinstance(item, Mapping):
            raw_name = item.get("name")
        else:
            raw_name = getattr(item, "name", None)
        if not isinstance(raw_name, str):
            continue
        cleaned = raw_name.strip()
        if not cleaned:
            continue
        mapped = _PLATFORM_NAME_MAP.get(cleaned.lower(), cleaned)
        if mapped in seen:
            continue
        seen.add(mapped)
        names.append(mapped)
        if len(names) >= 2:
            break
    return " · ".join(names) if names else None


def build_media_links(subscribe=None, mediainfo=None, media_type=None) -> list[tuple[str, str]]:
    """按订阅与媒体信息已有 ID 拼外部链接（零网络调用），顺序固定为 TMDB、豆瓣、Bangumi、IMDb。"""
    resolved_type = normalize_media_type(media_type)
    if resolved_type is None and mediainfo is not None:
        resolved_type = normalize_media_type(getattr(mediainfo, "type", None))
    if resolved_type is None and subscribe is not None:
        resolved_type = normalize_media_type(getattr(subscribe, "type", None))

    tmdb_id: Optional[int] = None
    douban_id: Optional[int] = None
    bangumi_id: Optional[int] = None
    imdb_id: Optional[str] = None

    def _parse_imdb(value: Any) -> Optional[str]:
        if not isinstance(value, str):
            return None
        cleaned = value.strip()
        return cleaned.lower() if _IMDB_ID_PATTERN.fullmatch(cleaned) else None

    def _consume_direct_ids(obj: Any) -> None:
        nonlocal tmdb_id, douban_id, bangumi_id, imdb_id
        if obj is None:
            return
        if tmdb_id is None:
            tmdb_id = _parse_positive_int(getattr(obj, "tmdb_id", None))
        if douban_id is None:
            douban_id = _parse_positive_int(getattr(obj, "douban_id", None))
        if bangumi_id is None:
            bangumi_id = _parse_positive_int(getattr(obj, "bangumi_id", None))
        if imdb_id is None:
            imdb_id = _parse_imdb(getattr(obj, "imdb_id", None))

    def _consume_source_identity(obj: Any) -> None:
        nonlocal tmdb_id, douban_id, bangumi_id, imdb_id
        if obj is None:
            return
        source = _normalize_media_source(getattr(obj, "media_source", None))
        media_id = getattr(obj, "media_id", None)
        if not source or media_id in (None, ""):
            return
        if source == "themoviedb" and tmdb_id is None:
            tmdb_id = _parse_positive_int(media_id)
        elif source == "douban" and douban_id is None:
            douban_id = _parse_positive_int(media_id)
        elif source == "bangumi" and bangumi_id is None:
            bangumi_id = _parse_positive_int(media_id)
        elif source == "imdb" and imdb_id is None:
            imdb_id = _parse_imdb(str(media_id))

    _consume_direct_ids(mediainfo)
    _consume_source_identity(mediainfo)
    _consume_direct_ids(subscribe)
    _consume_source_identity(subscribe)

    result: list[tuple[str, str]] = []
    if tmdb_id is not None:
        if resolved_type == "电影":
            result.append((f"TMDB:{tmdb_id}", f"https://www.themoviedb.org/movie/{tmdb_id}"))
        elif resolved_type == "电视剧":
            result.append((f"TMDB:{tmdb_id}", f"https://www.themoviedb.org/tv/{tmdb_id}"))
    if douban_id is not None:
        result.append((f"豆瓣:{douban_id}", f"https://movie.douban.com/subject/{douban_id}"))
    if bangumi_id is not None:
        result.append((f"Bangumi:{bangumi_id}", f"https://bgm.tv/subject/{bangumi_id}"))
    if imdb_id is not None:
        result.append((f"IMDb:{imdb_id}", f"https://www.imdb.com/title/{imdb_id}"))
    return result


def build_notification_content(
    *,
    title: Optional[str],
    text: Optional[str] = None,
    media_type: Any = None,
    season: Any = None,
    episodes: Any = None,
    score: Any = None,
    platform: Any = None,
    user: Any = None,
    torrent: Any = None,
    reason: Any = None,
    action: Any = None,
    follow_up: Any = None,
    extra_fields: Optional[Sequence[tuple[str, Any, bool]]] = None,
    links: Optional[Sequence[tuple[str, str]]] = None,
    diagnostic: bool = False,
    diagnostic_title: str = "诊断明细",
    plugin_source: Optional[str] = None,
) -> NotificationContent:
    """构建宿主结构化 ``NotificationContent``，字段按短元数据与整行说明分段排布。"""
    extra_short: List[tuple[str, Any]] = []
    extra_long: List[tuple[str, Any]] = []
    for item in extra_fields or ():
        if not isinstance(item, (tuple, list)) or len(item) != 3:
            continue
        raw_label, raw_value, is_full_width = item
        label = _clean_field_value(raw_label)
        if not label:
            continue
        if is_full_width:
            extra_long.append((label, raw_value))
        else:
            extra_short.append((label, raw_value))

    fields: List[NotificationField] = []
    short_fields = [
        ("类型", normalize_media_type(media_type)),
        ("季号", format_season_label(season)),
        ("集数", _format_episodes_field(episodes)),
        ("评分", score),
        ("平台", platform),
        ("用户", user),
        *extra_short,
    ]
    for label, raw_value in short_fields:
        value = _clean_field_value(raw_value)
        if value is not None:
            fields.append(NotificationField(label=label, value=value, full_width=False))

    long_fields = [
        ("种子", torrent),
        ("原因", reason),
        ("处理", action),
        ("后续", follow_up),
        *extra_long,
    ]
    for label, raw_value in long_fields:
        value = _clean_field_value(raw_value)
        if value is not None:
            fields.append(NotificationField(label=label, value=value, full_width=True))

    link_items: List[NotificationLink] = []
    seen_urls = set()
    for entry in links or ():
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            continue
        raw_label, raw_url = entry
        label = _clean_field_value(raw_label)
        if not label or not isinstance(raw_url, str):
            continue
        url = raw_url.strip()
        if url in seen_urls:
            continue
        try:
            link_items.append(NotificationLink(label=label, url=url))
        except ValueError:
            continue
        seen_urls.add(url)

    blocks: List[NotificationBlock] = []
    if text not in (None, ""):
        text_str = str(text)
        if diagnostic:
            block_title = _clean_field_value(diagnostic_title) or "诊断明细"
            blocks.append(
                NotificationBlock(
                    title=block_title,
                    text=truncate_diagnostic_text(text_str),
                    collapsed=True,
                )
            )
        else:
            blocks.append(NotificationBlock(text=text_str))

    footer_text = f"来源：{plugin_source}" if plugin_source else None
    return NotificationContent(
        title=str(title) if title is not None else None,
        fields=fields,
        blocks=blocks,
        links=link_items,
        footer=footer_text,
    )


def _sample_type(
    *,
    notice_type: str,
    name: str,
    description: str,
    sample_title: str,
    media_scene: Any = None,
    variables: Optional[Dict[str, Any]] = None,
    **content_kwargs: Any,
) -> PluginNotificationType:
    """构造带结构化示例内容与纯文本回退的 ``PluginNotificationType``。"""
    content = build_notification_content(title=sample_title, **content_kwargs)
    sample = PluginNotificationSample(
        title=sample_title,
        text=content.plain_text(),
        content=content,
        variables=dict(variables or {}),
        media_scene=media_scene,
    )
    return PluginNotificationType(
        type=notice_type,
        name=name,
        description=description,
        sample=sample,
    )


def build_notification_types() -> List[PluginNotificationType]:
    """纯声明返回插件全部通知类型，不读取外部服务或插件运行数据。"""
    sample_links = [("TMDB:101", "https://www.themoviedb.org/tv/101")]
    return [
        _sample_type(
            notice_type=NOTICE_PENDING,
            name="订阅待定变更",
            description="订阅进入或退出剧集待定、完成前观察时发送",
            sample_title="示例剧集 (2026) S1 剧集信息待确认，订阅已进入待定",
            media_scene=ContentType.SubscribeAdded,
            media_type="电视剧",
            season=1,
            episodes="共 12 集",
            score=8.2,
            platform="爱奇艺",
            user="admin",
            reason="开播日期：2026-04-01，当前总集数偏少，暂进入待定观察",
            links=sample_links,
            variables={
                "subscribe_id": 101,
                "subscribe_name": "示例剧集",
                "media_type": "电视剧",
                "season": 1,
                "username": "admin",
            },
        ),
        _sample_type(
            notice_type=NOTICE_PAUSE,
            name="订阅暂停与恢复",
            description="订阅因上映、播出间隔、用户规则自动暂停，或满足恢复条件与下载命中恢复时发送",
            sample_title="示例剧集 (2026) S1 播出满足订阅暂停，已标记暂停",
            media_scene=ContentType.SubscribeAdded,
            media_type="电视剧",
            season=1,
            episodes="共 12 集",
            score=8.2,
            platform="腾讯视频",
            user="admin",
            reason="下一集日期：2026-05-01，距今 14 天，等待播出窗口",
            links=sample_links,
            variables={
                "subscribe_id": 101,
                "subscribe_name": "示例剧集",
                "media_type": "电视剧",
                "season": 1,
                "username": "admin",
            },
        ),
        _sample_type(
            notice_type=NOTICE_NO_DOWNLOAD,
            name="无下载超期处理",
            description="订阅在上映或开播后长期无下载记录，按策略标记暂停、完成或删除时发送",
            sample_title="示例剧集 (2026) S1 近 30 天未有下载记录，已标记暂停",
            media_scene=ContentType.SubscribeAdded,
            media_type="电视剧",
            season=1,
            episodes="共 12 集",
            score=8.2,
            platform="优酷",
            user="admin",
            reason="开播日期：2026-01-01，无下载截止日：2026-01-31，已超过 10 天",
            links=sample_links,
            variables={
                "subscribe_id": 101,
                "subscribe_name": "示例剧集",
                "media_type": "电视剧",
                "season": 1,
                "username": "admin",
                "action": "pause",
                "days": 30,
            },
        ),
        _sample_type(
            notice_type=NOTICE_BEST_VERSION,
            name="洗版订阅管理",
            description="自动添加洗版订阅、跳过顶档洗版、分集转全集洗版及洗版超时完成时发送",
            sample_title="示例剧集 (2026) S1 已添加洗版订阅",
            media_scene=ContentType.SubscribeAdded,
            media_type="电视剧",
            season=1,
            episodes="共 12 集",
            score=8.2,
            platform="Netflix",
            user="admin",
            links=sample_links,
            variables={
                "subscribe_id": 101,
                "subscribe_name": "示例剧集",
                "media_type": "电视剧",
                "season": 1,
                "username": "admin",
            },
        ),
        _sample_type(
            notice_type=NOTICE_DOWNLOAD,
            name="下载异常处理",
            description="下载任务超时无进度、命中 Tracker 删除关键字、手动删种善后或连续超时进入人工保护时发送",
            sample_title="示例剧集 S1 超时无进度，已删除",
            media_scene=ContentType.DownloadAdded,
            media_type="电视剧",
            season=1,
            episodes="共 12 集",
            user="admin",
            torrent="Example.S01E01.1080p.WEB-DL",
            action="已删除",
            follow_up="将在 3.50 分钟后触发搜索补全",
            text="内容：示例剧集 第1集",
            links=sample_links,
            variables={
                "subscribe_id": 101,
                "subscribe_name": "示例剧集",
                "media_type": "电视剧",
                "season": 1,
                "username": "admin",
                "reason_code": "timeout",
            },
        ),
        _sample_type(
            notice_type=NOTICE_CLEANUP,
            name="订阅文件清理",
            description="洗版或普通订阅清理旧源文件、媒体库文件，或因资源未覆盖目标范围跳过清理时发送",
            sample_title="示例剧集 S1 (12/12) 即将开始洗版下载，已处理 1 条整理记录对应的源文件",
            media_scene=ContentType.OrganizeSuccess,
            media_type="电视剧",
            season=1,
            episodes="共 12 集",
            user="admin",
            action="已处理 1 条整理记录",
            extra_fields=[("清理范围", "源文件", True)],
            text="/downloads/tv/Example.S01E01.mkv",
            diagnostic=True,
            diagnostic_title="清理路径",
            links=sample_links,
            variables={
                "subscribe_id": 101,
                "subscribe_name": "示例剧集",
                "media_type": "电视剧",
                "season": 1,
                "username": "admin",
                "stage": "source",
                "history_count": 1,
            },
        ),
        _sample_type(
            notice_type=NOTICE_POSTCHECK,
            name="完成后增集纠错",
            description="订阅完成后复查 TMDB 检测到新增集数并自动重建订阅时发送",
            sample_title="示例剧集 S1 检测到新增集数（12→15），已自动重建订阅",
            media_scene=ContentType.SubscribeComplete,
            media_type="电视剧",
            season=1,
            episodes="共 15 集",
            extra_fields=[("集数变化", "12 → 15", False)],
            action="已自动重建订阅",
            links=sample_links,
            variables={
                "subscribe_name": "示例剧集",
                "media_type": "电视剧",
                "season": 1,
                "old_total": 12,
                "current_total": 15,
                "removed_full_best_version": False,
            },
        ),
        _sample_type(
            notice_type=NOTICE_RECOGNITION,
            name="识别增强风险提示",
            description="识别增强在候选资源选择阶段拦截、软拦截或观察到风险资源时发送",
            sample_title="识别增强：示例剧集 候选风险",
            media_scene=ContentType.SubscribeAdded,
            media_type="电视剧",
            season=1,
            episodes="共 12 集",
            user="admin",
            extra_fields=[
                ("拦截", "1 条", False),
                ("软拦截", "0 条", False),
                ("观察", "0 条", False),
                ("限频", "3600 秒", False),
            ],
            text="- id_mismatch：候选 TMDB ID 与目标不一致；Example.Other.S01.1080p",
            diagnostic=True,
            diagnostic_title="候选明细",
            links=sample_links,
            variables={
                "subscribe_id": 101,
                "subscribe_name": "示例剧集",
                "media_type": "电视剧",
                "season": 1,
                "username": "admin",
            },
        ),
        _sample_type(
            notice_type=NOTICE_MAINTENANCE,
            name="插件维护汇总",
            description="重置插件数据前恢复订阅状态或执行存量洗版下载事实回填完成时发送",
            sample_title="洗版下载事实回填完成",
            media_scene=None,
            extra_fields=[
                ("扫描", "5 个订阅", False),
                ("成功回填", "2 个", False),
                ("跳过", "3 个", False),
                ("累计补写", "6 集", False),
            ],
            plugin_source=_PLUGIN_DISPLAY_NAME,
            variables={
                "operation": "backfill",
                "scanned": 5,
                "updated": 2,
                "skipped": 3,
                "filled_episodes": 6,
            },
        ),
    ]

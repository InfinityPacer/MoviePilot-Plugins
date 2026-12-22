"""订阅匹配/格式化工具函数。"""
import json
from typing import List, Optional, Tuple

from app.sdk.logging import logger
from app.sdk.media import MetaInfo
from app.schemas.types import MediaSource, MediaType


def load_chain_subscription(subscribe_chain, subscribe):
    """按订阅 ID 从主程序订阅仓储读取 SubscribeChain 合同要求的冻结快照。

    SubscribeOper 返回 ORM 记录，而 Chain 的回填、进度刷新会对入参执行 dataclasses.replace()，
    只接受仓储快照；SDK 查询返回的 Pydantic DTO 同样不满足该合同。插件写库后再调用 Chain，
    按 ID 重新读取可让 Chain 基于已落库状态计算。订阅已删除时返回 None，调用方跳过 Chain 调用。
    """
    if not subscribe or not subscribe.id:
        return None
    return subscribe_chain.subscription_repository.get(subscribe.id)


def resolve_subscribe_media_type(subscribe) -> MediaType:
    """解析订阅媒体类型，非法或缺失时返回 UNKNOWN，供状态变更链路 fail-closed。"""
    if not subscribe:
        return MediaType.UNKNOWN
    media_type = getattr(subscribe, "type", None)
    if isinstance(media_type, MediaType):
        return media_type
    value = getattr(media_type, "value", media_type)
    if isinstance(value, str):
        value = value.strip()
    if not value:
        return MediaType.UNKNOWN
    try:
        return MediaType(value)
    except ValueError:
        return MediaType.UNKNOWN


def subscribe_media_identity(subscribe) -> tuple[str, str]:
    """返回订阅的 V3 规范媒体身份；身份不完整时返回空值对。"""
    if not subscribe:
        return "", ""
    media_source = str(subscribe.media_source or "").strip()
    media_id = str(subscribe.media_id or "").strip()
    if not media_source or not media_id:
        return "", ""
    return media_source, media_id


def subscribe_tmdb_id(subscribe) -> Optional[int]:
    """仅把 TMDB 主身份转换为 TMDB API 所需整数 ID，其他来源不跨源猜测。"""
    media_source, media_id = subscribe_media_identity(subscribe)
    if media_source != MediaSource.TMDB.value:
        return None
    try:
        tmdb_id = int(media_id)
    except (TypeError, ValueError):
        return None
    return tmdb_id if tmdb_id > 0 else None


def is_full_best_version_subscribe(subscribe) -> bool:
    """判断是否为真正洗版订阅：电影 best_version，或 best_version_full 的剧集 best_version。"""
    if not subscribe or not subscribe.best_version:
        return False
    media_type = resolve_subscribe_media_type(subscribe)
    if media_type == MediaType.MOVIE:
        return True
    return media_type == MediaType.TV and bool(subscribe.best_version_full)


def is_tv_episode_best_version_subscribe(subscribe) -> bool:
    """判断是否为剧集分集洗版订阅。"""
    if not subscribe or not subscribe.best_version:
        return False
    return resolve_subscribe_media_type(subscribe) == MediaType.TV and not bool(subscribe.best_version_full)


def build_subscribe_meta(subscribe, failure_context: str):
    """按主程序订阅 MetaInfo 构造口径补齐缺集查询输入。"""
    if subscribe is None:
        logger.warning(f"{failure_context}：{format_subscribe_label(subscribe)}，订阅对象为空")
        return None
    media_type = resolve_subscribe_media_type(subscribe)
    if media_type not in (MediaType.MOVIE, MediaType.TV):
        logger.warning(f"{failure_context}：{format_subscribe(subscribe)}，订阅媒体类型无效：{subscribe.type}")
        return None
    name = subscribe.name
    if not isinstance(name, str) or not name.strip():
        logger.warning(f"{failure_context}：{format_subscribe_label(subscribe)}，订阅名称为空")
        return None
    meta = MetaInfo(name)
    meta.year = subscribe.year
    meta.begin_season = subscribe.season
    meta.type = media_type
    meta.media_source = subscribe.media_source
    meta.media_id = subscribe.media_id
    return meta


def format_subscribe(subscribe) -> str:
    """格式化订阅为可读字符串；名称缺失或空白时回退兜底文本。"""
    raw_name = subscribe.name
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else "未命名订阅"
    season = subscribe.season
    return f"{name} S{season}" if season is not None else name


def format_subscribe_label(subscribe=None, subscribe_id=None) -> str:
    """格式化日志订阅标签；对象可用时输出名称、季号和 ID。"""
    if subscribe:
        try:
            sid = subscribe_id if subscribe_id is not None else subscribe.id
            return f"{format_subscribe(subscribe)}(id={sid})"
        except AttributeError:
            try:
                subscribe_id = subscribe.id
            except AttributeError:
                pass
    if subscribe_id is not None:
        return f"订阅 {subscribe_id}"
    return "未知订阅"


def format_subscribe_desc(subscribe) -> str:
    """格式化订阅描述信息。"""
    parts = [format_subscribe(subscribe)]
    total = subscribe.total_episode
    lack = subscribe.lack_episode
    if total:
        parts.append(f"({total - (lack or 0)}/{total})")
    return " ".join(parts)


def pending_subscription_episodes(subscribe) -> List[int]:
    """返回目标范围内尚未下载到任何版本的集数。

    note 记录订阅下载历史；分集洗版还会把已取得版本的集写入
    episode_priority。正优先级表示该集已有可用版本，即使仍需继续洗版，
    也不属于从未下载的集。
    """
    start_episode = subscribe.start_episode or 1
    total_episode = subscribe.total_episode or 0
    if total_episode < start_episode:
        return []
    downloaded = {
        int(episode) for episode in (subscribe.note or [])
        if isinstance(episode, int) or (
            isinstance(episode, str) and episode.lstrip("-").isdigit()
        )
    }
    for episode, priority in (subscribe.episode_priority or {}).items():
        if not str(episode).isdigit():
            continue
        try:
            if float(priority) > 0:
                downloaded.add(int(episode))
        except (TypeError, ValueError):
            continue
    return [
        episode for episode in range(start_episode, total_episode + 1)
        if episode not in downloaded
    ]


def match_subscribe(subscribe, task: dict) -> bool:
    """判断任务数据是否匹配指定订阅。"""
    if not task:
        return False
    if task.get("id") != subscribe.id:
        return False
    if task.get("name") != subscribe.name:
        return False
    media_source, media_id = subscribe_media_identity(subscribe)
    if task.get("media_source") != media_source or str(task.get("media_id") or "") != media_id:
        return False
    if task.get("season") != subscribe.season:
        return False
    task_group = task.get("episode_group")
    sub_group = subscribe.episode_group
    if task_group != sub_group:
        return False
    return True


def subscribe_identity(subscribe) -> dict:
    """提取订阅实例的媒体身份，防止数据库 ID 复用时读取旧状态。"""
    return {
        "subscribe_id": subscribe.id,
        "media_source": subscribe.media_source,
        "media_id": subscribe.media_id,
        "season": subscribe.season,
        "episode_group": subscribe.episode_group,
    }


def identity_matches(identity: dict, subscribe) -> bool:
    """判断持久化身份是否仍属于当前订阅实例。"""
    return bool(identity) and identity == subscribe_identity(subscribe)


def subscribe_from_source(origin, subscribe_oper) -> Tuple[Optional[dict], Optional[object]]:
    """从事件 origin/source 解析订阅。

    origin 是主程序订阅来源约定 ``Subscribe|<json>``（json 内含订阅 id）。解析失败、前缀不符或
    缺 id 一律返回 ``(None, None)``，调用方据此跳过——避免把消息/手动等非订阅来源误当订阅处理。
    返回 ``(subscribe_dict, subscribe)``：前者为事件来源携带的订阅快照，后者为订阅表最新对象
    （订阅已删除时为 None）。
    """
    if not origin or "|" not in str(origin):
        return None, None
    prefix, json_data = str(origin).split("|", 1)
    if prefix != "Subscribe":
        return None, None
    try:
        subscribe_dict = json.loads(json_data)
    except (ValueError, TypeError):
        return None, None
    subscribe_id = subscribe_dict.get("id")
    if not subscribe_id:
        return None, None
    subscribe = subscribe_oper.get(subscribe_id) if subscribe_oper else None
    return subscribe_dict, subscribe

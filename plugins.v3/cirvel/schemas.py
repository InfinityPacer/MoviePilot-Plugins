"""
Cirvel 插件状态接口、删除保护与 integration/v1 事件的数据模型。
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ServerKind = Literal[
    "official_plex",
    "cirvel_legacy",
    "cirvel_integration",
    "unknown",
]

CleanupState = Literal["pending", "stuck"]


class IntegrationInfo(BaseModel):
    """Cirvel `GET /cirvel/api/runtime/integration/v1/info` 响应。"""

    model_config = ConfigDict(extra="ignore")

    api_version: int = Field(description="集成协议主版本")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器标识")
    version: Optional[str] = Field(default=None, description="Cirvel 版本号")
    boot_id: str = Field(description="当前运行实例启动标识")
    latest_cursor: int = Field(default=0, ge=0, description="当前最新事件游标")
    features: list[str] = Field(default_factory=list, description="支持的能力清单")


class IntegrationEventPart(BaseModel):
    """事件中单个被删或留存的媒体文件。"""

    model_config = ConfigDict(extra="ignore")

    path: str = Field(description="Plex 视角的文件路径")
    kind: str = Field(description="文件类型，如 local 或 strm")
    size: Optional[int] = Field(default=None, description="内容字节大小")


class IntegrationEventItem(BaseModel):
    """事件关联的电影或单集信息。"""

    model_config = ConfigDict(extra="ignore")

    type: str = Field(description="条目类型，如 movie 或 episode")
    title: Optional[str] = Field(default=None, description="片名或集名")
    show_title: Optional[str] = Field(default=None, description="剧集名")
    year: Optional[int] = Field(default=None, description="发行年份")
    season: Optional[int] = Field(default=None, description="季号")
    episode: Optional[int] = Field(default=None, description="集号")
    guids: list[str] = Field(default_factory=list, description="外部媒体编号清单")
    library_id: Optional[str] = Field(default=None, description="所属 Plex 媒体库编号")


class IntegrationEvent(BaseModel):
    """Cirvel 事件流中的单条事件。"""

    model_config = ConfigDict(extra="ignore")

    cursor: int = Field(description="单调递增游标")
    event_id: str = Field(description="事件唯一标识")
    type: str = Field(description="事件类型")
    time: Optional[int] = Field(default=None, description="事件 Unix 秒级时间戳")
    request_id: Optional[str] = Field(default=None, description="同一次请求的关联标识")
    item: Optional[IntegrationEventItem] = Field(default=None, description="关联媒体条目")
    deleted_parts: list[IntegrationEventPart] = Field(default_factory=list, description="已删除文件列表")
    remaining_parts: list[IntegrationEventPart] = Field(default_factory=list, description="仍留存文件列表")


class IntegrationEventsPage(BaseModel):
    """Cirvel `GET /cirvel/api/runtime/integration/v1/events` 响应。"""

    model_config = ConfigDict(extra="ignore")

    boot_id: str = Field(description="当前运行实例启动标识")
    latest_cursor: int = Field(default=0, ge=0, description="缓冲中最新事件游标")
    truncated: bool = Field(default=False, description="请求游标是否发生遗漏")
    events: list[IntegrationEvent] = Field(default_factory=list, description="本次返回的事件列表")


class PlexLibraryInfo(BaseModel):
    """单个 Plex 媒体库的目录概况。"""

    id: str = Field(description="媒体库编号")
    title: str = Field(description="媒体库名称")
    type: str = Field(description="媒体库类型，如 movie、show、artist")
    locations: list[str] = Field(default_factory=list, description="媒体库根目录列表")
    is_multi_root: bool = Field(default=False, description="是否挂了多个根目录")


class PlexServerStatus(BaseModel):
    """单个 Plex 服务器的探测与媒体库同步状态，不含访问令牌。"""

    name: str = Field(description="媒体服务器名称")
    host: str = Field(description="仅含协议、主机与端口的服务根地址")
    kind: ServerKind = Field(default="unknown", description="识别到的服务器形态")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器标识")
    cirvel_version: Optional[str] = Field(default=None, description="Cirvel 版本号")
    error: Optional[str] = Field(default=None, description="最近一次识别失败说明")
    libraries: list[PlexLibraryInfo] = Field(default_factory=list, description="已记住的媒体库信息")
    libraries_synced_at: Optional[float] = Field(default=None, description="最近一次成功读取媒体库时间戳")
    libraries_error: Optional[str] = Field(default=None, description="最近一次读取媒体库失败说明")


class EventCursorStatus(BaseModel):
    """单个 Cirvel 服务器的事件拉取游标状态。"""

    server_key: str = Field(description="游标持久化键")
    server_name: str = Field(description="所属媒体服务器名称")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器标识")
    boot_id: Optional[str] = Field(default=None, description="当前记录的启动标识")
    cursor: int = Field(default=0, ge=0, description="已确认消费的事件游标")
    truncated: bool = Field(default=False, description="最近是否发生过缓冲遗漏")
    notice: Optional[str] = Field(default=None, description="面向用户的提示说明")
    last_error: Optional[str] = Field(default=None, description="最近一次拉取失败说明")


class EventPollingStatus(BaseModel):
    """事件拉取骨架状态。"""

    enabled: bool = Field(default=False, description="事件拉取是否已启动")
    interval_seconds: int = Field(default=10, description="拉取间隔秒数")
    cursors: list[EventCursorStatus] = Field(default_factory=list, description="各服务器游标状态")
    pending_errors: dict[str, str] = Field(default_factory=dict, description="尚未取到初始游标的临时错误")


class PendingCleanupStatus(BaseModel):
    """已补回、等待 Plex 确认后清理的空文件夹状态。"""

    mp_dir: str = Field(description="补回的最内层文件夹路径")
    created_dirs: list[str] = Field(default_factory=list, description="由插件创建的各层文件夹（由内向外）")
    state: CleanupState = Field(default="pending", description="等待状态：pending 处理中，stuck 暂未确认")
    created_at: float = Field(description="首次补回时间戳")
    last_error: Optional[str] = Field(default=None, description="尚未完成的原因说明")


class DeleteSyncStatus(BaseModel):
    """MoviePilot 历史删除保护状态。"""

    active: bool = Field(default=False, description="当前是否生效")
    pending_cleanups: list[PendingCleanupStatus] = Field(default_factory=list, description="等待 Plex 确认的空文件夹")
    stuck_cleanups: list[PendingCleanupStatus] = Field(default_factory=list, description="暂时无法确认而保留的空文件夹")


class HostCompatStatus(BaseModel):
    """MoviePilot 宿主兼容性状态。"""

    history_deleted_supported: bool = Field(description="宿主整理历史删除事件是否包含目标路径字段")
    message: Optional[str] = Field(default=None, description="不兼容时的升级提示")


class CirvelStatusData(BaseModel):
    """Cirvel 插件最简状态输出。"""

    plugin_version: str = Field(description="插件版本")
    enabled: bool = Field(description="插件是否启用")
    host_compat: HostCompatStatus = Field(description="宿主兼容性状态")
    servers: list[PlexServerStatus] = Field(default_factory=list, description="已配置的 Plex 服务器状态")
    event_polling: EventPollingStatus = Field(description="Cirvel 事件拉取骨架状态")
    delete_sync: DeleteSyncStatus = Field(description="整理历史删除保护状态")

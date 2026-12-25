"""
Cirvel 插件状态接口、目录映射、删除同步与 integration/v1 事件的数据模型。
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

MappingSource = Literal["auto", "manual"]
CleanupState = Literal["pending", "stuck"]


class IntegrationInfo(BaseModel):
    """
    Cirvel `GET /cirvel/api/runtime/integration/v1/info` 响应模型。
    """

    model_config = ConfigDict(extra="ignore")

    api_version: int = Field(description="集成协议主版本")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器标识")
    version: Optional[str] = Field(default=None, description="Cirvel 版本号")
    boot_id: str = Field(description="当前运行实例启动标识")
    latest_cursor: int = Field(default=0, ge=0, description="当前最新事件游标")
    features: list[str] = Field(default_factory=list, description="支持的能力清单")


class IntegrationEventPart(BaseModel):
    """
    事件中单个被删或留存的媒体文件描述。
    """

    model_config = ConfigDict(extra="ignore")

    path: str = Field(description="Plex 视角的文件路径")
    kind: str = Field(description="文件类型，如 local 或 strm")
    size: Optional[int] = Field(default=None, description="内容字节大小，未知时为空")


class IntegrationEventItem(BaseModel):
    """
    事件关联的电影或单集元数据。
    """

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
    """
    Cirvel 事件流中的单条事件。
    """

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
    """
    Cirvel `GET /cirvel/api/runtime/integration/v1/events` 响应模型。
    """

    model_config = ConfigDict(extra="ignore")

    boot_id: str = Field(description="当前运行实例启动标识")
    latest_cursor: int = Field(default=0, ge=0, description="缓冲中最新事件游标")
    truncated: bool = Field(default=False, description="请求游标是否已发生截断或越界")
    events: list[IntegrationEvent] = Field(default_factory=list, description="本次返回的事件列表")


class PlexLibraryInfo(BaseModel):
    """
    单个 Plex 媒体库的根目录信息。
    """

    id: str = Field(description="Plex 媒体库编号")
    title: str = Field(description="媒体库名称")
    type: str = Field(description="媒体库类型，如 movie、show、artist")
    locations: list[str] = Field(default_factory=list, description="Plex 侧媒体库根目录列表")
    is_multi_root: bool = Field(default=False, description="是否配置了多个根目录")


class PlexServerStatus(BaseModel):
    """
    单个 Plex 服务器的探测与媒体库同步状态（不含令牌）。
    """

    name: str = Field(description="MoviePilot 中配置的媒体服务器名称")
    host: str = Field(description="标准化后的服务根地址")
    kind: ServerKind = Field(default="unknown", description="识别到的服务器形态")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器 machineIdentifier")
    cirvel_version: Optional[str] = Field(default=None, description="Cirvel 版本号")
    plex_version: Optional[str] = Field(default=None, description="Plex 版本号")
    api_version: Optional[int] = Field(default=None, description="integration API 主版本")
    boot_id: Optional[str] = Field(default=None, description="Cirvel 当前启动标识")
    features: list[str] = Field(default_factory=list, description="Cirvel 声明的能力列表")
    last_probed_at: Optional[float] = Field(default=None, description="最近一次探测时间戳")
    error: Optional[str] = Field(default=None, description="最近一次探测失败原因")
    libraries: list[PlexLibraryInfo] = Field(default_factory=list, description="已记住的媒体库根目录列表")
    libraries_synced_at: Optional[float] = Field(default=None, description="最近一次成功读取媒体库目录的时间戳")
    libraries_error: Optional[str] = Field(default=None, description="最近一次读取媒体库目录失败原因")


class ResolvedPathMapping(BaseModel):
    """
    已确定的 MoviePilot 目录与 Plex 目录对应关系。
    """

    server_name: str = Field(description="所属媒体服务器名称")
    plex_root: str = Field(description="Plex 侧目录路径")
    mp_root: str = Field(description="MoviePilot 侧目录路径")
    source: MappingSource = Field(description="映射来源：auto 自动推导或 manual 手动指定")
    library_names: list[str] = Field(default_factory=list, description="关联的 Plex 媒体库名称列表")
    matched_samples: int = Field(default=0, description="通过磁盘校验的样本数量")
    total_samples: int = Field(default=0, description="参与校验的样本总数")


class UnresolvedPathMapping(BaseModel):
    """
    未能自动确定、需要用户补充的 Plex 媒体库目录。
    """

    server_name: str = Field(description="所属媒体服务器名称")
    plex_root: str = Field(description="Plex 侧目录路径")
    library_names: list[str] = Field(default_factory=list, description="关联的 Plex 媒体库名称列表")
    reason: str = Field(description="无法自动确定的原因标识")
    detail: str = Field(default="", description="面向状态展示的中文说明")
    candidates: list[str] = Field(default_factory=list, description="已发现的候选 MoviePilot 目录列表")


class PathMappingStatus(BaseModel):
    """
    目录映射汇总状态。
    """

    resolved: list[ResolvedPathMapping] = Field(default_factory=list, description="已确定的目录映射")
    unresolved: list[UnresolvedPathMapping] = Field(default_factory=list, description="待用户补充的目录映射")


class EventCursorStatus(BaseModel):
    """
    单个 Cirvel 服务器的事件拉取游标状态。
    """

    server_key: str = Field(description="游标持久化键")
    server_name: str = Field(description="所属媒体服务器名称")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器标识")
    boot_id: Optional[str] = Field(default=None, description="已记录的启动标识")
    cursor: int = Field(default=0, ge=0, description="已确认消费的事件游标")
    last_poll_at: Optional[float] = Field(default=None, description="最近一次拉取时间戳")
    last_event_at: Optional[float] = Field(default=None, description="最近一次收到事件时间戳")
    truncated_count: int = Field(default=0, ge=0, description="累计发生事件截断次数")
    last_truncated_at: Optional[float] = Field(default=None, description="最近一次截断时间戳")
    boot_change_count: int = Field(default=0, ge=0, description="累计检测到服务重启次数")
    last_boot_change_at: Optional[float] = Field(default=None, description="最近一次检测到服务重启时间戳")
    last_error: Optional[str] = Field(default=None, description="最近一次拉取错误")


class EventPollingStatus(BaseModel):
    """
    integration/v1 事件拉取骨架状态。
    """

    enabled: bool = Field(default=False, description="事件拉取当前是否已启动")
    interval_seconds: int = Field(default=10, description="拉取间隔秒数")
    cursors: list[EventCursorStatus] = Field(default_factory=list, description="各服务器游标状态")


class CleanupTargetInfo(BaseModel):
    """
    待收尾空目录在单个 Plex 媒体库中的跟踪目标。
    """

    server_name: str = Field(description="目标 Plex 服务器名称")
    section_id: str = Field(description="目标 Plex 媒体库编号")
    section_type: str = Field(description="目标 Plex 媒体库类型")
    plex_dir: str = Field(description="Plex 视角下的待扫描目录路径")
    scan_sent: bool = Field(default=False, description="是否已发送过局部扫描")
    last_scan_at: Optional[float] = Field(default=None, description="最近一次发送局部扫描的时间戳")
    scan_attempts: int = Field(default=0, ge=0, description="局部扫描发送次数")
    confirmed_gone: bool = Field(default=False, description="是否已确认 Plex 摘除该目录下全部本地版本")
    last_error: Optional[str] = Field(default=None, description="最近一次查询或扫描错误")


class PendingCleanupStatus(BaseModel):
    """
    已补回、等待 Plex 脱钩后清理的空目录记录。
    """

    mp_dir: str = Field(description="补回的最内层 MoviePilot 目录路径")
    mp_root: Optional[str] = Field(default=None, description="所属 MoviePilot 媒体库根目录边界")
    created_dirs: list[str] = Field(default_factory=list, description="由插件创建的各层目录，按由内向外排列")
    state: CleanupState = Field(default="pending", description="当前收尾状态：pending 等待中，stuck 暂未确认")
    created_at: float = Field(description="首次补回目录时间戳")
    updated_at: float = Field(description="最近一次状态更新时间戳")
    attempts: int = Field(default=0, ge=0, description="后台检查次数")
    last_error: Optional[str] = Field(default=None, description="尚未完成或卡住的原因说明")
    targets: list[CleanupTargetInfo] = Field(default_factory=list, description="需要确认脱钩的 Plex 目标列表")


class CleanupRecordStatus(BaseModel):
    """
    已收尾的目录保护记录摘要。
    """

    mp_dir: str = Field(description="处理的 MoviePilot 目录路径")
    outcome: str = Field(description="收尾结果标识")
    removed_dirs: list[str] = Field(default_factory=list, description="实际删除的自建空目录列表")
    finished_at: float = Field(description="完成时间戳")
    detail: Optional[str] = Field(default=None, description="补充说明")


class DeleteSyncStatus(BaseModel):
    """
    MoviePilot 历史删除联动 Plex 更新状态。
    """

    active: bool = Field(default=False, description="当前是否处于生效状态")
    pending_cleanups: list[PendingCleanupStatus] = Field(default_factory=list, description="等待收尾的补回目录")
    stuck_cleanups: list[PendingCleanupStatus] = Field(default_factory=list, description="暂未确认而保留的空目录")
    recent_results: list[CleanupRecordStatus] = Field(default_factory=list, description="近期已完成的收尾记录")


class HostCompatStatus(BaseModel):
    """
    当前 MoviePilot 宿主事件契约兼容性状态。
    """

    history_deleted_supported: bool = Field(description="宿主 HistoryDeletedEventData 是否包含 dest 等新字段")
    message: Optional[str] = Field(default=None, description="不兼容时的升级提示")


class CirvelStatusData(BaseModel):
    """
    Cirvel 插件最简状态输出，供后续页面和外部检查使用。
    """

    plugin_version: str = Field(description="插件版本")
    enabled: bool = Field(description="插件是否启用")
    host_compat: HostCompatStatus = Field(description="宿主兼容性状态")
    servers: list[PlexServerStatus] = Field(default_factory=list, description="已配置的 Plex 服务器状态")
    path_mappings: PathMappingStatus = Field(default_factory=PathMappingStatus, description="MoviePilot 与 Plex 目录映射状态")
    event_polling: EventPollingStatus = Field(description="Cirvel 事件拉取骨架状态")
    delete_sync: DeleteSyncStatus = Field(description="历史删除同步状态")

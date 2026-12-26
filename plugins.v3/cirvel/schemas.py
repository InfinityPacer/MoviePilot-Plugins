"""
Cirvel 插件状态接口、删除保护、联动清理与 integration/v1 事件的数据模型。
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ServerKind = Literal["official_plex", "cirvel_legacy", "cirvel_integration", "unknown"]


class IntegrationInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    api_version: int = Field(description="集成协议主版本")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器标识")
    version: Optional[str] = Field(default=None, description="Cirvel 版本号")
    boot_id: str = Field(description="当前运行实例启动标识")
    latest_cursor: int = Field(default=0, ge=0, description="当前最新事件游标")
    features: list[str] = Field(default_factory=list, description="支持的能力清单")


class IntegrationEventPart(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str = Field(description="Plex 视角的文件路径")
    kind: str = Field(description="文件类型，如 local 或 strm")
    size: Optional[int] = Field(default=None, description="内容字节大小")


class IntegrationEventItem(BaseModel):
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
    model_config = ConfigDict(extra="ignore")

    boot_id: str = Field(description="当前运行实例启动标识")
    latest_cursor: int = Field(default=0, ge=0, description="缓冲中最新事件游标")
    truncated: bool = Field(default=False, description="请求游标是否发生遗漏")
    events: list[IntegrationEvent] = Field(default_factory=list, description="本次返回的事件列表")


class PlexLibraryInfo(BaseModel):
    id: str = Field(description="媒体库编号")
    title: str = Field(description="媒体库名称")
    type: str = Field(description="媒体库类型，如 movie、show")
    locations: list[str] = Field(default_factory=list, description="媒体库根目录列表")
    is_multi_root: bool = Field(default=False, description="是否挂了多个根目录")


class PlexServerStatus(BaseModel):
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
    server_key: str = Field(description="游标持久化键")
    server_name: str = Field(description="所属媒体服务器名称")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器标识")
    boot_id: Optional[str] = Field(default=None, description="当前记录的启动标识")
    cursor: int = Field(default=0, ge=0, description="已确认消费的事件游标")
    truncated: bool = Field(default=False, description="最近是否发生过缓冲遗漏")
    notice: Optional[str] = Field(default=None, description="面向用户的提示说明")
    last_error: Optional[str] = Field(default=None, description="最近一次拉取失败说明")


class EventPollingStatus(BaseModel):
    enabled: bool = Field(default=False, description="事件拉取是否已启动")
    interval_seconds: int = Field(default=10, description="拉取间隔秒数")
    cursors: list[EventCursorStatus] = Field(default_factory=list, description="各服务器游标状态")
    pending_errors: dict[str, str] = Field(default_factory=dict, description="尚未取到初始游标的临时错误")


class PendingCleanupStatus(BaseModel):
    mp_dir: str = Field(description="补回的最内层文件夹路径")
    created_dirs: list[str] = Field(default_factory=list, description="由插件创建的各层文件夹（由内向外）")
    recreated_at: float = Field(description="最后一次补回的时间戳")
    last_error: Optional[str] = Field(default=None, description="尚未确认的原因说明")


class DeleteSyncStatus(BaseModel):
    active: bool = Field(default=False, description="当前是否生效")
    pending_cleanups: list[PendingCleanupStatus] = Field(default_factory=list, description="等待清理的临时空文件夹")


class ManifestFileEntry(BaseModel):
    """联动清理清单中的单个本地待删文件快照。"""

    path: str = Field(description="本地文件绝对路径")
    storage: str = Field(default="local", description="所属存储标识，联动清理文件阶段仅限 local")
    role: Literal["source", "companion"] = Field(default="source", description="文件角色：source 源文件，companion 种子附带文件")
    size: int = Field(ge=0, description="登记时的文件字节大小")
    file_id: str = Field(description="登记时的文件系统与文件编号，格式 dev:ino")
    mtime_ns: int = Field(description="登记时的纳秒级修改时间")
    save_path: Optional[str] = Field(default=None, description="所在下载目录或上级目录路径")
    save_path_dev: Optional[int] = Field(default=None, description="所在下载目录登记时的文件系统编号")
    done: bool = Field(default=False, description="是否已确认删除")


class ManifestTorrentEntry(BaseModel):
    """联动清理清单中的单个关联种子任务。"""

    downloader: str = Field(description="下载器配置名称")
    downloader_type: str = Field(default="", description="下载器类型，如 qbittorrent、transmission、rtorrent")
    hash: str = Field(description="小写种子哈希")
    name: str = Field(default="", description="种子名称")
    total_size: int = Field(default=0, ge=0, description="种子总字节数")
    save_path: str = Field(description="映射后的本地保存目录")
    cleanup_stop_dir: Optional[str] = Field(default=None, description="移除种子后清理空文件夹的停止边界目录")
    save_path_dev: Optional[int] = Field(default=None, description="保存目录登记时的文件系统编号")
    unwanted_file_ids: list[int] = Field(default_factory=list, description="种子保留时需设为不下载的文件编号列表")
    done: bool = Field(default=False, description="是否已收尾")
    outcome: Optional[str] = Field(default=None, description="收尾结论，如 removed、kept_remaining_files、already_gone")


class ManifestHistorySnapshot(BaseModel):
    """联动清理清单中的整理记录快照，用于重启续做前核对记录未被重新整理覆盖。"""

    history_id: int = Field(description="整理记录编号")
    src: str = Field(description="源文件路径")
    src_storage: str = Field(default="local", description="源存储标识")
    dest: str = Field(description="媒体库目标路径")
    dest_storage: str = Field(default="local", description="目标存储标识")
    date: Optional[str] = Field(default=None, description="整理记录时间戳")
    mode: Optional[str] = Field(default=None, description="整理模式")
    title: Optional[str] = Field(default=None, description="媒体标题")
    year: Optional[str] = Field(default=None, description="年份")
    seasons: Optional[str] = Field(default=None, description="季范围")
    episodes: Optional[str] = Field(default=None, description="集范围")
    downloader: Optional[str] = Field(default=None, description="记录关联下载器")
    download_hash: Optional[str] = Field(default=None, description="记录关联种子哈希")
    src_size: Optional[int] = Field(default=None, description="整理时登记的源文件大小")
    src_mtime_ns: Optional[int] = Field(default=None, description="整理时登记的源文件纳秒修改时间")
    src_mtime: Optional[float] = Field(default=None, description="整理时登记的源文件秒级修改时间")
    dest_size: Optional[int] = Field(default=None, description="整理时登记的目标文件大小")
    dest_dev: Optional[int] = Field(default=None, description="整理时登记的目标文件设备号")
    done: bool = Field(default=False, description="整理记录与下载文件状态是否均已清理并复核")


class CleanupManifest(BaseModel):
    """动手前持久化的不可逆清理执行清单。"""

    manifest_id: str = Field(description="清单唯一标识")
    kind: Literal["plex_delete", "history_source_cleanup"] = Field(default="plex_delete", description="清理来源类型")
    event_id: Optional[str] = Field(default=None, description="来源 Cirvel 事件标识")
    server_key: Optional[str] = Field(default=None, description="来源服务器游标键")
    title: str = Field(description="展示用片名或路径摘要")
    created_at: float = Field(description="创建时间戳")
    min_seeding_seconds: Optional[int] = Field(default=None, description="可选最小做种时长要求，联动清理为空")
    files: list[ManifestFileEntry] = Field(default_factory=list, description="待删本地文件清单")
    torrents: list[ManifestTorrentEntry] = Field(default_factory=list, description="待核对或移除的关联种子清单")
    history: Optional[ManifestHistorySnapshot] = Field(default=None, description="待清理的主整理记录快照")
    companion_histories: list[ManifestHistorySnapshot] = Field(default_factory=list, description="随附带文件一并清理的整理记录快照")
    last_error: Optional[str] = Field(default=None, description="最近一次暂停或重试原因")
    retry_after: float = Field(default=0.0, description="下次自动重试时间戳")
    attempts: int = Field(default=0, ge=0, description="已重试次数")


class PendingRetryItem(BaseModel):
    """尚未生成执行清单、因临时条件不满足而等待从头重查的清理任务。"""

    retry_id: str = Field(description="重试项唯一标识")
    kind: Literal["plex_delete", "history_source_cleanup"] = Field(description="来源类型")
    title: str = Field(description="展示用标题")
    server_key: Optional[str] = Field(default=None, description="来源服务器键")
    event: Optional[IntegrationEvent] = Field(default=None, description="待重查的 Cirvel 删除事件")
    history_src: Optional[str] = Field(default=None, description="历史页删除的源文件路径")
    history_id: Optional[int] = Field(default=None, description="历史页删除的记录编号")
    history_hash: Optional[str] = Field(default=None, description="历史页删除关联的种子哈希")
    reason: str = Field(description="暂停原因")
    created_at: float = Field(description="首次入队时间戳")
    retry_after: float = Field(default=0.0, description="下次重试时间戳")
    attempts: int = Field(default=0, ge=0, description="已尝试次数")


class DownloadDeletedTorrentSnapshot(BaseModel):
    """缓存主程序移除主种前广播的任务快照，供后续按种子名与总大小识别另存辅种。"""

    hash: str = Field(description="小写种子哈希")
    downloader: Optional[str] = Field(default=None, description="所属下载器")
    title: str = Field(description="原始种子名称")
    total_size: int = Field(default=0, ge=0, description="种子总字节数")
    save_path: Optional[str] = Field(default=None, description="映射后的保存目录")
    content_path: Optional[str] = Field(default=None, description="映射后的内容路径")
    recorded_at: float = Field(description="记录时间戳")


class AttentionItem(BaseModel):
    """面向用户的「需要处理的事」条目。"""

    item_id: str = Field(description="条目去重标识")
    title: str = Field(description="片名或种子名称")
    reason: str = Field(description="未自动清理的原因与后续处理说明")
    location: Optional[str] = Field(default=None, description="相关文件或目录位置")
    size: Optional[int] = Field(default=None, description="相关文件或种子大小（字节）")
    retryable: bool = Field(default=False, description="条件恢复后是否会自动继续")
    created_at: float = Field(description="记录时间戳")


class RecentCleanupActivity(BaseModel):
    """面向用户的「最近做了什么」条目。"""

    activity_id: str = Field(description="动态唯一标识")
    kind: Literal["plex_delete", "history_source_cleanup"] = Field(description="动作来源")
    title: str = Field(description="片名或文件摘要")
    summary: str = Field(description="简明中文结果说明")
    deleted_files: list[str] = Field(default_factory=list, description="已删除的本地文件路径")
    removed_torrents: list[str] = Field(default_factory=list, description="已移除的种子标识（下载器/哈希）")
    kept_torrents: list[str] = Field(default_factory=list, description="因仍有其余文件而保留的种子标识")
    removed_dirs: list[str] = Field(default_factory=list, description="移除种子后已清理的空文件夹")
    deleted_history_ids: list[int] = Field(default_factory=list, description="已删除的整理记录编号")
    completed_at: float = Field(description="完成时间戳")


class LinkedCleanupStatus(BaseModel):
    """联动清理运行状态、待处理事项与最近动态。"""

    enabled: bool = Field(default=False, description="联动清理开关状态")
    protected_tags: list[str] = Field(default_factory=list, description="保护标签列表")
    active_manifests: list[CleanupManifest] = Field(default_factory=list, description="执行中或待续做的清理清单")
    pending_retries: list[PendingRetryItem] = Field(default_factory=list, description="等待从头重查的清理任务")
    attention_items: list[AttentionItem] = Field(default_factory=list, description="需要用户关注或等待恢复的事项")
    recent_activities: list[RecentCleanupActivity] = Field(default_factory=list, description="最近完成的联动清理动态")


class HostCompatStatus(BaseModel):
    history_deleted_supported: bool = Field(description="宿主整理历史删除事件是否包含目标路径字段")
    message: Optional[str] = Field(default=None, description="不兼容时的升级提示")


class CirvelStatusData(BaseModel):
    plugin_version: str = Field(description="插件版本")
    enabled: bool = Field(description="插件是否启用")
    host_compat: HostCompatStatus = Field(description="宿主兼容性状态")
    servers: list[PlexServerStatus] = Field(default_factory=list, description="已配置的 Plex 服务器状态")
    event_polling: EventPollingStatus = Field(default_factory=EventPollingStatus, description="Cirvel 事件拉取状态")
    delete_sync: DeleteSyncStatus = Field(default_factory=DeleteSyncStatus, description="整理历史删除保护状态")
    linked_cleanup: LinkedCleanupStatus = Field(default_factory=LinkedCleanupStatus, description="联动清理状态")

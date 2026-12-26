"""
Cirvel 插件状态接口、Hook 接收、删除保护与联动清理的数据模型。
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

AttentionCategory = Literal[
    "downloader_offline",
    "disk_offline",
    "torrent_active",
    "protected_tag",
    "cloud_ambiguous",
    "cloud_rate_limit",
    "release_confirm",
    "manual_check",
]
MediaTypeKind = Literal["movie", "tv"]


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

    event_id: str = Field(description="事件唯一标识")
    type: str = Field(description="事件类型")
    time: Optional[int] = Field(default=None, description="事件 Unix 秒级时间戳")
    request_id: Optional[str] = Field(default=None, description="同一次请求的关联标识")
    item: Optional[IntegrationEventItem] = Field(default=None, description="关联媒体条目")
    deleted_parts: list[IntegrationEventPart] = Field(default_factory=list, description="已删除文件列表")
    remaining_parts: list[IntegrationEventPart] = Field(default_factory=list, description="仍留存文件列表")


class PlexLibraryInfo(BaseModel):
    id: str = Field(description="媒体库编号")
    title: str = Field(description="媒体库名称")
    type: str = Field(description="媒体库类型，如 movie、show")
    locations: list[str] = Field(default_factory=list, description="媒体库根目录列表")
    is_multi_root: bool = Field(default=False, description="是否挂了多个根目录")


class PlexServerStatus(BaseModel):
    name: str = Field(description="媒体服务器名称")
    host: str = Field(description="仅含协议、主机与端口的服务根地址")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器标识（machineIdentifier）")
    error: Optional[str] = Field(default=None, description="最近一次读取身份失败说明")
    libraries: list[PlexLibraryInfo] = Field(default_factory=list, description="已记住的媒体库信息")
    libraries_synced_at: Optional[float] = Field(default=None, description="最近一次成功读取媒体库时间戳")
    libraries_error: Optional[str] = Field(default=None, description="最近一次读取媒体库失败说明")


class DownloaderStatusItem(BaseModel):
    """单个已启用下载器的在线状态，供设置页只读展示。"""

    name: str = Field(description="下载器名称")
    type: str = Field(default="", description="下载器类型，如 qbittorrent、transmission")
    online: bool = Field(default=False, description="当前是否在线")


class CirvelConnectionStatus(BaseModel):
    """插件与 Cirvel 的推送连接概况，供管理页展示。"""

    connected: bool = Field(default=False, description="是否已收到过来自 Cirvel 的消息")
    last_message_at: Optional[float] = Field(default=None, description="最近一次收到 Cirvel 消息的 Unix 秒级时间戳")
    last_server_uuid: Optional[str] = Field(default=None, description="最近一次通信的 Plex 服务器标识")
    last_server_name: Optional[str] = Field(default=None, description="最近一次通信的媒体服务器名称")
    plugin_key: str = Field(default="", description="当前插件密钥，供管理页展示与复制")


class PendingCleanupStatus(BaseModel):
    mp_dir: str = Field(description="补回的最内层文件夹路径")
    created_dirs: list[str] = Field(default_factory=list, description="由插件创建的各层文件夹（由内向外）")
    recreated_at: float = Field(description="最后一次补回的时间戳")
    last_error: Optional[str] = Field(default=None, description="尚未确认的原因说明")


class DeleteSyncStatus(BaseModel):
    active: bool = Field(default=False, description="当前是否生效")
    pending_cleanups: list[PendingCleanupStatus] = Field(default_factory=list, description="等待清理的临时空文件夹")


class TaskFileItem(BaseModel):
    """联动清理任务中的单个本地待删文件。"""

    path: str = Field(description="本地文件绝对路径")
    role: Literal["source", "companion"] = Field(default="source", description="文件角色：source 源文件，companion 种子其余文件")
    size: Optional[int] = Field(default=None, ge=0, description="文件字节大小")
    freed_size: int = Field(default=0, ge=0, description="实际释放的字节数，仅删掉最后一份硬链接时计入")
    done: bool = Field(default=False, description="是否已删除")


class TaskTorrentItem(BaseModel):
    """联动清理任务中的单个关联种子。"""

    downloader: str = Field(description="下载器配置名称")
    hash: str = Field(description="小写种子哈希")
    raw_hash: str = Field(default="", description="下载器原始哈希")
    name: str = Field(default="", description="种子名称")
    action: Literal["remove", "keep"] = Field(default="keep", description="收尾动作：remove 移除，keep 保留并设为不下载")
    save_path: str = Field(default="", description="映射后的本地保存目录")
    cleanup_stop_dir: str = Field(default="", description="移除种子后清理空文件夹的停止边界")
    unwanted_file_ids: list[int] = Field(default_factory=list, description="保留种子时需设为不下载的文件编号")
    remaining_videos: list[str] = Field(default_factory=list, description="保留种子中剩余视频文件名")
    torrent_file_paths: list[str] = Field(default_factory=list, description="种子清单中的本地文件路径，供清理空目录")
    torrent_done: bool = Field(default=False, description="种子操作是否已完成")
    rmdir_done: bool = Field(default=False, description="移除种子后的空文件夹清理是否已完成")


class TaskHistoryItem(BaseModel):
    """整理记录绑定快照，用于等待期间检测重新整理并按编号核销。"""

    history_id: int = Field(description="整理记录编号")
    src: str = Field(description="源文件路径")
    src_storage: str = Field(default="local", description="源存储标识")
    dest: str = Field(description="媒体库目标路径")
    dest_storage: str = Field(default="local", description="目标存储标识")
    date: Optional[str] = Field(default=None, description="整理记录时间")
    downloader: Optional[str] = Field(default=None, description="记录关联下载器")
    download_hash: Optional[str] = Field(default=None, description="记录关联种子哈希")
    src_size: Optional[int] = Field(default=None, description="整理时登记的源文件大小")
    src_dev: Optional[int] = Field(default=None, description="整理时登记的源文件设备号")
    dest_size: Optional[int] = Field(default=None, description="整理时登记的目标文件大小")
    dest_dev: Optional[int] = Field(default=None, description="整理时登记的目标文件设备号")
    title: Optional[str] = Field(default=None, description="整理记录里的片名")
    year: Optional[int] = Field(default=None, description="整理记录里的年份")
    media_type: Optional[MediaTypeKind] = Field(default=None, description="电影或剧集")
    image: Optional[str] = Field(default=None, description="整理记录里已有的海报地址")
    done: bool = Field(default=False, description="记录与下载文件状态是否已核销")


class CleanupTask(BaseModel):
    """联动清理统一任务：一个待清理文件一张任务，覆盖等待、重试、续做与作废全过程。"""

    task_id: str = Field(description="任务唯一标识")
    kind: Literal["plex_delete", "history_source_cleanup", "cloud_delete", "cloud_strm_delete", "release_source"] = Field(default="plex_delete", description="任务来源")
    phase: Literal["waiting", "executing"] = Field(default="waiting", description="当前阶段：waiting 等待规划，executing 执行中")
    title: str = Field(description="展示用片名或文件名")
    media_title: Optional[str] = Field(default=None, description="作品片名或剧名")
    year: Optional[int] = Field(default=None, description="发行年份")
    media_type: Optional[MediaTypeKind] = Field(default=None, description="电影或剧集")
    poster: Optional[str] = Field(default=None, description="来自整理记录的已有海报地址")
    created_at: float = Field(description="创建时间戳")
    event_key: Optional[str] = Field(default=None, description="来源事件去重键")
    request_id: Optional[str] = Field(default=None, description="同一次删除请求的关联标识")
    server_key: Optional[str] = Field(default=None, description="来源 Plex 服务器键")
    part_path: Optional[str] = Field(default=None, description="Plex 被删文件路径")
    part_kind: Literal["local", "strm"] = Field(default="local", description="Plex 被删文件种类")
    part_size: Optional[int] = Field(default=None, description="Plex 被删文件大小")
    item_type: Optional[str] = Field(default=None, description="媒体条目类型，如 movie 或 episode")
    library_id: Optional[str] = Field(default=None, description="所属 Plex 媒体库编号")
    event_time: Optional[float] = Field(default=None, description="删除事件发生时间戳")
    remaining_strms: list[IntegrationEventPart] = Field(default_factory=list, description="同条目留存的 STRM 版本")
    mapping_id: Optional[str] = Field(default=None, description="创建删网盘任务时命中的目录对应标识")
    cloud_source: Optional[Literal["history", "mapping"]] = Field(default=None, description="网盘目标来源：整理记录或目录对应")
    cloud_storage: Optional[str] = Field(default=None, description="目标网盘存储标识")
    cloud_path: Optional[str] = Field(default=None, description="目标网盘文件路径")
    cloud_history_sizes: list[int] = Field(default_factory=list, description="绑定整理记录可供核对的有效大小列表")
    empty_dir_rounds: int = Field(default=0, ge=0, description="网盘目录存在但列举为空的连续轮数")
    history_src: Optional[str] = Field(default=None, description="历史页删除的源文件路径")
    history_src_dev: Optional[int] = Field(default=None, description="历史页源文件设备号")
    history_src_ino: Optional[int] = Field(default=None, description="历史页源文件编号")
    history_src_size: Optional[int] = Field(default=None, description="历史页删除记录的源文件大小")
    history_hash: Optional[str] = Field(default=None, description="历史页删除记录的种子哈希")
    history_id: Optional[int] = Field(default=None, description="历史页记录编号")
    anchor_name: Optional[str] = Field(default=None, description="缓存的主种名称，供主种移除后重试继续匹配另存辅种")
    anchor_total_size: Optional[int] = Field(default=None, description="缓存的主种总字节数")
    anchor_rel_path: Optional[str] = Field(default=None, description="缓存的种子内相对文件路径")
    source_cleanup_stop_dir: Optional[str] = Field(default=None, description="无关联种子时清理源上级空目录的停止边界")
    offline_downloaders: list[str] = Field(default_factory=list, description="本次清理时离线而未处理的其他下载器")
    post_exec_defer: Optional[dict[str, Any]] = Field(default=None, description="部分收尾完成后继续等待的原因与参数")
    bound_history: Optional[TaskHistoryItem] = Field(default=None, description="首次匹配绑定的主整理记录")
    files: list[TaskFileItem] = Field(default_factory=list, description="待删本地文件清单")
    torrents: list[TaskTorrentItem] = Field(default_factory=list, description="待收尾关联种子清单")
    histories: list[TaskHistoryItem] = Field(default_factory=list, description="待清理整理记录清单")
    last_category: AttentionCategory = Field(default="manual_check", description="最近一次暂停或等待的原因分类")
    last_reason: Optional[str] = Field(default=None, description="最近一次暂停或等待的中文原因与建议")
    last_location: Optional[str] = Field(default=None, description="相关路径")
    last_size: Optional[int] = Field(default=None, description="相关字节大小")
    retry_after: float = Field(default=0.0, description="下次自动重试时间戳")
    manual_retry_only: bool = Field(default=False, description="仅用户手动点重试时再次执行，不自动定时重试")
    attempts: int = Field(default=0, ge=0, description="已重试次数")


class DownloadDeletedTorrentSnapshot(BaseModel):
    """缓存主程序移除主种前广播的任务快照，供按名称与总大小识别另存辅种。"""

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
    year: Optional[int] = Field(default=None, description="发行年份")
    category: AttentionCategory = Field(default="manual_check", description="原因分类")
    reason: str = Field(description="原因与处理建议")
    location: Optional[str] = Field(default=None, description="相关文件或目录位置")
    size: Optional[int] = Field(default=None, description="相关文件或种子大小（字节）")
    retryable: bool = Field(default=False, description="条件恢复后是否会自动继续")
    created_at: float = Field(description="记录时间戳")


class CleanupFileRecord(BaseModel):
    """最近动态中的单个已删文件记录。"""

    name: str = Field(description="文件名")
    path: str = Field(description="文件路径")
    storage: str = Field(default="local", description="所属存储标识，本地为 local")
    size: Optional[int] = Field(default=None, ge=0, description="文件字节大小")
    freed_size: int = Field(default=0, ge=0, description="实际释放的字节数")


class CleanupTorrentRecord(BaseModel):
    """最近动态中的单个种子处理记录。"""

    name: str = Field(description="种子名称")
    downloader: str = Field(description="所属下载器名称")
    hash: str = Field(default="", description="种子哈希，用于按种子本身合并计数")
    reason: Optional[str] = Field(default=None, description="保留原因（已移除时为空）")


class RecentCleanupActivity(BaseModel):
    """面向用户的「最近做了什么」条目，覆盖入库、联动清理与释放本地。"""

    activity_id: str = Field(description="动态唯一标识")
    kind: Literal["plex_delete", "history_source_cleanup", "cloud_delete", "release_local", "library_new", "server_alert"] = Field(description="动作来源")
    title: str = Field(description="片名或文件摘要")
    year: Optional[int] = Field(default=None, description="发行年份")
    media_type: Optional[MediaTypeKind] = Field(default=None, description="电影或剧集")
    poster: Optional[str] = Field(default=None, description="竖版海报地址")
    backdrop: Optional[str] = Field(default=None, description="横版剧照或背景图地址")
    item_count: int = Field(default=1, ge=1, description="同一次删除或入库汇总合并的条目数")
    counted_item_keys: list[str] = Field(default_factory=list, description="已计入合并条数的去重条目键")
    summary: str = Field(description="简明中文结果说明")
    deleted_files: list[CleanupFileRecord] = Field(default_factory=list, description="已删除的本地文件列表")
    removed_torrents: list[CleanupTorrentRecord] = Field(default_factory=list, description="已移除的种子列表")
    kept_torrents: list[CleanupTorrentRecord] = Field(default_factory=list, description="留下的种子及原因列表")
    kept_notes: list[str] = Field(default_factory=list, description="其余未处理或保留的说明")
    removed_dirs: list[str] = Field(default_factory=list, description="已清理的空文件夹")
    deleted_history_count: int = Field(default=0, ge=0, description="已删除的整理记录条数")
    deleted_history_ids: list[int] = Field(default_factory=list, description="已删除的整理记录编号")
    freed_bytes: int = Field(default=0, ge=0, description="本次合计释放字节数")
    completed_at: float = Field(description="完成时间戳")


class CleanupTaskActionRequest(BaseModel):
    """联动清理任务「立即重试」或「忽略」接口的请求体。"""

    task_id: str = Field(description="待处理任务或事项标识")


class LinkedCleanupStatus(BaseModel):
    """联动清理运行状态、进行中任务、需要处理事项与最近动态。"""

    enabled: bool = Field(default=False, description="联动清理开关状态")
    protected_tags: list[str] = Field(default_factory=list, description="保护标签列表")
    tasks: list[CleanupTask] = Field(default_factory=list, description="等待或执行中的联动清理任务")
    attention_items: list[AttentionItem] = Field(default_factory=list, description="需要用户关注或等待恢复的事项")
    recent_activities: list[RecentCleanupActivity] = Field(default_factory=list, description="最近完成的联动清理动态")


class CloudPathMapping(BaseModel):
    """Plex STRM 目录与 MoviePilot 网盘存储目录的对应关系。"""

    mapping_id: str = Field(default="", description="映射稳定标识")
    plex_prefix: str = Field(description="Plex 视角的 STRM 目录绝对路径")
    storage: str = Field(description="MoviePilot 非本地存储实例 ID")
    storage_name: str = Field(default="", description="存储展示名称")
    cloud_prefix: str = Field(description="网盘存储内的目录绝对路径")
    server_id: Optional[str] = Field(default=None, description="可选限定所属 Plex 服务器标识")


class CloudPathMappingInput(BaseModel):
    """保存目录对应时的单条输入。"""

    plex_prefix: str = Field(description="Plex 视角的 STRM 目录绝对路径")
    storage: str = Field(description="MoviePilot 非本地存储实例 ID")
    cloud_prefix: str = Field(description="网盘存储内的目录绝对路径")
    server_id: Optional[str] = Field(default=None, description="可选限定所属 Plex 服务器标识")


class SaveCloudMappingsRequest(BaseModel):
    """保存全部目录对应关系的请求体。"""

    mappings: list[CloudPathMappingInput] = Field(default_factory=list, description="完整目录对应列表")


class CloudMappingsData(BaseModel):
    """删网盘文件开关状态与当前生效的目录对应列表。"""

    enabled: bool = Field(default=False, description="是否启用删网盘文件")
    mappings: list[CloudPathMapping] = Field(default_factory=list, description="当前生效的目录对应列表")


class PlexDirectoryCandidate(BaseModel):
    """可选的 Plex 媒体库根目录项（已排除虚拟库）。"""

    server_name: str = Field(description="媒体服务器名称")
    server_id: Optional[str] = Field(default=None, description="Plex 服务器标识")
    library_id: str = Field(description="媒体库编号")
    library_title: str = Field(description="媒体库名称")
    library_type: str = Field(description="媒体库类型")
    path: str = Field(description="目录绝对路径")


class CloudStorageInfo(BaseModel):
    """可选的非本地网盘存储实例。"""

    id: str = Field(description="存储实例 ID")
    name: str = Field(description="存储展示名称")
    type: str = Field(description="存储提供方类型")


class CloudDirectoryCandidate(BaseModel):
    """网盘存储下可选择的子目录。"""

    name: str = Field(description="目录名称")
    path: str = Field(description="目录绝对路径")


class CloudMappingCandidatesData(BaseModel):
    """两边可选目录候选列表。"""

    plex_roots: list[PlexDirectoryCandidate] = Field(default_factory=list, description="Plex 媒体库根目录（已过滤虚拟库）")
    plex_subdirs: list[str] = Field(default_factory=list, description="指定 Plex 目录下的直接子目录")
    plex_error: Optional[str] = Field(default=None, description="读取 Plex 目录失败时的中文提示")
    storages: list[CloudStorageInfo] = Field(default_factory=list, description="已配置的非本地存储列表")
    cloud_dirs: list[CloudDirectoryCandidate] = Field(default_factory=list, description="指定网盘目录下的直接子目录")
    cloud_error: Optional[str] = Field(default=None, description="读取网盘目录失败时的中文提示")


class CloudMappingPreviewRequest(BaseModel):
    """保存前试算一条目录对应关系的请求体。"""

    plex_prefix: str = Field(description="Plex 视角的 STRM 目录路径")
    storage: str = Field(description="MoviePilot 非本地存储实例 ID")
    cloud_prefix: str = Field(description="网盘存储内的目录路径")
    server_id: Optional[str] = Field(default=None, description="可选限定所属 Plex 服务器标识")
    sample_limit: int = Field(default=5, ge=1, le=20, description="抽样 STRM 条数上限")


class CloudMappingPreviewItem(BaseModel):
    """单条现有 STRM 的试算结果。"""

    plex_path: str = Field(description="Plex 中的 STRM 路径")
    mapped_cloud_path: str = Field(description="按规则换算出的网盘目标路径或查找前缀")
    status: Literal["matched", "missing", "ambiguous", "is_dir", "error"] = Field(description="试算结论")
    matched_path: Optional[str] = Field(default=None, description="在网盘上查到的唯一文件路径")
    matched_size: Optional[int] = Field(default=None, description="查到的网盘文件大小（字节）")
    message: str = Field(description="中文说明")


class CloudMappingPreviewData(BaseModel):
    """目录对应试算汇总结果。"""

    plex_prefix: str = Field(description="规范化后的 Plex 目录路径")
    storage: str = Field(description="目标网盘存储 ID")
    storage_name: str = Field(default="", description="目标网盘存储名称")
    cloud_prefix: str = Field(description="规范化后的网盘目录路径")
    sample_count: int = Field(default=0, ge=0, description="实际抽到的 STRM 样本条数")
    matched_count: int = Field(default=0, ge=0, description="唯一命中网盘文件的条数")
    items: list[CloudMappingPreviewItem] = Field(default_factory=list, description="逐条试算明细")
    plex_error: Optional[str] = Field(default=None, description="读取 Plex 媒体库失败时的中文提示")


class ReleaseGroupFileSpec(BaseModel):
    """释放本地组内的单个本地媒体文件及其对应 Plex STRM 版本。"""

    history_id: int = Field(description="整理记录编号")
    title: str = Field(description="展示名称")
    local_mp_path: str = Field(description="MoviePilot 视角的本地媒体库路径")
    local_plex_path: str = Field(description="Plex 视角的本地文件路径")
    local_size: int = Field(ge=0, description="本地媒体库文件字节大小")
    src_path: Optional[str] = Field(default=None, description="本地源文件路径（移动整理时为空）")
    downloader: Optional[str] = Field(default=None, description="记录关联下载器")
    download_hash: Optional[str] = Field(default=None, description="记录关联种子哈希")
    plex_server_name: str = Field(description="所属 Plex 服务器名称")
    plex_server_id: str = Field(description="所属 Plex 服务器标识")
    local_section_id: str = Field(description="本地版本所在 Plex 媒体库编号")
    local_section_type: str = Field(description="本地版本所在媒体库类型")
    local_rating_key: str = Field(description="本地版本条目编号")
    local_plex_dir: str = Field(description="Plex 视角的本地文件所在目录")
    strm_section_id: str = Field(description="STRM 版本所在 Plex 媒体库编号")
    strm_section_type: str = Field(description="STRM 版本所在媒体库类型")
    strm_rating_key: str = Field(description="STRM 版本条目编号")
    strm_part_id: int = Field(gt=0, description="Plex 中 STRM 文件的 Part 编号")
    strm_path: str = Field(description="Plex 中 STRM 路径")
    media_deleted: bool = Field(default=False, description="第 1 步本地媒体库视频是否已删除")
    companions_cleaned: bool = Field(default=False, description="第 3 步附属文件与空目录是否已清理")


class ReleaseJob(BaseModel):
    """释放本地四步持久化任务：每一步先落盘再执行，重启后从当前阶段续做不重头不跳步。"""

    job_id: str = Field(description="释放任务唯一标识")
    group_id: str = Field(description="所属释放组标识")
    title: str = Field(description="片名或剧集名称")
    year: Optional[int] = Field(default=None, description="年份")
    media_type: Optional[MediaTypeKind] = Field(default=None, description="电影或剧集")
    poster: Optional[str] = Field(default=None, description="整理记录已有海报")
    server_id: str = Field(description="所属 Plex 服务器标识")
    server_name: str = Field(description="所属 Plex 服务器名称")
    checked_at: int = Field(description="Cirvel 校验时间戳（Unix 秒）")
    created_at: float = Field(description="建单时间戳")
    phase: Literal["delete_media", "wait_plex", "cleanup_companions", "cleanup_source"] = Field(default="delete_media", description="当前执行阶段")
    files: list[ReleaseGroupFileSpec] = Field(default_factory=list, description="本组全部待释放文件")
    scan_sent_at: Optional[float] = Field(default=None, description="第 1 步局部扫描发出的时间戳")
    last_scan_retry_at: Optional[float] = Field(default=None, description="最近一次补发扫描的时间戳")
    wait_started_at: Optional[float] = Field(default=None, description="进入等待 Plex 或临时故障重试的起始时间戳")
    strm_missing_paused: bool = Field(default=False, description="是否因 STRM 暂时未看到而暂停 10 分钟重查")
    source_cleanup_task_ids: list[str] = Field(default_factory=list, description="第 4 步关联的清理任务编号")
    last_error: Optional[str] = Field(default=None, description="等待或重试说明")
    retry_after: float = Field(default=0.0, description="下次推进时间戳")
    freed_media_bytes: int = Field(default=0, ge=0, description="第 1/3 步已实际腾出的本地媒体库字节数")


class ReleaseSmallConfirmItem(BaseModel):
    """网盘文件比本地小时的待确认事项，供用户选择「仍然释放」或「保留本地」。"""

    group_id: str = Field(description="释放组标识")
    title: str = Field(description="片名或剧集名")
    year: Optional[int] = Field(default=None, description="年份")
    media_type: Optional[MediaTypeKind] = Field(default=None, description="电影或剧集")
    poster: Optional[str] = Field(default=None, description="整理记录已有海报")
    server_id: Optional[str] = Field(default=None, description="所属 Plex 服务器标识")
    local_size: int = Field(ge=0, description="本地文件总字节大小")
    cloud_size: int = Field(ge=0, description="网盘文件总字节大小")
    checked_at: int = Field(description="Cirvel 检查时间戳")
    strm_sizes: dict[str, int] = Field(default_factory=dict, description="按 strm_part_id 记录的网盘文件大小")
    local_paths: list[str] = Field(default_factory=list, description="组内本地媒体库文件路径列表")
    reason: str = Field(description="中文原因说明")
    created_at: float = Field(description="记录时间戳")


class ReleasePreviewGroup(BaseModel):
    """释放本地首次清单或预览中的单个释放组（一个种子或单个无种子文件）。"""

    group_id: str = Field(description="释放组标识")
    title: str = Field(description="片名或剧集名")
    year: Optional[int] = Field(default=None, description="发行年份")
    media_type: Optional[MediaTypeKind] = Field(default=None, description="电影或剧集")
    poster: Optional[str] = Field(default=None, description="整理记录已有海报")
    item_count: int = Field(default=1, ge=1, description="包含视频文件数")
    estimated_freed_bytes: int = Field(default=0, ge=0, description="预计可腾出空间（字节）")
    seeding_days: Optional[float] = Field(default=None, description="当前做种或整理已满天数")
    torrent_names: list[str] = Field(default_factory=list, description="关联种子名称")
    files: list[str] = Field(default_factory=list, description="包含的本地媒体库路径列表")


class ReleasePreviewData(BaseModel):
    """释放本地首次清单预览响应（不访问网盘）。"""

    enabled: bool = Field(default=False, description="释放本地开关是否开启")
    confirmed: bool = Field(default=False, description="用户是否已确认过首次清单")
    min_seeding_days: int = Field(default=7, ge=0, description="做种/整理满天数门槛")
    total_groups: int = Field(default=0, ge=0, description="符合条件的总组数")
    total_estimated_freed_bytes: int = Field(default=0, ge=0, description="合计预计可腾出字节数")
    groups: list[ReleasePreviewGroup] = Field(default_factory=list, description="符合条件的待释放组清单")
    skipped_notes: list[str] = Field(default_factory=list, description="部分条目未满足条件时的简要说明")


class ReleaseConfirmRequest(BaseModel):
    """确认首次释放本地清单的可选请求体，可附带需保留本地的释放组编号。"""

    keep_local_group_ids: list[str] = Field(default_factory=list, description="本次不自动释放、记为保留本地的组标识列表")


class ReleaseSmallDecisionRequest(BaseModel):
    """用户对网盘较小条目的决定：仍然释放或保留本地。"""

    group_id: str = Field(description="释放组标识")
    action: Literal["force_release", "keep_local"] = Field(description="用户操作")


class ReleaseLocalStatus(BaseModel):
    """释放本地运行状态、待确认事项与进行中任务。"""

    enabled: bool = Field(default=False, description="释放本地开关状态")
    confirmed: bool = Field(default=False, description="首次清单是否已确认")
    min_seeding_days: int = Field(default=7, ge=0, description="做种/整理满天数门槛")
    kept_local_count: int = Field(default=0, ge=0, description="已保留本地不再自动释放的部数")
    active_jobs: list[ReleaseJob] = Field(default_factory=list, description="执行中的释放本地任务")
    small_confirm_items: list[ReleaseSmallConfirmItem] = Field(default_factory=list, description="等待确认网盘较小的条目")


class HostCompatStatus(BaseModel):
    history_deleted_supported: bool = Field(description="宿主整理历史删除事件是否包含目标路径字段")
    message: Optional[str] = Field(default=None, description="不兼容时的升级提示")


class TransferRefreshStatus(BaseModel):
    """整理后刷新 Plex 的开关与待处理提示。"""

    enabled: bool = Field(default=True, description="整理后刷新 Plex 开关状态")
    pending_count: int = Field(default=0, ge=0, description="等待合并发送或入库核对的目录数")
    attention_items: list[AttentionItem] = Field(default_factory=list, description="需要用户核对的目录或未入库提示")


class SubscribeBackfillActivity(BaseModel):
    """订阅补集数的最近动态条目。"""

    activity_id: str = Field(description="动态唯一标识")
    kind: Literal["subscribe_backfill"] = Field(default="subscribe_backfill", description="动作来源")
    subscribe_id: int = Field(description="订阅编号")
    title: str = Field(description="订阅剧集名称与季")
    year: Optional[int] = Field(default=None, description="发行年份")
    poster: Optional[str] = Field(default=None, description="订阅已有的竖版海报地址")
    season: Optional[int] = Field(default=None, description="季号")
    episodes: list[int] = Field(default_factory=list, description="本次新补进订阅的集号列表")
    summary: str = Field(description="简明中文结果说明")
    completed_at: float = Field(description="完成时间戳")


class SubscribeBackfillStatus(BaseModel):
    """已有集数补进订阅的开关与最近动态。"""

    enabled: bool = Field(default=True, description="补订阅集数开关状态")
    recent_activities: list[SubscribeBackfillActivity] = Field(default_factory=list, description="最近补进订阅集数的动态")


class PlexMatchBackfillSummary(BaseModel):
    """按整理记录补全 .plexmatch 的执行摘要。"""

    scanned_records: int = Field(default=0, ge=0, description="扫描到的成功剧集整理记录数")
    checked_dirs: int = Field(default=0, ge=0, description="去重后检查的剧集根目录数")
    written: int = Field(default=0, ge=0, description="新写入的 .plexmatch 数量")
    updated: int = Field(default=0, ge=0, description="TMDB 编号变更后更新的数量")
    unchanged: int = Field(default=0, ge=0, description="编号未变化而跳过的数量")
    skipped_user_content: int = Field(default=0, ge=0, description="用户自定义内容保持不动的文件数")
    skipped_missing_dir: int = Field(default=0, ge=0, description="本地目录已不存在或无可写目标而跳过的数量")
    failed: int = Field(default=0, ge=0, description="因只读或权限不足写入失败的数量")


class PlexMatchStatus(BaseModel):
    """.plexmatch 生成功能的开关与权限提示。"""

    enabled: bool = Field(default=False, description="生成 .plexmatch 开关状态")
    attention_items: list[AttentionItem] = Field(default_factory=list, description="写入只读或无权限提示")


class IngestNotifyStatus(BaseModel):
    """经 MoviePilot 渠道发送入库、播放与故障通知的开关状态。"""

    enabled: bool = Field(default=False, description="入库通知开关状态")
    play_enabled: bool = Field(default=False, description="播放通知开关状态")
    alert_enabled: bool = Field(default=False, description="故障通知开关状态")


class CirvelStatsStatus(BaseModel):
    """首屏与首页小组件用的近 7 天与累计统计（按天累加，保留最近 30 天）。"""

    week_added_titles: int = Field(default=0, ge=0, description="近 7 天新入库部数（一季算一部，同片去重）")
    week_freed_bytes: int = Field(default=0, ge=0, description="近 7 天释放字节数")
    week_cleaned_count: int = Field(default=0, ge=0, description="近 7 天清理与释放完成次数")
    total_freed_bytes: int = Field(default=0, ge=0, description="累计释放字节数")
    total_cleaned_count: int = Field(default=0, ge=0, description="累计清理与释放次数")
    since: float = Field(default=0.0, ge=0.0, description="开始统计的 Unix 秒级时间戳")


class CirvelStatusData(BaseModel):
    plugin_version: str = Field(description="插件版本")
    enabled: bool = Field(description="插件是否启用")
    host_compat: HostCompatStatus = Field(description="宿主兼容性状态")
    connection: CirvelConnectionStatus = Field(default_factory=CirvelConnectionStatus, description="与 Cirvel 的连接概况")
    stats: CirvelStatsStatus = Field(default_factory=CirvelStatsStatus, description="近 7 天与累计统计")
    servers: list[PlexServerStatus] = Field(default_factory=list, description="已配置的 Plex 服务器状态")
    delete_sync: DeleteSyncStatus = Field(default_factory=DeleteSyncStatus, description="整理历史删除保护状态")
    linked_cleanup: LinkedCleanupStatus = Field(default_factory=LinkedCleanupStatus, description="联动清理状态")
    cloud_delete: CloudMappingsData = Field(default_factory=CloudMappingsData, description="删网盘文件状态")
    release_local: ReleaseLocalStatus = Field(default_factory=ReleaseLocalStatus, description="释放本地状态")
    transfer_refresh: TransferRefreshStatus = Field(default_factory=TransferRefreshStatus, description="整理后刷新 Plex 状态")
    subscribe_backfill: SubscribeBackfillStatus = Field(default_factory=SubscribeBackfillStatus, description="补订阅集数状态")
    plexmatch: PlexMatchStatus = Field(default_factory=PlexMatchStatus, description="生成 .plexmatch 状态")
    ingest_notify: IngestNotifyStatus = Field(default_factory=IngestNotifyStatus, description="入库通知状态")

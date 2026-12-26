/** 样张构建支持的五种页面状态。 */
export type CirvelScenarioId = 'normal' | 'many-pending' | 'first-install' | 'loading' | 'error'

/** 后端 schemas.py 中定义的待处理原因分类。 */
export type AttentionCategory =
  | 'downloader_offline'
  | 'disk_offline'
  | 'torrent_active'
  | 'protected_tag'
  | 'cloud_ambiguous'
  | 'cloud_rate_limit'
  | 'release_confirm'
  | 'manual_check'

/** 后端 schemas.py 中定义的媒体类别。 */
export type MediaTypeKind = 'movie' | 'tv'

/** MoviePilot 插件接口统一响应信封。 */
export interface ApiEnvelope<T = unknown> {
  success: boolean
  message: string
  data: T | null
}

/** Plex 媒体库概况。 */
export interface PlexLibraryInfo {
  id: string
  title: string
  type: string
  locations: string[]
  is_multi_root: boolean
}

/** 已配置的 Plex 服务器状态。 */
export interface PlexServerStatus {
  name: string
  host: string
  server_id: string | null
  error: string | null
  libraries: PlexLibraryInfo[]
  libraries_synced_at: number | null
  libraries_error: string | null
}

/** 插件与 Cirvel 的推送连接概况。 */
export interface CirvelConnectionStatus {
  connected: boolean
  last_message_at: number | null
  last_server_uuid: string | null
  last_server_name: string | null
  plugin_key: string
}

/** 整理历史删除保护等待收尾的空文件夹状态。 */
export interface PendingCleanupStatus {
  mp_dir: string
  created_dirs: string[]
  recreated_at: number
  last_error: string | null
}

export interface DeleteSyncStatus {
  active: boolean
  pending_cleanups: PendingCleanupStatus[]
}

/** 面向用户的「需要处理的事」后端条目。 */
export interface AttentionItem {
  item_id: string
  title: string
  year?: number | null
  category: AttentionCategory
  reason: string
  location: string | null
  size: number | null
  retryable: boolean
  created_at: number
}

/** 最近动态中的单个已删文件记录。 */
export interface CleanupFileRecord {
  name: string
  path: string
  storage: string
  size: number | null
  freed_size: number
}

/** 最近动态中的单个种子处理记录。 */
export interface CleanupTorrentRecord {
  name: string
  downloader: string
  hash: string
  reason: string | null
}

/** 最近动态的动作来源（对应 schemas.RecentCleanupActivity.kind）。 */
export type RecentActivityKind =
  'plex_delete' | 'history_source_cleanup' | 'cloud_delete' | 'release_local' | 'library_new' | 'server_alert'

/** 面向用户的「最近做了什么」后端条目。 */
export interface RecentCleanupActivity {
  activity_id: string
  kind: RecentActivityKind
  title: string
  year: number | null
  media_type: MediaTypeKind | null
  poster: string | null
  backdrop?: string | null
  item_count: number
  counted_item_keys: string[]
  summary: string
  deleted_files: CleanupFileRecord[]
  removed_torrents: CleanupTorrentRecord[]
  kept_torrents: CleanupTorrentRecord[]
  kept_notes: string[]
  removed_dirs: string[]
  deleted_history_count: number
  deleted_history_ids: number[]
  freed_bytes: number
  completed_at: number
}

/** 联动清理运行状态。 */
export interface LinkedCleanupStatus {
  enabled: boolean
  protected_tags: string[]
  tasks: unknown[]
  attention_items: AttentionItem[]
  recent_activities: RecentCleanupActivity[]
}

/** Plex STRM 目录与 MoviePilot 网盘存储目录的对应关系。 */
export interface CloudPathMapping {
  mapping_id: string
  plex_prefix: string
  storage: string
  storage_name: string
  cloud_prefix: string
  server_id: string | null
}

/** 保存目录对应时的单条输入。 */
export interface CloudPathMappingInput {
  plex_prefix: string
  storage: string
  cloud_prefix: string
  server_id: string | null
}

/** 删网盘文件开关状态与当前生效的目录对应列表。 */
export interface CloudMappingsData {
  enabled: boolean
  mappings: CloudPathMapping[]
}

/** 可选的 Plex 媒体库根目录项（已排除虚拟库）。 */
export interface PlexDirectoryCandidate {
  server_name: string
  server_id: string | null
  library_id: string
  library_title: string
  library_type: string
  path: string
}

/** 可选的非本地网盘存储实例。 */
export interface CloudStorageInfo {
  id: string
  name: string
  type: string
}

/** 网盘存储下可选择的子目录。 */
export interface CloudDirectoryCandidate {
  name: string
  path: string
}

/** 两边可选目录候选列表。 */
export interface CloudMappingCandidatesData {
  plex_roots: PlexDirectoryCandidate[]
  plex_subdirs: string[]
  plex_error: string | null
  storages: CloudStorageInfo[]
  cloud_dirs: CloudDirectoryCandidate[]
  cloud_error: string | null
}

/** 保存前试算一条目录对应关系的请求体。 */
export interface CloudMappingPreviewRequest {
  plex_prefix: string
  storage: string
  cloud_prefix: string
  server_id: string | null
  sample_limit?: number
}

/** 单条现有 STRM 的试算结果。 */
export interface CloudMappingPreviewItem {
  plex_path: string
  mapped_cloud_path: string
  status: 'matched' | 'missing' | 'ambiguous' | 'is_dir' | 'error'
  matched_path: string | null
  matched_size: number | null
  message: string
}

/** 目录对应试算汇总结果。 */
export interface CloudMappingPreviewData {
  plex_prefix: string
  storage: string
  storage_name: string
  cloud_prefix: string
  sample_count: number
  matched_count: number
  items: CloudMappingPreviewItem[]
  plex_error: string | null
}

/** 网盘文件比本地小时的待确认事项。 */
export interface ReleaseSmallConfirmItem {
  group_id: string
  title: string
  year: number | null
  media_type: MediaTypeKind | null
  poster: string | null
  local_size: number
  cloud_size: number
  checked_at: number
  strm_sizes: Record<string, number>
  reason: string
  created_at: number
}

/** 释放本地首次清单中的单个释放组。 */
export interface ReleasePreviewGroup {
  group_id: string
  title: string
  year: number | null
  media_type: MediaTypeKind | null
  poster: string | null
  backdrop?: string | null
  item_count: number
  estimated_freed_bytes: number
  seeding_days: number | null
  torrent_names: string[]
  files: string[]
}

/** 释放本地首次清单预览响应（不访问网盘）。 */
export interface ReleasePreviewData {
  enabled: boolean
  confirmed: boolean
  min_seeding_days: number
  total_groups: number
  total_estimated_freed_bytes: number
  groups: ReleasePreviewGroup[]
  skipped_notes: string[]
}

/** 确认首次释放本地清单请求体。 */
export interface ReleaseConfirmRequest {
  keep_local_group_ids: string[]
}

/** 对网盘较小条目的用户决定请求体。 */
export interface ReleaseSmallDecisionRequest {
  group_id: string
  action: 'force_release' | 'keep_local'
}

/** 释放本地运行状态。 */
export interface ReleaseLocalStatus {
  enabled: boolean
  confirmed: boolean
  min_seeding_days: number
  kept_local_count: number
  active_jobs: unknown[]
  small_confirm_items: ReleaseSmallConfirmItem[]
}

export interface HostCompatStatus {
  history_deleted_supported: boolean
  message: string | null
}

/** 整理后刷新 Plex 的开关与待处理提示。 */
export interface TransferRefreshStatus {
  enabled: boolean
  pending_count: number
  attention_items: AttentionItem[]
}

/** 订阅补集数的最近动态条目。 */
export interface SubscribeBackfillActivity {
  activity_id: string
  kind: 'subscribe_backfill'
  subscribe_id: number
  title: string
  year?: number | null
  poster?: string | null
  season: number | null
  episodes: number[]
  summary: string
  completed_at: number
}

/** 已有集数补进订阅的开关与最近动态。 */
export interface SubscribeBackfillStatus {
  enabled: boolean
  recent_activities: SubscribeBackfillActivity[]
}

/** 按整理记录补全 .plexmatch 的执行摘要。 */
export interface PlexMatchBackfillSummary {
  scanned_records: number
  checked_dirs: number
  written: number
  updated: number
  unchanged: number
  skipped_user_content: number
  skipped_missing_dir: number
  failed: number
}

/** .plexmatch 生成功能的开关与权限提示。 */
export interface PlexMatchStatus {
  enabled: boolean
  attention_items: AttentionItem[]
}

/** 经 MoviePilot 渠道发送入库、播放与故障通知的开关状态。 */
export interface IngestNotifyStatus {
  enabled: boolean
  play_enabled: boolean
  alert_enabled: boolean
}

/** 近 7 天与累计统计概况（对应 design-plugin-page.md 约定的 status.stats）。 */
export interface CirvelStatsData {
  week_added_titles: number
  week_freed_bytes: number
  week_cleaned_count: number
  total_freed_bytes: number
  total_cleaned_count: number
  since: number | null
}

/** GET /status 与 POST /refresh 返回的完整插件状态。 */
export interface CirvelStatusData {
  plugin_version: string
  enabled: boolean
  host_compat: HostCompatStatus
  connection: CirvelConnectionStatus
  servers: PlexServerStatus[]
  delete_sync: DeleteSyncStatus
  linked_cleanup: LinkedCleanupStatus
  cloud_delete: CloudMappingsData
  release_local: ReleaseLocalStatus
  transfer_refresh: TransferRefreshStatus
  subscribe_backfill: SubscribeBackfillStatus
  plexmatch: PlexMatchStatus
  ingest_notify: IngestNotifyStatus
  stats?: CirvelStatsData | null
}

/** 与后端 init_plugin / get_form 完全对齐的持久化插件配置。 */
export interface CirvelPluginConfig {
  enabled: boolean
  linked_cleanup_enabled: boolean
  cloud_delete_enabled: boolean
  cloud_strm_remove_enabled: boolean
  release_local_enabled: boolean
  release_local_min_days: number
  transfer_refresh_enabled: boolean
  subscribe_backfill_enabled: boolean
  plexmatch_enabled: boolean
  ingest_notify_enabled: boolean
  play_notify_enabled: boolean
  alert_notify_enabled: boolean
  protected_tags: string
  plugin_key?: string
}

/** 待处理项在前端合并后的来源标识，用于决定文案、图标与动作路由。 */
export type PendingSource = 'linked_cleanup' | 'transfer_refresh' | 'plexmatch' | 'release_local'

/** 待办按「由谁处理」划分的两类分组。 */
export type PendingGroup = 'decision' | 'waiting'

/** 待办项允许的操作标识。 */
export type PendingActionId = 'retry' | 'recheck' | 'keep_local' | 'force_release' | 'ignore'

/** 状态页展示用的归一化待办项。 */
export interface PendingViewItem {
  id: string
  source: PendingSource
  category: AttentionCategory
  group: PendingGroup
  title: string
  subtitle?: string
  reason: string
  meta?: string
  metaIsPath?: boolean
  timeLabel: string
  retryable: boolean
  createdAt: number
  releaseGroupId?: string
  localSizeLabel?: string
  cloudSizeLabel?: string
}

/** 动态条目在列表左侧展示的海报或视觉载体类型。 */
export type ActivityVisualKind = 'poster' | 'missing' | 'batch' | 'release' | 'alert'

/** 单条动态展开后的细目记录。 */
export interface ActivityDetailEntry {
  kind: 'file' | 'cloud' | 'torrent' | 'history' | 'dir' | 'kept' | 'summary' | 'subscribe'
  label: string
  meta?: string
  reason?: string
}

/** 统一动态条目来源标识。 */
export type UnifiedActivityKind = RecentActivityKind | 'subscribe_backfill'

/** 状态页与首页小组件共用的归一化动态条目。 */
export interface ActivityViewItem {
  id: string
  kind: UnifiedActivityKind
  dayGroup: string
  timeLabel: string
  completedAt: number
  title: string
  year?: number
  mediaType?: MediaTypeKind
  visualKind: ActivityVisualKind
  posterUrl?: string
  posterFallbackUrl?: string
  backdropUrl?: string
  batchCount?: number
  freedLabel?: string
  summary: string
  removed: ActivityDetailEntry[]
  kept: ActivityDetailEntry[]
  detailHeading?: string
}

/** 首屏舞台下方展示的单个横版新入库影片卡片。 */
export interface NewArrivalItem {
  id: string
  title: string
  year?: number
  mediaType?: MediaTypeKind
  specLabel: string
  summary: string
  timeLabel: string
  completedAt: number
  stageBackdropUrl?: string
  stageBackdropFallbackUrl?: string
  cardBackdropUrl?: string
  cardBackdropFallbackUrl?: string
  itemCount?: number
}

/** 首屏舞台主数字与时间统计摘要。 */
export interface CirvelHeroStats {
  weekAddedTitles: number
  weekFreedBytes: number
  weekCleanedCount: number
  totalFreedBytes: number
  totalCleanedCount: number
  since: number | null
}

/** Plex 媒体服务器未配置或令牌异常提示。 */
export interface PlexServerNotice {
  id: string
  tone: 'info' | 'warning' | 'error'
  title: string
  message: string
  canRetry?: boolean
}

/** 单个已启用下载器的在线状态（对应 GET /downloaders）。 */
export interface DownloaderStatusItem {
  name: string
  type: string
  online: boolean
}

/** 设置页底部保存条所需的状态快照，供整页与配置弹窗共用。 */
export interface SettingsSaveBarState {
  dirtyCount: number
  saving: boolean
  blockedReason: string | null
  saveError: string | null
}

/** 状态页与首页小组件消费的完整视图模型。 */
export interface CirvelStatusViewModel {
  enabled: boolean
  hostCompatWarning?: string
  serverNotices: PlexServerNotice[]
  connection: {
    connected: boolean
    lastMessageRelative?: string
    serverName?: string
    pluginKey: string
  }
  stats: CirvelHeroStats
  keptLocalCount: number
  newArrivals: NewArrivalItem[]
  pendingItems: PendingViewItem[]
  activities: ActivityViewItem[]
}

/** 宿主传入或注入的认证 API 客户端最小子集。 */
export interface HostPluginApi {
  get?: <T = unknown>(url: string, options?: Record<string, unknown>) => Promise<T>
  post?: <T = unknown>(url: string, data?: unknown, options?: Record<string, unknown>) => Promise<T>
  put?: <T = unknown>(url: string, data?: unknown, options?: Record<string, unknown>) => Promise<T>
}

/** 主应用提供给联邦组件的轻量 Toast 契约。 */
export interface HostToast {
  success?: (message: string) => unknown
  info?: (message: string) => unknown
  warning?: (message: string) => unknown
  error?: (message: string) => unknown
}

/** 主应用提供给联邦组件的确认弹窗契约。 */
export interface HostConfirmOptions {
  type?: 'info' | 'warn' | 'error'
  title?: string
  content?: string
  confirmText?: string
  cancelText?: string
  width?: string | number
}

export type HostConfirm = (options?: HostConfirmOptions) => Promise<boolean>

/** MoviePilot 前端插件 SDK v1 本插件消费的公开能力子集。 */
export interface HostPluginSdk {
  version?: number
  context?: {
    pluginId?: string
    sourcePluginId?: string
    surface?: string
  }
  api?: HostPluginApi
  ui?: {
    toast?: HostToast
    confirm?: HostConfirm
  }
  navigation?: {
    push?: (target: { path: string; query?: Record<string, string | number | boolean | undefined> }) => Promise<unknown>
    replace?: (target: {
      path: string
      query?: Record<string, string | number | boolean | undefined>
    }) => Promise<unknown>
  }
  supports?: (capability: string) => boolean
}

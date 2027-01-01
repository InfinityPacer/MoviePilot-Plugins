export type AttentionCategory =
  | 'downloader_offline'
  | 'disk_offline'
  | 'torrent_active'
  | 'protected_tag'
  | 'cloud_ambiguous'
  | 'cloud_rate_limit'
  | 'release_unconfirmed'
  | 'admin_required'
  | 'unsafe'
  | 'manual_check'
  | (string & {})

export type MediaTypeKind = 'movie' | 'tv'
export type RecentActivityKind =
  'plex_delete' | 'history_source_cleanup' | 'cloud_delete' | 'release_local' | 'library_new' | 'server_alert'
export type UnifiedActivityKind = RecentActivityKind | 'subscribe_backfill'
export type PendingSource = 'linked_cleanup' | 'transfer_refresh' | 'plexmatch' | 'release_local' | 'system'
export type PendingGroup = 'decision' | 'waiting'
export type PendingActionId = 'retry' | 'recheck' | 'ignore' | 'open_settings'
export type ActivityVisualKind = 'poster' | 'missing' | 'batch' | 'release' | 'alert'

export interface ApiEnvelope<T = unknown> {
  success: boolean
  message: string
  data: T | null
}

export interface AttentionItem {
  item_id: string
  title: string
  year?: number | null
  category: AttentionCategory
  reason: string
  location?: string | null
  size?: number | null
  retryable: boolean
  created_at: number
}

export interface RecentCleanupActivity {
  activity_id: string
  kind: RecentActivityKind
  title: string
  year: number | null
  media_type: MediaTypeKind | null
  poster: string | null
  backdrop?: string | null
  posters?: string[]
  item_count: number
  summary: string
  deleted_files: Array<{ name: string; path: string; storage: string; size: number | null; freed_size: number }>
  removed_torrents: Array<{ name: string; downloader: string; hash: string; reason: string | null }>
  kept_torrents: Array<{ name: string; downloader: string; hash: string; reason: string | null }>
  kept_notes: string[]
  removed_dirs: string[]
  deleted_history_count: number
  removed_plex_versions?: number
  freed_bytes: number
  completed_at: number
}

export interface SubscribeBackfillActivity {
  activity_id: string
  kind: 'subscribe_backfill'
  title: string
  year?: number | null
  poster?: string | null
  season?: number | null
  episodes: number[]
  summary: string
  completed_at: number
}

export interface CloudPathMappingInput {
  plex_prefix: string
  storage: string
  cloud_prefix: string
  server_id: string | null
}

export interface PlexDirectoryCandidate {
  server_name: string
  server_id: string | null
  library_id: string
  library_title: string
  path: string
}

export interface CloudMappingCandidatesData {
  plex_roots: PlexDirectoryCandidate[]
  plex_subdirs: string[]
  plex_error: string | null
  storages: Array<{ id: string; name: string }>
  cloud_dirs: Array<{ path: string }>
  cloud_error: string | null
}

export interface CloudMappingPreviewRequest extends CloudPathMappingInput {
  sample_limit?: number
}

export interface CloudMappingPreviewItem {
  plex_path: string
  mapped_cloud_path: string
  status: 'matched' | 'missing' | 'ambiguous' | 'is_dir' | 'error'
  matched_path: string | null
  matched_size: number | null
  message: string
}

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

export interface ReleasePreviewGroup {
  group_id: string
  unit_keys: string[]
  title: string
  year: number | null
  media_type: MediaTypeKind | null
  item_count: number
  estimated_freed_bytes: number
  seeding_days: number | null
  torrent_names: string[]
  files?: string[]
}

/** 已设为保留本地的影片或剧集条目（供立即保存与逐项取消保留）。 */
export interface ReleaseKeptItem {
  title: string
  year?: number | null
  media_type?: MediaTypeKind | null
  item_count: number
  estimated_freed_bytes?: number
  unit_keys: string[]
}

/** POST /release/keep 请求体，支持结构化条目列表或原始 unit_keys。 */
export interface ReleaseKeepLocalRequest {
  items?: ReleaseKeptItem[]
  unit_keys?: string[]
}

/** GET /release/search 返回的 Plex 本地库作品级候选（电影或整部剧）。 */
export interface ReleaseSearchItem {
  unit_key: string
  title: string
  year?: number | null
  media_type: MediaTypeKind
  server_name: string
  library_title: string
  already_kept: boolean
}

export interface ReleasePreviewBuildingResponse {
  state: 'building'
  scanned: number
  total: number
  min_seeding_days?: number
  include_unseeded?: boolean
}

export interface ReleasePreviewReadyResponse {
  state?: 'ready'
  min_seeding_days: number
  include_unseeded?: boolean
  total_groups: number
  total_estimated_freed_bytes: number
  groups: ReleasePreviewGroup[]
  seeding_groups?: ReleasePreviewGroup[]
  next_cursor?: string | null
  skipped_notes?: string[]
}

export type ReleasePreviewResponse = ReleasePreviewBuildingResponse | ReleasePreviewReadyResponse

/** POST /release/confirm 请求体，min_seeding_days 与 include_unseeded 必填，可附带收藏与合集过滤条件供后端核对。 */
export interface ReleaseConfirmRequest {
  min_seeding_days: number
  include_unseeded: boolean
  skip_favorites?: boolean
  skip_collections?: string[]
  keep_local_unit_keys?: string[]
}

export interface ReleaseLocalStatus {
  enabled: boolean
  confirmed: boolean
  confirmed_min_days?: number | null
  confirmed_skip_favorites?: boolean | null
  confirmed_skip_collections?: string[]
  min_seeding_days: number
  include_unseeded?: boolean
  skip_favorites?: boolean
  skip_collections?: string[]
  available_collections?: string[]
  kept_local_count: number
  kept_items?: ReleaseKeptItem[]
}

export interface PlexLibraryStatusItem {
  id: string
  title: string
  type: string
}

export interface PlexServerStatusItem {
  name: string
  host?: string
  server_id?: string | null
  error?: string | null
  libraries?: PlexLibraryStatusItem[]
  libraries_error?: string | null
}

/** GET /status 返回数据（兼容顶层与分组载荷）。 */
export interface CirvelStatusData {
  enabled: boolean
  sidebar_nav_enabled?: boolean
  host_compat?: { history_deleted_supported: boolean; message: string | null }
  connection: {
    connected: boolean
    last_message_at: number | null
    last_server_name: string | null
    plugin_key: string
  }
  servers?: PlexServerStatusItem[]
  attention_items?: AttentionItem[]
  recent_activities?: Array<RecentCleanupActivity | SubscribeBackfillActivity>
  kept_local_count?: number
  linked_cleanup?: {
    enabled?: boolean
    protected_tags?: string[]
    attention_items?: AttentionItem[]
    recent_activities?: RecentCleanupActivity[]
  }
  cloud_delete?: {
    enabled?: boolean
    strm_remove_enabled?: boolean
    mappings?: Array<{ storage?: string; storage_name?: string }>
  }
  release_local?: ReleaseLocalStatus
  transfer_refresh?: {
    enabled?: boolean
    pending_count?: number
    attention_items?: AttentionItem[]
  }
  subscribe_backfill?: {
    enabled?: boolean
    delete_cancel_subscribe_enabled?: boolean
    recent_activities?: SubscribeBackfillActivity[]
  }
  plexmatch?: {
    enabled?: boolean
    attention_items?: AttentionItem[]
  }
  ingest_notify?: {
    enabled?: boolean
    play_enabled?: boolean
    delete_enabled?: boolean
    alert_enabled?: boolean
  }
  stats?: {
    week_added_titles: number
    week_freed_bytes: number
    week_cleaned_count?: number
    total_freed_bytes: number
    total_cleaned_count?: number
  } | null
}

/** 与后端 PUT /api/v1/plugin/Cirvel 对齐的 21 字段配置契约。 */
export interface CirvelPluginConfig {
  enabled: boolean
  sidebar_nav_enabled: boolean
  plugin_key?: string
  transfer_refresh_enabled: boolean
  subscribe_backfill_enabled: boolean
  delete_cancel_subscribe_enabled: boolean
  plexmatch_enabled: boolean
  linked_cleanup_enabled: boolean
  cloud_delete_enabled: boolean
  cloud_strm_remove_enabled: boolean
  cloud_mappings: CloudPathMappingInput[]
  release_local_enabled: boolean
  release_local_min_days: number
  release_local_include_unseeded: boolean
  release_local_skip_favorites: boolean
  release_local_skip_collections: string[]
  protected_tags: string
  ingest_notify_enabled: boolean
  play_notify_enabled: boolean
  delete_notify_enabled: boolean
  alert_notify_enabled: boolean
}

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
}

export interface ActivityDetailEntry {
  kind: 'file' | 'cloud' | 'torrent' | 'history' | 'dir' | 'kept' | 'note' | 'summary' | 'subscribe'
  label: string
  meta?: string
  reason?: string
}

export type ActivityOutcomeTone = 'success' | 'primary' | 'info' | 'warning' | 'neutral'

export interface ActivityOutcomeTag {
  label: string
  tone: ActivityOutcomeTone
}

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
  batchCount?: number
  freedLabel?: string
  outcomeTag: ActivityOutcomeTag
  summary: string
  removed: ActivityDetailEntry[]
  kept: ActivityDetailEntry[]
  detailHeading?: string
}

export interface CollagePosterSource {
  primary: string
  fallback?: string
}

export interface NewArrivalItem {
  id: string
  title: string
  year?: number
  mediaType?: MediaTypeKind
  specLabel: string
  timeLabel: string
  completedAt: number
  stageBackdropUrl?: string
  stageBackdropFallbackUrl?: string
  cardBackdropUrl?: string
  cardBackdropFallbackUrl?: string
  collagePosters?: CollagePosterSource[]
  itemCount?: number
}

export interface CirvelHeroStats {
  weekAddedTitles: number
  weekFreedBytes: number
  weekCleanedCount?: number
  totalFreedBytes: number
  totalCleanedCount?: number
}

export interface CirvelOverviewServer {
  name: string
  libraryCount: number
  hasError: boolean
}

export interface CirvelOverviewCapabilities {
  transferRefreshEnabled: boolean
  transferPendingCount: number
  subscribeBackfillEnabled: boolean
  deleteCancelSubscribeEnabled: boolean
  plexmatchEnabled: boolean
  linkedCleanupEnabled: boolean
  protectedTagsCount: number
  cloudDeleteEnabled: boolean
  cloudStrmRemoveEnabled: boolean
  cloudMappingsCount: number
  ingestNotifyEnabled: boolean
  playNotifyEnabled: boolean
  deleteNotifyEnabled: boolean
  alertNotifyEnabled: boolean
}

export interface PlexServerNotice {
  id: string
  tone: 'info' | 'warning' | 'error'
  title: string
  message: string
  canRetry?: boolean
}

export interface DownloaderStatusItem {
  name: string
  type: string
  online: boolean
}

export interface SettingsSaveBarState {
  dirtyCount: number
  saving: boolean
  blockedReason: string | null
  saveError: string | null
}

export interface CirvelStatusViewModel {
  enabled: boolean
  sidebarNavEnabled: boolean
  hostCompatWarning?: string
  serverNotices: PlexServerNotice[]
  servers: CirvelOverviewServer[]
  capabilities: CirvelOverviewCapabilities
  connection: { connected: boolean; lastMessageRelative?: string; serverName?: string; pluginKey: string }
  stats: CirvelHeroStats
  keptLocalCount: number
  releaseLocal: {
    enabled: boolean
    confirmed: boolean
    confirmedMinDays: number | null
    minSeedingDays: number
    includeUnseeded: boolean
    skipFavorites: boolean
    skipCollections: string[]
    availableCollections: string[]
    keptItems: ReleaseKeptItem[]
  }
  newArrivals: NewArrivalItem[]
  pendingItems: PendingViewItem[]
  activities: ActivityViewItem[]
}

export interface HostPluginApi {
  get?: <T = unknown>(url: string, options?: Record<string, unknown>) => Promise<T>
  post?: <T = unknown>(url: string, data?: unknown, options?: Record<string, unknown>) => Promise<T>
  put?: <T = unknown>(url: string, data?: unknown, options?: Record<string, unknown>) => Promise<T>
}

export interface HostToast {
  success?: (message: string) => unknown
  info?: (message: string) => unknown
  warning?: (message: string) => unknown
  error?: (message: string) => unknown
}

export type HostConfirm = (options?: {
  type?: 'info' | 'warn' | 'error'
  title?: string
  content?: string
  confirmText?: string
  cancelText?: string
}) => Promise<boolean>

export interface HostPluginSdk {
  context?: { pluginId?: string; sourcePluginId?: string }
  api?: HostPluginApi
  ui?: { toast?: HostToast; confirm?: HostConfirm }
  navigation?: {
    push?: (target: { path: string; query?: Record<string, string | number | boolean | undefined> }) => Promise<unknown>
  }
}

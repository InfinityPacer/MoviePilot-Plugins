export type AttentionCategory =
  | 'downloader_offline'
  | 'disk_offline'
  | 'torrent_active'
  | 'protected_tag'
  | 'cloud_ambiguous'
  | 'cloud_rate_limit'
  | 'release_confirm'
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
export type PendingActionId = 'retry' | 'recheck' | 'keep_local' | 'force_release' | 'ignore' | 'open_settings'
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
  item_count: number
  summary: string
  deleted_files: Array<{ name: string; path: string; storage: string; size: number | null; freed_size: number }>
  removed_torrents: Array<{ name: string; downloader: string; hash: string; reason: string | null }>
  kept_torrents: Array<{ name: string; downloader: string; hash: string; reason: string | null }>
  kept_notes: string[]
  removed_dirs: string[]
  deleted_history_count: number
  freed_bytes: number
  completed_at: number
}

export interface SubscribeBackfillActivity {
  activity_id: string
  kind: 'subscribe_backfill'
  title: string
  year?: number | null
  poster?: string | null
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

export interface ReleaseSmallConfirmItem {
  group_id: string
  title: string
  year: number | null
  local_size: number
  cloud_size: number
  reason: string
}

export interface ReleasePreviewGroup {
  group_id: string
  unit_key?: string
  title: string
  year: number | null
  media_type: MediaTypeKind | null
  item_count: number
  estimated_freed_bytes: number
  seeding_days: number | null
  torrent_names: string[]
}

export interface ReleasePreviewBuildingResponse {
  state: 'building'
  scanned: number
  total: number
  min_seeding_days?: number
}

export interface ReleasePreviewReadyResponse {
  state?: 'ready'
  min_seeding_days: number
  total_groups: number
  total_estimated_freed_bytes: number
  groups: ReleasePreviewGroup[]
  seeding_groups?: ReleasePreviewGroup[]
  next_cursor?: string | null
  skipped_notes?: string[]
}

export type ReleasePreviewResponse = ReleasePreviewBuildingResponse | ReleasePreviewReadyResponse

/** POST /release/confirm 请求体，min_seeding_days 必填。 */
export interface ReleaseConfirmRequest {
  min_seeding_days: number
  keep_local_unit_keys?: string[]
}

export interface ReleaseLocalStatus {
  enabled: boolean
  confirmed: boolean
  confirmed_min_days?: number | null
  min_seeding_days: number
  kept_local_count: number
  small_confirm_items: ReleaseSmallConfirmItem[]
}

/** GET /status 返回数据（兼容顶层与分组载荷）。 */
export interface CirvelStatusData {
  enabled: boolean
  host_compat?: { history_deleted_supported: boolean; message: string | null }
  connection: {
    connected: boolean
    last_message_at: number | null
    last_server_name: string | null
    plugin_key: string
  }
  servers?: Array<{ name: string; error?: string | null; libraries_error?: string | null }>
  attention_items?: AttentionItem[]
  recent_activities?: Array<RecentCleanupActivity | SubscribeBackfillActivity>
  kept_local_count?: number
  small_confirm_items?: ReleaseSmallConfirmItem[]
  linked_cleanup?: { attention_items?: AttentionItem[]; recent_activities?: RecentCleanupActivity[] }
  release_local?: ReleaseLocalStatus
  transfer_refresh?: { attention_items?: AttentionItem[] }
  subscribe_backfill?: { recent_activities?: SubscribeBackfillActivity[] }
  plexmatch?: { attention_items?: AttentionItem[] }
  stats?: { week_added_titles: number; week_freed_bytes: number; total_freed_bytes: number } | null
}

/** 与后端 PUT /api/v1/plugin/Cirvel 对齐的 16 字段配置契约。 */
export interface CirvelPluginConfig {
  enabled: boolean
  plugin_key?: string
  transfer_refresh_enabled: boolean
  subscribe_backfill_enabled: boolean
  plexmatch_enabled: boolean
  linked_cleanup_enabled: boolean
  cloud_delete_enabled: boolean
  cloud_strm_remove_enabled: boolean
  cloud_mappings: CloudPathMappingInput[]
  release_local_enabled: boolean
  release_local_min_days: number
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
  preventIgnore?: boolean
  createdAt: number
  releaseGroupId?: string
  localSizeLabel?: string
  cloudSizeLabel?: string
}

export interface ActivityDetailEntry {
  kind: 'file' | 'cloud' | 'torrent' | 'history' | 'dir' | 'kept' | 'summary' | 'subscribe'
  label: string
  meta?: string
  reason?: string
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
  summary: string
  removed: ActivityDetailEntry[]
  kept: ActivityDetailEntry[]
  detailHeading?: string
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
  itemCount?: number
}

export interface CirvelHeroStats {
  weekAddedTitles: number
  weekFreedBytes: number
  totalFreedBytes: number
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
  hostCompatWarning?: string
  serverNotices: PlexServerNotice[]
  connection: { connected: boolean; lastMessageRelative?: string; serverName?: string; pluginKey: string }
  stats: CirvelHeroStats
  keptLocalCount: number
  releaseLocal: { enabled: boolean; confirmed: boolean; confirmedMinDays: number | null; minSeedingDays: number }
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

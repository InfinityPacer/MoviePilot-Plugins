import type { CirvelPluginConfig, CloudPathMappingInput } from '@/types/cirvel'

/** 本地表单编辑态配置结构，与后端 21 个持久化字段一一对应。 */
export interface CirvelConfigDraft {
  enabled: boolean
  sidebarNavEnabled: boolean
  pluginKey: string
  transferRefreshEnabled: boolean
  subscribeBackfillEnabled: boolean
  deleteCancelSubscribeEnabled: boolean
  plexmatchEnabled: boolean
  linkedCleanupEnabled: boolean
  cloudDeleteEnabled: boolean
  cloudStrmRemoveEnabled: boolean
  cloudMappings: CloudPathMappingInput[]
  releaseLocalEnabled: boolean
  releaseLocalMinDays: number
  releaseLocalIncludeUnseeded: boolean
  releaseLocalSkipFavorites: boolean
  releaseLocalSkipCollections: string[]
  protectedTags: string[]
  ingestNotifyEnabled: boolean
  playNotifyEnabled: boolean
  deleteNotifyEnabled: boolean
  alertNotifyEnabled: boolean
}

const BOOL_FIELD_KEYS: Array<keyof CirvelConfigDraft> = [
  'enabled',
  'sidebarNavEnabled',
  'transferRefreshEnabled',
  'subscribeBackfillEnabled',
  'deleteCancelSubscribeEnabled',
  'plexmatchEnabled',
  'linkedCleanupEnabled',
  'cloudDeleteEnabled',
  'cloudStrmRemoveEnabled',
  'releaseLocalEnabled',
  'releaseLocalIncludeUnseeded',
  'releaseLocalSkipFavorites',
  'ingestNotifyEnabled',
  'playNotifyEnabled',
  'deleteNotifyEnabled',
  'alertNotifyEnabled',
]

export function formatMaskedKey(raw: string, revealed: boolean): string {
  if (!raw || revealed || raw.length <= 14) return raw
  return `${raw.slice(0, 8)}••••••${raw.slice(-4)}`
}

export function parseProtectedTags(value: unknown): string[] {
  const rawList = Array.isArray(value)
    ? value.flatMap(item => String(item).split(/[,，;；\r\n]+/))
    : typeof value === 'string'
      ? value.split(/[,，;；\r\n]+/)
      : ['H&R']
  const seen = new Set<string>()
  const result: string[] = []
  for (const part of rawList) {
    const trimmed = part.trim()
    const key = trimmed.toLowerCase()
    if (!trimmed || seen.has(key)) continue
    seen.add(key)
    result.push(trimmed)
  }
  return result
}

export function protectedTagsSignature(value: unknown): string {
  return parseProtectedTags(value).join(',')
}

/** 清洗跳过合集名列表，保持输入顺序并按大小写折叠去重（与后端 normalize_skip_collections 一致）。 */
export function parseSkipCollections(value: unknown): string[] {
  const rawList = Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : typeof value === 'string'
      ? value.split(/[,，\r\n]+/)
      : []
  const seen = new Set<string>()
  const result: string[] = []
  for (const part of rawList) {
    const trimmed = part.trim()
    const key = trimmed.toLowerCase()
    if (!trimmed || seen.has(key)) continue
    seen.add(key)
    result.push(trimmed)
  }
  return result
}

export function skipCollectionsSignature(value: unknown): string {
  return JSON.stringify(parseSkipCollections(value))
}

/** 预览快照比对用的大小写无关合集签名，与后端 fold_name 口径一致。 */
export function skipCollectionsPreviewKey(value: unknown): string {
  return JSON.stringify(parseSkipCollections(value).map(item => item.toLowerCase()))
}

export function normalizeSeedDays(value: unknown, fallback = 7): number {
  if (value === null || value === undefined || (typeof value === 'string' && value.trim() === '')) return fallback
  const parsed = Number(value)
  if (!Number.isFinite(parsed) || parsed < 0) return fallback
  return Math.min(365, Math.round(parsed))
}

export function normalizeCloudMappings(value: unknown): CloudPathMappingInput[] {
  if (!Array.isArray(value)) return []
  const result: CloudPathMappingInput[] = []
  for (const item of value) {
    if (!item || typeof item !== 'object') continue
    const rec = item as Record<string, unknown>
    const plex_prefix = typeof rec.plex_prefix === 'string' ? rec.plex_prefix.trim() : ''
    const storage = typeof rec.storage === 'string' ? rec.storage.trim() : ''
    const cloud_prefix = typeof rec.cloud_prefix === 'string' ? rec.cloud_prefix.trim() : ''
    const server_id = typeof rec.server_id === 'string' && rec.server_id.trim() ? rec.server_id.trim() : null
    if (plex_prefix || storage || cloud_prefix) result.push({ plex_prefix, storage, cloud_prefix, server_id })
  }
  return result
}

export function cloudMappingsSignature(items: CloudPathMappingInput[]): string {
  return JSON.stringify(
    items.map(i => [i.plex_prefix.trim(), i.storage.trim(), i.cloud_prefix.trim(), i.server_id ?? '']),
  )
}

const boolOr = (val: unknown, fallback: boolean) => (typeof val === 'boolean' ? val : fallback)

export function normalizeConfigDraft(raw?: Record<string, unknown> | null): CirvelConfigDraft {
  const s = raw && typeof raw === 'object' ? raw : {}
  return {
    enabled: boolOr(s.enabled, true),
    sidebarNavEnabled: boolOr(s.sidebar_nav_enabled, true),
    pluginKey: typeof s.plugin_key === 'string' ? s.plugin_key.trim() : '',
    transferRefreshEnabled: boolOr(s.transfer_refresh_enabled, true),
    subscribeBackfillEnabled: boolOr(s.subscribe_backfill_enabled, true),
    deleteCancelSubscribeEnabled: boolOr(s.delete_cancel_subscribe_enabled, false),
    plexmatchEnabled: boolOr(s.plexmatch_enabled, false),
    linkedCleanupEnabled: boolOr(s.linked_cleanup_enabled, false),
    cloudDeleteEnabled: boolOr(s.cloud_delete_enabled, false),
    cloudStrmRemoveEnabled: boolOr(s.cloud_strm_remove_enabled, false),
    cloudMappings: normalizeCloudMappings(s.cloud_mappings),
    releaseLocalEnabled: boolOr(s.release_local_enabled, boolOr(s.release_local, false)),
    releaseLocalMinDays: normalizeSeedDays(s.release_local_min_days),
    releaseLocalIncludeUnseeded: boolOr(s.release_local_include_unseeded, false),
    releaseLocalSkipFavorites: boolOr(s.release_local_skip_favorites, false),
    releaseLocalSkipCollections: parseSkipCollections(s.release_local_skip_collections),
    protectedTags: 'protected_tags' in s ? parseProtectedTags(s.protected_tags) : ['H&R'],
    ingestNotifyEnabled: boolOr(s.ingest_notify_enabled, false),
    playNotifyEnabled: boolOr(s.play_notify_enabled, false),
    deleteNotifyEnabled: boolOr(s.delete_notify_enabled, false),
    alertNotifyEnabled: boolOr(s.alert_notify_enabled, false),
  }
}

export function cloneConfigDraft(draft: CirvelConfigDraft): CirvelConfigDraft {
  return {
    ...draft,
    releaseLocalSkipCollections: [...draft.releaseLocalSkipCollections],
    protectedTags: [...draft.protectedTags],
    cloudMappings: draft.cloudMappings.map(i => ({ ...i })),
  }
}

export function countConfigDiffs(draft: CirvelConfigDraft, base: CirvelConfigDraft): number {
  let count = BOOL_FIELD_KEYS.filter(key => draft[key] !== base[key]).length
  if (cloudMappingsSignature(draft.cloudMappings) !== cloudMappingsSignature(base.cloudMappings)) count += 1
  if (normalizeSeedDays(draft.releaseLocalMinDays) !== normalizeSeedDays(base.releaseLocalMinDays)) count += 1
  if (
    skipCollectionsSignature(draft.releaseLocalSkipCollections) !==
    skipCollectionsSignature(base.releaseLocalSkipCollections)
  ) {
    count += 1
  }
  if (protectedTagsSignature(draft.protectedTags) !== protectedTagsSignature(base.protectedTags)) count += 1
  return count
}

export function serializeConfigPayload(draft: CirvelConfigDraft): CirvelPluginConfig {
  const cloud_mappings = draft.cloudMappings
    .map(i => ({
      plex_prefix: i.plex_prefix.trim(),
      storage: i.storage.trim(),
      cloud_prefix: i.cloud_prefix.trim(),
      server_id: i.server_id,
    }))
    .filter(i => i.plex_prefix && i.storage && i.cloud_prefix)

  const payload: CirvelPluginConfig = {
    enabled: draft.enabled,
    sidebar_nav_enabled: draft.sidebarNavEnabled,
    transfer_refresh_enabled: draft.transferRefreshEnabled,
    subscribe_backfill_enabled: draft.subscribeBackfillEnabled,
    delete_cancel_subscribe_enabled: draft.deleteCancelSubscribeEnabled,
    plexmatch_enabled: draft.plexmatchEnabled,
    linked_cleanup_enabled: draft.linkedCleanupEnabled,
    cloud_delete_enabled: draft.cloudDeleteEnabled,
    cloud_strm_remove_enabled: draft.cloudStrmRemoveEnabled,
    cloud_mappings,
    release_local_enabled: draft.releaseLocalEnabled,
    release_local_min_days: normalizeSeedDays(draft.releaseLocalMinDays),
    release_local_include_unseeded: draft.releaseLocalIncludeUnseeded,
    release_local_skip_favorites: draft.releaseLocalSkipFavorites,
    release_local_skip_collections: parseSkipCollections(draft.releaseLocalSkipCollections),
    protected_tags: draft.protectedTags.join(','),
    ingest_notify_enabled: draft.ingestNotifyEnabled,
    play_notify_enabled: draft.playNotifyEnabled,
    delete_notify_enabled: draft.deleteNotifyEnabled,
    alert_notify_enabled: draft.alertNotifyEnabled,
  }
  if (draft.pluginKey) payload.plugin_key = draft.pluginKey
  return payload
}

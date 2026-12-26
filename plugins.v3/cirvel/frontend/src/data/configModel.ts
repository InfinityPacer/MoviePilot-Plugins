import { buildSamplePluginKey } from '@cirvel-mock-scenarios'

import type { CirvelPluginConfig } from '@/types/cirvel'

/** 本地表单编辑态使用的配置结构（仅包含后端真实持久化的插件配置字段）。 */
export interface CirvelConfigDraft {
  enabled: boolean
  transferRefreshEnabled: boolean
  subscribeBackfillEnabled: boolean
  plexmatchEnabled: boolean
  linkedCleanupEnabled: boolean
  cloudDeleteEnabled: boolean
  cloudStrmRemoveEnabled: boolean
  releaseLocalEnabled: boolean
  releaseLocalMinDays: number
  ingestNotifyEnabled: boolean
  playNotifyEnabled: boolean
  alertNotifyEnabled: boolean
  protectedTags: string[]
  pluginKey: string
}

/** 统一脱敏展示 48 位密钥：显示前 8 位与后 4 位，中间 6 个圆点避免窄卡折行。 */
export function formatMaskedKey(raw: string, revealed: boolean): string {
  if (!raw) return ''
  if (revealed) return raw
  if (raw.length <= 14) return raw
  return `${raw.slice(0, 8)}••••••${raw.slice(-4)}`
}

/** 解析逗号或换行分隔的保护标签配置，同时兼容字符串与数组。 */
export function parseProtectedTags(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.map(item => String(item).trim()).filter(Boolean)
  }
  if (typeof value === 'string') {
    return value
      .split(/[,，\n]/)
      .map(item => item.trim())
      .filter(Boolean)
  }
  return ['H&R']
}

function normalizeSeedDays(value: unknown): number {
  const parsed = Number(value)
  if (!Number.isFinite(parsed) || parsed < 0) return 7
  return Math.min(365, Math.round(parsed))
}

/** 将宿主 `GET plugin/form/<id>` 返回的配置字典归一化为表单草稿。 */
export function normalizeConfigDraft(raw?: Record<string, unknown> | null): CirvelConfigDraft {
  const source = raw && typeof raw === 'object' ? raw : {}
  const fallbackKey = __CIRVEL_MOCK__ ? buildSamplePluginKey(0) : ''
  const rawKey = typeof source.plugin_key === 'string' ? source.plugin_key.trim() : ''
  const normalizedKey = rawKey || fallbackKey

  return {
    enabled: typeof source.enabled === 'boolean' ? source.enabled : true,
    transferRefreshEnabled:
      typeof source.transfer_refresh_enabled === 'boolean' ? source.transfer_refresh_enabled : true,
    subscribeBackfillEnabled:
      typeof source.subscribe_backfill_enabled === 'boolean' ? source.subscribe_backfill_enabled : true,
    plexmatchEnabled: typeof source.plexmatch_enabled === 'boolean' ? source.plexmatch_enabled : false,
    linkedCleanupEnabled: typeof source.linked_cleanup_enabled === 'boolean' ? source.linked_cleanup_enabled : false,
    cloudDeleteEnabled: typeof source.cloud_delete_enabled === 'boolean' ? source.cloud_delete_enabled : false,
    cloudStrmRemoveEnabled:
      typeof source.cloud_strm_remove_enabled === 'boolean' ? source.cloud_strm_remove_enabled : false,
    releaseLocalEnabled:
      typeof source.release_local_enabled === 'boolean'
        ? source.release_local_enabled
        : typeof source.release_local === 'boolean'
          ? source.release_local
          : false,
    releaseLocalMinDays: normalizeSeedDays(source.release_local_min_days),
    ingestNotifyEnabled: typeof source.ingest_notify_enabled === 'boolean' ? source.ingest_notify_enabled : false,
    playNotifyEnabled: typeof source.play_notify_enabled === 'boolean' ? source.play_notify_enabled : false,
    alertNotifyEnabled: typeof source.alert_notify_enabled === 'boolean' ? source.alert_notify_enabled : false,
    protectedTags: 'protected_tags' in source ? parseProtectedTags(source.protected_tags) : ['H&R'],
    pluginKey: normalizedKey,
  }
}

/** 克隆草稿，避免基线与编辑态共享数组引用。 */
export function cloneConfigDraft(draft: CirvelConfigDraft): CirvelConfigDraft {
  return {
    ...draft,
    protectedTags: [...draft.protectedTags],
  }
}

/** 序列化为后端 `PUT plugin/<id>` 与 `Cirvel.init_plugin` 严格对齐的配置字典。 */
export function serializeConfigPayload(draft: CirvelConfigDraft): CirvelPluginConfig {
  const payload: CirvelPluginConfig = {
    enabled: draft.enabled,
    linked_cleanup_enabled: draft.linkedCleanupEnabled,
    cloud_delete_enabled: draft.cloudDeleteEnabled,
    cloud_strm_remove_enabled: draft.cloudStrmRemoveEnabled,
    release_local_enabled: draft.releaseLocalEnabled,
    release_local_min_days: normalizeSeedDays(draft.releaseLocalMinDays),
    transfer_refresh_enabled: draft.transferRefreshEnabled,
    subscribe_backfill_enabled: draft.subscribeBackfillEnabled,
    plexmatch_enabled: draft.plexmatchEnabled,
    ingest_notify_enabled: draft.ingestNotifyEnabled,
    play_notify_enabled: draft.playNotifyEnabled,
    alert_notify_enabled: draft.alertNotifyEnabled,
    protected_tags: draft.protectedTags.join(','),
  }
  if (draft.pluginKey) {
    payload.plugin_key = draft.pluginKey
  }
  return payload
}

import { describe, expect, it } from 'vitest'

import {
  cloneConfigDraft,
  cloudMappingsSignature,
  countConfigDiffs,
  formatMaskedKey,
  normalizeCloudMappings,
  normalizeConfigDraft,
  normalizeSeedDays,
  parseProtectedTags,
  protectedTagsSignature,
  serializeConfigPayload,
} from '@/data/configModel'

describe('configModel', () => {
  it('normalizes defaults for all 18 persisted config fields without mock keys', () => {
    const draft = normalizeConfigDraft(null)
    expect(draft).toEqual({
      enabled: true,
      sidebarNavEnabled: true,
      pluginKey: '',
      transferRefreshEnabled: true,
      subscribeBackfillEnabled: true,
      plexmatchEnabled: false,
      linkedCleanupEnabled: false,
      cloudDeleteEnabled: false,
      cloudStrmRemoveEnabled: false,
      cloudMappings: [],
      releaseLocalEnabled: false,
      releaseLocalMinDays: 7,
      releaseLocalIncludeUnseeded: false,
      protectedTags: ['H&R'],
      ingestNotifyEnabled: false,
      playNotifyEnabled: false,
      deleteNotifyEnabled: false,
      alertNotifyEnabled: false,
    })
  })

  it('round-trips all 18 fields including sidebar_nav_enabled, release_local_include_unseeded, and delete_notify_enabled', () => {
    const raw = {
      enabled: false,
      sidebar_nav_enabled: false,
      plugin_key: 'a'.repeat(48),
      transfer_refresh_enabled: false,
      subscribe_backfill_enabled: false,
      plexmatch_enabled: true,
      linked_cleanup_enabled: true,
      cloud_delete_enabled: true,
      cloud_strm_remove_enabled: true,
      cloud_mappings: [
        { plex_prefix: '/strm/movies', storage: 'u115', cloud_prefix: '/Movies', server_id: 'srv-1' },
        { plex_prefix: ' ', storage: '', cloud_prefix: '', server_id: null },
      ],
      release_local_enabled: true,
      release_local_min_days: 14,
      release_local_include_unseeded: true,
      protected_tags: 'H&R，保种, H&R',
      ingest_notify_enabled: true,
      play_notify_enabled: true,
      delete_notify_enabled: true,
      alert_notify_enabled: true,
    }

    const draft = normalizeConfigDraft(raw)
    expect(draft.sidebarNavEnabled).toBe(false)
    expect(draft.protectedTags).toEqual(['H&R', '保种'])
    expect(draft.releaseLocalIncludeUnseeded).toBe(true)
    expect(draft.cloudMappings).toEqual([
      { plex_prefix: '/strm/movies', storage: 'u115', cloud_prefix: '/Movies', server_id: 'srv-1' },
    ])

    const payload = serializeConfigPayload(draft)
    expect(Object.keys(payload).sort()).toEqual([
      'alert_notify_enabled',
      'cloud_delete_enabled',
      'cloud_mappings',
      'cloud_strm_remove_enabled',
      'delete_notify_enabled',
      'enabled',
      'ingest_notify_enabled',
      'linked_cleanup_enabled',
      'play_notify_enabled',
      'plexmatch_enabled',
      'plugin_key',
      'protected_tags',
      'release_local_enabled',
      'release_local_include_unseeded',
      'release_local_min_days',
      'sidebar_nav_enabled',
      'subscribe_backfill_enabled',
      'transfer_refresh_enabled',
    ])
    expect(payload.sidebar_nav_enabled).toBe(false)
    expect(payload.release_local_include_unseeded).toBe(true)
    expect(payload.delete_notify_enabled).toBe(true)
    expect(payload.protected_tags).toBe('H&R,保种')
    expect(payload.cloud_mappings).toHaveLength(1)
  })

  it('clamps seed days and handles empty / zero / negative / overflow boundaries', () => {
    expect(normalizeSeedDays(0)).toBe(0)
    expect(normalizeSeedDays('0')).toBe(0)
    expect(normalizeSeedDays('')).toBe(7)
    expect(normalizeSeedDays('   ', 14)).toBe(14)
    expect(normalizeSeedDays(null, 14)).toBe(14)
    expect(normalizeSeedDays(-5)).toBe(7)
    expect(normalizeSeedDays('invalid')).toBe(7)
    expect(normalizeSeedDays(999)).toBe(365)
    expect(normalizeSeedDays(12.6)).toBe(13)
  })

  it('parses protected tags with semicolons/CR and case-insensitive deduplication preserving first casing', () => {
    expect(parseProtectedTags('')).toEqual([])
    expect(parseProtectedTags('H&R; h&r；保种\r\nKeep, KEEP')).toEqual(['H&R', '保种', 'Keep'])
    expect(parseProtectedTags(['H&R, 保种', 'h&r', '  keep  '])).toEqual(['H&R', '保种', 'keep'])
    expect(parseProtectedTags(undefined)).toEqual(['H&R'])
    expect(protectedTagsSignature(['H&R', ' 保种 ', 'h&r'])).toBe('H&R,保种')
    expect(protectedTagsSignature([])).toBe('')
  })

  it('counts config diffs accurately and clones nested arrays independently', () => {
    const base = normalizeConfigDraft({
      cloud_mappings: [{ plex_prefix: '/strm', storage: 'u115', cloud_prefix: '/media', server_id: null }],
    })
    const draft = cloneConfigDraft(base)
    expect(countConfigDiffs(draft, base)).toBe(0)

    draft.sidebarNavEnabled = false
    draft.deleteNotifyEnabled = true
    draft.releaseLocalIncludeUnseeded = true
    draft.cloudMappings[0].cloud_prefix = '/media/movies'
    expect(base.cloudMappings[0].cloud_prefix).toBe('/media')
    expect(countConfigDiffs(draft, base)).toBe(4)
    expect(cloudMappingsSignature(draft.cloudMappings)).not.toBe(cloudMappingsSignature(base.cloudMappings))
  })

  it('masks 48-char keys and ignores empty mappings during normalization', () => {
    const key = '0123456789abcdef0123456789abcdef0123456789abcdef'
    expect(formatMaskedKey(key, false)).toBe('01234567••••••cdef')
    expect(formatMaskedKey(key, true)).toBe(key)
    expect(formatMaskedKey('', false)).toBe('')
    expect(normalizeCloudMappings([{ plex_prefix: '', storage: '', cloud_prefix: '' }])).toEqual([])
  })
})

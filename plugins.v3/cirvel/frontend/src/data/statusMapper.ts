import {
  ensureSentencePeriod,
  formatBytes,
  formatClockTime,
  formatDayGroup,
  formatProxiedMediaUrl,
  formatRelativeTime,
} from '@/data/formatters'
import type {
  ActivityDetailEntry,
  ActivityOutcomeTag,
  ActivityViewItem,
  ActivityVisualKind,
  AttentionCategory,
  AttentionItem,
  CirvelStatusData,
  CirvelStatusViewModel,
  CollagePosterSource,
  NewArrivalItem,
  PendingGroup,
  PendingSource,
  PendingViewItem,
  PlexServerNotice,
  RecentCleanupActivity,
  SubscribeBackfillActivity,
} from '@/types/cirvel'

const WAITING_CATS: ReadonlySet<AttentionCategory> = new Set([
  'downloader_offline',
  'disk_offline',
  'cloud_rate_limit',
  'torrent_active',
])
const DETAIL_HEADINGS: Record<string, string | undefined> = {
  library_new: '入库详情',
  cloud_delete: '已删除网盘文件',
  release_local: '已释放本地',
  server_alert: '故障说明',
}

function normalizeTitle(rawTitle: string, existingYear?: number | null): { title: string; year?: number } {
  let clean =
    rawTitle
      .trim()
      .replace(/[（(]\.plexmatch[）)]$/i, '')
      .trim() || rawTitle.trim()
  let year: number | undefined = existingYear ?? undefined
  if (!year && clean.length > 7 && clean.endsWith(')')) {
    const open = clean.lastIndexOf('(')
    const candidate = open > 0 ? clean.slice(open + 1, -1).trim() : ''
    if (/^(19|20)\d{2}$/.test(candidate)) {
      clean = clean.slice(0, open).trim() || clean
      year = Number(candidate)
    }
  }
  const idx = clean.lastIndexOf(' 第 ')
  if (idx > 0 && clean.endsWith(' 季')) {
    const left = clean.slice(0, idx).trimEnd()
    if (left && !left.endsWith('·')) clean = `${left} · ${clean.slice(idx + 1)}`
  }
  return { title: clean, year }
}

const normalizeBytePrecision = (text: string) =>
  text.replace(/\b(\d{1,6})\.(\d)0 (KB|MB|GB)\b/g, '$1.$2 $3').replace(/\b(\d{1,6})\.00 (KB|MB|GB)\b/g, '$1 $2')

function extractArrivalSpec(summary: string, mediaType: 'movie' | 'tv' | null): string {
  const trimmed = summary.trim()
  if (!trimmed) return mediaType === 'tv' ? '已入库剧集' : '已入库'
  const open = trimmed.lastIndexOf('（')
  const close = trimmed.lastIndexOf('）')
  const main = open > 0 && close > open ? trimmed.slice(0, open).trim() : trimmed
  const quality = open > 0 && close > open ? trimmed.slice(open + 1, close).trim() : ''
  if (mediaType === 'tv' || main.includes('集')) {
    const ep = main.replace(/^新增/, '').trim()
    return ep && quality ? `${ep} · ${quality.split('·')[0]?.trim() || quality}` : ep || quality || trimmed
  }
  return quality || main.replace(/^新增/, '').trim() || trimmed
}

function hasSizeInText(text: string, sizeLabel: string): boolean {
  if (!sizeLabel) return false
  if (text.includes(sizeLabel)) return true
  const m = /^(\d+(?:\.\d+)?)\s*([KMGTP]?B)$/i.exec(sizeLabel)
  if (!m) return false
  const n = Number(m[1])
  return Number.isFinite(n) && (text.includes(`${n.toFixed(2)} ${m[2]}`) || text.includes(`${n.toFixed(1)} ${m[2]}`))
}

function mapAttentionItem(item: AttentionItem, source: PendingSource, nowMs: number): PendingViewItem {
  const category = item.category
  const group: PendingGroup =
    source === 'transfer_refresh' || source === 'plexmatch' || !WAITING_CATS.has(category) ? 'decision' : 'waiting'
  let meta: string | undefined
  let metaIsPath = false
  const parts: string[] = []
  if (item.location && !item.reason.includes(item.location)) {
    parts.push(item.location)
    metaIsPath = item.location.startsWith('/')
  }
  if (item.size && item.size > 0) {
    const sz = formatBytes(item.size)
    if (sz && !hasSizeInText(item.reason, sz)) parts.push(sz)
  }
  if (parts.length) meta = parts.join(' · ')

  const { title, year } = normalizeTitle(item.title, item.year)

  return {
    id: item.item_id,
    source,
    category,
    group,
    title,
    subtitle: year ? String(year) : undefined,
    reason: ensureSentencePeriod(normalizeBytePrecision(item.reason)),
    meta,
    metaIsPath,
    timeLabel: item.created_at > 0 ? formatRelativeTime(item.created_at, nowMs) : '',
    retryable: item.retryable,
    createdAt: item.created_at,
  }
}

function resolveCleanupOutcomeTag(act: RecentCleanupActivity, hasRemoval: boolean): ActivityOutcomeTag {
  if (act.kind === 'release_local') {
    return hasRemoval ? { label: '已释放', tone: 'success' } : { label: '未释放', tone: 'neutral' }
  }
  if (act.kind === 'server_alert') return { label: '运行提醒', tone: 'warning' }
  if (act.kind === 'library_new') return { label: '新入库', tone: 'success' }
  return hasRemoval ? { label: '联动清理', tone: 'primary' } : { label: '未删跳过', tone: 'neutral' }
}

function formatCloudStorageDisplay(rawStorage: string, storageNames?: ReadonlyMap<string, string>): string {
  const trimmed = rawStorage.trim()
  if (!trimmed) return ''
  const mapped = storageNames?.get(trimmed)
  if (mapped && !mapped.startsWith('storage-')) return mapped
  return /^storage-[0-9a-f]{12,}$/i.test(trimmed) ? '网盘' : trimmed
}

function mapCleanupActivity(
  act: RecentCleanupActivity,
  nowMs: number,
  useCache: boolean,
  storageNames?: ReadonlyMap<string, string>,
): ActivityViewItem {
  const removedPlexVersions = Math.max(0, act.removed_plex_versions ?? 0)
  const removed: ActivityDetailEntry[] = [
    ...act.deleted_files.map(file => {
      const sz = formatBytes(file.size ?? (file.freed_size > 0 ? file.freed_size : null)) || undefined
      const isCloud = Boolean(file.storage && file.storage !== 'local')
      const storageLabel = isCloud ? formatCloudStorageDisplay(file.storage, storageNames) : ''
      return {
        kind: (isCloud ? 'cloud' : 'file') as ActivityDetailEntry['kind'],
        label: file.path || file.name,
        meta: isCloud ? [storageLabel, sz].filter(Boolean).join(' · ') : sz,
      }
    }),
    ...(removedPlexVersions > 0 && act.deleted_files.length === 0
      ? [{ kind: 'summary' as const, label: `已移除 ${removedPlexVersions} 个 Plex 本地版本` }]
      : []),
    ...act.removed_torrents.map(t => ({
      kind: 'torrent' as const,
      label: t.name || t.hash,
      meta: t.downloader || undefined,
    })),
    ...(act.deleted_history_count > 0
      ? [{ kind: 'history' as const, label: `${act.deleted_history_count} 条整理记录` }]
      : []),
    ...(act.removed_dirs.length
      ? [
          {
            kind: 'dir' as const,
            label:
              act.removed_dirs.length === 1
                ? `已移走空文件夹 ${act.removed_dirs[0]}`
                : `已移走 ${act.removed_dirs.length} 个空文件夹`,
          },
        ]
      : []),
  ]

  const summary = normalizeBytePrecision(act.summary)
  const cleanedNotes = act.kept_notes.map(n => n.trim()).filter(Boolean)
  const kept: ActivityDetailEntry[] = [
    ...act.kept_torrents.map(t => ({
      kind: 'kept' as const,
      label: t.downloader ? `${t.name}（${t.downloader}）` : t.name,
      reason: t.reason ?? undefined,
    })),
    // 多条跳过原因时全部保留，确保类似多条件未删项可展开逐条阅读。
    ...cleanedNotes
      .filter(n => act.kept_torrents.length > 0 || cleanedNotes.length > 1 || !summary.includes(n))
      .map(label => ({ kind: 'note' as const, label })),
  ]

  const { title, year } = normalizeTitle(act.title, act.year)
  const poster = formatProxiedMediaUrl(act.poster, 'poster', useCache)
  const visualKind: ActivityVisualKind =
    act.kind === 'server_alert'
      ? 'alert'
      : act.poster
        ? 'poster'
        : act.item_count > 1
          ? 'batch'
          : act.kind === 'release_local'
            ? 'release'
            : 'missing'
  const freedLabel = act.freed_bytes > 0 ? formatBytes(act.freed_bytes) : undefined
  const hasRemoval = removed.length > 0 || Boolean(freedLabel) || removedPlexVersions > 0

  return {
    id: act.activity_id,
    kind: act.kind,
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title,
    year,
    mediaType: act.media_type ?? undefined,
    visualKind,
    posterUrl: poster.primary,
    posterFallbackUrl: poster.fallback,
    batchCount:
      act.item_count > 1 && (act.kind === 'library_new' || act.media_type === 'tv' || !act.poster)
        ? act.item_count
        : undefined,
    freedLabel,
    outcomeTag: resolveCleanupOutcomeTag(act, hasRemoval),
    summary,
    removed,
    kept,
    detailHeading: DETAIL_HEADINGS[act.kind],
  }
}

function normalizeSubscribeSummary(raw: string): string {
  const trimmed = raw.trim()
  const prefix = '已有第'
  const suffix = '集，不再重复下载'
  if (trimmed.startsWith(prefix) && trimmed.endsWith(suffix)) {
    const middle = trimmed.slice(prefix.length, trimmed.length - suffix.length).trim()
    if (middle) return `订阅进度漏记了 Plex 已有的第 ${middle} 集，已补标为已下载`
  }
  return raw
}

function mapSubscribeActivity(act: SubscribeBackfillActivity, nowMs: number, useCache: boolean): ActivityViewItem {
  const { title, year } = normalizeTitle(act.title, act.year)
  const poster = formatProxiedMediaUrl(act.poster, 'poster', useCache)
  return {
    id: act.activity_id,
    kind: 'subscribe_backfill',
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title,
    year,
    mediaType: 'tv',
    visualKind: poster.primary ? 'poster' : 'missing',
    posterUrl: poster.primary,
    posterFallbackUrl: poster.fallback,
    outcomeTag: { label: '同步订阅进度', tone: 'info' },
    summary: normalizeSubscribeSummary(act.summary),
    removed: act.episodes.length
      ? [
          {
            kind: 'subscribe',
            label: `第 ${act.episodes.join('、')} 集已补入这张订阅的「已下载」进度`,
            meta: `共 ${act.episodes.length} 集`,
            reason: '手动下载、后建订阅或外部入库的剧集不会自动记入订阅进度，补标后刷新订阅不再重复下载',
          },
        ]
      : [],
    kept: [],
    detailHeading: '已标为订阅已下载',
  }
}

function buildServerNotices(status: CirvelStatusData): PlexServerNotice[] {
  const servers = status.servers ?? []
  if (!servers.length) {
    return [
      {
        id: 'plex-not-configured',
        tone: 'warning',
        title: '还没有配置 Plex',
        message: '请先到 MoviePilot 系统设置添加 Plex 媒体服务器，再配合 Cirvel 同步与清理。',
      },
    ]
  }
  const notices: PlexServerNotice[] = []
  for (const srv of servers) {
    if (srv.error) {
      notices.push({
        id: `plex-err:${srv.name}`,
        tone: 'error',
        title: `无法连接「${srv.name}」`,
        message: `${ensureSentencePeriod(srv.error)}请在 MoviePilot 系统设置检查 Plex 地址与令牌。`,
        canRetry: true,
      })
    } else if (srv.libraries_error) {
      notices.push({
        id: `plex-lib:${srv.name}`,
        tone: 'error',
        title: `读不到「${srv.name}」的媒体库`,
        message: `${ensureSentencePeriod(srv.libraries_error)}请确认 Plex 在线并有权限访问媒体库。`,
        canRetry: true,
      })
    }
  }
  return notices
}

/** 将 GET /status 返回数据映射为前端展示快照（兼容顶层与分组载荷）。 */
export function mapCirvelStatusToViewModel(
  status: CirvelStatusData,
  nowMs = Date.now(),
  useCache = false,
): CirvelStatusViewModel {
  const seenPending = new Set<string>()
  const pendingItems: PendingViewItem[] = []
  const sources: Array<[PendingSource, AttentionItem[]]> = [
    ['system', status.attention_items ?? []],
    ['linked_cleanup', status.linked_cleanup?.attention_items ?? []],
    ['transfer_refresh', status.transfer_refresh?.attention_items ?? []],
    ['plexmatch', status.plexmatch?.attention_items ?? []],
  ]
  for (const [src, list] of sources) {
    for (const item of list) {
      if (seenPending.has(item.item_id)) continue
      seenPending.add(item.item_id)
      pendingItems.push(mapAttentionItem(item, src, nowMs))
    }
  }

  const rl = status.release_local
  if (rl?.enabled && !rl.confirmed && !pendingItems.some(i => i.category === 'release_unconfirmed')) {
    pendingItems.unshift({
      id: 'release_unconfirmed',
      source: 'release_local',
      category: 'release_unconfirmed',
      group: 'decision',
      title: '待确认释放清单',
      reason: '释放本地已打开但尚未确认清单，确认前不会自动删除本地文件。',
      timeLabel: '',
      retryable: false,
      createdAt: Math.floor(nowMs / 1000),
    })
  }
  pendingItems.sort((a, b) => b.createdAt - a.createdAt)

  const seenAct = new Set<string>()
  const cleanupRaw: RecentCleanupActivity[] = []
  const subRaw: SubscribeBackfillActivity[] = []
  for (const entry of [
    ...(status.recent_activities ?? []),
    ...(status.linked_cleanup?.recent_activities ?? []),
    ...(status.subscribe_backfill?.recent_activities ?? []),
  ]) {
    if (seenAct.has(entry.activity_id)) continue
    seenAct.add(entry.activity_id)
    if (entry.kind === 'subscribe_backfill') subRaw.push(entry)
    else cleanupRaw.push(entry)
  }

  const sortedIngest = cleanupRaw.filter(a => a.kind === 'library_new').sort((a, b) => b.completed_at - a.completed_at)
  const arrivalsByWork = new Map<string, { act: RecentCleanupActivity; backdrop: string | null }>()
  for (const a of sortedIngest) {
    const { title, year } = normalizeTitle(a.title, a.year)
    const isSummaryBatch = a.item_count > 1 && !a.media_type
    const workKey = isSummaryBatch
      ? `sum:${a.activity_id}`
      : `work:${a.media_type || ''}:${title.toLowerCase()}:${year ?? ''}`
    const existing = arrivalsByWork.get(workKey)
    if (!existing) {
      arrivalsByWork.set(workKey, { act: a, backdrop: a.backdrop ?? null })
    } else if (!existing.backdrop && a.backdrop) {
      existing.backdrop = a.backdrop
    }
  }
  const newArrivals: NewArrivalItem[] = [...arrivalsByWork.values()].map(({ act: a, backdrop }) => {
    const { title, year } = normalizeTitle(a.title, a.year)
    const stageMedia = formatProxiedMediaUrl(backdrop, 'stage', useCache)
    const cardMedia = formatProxiedMediaUrl(backdrop, 'card', useCache)
    const seenPosters = new Set<string>()
    const collagePosters: CollagePosterSource[] = []
    if (Array.isArray(a.posters)) {
      for (const raw of a.posters) {
        if (collagePosters.length >= 4) break
        const media = formatProxiedMediaUrl(raw, 'poster', useCache)
        if (!media.primary || seenPosters.has(media.primary)) continue
        seenPosters.add(media.primary)
        collagePosters.push({ primary: media.primary, fallback: media.fallback })
      }
    }
    return {
      id: a.activity_id,
      title,
      year,
      mediaType: a.media_type ?? undefined,
      specLabel: extractArrivalSpec(a.summary, a.media_type),
      timeLabel: formatRelativeTime(a.completed_at, nowMs),
      completedAt: a.completed_at,
      stageBackdropUrl: stageMedia.primary,
      stageBackdropFallbackUrl: stageMedia.fallback,
      cardBackdropUrl: cardMedia.primary,
      cardBackdropFallbackUrl: cardMedia.fallback,
      collagePosters: collagePosters.length > 0 ? collagePosters : undefined,
      itemCount: a.item_count > 1 ? a.item_count : undefined,
    }
  })

  const storageNames = new Map<string, string>()
  for (const m of status.cloud_delete?.mappings ?? []) {
    const sid = typeof m?.storage === 'string' ? m.storage.trim() : ''
    const sname = typeof m?.storage_name === 'string' ? m.storage_name.trim() : ''
    if (sid && sname && !sname.startsWith('storage-')) storageNames.set(sid, sname)
  }

  return {
    enabled: status.enabled,
    sidebarNavEnabled: status.sidebar_nav_enabled ?? true,
    hostCompatWarning:
      status.host_compat && !status.host_compat.history_deleted_supported && status.host_compat.message
        ? ensureSentencePeriod(status.host_compat.message)
        : undefined,
    serverNotices: buildServerNotices(status),
    servers: (status.servers ?? []).map(srv => ({
      name: srv.name,
      libraryCount: Array.isArray(srv.libraries) ? srv.libraries.length : 0,
      hasError: Boolean(srv.error || srv.libraries_error),
    })),
    capabilities: {
      transferRefreshEnabled: Boolean(status.transfer_refresh?.enabled),
      transferPendingCount: Math.max(0, status.transfer_refresh?.pending_count ?? 0),
      subscribeBackfillEnabled: Boolean(status.subscribe_backfill?.enabled),
      deleteCancelSubscribeEnabled: Boolean(status.subscribe_backfill?.delete_cancel_subscribe_enabled),
      plexmatchEnabled: Boolean(status.plexmatch?.enabled),
      linkedCleanupEnabled: Boolean(status.linked_cleanup?.enabled),
      protectedTagsCount: status.linked_cleanup?.protected_tags?.length ?? 0,
      cloudDeleteEnabled: Boolean(status.cloud_delete?.enabled),
      cloudStrmRemoveEnabled: Boolean(status.cloud_delete?.strm_remove_enabled),
      cloudMappingsCount: Array.isArray(status.cloud_delete?.mappings) ? status.cloud_delete.mappings.length : 0,
      ingestNotifyEnabled: Boolean(status.ingest_notify?.enabled),
      playNotifyEnabled: Boolean(status.ingest_notify?.play_enabled),
      deleteNotifyEnabled: Boolean(status.ingest_notify?.delete_enabled),
      alertNotifyEnabled: Boolean(status.ingest_notify?.alert_enabled),
    },
    connection: {
      connected: status.connection.connected,
      lastMessageRelative:
        status.connection.last_message_at !== null
          ? formatRelativeTime(status.connection.last_message_at, nowMs)
          : undefined,
      serverName: status.connection.last_server_name || status.servers?.[0]?.name || undefined,
      pluginKey: status.connection.plugin_key,
    },
    stats: {
      weekAddedTitles: Math.max(0, status.stats?.week_added_titles ?? 0),
      weekFreedBytes: Math.max(0, status.stats?.week_freed_bytes ?? 0),
      weekCleanedCount: Math.max(0, status.stats?.week_cleaned_count ?? 0),
      totalFreedBytes: Math.max(0, status.stats?.total_freed_bytes ?? 0),
      totalCleanedCount: Math.max(0, status.stats?.total_cleaned_count ?? 0),
    },
    keptLocalCount: Math.max(0, rl?.kept_local_count ?? status.kept_local_count ?? 0),
    releaseLocal: {
      enabled: Boolean(rl?.enabled),
      confirmed: Boolean(rl?.confirmed),
      confirmedMinDays: rl?.confirmed_min_days ?? null,
      minSeedingDays: rl?.min_seeding_days ?? 7,
      includeUnseeded: Boolean(rl?.include_unseeded),
      skipFavorites: Boolean(rl?.skip_favorites),
      skipCollections: Array.isArray(rl?.skip_collections) ? rl.skip_collections : [],
      availableCollections: Array.isArray(rl?.available_collections) ? rl.available_collections : [],
      keptItems: Array.isArray(rl?.kept_items) ? rl.kept_items : [],
    },
    newArrivals,
    pendingItems,
    activities: [
      ...cleanupRaw.map(a => mapCleanupActivity(a, nowMs, useCache, storageNames)),
      ...subRaw.map(a => mapSubscribeActivity(a, nowMs, useCache)),
    ].sort((a, b) => b.completedAt - a.completedAt),
  }
}

export const createEmptyStatusViewModel = (): CirvelStatusViewModel => ({
  enabled: true,
  sidebarNavEnabled: true,
  serverNotices: [],
  servers: [],
  capabilities: {
    transferRefreshEnabled: false,
    transferPendingCount: 0,
    subscribeBackfillEnabled: false,
    deleteCancelSubscribeEnabled: false,
    plexmatchEnabled: false,
    linkedCleanupEnabled: false,
    protectedTagsCount: 0,
    cloudDeleteEnabled: false,
    cloudStrmRemoveEnabled: false,
    cloudMappingsCount: 0,
    ingestNotifyEnabled: false,
    playNotifyEnabled: false,
    deleteNotifyEnabled: false,
    alertNotifyEnabled: false,
  },
  connection: { connected: false, pluginKey: '' },
  stats: { weekAddedTitles: 0, weekFreedBytes: 0, weekCleanedCount: 0, totalFreedBytes: 0, totalCleanedCount: 0 },
  keptLocalCount: 0,
  releaseLocal: {
    enabled: false,
    confirmed: false,
    confirmedMinDays: null,
    minSeedingDays: 7,
    includeUnseeded: false,
    skipFavorites: false,
    skipCollections: [],
    availableCollections: [],
    keptItems: [],
  },
  newArrivals: [],
  pendingItems: [],
  activities: [],
})

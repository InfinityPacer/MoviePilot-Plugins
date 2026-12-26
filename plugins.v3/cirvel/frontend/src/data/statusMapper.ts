import {
  formatBytes,
  formatClockTime,
  formatDayGroup,
  formatProxiedMediaUrl,
  formatRelativeTime,
  optimizePosterUrl,
} from '@/data/formatters'
import type {
  ActivityDetailEntry,
  ActivityViewItem,
  ActivityVisualKind,
  AttentionCategory,
  AttentionItem,
  CirvelHeroStats,
  CirvelStatusData,
  CirvelStatusViewModel,
  NewArrivalItem,
  PendingGroup,
  PendingSource,
  PendingViewItem,
  RecentCleanupActivity,
  ReleaseSmallConfirmItem,
  SubscribeBackfillActivity,
} from '@/types/cirvel'

const WAITING_CATEGORIES: ReadonlySet<AttentionCategory> = new Set([
  'downloader_offline',
  'disk_offline',
  'cloud_rate_limit',
  'torrent_active',
])

const SEVEN_DAYS_SEC = 7 * 86400

function resolvePendingGroup(source: PendingSource, item: AttentionItem): PendingGroup {
  if (source === 'transfer_refresh' || source === 'plexmatch') return 'decision'
  if (WAITING_CATEGORIES.has(item.category)) return 'waiting'
  return 'decision'
}

function stripPlexmatchTitleSuffix(title: string): string {
  const trimmed = title.trim()
  const lower = trimmed.toLowerCase()
  for (const suffix of ['（.plexmatch）', '(.plexmatch)']) {
    if (lower.endsWith(suffix)) {
      const stripped = trimmed.slice(0, trimmed.length - suffix.length).trim()
      if (stripped) return stripped
    }
  }
  return title
}

/** 剥离入库动态标题末尾常见的 `(2014)` 年份，统一由 year 字段展示。 */
function splitTrailingYear(rawTitle: string, existingYear: number | null): { title: string; year?: number } {
  const trimmed = rawTitle.trim()
  if (existingYear) return { title: trimmed, year: existingYear }
  if (trimmed.length > 7 && trimmed.endsWith(')')) {
    const openIdx = trimmed.lastIndexOf('(')
    if (openIdx > 0) {
      const candidate = trimmed.slice(openIdx + 1, -1).trim()
      if (/^(19|20)\d{2}$/.test(candidate)) {
        const cleanTitle = trimmed.slice(0, openIdx).trim()
        if (cleanTitle) return { title: cleanTitle, year: Number(candidate) }
      }
    }
  }
  return { title: trimmed }
}

/** 从入库动态摘要里提炼简洁的一行规格，例如「4K · 杜比视界 · HEVC」或「第 1 至 3 集 · 1080p」。 */
function extractArrivalSpec(summary: string, mediaType: 'movie' | 'tv' | null): string {
  const trimmed = summary.trim()
  if (!trimmed) return mediaType === 'tv' ? '已入库剧集' : '已入库'

  const openIdx = trimmed.lastIndexOf('（')
  const closeIdx = trimmed.lastIndexOf('）')
  const hasParen = openIdx > 0 && closeIdx > openIdx
  const mainPart = hasParen ? trimmed.slice(0, openIdx).trim() : trimmed
  const qualityPart = hasParen ? trimmed.slice(openIdx + 1, closeIdx).trim() : ''

  if (mediaType === 'tv' || mainPart.includes('集')) {
    const epText = mainPart.replace(/^新增/, '').trim()
    if (epText && qualityPart) {
      const shortQuality = qualityPart.split('·')[0]?.trim() || qualityPart
      return `${epText} · ${shortQuality}`
    }
    return epText || qualityPart || trimmed
  }

  if (qualityPart) return qualityPart
  return mainPart.replace(/^新增/, '').trim() || trimmed
}

function reasonAlreadyContainsSize(reason: string, sizeLabel: string): boolean {
  if (!sizeLabel) return false
  if (reason.includes(sizeLabel)) return true
  const match = /^(\d+(?:\.\d+)?)\s*([KMGTP]?B)$/i.exec(sizeLabel)
  if (!match) return false
  const num = Number(match[1])
  const unit = match[2]
  if (!Number.isFinite(num)) return false
  const fixed2 = `${num.toFixed(2)} ${unit}`
  const fixed1 = `${num.toFixed(1)} ${unit}`
  return reason.includes(fixed2) || reason.includes(fixed1)
}

function buildPendingMeta(
  item: AttentionItem,
  small?: ReleaseSmallConfirmItem,
): { meta?: string; metaIsPath: boolean } {
  const reason = item.reason || ''
  if (small) {
    const localLabel = formatBytes(small.local_size)
    const cloudLabel = formatBytes(small.cloud_size)
    const bothInReason = reasonAlreadyContainsSize(reason, localLabel) && reasonAlreadyContainsSize(reason, cloudLabel)
    if (bothInReason) {
      return { meta: undefined, metaIsPath: false }
    }
    return {
      meta: `本地 ${localLabel} · 网盘 ${cloudLabel}`,
      metaIsPath: false,
    }
  }
  const parts: string[] = []
  let metaIsPath = false
  if (item.location && !reason.includes(item.location)) {
    parts.push(item.location)
    metaIsPath = item.location.startsWith('/')
  }
  if (item.size !== null && item.size !== undefined && item.size > 0) {
    const sizeLabel = formatBytes(item.size)
    if (sizeLabel && !reasonAlreadyContainsSize(reason, sizeLabel)) {
      parts.push(sizeLabel)
    }
  }
  return {
    meta: parts.length > 0 ? parts.join(' · ') : undefined,
    metaIsPath,
  }
}

function mapAttentionItem(
  item: AttentionItem,
  source: PendingSource,
  smallMap: Map<string, ReleaseSmallConfirmItem>,
  nowMs: number,
): PendingViewItem {
  let effectiveSource: PendingSource = source
  let releaseGroupId: string | undefined
  let small: ReleaseSmallConfirmItem | undefined

  if (item.item_id.startsWith('release_small:')) {
    effectiveSource = 'release_local'
    releaseGroupId = item.item_id.slice('release_small:'.length)
    small = smallMap.get(releaseGroupId)
  } else if (item.item_id.startsWith('release_')) {
    effectiveSource = 'release_local'
  }

  const { meta, metaIsPath } = buildPendingMeta(item, small)

  return {
    id: item.item_id,
    source: effectiveSource,
    category: item.category,
    group: resolvePendingGroup(effectiveSource, item),
    title: stripPlexmatchTitleSuffix(item.title),
    subtitle: small?.year ? String(small.year) : undefined,
    reason: item.reason,
    meta,
    metaIsPath,
    timeLabel: formatRelativeTime(item.created_at, nowMs),
    retryable: item.retryable,
    createdAt: item.created_at,
    releaseGroupId,
    localSizeLabel: small ? formatBytes(small.local_size) : undefined,
    cloudSizeLabel: small ? formatBytes(small.cloud_size) : undefined,
  }
}

function resolveActivityVisualKind(act: RecentCleanupActivity): ActivityVisualKind {
  if (act.kind === 'release_local') return 'release'
  if (act.poster) return 'poster'
  if (act.item_count > 1) return 'batch'
  return 'missing'
}

function mapCleanupActivity(act: RecentCleanupActivity, nowMs: number): ActivityViewItem {
  const removed: ActivityDetailEntry[] = []

  for (const file of act.deleted_files) {
    const sizeBytes = file.size ?? (file.freed_size > 0 ? file.freed_size : null)
    const sizeLabel = sizeBytes ? formatBytes(sizeBytes) : undefined
    const meta =
      file.storage && file.storage !== 'local' ? [file.storage, sizeLabel].filter(Boolean).join(' · ') : sizeLabel
    removed.push({
      kind: file.storage && file.storage !== 'local' ? 'cloud' : 'file',
      label: file.path || file.name,
      meta,
    })
  }

  for (const torrent of act.removed_torrents) {
    removed.push({
      kind: 'torrent',
      label: torrent.name || torrent.hash,
      meta: torrent.downloader || undefined,
    })
  }

  if (act.deleted_history_count > 0) {
    removed.push({
      kind: 'history',
      label: `${act.deleted_history_count} 条整理记录`,
    })
  }

  if (act.removed_dirs.length > 0) {
    removed.push({
      kind: 'dir',
      label:
        act.removed_dirs.length === 1
          ? `已移走空文件夹 ${act.removed_dirs[0]}`
          : `已移走 ${act.removed_dirs.length} 个空文件夹`,
    })
  }

  const kept: ActivityDetailEntry[] = []
  for (const torrent of act.kept_torrents) {
    kept.push({
      kind: 'kept',
      label: torrent.downloader ? `${torrent.name}（${torrent.downloader}）` : torrent.name,
      reason: torrent.reason ?? undefined,
    })
  }
  for (const note of act.kept_notes) {
    if (note.trim()) {
      kept.push({
        kind: 'kept',
        label: note.trim(),
      })
    }
  }

  let detailHeading: string | undefined
  if (act.kind === 'library_new') detailHeading = '入库详情'
  else if (act.kind === 'cloud_delete') detailHeading = '已删除网盘文件'
  else if (act.kind === 'release_local') detailHeading = '已释放本地'

  const { title, year } = splitTrailingYear(act.title, act.year)

  return {
    id: act.activity_id,
    kind: act.kind,
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title,
    year,
    mediaType: act.media_type ?? undefined,
    visualKind: resolveActivityVisualKind(act),
    posterUrl: optimizePosterUrl(act.poster),
    backdropUrl: act.backdrop ?? (act.kind === 'library_new' ? (act.poster ?? undefined) : undefined),
    batchCount: act.item_count > 1 ? act.item_count : undefined,
    freedLabel: act.freed_bytes > 0 ? formatBytes(act.freed_bytes) : undefined,
    summary: act.summary,
    removed,
    kept,
    detailHeading,
  }
}

function mapSubscribeActivity(act: SubscribeBackfillActivity, nowMs: number): ActivityViewItem {
  const removed: ActivityDetailEntry[] = []
  if (act.episodes.length > 0) {
    removed.push({
      kind: 'subscribe',
      label: `本次补进第 ${act.episodes.join('、')} 集`,
      meta: `共 ${act.episodes.length} 集`,
    })
  }

  return {
    id: act.activity_id,
    kind: 'subscribe_backfill',
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title: act.title,
    mediaType: 'tv',
    visualKind: 'missing',
    summary: act.summary,
    removed,
    kept: [],
    detailHeading: '订阅集数补齐',
  }
}

function mapNewArrivals(activities: RecentCleanupActivity[], nowMs: number): NewArrivalItem[] {
  const items: NewArrivalItem[] = []
  for (const act of activities) {
    if (act.kind !== 'library_new') continue
    const { title, year } = splitTrailingYear(act.title, act.year)
    const rawBackdrop = act.backdrop || act.poster
    const stageMedia = formatProxiedMediaUrl(rawBackdrop, 'stage')
    const cardMedia = formatProxiedMediaUrl(rawBackdrop, 'card')
    items.push({
      id: act.activity_id,
      title,
      year,
      mediaType: act.media_type ?? undefined,
      specLabel: extractArrivalSpec(act.summary, act.media_type),
      summary: act.summary,
      timeLabel: formatRelativeTime(act.completed_at, nowMs),
      completedAt: act.completed_at,
      stageBackdropUrl: stageMedia.primary,
      stageBackdropFallbackUrl: stageMedia.fallback,
      cardBackdropUrl: cardMedia.primary,
      cardBackdropFallbackUrl: cardMedia.fallback,
      itemCount: act.item_count > 1 ? act.item_count : undefined,
    })
  }
  items.sort((a, b) => b.completedAt - a.completedAt)
  return items
}

/** 优先使用后端下发的 status.stats；若后端尚未补充 stats 字段，仅按现有动态真实累加，不编造数字。 */
function resolveHeroStats(status: CirvelStatusData, nowMs: number): CirvelHeroStats {
  if (status.stats) {
    return {
      weekAddedTitles: Math.max(0, status.stats.week_added_titles),
      weekFreedBytes: Math.max(0, status.stats.week_freed_bytes),
      weekCleanedCount: Math.max(0, status.stats.week_cleaned_count),
      totalFreedBytes: Math.max(0, status.stats.total_freed_bytes),
      totalCleanedCount: Math.max(0, status.stats.total_cleaned_count),
      since: status.stats.since ?? null,
    }
  }

  const cutoff = nowMs / 1000 - SEVEN_DAYS_SEC
  let weekAddedTitles = 0
  let weekFreedBytes = 0
  let weekCleanedCount = 0
  let totalFreedBytes = 0
  let totalCleanedCount = 0
  let earliest: number | null = null

  for (const act of status.linked_cleanup.recent_activities) {
    if (earliest === null || act.completed_at < earliest) earliest = act.completed_at
    const isRecent = act.completed_at >= cutoff
    if (act.kind === 'library_new') {
      if (isRecent) weekAddedTitles += Math.max(1, act.item_count)
    } else {
      totalCleanedCount += 1
      totalFreedBytes += Math.max(0, act.freed_bytes)
      if (isRecent) {
        weekCleanedCount += 1
        weekFreedBytes += Math.max(0, act.freed_bytes)
      }
    }
  }

  return {
    weekAddedTitles,
    weekFreedBytes,
    weekCleanedCount,
    totalFreedBytes,
    totalCleanedCount,
    since: earliest,
  }
}

/** 将后端 GET /status 返回的 CirvelStatusData 映射为前端统一展示快照。 */
export function mapCirvelStatusToViewModel(status: CirvelStatusData, nowMs = Date.now()): CirvelStatusViewModel {
  const smallMap = new Map<string, ReleaseSmallConfirmItem>()
  for (const small of status.release_local.small_confirm_items) {
    smallMap.set(small.group_id, small)
  }

  const seenIds = new Set<string>()
  const mergedPending: PendingViewItem[] = []
  const sources: Array<[PendingSource, AttentionItem[]]> = [
    ['linked_cleanup', status.linked_cleanup.attention_items],
    ['transfer_refresh', status.transfer_refresh.attention_items],
    ['plexmatch', status.plexmatch.attention_items],
  ]

  for (const [source, list] of sources) {
    for (const item of list) {
      if (seenIds.has(item.item_id)) continue
      seenIds.add(item.item_id)
      mergedPending.push(mapAttentionItem(item, source, smallMap, nowMs))
    }
  }
  mergedPending.sort((a, b) => b.createdAt - a.createdAt)

  const mergedActivities: ActivityViewItem[] = [
    ...status.linked_cleanup.recent_activities.map(act => mapCleanupActivity(act, nowMs)),
    ...status.subscribe_backfill.recent_activities.map(act => mapSubscribeActivity(act, nowMs)),
  ]
  mergedActivities.sort((a, b) => b.completedAt - a.completedAt)

  const serverName = status.connection.last_server_name || status.servers[0]?.name || undefined
  const lastMessageRelative =
    status.connection.last_message_at !== null
      ? formatRelativeTime(status.connection.last_message_at, nowMs)
      : undefined

  return {
    enabled: status.enabled,
    hostCompatWarning:
      !status.host_compat.history_deleted_supported && status.host_compat.message
        ? status.host_compat.message
        : undefined,
    connection: {
      connected: status.connection.connected,
      lastMessageRelative,
      serverName,
      pluginKey: status.connection.plugin_key,
    },
    stats: resolveHeroStats(status, nowMs),
    newArrivals: mapNewArrivals(status.linked_cleanup.recent_activities, nowMs),
    pendingItems: mergedPending,
    activities: mergedActivities,
  }
}

/** 尚未加载完成或空数据时的安全基线。 */
export function createEmptyStatusViewModel(): CirvelStatusViewModel {
  return {
    enabled: true,
    connection: {
      connected: false,
      pluginKey: '',
    },
    stats: {
      weekAddedTitles: 0,
      weekFreedBytes: 0,
      weekCleanedCount: 0,
      totalFreedBytes: 0,
      totalCleanedCount: 0,
      since: null,
    },
    newArrivals: [],
    pendingItems: [],
    activities: [],
  }
}

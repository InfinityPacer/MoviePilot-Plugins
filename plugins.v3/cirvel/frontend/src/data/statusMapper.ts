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
  PlexServerNotice,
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

/** 统一季号写法：将「剧名 第 1 季」规整为「剧名 · 第 1 季」。 */
function normalizeSeasonSeparator(title: string): string {
  const idx = title.lastIndexOf(' 第 ')
  if (idx <= 0 || !title.endsWith(' 季')) return title
  const left = title.slice(0, idx).trimEnd()
  if (!left || left.endsWith('·')) return title
  return `${left} · ${title.slice(idx + 1)}`
}

/** 剥离标题末尾常见的 `(2014)` 年份，统一由 year 字段展示。 */
function splitTrailingYear(rawTitle: string, existingYear?: number | null): { title: string; year?: number } {
  const trimmed = rawTitle.trim()
  if (existingYear) return { title: normalizeSeasonSeparator(trimmed), year: existingYear }
  if (trimmed.length > 7 && trimmed.endsWith(')')) {
    const openIdx = trimmed.lastIndexOf('(')
    if (openIdx > 0) {
      const candidate = trimmed.slice(openIdx + 1, -1).trim()
      if (/^(19|20)\d{2}$/.test(candidate)) {
        const cleanTitle = trimmed.slice(0, openIdx).trim()
        if (cleanTitle) return { title: normalizeSeasonSeparator(cleanTitle), year: Number(candidate) }
      }
    }
  }
  return { title: normalizeSeasonSeparator(trimmed) }
}

/** 将后端摘要或说明里的两位尾零容量（如 4.20 GB）对齐为一位小数展示。 */
function normalizeInlineBytePrecision(text: string): string {
  return text.replace(/\b(\d{1,6})\.(\d)0 (KB|MB|GB)\b/g, '$1.$2 $3').replace(/\b(\d{1,6})\.00 (KB|MB|GB)\b/g, '$1 $2')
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
  const stripped = stripPlexmatchTitleSuffix(item.title)
  const { title, year } = splitTrailingYear(stripped, item.year ?? small?.year ?? null)

  return {
    id: item.item_id,
    source: effectiveSource,
    category: item.category,
    group: resolvePendingGroup(effectiveSource, item),
    title,
    subtitle: year ? String(year) : undefined,
    reason: ensureSentencePeriod(normalizeInlineBytePrecision(item.reason)),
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
  if (act.kind === 'server_alert') return 'alert'
  if (act.poster) return 'poster'
  if (act.item_count > 1) return 'batch'
  if (act.kind === 'release_local') return 'release'
  return 'missing'
}

/** 判断保留说明是否仅仅复述了动态摘要（如释放本地默认的「保持原样」提示），避免展开区重复堆砌。 */
function isRedundantKeptNote(note: string, summary: string, act: RecentCleanupActivity): boolean {
  if (act.kept_torrents.length > 0) return false
  if (summary.includes(note)) return true
  if (act.kind === 'release_local' && note.includes('保持原样') && summary.includes('播放记录')) {
    return true
  }
  return false
}

function mapCleanupActivity(act: RecentCleanupActivity, nowMs: number, useGlobalImageCache: boolean): ActivityViewItem {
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

  const summary = normalizeInlineBytePrecision(act.summary)
  const kept: ActivityDetailEntry[] = []
  for (const torrent of act.kept_torrents) {
    kept.push({
      kind: 'kept',
      label: torrent.downloader ? `${torrent.name}（${torrent.downloader}）` : torrent.name,
      reason: torrent.reason ?? undefined,
    })
  }
  for (const note of act.kept_notes) {
    const cleanNote = note.trim()
    if (cleanNote && !isRedundantKeptNote(cleanNote, summary, act)) {
      kept.push({
        kind: 'kept',
        label: cleanNote,
      })
    }
  }

  let detailHeading: string | undefined
  if (act.kind === 'library_new') detailHeading = '入库详情'
  else if (act.kind === 'cloud_delete') detailHeading = '已删除网盘文件'
  else if (act.kind === 'release_local') detailHeading = '已释放本地'
  else if (act.kind === 'server_alert') detailHeading = '故障说明'

  const { title, year } = splitTrailingYear(act.title, act.year)
  const showBatchCount = act.item_count > 1 && (act.kind === 'library_new' || act.media_type === 'tv' || !act.poster)
  const posterMedia = formatProxiedMediaUrl(act.poster, 'poster', useGlobalImageCache)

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
    posterUrl: posterMedia.primary,
    posterFallbackUrl: posterMedia.fallback,
    backdropUrl: act.backdrop ?? undefined,
    batchCount: showBatchCount ? act.item_count : undefined,
    freedLabel: act.freed_bytes > 0 ? formatBytes(act.freed_bytes) : undefined,
    summary,
    removed,
    kept,
    detailHeading,
  }
}

function mapSubscribeActivity(
  act: SubscribeBackfillActivity,
  nowMs: number,
  useGlobalImageCache: boolean,
): ActivityViewItem {
  const removed: ActivityDetailEntry[] = []
  if (act.episodes.length > 0) {
    removed.push({
      kind: 'subscribe',
      label: `本次补进第 ${act.episodes.join('、')} 集`,
      meta: `共 ${act.episodes.length} 集`,
    })
  }

  const { title, year } = splitTrailingYear(act.title, act.year ?? null)
  const posterMedia = formatProxiedMediaUrl(act.poster, 'poster', useGlobalImageCache)

  return {
    id: act.activity_id,
    kind: 'subscribe_backfill',
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title,
    year,
    mediaType: 'tv',
    visualKind: posterMedia.primary ? 'poster' : 'missing',
    posterUrl: posterMedia.primary,
    posterFallbackUrl: posterMedia.fallback,
    summary: act.summary,
    removed,
    kept: [],
    detailHeading: '订阅集数补齐',
  }
}

function mapNewArrivals(
  activities: RecentCleanupActivity[],
  nowMs: number,
  useGlobalImageCache: boolean,
): NewArrivalItem[] {
  const items: NewArrivalItem[] = []
  for (const act of activities) {
    if (act.kind !== 'library_new') continue
    const { title, year } = splitTrailingYear(act.title, act.year)
    const rawBackdrop = act.backdrop ?? undefined
    const stageMedia = formatProxiedMediaUrl(rawBackdrop, 'stage', useGlobalImageCache)
    const cardMedia = formatProxiedMediaUrl(rawBackdrop, 'card', useGlobalImageCache)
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

/** 直接消费后端按天累加的真实 status.stats，不再由前端从有限列表自行求和。 */
function resolveHeroStats(status: CirvelStatusData): CirvelHeroStats {
  const raw = status.stats
  if (!raw) {
    return {
      weekAddedTitles: 0,
      weekFreedBytes: 0,
      weekCleanedCount: 0,
      totalFreedBytes: 0,
      totalCleanedCount: 0,
      since: null,
    }
  }
  return {
    weekAddedTitles: Math.max(0, raw.week_added_titles),
    weekFreedBytes: Math.max(0, raw.week_freed_bytes),
    weekCleanedCount: Math.max(0, raw.week_cleaned_count),
    totalFreedBytes: Math.max(0, raw.total_freed_bytes),
    totalCleanedCount: Math.max(0, raw.total_cleaned_count),
    since: raw.since && raw.since > 0 ? raw.since : null,
  }
}

/** 将后端返回的 Plex 服务器配置与连接诊断转为面向用户的清晰提醒。 */
function buildServerNotices(status: CirvelStatusData): PlexServerNotice[] {
  if (!status.servers || status.servers.length === 0) {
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
  for (const srv of status.servers) {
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

/** 将后端 GET /status 返回的 CirvelStatusData 映射为前端统一展示快照。 */
export function mapCirvelStatusToViewModel(
  status: CirvelStatusData,
  nowMs = Date.now(),
  useGlobalImageCache = false,
): CirvelStatusViewModel {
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
    ...status.linked_cleanup.recent_activities.map(act => mapCleanupActivity(act, nowMs, useGlobalImageCache)),
    ...status.subscribe_backfill.recent_activities.map(act => mapSubscribeActivity(act, nowMs, useGlobalImageCache)),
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
        ? ensureSentencePeriod(status.host_compat.message)
        : undefined,
    serverNotices: buildServerNotices(status),
    connection: {
      connected: status.connection.connected,
      lastMessageRelative,
      serverName,
      pluginKey: status.connection.plugin_key,
    },
    stats: resolveHeroStats(status),
    keptLocalCount: Math.max(0, status.release_local.kept_local_count ?? 0),
    newArrivals: mapNewArrivals(status.linked_cleanup.recent_activities, nowMs, useGlobalImageCache),
    pendingItems: mergedPending,
    activities: mergedActivities,
  }
}

/** 尚未加载完成或空数据时的安全基线。 */
export function createEmptyStatusViewModel(): CirvelStatusViewModel {
  return {
    enabled: true,
    serverNotices: [],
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
    keptLocalCount: 0,
    newArrivals: [],
    pendingItems: [],
    activities: [],
  }
}

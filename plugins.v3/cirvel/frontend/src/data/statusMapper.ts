import {
  ensureSentencePeriod,
  formatBytes,
  formatClockTime,
  formatDayGroup,
  formatProxiedMediaUrl,
  formatRelativeTime,
} from '@/data/formatters'
import { isReleasePhase2Item } from '@/data/pendingMeta'
import type {
  ActivityDetailEntry,
  ActivityViewItem,
  ActivityVisualKind,
  AttentionCategory,
  AttentionItem,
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

const WAITING_CATS: ReadonlySet<AttentionCategory> = new Set([
  'downloader_offline',
  'disk_offline',
  'cloud_rate_limit',
  'torrent_active',
])
const RELEASE_PHASE2_DECISION_CATS: ReadonlySet<AttentionCategory> = new Set([
  'protected_tag',
  'admin_required',
  'unsafe',
])
const DETAIL_HEADINGS: Record<string, string | undefined> = {
  library_new: '入库详情',
  cloud_delete: '已删除网盘文件',
  release_local: '已释放本地',
  server_alert: '故障说明',
}
const ADMIN_FALLBACK = 'MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请更换管理员令牌后再试。'

const isAdminSignal = (text: string) =>
  text.toLowerCase().includes('admin_required') || text.includes('401') || text.includes('管理员令牌')

function resolveCategory(item: AttentionItem): AttentionCategory {
  if (
    item.category === 'release_unconfirmed' ||
    item.item_id.includes('release_unconfirmed') ||
    item.item_id.includes('confirm_pending') ||
    item.title.includes('待确认释放清单')
  ) {
    return 'release_unconfirmed'
  }
  if (item.category === 'admin_required' || item.item_id.includes('admin_required') || isAdminSignal(item.reason)) {
    return 'admin_required'
  }
  return item.category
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

function mapAttentionItem(
  item: AttentionItem,
  source: PendingSource,
  smallMap: Map<string, ReleaseSmallConfirmItem>,
  nowMs: number,
): PendingViewItem {
  let effSource: PendingSource = source
  let releaseGroupId: string | undefined
  let small: ReleaseSmallConfirmItem | undefined
  const releasePhase2 = isReleasePhase2Item(item)
  if (releasePhase2) {
    effSource = 'release_local'
  } else if (item.item_id.startsWith('release_small:')) {
    effSource = 'release_local'
    releaseGroupId = item.item_id.slice('release_small:'.length)
    small = smallMap.get(releaseGroupId)
  } else if (item.item_id.startsWith('release_')) effSource = 'release_local'
  else if (item.item_id.startsWith('refresh_')) effSource = 'transfer_refresh'
  else if (item.item_id.startsWith('plexmatch')) effSource = 'plexmatch'

  const category = resolveCategory(item)
  const group: PendingGroup = releasePhase2
    ? RELEASE_PHASE2_DECISION_CATS.has(category)
      ? 'decision'
      : 'waiting'
    : effSource === 'transfer_refresh' || effSource === 'plexmatch' || !WAITING_CATS.has(category)
      ? 'decision'
      : 'waiting'
  let meta: string | undefined
  let metaIsPath = false
  if (small) {
    const l = formatBytes(small.local_size)
    const c = formatBytes(small.cloud_size)
    if (!hasSizeInText(item.reason, l) || !hasSizeInText(item.reason, c)) meta = `本地 ${l} · 网盘 ${c}`
  } else {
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
  }

  const { title, year } = normalizeTitle(item.title, item.year ?? small?.year)
  const rawReason =
    category === 'admin_required' && item.reason.trim().toLowerCase() === 'admin_required'
      ? ADMIN_FALLBACK
      : item.reason

  return {
    id: item.item_id,
    source: effSource,
    category,
    group,
    title,
    subtitle: year ? String(year) : undefined,
    reason: ensureSentencePeriod(normalizeBytePrecision(rawReason)),
    meta,
    metaIsPath,
    timeLabel: item.created_at > 0 ? formatRelativeTime(item.created_at, nowMs) : '',
    retryable: item.retryable,
    preventIgnore: releasePhase2 || undefined,
    createdAt: item.created_at,
    releaseGroupId,
    localSizeLabel: small ? formatBytes(small.local_size) : undefined,
    cloudSizeLabel: small ? formatBytes(small.cloud_size) : undefined,
  }
}

function mapCleanupActivity(act: RecentCleanupActivity, nowMs: number, useCache: boolean): ActivityViewItem {
  const removed: ActivityDetailEntry[] = [
    ...act.deleted_files.map(file => {
      const sz = formatBytes(file.size ?? (file.freed_size > 0 ? file.freed_size : null)) || undefined
      const isCloud = Boolean(file.storage && file.storage !== 'local')
      return {
        kind: (isCloud ? 'cloud' : 'file') as ActivityDetailEntry['kind'],
        label: file.path || file.name,
        meta: isCloud ? [file.storage, sz].filter(Boolean).join(' · ') : sz,
      }
    }),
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
  const kept: ActivityDetailEntry[] = [
    ...act.kept_torrents.map(t => ({
      kind: 'kept' as const,
      label: t.downloader ? `${t.name}（${t.downloader}）` : t.name,
      reason: t.reason ?? undefined,
    })),
    ...act.kept_notes
      .map(n => n.trim())
      .filter(
        n =>
          n &&
          (act.kept_torrents.length > 0 ||
            (!summary.includes(n) &&
              !(act.kind === 'release_local' && n.includes('保持原样') && summary.includes('播放记录')))),
      )
      .map(label => ({ kind: 'kept' as const, label })),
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
    freedLabel: act.freed_bytes > 0 ? formatBytes(act.freed_bytes) : undefined,
    summary,
    removed,
    kept,
    detailHeading: DETAIL_HEADINGS[act.kind],
  }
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
    summary: act.summary,
    removed: act.episodes.length
      ? [{ kind: 'subscribe', label: `本次补进第 ${act.episodes.join('、')} 集`, meta: `共 ${act.episodes.length} 集` }]
      : [],
    kept: [],
    detailHeading: '订阅集数补齐',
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
      notices.push(
        isAdminSignal(srv.error)
          ? {
              id: `plex-admin:${srv.name}`,
              tone: 'error',
              title: `「${srv.name}」不是管理员令牌`,
              message: 'MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请在系统设置更换管理员令牌后再试。',
              canRetry: true,
            }
          : {
              id: `plex-err:${srv.name}`,
              tone: 'error',
              title: `无法连接「${srv.name}」`,
              message: `${ensureSentencePeriod(srv.error)}请在 MoviePilot 系统设置检查 Plex 地址与令牌。`,
              canRetry: true,
            },
      )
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
  const smallMap = new Map<string, ReleaseSmallConfirmItem>()
  for (const s of [...(status.small_confirm_items ?? []), ...(status.release_local?.small_confirm_items ?? [])])
    smallMap.set(s.group_id, s)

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
      pendingItems.push(mapAttentionItem(item, src, smallMap, nowMs))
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

  const newArrivals: NewArrivalItem[] = cleanupRaw
    .filter(a => a.kind === 'library_new')
    .map(a => {
      const { title, year } = normalizeTitle(a.title, a.year)
      const stageMedia = formatProxiedMediaUrl(a.backdrop, 'stage', useCache)
      const cardMedia = formatProxiedMediaUrl(a.backdrop, 'card', useCache)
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
        itemCount: a.item_count > 1 ? a.item_count : undefined,
      }
    })
    .sort((a, b) => b.completedAt - a.completedAt)

  return {
    enabled: status.enabled,
    hostCompatWarning:
      status.host_compat && !status.host_compat.history_deleted_supported && status.host_compat.message
        ? ensureSentencePeriod(status.host_compat.message)
        : undefined,
    serverNotices: buildServerNotices(status),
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
      totalFreedBytes: Math.max(0, status.stats?.total_freed_bytes ?? 0),
    },
    keptLocalCount: Math.max(0, status.kept_local_count ?? rl?.kept_local_count ?? 0),
    releaseLocal: {
      enabled: Boolean(rl?.enabled),
      confirmed: Boolean(rl?.confirmed),
      confirmedMinDays: rl?.confirmed_min_days ?? null,
      minSeedingDays: rl?.min_seeding_days ?? 7,
    },
    newArrivals,
    pendingItems,
    activities: [
      ...cleanupRaw.map(a => mapCleanupActivity(a, nowMs, useCache)),
      ...subRaw.map(a => mapSubscribeActivity(a, nowMs, useCache)),
    ].sort((a, b) => b.completedAt - a.completedAt),
  }
}

export const createEmptyStatusViewModel = (): CirvelStatusViewModel => ({
  enabled: true,
  serverNotices: [],
  connection: { connected: false, pluginKey: '' },
  stats: { weekAddedTitles: 0, weekFreedBytes: 0, totalFreedBytes: 0 },
  keptLocalCount: 0,
  releaseLocal: { enabled: false, confirmed: false, confirmedMinDays: null, minSeedingDays: 7 },
  newArrivals: [],
  pendingItems: [],
  activities: [],
})

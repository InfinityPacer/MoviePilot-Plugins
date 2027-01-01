import { formatBytes, formatLastMessageText } from '@/data/formatters'
import { buildOverviewSummary, type OverviewTone } from '@/data/overviewModel'
import type { CirvelStatusViewModel, CollagePosterSource, NewArrivalItem, PendingViewItem } from '@/types/cirvel'

export interface DashboardStatusBadge {
  label: string
  tone: OverviewTone
}

export interface DashboardNoticeBanner {
  tone: 'warning' | 'error'
  text: string
}

export interface DashboardArrivalSlide {
  id: string
  title: string
  meta: string
  overview: string
  backdropUrl?: string
  backdropFallbackUrl?: string
  collagePosters?: CollagePosterSource[]
}

export function resolveDashboardBadge(
  snapshot: CirvelStatusViewModel,
  activeDecisionCount: number,
  isError: boolean,
): DashboardStatusBadge {
  if (isError) return { label: '读取失败', tone: 'error' }
  if (!snapshot.enabled) return { label: '已停用', tone: 'warning' }
  if (!snapshot.connection.connected) return { label: '待连接', tone: 'neutral' }
  if (activeDecisionCount > 0) return { label: `${activeDecisionCount} 项待处理`, tone: 'warning' }
  if (snapshot.servers.some(s => s.hasError)) return { label: '服务异常', tone: 'error' }
  return { label: '已连接', tone: 'success' }
}

export function resolveDashboardNotice(
  snapshot: CirvelStatusViewModel,
  decisionItems: PendingViewItem[],
  activeDecisionCount: number,
): DashboardNoticeBanner | null {
  if (!snapshot.enabled || !snapshot.connection.connected) return null
  if (decisionItems.length > 0) {
    const first = decisionItems[0]
    const text = decisionItems.length > 1 ? `${activeDecisionCount} 件事等你决定 · ${first.title}` : first.title
    return { tone: 'warning', text }
  }
  if (snapshot.serverNotices.length > 0) {
    const first = snapshot.serverNotices[0]
    return { tone: first.tone === 'error' ? 'error' : 'warning', text: first.title }
  }
  return null
}

export function buildStandbyNote(vm: CirvelStatusViewModel): string {
  const parts: string[] = []
  if (vm.capabilities.transferRefreshEnabled || vm.capabilities.subscribeBackfillEnabled) {
    parts.push('整理完成后自动局部刷新媒体库并补齐订阅进度')
  }
  if (
    vm.capabilities.linkedCleanupEnabled ||
    vm.capabilities.cloudDeleteEnabled ||
    vm.capabilities.cloudStrmRemoveEnabled
  ) {
    parts.push('删片时按已配置的规则联动清理对应文件')
  }
  if (vm.releaseLocal.enabled) {
    parts.push(
      vm.releaseLocal.confirmed ? '做种期满且网盘 STRM 可用时自动释放本地副本' : '确认释放清单后自动腾出本地空间',
    )
  }
  if (parts.length === 0) {
    const hasNotify =
      vm.capabilities.ingestNotifyEnabled ||
      vm.capabilities.playNotifyEnabled ||
      vm.capabilities.deleteNotifyEnabled ||
      vm.capabilities.alertNotifyEnabled
    if (hasNotify) return '收到 Cirvel 推送事件后自动通过 MoviePilot 通知渠道发送提醒。'
    return '可在插件设置中按需开启入库刷新、联动清理或释放本地。'
  }
  return `${parts.join('，')}。`
}

export function resolveDashboardServerLabel(snapshot: CirvelStatusViewModel): string {
  const { connection, servers, enabled } = snapshot
  if (!enabled) return '插件已停用'
  if (!connection.connected) return '尚未连接 Cirvel'
  const primaryName = (connection.serverName || servers[0]?.name || '').trim()
  if (servers.length > 1 && primaryName) {
    return `${primaryName} 等 ${servers.length} 台`
  }
  if (primaryName) return primaryName
  return 'Cirvel 已就绪'
}

export function formatDisconnectedServerHint(snapshot: CirvelStatusViewModel): string {
  if (snapshot.servers.length === 0) return '等待 Cirvel 首次连接'
  const name = snapshot.servers[0].name.trim()
  if (!name) return '等待 Cirvel 首次连接'
  return snapshot.servers.length > 1 ? `已检测到 ${name} 等 ${snapshot.servers.length} 台` : `已检测到 ${name}`
}

function formatArrivalMeta(item: NewArrivalItem): string {
  const typeLabel = item.mediaType === 'tv' ? '剧集' : item.mediaType === 'movie' ? '电影' : ''
  const cleanedSpec = (item.specLabel || '').replace(/^已入库(?:剧集)?(?:\s*[·・]\s*)?/, '').trim()
  return [item.year ? String(item.year) : '', typeLabel, cleanedSpec].filter(Boolean).join(' · ')
}

function formatArrivalOverview(
  item: NewArrivalItem,
  totalFreed: string,
  primaryNotice: DashboardNoticeBanner | null,
): string {
  if (primaryNotice) return `${primaryNotice.text}。`
  const timeText = /[0-9A-Za-z]$/.test(item.timeLabel) ? `${item.timeLabel} 入库` : `${item.timeLabel}入库`
  const countPrefix = item.itemCount && item.itemCount > 1 ? `本次共入库 ${item.itemCount} 部` : `${timeText} Plex`
  return totalFreed ? `${countPrefix} · 累计已腾出 ${totalFreed} 本地空间` : countPrefix
}

export function buildArrivalSlides(
  snapshot: CirvelStatusViewModel,
  primaryNotice: DashboardNoticeBanner | null,
  limit = 5,
): DashboardArrivalSlide[] {
  const totalFreed = snapshot.stats.totalFreedBytes > 0 ? formatBytes(snapshot.stats.totalFreedBytes) : ''
  return snapshot.newArrivals.slice(0, limit).map(item => ({
    id: item.id,
    title: item.title,
    meta: formatArrivalMeta(item),
    overview: formatArrivalOverview(item, totalFreed, primaryNotice),
    backdropUrl: item.stageBackdropUrl || item.cardBackdropUrl,
    backdropFallbackUrl: item.stageBackdropFallbackUrl || item.cardBackdropFallbackUrl,
    collagePosters: item.collagePosters,
  }))
}

export function buildDashboardViewModel(
  snapshot: CirvelStatusViewModel,
  decisionItems: PendingViewItem[],
  activeDecisionCount: number,
  isError: boolean,
) {
  const overview = buildOverviewSummary(snapshot)
  const serverLabel = resolveDashboardServerLabel(snapshot)
  const badge = resolveDashboardBadge(snapshot, activeDecisionCount, isError)
  const primaryNotice = resolveDashboardNotice(snapshot, decisionItems, activeDecisionCount)
  const lastContactText = formatLastMessageText(snapshot.connection.lastMessageRelative)
  const slides = buildArrivalSlides(snapshot, primaryNotice, 5)
  const standbyNote = buildStandbyNote(snapshot)
  const disconnectedHint = formatDisconnectedServerHint(snapshot)
  return {
    overview,
    serverLabel,
    badge,
    primaryNotice,
    lastContactText,
    slides,
    standbyNote,
    disconnectedHint,
  }
}

import { formatBytes } from '@/data/formatters'
import type { CirvelStatusViewModel } from '@/types/cirvel'

export type OverviewTone = 'success' | 'warning' | 'error' | 'neutral'

export interface OverviewMetricCell {
  id: 'freed' | 'cleaned' | 'kept'
  label: string
  value: string
}

export interface OverviewCapabilityRow {
  id: 'ingest' | 'cleanup' | 'release' | 'notify'
  label: string
  statusText: string
  tone: OverviewTone
  clickable?: boolean
}

export interface OverviewSummaryModel {
  serverLabel: string
  serverTone: OverviewTone
  showMetrics: boolean
  metrics: OverviewMetricCell[]
  capabilities: OverviewCapabilityRow[]
}

function resolveServerRow(snapshot: CirvelStatusViewModel): { label: string; tone: OverviewTone } {
  const { connection, servers, enabled } = snapshot
  if (!enabled) return { label: '插件已停用', tone: 'warning' }
  if (!connection.connected) return { label: '尚未连接 Cirvel', tone: 'neutral' }

  const hasError = servers.some(s => s.hasError)
  const totalLibs = servers.reduce((sum, s) => sum + s.libraryCount, 0)
  const primaryName = (connection.serverName || servers[0]?.name || '').trim()
  const isGenericPlex = primaryName.toLowerCase() === 'plex'
  const libSuffix = totalLibs > 0 ? ` · ${totalLibs} 个媒体库` : ''

  if (servers.length > 1 && primaryName) {
    return {
      label: `${primaryName} 等 ${servers.length} 台${libSuffix}`,
      tone: hasError ? 'error' : 'success',
    }
  }
  if (primaryName) {
    return {
      label: isGenericPlex && totalLibs <= 0 ? '已接入 Plex' : `${primaryName}${libSuffix}`,
      tone: hasError ? 'error' : 'success',
    }
  }
  return { label: `Cirvel 已就绪${libSuffix}`, tone: hasError ? 'error' : 'success' }
}

function resolveIngestRow(snapshot: CirvelStatusViewModel): OverviewCapabilityRow {
  const {
    transferRefreshEnabled,
    transferPendingCount,
    subscribeBackfillEnabled,
    deleteCancelSubscribeEnabled,
    plexmatchEnabled,
  } = snapshot.capabilities
  const enabledNames: string[] = []
  if (transferRefreshEnabled) enabledNames.push('刷新')
  if (subscribeBackfillEnabled) enabledNames.push('订阅进度同步')
  if (deleteCancelSubscribeEnabled) enabledNames.push('删片退订')
  if (plexmatchEnabled) enabledNames.push('.plexmatch')

  let statusText = '未开启'
  if (enabledNames.length >= 3) statusText = `已开 ${enabledNames.length} 项`
  else if (enabledNames.length === 2) statusText = `${enabledNames[0]}与${enabledNames[1]}已开启`
  else if (enabledNames.length === 1) statusText = `仅${enabledNames[0]}已开启`

  if (transferPendingCount > 0 && enabledNames.length > 0) {
    statusText = `${statusText} · 待刷 ${transferPendingCount}`
  }

  return {
    id: 'ingest',
    label: '入库同步',
    statusText,
    tone: enabledNames.length > 0 ? 'success' : 'neutral',
  }
}

function resolveCleanupRow(snapshot: CirvelStatusViewModel): OverviewCapabilityRow {
  const { linkedCleanupEnabled, cloudDeleteEnabled, cloudStrmRemoveEnabled } = snapshot.capabilities
  const hasCloud = cloudDeleteEnabled || cloudStrmRemoveEnabled
  const bothCloud = cloudDeleteEnabled && cloudStrmRemoveEnabled

  let statusText = '未开启'
  if (linkedCleanupEnabled && bothCloud) statusText = '本地与网盘双向已开启'
  else if (linkedCleanupEnabled && hasCloud) statusText = '本地与网盘已开启'
  else if (linkedCleanupEnabled) statusText = '仅清理记录与本地'
  else if (bothCloud) statusText = '仅网盘双向已开启'
  else if (cloudDeleteEnabled) statusText = '仅删除网盘文件'
  else if (cloudStrmRemoveEnabled) statusText = '仅同步移除 STRM'

  return {
    id: 'cleanup',
    label: '联动清理',
    statusText,
    tone: linkedCleanupEnabled || hasCloud ? 'success' : 'neutral',
  }
}

function resolveReleaseRow(snapshot: CirvelStatusViewModel): OverviewCapabilityRow {
  const { enabled, confirmed, minSeedingDays } = snapshot.releaseLocal
  if (!enabled) {
    return { id: 'release', label: '释放本地', statusText: '未开启', tone: 'neutral' }
  }
  if (!confirmed) {
    return { id: 'release', label: '释放本地', statusText: '待确认清单', tone: 'warning', clickable: true }
  }
  const daysText = minSeedingDays > 0 ? `自动释放中 · 满 ${minSeedingDays} 天` : '自动释放中 · 不等做种'
  return { id: 'release', label: '释放本地', statusText: daysText, tone: 'success' }
}

function resolveNotifyRow(snapshot: CirvelStatusViewModel): OverviewCapabilityRow {
  const { ingestNotifyEnabled, playNotifyEnabled, deleteNotifyEnabled, alertNotifyEnabled } = snapshot.capabilities
  const types: string[] = []
  if (ingestNotifyEnabled) types.push('入库')
  if (playNotifyEnabled) types.push('播放')
  if (deleteNotifyEnabled) types.push('删除')
  if (alertNotifyEnabled) types.push('故障')
  return {
    id: 'notify',
    label: '消息通知',
    statusText: types.length > 0 ? types.join(' / ') : '未开启',
    tone: types.length > 0 ? 'success' : 'neutral',
  }
}

/** 组装右栏常驻「联动概况」卡片的展示模型（纯用户口吻，无内部术语与冒号分号）。 */
export function buildOverviewSummary(snapshot: CirvelStatusViewModel): OverviewSummaryModel {
  const server = resolveServerRow(snapshot)
  const cleanupEffectActs = snapshot.activities.filter(
    a =>
      a.kind !== 'library_new' &&
      a.kind !== 'subscribe_backfill' &&
      a.kind !== 'server_alert' &&
      (a.removed.length > 0 || Boolean(a.freedLabel)),
  )
  const totalFreedBytes = Math.max(0, snapshot.stats.totalFreedBytes)
  const totalCleanedCount = Math.max(0, snapshot.stats.totalCleanedCount ?? 0, cleanupEffectActs.length)
  const keptCount = Math.max(snapshot.keptLocalCount, snapshot.releaseLocal.keptItems.length)
  const fallbackFreedLabel = cleanupEffectActs.find(a => a.freedLabel)?.freedLabel

  const metrics: OverviewMetricCell[] = [
    {
      id: 'freed',
      label: '累计腾出',
      value: totalFreedBytes > 0 ? formatBytes(totalFreedBytes) || '0 B' : fallbackFreedLabel || '0 B',
    },
    { id: 'cleaned', label: '累计清理', value: `${totalCleanedCount} 次` },
  ]
  if (snapshot.releaseLocal.enabled || keptCount > 0) {
    metrics.push({ id: 'kept', label: '保留本地', value: `${keptCount} 项` })
  }

  const hasCleanupOrReleaseActive =
    snapshot.releaseLocal.enabled ||
    snapshot.capabilities.linkedCleanupEnabled ||
    snapshot.capabilities.cloudDeleteEnabled ||
    snapshot.capabilities.cloudStrmRemoveEnabled
  const showMetrics =
    totalFreedBytes > 0 ||
    totalCleanedCount > 0 ||
    Boolean(fallbackFreedLabel) ||
    keptCount > 0 ||
    hasCleanupOrReleaseActive

  return {
    serverLabel: server.label,
    serverTone: server.tone,
    showMetrics,
    metrics,
    capabilities: [
      resolveIngestRow(snapshot),
      resolveCleanupRow(snapshot),
      resolveReleaseRow(snapshot),
      resolveNotifyRow(snapshot),
    ],
  }
}

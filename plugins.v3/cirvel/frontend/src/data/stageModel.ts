import { ensureSentencePeriod, formatBytes, formatTrimmedNumber, splitBytesValue } from '@/data/formatters'
import type { CirvelHeroStats } from '@/types/cirvel'

export interface HeadlineSegment {
  prefix?: string
  accent?: string
  suffix?: string
}

export interface StageHeadline {
  eyebrow?: string
  lines: [HeadlineSegment, HeadlineSegment]
}

export function formatAnimatedBytes(targetBytes: number, progress: number): string {
  const split = splitBytesValue(targetBytes)
  const current = split.value * progress
  const formatted =
    split.decimals === 0
      ? Math.round(current).toString()
      : progress < 1
        ? current.toFixed(split.decimals)
        : formatTrimmedNumber(current, split.decimals)
  return `${formatted} ${split.unit}`
}

export function buildStageHeadline(params: {
  connected: boolean
  error?: boolean
  stats: CirvelHeroStats
  animProgress?: number
}): StageHeadline {
  if (params.error) {
    return { eyebrow: '连接中断', lines: [{ prefix: '暂时连不上插件' }, { prefix: '刷新后再试一次' }] }
  }
  if (!params.connected) {
    return { eyebrow: '首次连接', lines: [{ prefix: '连上 ', accent: 'Cirvel' }, { prefix: '入库与删片自动同步' }] }
  }
  const progress = params.animProgress ?? 1
  const fmtInt = (val: number) => String(Math.round(val * progress))
  const fmtBytes = (val: number) => (progress < 1 ? formatAnimatedBytes(val, progress) : formatBytes(val))
  const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = params.stats

  if (weekAddedTitles > 0 && weekFreedBytes > 0) {
    return {
      lines: [
        { prefix: '新增 ', accent: fmtInt(weekAddedTitles), suffix: ' 部影片' },
        { prefix: '腾出 ', accent: fmtBytes(weekFreedBytes) },
      ],
    }
  }
  if (weekAddedTitles > 0) {
    return {
      lines: [{ prefix: '新增 ', accent: fmtInt(weekAddedTitles), suffix: ' 部影片' }, { prefix: 'Plex 里随时能看' }],
    }
  }
  if (weekFreedBytes > 0) {
    return { lines: [{ prefix: '本地更轻了' }, { prefix: '腾出 ', accent: fmtBytes(weekFreedBytes) }] }
  }
  if (totalFreedBytes > 0) {
    return { lines: [{ prefix: '媒体库一切就绪' }, { prefix: '累计腾出 ', accent: fmtBytes(totalFreedBytes) }] }
  }
  return { lines: [{ prefix: '媒体库一切就绪' }, { prefix: '入库与删片会自动同步' }] }
}

export function buildStageSubline(params: {
  connected: boolean
  error?: boolean
  errorMessage?: string | null
  stats: CirvelHeroStats
  serverName?: string
  compact?: boolean
}): string {
  if (params.error) {
    return params.compact
      ? '刷新后再试一次'
      : ensureSentencePeriod(params.errorMessage || '插件服务可能正在重启，或者网络连接暂时中断')
  }
  if (!params.connected) {
    return params.compact ? '复制插件密钥并在 Cirvel 完成连接' : '完成下面三步，Plex 里的入库与删片就会自动同步到这里。'
  }
  const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = params.stats
  const rawServerName = params.serverName?.trim() ?? ''
  const serverName = rawServerName.toLowerCase() === 'plex' ? '' : rawServerName
  // 仅当大标题展示近 7 天统计时副行才带「近 7 天」，且仅在累计释放大于本周释放时补充累计值以避免与大标题重复。
  if (weekAddedTitles <= 0 && weekFreedBytes <= 0) {
    return params.compact ? serverName : ''
  }
  if (totalFreedBytes > 0 && totalFreedBytes > weekFreedBytes) {
    return `近 7 天 · 累计已腾出 ${formatBytes(totalFreedBytes)}`
  }
  return params.compact && serverName ? `近 7 天 · ${serverName}` : '近 7 天'
}

export function resolveConnectionState(
  enabled: boolean,
  connected: boolean,
): {
  label: string
  ariaLabel: string
  dotTone: 'connected' | 'idle' | 'disabled'
} {
  if (!enabled) return { label: '插件未启用', ariaLabel: '插件未启用', dotTone: 'disabled' }
  if (connected) return { label: '已连接', ariaLabel: '已连接 Cirvel', dotTone: 'connected' }
  return { label: '未连接', ariaLabel: '等待连接', dotTone: 'idle' }
}

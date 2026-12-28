import type { PendingActionId, PendingViewItem } from '@/types/cirvel'

export interface PendingActionSpec {
  id: PendingActionId
  label: string
  variant: 'tonal' | 'ghost' | 'danger-text'
}

export interface PendingRenderSpec {
  icon: string
  tone: 'warning' | 'error'
  actions: PendingActionSpec[]
  waitingHint?: string
}

/** 识别释放本地二阶段收尾任务，防止前端渲染会孤立源文件与种子的忽略操作。 */
export function isReleasePhase2Item(item: { item_id?: string; id?: string; category?: string }): boolean {
  const id = (item.item_id ?? item.id ?? '').trim()
  return (
    item.category === 'release_phase2' ||
    id.startsWith('task:release_p2_') ||
    id.startsWith('release_p2_') ||
    id.startsWith('task:release_phase2') ||
    id.startsWith('release_phase2')
  )
}

const IGNORE_ONLY: PendingActionSpec[] = [{ id: 'ignore', label: '忽略', variant: 'ghost' }]
const retryOrIgnore = (retryable: boolean, id: 'retry' | 'recheck', label: string): PendingActionSpec[] =>
  retryable ? [{ id, label, variant: 'tonal' }, ...IGNORE_ONLY] : IGNORE_ONLY

const CATEGORY_MAP: Record<string, { icon: string; tone: 'warning' | 'error'; mode: 'retry' | 'recheck' | 'ignore' }> =
  {
    admin_required: { icon: 'mdi-shield-key-outline', tone: 'error', mode: 'recheck' },
    unsafe: { icon: 'mdi-shield-alert-outline', tone: 'error', mode: 'ignore' },
    protected_tag: { icon: 'mdi-shield-lock-outline', tone: 'warning', mode: 'recheck' },
    cloud_ambiguous: { icon: 'mdi-file-multiple', tone: 'warning', mode: 'ignore' },
    downloader_offline: { icon: 'mdi-download-network-outline', tone: 'warning', mode: 'retry' },
    disk_offline: { icon: 'mdi-folder-alert-outline', tone: 'error', mode: 'retry' },
    cloud_rate_limit: { icon: 'mdi-cloud-alert-outline', tone: 'warning', mode: 'retry' },
    torrent_active: { icon: 'mdi-download-circle-outline', tone: 'warning', mode: 'ignore' },
  }

export function getPendingRenderSpec(item: PendingViewItem): PendingRenderSpec {
  if (item.category === 'release_unconfirmed') {
    return {
      icon: 'mdi-clipboard-check-outline',
      tone: 'warning',
      actions: [{ id: 'open_settings', label: '前往设置', variant: 'tonal' }],
    }
  }
  if (item.category === 'release_confirm') {
    return {
      icon: 'mdi-alert-outline',
      tone: 'warning',
      actions: [
        { id: 'keep_local', label: '保留本地', variant: 'tonal' },
        { id: 'force_release', label: '仍然释放', variant: 'danger-text' },
      ],
    }
  }
  if (item.preventIgnore || isReleasePhase2Item(item)) {
    const meta = CATEGORY_MAP[item.category] ?? {
      icon: 'mdi-clock-outline',
      tone: 'warning' as const,
      mode: 'retry' as const,
    }
    const actions: PendingActionSpec[] = item.retryable
      ? [
          meta.mode === 'recheck'
            ? { id: 'recheck', label: '重新检查', variant: 'tonal' }
            : { id: 'retry', label: '立即重试', variant: 'tonal' },
        ]
      : []
    return {
      icon: meta.icon,
      tone: meta.tone,
      actions,
      waitingHint: actions.length === 0 ? (item.group === 'waiting' ? '等待自动继续' : '等待条件恢复') : undefined,
    }
  }
  if (item.source === 'transfer_refresh') {
    return {
      icon: 'mdi-folder-search-outline',
      tone: 'warning',
      actions: retryOrIgnore(item.retryable, 'recheck', '重新检查'),
    }
  }
  if (item.source === 'plexmatch') {
    return { icon: 'mdi-folder-alert-outline', tone: 'warning', actions: IGNORE_ONLY }
  }
  const meta = CATEGORY_MAP[item.category] ?? {
    icon: 'mdi-alert-circle-outline',
    tone: 'warning' as const,
    mode: 'retry' as const,
  }
  const actions =
    meta.mode === 'ignore'
      ? IGNORE_ONLY
      : retryOrIgnore(item.retryable, meta.mode, meta.mode === 'recheck' ? '重新检查' : '立即重试')
  return { icon: meta.icon, tone: meta.tone, actions }
}

export function splitBreakablePath(path: string): string[] {
  return path.split(/(?<=[/._])/).filter(Boolean)
}

export function clampTitleBeforeYear(title: string, maxUnits: number): string {
  let units = 0
  let cutIndex = title.length
  for (let i = 0; i < title.length; i += 1) {
    units += title.charCodeAt(i) > 0x2e7f ? 2 : 1
    if (units > maxUnits) {
      cutIndex = i
      break
    }
  }
  if (cutIndex >= title.length) return title
  const sliced = title.slice(0, cutIndex).trimEnd()
  if (/^[A-Za-z0-9]/.test(title[cutIndex] || '')) {
    const lastSpace = sliced.lastIndexOf(' ')
    if (lastSpace > sliced.length * 0.55) return `${sliced.slice(0, lastSpace)}…`
  }
  return `${sliced}…`
}

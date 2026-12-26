import type { PendingActionId, PendingViewItem } from '@/types/cirvel'

/** 单个待办操作按钮的展示规格。 */
export interface PendingActionSpec {
  id: PendingActionId
  label: string
  variant: 'tonal' | 'ghost' | 'danger-text'
}

/** 单个待办项渲染所需的图标、色调与动作清单。 */
export interface PendingRenderSpec {
  icon: string
  tone: 'warning' | 'error'
  actions: PendingActionSpec[]
}

/** 根据真实后端待办来源、分类与 retryable 派生图标、色调与操作按钮。 */
export function getPendingRenderSpec(item: PendingViewItem): PendingRenderSpec {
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

  if (item.source === 'transfer_refresh') {
    const actions: PendingActionSpec[] = item.retryable
      ? [
          { id: 'recheck', label: '重新检查', variant: 'tonal' },
          { id: 'ignore', label: '忽略', variant: 'ghost' },
        ]
      : [{ id: 'ignore', label: '忽略', variant: 'ghost' }]
    return {
      icon: 'mdi-folder-search-outline',
      tone: 'warning',
      actions,
    }
  }

  if (item.source === 'plexmatch') {
    return {
      icon: 'mdi-folder-alert-outline',
      tone: 'warning',
      actions: [{ id: 'ignore', label: '忽略', variant: 'ghost' }],
    }
  }

  switch (item.category) {
    case 'protected_tag':
      return {
        icon: 'mdi-shield-lock-outline',
        tone: 'warning',
        actions: item.retryable
          ? [
              { id: 'recheck', label: '重新检查', variant: 'tonal' },
              { id: 'ignore', label: '忽略', variant: 'ghost' },
            ]
          : [{ id: 'ignore', label: '忽略', variant: 'ghost' }],
      }
    case 'cloud_ambiguous':
      return {
        icon: 'mdi-file-multiple',
        tone: 'warning',
        actions: [{ id: 'ignore', label: '忽略', variant: 'ghost' }],
      }
    case 'downloader_offline':
      return {
        icon: 'mdi-download-network-outline',
        tone: 'warning',
        actions: item.retryable
          ? [
              { id: 'retry', label: '立即重试', variant: 'tonal' },
              { id: 'ignore', label: '忽略', variant: 'ghost' },
            ]
          : [{ id: 'ignore', label: '忽略', variant: 'ghost' }],
      }
    case 'disk_offline':
      return {
        icon: 'mdi-folder-alert-outline',
        tone: 'error',
        actions: item.retryable
          ? [
              { id: 'retry', label: '立即重试', variant: 'tonal' },
              { id: 'ignore', label: '忽略', variant: 'ghost' },
            ]
          : [{ id: 'ignore', label: '忽略', variant: 'ghost' }],
      }
    case 'cloud_rate_limit':
      return {
        icon: 'mdi-cloud-alert-outline',
        tone: 'warning',
        actions: item.retryable
          ? [
              { id: 'retry', label: '立即重试', variant: 'tonal' },
              { id: 'ignore', label: '忽略', variant: 'ghost' },
            ]
          : [{ id: 'ignore', label: '忽略', variant: 'ghost' }],
      }
    case 'torrent_active':
      return {
        icon: 'mdi-download-circle-outline',
        tone: 'warning',
        actions: [{ id: 'ignore', label: '忽略', variant: 'ghost' }],
      }
    case 'manual_check':
    default:
      return {
        icon: 'mdi-alert-circle-outline',
        tone: 'warning',
        actions: item.retryable
          ? [
              { id: 'retry', label: '立即重试', variant: 'tonal' },
              { id: 'ignore', label: '忽略', variant: 'ghost' },
            ]
          : [{ id: 'ignore', label: '忽略', variant: 'ghost' }],
      }
  }
}

/** 将路径按 /、.、_ 分段，便于在窄屏优先于分隔符处折行而非截断词中。 */
export function splitBreakablePath(path: string): string[] {
  return path.split(/(?<=[/._])/).filter(Boolean)
}

/**
 * 窄屏下先按可视宽度截断超长片名并保留末尾年份，让中等长度片名自然换行且年份紧随片名。
 * 中日韩等宽字符计 2 单位，ASCII 字符计 1 单位。
 */
export function clampTitleBeforeYear(title: string, maxUnits: number): string {
  let units = 0
  let cutIndex = title.length

  for (let i = 0; i < title.length; i += 1) {
    const code = title.charCodeAt(i)
    const step = code > 0x2e7f ? 2 : 1
    if (units + step > maxUnits) {
      cutIndex = i
      break
    }
    units += step
  }

  if (cutIndex >= title.length) return title
  const sliced = title.slice(0, cutIndex).trimEnd()
  if (/^[A-Za-z0-9]/.test(title[cutIndex] || '')) {
    const lastSpace = sliced.lastIndexOf(' ')
    if (lastSpace > sliced.length * 0.55) {
      return `${sliced.slice(0, lastSpace)}…`
    }
  }
  return `${sliced}…`
}

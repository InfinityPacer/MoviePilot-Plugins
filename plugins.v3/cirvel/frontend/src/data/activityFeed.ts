import type { ActivityOutcomeTag, ActivityViewItem, ActivityVisualKind } from '@/types/cirvel'

export type ActivityFilterId = 'all' | 'cleanup' | 'subscribe' | 'arrivals'

export interface ActivitySingleFeedEntry {
  id: string
  isBatch: false
  dayGroup: string
  item: ActivityViewItem
}

export interface ActivityBatchFeedEntry {
  id: string
  isBatch: true
  dayGroup: string
  timeLabel: string
  completedAt: number
  title: string
  posterUrl?: string
  posterFallbackUrl?: string
  visualKind: ActivityVisualKind
  batchCount: number
  outcomeTag: ActivityOutcomeTag
  summary: string
  lead: ActivityViewItem
  items: ActivityViewItem[]
}

export type ActivityFeedEntry = ActivitySingleFeedEntry | ActivityBatchFeedEntry

export interface ActivityFeedDayGroup {
  day: string
  entries: ActivityFeedEntry[]
}

const CLEANUP_KINDS: ReadonlySet<ActivityViewItem['kind']> = new Set([
  'plex_delete',
  'history_source_cleanup',
  'cloud_delete',
  'release_local',
])

/** 按活动类别筛选「替你做的」记录。 */
export function filterActivitiesByCategory(
  items: readonly ActivityViewItem[],
  filter: ActivityFilterId,
): ActivityViewItem[] {
  if (filter === 'all') return [...items]
  if (filter === 'cleanup') return items.filter(i => CLEANUP_KINDS.has(i.kind))
  if (filter === 'subscribe') return items.filter(i => i.kind === 'subscribe_backfill')
  return items.filter(i => i.kind === 'library_new')
}

/** 统计筛选栏各胶囊计数。 */
export function countActivityCategories(items: readonly ActivityViewItem[]): Record<ActivityFilterId, number> {
  let cleanup = 0
  let subscribe = 0
  let arrivals = 0
  for (const item of items) {
    if (CLEANUP_KINDS.has(item.kind)) cleanup += 1
    else if (item.kind === 'subscribe_backfill') subscribe += 1
    else if (item.kind === 'library_new') arrivals += 1
  }
  return { all: items.length, cleanup, subscribe, arrivals }
}

/**
 * 将同日内连续且相隔不超过窗口秒数（默认 5 分钟）的 2 条及以上 subscribe_backfill 折叠为可展开批次行，
 * 避免一次集中订阅检查淹没真实清理与释放记录。
 */
export function foldActivitiesByDay(items: readonly ActivityViewItem[], windowSeconds = 300): ActivityFeedDayGroup[] {
  const byDay: Array<{ day: string; items: ActivityViewItem[] }> = []
  const map = new Map<string, ActivityViewItem[]>()
  for (const item of items) {
    let list = map.get(item.dayGroup)
    if (!list) {
      list = []
      map.set(item.dayGroup, list)
      byDay.push({ day: item.dayGroup, items: list })
    }
    list.push(item)
  }

  return byDay.map(({ day, items: dayItems }) => {
    const entries: ActivityFeedEntry[] = []
    let idx = 0
    while (idx < dayItems.length) {
      const current = dayItems[idx]
      if (current.kind === 'subscribe_backfill') {
        const batch: ActivityViewItem[] = [current]
        let cursor = idx + 1
        while (
          cursor < dayItems.length &&
          dayItems[cursor].kind === 'subscribe_backfill' &&
          Math.abs(current.completedAt - dayItems[cursor].completedAt) <= windowSeconds
        ) {
          batch.push(dayItems[cursor])
          cursor += 1
        }
        if (batch.length >= 2) {
          entries.push({
            id: `batch:${current.id}`,
            isBatch: true,
            dayGroup: day,
            timeLabel: current.timeLabel,
            completedAt: current.completedAt,
            title: `${current.title} 等 ${batch.length} 部剧集`,
            posterUrl: current.posterUrl,
            posterFallbackUrl: current.posterFallbackUrl,
            visualKind: current.posterUrl ? 'poster' : 'batch',
            batchCount: batch.length,
            outcomeTag: { label: '同步订阅进度', tone: 'info' },
            summary: '已将 Plex 在库剧集补标为订阅已下载，避免重复下载',
            lead: current,
            items: batch,
          })
          idx = cursor
          continue
        }
      }
      entries.push({ id: current.id, isBatch: false, dayGroup: day, item: current })
      idx += 1
    }
    return { day, entries }
  })
}

/** 按折叠后的可见行数截断每日分组，返回分页统计。 */
export function sliceFeedGroups(
  groups: readonly ActivityFeedDayGroup[],
  limit: number,
): {
  groups: ActivityFeedDayGroup[]
  totalEntries: number
  shownEntries: number
  hiddenEntries: number
} {
  const totalEntries = groups.reduce((sum, g) => sum + g.entries.length, 0)
  const sliced: ActivityFeedDayGroup[] = []
  let remaining = Math.max(0, limit)
  for (const group of groups) {
    if (remaining <= 0) break
    const take = group.entries.slice(0, remaining)
    if (take.length > 0) {
      sliced.push({ day: group.day, entries: take })
      remaining -= take.length
    }
  }
  const shownEntries = sliced.reduce((sum, g) => sum + g.entries.length, 0)
  return {
    groups: sliced,
    totalEntries,
    shownEntries,
    hiddenEntries: Math.max(0, totalEntries - shownEntries),
  }
}

import { describe, expect, it } from 'vitest'

import {
  countActivityCategories,
  filterActivitiesByCategory,
  foldActivitiesByDay,
  sliceFeedGroups,
} from '@/data/activityFeed'
import { buildOverviewSummary } from '@/data/overviewModel'
import { createEmptyStatusViewModel } from '@/data/statusMapper'
import type { ActivityViewItem } from '@/types/cirvel'

function makeActivity(
  partial: Partial<ActivityViewItem> & { id: string; kind: ActivityViewItem['kind'] },
): ActivityViewItem {
  return {
    dayGroup: '今天',
    timeLabel: '11:34',
    completedAt: 1_735_300_000,
    title: '样例影片',
    visualKind: 'missing',
    outcomeTag: { label: '同步订阅进度', tone: 'info' },
    summary: '订阅进度漏记了 Plex 已有的第 1 至 12 集，已补标为已下载',
    removed: [],
    kept: [],
    ...partial,
  }
}

describe('activityFeed', () => {
  it('folds 2+ consecutive subscribe_backfill items within 5 minutes into a single batch row while leaving isolated or cross-window items separate', () => {
    const base = 1_735_300_000
    const items: ActivityViewItem[] = [
      makeActivity({
        id: 'sub-1',
        kind: 'subscribe_backfill',
        title: '遮天 · 第 1 季',
        completedAt: base,
        timeLabel: '11:34',
        posterUrl: '/p1.jpg',
      }),
      makeActivity({
        id: 'sub-2',
        kind: 'subscribe_backfill',
        title: '仙逆 · 第 1 季',
        completedAt: base - 45,
        timeLabel: '11:34',
      }),
      makeActivity({
        id: 'sub-3',
        kind: 'subscribe_backfill',
        title: '凡人修仙传',
        completedAt: base - 180,
        timeLabel: '11:31',
      }),
      // 超过 5 分钟（300 秒）窗口，单独成行
      makeActivity({
        id: 'sub-4',
        kind: 'subscribe_backfill',
        title: '沧元图',
        completedAt: base - 600,
        timeLabel: '11:24',
      }),
      // 中间插入一条清理记录打断连续性
      makeActivity({
        id: 'clean-1',
        kind: 'plex_delete',
        title: 'RC AllSwitch',
        completedAt: base - 620,
        timeLabel: '11:23',
        outcomeTag: { label: '未删跳过', tone: 'neutral' },
      }),
      // 单条独立补订阅不折叠
      makeActivity({
        id: 'sub-5',
        kind: 'subscribe_backfill',
        title: '吞噬星空',
        completedAt: base - 640,
        timeLabel: '11:23',
      }),
    ]

    const groups = foldActivitiesByDay(items)
    expect(groups).toHaveLength(1)
    expect(groups[0].entries).toHaveLength(4)

    const first = groups[0].entries[0]
    expect(first.isBatch).toBe(true)
    if (first.isBatch) {
      expect(first.title).toBe('遮天 · 第 1 季 等 3 部剧集')
      expect(first.batchCount).toBe(3)
      expect(first.posterUrl).toBe('/p1.jpg')
      expect(first.outcomeTag).toEqual({ label: '同步订阅进度', tone: 'info' })
      expect(first.summary).toBe('已将 Plex 在库剧集补标为订阅已下载，避免重复下载')
      expect(first.items.map(i => i.id)).toEqual(['sub-1', 'sub-2', 'sub-3'])
    }
    expect(groups[0].entries[1].isBatch).toBe(false)
    expect(groups[0].entries[2].isBatch).toBe(false)
    expect(groups[0].entries[3].isBatch).toBe(false)
  })

  it('filters categories accurately and slices folded day groups cleanly for pagination', () => {
    const items: ActivityViewItem[] = [
      makeActivity({ id: 'c1', kind: 'plex_delete', dayGroup: '今天', completedAt: 1000 }),
      makeActivity({ id: 'c2', kind: 'release_local', dayGroup: '今天', completedAt: 990 }),
      makeActivity({ id: 's1', kind: 'subscribe_backfill', dayGroup: '今天', completedAt: 980 }),
      makeActivity({ id: 's2', kind: 'subscribe_backfill', dayGroup: '今天', completedAt: 970 }),
      makeActivity({ id: 'n1', kind: 'library_new', dayGroup: '昨天', completedAt: 500 }),
      makeActivity({ id: 'a1', kind: 'server_alert', dayGroup: '昨天', completedAt: 400 }),
    ]

    expect(countActivityCategories(items)).toEqual({ all: 6, cleanup: 2, subscribe: 2, arrivals: 1 })
    expect(filterActivitiesByCategory(items, 'cleanup').map(i => i.id)).toEqual(['c1', 'c2'])
    expect(filterActivitiesByCategory(items, 'subscribe').map(i => i.id)).toEqual(['s1', 's2'])
    expect(filterActivitiesByCategory(items, 'arrivals').map(i => i.id)).toEqual(['n1'])

    const folded = foldActivitiesByDay(items)
    // 今天 3 项（c1, c2, batch(s1+s2)），昨天 2 项（n1, a1）-> 折叠后共 5 行
    const sliced = sliceFeedGroups(folded, 4)
    expect(sliced.totalEntries).toBe(5)
    expect(sliced.shownEntries).toBe(4)
    expect(sliced.hiddenEntries).toBe(1)
    expect(sliced.groups.map(g => [g.day, g.entries.length])).toEqual([
      ['今天', 3],
      ['昨天', 1],
    ])
  })
})

describe('overviewModel', () => {
  it('summarizes server libraries, metrics, and all 4 capabilities in plain Chinese', () => {
    const vm = createEmptyStatusViewModel()
    vm.connection = { connected: true, serverName: '客厅 Plex', pluginKey: 'abc' }
    vm.servers = [{ name: '客厅 Plex', libraryCount: 4, hasError: false }]
    vm.stats = {
      weekAddedTitles: 0,
      weekFreedBytes: 0,
      weekCleanedCount: 0,
      totalFreedBytes: 128 * 1024 ** 3,
      totalCleanedCount: 15,
    }
    vm.keptLocalCount = 3
    vm.releaseLocal = {
      enabled: true,
      confirmed: false,
      confirmedMinDays: null,
      minSeedingDays: 7,
      includeUnseeded: false,
      skipFavorites: false,
      skipCollections: [],
      availableCollections: [],
      keptItems: [],
    }
    vm.capabilities = {
      transferRefreshEnabled: true,
      transferPendingCount: 2,
      subscribeBackfillEnabled: true,
      deleteCancelSubscribeEnabled: false,
      plexmatchEnabled: false,
      linkedCleanupEnabled: true,
      protectedTagsCount: 1,
      cloudDeleteEnabled: true,
      cloudStrmRemoveEnabled: true,
      cloudMappingsCount: 1,
      ingestNotifyEnabled: true,
      playNotifyEnabled: false,
      deleteNotifyEnabled: true,
      alertNotifyEnabled: true,
    }

    const summary = buildOverviewSummary(vm)
    expect(summary.serverLabel).toBe('客厅 Plex · 4 个媒体库')
    expect(summary.serverTone).toBe('success')
    expect(summary.showMetrics).toBe(true)
    expect(summary.metrics).toEqual([
      { id: 'freed', label: '累计腾出', value: '128 GB' },
      { id: 'cleaned', label: '累计清理', value: '15 次' },
      { id: 'kept', label: '保留本地', value: '3 项' },
    ])
    expect(summary.capabilities).toEqual([
      { id: 'ingest', label: '入库同步', statusText: '刷新与订阅进度同步已开启 · 待刷 2', tone: 'success' },
      { id: 'cleanup', label: '联动清理', statusText: '本地与网盘双向已开启', tone: 'success' },
      { id: 'release', label: '释放本地', statusText: '待确认清单', tone: 'warning', clickable: true },
      { id: 'notify', label: '消息通知', statusText: '入库 / 删除 / 故障', tone: 'success' },
    ])
  })

  it('handles disconnected, disabled, and confirmed release_local boundary states without semicolons or colons', () => {
    const vm = createEmptyStatusViewModel()
    const disconnected = buildOverviewSummary(vm)
    expect(disconnected.serverLabel).toBe('尚未连接 Cirvel')
    expect(disconnected.showMetrics).toBe(false)
    expect(disconnected.capabilities.every(c => c.statusText === '未开启')).toBe(true)

    vm.connection.connected = true
    vm.servers = [
      { name: '客厅 Plex', libraryCount: 3, hasError: false },
      { name: '卧室 Plex', libraryCount: 2, hasError: true },
    ]
    vm.releaseLocal.enabled = true
    vm.releaseLocal.confirmed = true
    vm.releaseLocal.minSeedingDays = 14
    const confirmed = buildOverviewSummary(vm)
    expect(confirmed.serverLabel).toBe('客厅 Plex 等 2 台 · 5 个媒体库')
    expect(confirmed.serverTone).toBe('error')
    expect(confirmed.capabilities.find(c => c.id === 'release')?.statusText).toBe('自动释放中 · 满 14 天')

    for (const cap of confirmed.capabilities) {
      expect(cap.statusText).not.toMatch(/[;；:：]/)
    }
  })
})

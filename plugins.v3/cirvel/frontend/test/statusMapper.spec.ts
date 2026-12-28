import { describe, expect, it } from 'vitest'

import { getPendingRenderSpec } from '@/data/pendingMeta'
import { mapCirvelStatusToViewModel } from '@/data/statusMapper'

import { buildEmptyStatusData } from './fixtures/emptyScenarios'
import { buildMockStatusData } from './fixtures/mockScenarios'

describe('statusMapper', () => {
  const fixedNowMs = 1_735_300_000_000
  const fixedNowSec = Math.floor(fixedNowMs / 1000)

  it('maps 401 admin_required in both server diagnostics and attention_items', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex', error: '401 admin_required', libraries_error: null }]
    status.attention_items = [
      {
        item_id: 'release_admin_required',
        title: '释放本地核验受阻',
        category: 'manual_check',
        reason: 'admin_required',
        retryable: true,
        created_at: fixedNowSec - 300,
      },
    ]

    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    expect(vm.serverNotices).toHaveLength(1)
    expect(vm.serverNotices[0].tone).toBe('error')
    expect(vm.serverNotices[0].title).toContain('不是管理员令牌')

    expect(vm.pendingItems).toHaveLength(1)
    expect(vm.pendingItems[0].category).toBe('admin_required')
    expect(vm.pendingItems[0].group).toBe('decision')
    expect(vm.pendingItems[0].reason).toContain('管理员令牌')

    const spec = getPendingRenderSpec(vm.pendingItems[0])
    expect(spec.tone).toBe('error')
    expect(spec.actions.map(a => a.id)).toEqual(['recheck', 'ignore'])
  })

  it('synthesizes unconfirmed release reminder when release_local is enabled but unconfirmed', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex', error: null, libraries_error: null }]
    status.release_local = {
      enabled: true,
      confirmed: false,
      confirmed_min_days: null,
      min_seeding_days: 7,
      kept_local_count: 0,
      small_confirm_items: [],
    }

    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    expect(vm.pendingItems).toHaveLength(1)
    expect(vm.pendingItems[0].category).toBe('release_unconfirmed')
    expect(vm.pendingItems[0].title).toBe('待确认释放清单')
    expect(vm.pendingItems[0].group).toBe('decision')
    expect(getPendingRenderSpec(vm.pendingItems[0]).actions.map(a => a.id)).toEqual(['open_settings'])
  })

  it('deduplicates backend-emitted release_unconfirmed item without creating a second copy', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex' }]
    status.release_local = {
      enabled: true,
      confirmed: false,
      confirmed_min_days: null,
      min_seeding_days: 7,
      kept_local_count: 0,
      small_confirm_items: [],
    }
    status.attention_items = [
      {
        item_id: 'release_unconfirmed',
        title: '待确认释放清单',
        category: 'release_unconfirmed',
        reason: '最少做种天数已调低，请重新核对并确认清单',
        retryable: false,
        created_at: fixedNowSec - 60,
      },
    ]

    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    expect(vm.pendingItems).toHaveLength(1)
    expect(vm.pendingItems[0].reason).toContain('重新核对并确认清单')
  })

  it('preserves server_alert activities with alert visual kind and separates library_new arrivals', () => {
    const status = buildMockStatusData('many-pending', fixedNowSec)
    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)

    const alertActivity = vm.activities.find(item => item.kind === 'server_alert')
    expect(alertActivity).toBeDefined()
    expect(alertActivity?.visualKind).toBe('alert')
    expect(alertActivity?.detailHeading).toBe('故障说明')
    expect(alertActivity?.summary).toContain('503')

    expect(vm.newArrivals.length).toBeGreaterThanOrEqual(3)
    expect(vm.newArrivals[0].title).toBe('极昼观测站 · 第 1 季')

    const decisions = vm.pendingItems.filter(item => item.group === 'decision')
    const waiting = vm.pendingItems.filter(item => item.group === 'waiting')
    expect(decisions.length).toBe(2)
    expect(waiting.length).toBe(1)
    expect(waiting[0].category).toBe('downloader_offline')
  })

  it('merges legacy nested sections and new top-level fields without duplicates', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex' }]
    const sharedItem = {
      item_id: 'task:dup-1',
      title: '测试影片 (2024)',
      category: 'protected_tag' as const,
      reason: '种子带有保护标签',
      retryable: true,
      created_at: fixedNowSec - 100,
    }
    status.attention_items = [sharedItem]
    status.linked_cleanup = { attention_items: [sharedItem], recent_activities: [] }

    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    expect(vm.pendingItems).toHaveLength(1)
    expect(vm.pendingItems[0].title).toBe('测试影片')
    expect(vm.pendingItems[0].subtitle).toBe('2024')
  })

  it('guards release_phase2 items out of decision/ignore so sources and torrents cannot be orphaned', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex' }]
    status.attention_items = [
      {
        item_id: 'task:release_p2_movie:tmdb:100',
        title: '静默轨道',
        year: 2025,
        category: 'manual_check',
        reason: '等待 Plex 摘除本地版本登记',
        retryable: true,
        created_at: fixedNowSec - 30,
      },
      {
        item_id: 'task:release_p2_movie:tmdb:101',
        title: '深海信号',
        year: 2024,
        category: 'disk_offline',
        reason: '删除本地媒体文件失败',
        retryable: false,
        created_at: fixedNowSec - 60,
      },
      {
        item_id: 'task:release_p2_movie:tmdb:102',
        title: '冬日灯塔',
        year: 2023,
        category: 'protected_tag',
        reason: '种子带有保护标签「H&R」',
        retryable: true,
        created_at: fixedNowSec - 90,
      },
    ]

    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    const byId = new Map(vm.pendingItems.map(item => [item.id, item]))

    const waitingManual = byId.get('task:release_p2_movie:tmdb:100')!
    expect(waitingManual.source).toBe('release_local')
    expect(waitingManual.group).toBe('waiting')
    expect(waitingManual.preventIgnore).toBe(true)
    expect(getPendingRenderSpec(waitingManual).actions.map(a => a.id)).toEqual(['retry'])

    const waitingNonRetryable = byId.get('task:release_p2_movie:tmdb:101')!
    expect(waitingNonRetryable.group).toBe('waiting')
    expect(waitingNonRetryable.preventIgnore).toBe(true)
    const nonRetrySpec = getPendingRenderSpec(waitingNonRetryable)
    expect(nonRetrySpec.actions).toEqual([])
    expect(nonRetrySpec.waitingHint).toBe('等待自动继续')

    const protectedTagP2 = byId.get('task:release_p2_movie:tmdb:102')!
    expect(protectedTagP2.group).toBe('decision')
    expect(protectedTagP2.preventIgnore).toBe(true)
    expect(getPendingRenderSpec(protectedTagP2).actions.map(a => a.id)).toEqual(['recheck'])
  })
})

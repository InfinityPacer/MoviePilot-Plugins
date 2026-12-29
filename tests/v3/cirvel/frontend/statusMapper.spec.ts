import { describe, expect, it } from 'vitest'

import { getPendingRenderSpec } from '@/data/pendingMeta'
import { mapCirvelStatusToViewModel } from '@/data/statusMapper'

import { buildEmptyStatusData } from './fixtures/emptyScenarios'
import { buildMockStatusData } from './fixtures/mockScenarios'

describe('statusMapper', () => {
  const fixedNowMs = 1_735_300_000_000
  const fixedNowSec = Math.floor(fixedNowMs / 1000)

  it('maps structured admin_required category and retryable without guessing from item_id or prose', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex', error: '连接超时，请检查服务是否在线', libraries_error: null }]
    status.attention_items = [
      {
        item_id: 'srv-token-check',
        title: '释放本地核验受阻',
        category: 'admin_required',
        reason: 'MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请在 MoviePilot 系统设置更换 Plex 管理员令牌后再试',
        retryable: true,
        created_at: fixedNowSec - 300,
      },
      {
        item_id: 'release_admin_required',
        title: '待确认释放清单',
        category: 'manual_check',
        reason: '这条普通说明提及管理员令牌与 401，但结构化分类是 manual_check',
        retryable: false,
        created_at: fixedNowSec - 400,
      },
    ]

    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    expect(vm.serverNotices).toHaveLength(1)
    expect(vm.serverNotices[0].tone).toBe('error')
    expect(vm.serverNotices[0].title).toContain('无法连接「客厅 Plex」')
    expect(vm.serverNotices[0].message).toContain('连接超时')

    const byId = new Map(vm.pendingItems.map(item => [item.id, item]))
    const adminItem = byId.get('srv-token-check')!
    expect(adminItem.category).toBe('admin_required')
    expect(adminItem.group).toBe('decision')
    expect(adminItem.reason).toContain('更换 Plex 管理员令牌')
    const adminSpec = getPendingRenderSpec(adminItem)
    expect(adminSpec.tone).toBe('error')
    expect(adminSpec.actions.map(a => a.id)).toEqual(['recheck', 'ignore'])

    // 即使 item_id、title 和 reason 带旧关键字，也不猜测状态，严格服从 category/retryable
    const manualItem = byId.get('release_admin_required')!
    expect(manualItem.category).toBe('manual_check')
    expect(manualItem.group).toBe('decision')
    expect(getPendingRenderSpec(manualItem).actions.map(a => a.id)).toEqual(['ignore'])
  })

  it('synthesizes unconfirmed release reminder and preserves release_local.include_unseeded', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex', error: null, libraries_error: null }]
    status.release_local = {
      enabled: true,
      confirmed: false,
      confirmed_min_days: null,
      min_seeding_days: 7,
      include_unseeded: true,
      kept_local_count: 0,
    }

    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    expect(vm.releaseLocal.includeUnseeded).toBe(true)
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
      include_unseeded: false,
      kept_local_count: 0,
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
    expect(decisions.length).toBe(3)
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

  it('derives actions solely from structured category and retryable without id prefix parsing', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex' }]
    status.attention_items = [
      {
        item_id: 'task:custom-manual-100',
        title: '静默轨道',
        year: 2025,
        category: 'manual_check',
        reason: 'Plex 未开启允许删除媒体，暂未删除本地版本',
        retryable: false,
        created_at: fixedNowSec - 30,
      },
      {
        item_id: 'task:any-disk-offline',
        title: '深海信号',
        year: 2024,
        category: 'disk_offline',
        reason: '本地媒体目录暂时不可写',
        retryable: true,
        created_at: fixedNowSec - 60,
      },
      {
        item_id: 'task:any-unsafe',
        title: '冬日灯塔',
        year: 2023,
        category: 'unsafe',
        reason: '安全核验未通过，已跳过释放',
        retryable: false,
        created_at: fixedNowSec - 90,
      },
    ]

    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    const byId = new Map(vm.pendingItems.map(item => [item.id, item]))

    const manualItem = byId.get('task:custom-manual-100')!
    expect(manualItem.group).toBe('decision')
    expect(getPendingRenderSpec(manualItem).actions.map(a => a.id)).toEqual(['ignore'])

    const waitingRetryable = byId.get('task:any-disk-offline')!
    expect(waitingRetryable.group).toBe('waiting')
    expect(getPendingRenderSpec(waitingRetryable).actions.map(a => a.id)).toEqual(['retry', 'ignore'])

    const unsafeItem = byId.get('task:any-unsafe')!
    expect(unsafeItem.group).toBe('decision')
    expect(getPendingRenderSpec(unsafeItem).tone).toBe('error')
    expect(getPendingRenderSpec(unsafeItem).actions.map(a => a.id)).toEqual(['ignore'])
  })

  it('maps sidebar_nav_enabled with default true and preserves explicit false', () => {
    const omitted = buildEmptyStatusData()
    delete omitted.sidebar_nav_enabled
    expect(mapCirvelStatusToViewModel(omitted, fixedNowMs).sidebarNavEnabled).toBe(true)

    const disabled = buildEmptyStatusData()
    disabled.sidebar_nav_enabled = false
    expect(mapCirvelStatusToViewModel(disabled, fixedNowMs).sidebarNavEnabled).toBe(false)
  })
})

import { describe, expect, it } from 'vitest'

import { buildArrivalSlides } from '@/data/dashboardModel'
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

  it('preserves multi-note kept_notes, derives semantic outcome tags, and maps overview capabilities and kept_items', () => {
    const status = buildMockStatusData('many-pending', fixedNowSec)
    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)

    expect(vm.servers).toEqual([{ name: '客厅 Plex', libraryCount: 4, hasError: false }])
    expect(vm.stats.totalCleanedCount).toBe(28)
    expect(vm.capabilities.transferRefreshEnabled).toBe(true)
    expect(vm.capabilities.cloudDeleteEnabled).toBe(true)
    expect(vm.capabilities.cloudStrmRemoveEnabled).toBe(true)
    expect(vm.releaseLocal.keptItems).toHaveLength(2)

    // 多条跳过原因的未删项必须全部保留在 kept 列表供展开阅读，说明条目为 kind: 'note'，标签为「未删跳过」
    const skipped = vm.activities.find(a => a.id === 'clean:evt-1002b')
    expect(skipped).toBeDefined()
    expect(skipped?.outcomeTag).toEqual({ label: '未删跳过', tone: 'neutral' })
    expect(skipped?.kept).toHaveLength(2)
    expect(skipped?.kept.map(k => ({ kind: k.kind, label: k.label }))).toEqual([
      { kind: 'note', label: '源文件仍被其他硬链接引用，已跳过删除' },
      { kind: 'note', label: '关联种子带有保护标签「H&R」，已保留做种' },
    ])

    const cleaned = vm.activities.find(a => a.id === 'clean:evt-1002')
    expect(cleaned?.outcomeTag).toEqual({ label: '联动清理', tone: 'primary' })
    const released = vm.activities.find(a => a.id === 'release:job-1003')
    expect(released?.outcomeTag).toEqual({ label: '已释放', tone: 'success' })
    const sub = vm.activities.find(a => a.kind === 'subscribe_backfill')
    expect(sub?.outcomeTag).toEqual({ label: '同步订阅进度', tone: 'info' })
    expect(sub?.detailHeading).toBe('已标为订阅已下载')
    expect(sub?.summary).toBe('订阅进度漏记了 Plex 已有的第 1 至 6 集，已补标为已下载')
    expect(sub?.removed).toEqual([
      {
        kind: 'subscribe',
        label: '第 1、2、3、4、5、6 集已补入这张订阅的「已下载」进度',
        meta: '共 6 集',
        reason: '手动下载、后建订阅或外部入库的剧集不会自动记入订阅进度，补标后刷新订阅不再重复下载',
      },
    ])
    const alert = vm.activities.find(a => a.kind === 'server_alert')
    expect(alert?.outcomeTag).toEqual({ label: '运行提醒', tone: 'warning' })
    expect(vm.capabilities.deleteCancelSubscribeEnabled).toBe(true)
    expect(vm.releaseLocal.skipFavorites).toBe(true)
    expect(vm.releaseLocal.skipCollections).toEqual(['4K 珍藏'])
    expect(vm.releaseLocal.availableCollections).toContain('4K 珍藏')
  })

  it('maps connected-empty scenario as healthy connected idle state with zero pending, alerts, and kept items', () => {
    const status = buildMockStatusData('connected-empty', fixedNowSec)
    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)

    expect(vm.connection.connected).toBe(true)
    expect(vm.servers).toEqual([{ name: '客厅 Plex', libraryCount: 4, hasError: false }])
    expect(vm.serverNotices).toEqual([])
    expect(vm.pendingItems).toEqual([])
    expect(vm.activities).toEqual([])
    expect(vm.newArrivals).toEqual([])
    expect(vm.keptLocalCount).toBe(0)
    expect(vm.releaseLocal.enabled).toBe(true)
    expect(vm.releaseLocal.confirmed).toBe(true)
    expect(vm.releaseLocal.availableCollections.length).toBeGreaterThan(0)
  })

  it('deduplicates newArrivals across dual local/STRM library_new events for the same work and inherits missing backdrop', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.recent_activities = [
      {
        activity_id: 'ingest:strm-lib',
        kind: 'library_new',
        title: '封神第一部：朝歌风云',
        year: 2023,
        media_type: 'movie',
        poster: null,
        backdrop: null,
        item_count: 1,
        summary: '已入库（4K · STRM）',
        deleted_files: [],
        removed_torrents: [],
        kept_torrents: [],
        kept_notes: [],
        removed_dirs: [],
        deleted_history_count: 0,
        freed_bytes: 0,
        completed_at: fixedNowSec - 60,
      },
      {
        activity_id: 'ingest:local-lib',
        kind: 'library_new',
        title: '封神第一部：朝歌风云',
        year: 2023,
        media_type: 'movie',
        poster: null,
        backdrop: 'https://image.tmdb.org/t/p/w500/fengshen.jpg',
        item_count: 1,
        summary: '已入库（4K · HDR10）',
        deleted_files: [],
        removed_torrents: [],
        kept_torrents: [],
        kept_notes: [],
        removed_dirs: [],
        deleted_history_count: 0,
        freed_bytes: 0,
        completed_at: fixedNowSec - 180,
      },
    ]
    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    expect(vm.newArrivals).toHaveLength(1)
    expect(vm.newArrivals[0].id).toBe('ingest:strm-lib')
    expect(vm.newArrivals[0].stageBackdropUrl).toBe('https://image.tmdb.org/t/p/w1280/fengshen.jpg')
  })

  it('distinguishes kept_torrents as kind kept and kept_notes as kind note, retaining path notes when summary is concise', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex' }]
    status.recent_activities = [
      {
        activity_id: 'req:kept-and-note',
        kind: 'plex_delete',
        title: '双轨测试',
        year: 2025,
        media_type: 'tv',
        poster: null,
        item_count: 2,
        summary: '删除 1 个本地文件，保留 1 个种子（还剩 S01E02.mkv），网盘对应目录下未找到视频文件',
        deleted_files: [
          {
            name: 'S01E01.mkv',
            path: '/downloads/Show/S01E01.mkv',
            storage: 'local',
            size: 1024,
            freed_size: 1024,
          },
        ],
        removed_torrents: [],
        kept_torrents: [{ name: 'Show.S01', downloader: 'qBittorrent', hash: 'h1', reason: '还剩 S01E02.mkv' }],
        kept_notes: [
          '在「115网盘」目录「/cloud/tv/Show/Season 01」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）',
        ],
        removed_dirs: [],
        deleted_history_count: 0,
        freed_bytes: 1024,
        completed_at: fixedNowSec - 60,
      },
      {
        activity_id: 'req:single-cloud-miss',
        kind: 'cloud_delete',
        title: '单条网盘未命中',
        year: 2024,
        media_type: 'movie',
        poster: null,
        item_count: 1,
        summary: '网盘对应目录下未找到视频文件，未改动网盘',
        deleted_files: [],
        removed_torrents: [],
        kept_torrents: [],
        kept_notes: [
          '在「115网盘」目录「/cloud/movies/Film (2024)」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）',
        ],
        removed_dirs: [],
        deleted_history_count: 0,
        freed_bytes: 0,
        completed_at: fixedNowSec - 120,
      },
    ]

    const vm = mapCirvelStatusToViewModel(status, fixedNowMs)
    const mixed = vm.activities.find(a => a.id === 'req:kept-and-note')!
    expect(mixed.kept).toEqual([
      { kind: 'kept', label: 'Show.S01（qBittorrent）', reason: '还剩 S01E02.mkv' },
      {
        kind: 'note',
        label:
          '在「115网盘」目录「/cloud/tv/Show/Season 01」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）',
      },
    ])

    const singleMiss = vm.activities.find(a => a.id === 'req:single-cloud-miss')!
    expect(singleMiss.kept).toEqual([
      {
        kind: 'note',
        label:
          '在「115网盘」目录「/cloud/movies/Film (2024)」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）',
      },
    ])
  })

  it('maps summary posters through formatProxiedMediaUrl into NewArrivalItem and DashboardArrivalSlide while keeping batch timeline visualKind', () => {
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.recent_activities = [
      {
        activity_id: 'ingest:sum-batch',
        kind: 'library_new',
        title: '新增 12 部影视',
        year: null,
        media_type: null,
        poster: null,
        backdrop: null,
        posters: [
          'https://image.tmdb.org/t/p/w500/p1.jpg',
          'https://image.tmdb.org/t/p/w500/p2.jpg',
          'https://image.tmdb.org/t/p/w500/p2.jpg',
          'https://image.tmdb.org/t/p/w500/p3.jpg',
          'https://image.tmdb.org/t/p/w500/p4.jpg',
          'https://image.tmdb.org/t/p/w500/p5.jpg',
        ],
        item_count: 12,
        summary: '电影 8 部，电视剧 4 部',
        deleted_files: [],
        removed_torrents: [],
        kept_torrents: [],
        kept_notes: [],
        removed_dirs: [],
        deleted_history_count: 0,
        freed_bytes: 0,
        completed_at: fixedNowSec - 60,
      },
    ]

    const vmNoCache = mapCirvelStatusToViewModel(status, fixedNowMs, false)
    expect(vmNoCache.newArrivals).toHaveLength(1)
    expect(vmNoCache.newArrivals[0].collagePosters).toEqual([
      {
        primary: 'https://image.tmdb.org/t/p/w300/p1.jpg',
        fallback: '/api/v1/system/cache/image?url=https%3A%2F%2Fimage.tmdb.org%2Ft%2Fp%2Fw300%2Fp1.jpg',
      },
      {
        primary: 'https://image.tmdb.org/t/p/w300/p2.jpg',
        fallback: '/api/v1/system/cache/image?url=https%3A%2F%2Fimage.tmdb.org%2Ft%2Fp%2Fw300%2Fp2.jpg',
      },
      {
        primary: 'https://image.tmdb.org/t/p/w300/p3.jpg',
        fallback: '/api/v1/system/cache/image?url=https%3A%2F%2Fimage.tmdb.org%2Ft%2Fp%2Fw300%2Fp3.jpg',
      },
      {
        primary: 'https://image.tmdb.org/t/p/w300/p4.jpg',
        fallback: '/api/v1/system/cache/image?url=https%3A%2F%2Fimage.tmdb.org%2Ft%2Fp%2Fw300%2Fp4.jpg',
      },
    ])
    // 时间线 40px 汇总卡片保持 visualKind='batch' 不变
    expect(vmNoCache.activities[0].visualKind).toBe('batch')
    expect(vmNoCache.activities[0].batchCount).toBe(12)

    const vmCached = mapCirvelStatusToViewModel(status, fixedNowMs, true)
    expect(vmCached.newArrivals[0].collagePosters?.[0]).toEqual({
      primary: '/api/v1/system/cache/image?url=https%3A%2F%2Fimage.tmdb.org%2Ft%2Fp%2Fw300%2Fp1.jpg',
      fallback: 'https://image.tmdb.org/t/p/w300/p1.jpg',
    })

    const slides = buildArrivalSlides(vmCached, null, 5)
    expect(slides).toHaveLength(1)
    expect(slides[0].collagePosters).toEqual(vmCached.newArrivals[0].collagePosters)
  })
})

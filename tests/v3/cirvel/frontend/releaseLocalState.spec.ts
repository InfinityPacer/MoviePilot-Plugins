import { describe, expect, it, vi } from 'vitest'

import {
  applyReadyPreview,
  buildReleasePreviewSelection,
  canKeepConfirmedOnSave,
  createEmptyPreviewSnapshot,
  executeReleaseConfirmFlow,
  filterReleaseRows,
  isBuildingPreview,
  isWorkLevelTvKeptItem,
  needsReleaseConfirmation,
  removeGroupsFromPreview,
} from '@/data/releaseLocalState'
import type { ReleasePreviewBuildingResponse, ReleasePreviewReadyResponse } from '@/types/cirvel'

import { buildMockReleasePreview } from './fixtures/mockScenarios'

describe('releaseLocalState', () => {
  it('determines when confirmation is required across enable, days, and include_unseeded transitions', () => {
    expect(
      needsReleaseConfirmation({
        enabled: false,
        confirmed: false,
        confirmedMinDays: null,
        draftMinDays: 7,
        confirmedIncludeUnseeded: false,
        draftIncludeUnseeded: false,
      }),
    ).toBe(false)
    expect(
      needsReleaseConfirmation({
        enabled: true,
        confirmed: false,
        confirmedMinDays: null,
        draftMinDays: 7,
        confirmedIncludeUnseeded: false,
        draftIncludeUnseeded: false,
      }),
    ).toBe(true)
    expect(
      needsReleaseConfirmation({
        enabled: true,
        confirmed: true,
        confirmedMinDays: 7,
        draftMinDays: 7,
        confirmedIncludeUnseeded: false,
        draftIncludeUnseeded: false,
      }),
    ).toBe(false)
    expect(
      needsReleaseConfirmation({
        enabled: true,
        confirmed: true,
        confirmedMinDays: 7,
        draftMinDays: 14,
        confirmedIncludeUnseeded: false,
        draftIncludeUnseeded: false,
      }),
    ).toBe(false)
    expect(
      needsReleaseConfirmation({
        enabled: true,
        confirmed: true,
        confirmedMinDays: 7,
        draftMinDays: 3,
        confirmedIncludeUnseeded: false,
        draftIncludeUnseeded: false,
      }),
    ).toBe(true)
    // 扩大范围纳入无种本地文件必须重新预览确认；收窄范围则不必重新确认
    expect(
      needsReleaseConfirmation({
        enabled: true,
        confirmed: true,
        confirmedMinDays: 7,
        draftMinDays: 7,
        confirmedIncludeUnseeded: false,
        draftIncludeUnseeded: true,
      }),
    ).toBe(true)
    expect(
      needsReleaseConfirmation({
        enabled: true,
        confirmed: true,
        confirmedMinDays: 7,
        draftMinDays: 7,
        confirmedIncludeUnseeded: true,
        draftIncludeUnseeded: false,
      }),
    ).toBe(false)
  })

  it('mirrors backend PUT confirmation linkage rules including include_unseeded scope expansion', () => {
    expect(
      canKeepConfirmedOnSave({
        enabled: false,
        confirmed: true,
        confirmedMinDays: 7,
        nextMinDays: 7,
        confirmedIncludeUnseeded: false,
        nextIncludeUnseeded: false,
      }),
    ).toBe(false)
    expect(
      canKeepConfirmedOnSave({
        enabled: true,
        confirmed: true,
        confirmedMinDays: 7,
        nextMinDays: 5,
        confirmedIncludeUnseeded: false,
        nextIncludeUnseeded: false,
      }),
    ).toBe(false)
    expect(
      canKeepConfirmedOnSave({
        enabled: true,
        confirmed: true,
        confirmedMinDays: 7,
        nextMinDays: 7,
        confirmedIncludeUnseeded: false,
        nextIncludeUnseeded: true,
      }),
    ).toBe(false)
    expect(
      canKeepConfirmedOnSave({
        enabled: true,
        confirmed: true,
        confirmedMinDays: 7,
        nextMinDays: 7,
        confirmedIncludeUnseeded: true,
        nextIncludeUnseeded: false,
      }),
    ).toBe(true)
    expect(
      canKeepConfirmedOnSave({
        enabled: true,
        confirmed: true,
        confirmedMinDays: 7,
        nextMinDays: 10,
        confirmedIncludeUnseeded: false,
        nextIncludeUnseeded: false,
      }),
    ).toBe(true)
  })

  it('handles building -> ready -> paginated append without duplicating unit keys', () => {
    const building: ReleasePreviewBuildingResponse = { state: 'building', scanned: 120, total: 500 }
    expect(isBuildingPreview(building)).toBe(true)

    const page1: ReleasePreviewReadyResponse = {
      state: 'ready',
      min_seeding_days: 7,
      include_unseeded: true,
      total_groups: 2,
      total_estimated_freed_bytes: 50_000,
      groups: [
        {
          group_id: 'g1',
          unit_keys: ['u1'],
          title: '片一',
          year: 2024,
          media_type: 'movie',
          item_count: 1,
          estimated_freed_bytes: 20_000,
          seeding_days: 10,
          torrent_names: [],
        },
      ],
      seeding_groups: [
        {
          group_id: 's1',
          unit_keys: ['s1'],
          title: '还在做种',
          year: 2025,
          media_type: 'movie',
          item_count: 1,
          estimated_freed_bytes: 10_000,
          seeding_days: 2,
          torrent_names: ['t1'],
        },
      ],
      next_cursor: 'cur-2',
    }

    const snap1 = applyReadyPreview(createEmptyPreviewSnapshot(), page1, false, {
      protectedTagsSig: 'H&R,保种',
      includeUnseeded: true,
    })
    expect(snap1.phase).toBe('ready')
    expect(snap1.protectedTagsSig).toBe('H&R,保种')
    expect(snap1.includeUnseeded).toBe(true)
    expect(snap1.groups).toHaveLength(1)
    expect(snap1.seedingGroups).toHaveLength(1)
    expect(snap1.seedingGroups[0].unit_keys).toEqual(['s1'])
    expect(snap1.nextCursor).toBe('cur-2')

    const page2: ReleasePreviewReadyResponse = {
      ...page1,
      groups: [
        page1.groups[0],
        {
          group_id: 'g2',
          unit_keys: ['u2'],
          title: '片二',
          year: 2025,
          media_type: 'movie',
          item_count: 1,
          estimated_freed_bytes: 30_000,
          seeding_days: null,
          torrent_names: [],
        },
      ],
      next_cursor: null,
    }

    const snap2 = applyReadyPreview(snap1, page2, true)
    expect(snap2.groups.flatMap(g => g.unit_keys)).toEqual(['u1', 'u2'])
    expect(snap2.seedingGroups.map(g => g.group_id)).toEqual(['s1'])
    expect(snap2.nextCursor).toBeNull()

    // 下一页省略 seeding_groups 时保留上一页的仍在做种列表
    const page3WithoutSeeding: ReleasePreviewReadyResponse = {
      ...page2,
      seeding_groups: undefined,
    }
    const snap3 = applyReadyPreview(snap2, page3WithoutSeeding, true)
    expect(snap3.seedingGroups.map(g => g.group_id)).toEqual(['s1'])
  })

  it('combines ready and seeding rows while excluding seeding groups from ready count and bytes', () => {
    const snap = applyReadyPreview(
      createEmptyPreviewSnapshot(),
      {
        state: 'ready',
        min_seeding_days: 7,
        include_unseeded: false,
        total_groups: 5,
        total_estimated_freed_bytes: 100_000,
        groups: [
          {
            group_id: 'r1',
            unit_keys: ['u1'],
            title: '可执行一',
            year: 2024,
            media_type: 'movie',
            item_count: 1,
            estimated_freed_bytes: 20_000,
            seeding_days: 10,
            torrent_names: ['t1'],
          },
          {
            group_id: 'r2',
            unit_keys: ['u2-1', 'u2-2'],
            title: '可执行二',
            year: 2024,
            media_type: 'tv',
            item_count: 2,
            estimated_freed_bytes: 30_000,
            seeding_days: 9,
            torrent_names: ['t2'],
          },
        ],
        seeding_groups: [
          {
            group_id: 's1',
            unit_keys: ['s1-1', 's1-2', 's1-3'],
            title: '做种中剧集',
            year: 2025,
            media_type: 'tv',
            item_count: 3,
            estimated_freed_bytes: 80_000,
            seeding_days: 2,
            torrent_names: ['ts1'],
          },
        ],
        next_cursor: '2',
      },
      false,
    )

    const initial = buildReleasePreviewSelection(snap, [])
    expect(initial.rows.map(r => [r.group.group_id, r.seeding])).toEqual([
      ['r1', false],
      ['r2', false],
      ['s1', true],
    ])
    expect(initial.effectiveReadyCount).toBe(5)
    expect(initial.effectiveReadyBytes).toBe(100_000)
    expect(initial.activeSeedingCount).toBe(1)
    expect(initial.excludedCount).toBe(0)

    // 提前保留仍在做种的整季包，不影响当前可执行计数与预计容量
    const keepSeeding = buildReleasePreviewSelection(snap, ['s1-1', 's1-2', 's1-3'])
    expect(keepSeeding.rows.map(r => r.group.group_id)).toEqual(['r1', 'r2'])
    expect(keepSeeding.effectiveReadyCount).toBe(5)
    expect(keepSeeding.effectiveReadyBytes).toBe(100_000)
    expect(keepSeeding.activeSeedingCount).toBe(0)
    expect(keepSeeding.excludedCount).toBe(1)

    // 全部已加载项与做种项都保留后，仍准确扣减可执行计数与容量，并计入未在当前快照中的保留键
    const keepAllLoaded = buildReleasePreviewSelection(snap, ['u1', 'u2-1', 'u2-2', 's1-1', 's1-2', 's1-3', 'other'])
    expect(keepAllLoaded.rows).toHaveLength(0)
    expect(keepAllLoaded.effectiveReadyCount).toBe(3)
    expect(keepAllLoaded.effectiveReadyBytes).toBe(50_000)
    expect(keepAllLoaded.excludedCount).toBe(4)
  })

  it('saves before confirming and always passes min_seeding_days and include_unseeded', async () => {
    const order: string[] = []
    const saveBeforeConfirm = vi.fn(async () => {
      order.push('save')
      return { ok: true }
    })
    const confirmRelease = vi.fn(async () => {
      order.push('confirm')
      return {
        ok: true as const,
        message: '已确认',
        data: {
          enabled: true,
          confirmed: true,
          confirmed_min_days: 10,
          min_seeding_days: 10,
          include_unseeded: true,
          kept_local_count: 1,
        },
      }
    })

    const outcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 10,
        previewMinDays: 10,
        includeUnseeded: true,
        previewIncludeUnseeded: true,
        keepLocalUnitKeys: ['movie:tmdb:1'],
        needsSave: true,
      },
      { saveBeforeConfirm, confirmRelease },
    )

    expect(outcome.ok).toBe(true)
    expect(order).toEqual(['save', 'confirm'])
    expect(confirmRelease).toHaveBeenCalledWith({
      min_seeding_days: 10,
      include_unseeded: true,
      keep_local_unit_keys: ['movie:tmdb:1'],
    })
  })

  it('surfaces 409 conflict and structured 401 admin_required without guessing from prose', async () => {
    const conflictOutcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 7,
        previewMinDays: 7,
        includeUnseeded: false,
        previewIncludeUnseeded: false,
        keepLocalUnitKeys: [],
        needsSave: false,
      },
      {
        saveBeforeConfirm: vi.fn(async () => ({ ok: true })),
        confirmRelease: vi.fn(async () => ({ ok: false as const, data: null, message: 'mismatch', status: 409 })),
      },
    )
    expect(conflictOutcome.ok).toBe(false)
    expect(conflictOutcome.conflict).toBe(true)
    expect(conflictOutcome.message).toContain('重新预览')

    const adminOutcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 7,
        previewMinDays: 7,
        includeUnseeded: false,
        previewIncludeUnseeded: false,
        keepLocalUnitKeys: [],
        needsSave: false,
      },
      {
        saveBeforeConfirm: vi.fn(async () => ({ ok: true })),
        confirmRelease: vi.fn(async () => ({
          ok: false as const,
          data: null,
          message: 'admin_required',
          status: 401,
          code: 'admin_required',
        })),
      },
    )
    expect(adminOutcome.ok).toBe(false)
    expect(adminOutcome.adminRequired).toBe(true)
    expect(adminOutcome.message).toContain('管理员令牌')

    // 纯中文提示无结构化 401/admin_required 错误码时不猜测状态，原样展示后端消息
    const plainProseOutcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 7,
        previewMinDays: 7,
        includeUnseeded: false,
        previewIncludeUnseeded: false,
        keepLocalUnitKeys: [],
        needsSave: false,
      },
      {
        saveBeforeConfirm: vi.fn(async () => ({ ok: true })),
        confirmRelease: vi.fn(async () => ({
          ok: false as const,
          data: null,
          message: '请使用管理员令牌访问 Plex',
        })),
      },
    )
    expect(plainProseOutcome.ok).toBe(false)
    expect(plainProseOutcome.adminRequired).toBeUndefined()
    expect(plainProseOutcome.message).toBe('请使用管理员令牌访问 Plex')
  })

  it('aborts confirm when preview days or include_unseeded do not match current draft', async () => {
    const confirmRelease = vi.fn()
    const daysOutcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 5,
        previewMinDays: 7,
        includeUnseeded: false,
        previewIncludeUnseeded: false,
        keepLocalUnitKeys: [],
        needsSave: false,
      },
      { saveBeforeConfirm: vi.fn(async () => ({ ok: true })), confirmRelease },
    )
    expect(daysOutcome.ok).toBe(false)
    expect(daysOutcome.conflict).toBe(true)

    const scopeOutcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 7,
        previewMinDays: 7,
        includeUnseeded: true,
        previewIncludeUnseeded: false,
        keepLocalUnitKeys: [],
        needsSave: true,
      },
      { saveBeforeConfirm: vi.fn(async () => ({ ok: true })), confirmRelease },
    )
    expect(scopeOutcome.ok).toBe(false)
    expect(scopeOutcome.conflict).toBe(true)
    expect(scopeOutcome.message).toContain('释放范围已改动')
    expect(confirmRelease).not.toHaveBeenCalled()
  })

  it('aborts confirm before saving when protected tags changed after ready preview', async () => {
    const saveBeforeConfirm = vi.fn(async () => ({ ok: true }))
    const confirmRelease = vi.fn()
    const outcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 7,
        previewMinDays: 7,
        includeUnseeded: false,
        previewIncludeUnseeded: false,
        protectedTagsSig: 'H&R,保种',
        previewProtectedTagsSig: 'H&R',
        keepLocalUnitKeys: [],
        needsSave: true,
      },
      { saveBeforeConfirm, confirmRelease },
    )
    expect(outcome.ok).toBe(false)
    expect(outcome.conflict).toBe(true)
    expect(outcome.message).toContain('保护标签已改动')
    expect(saveBeforeConfirm).not.toHaveBeenCalled()
    expect(confirmRelease).not.toHaveBeenCalled()
  })

  it('allows confirm when empty protected tags match the preview signature', async () => {
    const confirmRelease = vi.fn(async () => ({
      ok: true as const,
      message: '已确认',
      data: {
        enabled: true,
        confirmed: true,
        confirmed_min_days: 7,
        min_seeding_days: 7,
        include_unseeded: false,
        kept_local_count: 0,
      },
    }))
    const outcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 7,
        previewMinDays: 7,
        includeUnseeded: false,
        previewIncludeUnseeded: false,
        protectedTagsSig: '',
        previewProtectedTagsSig: '',
        keepLocalUnitKeys: [],
        needsSave: false,
      },
      { saveBeforeConfirm: vi.fn(async () => ({ ok: true })), confirmRelease },
    )
    expect(outcome.ok).toBe(true)
    expect(confirmRelease).toHaveBeenCalledTimes(1)
  })

  it('filters preview rows by title, year, torrent name, or file path and removes immediately kept groups cleanly', () => {
    const snap = applyReadyPreview(
      createEmptyPreviewSnapshot(),
      {
        state: 'ready',
        min_seeding_days: 7,
        include_unseeded: false,
        total_groups: 3,
        total_estimated_freed_bytes: 60_000,
        groups: [
          {
            group_id: 'g1',
            unit_keys: ['u1'],
            title: '静默轨道',
            year: 2025,
            media_type: 'movie',
            item_count: 1,
            estimated_freed_bytes: 20_000,
            seeding_days: 10,
            torrent_names: ['Silent.Orbit.2025.REMUX'],
            files: ['/media/movies/Silent.Orbit.mkv'],
          },
          {
            group_id: 'g2',
            unit_keys: ['u2'],
            title: '冬日灯塔',
            year: 2023,
            media_type: 'movie',
            item_count: 1,
            estimated_freed_bytes: 15_000,
            seeding_days: 9,
            torrent_names: ['Winter.Lantern.2023'],
            files: ['/media/movies/Winter.Lantern.2023.mkv'],
          },
        ],
        seeding_groups: [
          {
            group_id: 's1',
            unit_keys: ['s1-e1', 's1-e2'],
            title: '北岸气象站 第 1 季',
            year: 2024,
            media_type: 'tv',
            item_count: 2,
            estimated_freed_bytes: 30_000,
            seeding_days: 2,
            torrent_names: ['North.Coast.S01'],
          },
        ],
        next_cursor: 'page-2',
      },
      false,
    )

    const rows = buildReleasePreviewSelection(snap, []).rows
    expect(filterReleaseRows(rows, '静默').map(r => r.group.group_id)).toEqual(['g1'])
    expect(filterReleaseRows(rows, '2023').map(r => r.group.group_id)).toEqual(['g2'])
    expect(filterReleaseRows(rows, 'north.coast').map(r => r.group.group_id)).toEqual(['s1'])
    expect(filterReleaseRows(rows, 'Silent.Orbit.mkv').map(r => r.group.group_id)).toEqual(['g1'])
    expect(filterReleaseRows(rows, '不存在的片名')).toHaveLength(0)

    const afterKeepReady = removeGroupsFromPreview(snap, ['u1'])
    expect(afterKeepReady.groups.map(g => g.group_id)).toEqual(['g2'])
    expect(afterKeepReady.totalGroups).toBe(2)
    expect(afterKeepReady.totalEstimatedFreedBytes).toBe(40_000)

    const afterKeepSeeding = removeGroupsFromPreview(afterKeepReady, ['s1-e1', 's1-e2'])
    expect(afterKeepSeeding.seedingGroups).toHaveLength(0)
    expect(afterKeepSeeding.totalGroups).toBe(2)
    expect(afterKeepSeeding.totalEstimatedFreedBytes).toBe(40_000)
  })

  it('tracks skipFavorites/skipCollections staleness, forwards them on confirm (C-3), and strips work-level TV groups', async () => {
    const snap = applyReadyPreview(createEmptyPreviewSnapshot(), buildMockReleasePreview(7, false), false, {
      skipFavorites: false,
      skipCollectionsSig: '[]',
    })
    expect([snap.skipFavorites, snap.skipCollectionsSig]).toEqual([false, '[]'])
    const stripped = removeGroupsFromPreview(snap, ['tv:tmdb:890103'])
    expect(stripped.groups.some(g => g.group_id === 'tv:tmdb:890103:s1')).toBe(false)
    const mk = (unit_keys: string[]) => ({ title: '剧', media_type: 'tv' as const, item_count: 1, unit_keys })
    expect(isWorkLevelTvKeptItem(mk(['tv:themoviedb:1396']))).toBe(true)
    expect(isWorkLevelTvKeptItem(mk(['plex:show:srv1:900']))).toBe(true)
    expect(isWorkLevelTvKeptItem(mk(['tv:themoviedb:1396:S01:E01']))).toBe(false)

    const base = {
      minSeedingDays: 7,
      previewMinDays: 7,
      includeUnseeded: false,
      previewIncludeUnseeded: false,
      keepLocalUnitKeys: [] as string[],
      needsSave: false,
    }
    const okData = { enabled: true, confirmed: true, min_seeding_days: 7, kept_local_count: 0 }
    const confirmRelease = vi.fn(async () => ({ ok: true as const, message: '已确认', data: okData }))
    const deps = { saveBeforeConfirm: vi.fn(async () => ({ ok: true })), confirmRelease }
    const run = (ov: Record<string, unknown>) => executeReleaseConfirmFlow({ ...base, ...ov }, deps)
    const c1 = await run({ skipFavorites: true, previewSkipFavorites: false, needsSave: true })
    const c2 = await run({ skipCollectionsSig: '["4k 珍藏"]', previewSkipCollectionsSig: '[]', needsSave: true })
    expect([c1.conflict, c2.conflict, confirmRelease.mock.calls.length]).toEqual([true, true, 0])

    const sig = '["4k 珍藏","经典必留"]'
    const cols = ['4K 珍藏', '经典必留']
    const res = await run({
      skipFavorites: true,
      previewSkipFavorites: true,
      skipCollections: cols,
      skipCollectionsSig: sig,
      previewSkipCollectionsSig: sig,
    })
    expect(res.ok).toBe(true)
    expect(confirmRelease).toHaveBeenCalledWith({
      min_seeding_days: 7,
      include_unseeded: false,
      skip_favorites: true,
      skip_collections: cols,
    })

    // 放宽跳过收藏/移除已确认合集须重新确认且保存时重置确认；收窄或仅大小写差异保持已确认
    const cfBase = {
      enabled: true,
      confirmed: true,
      confirmedMinDays: 7,
      draftMinDays: 7,
      confirmedIncludeUnseeded: false,
      draftIncludeUnseeded: false,
    }
    expect(needsReleaseConfirmation({ ...cfBase, confirmedSkipFavorites: true, draftSkipFavorites: false })).toBe(true)
    expect(needsReleaseConfirmation({ ...cfBase, confirmedSkipFavorites: false, draftSkipFavorites: true })).toBe(false)
    expect(
      needsReleaseConfirmation({ ...cfBase, confirmedSkipCollections: ['4K 珍藏'], draftSkipCollections: [] }),
    ).toBe(true)
    expect(
      needsReleaseConfirmation({
        ...cfBase,
        confirmedSkipCollections: ['4K 珍藏'],
        draftSkipCollections: [' 4k 珍藏 ', '经典必留'],
      }),
    ).toBe(false)

    const svBase = {
      enabled: true,
      confirmed: true,
      confirmedMinDays: 7,
      nextMinDays: 7,
      confirmedIncludeUnseeded: false,
      nextIncludeUnseeded: false,
    }
    expect(canKeepConfirmedOnSave({ ...svBase, confirmedSkipFavorites: true, nextSkipFavorites: false })).toBe(false)
    expect(canKeepConfirmedOnSave({ ...svBase, confirmedSkipFavorites: false, nextSkipFavorites: true })).toBe(true)
    expect(
      canKeepConfirmedOnSave({
        ...svBase,
        confirmedSkipCollections: ['4K 珍藏', '经典必留'],
        nextSkipCollections: ['4K 珍藏'],
      }),
    ).toBe(false)
    expect(
      canKeepConfirmedOnSave({
        ...svBase,
        confirmedSkipCollections: ['4K 珍藏'],
        nextSkipCollections: ['4k 珍藏', '经典必留'],
      }),
    ).toBe(true)
  })
})

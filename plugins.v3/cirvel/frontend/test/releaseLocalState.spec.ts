import { describe, expect, it, vi } from 'vitest'

import {
  applyReadyPreview,
  canKeepConfirmedOnSave,
  createEmptyPreviewSnapshot,
  executeReleaseConfirmFlow,
  isBuildingPreview,
  needsReleaseConfirmation,
} from '@/data/releaseLocalState'
import type { ReleasePreviewBuildingResponse, ReleasePreviewReadyResponse } from '@/types/cirvel'

describe('releaseLocalState', () => {
  it('determines when confirmation is required across enable, lower, and raise transitions', () => {
    expect(
      needsReleaseConfirmation({ enabled: false, confirmed: false, confirmedMinDays: null, draftMinDays: 7 }),
    ).toBe(false)
    expect(needsReleaseConfirmation({ enabled: true, confirmed: false, confirmedMinDays: null, draftMinDays: 7 })).toBe(
      true,
    )
    expect(needsReleaseConfirmation({ enabled: true, confirmed: true, confirmedMinDays: 7, draftMinDays: 7 })).toBe(
      false,
    )
    expect(needsReleaseConfirmation({ enabled: true, confirmed: true, confirmedMinDays: 7, draftMinDays: 14 })).toBe(
      false,
    )
    expect(needsReleaseConfirmation({ enabled: true, confirmed: true, confirmedMinDays: 7, draftMinDays: 3 })).toBe(
      true,
    )
  })

  it('mirrors backend PUT confirmation linkage rules', () => {
    expect(canKeepConfirmedOnSave({ enabled: false, confirmed: true, confirmedMinDays: 7, nextMinDays: 7 })).toBe(false)
    expect(canKeepConfirmedOnSave({ enabled: true, confirmed: true, confirmedMinDays: 7, nextMinDays: 5 })).toBe(false)
    expect(canKeepConfirmedOnSave({ enabled: true, confirmed: true, confirmedMinDays: 7, nextMinDays: 7 })).toBe(true)
    expect(canKeepConfirmedOnSave({ enabled: true, confirmed: true, confirmedMinDays: 7, nextMinDays: 10 })).toBe(true)
  })

  it('handles building -> ready -> paginated append without duplicating unit keys', () => {
    const building: ReleasePreviewBuildingResponse = { state: 'building', scanned: 120, total: 500 }
    expect(isBuildingPreview(building)).toBe(true)

    const page1: ReleasePreviewReadyResponse = {
      state: 'ready',
      min_seeding_days: 7,
      total_groups: 2,
      total_estimated_freed_bytes: 50_000,
      groups: [
        {
          group_id: 'g1',
          unit_key: 'u1',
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

    const snap1 = applyReadyPreview(createEmptyPreviewSnapshot(), page1, false, 'H&R,保种')
    expect(snap1.phase).toBe('ready')
    expect(snap1.protectedTagsSig).toBe('H&R,保种')
    expect(snap1.groups).toHaveLength(1)
    expect(snap1.seedingCount).toBe(1)
    expect(snap1.nextCursor).toBe('cur-2')

    const page2: ReleasePreviewReadyResponse = {
      ...page1,
      groups: [
        page1.groups[0],
        {
          group_id: 'g2',
          unit_key: 'u2',
          title: '片二',
          year: 2025,
          media_type: 'movie',
          item_count: 1,
          estimated_freed_bytes: 30_000,
          seeding_days: 12,
          torrent_names: [],
        },
      ],
      next_cursor: null,
    }

    const snap2 = applyReadyPreview(snap1, page2, true)
    expect(snap2.groups.map(g => g.unit_key)).toEqual(['u1', 'u2'])
    expect(snap2.nextCursor).toBeNull()
  })

  it('saves before confirming and always passes min_seeding_days', async () => {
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
          kept_local_count: 1,
          small_confirm_items: [],
        },
      }
    })

    const outcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 10,
        previewMinDays: 10,
        keepLocalUnitKeys: ['movie:tmdb:1'],
        needsSave: true,
      },
      { saveBeforeConfirm, confirmRelease },
    )

    expect(outcome.ok).toBe(true)
    expect(order).toEqual(['save', 'confirm'])
    expect(confirmRelease).toHaveBeenCalledWith({
      min_seeding_days: 10,
      keep_local_unit_keys: ['movie:tmdb:1'],
    })
  })

  it('surfaces 409 conflict and 401 admin_required explicitly', async () => {
    const conflictOutcome = await executeReleaseConfirmFlow(
      { minSeedingDays: 7, previewMinDays: 7, keepLocalUnitKeys: [], needsSave: false },
      {
        saveBeforeConfirm: vi.fn(async () => ({ ok: true })),
        confirmRelease: vi.fn(async () => ({ ok: false as const, data: null, message: 'mismatch', status: 409 })),
      },
    )
    expect(conflictOutcome.ok).toBe(false)
    expect(conflictOutcome.conflict).toBe(true)
    expect(conflictOutcome.message).toContain('重新预览')

    const adminOutcome = await executeReleaseConfirmFlow(
      { minSeedingDays: 7, previewMinDays: 7, keepLocalUnitKeys: [], needsSave: false },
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

    const cnAdminOutcome = await executeReleaseConfirmFlow(
      { minSeedingDays: 7, previewMinDays: 7, keepLocalUnitKeys: [], needsSave: false },
      {
        saveBeforeConfirm: vi.fn(async () => ({ ok: true })),
        confirmRelease: vi.fn(async () => ({
          ok: false as const,
          data: null,
          message: '请使用管理员令牌访问 Plex',
        })),
      },
    )
    expect(cnAdminOutcome.ok).toBe(false)
    expect(cnAdminOutcome.adminRequired).toBe(true)
  })

  it('aborts confirm when preview days do not match current draft days', async () => {
    const confirmRelease = vi.fn()
    const outcome = await executeReleaseConfirmFlow(
      { minSeedingDays: 5, previewMinDays: 7, keepLocalUnitKeys: [], needsSave: false },
      { saveBeforeConfirm: vi.fn(async () => ({ ok: true })), confirmRelease },
    )
    expect(outcome.ok).toBe(false)
    expect(outcome.conflict).toBe(true)
    expect(confirmRelease).not.toHaveBeenCalled()
  })

  it('aborts confirm before saving when protected tags changed after ready preview', async () => {
    const saveBeforeConfirm = vi.fn(async () => ({ ok: true }))
    const confirmRelease = vi.fn()
    const outcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 7,
        previewMinDays: 7,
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
        kept_local_count: 0,
        small_confirm_items: [],
      },
    }))
    const outcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: 7,
        previewMinDays: 7,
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
})

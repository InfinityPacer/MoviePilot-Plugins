import type { CirvelApiResult } from '@/data/cirvelApi'
import type {
  ReleaseConfirmRequest,
  ReleaseLocalStatus,
  ReleasePreviewGroup,
  ReleasePreviewReadyResponse,
  ReleasePreviewResponse,
} from '@/types/cirvel'

export type ReleasePreviewPhase = 'idle' | 'building' | 'ready' | 'error'

export interface ReleasePreviewSnapshot {
  phase: ReleasePreviewPhase
  scanned: number
  total: number
  minSeedingDays: number | null
  includeUnseeded: boolean | null
  protectedTagsSig: string | null
  groups: ReleasePreviewGroup[]
  seedingCount: number
  totalGroups: number
  totalEstimatedFreedBytes: number
  nextCursor: string | null
  skippedNotes: string[]
  errorMessage: string | null
  isAdminRequired: boolean
}

export const createEmptyPreviewSnapshot = (): ReleasePreviewSnapshot => ({
  phase: 'idle',
  scanned: 0,
  total: 0,
  minSeedingDays: null,
  includeUnseeded: null,
  protectedTagsSig: null,
  groups: [],
  seedingCount: 0,
  totalGroups: 0,
  totalEstimatedFreedBytes: 0,
  nextCursor: null,
  skippedNotes: [],
  errorMessage: null,
  isAdminRequired: false,
})

export const isBuildingPreview = (
  res: ReleasePreviewResponse,
): res is Extract<ReleasePreviewResponse, { state: 'building' }> => res.state === 'building'

export function needsReleaseConfirmation(p: {
  enabled: boolean
  confirmed: boolean
  confirmedMinDays: number | null
  draftMinDays: number
  confirmedIncludeUnseeded: boolean
  draftIncludeUnseeded: boolean
}): boolean {
  if (!p.enabled) return false
  if (!p.confirmed) return true
  if (p.confirmedMinDays !== null && p.draftMinDays < p.confirmedMinDays) return true
  return !p.confirmedIncludeUnseeded && p.draftIncludeUnseeded
}

export function canKeepConfirmedOnSave(p: {
  enabled: boolean
  confirmed: boolean
  confirmedMinDays: number | null
  nextMinDays: number
  confirmedIncludeUnseeded: boolean
  nextIncludeUnseeded: boolean
}): boolean {
  if (!p.enabled || !p.confirmed || p.confirmedMinDays === null) return false
  if (p.nextMinDays < p.confirmedMinDays) return false
  return p.confirmedIncludeUnseeded || !p.nextIncludeUnseeded
}

export const resolveReleaseUnitKey = (item: ReleasePreviewGroup): string => item.unit_key || item.group_id

/** 仅依据结构化 HTTP 状态码与错误码识别非管理员令牌错误。 */
export const isAdminRequiredError = (r: { status?: number; code?: string }): boolean =>
  r.code === 'admin_required' || (r.status === 401 && !r.code)

export function applyReadyPreview(
  current: ReleasePreviewSnapshot,
  data: ReleasePreviewReadyResponse,
  append: boolean,
  options?: { protectedTagsSig?: string | null; includeUnseeded?: boolean | null },
): ReleasePreviewSnapshot {
  const incoming = data.groups ?? []
  const groups = append
    ? [
        ...current.groups,
        ...incoming.filter(
          item => !current.groups.some(prev => resolveReleaseUnitKey(prev) === resolveReleaseUnitKey(item)),
        ),
      ]
    : [...incoming]
  const resolvedIncludeUnseeded =
    data.include_unseeded ??
    (options?.includeUnseeded !== undefined ? options.includeUnseeded : current.includeUnseeded)
  return {
    phase: 'ready',
    scanned: data.total_groups,
    total: data.total_groups,
    minSeedingDays: data.min_seeding_days,
    includeUnseeded: resolvedIncludeUnseeded,
    protectedTagsSig: options?.protectedTagsSig !== undefined ? options.protectedTagsSig : current.protectedTagsSig,
    groups,
    seedingCount: data.seeding_groups?.length ?? 0,
    totalGroups: data.total_groups,
    totalEstimatedFreedBytes: data.total_estimated_freed_bytes,
    nextCursor: data.next_cursor ?? null,
    skippedNotes: data.skipped_notes ?? [],
    errorMessage: null,
    isAdminRequired: false,
  }
}

export interface ReleaseConfirmOutcome {
  ok: boolean
  conflict?: boolean
  adminRequired?: boolean
  status?: ReleaseLocalStatus | null
  message: string
}

/** 确认释放清单状态机：按需先保存再调用 POST /release/confirm（必传 min_seeding_days 与 include_unseeded），处理 409 与 401。 */
export async function executeReleaseConfirmFlow(
  params: {
    minSeedingDays: number
    previewMinDays: number | null
    includeUnseeded: boolean
    previewIncludeUnseeded: boolean | null
    protectedTagsSig?: string | null
    previewProtectedTagsSig?: string | null
    keepLocalUnitKeys: string[]
    needsSave: boolean
  },
  deps: {
    saveBeforeConfirm: () => Promise<{ ok: boolean; message?: string }>
    confirmRelease: (req: ReleaseConfirmRequest) => Promise<CirvelApiResult<ReleaseLocalStatus>>
  },
): Promise<ReleaseConfirmOutcome> {
  if (params.previewMinDays !== null && params.previewMinDays !== params.minSeedingDays) {
    return { ok: false, conflict: true, message: '最少做种天数已改动，请先刷新清单核对后再确认。' }
  }
  if (params.previewIncludeUnseeded !== null && params.previewIncludeUnseeded !== params.includeUnseeded) {
    return { ok: false, conflict: true, message: '释放范围已改动，请先刷新清单核对后再确认。' }
  }
  if (
    params.previewProtectedTagsSig !== undefined &&
    params.previewProtectedTagsSig !== null &&
    params.protectedTagsSig !== undefined &&
    params.protectedTagsSig !== null &&
    params.previewProtectedTagsSig !== params.protectedTagsSig
  ) {
    return { ok: false, conflict: true, message: '保护标签已改动，请先刷新清单核对后再确认。' }
  }
  if (params.needsSave) {
    const saved = await deps.saveBeforeConfirm()
    if (!saved.ok) return { ok: false, message: saved.message || '保存配置失败，请稍后重试。' }
  }
  const req: ReleaseConfirmRequest = {
    min_seeding_days: params.minSeedingDays,
    include_unseeded: params.includeUnseeded,
    ...(params.keepLocalUnitKeys.length > 0 ? { keep_local_unit_keys: [...params.keepLocalUnitKeys] } : {}),
  }
  const res = await deps.confirmRelease(req)
  if (res.ok) return { ok: true, status: res.data, message: res.message || '已确认释放本地清单' }
  if (res.status === 409) {
    return { ok: false, conflict: true, message: '释放条件与已保存配置不一致，请重新预览清单后再确认。' }
  }
  if (isAdminRequiredError(res)) {
    return {
      ok: false,
      adminRequired: true,
      message: 'MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请更换管理员令牌后再试。',
    }
  }
  return { ok: false, message: res.message }
}

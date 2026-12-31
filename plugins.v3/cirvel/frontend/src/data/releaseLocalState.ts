import type { CirvelApiResult } from '@/data/cirvelApi'
import { parseSkipCollections } from '@/data/configModel'
import type {
  ReleaseConfirmRequest,
  ReleaseKeptItem,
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
  skipFavorites: boolean | null
  skipCollectionsSig: string | null
  groups: ReleasePreviewGroup[]
  seedingGroups: ReleasePreviewGroup[]
  totalGroups: number
  totalEstimatedFreedBytes: number
  nextCursor: string | null
  skippedNotes: string[]
  errorMessage: string | null
  isAdminRequired: boolean
}

export interface ReleasePreviewRow {
  group: ReleasePreviewGroup
  seeding: boolean
}

export interface ReleasePreviewSelection {
  rows: ReleasePreviewRow[]
  activeReadyCount: number
  activeSeedingCount: number
  excludedCount: number
  effectiveReadyCount: number
  effectiveReadyBytes: number
}

export const createEmptyPreviewSnapshot = (): ReleasePreviewSnapshot => ({
  phase: 'idle',
  scanned: 0,
  total: 0,
  minSeedingDays: null,
  includeUnseeded: null,
  protectedTagsSig: null,
  skipFavorites: null,
  skipCollectionsSig: null,
  groups: [],
  seedingGroups: [],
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

function hasRemovedConfirmedCollection(
  confirmedCollections: readonly string[] | undefined,
  nextCollections: readonly string[] | undefined,
): boolean {
  const confirmed = parseSkipCollections(confirmedCollections ?? []).map(item => item.toLowerCase())
  if (confirmed.length === 0) return false
  const nextSet = new Set(parseSkipCollections(nextCollections ?? []).map(item => item.toLowerCase()))
  return confirmed.some(col => !nextSet.has(col))
}

export function needsReleaseConfirmation(p: {
  enabled: boolean
  confirmed: boolean
  confirmedMinDays: number | null
  draftMinDays: number
  confirmedIncludeUnseeded: boolean
  draftIncludeUnseeded: boolean
  confirmedSkipFavorites?: boolean
  draftSkipFavorites?: boolean
  confirmedSkipCollections?: readonly string[]
  draftSkipCollections?: readonly string[]
}): boolean {
  if (!p.enabled) return false
  if (!p.confirmed) return true
  if (p.confirmedMinDays !== null && p.draftMinDays < p.confirmedMinDays) return true
  if (!p.confirmedIncludeUnseeded && p.draftIncludeUnseeded) return true
  if (p.confirmedSkipFavorites && !p.draftSkipFavorites) return true
  return hasRemovedConfirmedCollection(p.confirmedSkipCollections, p.draftSkipCollections)
}

export function canKeepConfirmedOnSave(p: {
  enabled: boolean
  confirmed: boolean
  confirmedMinDays: number | null
  nextMinDays: number
  confirmedIncludeUnseeded: boolean
  nextIncludeUnseeded: boolean
  confirmedSkipFavorites?: boolean
  nextSkipFavorites?: boolean
  confirmedSkipCollections?: readonly string[]
  nextSkipCollections?: readonly string[]
}): boolean {
  if (!p.enabled || !p.confirmed || p.confirmedMinDays === null) return false
  if (p.nextMinDays < p.confirmedMinDays) return false
  if (!p.confirmedIncludeUnseeded && p.nextIncludeUnseeded) return false
  if (p.confirmedSkipFavorites && !p.nextSkipFavorites) return false
  return !hasRemovedConfirmedCollection(p.confirmedSkipCollections, p.nextSkipCollections)
}

/** 仅依据结构化 HTTP 状态码与错误码识别非管理员令牌错误。 */
export const isAdminRequiredError = (r: { status?: number; code?: string }): boolean =>
  r.code === 'admin_required' || (r.status === 401 && !r.code)

function mergeUniqueGroups(
  base: readonly ReleasePreviewGroup[],
  incoming: readonly ReleasePreviewGroup[],
): ReleasePreviewGroup[] {
  const seen = new Set(base.map(item => item.group_id))
  const merged = [...base]
  for (const item of incoming) {
    if (seen.has(item.group_id)) continue
    seen.add(item.group_id)
    merged.push(item)
  }
  return merged
}

export function applyReadyPreview(
  current: ReleasePreviewSnapshot,
  data: ReleasePreviewReadyResponse,
  append: boolean,
  options?: {
    protectedTagsSig?: string | null
    includeUnseeded?: boolean | null
    skipFavorites?: boolean | null
    skipCollectionsSig?: string | null
  },
): ReleasePreviewSnapshot {
  const incoming = data.groups ?? []
  const groups = append ? mergeUniqueGroups(current.groups, incoming) : mergeUniqueGroups([], incoming)
  // 后端翻页时每次返回完整 seeding_groups，追加翻页不重复叠加。
  const seedingGroups =
    data.seeding_groups !== undefined
      ? mergeUniqueGroups([], data.seeding_groups)
      : append
        ? [...current.seedingGroups]
        : []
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
    skipFavorites: options?.skipFavorites !== undefined ? options.skipFavorites : current.skipFavorites,
    skipCollectionsSig:
      options?.skipCollectionsSig !== undefined ? options.skipCollectionsSig : current.skipCollectionsSig,
    groups,
    seedingGroups,
    totalGroups: data.total_groups,
    totalEstimatedFreedBytes: data.total_estimated_freed_bytes,
    nextCursor: data.next_cursor ?? null,
    skippedNotes: data.skipped_notes ?? [],
    errorMessage: null,
    isAdminRequired: false,
  }
}

/** 汇总同一虚拟列表的展示行与可执行计数：仍在做种期条目列在下方可提前保留，但不计入当前可执行数量与预计容量。 */
export function buildReleasePreviewSelection(
  snapshot: ReleasePreviewSnapshot,
  keepUnitKeys: readonly string[],
): ReleasePreviewSelection {
  const keepSet = new Set(keepUnitKeys)
  const isExcluded = (item: ReleasePreviewGroup) => keepSet.size > 0 && item.unit_keys.some(key => keepSet.has(key))

  const activeReady: ReleasePreviewGroup[] = []
  const excludedReady: ReleasePreviewGroup[] = []
  for (const group of snapshot.groups) {
    if (isExcluded(group)) excludedReady.push(group)
    else activeReady.push(group)
  }

  const activeSeeding: ReleasePreviewGroup[] = []
  const excludedSeeding: ReleasePreviewGroup[] = []
  for (const group of snapshot.seedingGroups) {
    if (isExcluded(group)) excludedSeeding.push(group)
    else activeSeeding.push(group)
  }

  const rows: ReleasePreviewRow[] = [
    ...activeReady.map(group => ({ group, seeding: false })),
    ...activeSeeding.map(group => ({ group, seeding: true })),
  ]

  // 分页仅拉取前一批时按快照总量扣除用户本次排除项，确保可执行数量与预计腾出容量不含仍在做种部分。
  const loadedReadyBytes = snapshot.groups.reduce((sum, item) => sum + item.estimated_freed_bytes, 0)
  const excludedReadyBytes = excludedReady.reduce((sum, item) => sum + item.estimated_freed_bytes, 0)
  const effectiveReadyCount = Math.max(activeReady.length, snapshot.totalGroups - excludedReady.length)
  const effectiveReadyBytes = Math.max(0, (snapshot.totalEstimatedFreedBytes || loadedReadyBytes) - excludedReadyBytes)

  const matchedKeys = new Set<string>()
  for (const group of [...excludedReady, ...excludedSeeding]) {
    for (const key of group.unit_keys) matchedKeys.add(key)
  }
  let unmatchedKeys = 0
  for (const key of keepSet) {
    if (!matchedKeys.has(key)) unmatchedKeys += 1
  }

  return {
    rows,
    activeReadyCount: activeReady.length,
    activeSeedingCount: activeSeeding.length,
    excludedCount: excludedReady.length + excludedSeeding.length + unmatchedKeys,
    effectiveReadyCount,
    effectiveReadyBytes,
  }
}

/** 按搜索词实时过滤候选列表（匹配片名、年份、种子名与文件路径）。 */
export function filterReleaseRows(rows: readonly ReleasePreviewRow[], query: string): ReleasePreviewRow[] {
  const q = query.trim().toLowerCase()
  if (!q) return [...rows]
  return rows.filter(({ group }) => {
    if (group.title.toLowerCase().includes(q)) return true
    if (group.year !== null && group.year !== undefined && String(group.year).includes(q)) return true
    if (group.torrent_names.some(name => name.toLowerCase().includes(q))) return true
    if (group.files?.some(file => file.toLowerCase().includes(q))) return true
    return false
  })
}

/** 判断保留项是否为整剧作品级键（自动保护全季与后续新入库集）。 */
export function isWorkLevelTvKeptItem(item: ReleaseKeptItem): boolean {
  if (item.media_type !== 'tv') return false
  return item.unit_keys.some(
    key => key.startsWith('plex:show:') || (key.startsWith('tv:') && key.split(':').length === 3),
  )
}

function isWorkTvKey(key: string): boolean {
  return key.startsWith('tv:') && key.split(':').length === 3
}

/** 立即设为保留本地后，从当前预览快照移除对应条目并同步扣减可执行总量与预计容量。 */
export function removeGroupsFromPreview(
  snapshot: ReleasePreviewSnapshot,
  removedUnitKeys: readonly string[],
): ReleasePreviewSnapshot {
  const keySet = new Set(removedUnitKeys)
  if (keySet.size === 0) return snapshot
  const workTvPrefixes = removedUnitKeys.filter(isWorkTvKey).map(key => `${key}:`)
  const matches = (group: ReleasePreviewGroup) =>
    group.unit_keys.some(key => keySet.has(key) || workTvPrefixes.some(prefix => key.startsWith(prefix)))

  let removedReadyCount = 0
  let removedReadyBytes = 0
  const nextGroups: ReleasePreviewGroup[] = []
  for (const group of snapshot.groups) {
    if (matches(group)) {
      removedReadyCount += 1
      removedReadyBytes += group.estimated_freed_bytes
    } else {
      nextGroups.push(group)
    }
  }
  const nextSeeding = snapshot.seedingGroups.filter(group => !matches(group))
  const nextTotalGroups = Math.max(nextGroups.length, snapshot.totalGroups - removedReadyCount)
  const loadedReadyBytes = nextGroups.reduce((sum, g) => sum + g.estimated_freed_bytes, 0)
  const nextTotalBytes = Math.max(loadedReadyBytes, snapshot.totalEstimatedFreedBytes - removedReadyBytes)

  return {
    ...snapshot,
    groups: nextGroups,
    seedingGroups: nextSeeding,
    totalGroups: nextTotalGroups,
    totalEstimatedFreedBytes: nextTotalBytes,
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
    skipFavorites?: boolean | null
    previewSkipFavorites?: boolean | null
    skipCollections?: string[]
    skipCollectionsSig?: string | null
    previewSkipCollectionsSig?: string | null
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
  if (
    params.previewSkipFavorites !== undefined &&
    params.previewSkipFavorites !== null &&
    params.skipFavorites !== undefined &&
    params.skipFavorites !== null &&
    params.previewSkipFavorites !== params.skipFavorites
  ) {
    return { ok: false, conflict: true, message: '跳过收藏影片已改动，请先刷新清单核对后再确认。' }
  }
  if (
    params.previewSkipCollectionsSig !== undefined &&
    params.previewSkipCollectionsSig !== null &&
    params.skipCollectionsSig !== undefined &&
    params.skipCollectionsSig !== null &&
    params.previewSkipCollectionsSig !== params.skipCollectionsSig
  ) {
    return { ok: false, conflict: true, message: '跳过指定合集已改动，请先刷新清单核对后再确认。' }
  }
  if (params.needsSave) {
    const saved = await deps.saveBeforeConfirm()
    if (!saved.ok) return { ok: false, message: saved.message || '保存配置失败，请稍后重试。' }
  }
  const req: ReleaseConfirmRequest = {
    min_seeding_days: params.minSeedingDays,
    include_unseeded: params.includeUnseeded,
    ...(params.skipFavorites !== undefined && params.skipFavorites !== null
      ? { skip_favorites: Boolean(params.skipFavorites) }
      : {}),
    ...(params.skipCollections !== undefined ? { skip_collections: [...params.skipCollections] } : {}),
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

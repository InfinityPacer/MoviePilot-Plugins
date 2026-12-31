<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'

import type { CirvelApiClient } from '@/data/cirvelApi'
import { cloudMappingsSignature } from '@/data/configModel'
import { ensureSentencePeriod, formatBytes } from '@/data/formatters'
import { splitBreakablePath } from '@/data/pendingMeta'
import type {
  CloudMappingCandidatesData,
  CloudMappingPreviewData,
  CloudMappingPreviewItem,
  CloudPathMappingInput,
  HostToast,
  PlexDirectoryCandidate,
} from '@/types/cirvel'

interface EditableRow {
  rowId: string
  plexPrefix: string
  serverId: string | null
  plexSubdirs: string[]
  plexMenuOpen: boolean
  loadingPlex: boolean
  plexError: string | null
  plexReqSeq: number
  storage: string
  cloudPrefix: string
  cloudSubdirs: string[]
  cloudMenuOpen: boolean
  expandCloudLeafDirs: boolean
  loadingCloud: boolean
  cloudError: string | null
  cloudReqSeq: number
}

interface PlexCommonAncestor {
  serverKey: string
  serverId: string | null
  serverName: string
  path: string
  libraryCount: number
  libraryTitles: string[]
  isStrm: boolean
  allStrm: boolean
}

interface PlexDirectChild {
  path: string
  name: string
  badge?: string
  isStrm: boolean
}

interface GroupedPlexRoot {
  key: string
  serverKey: string
  serverId: string | null
  serverName: string
  path: string
  titles: string[]
  badge: string
  isStrm: boolean
}

const AUX_LEAF_DIR_RE =
  /^(?:season\s*\d+|s\d{1,3}|specials?|sps?|ova|oad|特别篇|bdmv|stream|video_ts|cd\s*\d+|dis[ck]\s*\d+|dvd\s*\d+|extras?)$/i

const props = defineProps<{
  visible: boolean
  mappings: CloudPathMappingInput[]
  baselineSig: string
  api: CirvelApiClient
  toast: HostToast | null
}>()
const emit = defineEmits<{
  'update:mappings': [CloudPathMappingInput[]]
  'validation-change': [
    { hasConfigured: boolean; hasIncomplete: boolean; needsPreview: boolean; missingRequired: boolean },
  ]
}>()

let rowSeq = 0
const candidates = ref<CloudMappingCandidatesData>({
  plex_roots: [],
  plex_subdirs: [],
  plex_error: null,
  storages: [],
  cloud_dirs: [],
  cloud_error: null,
})
const candidatesLoaded = ref(false)
const loadingCandidates = ref(false)
const loadError = ref<string | null>(null)
const rows = ref<EditableRow[]>([])
const previewing = ref(false)
const previews = ref<CloudMappingPreviewData[] | null>(null)
const checkedSig = ref(props.baselineSig)

// 会话内目录列举缓存，避免重复点开同一目录反复请求网盘或 Plex。
const plexSubdirsCache = new Map<string, string[]>()
const cloudDirsCache = new Map<string, string[]>()
const menuListEls = new Map<string, HTMLElement>()

function setMenuListEl(rowId: string, side: 'plex' | 'cloud', target: unknown) {
  const key = `${rowId}:${side}`
  const el =
    target instanceof HTMLElement
      ? target
      : target &&
          typeof target === 'object' &&
          '$el' in target &&
          (target as { $el?: unknown }).$el instanceof HTMLElement
        ? (target as { $el: HTMLElement }).$el
        : null
  if (el) menuListEls.set(key, el)
  else menuListEls.delete(key)
}

function resetMenuScroll(rowId: string, side: 'plex' | 'cloud') {
  void nextTick(() => {
    const el = menuListEls.get(`${rowId}:${side}`)
    if (el) el.scrollTop = 0
  })
}

function normalizePosixPath(raw: string): string {
  const cleaned = raw.trim().replaceAll('\\', '/')
  if (!cleaned) return ''
  const segs = cleaned.split('/').filter(Boolean)
  return segs.length === 0 ? '/' : `/${segs.join('/')}`
}

function splitSegments(p: string): string[] {
  const norm = normalizePosixPath(p)
  if (!norm || norm === '/') return []
  return norm.split('/').filter(Boolean)
}

function pathBasename(p: string): string {
  const segs = splitSegments(p)
  return segs.length > 0 ? segs[segs.length - 1] : '/'
}

function parentPath(p: string): string | null {
  const norm = normalizePosixPath(p)
  if (!norm || norm === '/') return null
  const idx = norm.lastIndexOf('/')
  return idx <= 0 ? '/' : norm.slice(0, idx)
}

function isSameOrUnder(path: string, ancestor: string): boolean {
  const p = normalizePosixPath(path)
  const a = normalizePosixPath(ancestor)
  if (!p || !a) return false
  if (a === '/') return p.startsWith('/')
  return p === a || p.startsWith(`${a}/`)
}

function isStrmRoot(r: PlexDirectoryCandidate): boolean {
  return r.path.toLowerCase().includes('strm') || (r.library_title || '').toLowerCase().includes('strm')
}

function serverKeyOf(r: Pick<PlexDirectoryCandidate, 'server_id' | 'server_name'>): string {
  return r.server_id || r.server_name || ''
}

function libraryIdentity(r: PlexDirectoryCandidate): string {
  return `${serverKeyOf(r)}::${r.library_id || r.library_title || normalizePosixPath(r.path)}`
}

function hasReleaseYearToken(name: string): boolean {
  for (let i = 0; i <= name.length - 4; i += 1) {
    const c0 = name.charCodeAt(i)
    const c1 = name.charCodeAt(i + 1)
    const c2 = name.charCodeAt(i + 2)
    const c3 = name.charCodeAt(i + 3)
    const is19Or20 = (c0 === 49 && c1 === 57) || (c0 === 50 && c1 === 48)
    const isDigits = c2 >= 48 && c2 <= 57 && c3 >= 48 && c3 <= 57
    if (!is19Or20 || !isDigits) continue
    const prev = i > 0 ? name.charCodeAt(i - 1) : 0
    const next = i + 4 < name.length ? name.charCodeAt(i + 4) : 0
    const prevDigit = prev >= 48 && prev <= 57
    const nextDigit = next >= 48 && next <= 57
    if (!prevDigit && !nextDigit) return true
  }
  return false
}

/** 识别网盘分类目录下成批的单片/单剧/季文件夹，默认收起以免几百部影片目录刷屏。 */
function isMassMediaLeafList(subdirs: string[]): boolean {
  if (subdirs.length > 24) return true
  if (subdirs.length < 6) return false
  let leafLike = 0
  for (const dir of subdirs) {
    const base = pathBasename(dir)
    if (hasReleaseYearToken(base) || AUX_LEAF_DIR_RE.test(base)) leafLike += 1
  }
  return leafLike * 2 >= subdirs.length
}

const toInputs = (list: EditableRow[]): CloudPathMappingInput[] =>
  list.map(r => ({
    plex_prefix: r.plexPrefix.trim(),
    storage: r.storage.trim(),
    cloud_prefix: r.cloudPrefix.trim(),
    server_id: r.serverId,
  }))

function matchRoot(plexPrefix: string, serverId: string | null): PlexDirectoryCandidate | undefined {
  const norm = normalizePosixPath(plexPrefix)
  if (!norm) return undefined
  return candidates.value.plex_roots
    .filter(r => {
      if (serverId && r.server_id && r.server_id !== serverId) return false
      const rn = normalizePosixPath(r.path)
      return Boolean(rn) && isSameOrUnder(norm, rn)
    })
    .sort((a, b) => normalizePosixPath(b.path).length - normalizePosixPath(a.path).length)[0]
}

function resolveServerIdForPath(plexPrefix: string, currentServerId: string | null): string | null {
  const norm = normalizePosixPath(plexPrefix)
  if (!norm) return currentServerId
  const overlapping = candidates.value.plex_roots.filter(r => {
    const rn = normalizePosixPath(r.path)
    return Boolean(rn) && (isSameOrUnder(norm, rn) || isSameOrUnder(rn, norm))
  })
  if (currentServerId && overlapping.some(r => r.server_id === currentServerId)) return currentServerId
  const serverIds = new Set(overlapping.map(r => r.server_id).filter((id): id is string => Boolean(id)))
  if (serverIds.size === 1) return [...serverIds][0]
  if (serverIds.size > 1) return null
  const allServerIds = new Set(
    candidates.value.plex_roots.map(r => r.server_id).filter((id): id is string => Boolean(id)),
  )
  return allServerIds.size === 1 ? [...allServerIds][0] : currentServerId
}

function makeRow(item: CloudPathMappingInput): EditableRow {
  rowSeq += 1
  const root = matchRoot(item.plex_prefix, item.server_id)
  return {
    rowId: `row-${rowSeq}`,
    plexPrefix: item.plex_prefix,
    serverId: item.server_id ?? root?.server_id ?? resolveServerIdForPath(item.plex_prefix, null),
    plexSubdirs: [],
    plexMenuOpen: false,
    loadingPlex: false,
    plexError: null,
    plexReqSeq: 0,
    storage: item.storage,
    cloudPrefix: item.cloud_prefix,
    cloudSubdirs: [],
    cloudMenuOpen: false,
    expandCloudLeafDirs: false,
    loadingCloud: false,
    cloudError: null,
    cloudReqSeq: 0,
  }
}

function closeAllMenus(except?: { rowId: string; side: 'plex' | 'cloud' }) {
  for (const r of rows.value) {
    if (!except || except.rowId !== r.rowId || except.side !== 'plex') r.plexMenuOpen = false
    if (!except || except.rowId !== r.rowId || except.side !== 'cloud') r.cloudMenuOpen = false
  }
}

/** 仅在用户主动浏览某个已命中的媒体库内部目录时按需请求下级目录。 */
async function loadPlexSubdirs(row: EditableRow, force = false) {
  const norm = normalizePosixPath(row.plexPrefix)
  const root = matchRoot(norm, row.serverId)
  if (!norm || !root) {
    row.plexReqSeq += 1
    row.plexSubdirs = []
    row.plexError = null
    row.loadingPlex = false
    return
  }
  const cacheKey = `${serverKeyOf(root)}::${root.library_id}::${norm}`
  if (!force && plexSubdirsCache.has(cacheKey)) {
    row.plexReqSeq += 1
    row.plexSubdirs = plexSubdirsCache.get(cacheKey) ?? []
    row.plexError = null
    row.loadingPlex = false
    return
  }
  row.plexReqSeq += 1
  const seq = row.plexReqSeq
  row.loadingPlex = true
  row.plexError = null
  try {
    const res = await props.api.getCloudMappingCandidates({
      plex_server: root.server_name || undefined,
      plex_section_id: root.library_id,
      plex_parent: norm,
    })
    if (seq !== row.plexReqSeq) return
    if (res.ok && res.data) {
      if (res.data.plex_error) {
        row.plexError = res.data.plex_error
        row.plexSubdirs = []
      } else {
        row.plexSubdirs = res.data.plex_subdirs
        plexSubdirsCache.set(cacheKey, res.data.plex_subdirs)
      }
    } else if (!res.ok) {
      row.plexError = res.message
      row.plexSubdirs = []
    }
  } finally {
    if (seq === row.plexReqSeq) row.loadingPlex = false
  }
}

/** 仅在用户主动打开网盘目录浮层或在浮层内切换层级时按需列举该目录。 */
async function loadCloudDirs(row: EditableRow, parent?: string, force = false) {
  if (!row.storage) {
    row.cloudReqSeq += 1
    row.cloudSubdirs = []
    row.cloudError = null
    row.loadingCloud = false
    return
  }
  const target = normalizePosixPath(parent ?? row.cloudPrefix) || '/'
  const cacheKey = `${row.storage}::${target}`
  if (!force && cloudDirsCache.has(cacheKey)) {
    row.cloudReqSeq += 1
    row.cloudSubdirs = cloudDirsCache.get(cacheKey) ?? []
    row.cloudError = null
    row.loadingCloud = false
    return
  }
  row.cloudReqSeq += 1
  const seq = row.cloudReqSeq
  row.loadingCloud = true
  row.cloudError = null
  try {
    const res = await props.api.getCloudMappingCandidates({
      storage: row.storage,
      cloud_parent: target,
    })
    if (seq !== row.cloudReqSeq) return
    if (res.ok && res.data) {
      if (res.data.cloud_error) {
        row.cloudError = res.data.cloud_error
        row.cloudSubdirs = []
      } else {
        const dirs = res.data.cloud_dirs.map(d => normalizePosixPath(d.path)).filter(Boolean)
        row.cloudSubdirs = dirs
        cloudDirsCache.set(cacheKey, dirs)
      }
    } else if (!res.ok) {
      row.cloudError = res.message
      row.cloudSubdirs = []
    }
  } finally {
    if (seq === row.cloudReqSeq) row.loadingCloud = false
  }
}

/** 首次打开设置仅拉取无参顶层候选（plex_roots 与 storages），严禁自动并发列举各行网盘目录。 */
async function loadCandidates(force = false) {
  if (loadingCandidates.value || (candidatesLoaded.value && !force)) return
  loadingCandidates.value = true
  loadError.value = null
  if (force) {
    plexSubdirsCache.clear()
    cloudDirsCache.clear()
  }
  try {
    const res = await props.api.getCloudMappingCandidates()
    if (res.ok && res.data) {
      candidates.value = res.data
      candidatesLoaded.value = true
      for (const r of rows.value) {
        if (!r.serverId && r.plexPrefix) {
          r.serverId = resolveServerIdForPath(r.plexPrefix, null)
        }
      }
    } else if (!res.ok) {
      loadError.value = res.message
    }
  } finally {
    loadingCandidates.value = false
  }
}

watch(
  () => props.mappings,
  next => {
    const nextSig = cloudMappingsSignature(next)
    if (nextSig === cloudMappingsSignature(toInputs(rows.value))) return
    rows.value = next.map(makeRow)
    previews.value = null
    checkedSig.value = nextSig === props.baselineSig ? props.baselineSig : ''
  },
  { deep: true, immediate: true },
)
watch(
  () => props.baselineSig,
  next => {
    checkedSig.value = next
    previews.value = null
  },
)
watch(
  () => props.visible,
  vis => {
    if (vis) void loadCandidates()
    else {
      previews.value = null
      closeAllMenus()
    }
  },
  { immediate: true },
)

const currentInputs = computed(() => toInputs(rows.value))
const currentSig = computed(() => cloudMappingsSignature(currentInputs.value))
const directoryError = computed(
  () => loadError.value || candidates.value.plex_error || candidates.value.cloud_error || null,
)
const hasConfigured = computed(() =>
  rows.value.some(r => normalizePosixPath(r.plexPrefix) && r.storage.trim() && normalizePosixPath(r.cloudPrefix)),
)
const hasIncomplete = computed(() =>
  rows.value.some(r => {
    const n = [r.plexPrefix.trim(), r.storage.trim(), r.cloudPrefix.trim()].filter(Boolean).length
    return n > 0 && n < 3
  }),
)
const missingRequired = computed(() => props.visible && !hasConfigured.value)
// 试算接口在插件未启用时亦可只读调用，改动映射后一律先试算再保存。
const needsPreview = computed(
  () =>
    props.visible &&
    hasConfigured.value &&
    currentSig.value !== props.baselineSig &&
    checkedSig.value !== currentSig.value,
)
watch(
  [hasConfigured, hasIncomplete, needsPreview, missingRequired],
  ([configured, inc, need, missing]) =>
    emit('validation-change', {
      hasConfigured: configured,
      hasIncomplete: inc,
      needsPreview: need,
      missingRequired: missing,
    }),
  { immediate: true },
)

const multiPlex = computed(() => new Set(candidates.value.plex_roots.map(serverKeyOf)).size > 1)

/** 从同台 Plex 服务器的媒体库目录提取被 2 个及以上库共享的非根公共上级目录（去除未分叉的冗余外层）。 */
const plexCommonAncestors = computed<PlexCommonAncestor[]>(() => {
  const byServer = new Map<string, PlexDirectoryCandidate[]>()
  for (const r of candidates.value.plex_roots) {
    const norm = normalizePosixPath(r.path)
    if (!norm || norm === '/') continue
    const key = serverKeyOf(r)
    const list = byServer.get(key)
    if (list) list.push(r)
    else byServer.set(key, [r])
  }

  const out: PlexCommonAncestor[] = []
  for (const [serverKey, serverRoots] of byServer.entries()) {
    const stats = new Map<
      string,
      {
        libIds: Set<string>
        titles: string[]
        strmCount: number
        totalRoots: number
        hasStrictDescendant: boolean
        serverId: string | null
        serverName: string
      }
    >()
    for (const r of serverRoots) {
      const segs = splitSegments(r.path)
      const lid = libraryIdentity(r)
      const strm = isStrmRoot(r)
      for (let i = 1; i <= segs.length; i += 1) {
        const prefix = `/${segs.slice(0, i).join('/')}`
        let entry = stats.get(prefix)
        if (!entry) {
          entry = {
            libIds: new Set(),
            titles: [],
            strmCount: 0,
            totalRoots: 0,
            hasStrictDescendant: false,
            serverId: r.server_id,
            serverName: r.server_name,
          }
          stats.set(prefix, entry)
        }
        entry.libIds.add(lid)
        if (r.library_title && !entry.titles.includes(r.library_title)) entry.titles.push(r.library_title)
        entry.totalRoots += 1
        if (strm) entry.strmCount += 1
        if (i < segs.length) entry.hasStrictDescendant = true
      }
    }

    // 仅归入至少作为某个库严格父目录的公共上级，过滤无下级分支的同路径共享叶子目录。
    const candidatesList = [...stats.entries()].filter(([, info]) => info.libIds.size >= 2 && info.hasStrictDescendant)
    for (const [prefix, info] of candidatesList) {
      // 若存在更深子目录覆盖完全相同数量的库，则当前外层未分叉，收紧到最贴近的公共目录。
      const hasTighterSameCoverage = candidatesList.some(
        ([otherPath, otherInfo]) =>
          otherPath.length > prefix.length &&
          otherPath.startsWith(`${prefix}/`) &&
          otherInfo.libIds.size === info.libIds.size,
      )
      if (hasTighterSameCoverage) continue
      out.push({
        serverKey,
        serverId: info.serverId,
        serverName: info.serverName,
        path: prefix,
        libraryCount: info.libIds.size,
        libraryTitles: info.titles,
        isStrm: info.strmCount > 0 || prefix.toLowerCase().includes('strm'),
        allStrm: info.strmCount === info.totalRoots && info.totalRoots > 0,
      })
    }
  }

  return out.sort((a, b) => {
    if (a.allStrm !== b.allStrm) return Number(b.allStrm) - Number(a.allStrm)
    if (a.isStrm !== b.isStrm) return Number(b.isStrm) - Number(a.isStrm)
    if (a.libraryCount !== b.libraryCount) return b.libraryCount - a.libraryCount
    const depthDiff = splitSegments(a.path).length - splitSegments(b.path).length
    if (depthDiff !== 0) return depthDiff
    return a.path.localeCompare(b.path)
  })
})

const groupedPlexRoots = computed<GroupedPlexRoot[]>(() => {
  const map = new Map<string, GroupedPlexRoot>()
  for (const r of candidates.value.plex_roots) {
    const norm = normalizePosixPath(r.path)
    if (!norm) continue
    const sKey = serverKeyOf(r)
    const key = `${sKey}::${norm}`
    const existing = map.get(key)
    const strm = isStrmRoot(r)
    if (existing) {
      if (r.library_title && !existing.titles.includes(r.library_title)) existing.titles.push(r.library_title)
      if (strm) existing.isStrm = true
    } else {
      map.set(key, {
        key,
        serverKey: sKey,
        serverId: r.server_id,
        serverName: r.server_name,
        path: norm,
        titles: r.library_title ? [r.library_title] : [],
        badge: '',
        isStrm: strm,
      })
    }
  }
  const out = [...map.values()].map(item => {
    const primary =
      item.titles.find(t => t.toLowerCase().includes('strm')) ||
      [...item.titles].sort((a, b) => a.length - b.length)[0] ||
      ''
    const badge = item.titles.length > 1 ? `${primary} +${item.titles.length - 1}` : primary || '媒体库'
    return { ...item, badge }
  })
  return out.sort((a, b) => Number(b.isStrm) - Number(a.isStrm) || a.path.localeCompare(b.path))
})

function coveredLibrariesForRow(row: EditableRow): PlexDirectoryCandidate[] {
  const norm = normalizePosixPath(row.plexPrefix)
  if (!norm) return []
  const seen = new Set<string>()
  const out: PlexDirectoryCandidate[] = []
  for (const r of candidates.value.plex_roots) {
    if (row.serverId && r.server_id && r.server_id !== row.serverId) continue
    const rn = normalizePosixPath(r.path)
    if (!rn || !isSameOrUnder(rn, norm)) continue
    const id = libraryIdentity(r)
    if (seen.has(id)) continue
    seen.add(id)
    out.push(r)
  }
  return out
}

function plexCoverageCount(row: EditableRow): number {
  return coveredLibrariesForRow(row).length
}

function plexCoverageTooltip(row: EditableRow): string {
  const libs = coveredLibrariesForRow(row)
  const names = libs.map(l => l.library_title).filter(Boolean)
  if (names.length === 0) return `已覆盖 ${libs.length} 个媒体库`
  const preview = names.slice(0, 8).join('、')
  return names.length > 8 ? `覆盖：${preview} 等 ${libs.length} 个媒体库` : `覆盖：${preview}`
}

function canStepUpPlex(row: EditableRow): boolean {
  return parentPath(row.plexPrefix) !== null
}

/** 当当前 Plex 目录位于 plex_roots 之上时，直接从前端已有的 plex_roots 推导直接下级目录（零后端采样）。 */
function derivePlexChildrenFromRoots(row: EditableRow): PlexDirectChild[] {
  const norm = normalizePosixPath(row.plexPrefix)
  if (!norm) return []
  const scoped = candidates.value.plex_roots.filter(r => !row.serverId || !r.server_id || r.server_id === row.serverId)
  const source = scoped.length > 0 ? scoped : candidates.value.plex_roots
  const children = new Map<string, { name: string; libIds: Set<string>; exactTitles: string[]; isStrm: boolean }>()

  for (const r of source) {
    const rn = normalizePosixPath(r.path)
    if (!rn || rn === norm || !isSameOrUnder(rn, norm)) continue
    const rest = norm === '/' ? rn.slice(1) : rn.slice(norm.length + 1)
    const seg = rest.split('/')[0]
    if (!seg) continue
    const childPath = norm === '/' ? `/${seg}` : `${norm}/${seg}`
    let entry = children.get(childPath)
    if (!entry) {
      entry = { name: seg, libIds: new Set(), exactTitles: [], isStrm: false }
      children.set(childPath, entry)
    }
    entry.libIds.add(libraryIdentity(r))
    if (rn === childPath && r.library_title && !entry.exactTitles.includes(r.library_title)) {
      entry.exactTitles.push(r.library_title)
    }
    if (isStrmRoot(r)) entry.isStrm = true
  }

  return [...children.entries()]
    .map(([path, info]) => {
      let badge: string | undefined
      if (info.libIds.size >= 2) badge = `${info.libIds.size} 个库`
      else if (info.exactTitles.length > 0) badge = info.exactTitles[0]
      else badge = '下级目录'
      return { path, name: info.name, badge, isStrm: info.isStrm }
    })
    .sort((a, b) => Number(b.isStrm) - Number(a.isStrm) || a.name.localeCompare(b.name))
}

function plexDirectChildren(row: EditableRow): PlexDirectChild[] {
  const map = new Map<string, PlexDirectChild>()
  for (const child of derivePlexChildrenFromRoots(row)) {
    map.set(child.path, child)
  }
  if (matchRoot(row.plexPrefix, row.serverId)) {
    for (const sub of row.plexSubdirs) {
      const norm = normalizePosixPath(sub)
      if (!norm || map.has(norm)) continue
      map.set(norm, { path: norm, name: pathBasename(norm), badge: '下级目录', isStrm: false })
    }
  }
  return [...map.values()]
}

function plexFallbackRoots(row: EditableRow): GroupedPlexRoot[] {
  const commonKeys = new Set(plexCommonAncestors.value.map(c => `${c.serverKey}::${c.path}`))
  const childPaths = new Set(plexDirectChildren(row).map(c => c.path))
  return groupedPlexRoots.value.filter(item => {
    if (commonKeys.has(item.key)) return false
    if (row.plexPrefix && childPaths.has(item.path) && (!row.serverId || item.serverId === row.serverId)) return false
    return true
  })
}

function isSamePlexSelection(row: EditableRow, path: string, serverId: string | null): boolean {
  const norm = normalizePosixPath(row.plexPrefix)
  if (!norm || norm !== normalizePosixPath(path)) return false
  if (multiPlex.value && row.serverId && serverId && row.serverId !== serverId) return false
  return true
}

function formatPlexLabel(serverName: string, path: string): string {
  return multiPlex.value && serverName ? `${serverName} · ${path}` : path
}

function shouldCollapseCloudSubdirs(row: EditableRow): boolean {
  const norm = normalizePosixPath(row.cloudPrefix)
  return Boolean(norm && norm !== '/' && !row.expandCloudLeafDirs && isMassMediaLeafList(row.cloudSubdirs))
}

function cloudParentForRow(row: EditableRow): string | null {
  return parentPath(row.cloudPrefix)
}

function normalizedCloudDisplay(row: EditableRow): string {
  return normalizePosixPath(row.cloudPrefix) || '/'
}

function updatePlexInput(row: EditableRow, value: string | null | undefined) {
  row.plexPrefix = value ?? ''
  row.serverId = resolveServerIdForPath(row.plexPrefix, row.serverId)
  row.plexError = null
  emit('update:mappings', toInputs(rows.value))
}

function commitPlexInput(row: EditableRow) {
  const normalized = normalizePosixPath(row.plexPrefix)
  if (normalized !== row.plexPrefix) {
    row.plexPrefix = normalized
    row.serverId = resolveServerIdForPath(normalized, row.serverId)
    emit('update:mappings', toInputs(rows.value))
  }
}

function selectPlexPath(row: EditableRow, nextPath: string, nextServerId?: string | null) {
  const normalized = normalizePosixPath(nextPath)
  row.plexPrefix = normalized
  row.serverId = nextServerId !== undefined ? nextServerId : resolveServerIdForPath(normalized, row.serverId)
  row.plexError = null
  emit('update:mappings', toInputs(rows.value))
  if (row.plexMenuOpen) {
    resetMenuScroll(row.rowId, 'plex')
    if (matchRoot(normalized, row.serverId)) void loadPlexSubdirs(row)
    else {
      row.plexReqSeq += 1
      row.plexSubdirs = []
      row.loadingPlex = false
    }
  }
}

async function togglePlexMenu(row: EditableRow) {
  if (row.plexMenuOpen) {
    row.plexMenuOpen = false
    return
  }
  closeAllMenus({ rowId: row.rowId, side: 'plex' })
  row.plexMenuOpen = true
  resetMenuScroll(row.rowId, 'plex')
  if (!candidatesLoaded.value) await loadCandidates()
  const norm = normalizePosixPath(row.plexPrefix)
  if (norm && matchRoot(norm, row.serverId)) {
    void loadPlexSubdirs(row)
  } else {
    row.plexSubdirs = []
    row.plexError = null
  }
}

function updateCloudInput(row: EditableRow, value: string | null | undefined) {
  row.cloudPrefix = value ?? ''
  row.expandCloudLeafDirs = false
  row.cloudError = null
  emit('update:mappings', toInputs(rows.value))
}

function commitCloudInput(row: EditableRow) {
  const normalized = normalizePosixPath(row.cloudPrefix)
  if (normalized !== row.cloudPrefix) {
    row.cloudPrefix = normalized
    emit('update:mappings', toInputs(rows.value))
  }
}

function selectStorage(row: EditableRow, storageId: string) {
  row.cloudReqSeq += 1
  row.storage = storageId || ''
  row.cloudPrefix = row.storage ? '/' : ''
  row.cloudSubdirs = []
  row.cloudError = null
  row.loadingCloud = false
  row.expandCloudLeafDirs = false
  row.cloudMenuOpen = false
  emit('update:mappings', toInputs(rows.value))
}

function selectCloudPath(row: EditableRow, nextPath: string) {
  const normalized = normalizePosixPath(nextPath) || '/'
  row.cloudPrefix = normalized
  row.expandCloudLeafDirs = false
  row.cloudError = null
  emit('update:mappings', toInputs(rows.value))
  if (row.cloudMenuOpen && row.storage) {
    resetMenuScroll(row.rowId, 'cloud')
    void loadCloudDirs(row, normalized)
  }
}

async function toggleCloudMenu(row: EditableRow) {
  if (!row.storage) return
  if (row.cloudMenuOpen) {
    row.cloudMenuOpen = false
    return
  }
  closeAllMenus({ rowId: row.rowId, side: 'cloud' })
  row.cloudMenuOpen = true
  row.expandCloudLeafDirs = false
  resetMenuScroll(row.rowId, 'cloud')
  void loadCloudDirs(row, normalizePosixPath(row.cloudPrefix) || '/')
}

/**
 * 为「添加对应」挑选最合适的默认 Plex 前缀：
 * 优先覆盖尚未被现有行管到的多库公共上级总目录（如 /Link 或各独立前缀组的公共总目录），
 * 避免按子目录分库的用户被引导逐库重复添加。
 */
function pickDefaultPlexTarget(): { path: string; serverId: string | null } {
  const coveredByExisting = (root: PlexDirectoryCandidate) =>
    rows.value.some(row => {
      const rp = normalizePosixPath(row.plexPrefix)
      if (!rp) return false
      if (row.serverId && root.server_id && row.serverId !== root.server_id) return false
      return isSameOrUnder(root.path, rp)
    })

  const uncoveredAll = candidates.value.plex_roots.filter(r => normalizePosixPath(r.path) && !coveredByExisting(r))
  if (uncoveredAll.length === 0) return { path: '', serverId: null }

  // 若存在明确标记 STRM 的未覆盖库，优先只在 STRM 库范围内求公共上级，避免把同盘本地库卷入外层挂载点。
  const uncoveredStrm = uncoveredAll.filter(isStrmRoot)
  const pool = uncoveredStrm.length > 0 ? uncoveredStrm : uncoveredAll

  // 按「服务器 + 首段根目录」划出彼此独立的非根前缀组，并对每组收紧到最贴近的公共上级总目录。
  const groups = new Map<
    string,
    { serverId: string | null; segLists: string[][]; libIds: Set<string>; strmHits: number }
  >()
  for (const r of pool) {
    const segs = splitSegments(r.path)
    if (segs.length === 0) continue
    const groupKey = `${serverKeyOf(r)}::/${segs[0]}`
    let g = groups.get(groupKey)
    if (!g) {
      g = { serverId: r.server_id, segLists: [], libIds: new Set(), strmHits: 0 }
      groups.set(groupKey, g)
    }
    g.segLists.push(segs)
    g.libIds.add(libraryIdentity(r))
    if (isStrmRoot(r)) g.strmHits += 1
  }

  const ranked = [...groups.values()]
    .map(g => {
      let commonLen = g.segLists[0].length
      for (const segs of g.segLists.slice(1)) {
        let i = 0
        while (i < commonLen && i < segs.length && segs[i] === g.segLists[0][i]) i += 1
        commonLen = i
      }
      const path = `/${g.segLists[0].slice(0, Math.max(1, commonLen)).join('/')}`
      return {
        path,
        serverId: g.serverId,
        libCount: g.libIds.size,
        isStrm: g.strmHits > 0,
      }
    })
    .sort((a, b) => {
      if (a.isStrm !== b.isStrm) return Number(b.isStrm) - Number(a.isStrm)
      if (a.libCount !== b.libCount) return b.libCount - a.libCount
      return a.path.localeCompare(b.path)
    })

  return ranked[0] ? { path: ranked[0].path, serverId: ranked[0].serverId } : { path: '', serverId: null }
}

function addRow() {
  closeAllMenus()
  const defPlex = pickDefaultPlexTarget()
  const defStorage = candidates.value.storages.length === 1 ? candidates.value.storages[0].id : ''
  const row = makeRow({
    plex_prefix: defPlex.path,
    server_id: defPlex.serverId,
    storage: defStorage,
    cloud_prefix: defStorage ? '/' : '',
  })
  rows.value.push(row)
  emit('update:mappings', toInputs(rows.value))
}

function removeRow(id: string) {
  rows.value = rows.value.filter(r => r.rowId !== id)
  emit('update:mappings', toInputs(rows.value))
}

function normalizeAllRows() {
  let changed = false
  for (const r of rows.value) {
    const np = normalizePosixPath(r.plexPrefix)
    const nc = normalizePosixPath(r.cloudPrefix)
    if (np !== r.plexPrefix) {
      r.plexPrefix = np
      r.serverId = resolveServerIdForPath(np, r.serverId)
      changed = true
    }
    if (nc !== r.cloudPrefix) {
      r.cloudPrefix = nc
      changed = true
    }
  }
  if (changed) emit('update:mappings', toInputs(rows.value))
}

async function runPreview() {
  normalizeAllRows()
  if (hasIncomplete.value || !hasConfigured.value)
    return void props.toast?.warning?.('请把每一条对应的 Plex 目录、网盘存储和网盘目录都填写完整')
  const complete = currentInputs.value.filter(i => i.plex_prefix && i.storage && i.cloud_prefix)
  if (!complete.length) {
    previews.value = []
    checkedSig.value = currentSig.value
    return
  }
  previewing.value = true
  try {
    const results = await Promise.all(complete.map(i => props.api.previewCloudMapping({ ...i, sample_limit: 5 })))
    const err = results.find(r => !r.ok)
    if (err && !err.ok) return void props.toast?.error?.(err.message)
    previews.value = results.filter(r => r.ok && r.data).map(r => r.data as CloudMappingPreviewData)
    checkedSig.value = currentSig.value
  } finally {
    previewing.value = false
  }
}

const SAMPLE_MSG: Record<string, string> = {
  matched: '已对上网盘视频',
  missing: '网盘里没有找到对应视频，这一部不会自动删。',
  ambiguous: '网盘里找到多个同名文件，为避免误删不会自动处理。',
  is_dir: '对应位置是文件夹不是视频，不会自动删。',
}
const sampleMsg = (s: CloudMappingPreviewItem) => SAMPLE_MSG[s.status] ?? ensureSentencePeriod(s.message)

function resetPreview() {
  previews.value = null
  checkedSig.value = props.baselineSig
}

defineExpose({ resetPreview })
</script>

<template>
  <VExpandTransition>
    <div v-show="visible">
      <VDivider />
      <div class="cv-setting-row cv-setting-row--stacked">
        <div>
          <div class="cv-item-title">网盘目录对应</div>
          <div class="cv-desc mt-1">
            删除网盘文件与同步移除 STRM
            共用这里的目录对应，支持直接输入或点选路径。多个媒体库共用同一上级目录时填一条总目录即可，改动后先试算再保存。
          </div>
        </div>

        <VSkeletonLoader v-if="loadingCandidates && !candidatesLoaded" type="list-item" />

        <template v-else>
          <div v-if="directoryError" class="cv-inline-error" role="alert">
            <VIcon icon="mdi-alert-circle-outline" color="warning" size="16" class="cv-no-shrink" />
            <span class="flex-grow-1 cv-desc">{{ ensureSentencePeriod(directoryError) }}</span>
            <VBtn
              color="default"
              size="x-small"
              variant="outlined"
              :loading="loadingCandidates"
              @click="loadCandidates(true)"
              >重试</VBtn
            >
          </div>

          <div v-if="rows.length > 0" class="d-flex flex-column ga-3">
            <div v-for="(row, rowIdx) in rows" :key="row.rowId" class="cv-mapping-row">
              <div class="cv-mapping-mobile-head">
                <span class="cv-meta cv-num">对应 {{ rowIdx + 1 }} · Plex → 网盘</span>
                <VBtn
                  aria-label="移除这条目录对应"
                  color="default"
                  icon
                  size="x-small"
                  variant="text"
                  @click="removeRow(row.rowId)"
                >
                  <VIcon icon="mdi-close" size="17" />
                </VBtn>
              </div>

              <!-- Plex STRM 目录：直接输入/粘贴 + 按需目录浮层 -->
              <div class="d-flex flex-column ga-1 cv-min-0">
                <div class="cv-field-head">
                  <span class="cv-field-label">Plex STRM 目录</span>
                  <span
                    v-if="plexCoverageCount(row) >= 1"
                    class="cv-coverage-pill cv-num"
                    :title="plexCoverageTooltip(row)"
                  >
                    已覆盖 {{ plexCoverageCount(row) }} 个媒体库
                  </span>
                </div>
                <div class="cv-path-field">
                  <VTextField
                    :model-value="row.plexPrefix"
                    :title="row.plexPrefix || undefined"
                    aria-label="Plex STRM 目录"
                    color="primary"
                    density="compact"
                    hide-details
                    persistent-placeholder
                    placeholder="输入或点选，如 /Link"
                    variant="outlined"
                    class="cv-path-input"
                    @update:model-value="updatePlexInput(row, $event)"
                    @blur="commitPlexInput(row)"
                    @keydown.enter.prevent="commitPlexInput(row)"
                  >
                    <template #append-inner>
                      <VBtn
                        :aria-label="row.plexMenuOpen ? '收起 Plex 目录列表' : '浏览 Plex 目录'"
                        :aria-expanded="String(row.plexMenuOpen)"
                        :color="row.plexMenuOpen ? 'primary' : 'default'"
                        :loading="row.loadingPlex"
                        class="cv-picker-trigger"
                        icon
                        variant="text"
                        @mousedown.stop
                        @click.stop="togglePlexMenu(row)"
                      >
                        <VIcon icon="mdi-folder-outline" size="18" />
                      </VBtn>
                    </template>
                  </VTextField>

                  <VMenu
                    v-model="row.plexMenuOpen"
                    activator="parent"
                    :open-on-click="false"
                    :close-on-content-click="false"
                    location="bottom start"
                    :offset="4"
                    :max-width="448"
                  >
                    <VSheet class="cv-dir-menu" elevation="8" rounded="lg">
                      <div class="cv-dir-menu__head">
                        <span class="cv-dir-menu__crumb cv-mono" :title="row.plexPrefix || 'Plex 目录'">
                          {{ normalizePosixPath(row.plexPrefix) || '选择 Plex 目录' }}
                        </span>
                        <VBtn
                          color="primary"
                          size="x-small"
                          variant="text"
                          class="cv-dir-menu__done cv-no-shrink"
                          @click="row.plexMenuOpen = false"
                          >完成</VBtn
                        >
                      </div>

                      <VProgressLinear v-if="row.loadingPlex" color="primary" indeterminate height="2" />

                      <div v-if="row.plexError" class="cv-dir-menu__error" role="alert">
                        <span class="cv-meta flex-grow-1">{{ ensureSentencePeriod(row.plexError) }}</span>
                        <VBtn color="default" size="x-small" variant="outlined" @click="loadPlexSubdirs(row, true)"
                          >重试</VBtn
                        >
                      </div>

                      <button
                        v-if="canStepUpPlex(row)"
                        type="button"
                        class="cv-dir-menu__step-up cv-dir-menu__item"
                        :title="parentPath(row.plexPrefix) || '/'"
                        @click="parentPath(row.plexPrefix) && selectPlexPath(row, parentPath(row.plexPrefix)!)"
                      >
                        <VIcon icon="mdi-arrow-u-left-top" size="15" class="cv-dir-option__icon" />
                        <span class="cv-dir-option__label">返回上一级（{{ parentPath(row.plexPrefix) }}）</span>
                      </button>

                      <VList
                        :ref="el => setMenuListEl(row.rowId, 'plex', el)"
                        density="compact"
                        class="cv-dir-menu__list"
                        max-height="18rem"
                      >
                        <!-- 首屏优先：当前目录的直接下级子项 -->
                        <template v-if="normalizePosixPath(row.plexPrefix)">
                          <div class="cv-dir-menu__section">当前目录子项</div>
                          <VListItem
                            v-for="child in plexDirectChildren(row)"
                            :key="`child:${child.path}`"
                            class="cv-dir-menu__item"
                            @click="selectPlexPath(row, child.path)"
                          >
                            <div class="cv-dir-option__head" :title="child.path">
                              <span class="cv-dir-option__lead">
                                <span class="cv-dir-option__arrow" aria-hidden="true">↳</span>
                                <span class="cv-dir-option__label">{{ child.name }}</span>
                              </span>
                              <span v-if="child.badge" class="cv-dir-option__badge cv-no-shrink">
                                {{ child.badge }}
                              </span>
                            </div>
                          </VListItem>
                          <div
                            v-if="!row.loadingPlex && !row.plexError && plexDirectChildren(row).length === 0"
                            class="cv-dir-menu__empty cv-meta"
                          >
                            当前目录下没有更深的子目录
                          </div>
                        </template>

                        <!-- 公共上级目录（仅含严格父目录，覆盖 2 个及以上媒体库） -->
                        <template v-if="plexCommonAncestors.length > 0">
                          <VDivider v-if="normalizePosixPath(row.plexPrefix)" class="my-1" />
                          <div class="cv-dir-menu__section">公共上级目录</div>
                          <VListItem
                            v-for="item in plexCommonAncestors"
                            :key="`common:${item.serverKey}:${item.path}`"
                            :active="isSamePlexSelection(row, item.path, item.serverId)"
                            color="primary"
                            class="cv-dir-menu__item"
                            @click="selectPlexPath(row, item.path, item.serverId)"
                          >
                            <div class="cv-dir-option__head" :title="item.path">
                              <span class="cv-dir-option__lead">
                                <VIcon
                                  :icon="
                                    isSamePlexSelection(row, item.path, item.serverId)
                                      ? 'mdi-check'
                                      : 'mdi-folder-multiple-outline'
                                  "
                                  size="15"
                                  class="cv-dir-option__icon"
                                />
                                <span class="cv-dir-option__label">{{
                                  formatPlexLabel(item.serverName, item.path)
                                }}</span>
                              </span>
                              <span class="cv-dir-option__badge cv-dir-option__badge--primary cv-num cv-no-shrink">
                                公共目录 · {{ item.libraryCount }} 个库
                              </span>
                            </div>
                          </VListItem>
                        </template>

                        <!-- 其余单个媒体库目录 -->
                        <template v-if="plexFallbackRoots(row).length > 0">
                          <VDivider
                            v-if="plexCommonAncestors.length > 0 || normalizePosixPath(row.plexPrefix)"
                            class="my-1"
                          />
                          <div class="cv-dir-menu__section">媒体库目录</div>
                          <VListItem
                            v-for="item in plexFallbackRoots(row)"
                            :key="`root:${item.key}`"
                            :active="isSamePlexSelection(row, item.path, item.serverId)"
                            color="primary"
                            class="cv-dir-menu__item"
                            @click="selectPlexPath(row, item.path, item.serverId)"
                          >
                            <div class="cv-dir-option__head" :title="item.path">
                              <span class="cv-dir-option__lead">
                                <VIcon
                                  :icon="
                                    isSamePlexSelection(row, item.path, item.serverId)
                                      ? 'mdi-check'
                                      : 'mdi-folder-outline'
                                  "
                                  size="15"
                                  class="cv-dir-option__icon"
                                />
                                <span class="cv-dir-option__label">{{
                                  formatPlexLabel(item.serverName, item.path)
                                }}</span>
                              </span>
                              <span class="cv-dir-option__badge cv-no-shrink">{{ item.badge }}</span>
                            </div>
                          </VListItem>
                        </template>

                        <div
                          v-if="
                            !row.loadingPlex &&
                            plexCommonAncestors.length === 0 &&
                            groupedPlexRoots.length === 0 &&
                            !normalizePosixPath(row.plexPrefix)
                          "
                          class="cv-dir-menu__empty cv-meta"
                        >
                          未检测到 Plex 媒体库目录，可直接输入路径
                        </div>
                      </VList>
                    </VSheet>
                  </VMenu>
                </div>
              </div>

              <span class="cv-mapping-arrow text-medium-emphasis" aria-hidden="true">
                <VIcon icon="mdi-swap-horizontal" size="18" />
              </span>

              <div class="cv-mapping-cloud-pair">
                <div class="d-flex flex-column ga-1 cv-min-0">
                  <div class="cv-field-head">
                    <span class="cv-field-label">网盘存储</span>
                  </div>
                  <VSelect
                    :model-value="row.storage || null"
                    :items="candidates.storages"
                    item-title="name"
                    item-value="id"
                    aria-label="网盘存储"
                    color="primary"
                    density="compact"
                    hide-details
                    no-data-text="未配置非本地网盘存储"
                    persistent-placeholder
                    placeholder="选择网盘存储"
                    variant="outlined"
                    @update:model-value="selectStorage(row, String($event || ''))"
                  />
                </div>

                <!-- 网盘对应目录：直接输入/粘贴 + 按需目录浮层 -->
                <div class="d-flex flex-column ga-1 cv-min-0">
                  <div class="cv-field-head">
                    <span class="cv-field-label">网盘对应目录</span>
                  </div>
                  <div class="cv-path-field">
                    <VTextField
                      :model-value="row.cloudPrefix"
                      :disabled="!row.storage"
                      :title="row.cloudPrefix || undefined"
                      aria-label="网盘对应目录"
                      color="primary"
                      density="compact"
                      hide-details
                      persistent-placeholder
                      :placeholder="row.storage ? '输入或点选，如 /Media' : '请先选择网盘存储'"
                      variant="outlined"
                      class="cv-path-input"
                      @update:model-value="updateCloudInput(row, $event)"
                      @blur="commitCloudInput(row)"
                      @keydown.enter.prevent="commitCloudInput(row)"
                    >
                      <template #append-inner>
                        <VBtn
                          :aria-label="row.cloudMenuOpen ? '收起网盘目录列表' : '浏览网盘目录'"
                          :aria-expanded="String(row.cloudMenuOpen)"
                          :color="row.cloudMenuOpen ? 'primary' : 'default'"
                          :disabled="!row.storage"
                          :loading="row.loadingCloud"
                          class="cv-picker-trigger"
                          icon
                          variant="text"
                          @mousedown.stop
                          @click.stop="toggleCloudMenu(row)"
                        >
                          <VIcon icon="mdi-folder-outline" size="18" />
                        </VBtn>
                      </template>
                    </VTextField>

                    <VMenu
                      v-model="row.cloudMenuOpen"
                      activator="parent"
                      :open-on-click="false"
                      :close-on-content-click="false"
                      location="bottom start"
                      :offset="4"
                      :max-width="448"
                    >
                      <VSheet class="cv-dir-menu" elevation="8" rounded="lg">
                        <div class="cv-dir-menu__head">
                          <span class="cv-dir-menu__crumb cv-mono" :title="normalizedCloudDisplay(row)">
                            {{ normalizedCloudDisplay(row) }}
                          </span>
                          <div class="d-flex align-center ga-1 cv-no-shrink">
                            <VBtn
                              aria-label="刷新当前网盘目录"
                              color="default"
                              class="cv-dir-menu__icon-btn"
                              icon
                              variant="text"
                              :loading="row.loadingCloud"
                              @click="loadCloudDirs(row, normalizedCloudDisplay(row), true)"
                            >
                              <VIcon icon="mdi-refresh" size="15" />
                            </VBtn>
                            <VBtn
                              color="primary"
                              size="x-small"
                              variant="text"
                              class="cv-dir-menu__done"
                              @click="row.cloudMenuOpen = false"
                              >完成</VBtn
                            >
                          </div>
                        </div>

                        <VProgressLinear v-if="row.loadingCloud" color="primary" indeterminate height="2" />

                        <div v-if="row.cloudError" class="cv-dir-menu__error" role="alert">
                          <span class="cv-meta flex-grow-1">{{ ensureSentencePeriod(row.cloudError) }}</span>
                          <VBtn
                            color="default"
                            size="x-small"
                            variant="outlined"
                            @click="loadCloudDirs(row, normalizedCloudDisplay(row), true)"
                            >重试</VBtn
                          >
                        </div>

                        <button
                          v-if="cloudParentForRow(row)"
                          type="button"
                          class="cv-dir-menu__step-up cv-dir-menu__item"
                          :title="cloudParentForRow(row) || '/'"
                          @click="cloudParentForRow(row) && selectCloudPath(row, cloudParentForRow(row)!)"
                        >
                          <VIcon icon="mdi-arrow-u-left-top" size="15" class="cv-dir-option__icon" />
                          <span class="cv-dir-option__label">返回上一级（{{ cloudParentForRow(row) }}）</span>
                        </button>

                        <VList
                          v-if="
                            row.loadingCloud ||
                            !row.cloudError ||
                            (normalizedCloudDisplay(row) !== '/' && cloudParentForRow(row) !== '/')
                          "
                          :ref="el => setMenuListEl(row.rowId, 'cloud', el)"
                          density="compact"
                          class="cv-dir-menu__list"
                          max-height="18rem"
                        >
                          <VListItem
                            v-if="normalizedCloudDisplay(row) !== '/' && cloudParentForRow(row) !== '/'"
                            class="cv-dir-menu__item"
                            @click="selectCloudPath(row, '/')"
                          >
                            <div class="cv-dir-option__head" title="/">
                              <span class="cv-dir-option__lead">
                                <VIcon icon="mdi-folder-home-outline" size="15" class="cv-dir-option__icon" />
                                <span class="cv-dir-option__label">/</span>
                              </span>
                              <span class="cv-dir-option__badge cv-no-shrink">根目录</span>
                            </div>
                          </VListItem>

                          <VDivider
                            v-if="normalizedCloudDisplay(row) !== '/' && cloudParentForRow(row) !== '/'"
                            class="my-1"
                          />

                          <div
                            v-if="row.loadingCloud && row.cloudSubdirs.length === 0"
                            class="cv-dir-menu__empty cv-meta"
                          >
                            正在读取网盘目录…
                          </div>

                          <VListItem
                            v-else-if="shouldCollapseCloudSubdirs(row)"
                            class="cv-dir-menu__item"
                            @click="row.expandCloudLeafDirs = true"
                          >
                            <div class="cv-dir-option__head">
                              <span class="cv-dir-option__lead cv-num">
                                <VIcon icon="mdi-unfold-more-horizontal" size="15" class="cv-dir-option__icon" />
                                <span class="cv-dir-option__label"
                                  >展开全部 {{ row.cloudSubdirs.length }} 个子目录</span
                                >
                              </span>
                              <span class="cv-dir-option__badge cv-no-shrink">默认收起</span>
                            </div>
                          </VListItem>

                          <template v-else-if="row.cloudSubdirs.length > 0">
                            <VListItem
                              v-for="sub in row.cloudSubdirs"
                              :key="sub"
                              class="cv-dir-menu__item"
                              @click="selectCloudPath(row, sub)"
                            >
                              <div class="cv-dir-option__head" :title="sub">
                                <span class="cv-dir-option__lead">
                                  <span class="cv-dir-option__arrow" aria-hidden="true">↳</span>
                                  <span class="cv-dir-option__label">{{ pathBasename(sub) }}</span>
                                </span>
                                <span class="cv-dir-option__badge cv-no-shrink">下级目录</span>
                              </div>
                            </VListItem>
                          </template>

                          <div v-else-if="!row.cloudError" class="cv-dir-menu__empty cv-meta">该目录下没有子文件夹</div>
                        </VList>
                      </VSheet>
                    </VMenu>
                  </div>
                </div>
              </div>

              <div class="cv-mapping-remove">
                <VBtn
                  aria-label="移除这条目录对应"
                  color="default"
                  icon
                  size="small"
                  variant="text"
                  @click="removeRow(row.rowId)"
                >
                  <VIcon icon="mdi-close" size="18" />
                </VBtn>
              </div>
            </div>
          </div>
          <div v-else class="cv-meta">
            还没有配置目录对应，请先点「添加对应」输入或选择 Plex STRM 目录和对应的网盘目录。
          </div>

          <div class="d-flex flex-wrap align-center ga-2">
            <VBtn
              color="default"
              size="small"
              variant="tonal"
              :disabled="candidates.plex_roots.length === 0 && candidates.storages.length === 0"
              @click="addRow"
            >
              <VIcon icon="mdi-plus" size="16" start />添加对应
            </VBtn>
            <VBtn
              v-if="rows.length > 0"
              color="primary"
              size="small"
              :variant="needsPreview ? 'flat' : 'tonal'"
              :loading="previewing"
              @click="runPreview"
            >
              {{ previews ? '重新试算' : '试算对应结果' }}
            </VBtn>
            <span v-if="needsPreview" class="cv-meta">改动后先试算核对，看过结果再保存</span>
            <span v-else-if="previews" class="cv-meta">已试算，确认路径对得上即可保存</span>
          </div>

          <VExpandTransition>
            <div v-if="previews && previews.length > 0" class="cv-subbox">
              <div class="cv-group-title mb-2">试算结果</div>
              <div class="d-flex flex-column ga-3">
                <div
                  v-for="(group, gIdx) in previews"
                  :key="`${group.plex_prefix}-${group.storage}-${group.cloud_prefix}`"
                >
                  <VDivider v-if="gIdx > 0" class="mb-3" />
                  <div class="d-flex flex-wrap align-center justify-space-between ga-2">
                    <span class="cv-meta cv-mono"
                      >{{ group.plex_prefix }} → {{ group.storage_name || group.storage }}
                      {{ group.cloud_prefix }}</span
                    >
                    <VChip
                      size="x-small"
                      variant="tonal"
                      :color="group.matched_count > 0 ? 'success' : 'warning'"
                      class="cv-num cv-no-shrink"
                    >
                      抽查 {{ group.sample_count }} 部 · 对上 {{ group.matched_count }} 部
                    </VChip>
                  </div>
                  <div v-if="group.plex_error" class="cv-desc mt-2">{{ ensureSentencePeriod(group.plex_error) }}</div>
                  <div v-else-if="group.items.length === 0" class="cv-desc mt-2">
                    这个 Plex 目录里暂时没有找到 STRM 文件，请确认选对了 STRM 目录。
                  </div>
                  <ul v-else class="d-flex flex-column ga-3 mt-2 cv-list-reset">
                    <li v-for="(sample, sIdx) in group.items" :key="sIdx" :class="{ 'cv-preview-item--sep': sIdx > 0 }">
                      <div class="d-flex align-center ga-2">
                        <VIcon
                          :icon="
                            sample.status === 'matched'
                              ? 'mdi-check-circle-outline'
                              : sample.status === 'missing'
                                ? 'mdi-minus-circle-outline'
                                : 'mdi-alert-circle-outline'
                          "
                          :color="
                            sample.status === 'matched' ? 'success' : sample.status === 'missing' ? 'warning' : 'error'
                          "
                          size="16"
                          class="cv-no-shrink"
                        />
                        <span class="cv-desc">{{ sampleMsg(sample) }}</span>
                        <span v-if="sample.matched_size" class="cv-meta cv-num cv-no-shrink">{{
                          formatBytes(sample.matched_size)
                        }}</span>
                      </div>
                      <div class="d-flex flex-column ga-1 mt-1">
                        <div class="cv-mono cv-meta">
                          <span class="cv-path-badge">Plex</span
                          ><template v-for="(p, i) in splitBreakablePath(sample.plex_path)" :key="i"
                            >{{ p }}<wbr
                          /></template>
                        </div>
                        <div class="cv-mono cv-meta">
                          <span class="cv-path-badge">{{
                            sample.status === 'missing' ? '查找路径' : '网盘'
                          }}</span><template
                            v-for="(p, i) in splitBreakablePath(sample.matched_path || sample.mapped_cloud_path)"
                            :key="i"
                            >{{ p }}<wbr
                          /></template>
                        </div>
                      </div>
                    </li>
                  </ul>
                </div>
              </div>
            </div>
          </VExpandTransition>
        </template>
      </div>
    </div>
  </VExpandTransition>
</template>

<style scoped>
.cv-inline-error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.625rem;
  padding: 0.55rem 0.75rem;
  border: 1px solid var(--mp-warning-border, rgba(245, 158, 11, 0.28));
  border-radius: var(--app-control-radius, 0.75rem);
  background: var(--mp-warning-soft, rgba(245, 158, 11, 0.1));
}
.cv-mapping-row {
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) auto minmax(0, 1.35fr) auto;
  align-items: end;
  gap: 0.5rem;
}
.cv-mapping-mobile-head {
  display: none;
}
.cv-field-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.375rem;
  min-block-size: 1.35rem;
  min-inline-size: 0;
}
.cv-field-label {
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity, 0.72));
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 500;
  white-space: nowrap;
}
.cv-coverage-pill {
  max-inline-size: 100%;
  overflow: hidden;
  padding: 0.06rem 0.44rem;
  border-radius: 9999px;
  background: rgba(var(--v-theme-primary), 0.18);
  color: color-mix(in srgb, rgb(var(--v-theme-primary)) 52%, rgb(var(--v-theme-on-surface)));
  font-size: var(--mp-text-micro, 0.6875rem);
  font-weight: 500;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cv-path-field {
  min-inline-size: 0;
}
.cv-path-input :deep(.v-field__append-inner) {
  padding-inline-start: 0.125rem;
}
.cv-picker-trigger,
.cv-dir-menu__icon-btn {
  inline-size: 28px !important;
  block-size: 28px !important;
  min-inline-size: 28px !important;
}
.cv-picker-trigger {
  margin-inline-end: -0.25rem;
}
.cv-dir-menu {
  min-inline-size: min(17rem, calc(100vw - 1.5rem));
  max-inline-size: calc(100vw - 1.5rem);
  overflow: hidden;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
}
html[data-theme='glass'] .cv-dir-menu,
html[data-theme='glass'] .v-overlay__content > .cv-dir-menu {
  --glass-overlay-surface: rgba(var(--mp-popover-rgb, 24, 26, 32), 0.95);
  --glass-overlay-backdrop-filter: blur(20px) saturate(1.2);
  border-color: var(--mp-reading-border, rgba(255, 255, 255, 0.18)) !important;
  background-color: rgba(var(--mp-popover-rgb, 24, 26, 32), 0.95) !important;
  backdrop-filter: blur(20px) saturate(1.2) !important;
  -webkit-backdrop-filter: blur(20px) saturate(1.2) !important;
}
html[data-theme='glass'][data-glass-color-scheme='light'] .cv-dir-menu,
html[data-theme='glass'][data-glass-color-scheme='light'] .v-overlay__content > .cv-dir-menu {
  --glass-overlay-surface: rgba(var(--mp-popover-rgb, 255, 255, 255), 0.97);
  --glass-overlay-backdrop-filter: blur(20px) saturate(1.2);
  border-color: var(--mp-reading-border, rgba(15, 23, 42, 0.14)) !important;
  background-color: rgba(var(--mp-popover-rgb, 255, 255, 255), 0.97) !important;
  backdrop-filter: blur(20px) saturate(1.2) !important;
  -webkit-backdrop-filter: blur(20px) saturate(1.2) !important;
}
.cv-dir-menu__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.42rem 0.5rem 0.42rem 0.75rem;
  border-block-end: 1px solid var(--mp-border-subtle, rgba(var(--v-theme-on-surface), 0.08));
}
.cv-dir-menu__done {
  color: color-mix(in srgb, rgb(var(--v-theme-primary)) 52%, rgb(var(--v-theme-on-surface))) !important;
}
.cv-dir-menu__step-up {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  inline-size: 100%;
  min-block-size: 2.15rem;
  padding: 0.35rem 0.75rem;
  border: 0;
  border-block-end: 1px solid var(--mp-border-subtle, rgba(var(--v-theme-on-surface), 0.08));
  background: transparent;
  color: inherit;
  text-align: start;
  cursor: pointer;
}
.cv-dir-menu__step-up:hover {
  background: rgba(var(--v-theme-on-surface), 0.06);
}
.cv-dir-menu__crumb {
  flex: 1 1 auto;
  min-inline-size: 0;
  overflow: hidden;
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity, 0.74));
  font-size: var(--mp-text-caption, 0.75rem);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cv-dir-menu__error {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.45rem 0.75rem;
  border-block-end: 1px solid var(--mp-warning-border, rgba(245, 158, 11, 0.25));
  background: var(--mp-warning-soft, rgba(245, 158, 11, 0.1));
}
.cv-dir-menu__error:last-child {
  border-block-end: 0;
}
.cv-dir-menu__list {
  padding-block: 0.25rem;
  overflow-y: auto;
  overscroll-behavior: contain;
  background-color: transparent !important;
  backdrop-filter: none !important;
  -webkit-backdrop-filter: none !important;
}
.cv-dir-menu__section {
  padding: 0.3rem 0.75rem 0.18rem;
  color: rgba(var(--v-theme-on-surface), 0.52);
  font-size: var(--mp-text-micro, 0.6875rem);
  font-weight: 600;
  line-height: 1.3;
}
.cv-dir-menu__item {
  min-block-size: 2.15rem;
  padding-inline: 0.75rem;
}
.cv-dir-menu__empty {
  padding: 0.65rem 0.75rem;
  text-align: center;
}
.cv-dir-option__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  min-inline-size: 0;
}
.cv-dir-option__lead {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  flex: 1 1 auto;
  min-inline-size: 0;
}
.cv-dir-option__label {
  flex: 1 1 auto;
  min-inline-size: 0;
  overflow: hidden;
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 500;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cv-dir-option__icon {
  flex: 0 0 auto;
  color: rgba(var(--v-theme-on-surface), 0.56);
}
.cv-dir-option__arrow {
  flex: 0 0 auto;
  color: rgba(var(--v-theme-on-surface), 0.45);
  font-weight: 400;
}
.cv-dir-option__badge {
  max-inline-size: 9.5rem;
  overflow: hidden;
  padding: 0.06rem 0.4rem;
  border-radius: 0.25rem;
  background: rgba(var(--v-theme-on-surface), 0.07);
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity, 0.72));
  font-size: var(--mp-text-micro, 0.6875rem);
  font-weight: 500;
  line-height: 1.35;
  text-overflow: ellipsis;
}
.cv-dir-option__badge--primary {
  background: rgba(var(--v-theme-primary), 0.18);
  color: color-mix(in srgb, rgb(var(--v-theme-primary)) 52%, rgb(var(--v-theme-on-surface)));
}
.cv-mapping-cloud-pair {
  display: grid;
  grid-template-columns: minmax(7.25rem, 0.72fr) minmax(0, 1.1fr);
  align-items: end;
  gap: 0.5rem;
  min-inline-size: 0;
}
.cv-mapping-arrow,
.cv-mapping-remove {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  block-size: 40px;
}
.cv-preview-item--sep {
  padding-block-start: 0.75rem;
  border-block-start: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
}
.cv-path-badge {
  display: inline-block;
  margin-inline-end: 0.4rem;
  padding: 0 0.35rem;
  border-radius: 0.25rem;
  background: rgba(var(--v-theme-on-surface), 0.08);
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity, 0.76));
  font-family: inherit;
  font-size: 0.6875rem;
}

@container (width <= 680px) {
  .cv-mapping-row {
    grid-template-columns: minmax(0, 1fr);
    align-items: stretch;
    padding: 0.625rem 0.75rem;
    border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
    border-radius: var(--app-control-radius, 0.75rem);
    background: rgba(var(--mp-surface-rgb, var(--v-theme-surface)), 0.58);
  }
  .cv-mapping-mobile-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .cv-mapping-arrow,
  .cv-mapping-remove {
    display: none;
  }
  .cv-mapping-cloud-pair {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

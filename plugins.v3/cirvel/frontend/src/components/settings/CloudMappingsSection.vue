<script setup lang="ts">
import { computed, ref, watch } from 'vue'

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
} from '@/types/cirvel'

interface EditableRow {
  rowId: string
  plexPrefix: string
  serverId: string | null
  plexSubdirs: string[]
  loadingPlex: boolean
  storage: string
  cloudPrefix: string
  cloudSubdirs: string[]
  expandCloudLeafDirs: boolean
  loadingCloud: boolean
}

interface DirectorySelectOption {
  title: string
  value: string
  label: string
  selectionLabel: string
  fullPath: string
  badge?: string
  isChild?: boolean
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

function stripSlash(p: string): string {
  let end = p.length
  while (end > 0 && p[end - 1] === '/') end -= 1
  return p.slice(0, end)
}

function splitSegments(p: string): string[] {
  const clean = stripSlash(p)
  if (!clean || clean === '/') return []
  return clean.split('/').filter(Boolean)
}

function pathBasename(p: string): string {
  const segs = splitSegments(p)
  return segs.length > 0 ? segs[segs.length - 1] : '/（根目录）'
}

function formatCompactPath(p: string): string {
  const segs = splitSegments(p)
  if (segs.length === 0) return '/（根目录）'
  if (segs.length <= 4) return `/${segs.join('/')}`
  return `/${segs[0]}/…/${segs[segs.length - 2]}/${segs[segs.length - 1]}`
}

function parentPath(p: string): string | null {
  const t = stripSlash(p)
  if (!t || t === '/') return null
  const idx = t.lastIndexOf('/')
  return idx <= 0 ? '/' : t.slice(0, idx)
}

function ancestorChain(p: string): string[] {
  const out: string[] = []
  let cur = parentPath(p)
  while (cur) {
    out.push(cur)
    if (cur === '/') break
    cur = parentPath(cur)
  }
  return out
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

/** 识别网盘分类目录下成批的单片/单剧/季文件夹，默认折叠以免几百部影片目录刷屏。 */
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

function matchRoot(plexPrefix: string, serverId: string | null) {
  const norm = stripSlash(plexPrefix) || '/'
  return candidates.value.plex_roots
    .filter(r => {
      if (serverId && r.server_id && r.server_id !== serverId) return false
      const rn = stripSlash(r.path) || '/'
      return norm === rn || norm.startsWith(`${rn}/`)
    })
    .sort((a, b) => b.path.length - a.path.length)[0]
}

function makeRow(item: CloudPathMappingInput): EditableRow {
  rowSeq += 1
  const root = matchRoot(item.plex_prefix, item.server_id)
  return {
    rowId: `row-${rowSeq}`,
    plexPrefix: item.plex_prefix,
    serverId: item.server_id ?? root?.server_id ?? null,
    plexSubdirs: [],
    loadingPlex: false,
    storage: item.storage,
    cloudPrefix: item.cloud_prefix,
    cloudSubdirs: [],
    expandCloudLeafDirs: false,
    loadingCloud: false,
  }
}

async function loadPlexSubdirs(row: EditableRow) {
  const root = matchRoot(row.plexPrefix, row.serverId)
  if (!row.plexPrefix || !root) {
    row.plexSubdirs = []
    return
  }
  row.loadingPlex = true
  try {
    const res = await props.api.getCloudMappingCandidates({
      plex_server: root.server_name || undefined,
      plex_section_id: root.library_id,
      plex_parent: row.plexPrefix,
    })
    if (res.ok && res.data) row.plexSubdirs = res.data.plex_subdirs
  } finally {
    row.loadingPlex = false
  }
}

async function loadCloudDirs(row: EditableRow, parent?: string) {
  if (!row.storage) {
    row.cloudSubdirs = []
    return
  }
  row.loadingCloud = true
  try {
    const res = await props.api.getCloudMappingCandidates({
      storage: row.storage,
      cloud_parent: parent || row.cloudPrefix || '/',
    })
    if (res.ok && res.data) {
      row.cloudSubdirs = res.data.cloud_dirs.map(d => d.path)
      loadError.value = res.data.cloud_error ?? null
    } else if (!res.ok) {
      loadError.value = res.message
    }
  } finally {
    row.loadingCloud = false
  }
}

async function loadCandidates(force = false) {
  if (loadingCandidates.value || (candidatesLoaded.value && !force)) return
  loadingCandidates.value = true
  loadError.value = null
  try {
    const res = await props.api.getCloudMappingCandidates()
    if (res.ok && res.data) {
      candidates.value = res.data
      candidatesLoaded.value = true
      await Promise.all(rows.value.map(r => Promise.all([loadPlexSubdirs(r), loadCloudDirs(r, r.cloudPrefix || '/')])))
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
    for (const r of rows.value) {
      if (r.plexPrefix) void loadPlexSubdirs(r)
      if (r.storage) void loadCloudDirs(r, r.cloudPrefix || '/')
    }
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
  vis => (vis ? void loadCandidates() : (previews.value = null)),
  { immediate: true },
)

const currentInputs = computed(() => toInputs(rows.value))
const currentSig = computed(() => cloudMappingsSignature(currentInputs.value))
const directoryError = computed(
  () => loadError.value || candidates.value.plex_error || candidates.value.cloud_error || null,
)
const hasConfigured = computed(() =>
  rows.value.some(r => r.plexPrefix.trim() && r.storage.trim() && r.cloudPrefix.trim()),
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

const multiPlex = computed(() => new Set(candidates.value.plex_roots.map(r => r.server_id || r.server_name)).size > 1)
const encodePlex = (key: string, path: string) => (key ? `${key}::${path}` : path)
const rowRoot = (row: EditableRow) => matchRoot(row.plexPrefix, row.serverId)
const plexValue = (row: EditableRow) =>
  row.plexPrefix ? encodePlex(row.serverId || rowRoot(row)?.server_name || '', row.plexPrefix) : ''
const canStepUpPlex = (row: EditableRow) => {
  const root = rowRoot(row)
  return Boolean(root) && stripSlash(row.plexPrefix) !== stripSlash(root!.path)
}

function plexOptions(row: EditableRow): DirectorySelectOption[] {
  const seen = new Set<string>()
  const out: DirectorySelectOption[] = []
  const curVal = plexValue(row)
  const root = rowRoot(row)
  const serverName = root?.server_name || ''
  const rk = row.serverId || serverName
  const pushOpt = (opt: DirectorySelectOption, front = false) => {
    if (!opt.value || seen.has(opt.value)) return
    seen.add(opt.value)
    if (front) out.unshift(opt)
    else out.push(opt)
  }

  const groupedRoots = new Map<string, { server_name: string; path: string; titles: string[]; isStrmNamed: boolean }>()
  for (const r of candidates.value.plex_roots) {
    const val = encodePlex(r.server_id || r.server_name, r.path)
    const existing = groupedRoots.get(val)
    if (existing) {
      if (r.library_title && !existing.titles.includes(r.library_title)) existing.titles.push(r.library_title)
    } else {
      groupedRoots.set(val, {
        server_name: r.server_name,
        path: r.path,
        titles: r.library_title ? [r.library_title] : [],
        isStrmNamed: r.path.toLowerCase().includes('strm') || (r.library_title || '').toLowerCase().includes('strm'),
      })
    }
  }
  const sortedRoots = [...groupedRoots.entries()].sort((a, b) => Number(b[1].isStrmNamed) - Number(a[1].isStrmNamed))

  for (const [val, info] of sortedRoots) {
    const srvPrefix = multiPlex.value ? `${info.server_name} · ` : ''
    const compact = formatCompactPath(info.path)
    const libLabel = info.titles.join(' / ')
    const primaryTitle =
      info.titles.find(t => t.toLowerCase().includes('strm')) ||
      [...info.titles].sort((a, b) => a.length - b.length)[0] ||
      ''
    const compactBadge =
      info.titles.length > 1 ? `${primaryTitle} +${info.titles.length - 1}` : primaryTitle || '媒体库'
    pushOpt({
      value: val,
      title: libLabel ? `${srvPrefix}${info.path}（${libLabel}）` : `${srvPrefix}${info.path}`,
      label: `${srvPrefix}${compact}`,
      selectionLabel: `${srvPrefix}${compact}`,
      fullPath: info.path,
      badge: compactBadge,
    })
  }

  if (row.plexPrefix) {
    const srvPrefix = multiPlex.value && serverName ? `${serverName} · ` : ''
    const compact = formatCompactPath(row.plexPrefix)
    pushOpt(
      {
        value: curVal,
        title: `${srvPrefix}${row.plexPrefix}`,
        label: `${srvPrefix}${compact}`,
        selectionLabel: `${srvPrefix}${compact}`,
        fullPath: row.plexPrefix,
        badge: '当前已选',
      },
      true,
    )
    if (root) {
      for (const anc of ancestorChain(row.plexPrefix)) {
        const rootNorm = stripSlash(root.path) || '/'
        const ancNorm = stripSlash(anc) || '/'
        if (ancNorm === rootNorm || !ancNorm.startsWith(`${rootNorm}/`)) break
        const ancCompact = formatCompactPath(anc)
        pushOpt({
          value: encodePlex(rk, anc),
          title: `${srvPrefix}${anc}`,
          label: `${srvPrefix}${ancCompact}`,
          selectionLabel: `${srvPrefix}${ancCompact}`,
          fullPath: anc,
          badge: '上级目录',
        })
      }
    }
  }

  const srvPrefix = multiPlex.value && serverName ? `${serverName} · ` : ''
  for (const sub of row.plexSubdirs) {
    pushOpt({
      value: encodePlex(rk, sub),
      title: `${srvPrefix}${sub}`,
      label: `${srvPrefix}${pathBasename(sub)}`,
      selectionLabel: `${srvPrefix}${formatCompactPath(sub)}`,
      fullPath: sub,
      badge: '下级目录',
      isChild: true,
    })
  }
  return out
}

function shouldCollapseCloudSubdirs(row: EditableRow): boolean {
  return Boolean(
    row.cloudPrefix && row.cloudPrefix !== '/' && !row.expandCloudLeafDirs && isMassMediaLeafList(row.cloudSubdirs),
  )
}

function cloudOptions(row: EditableRow): DirectorySelectOption[] {
  const seen = new Set<string>()
  const out: DirectorySelectOption[] = []
  const pushPath = (p: string, kind: 'current' | 'ancestor' | 'root' | 'subdir') => {
    if (!p || seen.has(p)) return
    seen.add(p)
    const isRoot = p === '/'
    const badge =
      kind === 'current'
        ? '当前已选'
        : kind === 'ancestor'
          ? '上级目录'
          : kind === 'subdir'
            ? '下级目录'
            : isRoot
              ? '根目录'
              : undefined
    const compact = isRoot ? '/（根目录）' : formatCompactPath(p)
    out.push({
      value: p,
      title: isRoot ? '/（根目录）' : p,
      label: kind === 'subdir' ? pathBasename(p) : compact,
      selectionLabel: compact,
      fullPath: isRoot ? '/' : p,
      badge,
      isChild: kind === 'subdir',
    })
  }

  if (row.cloudPrefix) pushPath(row.cloudPrefix, 'current')
  for (const anc of ancestorChain(row.cloudPrefix)) {
    pushPath(anc, anc === '/' ? 'root' : 'ancestor')
  }
  pushPath('/', 'root')
  if (!shouldCollapseCloudSubdirs(row)) {
    for (const sub of row.cloudSubdirs) pushPath(sub, 'subdir')
  }
  return out
}

function selectPlex(row: EditableRow, encoded: string) {
  const sep = encoded.indexOf('::')
  const serverKey = sep < 0 ? '' : encoded.slice(0, sep)
  row.plexPrefix = sep < 0 ? encoded : encoded.slice(sep + 2)
  const matched = matchRoot(row.plexPrefix, serverKey || null) ?? matchRoot(row.plexPrefix, null)
  if (matched) row.serverId = matched.server_id
  void loadPlexSubdirs(row)
  emit('update:mappings', toInputs(rows.value))
}

function selectStorage(row: EditableRow, storageId: string) {
  row.storage = storageId || ''
  row.cloudPrefix = row.storage ? '/' : ''
  row.cloudSubdirs = []
  row.expandCloudLeafDirs = false
  if (row.storage) void loadCloudDirs(row, '/')
  emit('update:mappings', toInputs(rows.value))
}

function selectCloud(row: EditableRow, nextPath: string) {
  row.cloudPrefix = nextPath || '/'
  row.expandCloudLeafDirs = false
  void loadCloudDirs(row, row.cloudPrefix)
  emit('update:mappings', toInputs(rows.value))
}

function addRow() {
  const used = new Set(rows.value.map(r => r.plexPrefix))
  const defRoot = candidates.value.plex_roots.find(r => !used.has(r.path) && r.path.toLowerCase().includes('strm'))
  const defStorage = candidates.value.storages.length === 1 ? candidates.value.storages[0].id : ''
  const row = makeRow({
    plex_prefix: defRoot?.path ?? '',
    server_id: defRoot?.server_id ?? null,
    storage: defStorage,
    cloud_prefix: defStorage ? '/' : '',
  })
  rows.value.push(row)
  if (row.plexPrefix) void loadPlexSubdirs(row)
  if (row.storage) void loadCloudDirs(row, '/')
  emit('update:mappings', toInputs(rows.value))
}

function removeRow(id: string) {
  rows.value = rows.value.filter(r => r.rowId !== id)
  emit('update:mappings', toInputs(rows.value))
}

async function runPreview() {
  if (hasIncomplete.value || !hasConfigured.value)
    return void props.toast?.warning?.('请把每一条对应的 Plex 目录、网盘存储和网盘目录都选完整')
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
          <div class="cv-desc mt-1">删除网盘文件与同步移除 STRM 共用这里的目录对应，改动后先试算再保存。</div>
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

              <div class="d-flex flex-column ga-1 cv-min-0">
                <span class="cv-field-label">Plex STRM 目录</span>
                <VSelect
                  :model-value="plexValue(row) || null"
                  :items="plexOptions(row)"
                  :loading="row.loadingPlex"
                  item-title="title"
                  item-value="value"
                  aria-label="Plex STRM 目录"
                  color="primary"
                  density="compact"
                  hide-details
                  no-data-text="未检测到 Plex 媒体库目录"
                  persistent-placeholder
                  placeholder="选择 Plex 的 STRM 目录"
                  variant="outlined"
                  @update:model-value="selectPlex(row, String($event || ''))"
                >
                  <template #selection="{ item }">
                    <span class="cv-dir-selection text-truncate" :title="item.raw.fullPath || item.title">
                      {{ item.raw.selectionLabel || item.title }}
                    </span>
                  </template>
                  <template #item="{ props: itemProps, item }">
                    <VListItem v-bind="itemProps" :title="undefined" :aria-label="item.raw.fullPath">
                      <div class="cv-dir-option__head" :title="item.raw.fullPath">
                        <span class="cv-dir-option__name">
                          <span v-if="item.raw.isChild" class="cv-dir-option__arrow" aria-hidden="true">↳</span>
                          {{ item.raw.label }}
                        </span>
                        <span v-if="item.raw.badge" class="cv-dir-option__badge cv-no-shrink">{{
                          item.raw.badge
                        }}</span>
                      </div>
                    </VListItem>
                  </template>
                </VSelect>
                <VBtn
                  v-if="canStepUpPlex(row)"
                  color="default"
                  size="x-small"
                  variant="tonal"
                  prepend-icon="mdi-arrow-u-left-top"
                  class="align-self-start mt-1"
                  @click="
                    parentPath(row.plexPrefix) &&
                    selectPlex(
                      row,
                      encodePlex(row.serverId || rowRoot(row)?.server_name || '', parentPath(row.plexPrefix)!),
                    )
                  "
                  >返回上一级 Plex 目录</VBtn
                >
              </div>

              <VIcon
                icon="mdi-swap-horizontal"
                size="18"
                class="cv-mapping-arrow text-medium-emphasis"
                aria-hidden="true"
              />

              <div class="cv-mapping-cloud-pair">
                <div class="d-flex flex-column ga-1 cv-min-0">
                  <span class="cv-field-label">网盘存储</span>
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
                <div class="d-flex flex-column ga-1 cv-min-0">
                  <span class="cv-field-label">网盘对应目录</span>
                  <VSelect
                    :model-value="row.cloudPrefix || null"
                    :items="cloudOptions(row)"
                    :disabled="!row.storage"
                    :loading="row.loadingCloud"
                    item-title="title"
                    item-value="value"
                    aria-label="网盘对应目录"
                    color="primary"
                    density="compact"
                    hide-details
                    no-data-text="该目录下没有子文件夹"
                    persistent-placeholder
                    :placeholder="row.storage ? '选择网盘目录' : '请先选择网盘存储'"
                    variant="outlined"
                    @update:model-value="selectCloud(row, String($event || '/'))"
                  >
                    <template #selection="{ item }">
                      <span class="cv-dir-selection text-truncate" :title="item.raw.fullPath || item.title">
                        {{ item.raw.selectionLabel || item.title }}
                      </span>
                    </template>
                    <template #item="{ props: itemProps, item }">
                      <VListItem v-bind="itemProps" :title="undefined" :aria-label="item.raw.fullPath">
                        <div class="cv-dir-option__head" :title="item.raw.fullPath">
                          <span class="cv-dir-option__name">
                            <span v-if="item.raw.isChild" class="cv-dir-option__arrow" aria-hidden="true">↳</span>
                            {{ item.raw.label }}
                          </span>
                          <span v-if="item.raw.badge" class="cv-dir-option__badge cv-no-shrink">{{
                            item.raw.badge
                          }}</span>
                        </div>
                      </VListItem>
                    </template>
                  </VSelect>
                  <div
                    v-if="(row.cloudPrefix && row.cloudPrefix !== '/') || shouldCollapseCloudSubdirs(row)"
                    class="d-flex flex-wrap align-center ga-2 mt-1"
                  >
                    <VBtn
                      v-if="row.cloudPrefix && row.cloudPrefix !== '/'"
                      color="default"
                      size="x-small"
                      variant="tonal"
                      prepend-icon="mdi-arrow-u-left-top"
                      @click="parentPath(row.cloudPrefix) && selectCloud(row, parentPath(row.cloudPrefix)!)"
                      >返回上一级网盘目录</VBtn
                    >
                    <VBtn
                      v-if="shouldCollapseCloudSubdirs(row)"
                      color="default"
                      size="x-small"
                      variant="text"
                      class="cv-num"
                      @click="row.expandCloudLeafDirs = true"
                      >展开 {{ row.cloudSubdirs.length }} 个下级目录</VBtn
                    >
                  </div>
                </div>
              </div>

              <VBtn
                aria-label="移除这条目录对应"
                color="default"
                icon
                size="small"
                variant="text"
                class="cv-mapping-remove"
                @click="removeRow(row.rowId)"
              >
                <VIcon icon="mdi-close" size="18" />
              </VBtn>
            </div>
          </div>
          <div v-else class="cv-meta">还没有配置目录对应，请先点「添加对应」选择 Plex STRM 目录和对应的网盘目录。</div>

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
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1.35fr) auto;
  align-items: start;
  gap: 0.5rem;
}
.cv-mapping-mobile-head {
  display: none;
}
.cv-field-label {
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity, 0.72));
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 500;
}
.cv-dir-selection {
  max-inline-size: 100%;
  font-size: var(--mp-text-subbody, 0.8125rem);
}
.cv-dir-option__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  min-inline-size: 0;
}
.cv-dir-option__name {
  flex: 1 1 auto;
  min-inline-size: 0;
  overflow: hidden;
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 600;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cv-dir-option__arrow {
  margin-inline-end: 0.25rem;
  color: rgba(var(--v-theme-on-surface), 0.45);
  font-weight: 400;
}
.cv-dir-option__badge {
  max-inline-size: 8.5rem;
  overflow: hidden;
  padding: 0.06rem 0.38rem;
  border-radius: 0.25rem;
  background: rgba(var(--v-theme-on-surface), 0.07);
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity, 0.72));
  font-size: var(--mp-text-micro, 0.6875rem);
  font-weight: 500;
  line-height: 1.35;
  text-overflow: ellipsis;
}
.cv-mapping-cloud-pair {
  display: grid;
  grid-template-columns: minmax(7.5rem, 0.75fr) minmax(0, 1fr);
  align-items: start;
  gap: 0.5rem;
  min-inline-size: 0;
}
.cv-mapping-arrow {
  margin-block-start: 1.85rem;
}
.cv-mapping-remove {
  margin-block-start: 1.35rem;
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

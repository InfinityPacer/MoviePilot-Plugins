<script setup lang="ts">
import {
  buildMockCloudCandidates,
  buildMockCloudMappings,
  buildMockCloudPreview,
  buildMockDownloaders,
  buildMockReleasePreview,
  buildMockStatusData,
  buildSamplePluginKey,
  submitMockReleaseLocalConfirm,
} from '@cirvel-mock-scenarios'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import { createCirvelApi, notifyCirvelStatusChanged } from '@/data/cirvelApi'
import {
  cloneConfigDraft,
  formatMaskedKey,
  normalizeConfigDraft,
  serializeConfigPayload,
  type CirvelConfigDraft,
} from '@/data/configModel'
import { ensureSentencePeriod, formatBytes } from '@/data/formatters'
import { copyToClipboard, useHostBridge } from '@/data/hostBridge'
import { splitBreakablePath } from '@/data/pendingMeta'
import type {
  CirvelPluginConfig,
  CloudDirectoryCandidate,
  CloudMappingCandidatesData,
  CloudMappingPreviewData,
  CloudMappingPreviewItem,
  CloudPathMapping,
  CloudPathMappingInput,
  DownloaderStatusItem,
  HostPluginApi,
  HostPluginSdk,
  PlexDirectoryCandidate,
  ReleasePreviewData,
  ReleasePreviewGroup,
  SettingsSaveBarState,
} from '@/types/cirvel'

import '@/styles/layout.css'

const props = withDefaults(
  defineProps<{
    initialConfig?: Record<string, unknown> | null
    api?: HostPluginApi
    hostSdk?: HostPluginSdk | null
    pluginId?: string
    nestedInDialog?: boolean
    loading?: boolean
  }>(),
  {
    initialConfig: null,
    api: () => ({}),
    hostSdk: null,
    pluginId: 'Cirvel',
    nestedInDialog: false,
    loading: false,
  },
)

const emit = defineEmits<{
  saved: [CirvelPluginConfig]
  'update:dirty': [boolean]
  'update:save-state': [SettingsSaveBarState]
}>()

const bridge = useHostBridge(props)
const cirvelApi = createCirvelApi(bridge.getApi, bridge.getPluginId)

const baseline = ref<CirvelConfigDraft>(normalizeConfigDraft(props.initialConfig))
const draft = reactive<CirvelConfigDraft>(normalizeConfigDraft(props.initialConfig))

watch(
  () => props.initialConfig,
  next => {
    const normalized = normalizeConfigDraft(next)
    baseline.value = cloneConfigDraft(normalized)
    Object.assign(draft, cloneConfigDraft(normalized))
    saveError.value = null
  },
  { deep: true },
)

const tagInput = ref('')
const showKey = ref(false)
const keyCopied = ref(false)
const keyRevision = ref(0)
const rotatingKey = ref(false)
const backfillingPlexmatch = ref(false)
const sendingTestNotify = ref(false)
const testNotifyError = ref<string | null>(null)
const savingAll = ref(false)
const saveError = ref<string | null>(null)
let copyTimer: ReturnType<typeof setTimeout> | undefined
let mappingRowSeq = 0

const downloaders = ref<DownloaderStatusItem[]>([])
const loadingDownloaders = ref(false)
const downloadersLoaded = ref(false)
const downloadersError = ref(false)

/** 可编辑的单条网盘目录对应行（支持基于候选列表选择根目录与下钻子目录，自动携带 server_id）。 */
interface EditableCloudMappingRow {
  rowId: string
  plexPrefix: string
  serverId: string | null
  plexServerName: string
  plexSectionId: string
  plexSubdirs: string[]
  loadingPlexSubdirs: boolean
  storage: string
  cloudPrefix: string
  cloudSubdirs: CloudDirectoryCandidate[]
  loadingCloudDirs: boolean
}

const cloudCandidates = ref<CloudMappingCandidatesData>({
  plex_roots: [],
  plex_subdirs: [],
  plex_error: null,
  storages: [],
  cloud_dirs: [],
  cloud_error: null,
})
const cloudCandidatesLoaded = ref(false)
const loadingCloudCandidates = ref(false)
const cloudLoadError = ref<string | null>(null)
const cloudBaselineMappings = ref<CloudPathMappingInput[]>([])
const cloudRows = ref<EditableCloudMappingRow[]>([])
const previewingCloud = ref(false)
const cloudPreviews = ref<CloudMappingPreviewData[] | null>(null)
const cloudPreviewCheckedSig = ref('[]')

const releasePreview = ref<ReleasePreviewData | null>(null)
const loadingReleasePreview = ref(false)
const releasePreviewError = ref<string | null>(null)
const confirmingRelease = ref(false)
const refreshingSeedDays = ref(false)
const keptLocalCount = ref(0)
const restoringKeptLocal = ref(false)
const keepLocalGroupIds = ref<string[]>([])
const showReleaseChecklist = ref(false)
const manualChecklistOpen = ref(false)

/** 需要插件处于运行态才能执行的动作权限；插件未启用或启用尚未保存时一律禁用并显式给出原因。 */
const runtimeActionsEnabled = computed(() => draft.enabled && baseline.value.enabled)
const runtimeActionBlockedReason = computed<string | null>(() => {
  if (!draft.enabled) return '启用插件后可用'
  if (!baseline.value.enabled) return '保存启用后可用'
  return null
})

function formatDownloaderType(rawType: string): string {
  const lower = rawType.trim().toLowerCase()
  if (lower === 'qbittorrent') return 'qBittorrent'
  if (lower === 'transmission') return 'Transmission'
  if (lower === 'rtorrent') return 'rTorrent'
  return rawType.trim()
}

function shouldShowDownloaderType(item: DownloaderStatusItem): boolean {
  const label = formatDownloaderType(item.type)
  if (!label) return false
  return item.name.trim().toLowerCase() !== label.toLowerCase()
}

async function loadDownloaders() {
  if (loadingDownloaders.value) return
  loadingDownloaders.value = true
  downloadersError.value = false
  try {
    if (__CIRVEL_MOCK__) {
      downloaders.value = buildMockDownloaders()
      downloadersLoaded.value = true
      return
    }
    const res = await cirvelApi.getDownloaders()
    if (res.ok && Array.isArray(res.data)) {
      downloaders.value = res.data
      downloadersLoaded.value = true
    } else {
      downloadersError.value = true
    }
  } finally {
    loadingDownloaders.value = false
  }
}

function toMappingInputs(rows: EditableCloudMappingRow[]): CloudPathMappingInput[] {
  return rows.map(row => ({
    plex_prefix: row.plexPrefix.trim(),
    storage: row.storage.trim(),
    cloud_prefix: row.cloudPrefix.trim(),
    server_id: row.serverId,
  }))
}

function mappingSig(items: CloudPathMappingInput[]): string {
  return JSON.stringify(items.map(item => [item.plex_prefix, item.storage, item.cloud_prefix, item.server_id ?? '']))
}

function stripTrailingSlashes(path: string): string {
  let end = path.length
  while (end > 0 && path[end - 1] === '/') end -= 1
  return path.slice(0, end)
}

function findMatchingPlexRoot(
  plexPrefix: string,
  serverId: string | null,
  roots: PlexDirectoryCandidate[],
): PlexDirectoryCandidate | undefined {
  const norm = stripTrailingSlashes(plexPrefix) || '/'
  return roots
    .filter(root => {
      if (serverId && root.server_id && root.server_id !== serverId) return false
      const rootNorm = stripTrailingSlashes(root.path) || '/'
      return norm === rootNorm || norm.startsWith(`${rootNorm}/`)
    })
    .sort((a, b) => b.path.length - a.path.length)[0]
}

function createEditableRowFromMapping(mapping: CloudPathMapping): EditableCloudMappingRow {
  mappingRowSeq += 1
  const root = findMatchingPlexRoot(mapping.plex_prefix, mapping.server_id, cloudCandidates.value.plex_roots)
  return {
    rowId: mapping.mapping_id || `row-${mappingRowSeq}`,
    plexPrefix: mapping.plex_prefix,
    serverId: mapping.server_id ?? root?.server_id ?? null,
    plexServerName: root?.server_name ?? '',
    plexSectionId: root?.library_id ?? '',
    plexSubdirs: [],
    loadingPlexSubdirs: false,
    storage: mapping.storage,
    cloudPrefix: mapping.cloud_prefix,
    cloudSubdirs: [],
    loadingCloudDirs: false,
  }
}

async function loadPlexSubdirsForRow(row: EditableCloudMappingRow) {
  if (__CIRVEL_MOCK__ || !row.plexPrefix || !row.plexSectionId) {
    row.plexSubdirs = []
    return
  }
  row.loadingPlexSubdirs = true
  try {
    const res = await cirvelApi.getCloudMappingCandidates({
      plex_server: row.plexServerName || undefined,
      plex_section_id: row.plexSectionId,
      plex_parent: row.plexPrefix,
    })
    if (res.ok && res.data) {
      row.plexSubdirs = res.data.plex_subdirs
    }
  } finally {
    row.loadingPlexSubdirs = false
  }
}

async function loadCloudDirsForRow(row: EditableCloudMappingRow, parentPath?: string) {
  if (!row.storage) {
    row.cloudSubdirs = []
    return
  }
  if (__CIRVEL_MOCK__) {
    row.cloudSubdirs = buildMockCloudCandidates().cloud_dirs
    return
  }
  const parent = parentPath || row.cloudPrefix || '/'
  row.loadingCloudDirs = true
  try {
    const res = await cirvelApi.getCloudMappingCandidates({
      storage: row.storage,
      cloud_parent: parent,
    })
    if (res.ok && res.data) {
      row.cloudSubdirs = res.data.cloud_dirs
      cloudLoadError.value = res.data.cloud_error ?? null
    } else if (!res.ok) {
      cloudLoadError.value = res.message
    }
  } finally {
    row.loadingCloudDirs = false
  }
}

async function loadCloudSectionData(force = false) {
  if (loadingCloudCandidates.value) return
  if (cloudCandidatesLoaded.value && !force) return
  loadingCloudCandidates.value = true
  cloudLoadError.value = null

  try {
    if (__CIRVEL_MOCK__) {
      cloudCandidates.value = buildMockCloudCandidates()
      const mockMappings = buildMockCloudMappings()
      cloudRows.value = mockMappings.mappings.map(createEditableRowFromMapping)
      cloudBaselineMappings.value = toMappingInputs(cloudRows.value)
      cloudPreviewCheckedSig.value = mappingSig(cloudBaselineMappings.value)
      for (const row of cloudRows.value) {
        row.cloudSubdirs = cloudCandidates.value.cloud_dirs
      }
      cloudCandidatesLoaded.value = true
      return
    }

    const [candRes, mapRes] = await Promise.all([cirvelApi.getCloudMappingCandidates(), cirvelApi.getCloudMappings()])
    if (candRes.ok && candRes.data) {
      cloudCandidates.value = candRes.data
    } else if (!candRes.ok) {
      cloudLoadError.value = candRes.message
    }

    if (mapRes.ok && mapRes.data) {
      cloudRows.value = mapRes.data.mappings.map(createEditableRowFromMapping)
      cloudBaselineMappings.value = toMappingInputs(cloudRows.value)
      cloudPreviewCheckedSig.value = mappingSig(cloudBaselineMappings.value)
      await Promise.all(
        cloudRows.value.map(row =>
          Promise.all([loadPlexSubdirsForRow(row), loadCloudDirsForRow(row, row.cloudPrefix || '/')]),
        ),
      )
    } else if (!mapRes.ok) {
      cloudLoadError.value = mapRes.message
    }
    cloudCandidatesLoaded.value = true
  } finally {
    loadingCloudCandidates.value = false
  }
}

async function loadReleasePreviewData(force = false) {
  if (loadingReleasePreview.value) return
  if (releasePreview.value && !force) return
  loadingReleasePreview.value = true
  releasePreviewError.value = null
  try {
    if (__CIRVEL_MOCK__) {
      releasePreview.value = buildMockReleasePreview()
      showReleaseChecklist.value =
        manualChecklistOpen.value || (draft.releaseLocalEnabled && !releasePreview.value.confirmed)
      return
    }

    const res = await cirvelApi.getReleasePreview()
    if (res.ok && res.data) {
      releasePreview.value = res.data
      // 已确认开启时保持收起，仅在首次未确认或用户主动点「重新核对」时展开清单。
      showReleaseChecklist.value = manualChecklistOpen.value || (draft.releaseLocalEnabled && !res.data.confirmed)
    } else {
      releasePreviewError.value = res.message
    }
  } finally {
    loadingReleasePreview.value = false
  }
}

async function loadKeptLocalStatus() {
  if (__CIRVEL_MOCK__) {
    keptLocalCount.value = buildMockStatusData('normal')?.release_local.kept_local_count ?? 0
    return
  }
  const res = await cirvelApi.getStatus()
  if (res.ok && res.data) {
    keptLocalCount.value = Math.max(0, res.data.release_local.kept_local_count ?? 0)
  }
}

const showCloudDirMapping = computed(() => draft.cloudDeleteEnabled || draft.cloudStrmRemoveEnabled)
const showProtectedTags = computed(
  () => draft.linkedCleanupEnabled || draft.cloudDeleteEnabled || draft.releaseLocalEnabled,
)
const cloudDirectoryError = computed(
  () => cloudLoadError.value || cloudCandidates.value.plex_error || cloudCandidates.value.cloud_error || null,
)

watch(
  showCloudDirMapping,
  visible => {
    if (visible) {
      void loadCloudSectionData()
    } else {
      cloudPreviews.value = null
    }
  },
  { immediate: true },
)

watch(
  () => draft.releaseLocalEnabled,
  enabled => {
    if (enabled) {
      void loadReleasePreviewData()
      void loadKeptLocalStatus()
      if (releasePreview.value !== null && !releasePreview.value.confirmed) {
        showReleaseChecklist.value = true
      }
    } else {
      manualChecklistOpen.value = false
      showReleaseChecklist.value = false
    }
  },
  { immediate: true },
)

onMounted(() => {
  void loadDownloaders()
  if (showCloudDirMapping.value) void loadCloudSectionData()
  if (draft.releaseLocalEnabled) {
    void loadReleasePreviewData()
    void loadKeptLocalStatus()
  }
})

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})

const cardVariant = computed(() => (props.nestedInDialog ? 'flat' : 'elevated'))
const cardClass = computed(() => (props.nestedInDialog ? 'border cv-glass-card' : 'cv-glass-card'))

const configDirtyCount = computed(() => {
  const base = baseline.value
  let count = 0
  if (draft.enabled !== base.enabled) count += 1
  if (draft.transferRefreshEnabled !== base.transferRefreshEnabled) count += 1
  if (draft.subscribeBackfillEnabled !== base.subscribeBackfillEnabled) count += 1
  if (draft.plexmatchEnabled !== base.plexmatchEnabled) count += 1
  if (draft.linkedCleanupEnabled !== base.linkedCleanupEnabled) count += 1
  if (draft.cloudDeleteEnabled !== base.cloudDeleteEnabled) count += 1
  if (draft.cloudStrmRemoveEnabled !== base.cloudStrmRemoveEnabled) count += 1
  if (draft.releaseLocalEnabled !== base.releaseLocalEnabled) count += 1
  if (Number(draft.releaseLocalMinDays) !== Number(base.releaseLocalMinDays)) count += 1
  if (draft.ingestNotifyEnabled !== base.ingestNotifyEnabled) count += 1
  if (draft.playNotifyEnabled !== base.playNotifyEnabled) count += 1
  if (draft.alertNotifyEnabled !== base.alertNotifyEnabled) count += 1
  if (draft.protectedTags.join('\0') !== base.protectedTags.join('\0')) count += 1
  return count
})

const configDirty = computed(() => configDirtyCount.value > 0)
const currentMappingInputs = computed(() => toMappingInputs(cloudRows.value))
const currentMappingSig = computed(() => mappingSig(currentMappingInputs.value))
const cloudMappingsDirty = computed(
  () => cloudCandidatesLoaded.value && currentMappingSig.value !== mappingSig(cloudBaselineMappings.value),
)
const dirtyCount = computed(() => configDirtyCount.value + (cloudMappingsDirty.value ? 1 : 0))
const isDirty = computed(() => dirtyCount.value > 0)

const hasConfiguredCloudMapping = computed(() =>
  cloudRows.value.some(row => row.plexPrefix.trim() && row.storage.trim() && row.cloudPrefix.trim()),
)
const hasIncompleteCloudMapping = computed(() =>
  cloudRows.value.some(row => {
    const filled = [row.plexPrefix.trim(), row.storage.trim(), row.cloudPrefix.trim()].filter(Boolean).length
    return filled > 0 && filled < 3
  }),
)
const needsCloudPreviewReview = computed(
  () =>
    showCloudDirMapping.value &&
    hasConfiguredCloudMapping.value &&
    cloudMappingsDirty.value &&
    cloudPreviewCheckedSig.value !== currentMappingSig.value,
)

const saveBlockedReason = computed<string | null>(() => {
  if (dirtyCount.value === 0) return null
  if (showCloudDirMapping.value && hasIncompleteCloudMapping.value) {
    return '网盘目录对应还有未选完整的项，请补齐或移除'
  }
  if (needsCloudPreviewReview.value) {
    if (!runtimeActionsEnabled.value) {
      return '启用插件并试算网盘目录对应后才能保存'
    }
    return '请先点「试算对应结果」核对后再保存'
  }
  return null
})

watch([() => JSON.stringify(draft), currentMappingSig], () => {
  if (saveError.value) saveError.value = null
})

const saveBarState = computed<SettingsSaveBarState>(() => ({
  dirtyCount: dirtyCount.value,
  saving: savingAll.value,
  blockedReason: saveBlockedReason.value,
  saveError: saveError.value,
}))

watch(
  isDirty,
  dirty => {
    emit('update:dirty', dirty)
  },
  { immediate: true },
)

watch(
  saveBarState,
  state => {
    emit('update:save-state', state)
  },
  { immediate: true },
)

const multiPlexServers = computed(() => {
  const keys = new Set(cloudCandidates.value.plex_roots.map(item => item.server_id || item.server_name))
  return keys.size > 1
})

function encodePlexOptionValue(serverKey: string, path: string): string {
  return `${serverKey}::${path}`
}

function decodePlexOptionValue(raw: string): { serverKey: string; path: string } {
  const sep = raw.indexOf('::')
  if (sep < 0) return { serverKey: '', path: raw }
  return { serverKey: raw.slice(0, sep), path: raw.slice(sep + 2) }
}

function plexRowSelectValue(row: EditableCloudMappingRow): string {
  if (!row.plexPrefix) return ''
  const serverKey = row.serverId || row.plexServerName
  return serverKey ? encodePlexOptionValue(serverKey, row.plexPrefix) : row.plexPrefix
}

function buildPlexOptionsForRow(row: EditableCloudMappingRow): Array<{ title: string; value: string }> {
  const seen = new Set<string>()
  const options: Array<{ title: string; value: string }> = []

  // 多台 Plex 共享同名路径（如 /strm）时按「服务器 + 路径」区分，每台服务器都能独立选择。
  for (const root of cloudCandidates.value.plex_roots) {
    const serverKey = root.server_id || root.server_name
    const optVal = serverKey ? encodePlexOptionValue(serverKey, root.path) : root.path
    if (seen.has(optVal)) continue
    seen.add(optVal)
    const label = multiPlexServers.value
      ? `${root.server_name} · ${root.path}（${root.library_title}）`
      : `${root.path}（${root.library_title}）`
    options.push({ title: label, value: optVal })
  }

  const rowServerKey = row.serverId || row.plexServerName
  for (const sub of row.plexSubdirs) {
    const optVal = rowServerKey ? encodePlexOptionValue(rowServerKey, sub) : sub
    if (seen.has(optVal)) continue
    seen.add(optVal)
    const label = multiPlexServers.value && row.plexServerName ? `${row.plexServerName} · ${sub}` : sub
    options.push({ title: label, value: optVal })
  }

  const currentVal = plexRowSelectValue(row)
  if (currentVal && !seen.has(currentVal)) {
    const label =
      multiPlexServers.value && row.plexServerName ? `${row.plexServerName} · ${row.plexPrefix}` : row.plexPrefix
    options.unshift({ title: label, value: currentVal })
  }
  return options
}

function buildCloudDirOptionsForRow(row: EditableCloudMappingRow): Array<{ title: string; value: string }> {
  const seen = new Set<string>()
  const options: Array<{ title: string; value: string }> = []

  if (row.cloudPrefix && !seen.has(row.cloudPrefix)) {
    seen.add(row.cloudPrefix)
    options.push({ title: row.cloudPrefix, value: row.cloudPrefix })
  }
  if (!seen.has('/')) {
    seen.add('/')
    options.push({ title: '/（根目录）', value: '/' })
  }
  for (const dir of row.cloudSubdirs) {
    if (seen.has(dir.path)) continue
    seen.add(dir.path)
    options.push({ title: dir.path, value: dir.path })
  }
  return options
}

function parentPosixPath(path: string): string | null {
  const trimmed = stripTrailingSlashes(path)
  if (!trimmed || trimmed === '/') return null
  const idx = trimmed.lastIndexOf('/')
  return idx <= 0 ? '/' : trimmed.slice(0, idx)
}

function canStepUpPlex(row: EditableCloudMappingRow): boolean {
  if (!row.plexPrefix) return false
  const root = findMatchingPlexRoot(row.plexPrefix, row.serverId, cloudCandidates.value.plex_roots)
  if (!root) return false
  return stripTrailingSlashes(row.plexPrefix) !== stripTrailingSlashes(root.path)
}

function handleSelectPlexPath(row: EditableCloudMappingRow, nextEncoded: string) {
  const { serverKey, path } = decodePlexOptionValue(nextEncoded || '')
  row.plexPrefix = path
  const matchedRoot =
    findMatchingPlexRoot(path, serverKey || null, cloudCandidates.value.plex_roots) ??
    cloudCandidates.value.plex_roots.find(
      root => (root.server_id === serverKey || root.server_name === serverKey) && path.startsWith(root.path),
    ) ??
    findMatchingPlexRoot(path, null, cloudCandidates.value.plex_roots)
  if (matchedRoot) {
    row.serverId = matchedRoot.server_id
    row.plexServerName = matchedRoot.server_name
    row.plexSectionId = matchedRoot.library_id
    void loadPlexSubdirsForRow(row)
  }
}

function stepUpPlexPath(row: EditableCloudMappingRow) {
  const parent = parentPosixPath(row.plexPrefix)
  if (!parent) return
  const serverKey = row.serverId || row.plexServerName
  handleSelectPlexPath(row, serverKey ? encodePlexOptionValue(serverKey, parent) : parent)
}

function handleSelectStorage(row: EditableCloudMappingRow, storageId: string) {
  row.storage = storageId || ''
  row.cloudPrefix = row.storage ? '/' : ''
  row.cloudSubdirs = []
  if (row.storage) {
    void loadCloudDirsForRow(row, '/')
  }
}

function handleSelectCloudPrefix(row: EditableCloudMappingRow, nextPath: string) {
  row.cloudPrefix = nextPath || '/'
  void loadCloudDirsForRow(row, row.cloudPrefix)
}

function stepUpCloudPrefix(row: EditableCloudMappingRow) {
  const parent = parentPosixPath(row.cloudPrefix)
  if (!parent) return
  handleSelectCloudPrefix(row, parent)
}

function addCloudMappingRow() {
  mappingRowSeq += 1
  const usedPlex = new Set(cloudRows.value.map(item => item.plexPrefix))
  const defaultRoot = cloudCandidates.value.plex_roots.find(
    root => !usedPlex.has(root.path) && root.path.toLowerCase().includes('strm'),
  )
  const defaultStorage = cloudCandidates.value.storages.length === 1 ? cloudCandidates.value.storages[0].id : ''
  const row: EditableCloudMappingRow = {
    rowId: `row-new-${mappingRowSeq}`,
    plexPrefix: defaultRoot?.path ?? '',
    serverId: defaultRoot?.server_id ?? null,
    plexServerName: defaultRoot?.server_name ?? '',
    plexSectionId: defaultRoot?.library_id ?? '',
    plexSubdirs: [],
    loadingPlexSubdirs: false,
    storage: defaultStorage,
    cloudPrefix: defaultStorage ? '/' : '',
    cloudSubdirs: [],
    loadingCloudDirs: false,
  }
  cloudRows.value.push(row)
  if (row.plexPrefix && row.plexSectionId) void loadPlexSubdirsForRow(row)
  if (row.storage) void loadCloudDirsForRow(row, '/')
}

function removeCloudMappingRow(rowId: string) {
  cloudRows.value = cloudRows.value.filter(item => item.rowId !== rowId)
}

/** 调用真实 POST /cloud-mappings/preview 对每一条目录对应进行试算。 */
async function runCloudMappingPreview() {
  if (!runtimeActionsEnabled.value) return
  if (hasIncompleteCloudMapping.value) {
    bridge.getToast()?.warning?.('请把每一条对应的 Plex 目录、网盘存储和网盘目录都选完整')
    return
  }
  const completeInputs = currentMappingInputs.value.filter(
    item => item.plex_prefix && item.storage && item.cloud_prefix,
  )
  if (completeInputs.length === 0) {
    cloudPreviews.value = []
    cloudPreviewCheckedSig.value = currentMappingSig.value
    return
  }

  previewingCloud.value = true
  try {
    if (__CIRVEL_MOCK__) {
      await new Promise(resolve => setTimeout(resolve, 180))
      cloudPreviews.value = completeInputs.map(input => buildMockCloudPreview({ ...input, sample_limit: 5 }))
      cloudPreviewCheckedSig.value = currentMappingSig.value
      return
    }

    const results = await Promise.all(
      completeInputs.map(input => cirvelApi.previewCloudMapping({ ...input, sample_limit: 5 })),
    )
    const firstError = results.find(res => !res.ok)
    if (firstError && !firstError.ok) {
      bridge.getToast()?.error?.(firstError.message)
      return
    }
    cloudPreviews.value = results.filter(res => res.ok && res.data).map(res => res.data as CloudMappingPreviewData)
    cloudPreviewCheckedSig.value = currentMappingSig.value
  } finally {
    previewingCloud.value = false
  }
}

const releaseConfirmed = computed(() => Boolean(releasePreview.value?.confirmed))
const releaseMinDaysMismatch = computed(
  () =>
    releasePreview.value !== null &&
    Number(draft.releaseLocalMinDays) !== Number(releasePreview.value.min_seeding_days),
)

const keepLocalGroupIdSet = computed(() => new Set(keepLocalGroupIds.value))
const allPreviewGroups = computed<ReleasePreviewGroup[]>(() => releasePreview.value?.groups ?? [])
const activeReleaseItems = computed<ReleasePreviewGroup[]>(() => {
  const kept = keepLocalGroupIdSet.value
  if (kept.size === 0) return allPreviewGroups.value
  return allPreviewGroups.value.filter(item => !kept.has(item.group_id))
})
const excludedReleaseCount = computed(() => allPreviewGroups.value.length - activeReleaseItems.value.length)
const totalReleaseSpaceLabel = computed(() => {
  let sumBytes = 0
  for (const item of activeReleaseItems.value) {
    sumBytes += item.estimated_freed_bytes
  }
  return formatBytes(sumBytes) || '0 B'
})

function formatReleaseSubtitle(item: ReleasePreviewGroup): string {
  const parts: string[] = []
  if (item.year) parts.push(String(item.year))
  if (item.item_count > 1) {
    parts.push(item.media_type === 'tv' ? `共 ${item.item_count} 集` : `共 ${item.item_count} 个文件`)
  }
  return parts.join(' · ')
}

function formatReleaseDaysMeta(item: ReleasePreviewGroup): string {
  if (item.seeding_days === null || item.seeding_days === undefined) return ''
  const days = Math.floor(item.seeding_days)
  return item.torrent_names.length > 0 ? `已做种 ${days} 天` : `整理满 ${days} 天`
}

function normalizeSeedDaysInput() {
  const num = Number(draft.releaseLocalMinDays)
  if (!Number.isFinite(num) || num < 0) {
    draft.releaseLocalMinDays = 7
    return
  }
  draft.releaseLocalMinDays = Math.min(365, Math.round(num))
}

async function saveDaysAndReloadPreview() {
  if (!runtimeActionsEnabled.value) return
  normalizeSeedDaysInput()
  if (__CIRVEL_MOCK__) {
    await loadReleasePreviewData(true)
    return
  }
  refreshingSeedDays.value = true
  try {
    const payload = serializeConfigPayload({
      ...cloneConfigDraft(baseline.value),
      releaseLocalMinDays: draft.releaseLocalMinDays,
    })
    const saveRes = await cirvelApi.savePluginConfig(payload)
    if (!saveRes.ok) {
      bridge.getToast()?.error?.(saveRes.message)
      return
    }
    baseline.value = {
      ...cloneConfigDraft(baseline.value),
      releaseLocalMinDays: draft.releaseLocalMinDays,
    }
    keepLocalGroupIds.value = []
    await loadReleasePreviewData(true)
  } finally {
    refreshingSeedDays.value = false
  }
}

function excludeReleaseItem(groupId: string) {
  if (!keepLocalGroupIdSet.value.has(groupId)) {
    keepLocalGroupIds.value = [...keepLocalGroupIds.value, groupId]
  }
}

function restoreExcludedReleaseItems() {
  keepLocalGroupIds.value = []
}

function openReleaseChecklist() {
  if (!runtimeActionsEnabled.value) return
  manualChecklistOpen.value = true
  showReleaseChecklist.value = true
  void loadReleasePreviewData(true)
}

function closeReleaseChecklist() {
  manualChecklistOpen.value = false
  showReleaseChecklist.value = false
}

async function handleRestoreKeptLocal() {
  if (!runtimeActionsEnabled.value || restoringKeptLocal.value) return
  const count = keptLocalCount.value
  const confirmed = await bridge.confirm({
    type: 'warn',
    title: '重新允许自动释放',
    content: `确定后，这 ${count} 部保留本地的影片会重新进入自动释放候选，满足条件后将自动删除本地文件且无法恢复。`,
    confirmText: '重新允许释放',
    cancelText: '取消',
  })
  if (!confirmed) return

  restoringKeptLocal.value = true
  try {
    if (__CIRVEL_MOCK__) {
      keptLocalCount.value = 0
      bridge.getToast()?.success?.(`已重新允许 ${count} 部影片进入自动释放`)
      return
    }
    const res = await cirvelApi.restoreKeptReleaseLocal()
    if (!res.ok) {
      bridge.getToast()?.error?.(res.message)
      return
    }
    keptLocalCount.value = Math.max(0, res.data?.kept_local_count ?? 0)
    bridge.getToast()?.success?.(res.message || '已重新允许这些影片进入自动释放')
    if (showReleaseChecklist.value) {
      await loadReleasePreviewData(true)
    }
    notifyCirvelStatusChanged()
  } finally {
    restoringKeptLocal.value = false
  }
}

async function confirmEnableReleaseLocal() {
  if (!runtimeActionsEnabled.value) return
  normalizeSeedDaysInput()
  if (releaseMinDaysMismatch.value && !__CIRVEL_MOCK__) {
    bridge.getToast()?.info?.('最少做种天数已改动，请先点「按新天数刷新清单」核对后再确认')
    return
  }
  const count = activeReleaseItems.value.length
  const scheduleHint = 'Cirvel 每小时检查一次，最晚一小时内开始执行'
  const content =
    count > 0
      ? `确认后会释放清单里的 ${count} 部影片（预计腾出 ${totalReleaseSpaceLabel.value}），并开始按做种满 ${draft.releaseLocalMinDays} 天自动执行。${scheduleHint}，删除后无法恢复。`
      : `当前没有立即释放的影片，确认后会开始按做种满 ${draft.releaseLocalMinDays} 天自动执行。${scheduleHint}，删除后无法恢复。`
  const confirmed = await bridge.confirm({
    type: 'warn',
    title: releaseConfirmed.value ? '确认更新释放本地清单' : '确认开始自动释放本地',
    content,
    confirmText: '确认开始',
    cancelText: '取消',
  })
  if (!confirmed) return

  confirmingRelease.value = true
  try {
    if (__CIRVEL_MOCK__) {
      submitMockReleaseLocalConfirm({ keep_local_group_ids: [...keepLocalGroupIds.value] })
      if (releasePreview.value) {
        releasePreview.value = { ...releasePreview.value, confirmed: true }
      }
      keptLocalCount.value += keepLocalGroupIds.value.length
      manualChecklistOpen.value = false
      showReleaseChecklist.value = false
      keepLocalGroupIds.value = []
      bridge.getToast()?.success?.('已确认释放本地清单')
      return
    }

    // 若释放本地开关或做种天数尚未保存，先持久化配置，再提交确认清单。
    if (
      draft.releaseLocalEnabled !== baseline.value.releaseLocalEnabled ||
      draft.releaseLocalMinDays !== baseline.value.releaseLocalMinDays
    ) {
      const nextCfg = {
        ...cloneConfigDraft(baseline.value),
        releaseLocalEnabled: true,
        releaseLocalMinDays: draft.releaseLocalMinDays,
      }
      const saveRes = await cirvelApi.savePluginConfig(serializeConfigPayload(nextCfg))
      if (!saveRes.ok) {
        bridge.getToast()?.error?.(saveRes.message)
        return
      }
      baseline.value = nextCfg
    }

    const res = await cirvelApi.confirmReleaseLocal([...keepLocalGroupIds.value])
    if (!res.ok) {
      bridge.getToast()?.error?.(res.message)
      return
    }
    if (releasePreview.value) {
      releasePreview.value = { ...releasePreview.value, confirmed: true, enabled: true }
    }
    if (res.data) {
      keptLocalCount.value = Math.max(0, res.data.kept_local_count ?? keptLocalCount.value)
    }
    manualChecklistOpen.value = false
    showReleaseChecklist.value = false
    keepLocalGroupIds.value = []
    bridge.getToast()?.success?.(res.message || '已确认释放本地清单')
    notifyCirvelStatusChanged()
  } finally {
    confirmingRelease.value = false
  }
}

async function handleBackfillPlexmatch() {
  if (!runtimeActionsEnabled.value || backfillingPlexmatch.value) return
  backfillingPlexmatch.value = true
  try {
    if (__CIRVEL_MOCK__) {
      await new Promise(resolve => setTimeout(resolve, 260))
      bridge.getToast()?.success?.('已检查 12 个目录，新写入 4 个、更新 1 个')
      return
    }
    const res = await cirvelApi.backfillPlexmatch()
    if (!res.ok) {
      bridge.getToast()?.error?.(res.message)
      return
    }
    const summary = res.data
    if (summary && summary.failed > 0) {
      bridge.getToast()?.warning?.(`${res.message}，另有 ${summary.failed} 个目录无写入权限，请在状态页查看`)
    } else {
      bridge.getToast()?.success?.(res.message || '已完成 .plexmatch 补全')
    }
    notifyCirvelStatusChanged()
  } finally {
    backfillingPlexmatch.value = false
  }
}

async function handleSendTestNotification() {
  if (!runtimeActionsEnabled.value || sendingTestNotify.value) return
  testNotifyError.value = null
  sendingTestNotify.value = true
  try {
    if (__CIRVEL_MOCK__) {
      await new Promise(resolve => setTimeout(resolve, 240))
      bridge.getToast()?.success?.('已发送一条测试通知，请留意当前配置的通知渠道')
      return
    }
    const res = await cirvelApi.sendTestNotification()
    if (res.ok) {
      bridge.getToast()?.success?.(res.message || '已发送测试通知')
    } else {
      testNotifyError.value = ensureSentencePeriod(res.message)
    }
  } finally {
    sendingTestNotify.value = false
  }
}

const displayKey = computed(() => {
  if (!draft.pluginKey) return '启用插件后自动生成密钥'
  return formatMaskedKey(draft.pluginKey, showKey.value)
})

function addTagsFromInput() {
  const parts = tagInput.value
    .split(/[,，\n]/)
    .map(part => part.trim())
    .filter(Boolean)
  if (parts.length === 0) return

  for (const tag of parts) {
    if (!draft.protectedTags.includes(tag)) {
      draft.protectedTags.push(tag)
    }
  }
  tagInput.value = ''
}

function removeTag(tag: string) {
  draft.protectedTags = draft.protectedTags.filter(item => item !== tag)
}

async function handleCopyKey() {
  if (!draft.pluginKey) return
  const ok = await copyToClipboard(draft.pluginKey)
  if (!ok) {
    bridge.getToast()?.error?.('未能访问剪贴板，请显示后手动复制')
    return
  }
  keyCopied.value = true
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => {
    keyCopied.value = false
  }, 1800)
}

/** 换新密钥走真实 POST /key/regenerate，确认后立即生效。 */
async function requestRotateKey() {
  if (!runtimeActionsEnabled.value || rotatingKey.value) return
  const confirmed = await bridge.confirm({
    type: 'warn',
    title: '更换插件密钥',
    content: '旧密钥立即失效，要去 Cirvel 重新填写。',
    confirmText: '确认换新',
    cancelText: '取消',
  })
  if (!confirmed) return

  rotatingKey.value = true
  try {
    if (__CIRVEL_MOCK__) {
      keyRevision.value += 1
      const nextKey = buildSamplePluginKey(keyRevision.value)
      draft.pluginKey = nextKey
      baseline.value = { ...cloneConfigDraft(baseline.value), pluginKey: nextKey }
      showKey.value = true
      bridge.getToast()?.success?.('已换新密钥并生效，请去 Cirvel 重新填写')
      return
    }

    const res = await cirvelApi.regenerateKey()
    if (!res.ok || !res.data) {
      bridge.getToast()?.error?.(res.message)
      return
    }
    const nextKey = res.data.connection.plugin_key
    draft.pluginKey = nextKey
    baseline.value = { ...cloneConfigDraft(baseline.value), pluginKey: nextKey }
    showKey.value = true
    bridge.getToast()?.success?.(res.message || '已生成新密钥，旧密钥立即失效')
    notifyCirvelStatusChanged()
  } finally {
    rotatingKey.value = false
  }
}

async function commitSave(): Promise<boolean> {
  if (savingAll.value) return false
  if (tagInput.value.trim()) addTagsFromInput()
  normalizeSeedDaysInput()

  if (saveBlockedReason.value) return false

  savingAll.value = true
  saveError.value = null
  try {
    // 1. 如有网盘目录对应改动，先调用 PUT /cloud-mappings 校验并落盘。
    if (cloudMappingsDirty.value && !__CIRVEL_MOCK__) {
      const completeInputs = currentMappingInputs.value.filter(
        item => item.plex_prefix && item.storage && item.cloud_prefix,
      )
      const saveMapRes = await cirvelApi.saveCloudMappings(completeInputs)
      if (!saveMapRes.ok) {
        saveError.value = saveMapRes.message
        return false
      }
      if (saveMapRes.data) {
        cloudRows.value = saveMapRes.data.mappings.map(createEditableRowFromMapping)
        cloudBaselineMappings.value = toMappingInputs(cloudRows.value)
        cloudPreviewCheckedSig.value = mappingSig(cloudBaselineMappings.value)
      }
      if (!configDirty.value) {
        bridge.getToast()?.success?.(saveMapRes.message || '已保存网盘目录对应')
        notifyCirvelStatusChanged()
        return true
      }
    } else if (cloudMappingsDirty.value && __CIRVEL_MOCK__) {
      cloudBaselineMappings.value = [...currentMappingInputs.value]
      cloudPreviewCheckedSig.value = currentMappingSig.value
      if (!configDirty.value) {
        bridge.getToast()?.success?.('已保存网盘目录对应')
        return true
      }
    }

    // 2. 持久化插件开关与基础配置，两处入口统一就地汇报保存中与失败原因。
    if (configDirty.value) {
      const payload = serializeConfigPayload(draft)
      if (!__CIRVEL_MOCK__) {
        const res = await cirvelApi.savePluginConfig(payload)
        if (!res.ok) {
          saveError.value = res.message
          return false
        }
      }
      baseline.value = cloneConfigDraft(draft)
      bridge.getToast()?.success?.('Cirvel 设置已保存')
      notifyCirvelStatusChanged()
      emit('saved', payload)
    }
    return true
  } finally {
    savingAll.value = false
  }
}

function discardChanges() {
  Object.assign(draft, cloneConfigDraft(baseline.value))
  tagInput.value = ''
  saveError.value = null
  if (cloudCandidatesLoaded.value) {
    cloudRows.value = cloudBaselineMappings.value.map(item =>
      createEditableRowFromMapping({
        mapping_id: '',
        plex_prefix: item.plex_prefix,
        storage: item.storage,
        storage_name: item.storage,
        cloud_prefix: item.cloud_prefix,
        server_id: item.server_id,
      }),
    )
  }
  cloudPreviews.value = null
  cloudPreviewCheckedSig.value = mappingSig(cloudBaselineMappings.value)
}

/** 离页或切标签前若存在未保存更改，使用宿主确认框询问一次。 */
async function confirmLeaveIfDirty(): Promise<boolean> {
  if (!isDirty.value) return true
  const discard = await bridge.confirm({
    type: 'warn',
    title: '有未保存的设置',
    content: '直接离开会丢弃刚才修改的内容。',
    confirmText: '放弃更改',
    cancelText: '继续编辑',
  })
  if (discard) discardChanges()
  return discard
}

function previewStatusIcon(status: string): { icon: string; color: string } {
  if (status === 'matched') return { icon: 'mdi-check-circle-outline', color: 'success' }
  if (status === 'missing') return { icon: 'mdi-minus-circle-outline', color: 'warning' }
  return { icon: 'mdi-alert-circle-outline', color: 'error' }
}

function formatPreviewSampleMessage(sample: CloudMappingPreviewItem): string {
  if (sample.status === 'matched') return '已对上网盘视频'
  if (sample.status === 'missing') return '网盘里没有找到对应视频，这一部不会自动删。'
  if (sample.status === 'ambiguous') return '网盘里找到多个同名文件，为避免误删不会自动处理。'
  if (sample.status === 'is_dir') return '对应位置是文件夹不是视频，不会自动删。'
  return ensureSentencePeriod(sample.message)
}

defineExpose({
  isDirty,
  dirtyCount,
  saving: savingAll,
  saveError,
  saveBlockedReason,
  saveBarState,
  commitSave,
  discardChanges,
  confirmLeaveIfDirty,
})
</script>

<template>
  <div class="cv-settings-panel">
    <div v-if="props.loading" class="cv-sections" aria-busy="true">
      <VCard :variant="cardVariant" :class="cardClass">
        <div class="cv-reading-liner pa-3">
          <VSkeletonLoader type="list-item-two-line" />
        </div>
      </VCard>
      <VCard :variant="cardVariant" :class="cardClass">
        <div class="cv-reading-liner pa-3">
          <VSkeletonLoader v-for="idx in 3" :key="idx" type="list-item-two-line" />
        </div>
      </VCard>
    </div>

    <div v-else class="cv-sections">
      <!-- 1. 基础 -->
      <section class="cv-group" aria-label="基础">
        <div class="cv-group-head">
          <span class="cv-group-title cv-canvas-pill">基础</span>
        </div>
        <VCard :variant="cardVariant" :class="cardClass">
          <div class="cv-reading-liner">
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <div class="cv-setting-title-row">
                  <label for="cv-enabled" class="cv-item-title cv-setting-label">启用 Cirvel 插件</label>
                  <span v-if="!draft.enabled" class="cv-state-tag">已停用</span>
                </div>
                <div class="cv-desc mt-1">
                  {{
                    draft.enabled
                      ? '接收 Cirvel 的消息，在 MoviePilot 删本地文件时保住 STRM。'
                      : '下面可以先设好，打开后才生效。'
                  }}
                </div>
              </div>
              <VSwitch id="cv-enabled" v-model="draft.enabled" color="primary" hide-details />
            </div>
          </div>
        </VCard>
      </section>

      <!-- 2. 整理与入库 -->
      <section class="cv-group" aria-label="整理与入库">
        <div class="cv-group-head">
          <span class="cv-group-title cv-canvas-pill">整理与入库</span>
        </div>
        <VCard :variant="cardVariant" :class="cardClass">
          <div class="cv-reading-liner">
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <label for="cv-refresh-plex" class="cv-item-title cv-setting-label">整理后刷新 Plex</label>
                <div class="cv-desc mt-1">整理完成后只刷新新片所在的文件夹，不用全库扫描。</div>
              </div>
              <VSwitch id="cv-refresh-plex" v-model="draft.transferRefreshEnabled" color="primary" hide-details />
            </div>

            <VDivider />
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <label for="cv-backfill-sub" class="cv-item-title cv-setting-label">已有集数补进订阅</label>
                <div class="cv-desc mt-1">Plex 里已有的集数算进订阅进度，不会重复下载。</div>
              </div>
              <VSwitch id="cv-backfill-sub" v-model="draft.subscribeBackfillEnabled" color="primary" hide-details />
            </div>

            <VDivider />
            <div class="cv-setting-row cv-setting-row--top">
              <div class="cv-setting-row__copy">
                <label for="cv-plexmatch" class="cv-item-title cv-setting-label">生成 .plexmatch</label>
                <div class="cv-desc mt-1">整理剧集时写入识别文件，帮 Plex 准确认出剧集。</div>
                <div class="cv-inline-actions mt-2">
                  <VBtn
                    color="default"
                    size="small"
                    variant="tonal"
                    :disabled="!runtimeActionsEnabled"
                    :loading="backfillingPlexmatch"
                    @click="handleBackfillPlexmatch"
                  >
                    按整理记录补全一次
                  </VBtn>
                  <span v-if="runtimeActionBlockedReason" class="cv-action-hint">{{ runtimeActionBlockedReason }}</span>
                </div>
              </div>
              <VSwitch id="cv-plexmatch" v-model="draft.plexmatchEnabled" color="primary" hide-details />
            </div>
          </div>
        </VCard>
      </section>

      <!-- 3. 清理与空间释放 -->
      <section class="cv-group" aria-label="清理与空间释放">
        <div class="cv-group-head">
          <span class="cv-group-title cv-canvas-pill">清理与空间释放</span>
        </div>
        <VCard :variant="cardVariant" :class="cardClass">
          <div class="cv-reading-liner">
            <!-- 只读下载器状态块：联动清理与释放本地都关着时也显示，方便开启前核对范围 -->
            <div class="cv-setting-row cv-setting-row--stacked">
              <div class="cv-downloader-head">
                <div class="cv-setting-row__copy">
                  <div class="cv-item-title">下载器</div>
                  <div class="cv-desc mt-1">清理和释放本地会处理下面这些下载器里的种子。</div>
                </div>
                <VBtn
                  aria-label="刷新下载器状态"
                  color="default"
                  icon
                  size="small"
                  variant="text"
                  :loading="loadingDownloaders"
                  @click="loadDownloaders"
                >
                  <VIcon icon="mdi-refresh" size="18" />
                </VBtn>
              </div>

              <VSkeletonLoader v-if="loadingDownloaders && !downloadersLoaded" type="list-item" />
              <div v-else-if="downloadersError" class="cv-desc">暂时读不到下载器状态。</div>
              <div v-else-if="downloadersLoaded && downloaders.length === 0" class="cv-desc">
                MoviePilot 里还没有启用下载器。
              </div>
              <ul v-else-if="downloaders.length > 0" class="cv-downloader-list">
                <li v-for="dl in downloaders" :key="dl.name" class="cv-downloader-item">
                  <div class="cv-downloader-item__main">
                    <div class="cv-downloader-item__left">
                      <VIcon icon="mdi-download-box-outline" size="16" class="cv-downloader-item__icon" />
                      <span class="cv-downloader-item__name">{{ dl.name }}</span>
                      <span v-if="shouldShowDownloaderType(dl)" class="cv-meta">
                        {{ formatDownloaderType(dl.type) }}
                      </span>
                    </div>
                    <span
                      class="cv-downloader-status"
                      :class="dl.online ? 'cv-downloader-status--online' : 'cv-downloader-status--offline'"
                    >
                      <span class="cv-downloader-status__dot" aria-hidden="true" />
                      <span>{{ dl.online ? '在线' : '连不上' }}</span>
                    </span>
                  </div>
                  <div v-if="!dl.online" class="cv-downloader-item__note">恢复后会自动继续清理。</div>
                </li>
              </ul>
            </div>

            <VDivider />
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <div class="cv-setting-title-row">
                  <label for="cv-linked-cleanup" class="cv-item-title cv-setting-label">联动清理</label>
                  <span class="cv-danger-tag">会删文件</span>
                </div>
                <div class="cv-desc mt-1">在 Plex 里删片时，一起删掉本地源文件、种子和整理记录，无法恢复。</div>
              </div>
              <VSwitch id="cv-linked-cleanup" v-model="draft.linkedCleanupEnabled" color="primary" hide-details />
            </div>

            <VDivider />
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <div class="cv-setting-title-row">
                  <label for="cv-delete-cloud" class="cv-item-title cv-setting-label">删除网盘文件</label>
                  <span class="cv-danger-tag">会删文件</span>
                </div>
                <div class="cv-desc mt-1">在 Plex 里删 STRM 时，一起删掉网盘里对应的视频，无法恢复。</div>
              </div>
              <VSwitch id="cv-delete-cloud" v-model="draft.cloudDeleteEnabled" color="primary" hide-details />
            </div>

            <VDivider />
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <label for="cv-remove-cloud-strm" class="cv-item-title cv-setting-label">同步移除 STRM</label>
                <div class="cv-desc mt-1">在 MoviePilot 删网盘文件后，移除 Plex 里对应的 STRM。</div>
              </div>
              <VSwitch id="cv-remove-cloud-strm" v-model="draft.cloudStrmRemoveEnabled" color="primary" hide-details />
            </div>

            <!-- 网盘目录对应：删除网盘文件与同步移除 STRM 共用，任一打开即显示在两项之后 -->
            <VExpandTransition>
              <div v-show="showCloudDirMapping">
                <VDivider />
                <div class="cv-setting-row cv-setting-row--stacked">
                  <div class="cv-setting-row__copy">
                    <div class="cv-item-title">网盘目录对应</div>
                    <div class="cv-desc mt-1">同步移除 STRM 需要填这里，网盘文件不是 MoviePilot 整理的也要填。</div>
                  </div>

                  <VSkeletonLoader v-if="loadingCloudCandidates && !cloudCandidatesLoaded" type="list-item" />

                  <template v-else>
                    <div v-if="cloudDirectoryError" class="cv-inline-error-row" role="alert">
                      <VIcon icon="mdi-alert-circle-outline" color="warning" size="16" class="cv-no-shrink" />
                      <span class="cv-inline-error-row__text">{{ ensureSentencePeriod(cloudDirectoryError) }}</span>
                      <VBtn
                        color="default"
                        size="x-small"
                        variant="outlined"
                        :loading="loadingCloudCandidates"
                        @click="loadCloudSectionData(true)"
                      >
                        重试
                      </VBtn>
                    </div>

                    <div v-if="cloudRows.length > 0" class="cv-mapping-list">
                      <div v-for="(row, rowIdx) in cloudRows" :key="row.rowId" class="cv-mapping-row">
                        <div class="cv-mapping-mobile-head">
                          <span class="cv-meta cv-num">对应 {{ rowIdx + 1 }} · Plex → 网盘</span>
                          <VBtn
                            aria-label="移除这条目录对应"
                            color="default"
                            icon
                            size="x-small"
                            variant="text"
                            @click="removeCloudMappingRow(row.rowId)"
                          >
                            <VIcon icon="mdi-close" size="17" />
                          </VBtn>
                        </div>

                        <div class="cv-mapping-col">
                          <span class="cv-mapping-field-label">Plex STRM 目录</span>
                          <VSelect
                            :model-value="plexRowSelectValue(row)"
                            :items="buildPlexOptionsForRow(row)"
                            :loading="row.loadingPlexSubdirs"
                            item-title="title"
                            item-value="value"
                            aria-label="Plex STRM 目录"
                            color="primary"
                            density="compact"
                            hide-details
                            no-data-text="未检测到 Plex 媒体库目录"
                            placeholder="选择 Plex 的 STRM 目录"
                            variant="outlined"
                            @update:model-value="val => handleSelectPlexPath(row, String(val || ''))"
                          />
                          <div v-if="canStepUpPlex(row)" class="cv-mapping-sub">
                            <VBtn
                              color="default"
                              size="x-small"
                              variant="tonal"
                              prepend-icon="mdi-arrow-u-left-top"
                              @click="stepUpPlexPath(row)"
                            >
                              返回上一级 Plex 目录
                            </VBtn>
                          </div>
                        </div>

                        <VIcon
                          icon="mdi-swap-horizontal"
                          size="18"
                          class="cv-mapping-arrow text-medium-emphasis"
                          aria-hidden="true"
                        />

                        <div class="cv-mapping-cloud-pair">
                          <div class="cv-mapping-col">
                            <span class="cv-mapping-field-label">网盘存储</span>
                            <VSelect
                              :model-value="row.storage"
                              :items="cloudCandidates.storages"
                              item-title="name"
                              item-value="id"
                              aria-label="网盘存储"
                              color="primary"
                              density="compact"
                              hide-details
                              no-data-text="未配置非本地网盘存储"
                              placeholder="选择网盘存储"
                              variant="outlined"
                              class="cv-storage-select"
                              @update:model-value="val => handleSelectStorage(row, String(val || ''))"
                            />
                          </div>
                          <div class="cv-mapping-col">
                            <span class="cv-mapping-field-label">网盘对应目录</span>
                            <VSelect
                              :model-value="row.cloudPrefix"
                              :items="buildCloudDirOptionsForRow(row)"
                              :disabled="!row.storage"
                              :loading="row.loadingCloudDirs"
                              item-title="title"
                              item-value="value"
                              aria-label="网盘对应目录"
                              color="primary"
                              density="compact"
                              hide-details
                              no-data-text="该目录下没有子文件夹"
                              placeholder="选择网盘目录"
                              variant="outlined"
                              @update:model-value="val => handleSelectCloudPrefix(row, String(val || '/'))"
                            />
                            <div v-if="row.cloudPrefix && row.cloudPrefix !== '/'" class="cv-mapping-sub">
                              <VBtn
                                color="default"
                                size="x-small"
                                variant="tonal"
                                prepend-icon="mdi-arrow-u-left-top"
                                @click="stepUpCloudPrefix(row)"
                              >
                                返回上一级网盘目录
                              </VBtn>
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
                          @click="removeCloudMappingRow(row.rowId)"
                        >
                          <VIcon icon="mdi-close" size="18" />
                        </VBtn>
                      </div>
                    </div>
                    <div v-else class="cv-meta">当前没有配置目录对应，MoviePilot 直接整理到网盘的影片会自动匹配。</div>

                    <div class="cv-inline-actions">
                      <VBtn
                        color="default"
                        size="small"
                        variant="tonal"
                        :disabled="cloudCandidates.plex_roots.length === 0 && cloudCandidates.storages.length === 0"
                        @click="addCloudMappingRow"
                      >
                        <VIcon icon="mdi-plus" size="16" start />
                        添加对应
                      </VBtn>

                      <VBtn
                        v-if="cloudRows.length > 0"
                        color="primary"
                        size="small"
                        :variant="needsCloudPreviewReview && runtimeActionsEnabled ? 'flat' : 'tonal'"
                        :disabled="!runtimeActionsEnabled"
                        :loading="previewingCloud"
                        @click="runCloudMappingPreview"
                      >
                        {{ cloudPreviews ? '重新试算' : '试算对应结果' }}
                      </VBtn>

                      <span v-if="cloudRows.length > 0 && runtimeActionBlockedReason" class="cv-action-hint">
                        {{ runtimeActionBlockedReason }}
                      </span>
                      <span v-else-if="needsCloudPreviewReview" class="cv-meta">改动后先试算核对，看过结果再保存</span>
                      <span v-else-if="cloudPreviews" class="cv-meta">已试算，确认路径对得上即可保存</span>
                    </div>

                    <!-- 试算样例结果 -->
                    <VExpandTransition>
                      <div v-if="cloudPreviews && cloudPreviews.length > 0" class="cv-subbox">
                        <div class="cv-group-title mb-2">试算结果</div>
                        <div class="cv-preview-groups">
                          <div
                            v-for="(group, gIdx) in cloudPreviews"
                            :key="`${group.plex_prefix}-${group.storage}-${group.cloud_prefix}`"
                            class="cv-preview-group"
                          >
                            <VDivider v-if="gIdx > 0" class="mb-3" />
                            <div class="cv-preview-group__head">
                              <span class="cv-meta cv-mono">
                                {{ group.plex_prefix }} → {{ group.storage_name || group.storage }}
                                {{ group.cloud_prefix }}
                              </span>
                              <VChip
                                size="x-small"
                                variant="tonal"
                                :color="group.matched_count > 0 ? 'success' : 'warning'"
                                class="cv-num cv-no-shrink"
                              >
                                抽查 {{ group.sample_count }} 部 · 对上 {{ group.matched_count }} 部
                              </VChip>
                            </div>

                            <div v-if="group.plex_error" class="cv-desc mt-2">
                              {{ ensureSentencePeriod(group.plex_error) }}
                            </div>
                            <div v-else-if="group.items.length === 0" class="cv-desc mt-2">
                              这个 Plex 目录里暂时没有找到 STRM 文件，请确认选对了 STRM 目录。
                            </div>
                            <ul v-else class="cv-preview-list mt-2">
                              <li v-for="(sample, sIdx) in group.items" :key="sIdx" class="cv-preview-item">
                                <div class="cv-preview-item__head">
                                  <VIcon
                                    :icon="previewStatusIcon(sample.status).icon"
                                    :color="previewStatusIcon(sample.status).color"
                                    size="16"
                                    class="cv-no-shrink"
                                  />
                                  <span class="cv-desc">{{ formatPreviewSampleMessage(sample) }}</span>
                                  <span v-if="sample.matched_size" class="cv-meta cv-num cv-no-shrink">
                                    {{ formatBytes(sample.matched_size) }}
                                  </span>
                                </div>
                                <div class="cv-preview-paths mt-1">
                                  <div class="cv-mono cv-meta">
                                    <span class="cv-path-badge">Plex</span>
                                    <template v-for="(part, pIdx) in splitBreakablePath(sample.plex_path)" :key="pIdx"
                                      >{{ part }}<wbr
                                    /></template>
                                  </div>
                                  <div class="cv-mono cv-meta">
                                    <span class="cv-path-badge">{{
                                      sample.status === 'missing' ? '查找路径' : '网盘'
                                    }}</span>
                                    <template
                                      v-for="(part, pIdx) in splitBreakablePath(
                                        sample.matched_path || sample.mapped_cloud_path,
                                      )"
                                      :key="pIdx"
                                      >{{ part }}<wbr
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

            <VDivider />
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <div class="cv-setting-title-row">
                  <label for="cv-release-local" class="cv-item-title cv-setting-label">释放本地</label>
                  <span class="cv-danger-tag">会删文件</span>
                </div>
                <div class="cv-desc mt-1">本地和 STRM 都有的影片，做种满天数后删掉本地文件和种子，只留 STRM。</div>
              </div>
              <VSwitch id="cv-release-local" v-model="draft.releaseLocalEnabled" color="primary" hide-details />
            </div>

            <!-- 二级设置：释放本地（做种天数 + 清单或紧凑状态条，共用一整块浅底区域） -->
            <VExpandTransition>
              <div v-show="draft.releaseLocalEnabled" class="cv-nested-block">
                <div class="cv-nested-item cv-nested-item--split">
                  <div class="cv-setting-row__copy">
                    <label for="cv-min-seed-days" class="cv-sub-title cv-setting-label">最少做种天数</label>
                    <div class="cv-desc mt-1">做种满这么多天才会释放本地。</div>
                    <div v-if="releaseMinDaysMismatch" class="cv-inline-actions mt-2">
                      <VBtn
                        color="primary"
                        size="small"
                        variant="tonal"
                        :disabled="!runtimeActionsEnabled"
                        :loading="refreshingSeedDays"
                        @click="saveDaysAndReloadPreview"
                      >
                        按新天数刷新清单
                      </VBtn>
                      <span v-if="runtimeActionBlockedReason" class="cv-action-hint">
                        {{ runtimeActionBlockedReason }}
                      </span>
                    </div>
                  </div>
                  <VTextField
                    id="cv-min-seed-days"
                    v-model.number="draft.releaseLocalMinDays"
                    class="cv-days-input cv-num"
                    color="primary"
                    density="compact"
                    hide-details
                    max="365"
                    min="0"
                    suffix="天"
                    type="number"
                    variant="outlined"
                    @blur="normalizeSeedDaysInput"
                  />
                </div>

                <!-- 加载中 -->
                <div v-if="loadingReleasePreview && !releasePreview" class="cv-nested-item cv-nested-item--stacked">
                  <VSkeletonLoader type="list-item-two-line" />
                </div>

                <!-- 展开的首次清单 / 待释放清单 -->
                <div
                  v-else-if="(releasePreview && !releaseConfirmed) || showReleaseChecklist"
                  class="cv-nested-item cv-nested-item--stacked"
                >
                  <div class="cv-checklist-head">
                    <div class="cv-setting-row__copy">
                      <div class="cv-sub-title">{{ releaseConfirmed ? '待释放清单' : '首次释放清单' }}</div>
                      <div class="cv-desc mt-1">
                        {{
                          releaseConfirmed
                            ? '接下来会自动释放的影片，不想释放的点「保留本地」。'
                            : '第一次打开先核对清单，不想释放的点「保留本地」，确认后才会开始。'
                        }}
                      </div>
                    </div>
                    <VChip
                      v-if="releasePreview"
                      color="primary"
                      size="small"
                      variant="tonal"
                      class="cv-num cv-no-shrink"
                    >
                      {{ activeReleaseItems.length }} 部 · 腾出 {{ totalReleaseSpaceLabel }}
                    </VChip>
                  </div>

                  <div class="cv-subbox">
                    <VSkeletonLoader v-if="loadingReleasePreview" type="list-item-two-line@3" />
                    <div v-else-if="releasePreviewError" class="cv-inline-actions">
                      <span class="cv-desc">{{ ensureSentencePeriod(releasePreviewError) }}</span>
                      <VBtn color="default" size="small" variant="outlined" @click="loadReleasePreviewData(true)">
                        重试
                      </VBtn>
                    </div>
                    <template v-else-if="activeReleaseItems.length > 0">
                      <VVirtualScroll
                        :items="activeReleaseItems"
                        :item-height="58"
                        max-height="380"
                        class="cv-release-list"
                      >
                        <template #default="{ item, index }">
                          <div class="cv-release-row" :class="{ 'cv-release-row--bordered': index > 0 }">
                            <div class="cv-release-row__copy">
                              <div class="cv-release-row__title-line">
                                <span class="cv-item-title">{{ item.title }}</span><template
                                  v-if="formatReleaseSubtitle(item)"
                                  >{{ ' '
                                  }}<span class="cv-meta cv-num">{{ formatReleaseSubtitle(item) }}</span></template
                                >
                              </div>
                              <div v-if="formatReleaseDaysMeta(item)" class="cv-meta cv-num mt-1">
                                {{ formatReleaseDaysMeta(item) }}
                              </div>
                            </div>
                            <div class="cv-release-row__end">
                              <span class="cv-item-title cv-num cv-no-shrink">
                                {{ formatBytes(item.estimated_freed_bytes) }}
                              </span>
                              <button
                                type="button"
                                class="cv-release-remove-btn"
                                @click="excludeReleaseItem(item.group_id)"
                              >
                                保留本地
                              </button>
                            </div>
                          </div>
                        </template>
                      </VVirtualScroll>
                    </template>
                    <div v-else class="cv-desc">
                      当前没有立即释放的影片，确认后会在后续影片做种满 {{ draft.releaseLocalMinDays }} 天时自动执行。
                    </div>
                  </div>

                  <div
                    v-if="releasePreview?.skipped_notes && releasePreview.skipped_notes.length > 0"
                    class="cv-meta cv-pretty"
                  >
                    {{ ensureSentencePeriod(releasePreview.skipped_notes.join(' · ')) }}
                  </div>

                  <div class="cv-checklist-foot">
                    <div class="cv-inline-actions">
                      <span v-if="runtimeActionBlockedReason" class="cv-action-hint">
                        {{ runtimeActionBlockedReason }}
                      </span>
                      <span v-else class="cv-meta">
                        {{ releaseConfirmed ? '已在自动执行中' : '未确认前不会自动删除本地文件' }}
                      </span>
                      <VBtn
                        v-if="excludedReleaseCount > 0"
                        color="default"
                        size="small"
                        variant="text"
                        @click="restoreExcludedReleaseItems"
                      >
                        恢复已保留本地的 {{ excludedReleaseCount }} 项
                      </VBtn>
                    </div>

                    <div class="cv-inline-actions">
                      <VBtn
                        v-if="releaseConfirmed"
                        color="default"
                        size="small"
                        variant="text"
                        @click="closeReleaseChecklist"
                      >
                        收起
                      </VBtn>
                      <VBtn
                        color="primary"
                        size="small"
                        variant="flat"
                        :loading="confirmingRelease"
                        :disabled="!runtimeActionsEnabled || loadingReleasePreview || Boolean(releasePreviewError)"
                        @click="confirmEnableReleaseLocal"
                      >
                        {{ releaseConfirmed ? '确认更新清单' : '确认并开始自动释放' }}
                      </VBtn>
                    </div>
                  </div>
                </div>

                <!-- 底部紧凑状态段：已开始自动释放与已保留本地合在一处，不再做成两行大标题设置项 -->
                <div
                  v-if="(!showReleaseChecklist && releaseConfirmed) || keptLocalCount > 0"
                  class="cv-nested-item cv-release-status-block"
                >
                  <div v-if="!showReleaseChecklist && releaseConfirmed" class="cv-release-status-row">
                    <div class="cv-release-status-row__copy">
                      <span class="cv-desc">已开始自动释放，每小时检查一次。</span>
                      <span v-if="runtimeActionBlockedReason" class="cv-action-hint">
                        {{ runtimeActionBlockedReason }}
                      </span>
                    </div>
                    <VBtn
                      color="default"
                      size="x-small"
                      variant="outlined"
                      class="cv-no-shrink"
                      :disabled="!runtimeActionsEnabled"
                      @click="openReleaseChecklist"
                    >
                      重新核对
                    </VBtn>
                  </div>

                  <div v-if="keptLocalCount > 0" class="cv-release-status-row">
                    <div class="cv-release-status-row__copy">
                      <span class="cv-desc cv-num">已保留 {{ keptLocalCount }} 部本地影片，不会自动释放。</span>
                      <span v-if="runtimeActionBlockedReason && showReleaseChecklist" class="cv-action-hint">
                        {{ runtimeActionBlockedReason }}
                      </span>
                    </div>
                    <VBtn
                      color="default"
                      size="x-small"
                      variant="outlined"
                      class="cv-no-shrink"
                      :disabled="!runtimeActionsEnabled"
                      :loading="restoringKeptLocal"
                      @click="handleRestoreKeptLocal"
                    >
                      重新允许释放
                    </VBtn>
                  </div>
                </div>
              </div>
            </VExpandTransition>

            <!-- 保护标签对联动清理与释放本地都有效，任一打开即展示在本组末尾 -->
            <VExpandTransition>
              <div v-show="showProtectedTags">
                <VDivider />
                <div class="cv-setting-row cv-setting-row--stacked">
                  <div class="cv-setting-row__copy">
                    <label for="cv-protected-tags" class="cv-item-title cv-setting-label">保护标签</label>
                    <div class="cv-desc mt-1">带这些标签的种子和源文件不会被清理。</div>
                  </div>

                  <div v-if="draft.protectedTags.length > 0" class="cv-tag-list">
                    <VChip
                      v-for="tag in draft.protectedTags"
                      :key="tag"
                      color="primary"
                      size="small"
                      variant="tonal"
                      closable
                      @click:close="removeTag(tag)"
                    >
                      {{ tag }}
                    </VChip>
                  </div>

                  <div class="cv-tag-input-row">
                    <VTextField
                      id="cv-protected-tags"
                      v-model="tagInput"
                      color="primary"
                      density="compact"
                      hide-details
                      placeholder="输入标签后按回车添加，例如 H&R、保种"
                      variant="outlined"
                      @keydown.enter.prevent="addTagsFromInput"
                      @blur="addTagsFromInput"
                    />
                    <VBtn v-if="tagInput.trim()" color="primary" size="small" variant="tonal" @click="addTagsFromInput">
                      添加
                    </VBtn>
                  </div>
                </div>
              </div>
            </VExpandTransition>
          </div>
        </VCard>
      </section>

      <!-- 4. 用 MoviePilot 发通知（入库、播放、故障三个独立开关与测试发送） -->
      <section class="cv-group" aria-label="用 MoviePilot 发通知">
        <div class="cv-group-head">
          <span class="cv-group-title cv-canvas-pill">用 MoviePilot 发通知</span>
          <span class="cv-meta cv-canvas-note">和 Cirvel 都开会收到两条</span>
        </div>
        <VCard :variant="cardVariant" :class="cardClass">
          <div class="cv-reading-liner">
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <label for="cv-notify-library" class="cv-item-title cv-setting-label">入库通知</label>
                <div class="cv-desc mt-1">新片入库时用 MoviePilot 的渠道发通知，同一季合并成一条。</div>
              </div>
              <VSwitch id="cv-notify-library" v-model="draft.ingestNotifyEnabled" color="primary" hide-details />
            </div>

            <VDivider />
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <label for="cv-notify-play" class="cv-item-title cv-setting-label">播放通知</label>
                <div class="cv-desc mt-1">有人开始或停止播放时发通知，范围在 Cirvel 面板的「通知」里设。</div>
              </div>
              <VSwitch id="cv-notify-play" v-model="draft.playNotifyEnabled" color="primary" hide-details />
            </div>

            <VDivider />
            <div class="cv-setting-row">
              <div class="cv-setting-row__copy">
                <label for="cv-notify-alert" class="cv-item-title cv-setting-label">故障通知</label>
                <div class="cv-desc mt-1">网盘受限或媒体库目录读不到时发通知。</div>
              </div>
              <VSwitch id="cv-notify-alert" v-model="draft.alertNotifyEnabled" color="primary" hide-details />
            </div>

            <VDivider />
            <div class="cv-setting-row" :class="{ 'cv-setting-row--top': Boolean(testNotifyError) }">
              <div class="cv-setting-row__copy">
                <div class="cv-desc">向当前已配置的 MoviePilot 通知渠道发一条示例入库通知。</div>
                <div v-if="testNotifyError" class="cv-action-error mt-1" role="alert">
                  <VIcon icon="mdi-alert-circle-outline" size="15" class="cv-no-shrink" />
                  <span>{{ testNotifyError }}</span>
                </div>
                <div v-else-if="runtimeActionBlockedReason" class="cv-action-hint mt-1">
                  {{ runtimeActionBlockedReason }}
                </div>
              </div>
              <VBtn
                color="primary"
                size="small"
                variant="tonal"
                class="cv-no-shrink"
                :disabled="!runtimeActionsEnabled"
                :loading="sendingTestNotify"
                @click="handleSendTestNotification"
              >
                <VIcon icon="mdi-bell-ring-outline" size="16" start />
                发一条测试
              </VBtn>
            </div>
          </div>
        </VCard>
      </section>

      <!-- 5. 连接密钥 -->
      <section class="cv-group" aria-label="连接密钥">
        <div class="cv-group-head">
          <span class="cv-group-title cv-canvas-pill">连接密钥</span>
        </div>
        <VCard :variant="cardVariant" :class="cardClass">
          <div class="cv-reading-liner">
            <div class="cv-setting-row cv-setting-row--stacked">
              <div class="cv-setting-row__copy">
                <div class="cv-item-title">插件密钥</div>
                <div class="cv-desc mt-1">填进 Cirvel 面板的「MoviePilot」页，换新后旧密钥立即失效。</div>
              </div>

              <div class="cv-key-panel">
                <code class="cv-mono cv-key-panel__value">{{ displayKey }}</code>
                <div class="cv-key-panel__actions">
                  <VBtn
                    color="default"
                    size="small"
                    variant="text"
                    :disabled="!draft.pluginKey"
                    @click="showKey = !showKey"
                  >
                    <VIcon :icon="showKey ? 'mdi-eye-off-outline' : 'mdi-eye-outline'" size="16" start />
                    {{ showKey ? '隐藏' : '显示' }}
                  </VBtn>

                  <VBtn
                    color="primary"
                    size="small"
                    variant="tonal"
                    :disabled="!draft.pluginKey"
                    @click="handleCopyKey"
                  >
                    <VIcon :icon="keyCopied ? 'mdi-check' : 'mdi-content-copy'" size="15" start />
                    {{ keyCopied ? '已复制' : '复制' }}
                  </VBtn>

                  <VBtn
                    color="default"
                    size="small"
                    variant="text"
                    :disabled="!runtimeActionsEnabled"
                    :loading="rotatingKey"
                    @click="requestRotateKey"
                  >
                    <VIcon icon="mdi-refresh" size="16" start />
                    换新
                  </VBtn>
                </div>
              </div>
              <div v-if="runtimeActionBlockedReason" class="cv-action-hint">
                {{ draft.enabled ? '保存启用后才能换新密钥' : '启用插件后才能换新密钥' }}
              </div>
            </div>
          </div>
        </VCard>
      </section>
    </div>
  </div>
</template>

<style scoped>
.cv-settings-panel {
  container-type: inline-size;
  min-inline-size: 0;
}

.cv-sections {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
}

.cv-group {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.cv-group-head,
.cv-checklist-head,
.cv-checklist-foot,
.cv-preview-group__head,
.cv-downloader-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem 0.75rem;
}

.cv-downloader-head {
  flex-wrap: nowrap;
  align-items: start;
}

.cv-group-head {
  padding-inline: 0.25rem;
}

.cv-setting-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 0.75rem 1.25rem;
  align-items: center;
  padding: 0.9375rem 1.125rem;
}

.cv-setting-row--top {
  align-items: start;
}

.cv-setting-row--stacked {
  grid-template-columns: minmax(0, 1fr);
  gap: 0.75rem;
}

.cv-setting-row__copy {
  min-inline-size: 0;
}

.cv-setting-label {
  display: block;
  cursor: pointer;
}

.cv-setting-title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.45rem;
}

/* 克制的琥珀色风险小签，复用宿主语义令牌以兼容深浅平面与玻璃主题。 */
.cv-danger-tag {
  display: inline-flex;
  align-items: center;
  padding: 0.08rem 0.45rem;
  border: 1px solid var(--mp-warning-border, rgba(245, 158, 11, 0.34));
  border-radius: 9999px;
  background: var(--mp-warning-soft, rgba(245, 158, 11, 0.14));
  color: var(--mp-warning-fg, #d97706);
  font-size: 0.6875rem;
  font-weight: 600;
  line-height: 1.35;
  white-space: nowrap;
}

.cv-state-tag {
  display: inline-flex;
  align-items: center;
  padding: 0.08rem 0.45rem;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.14));
  border-radius: 9999px;
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.06));
  color: rgba(var(--v-theme-on-surface), 0.76);
  font-size: 0.6875rem;
  font-weight: 500;
  line-height: 1.35;
  white-space: nowrap;
}

/* 二级设置整块浅底区域：无左侧竖条、无通栏硬分隔线，内部各项共享统一底色与柔和内缩细线。 */
.cv-nested-block {
  border-block-start: 1px solid var(--mp-border-subtle, rgba(var(--v-theme-on-surface), 0.07));
  background: var(--mp-list-group-bg, rgba(var(--v-theme-on-surface), 0.032));
  padding-inline: 1.5rem 1.125rem;
}

.cv-nested-item {
  padding-block: 0.875rem;
}

.cv-nested-item + .cv-nested-item {
  border-block-start: 1px solid var(--mp-border-subtle, rgba(var(--v-theme-on-surface), 0.07));
}

.cv-nested-item--split {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 0.75rem 1.25rem;
  align-items: center;
}

.cv-nested-item--stacked {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}

/* 释放本地底部紧凑状态段（非设置项） */
.cv-release-status-block {
  display: flex;
  flex-direction: column;
  gap: 0.625rem;
  padding-block: 0.75rem 0.875rem;
}

.cv-release-status-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.625rem 1rem;
}

.cv-release-status-row__copy {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.25rem 0.5rem;
  min-inline-size: 0;
}

/* 只读下载器状态列表 */
.cv-downloader-list {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
  border-radius: var(--app-control-radius, 0.75rem);
  background: var(--mp-list-group-bg, rgba(var(--v-theme-on-surface), 0.03));
  overflow: hidden;
}

.cv-downloader-item {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  padding: 0.625rem 0.875rem;
}

.cv-downloader-item + .cv-downloader-item {
  border-block-start: 1px solid var(--mp-border-subtle, rgba(var(--v-theme-on-surface), 0.08));
}

.cv-downloader-item__main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  min-inline-size: 0;
}

.cv-downloader-item__left {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.45rem;
  min-inline-size: 0;
}

.cv-downloader-item__icon {
  flex: 0 0 auto;
  color: rgba(var(--v-theme-on-surface), 0.64);
}

.cv-downloader-item__name {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 600;
  overflow-wrap: anywhere;
}

.cv-downloader-item__note {
  padding-inline-start: 1.45rem;
  color: var(--mp-warning-fg, rgb(var(--v-theme-warning)));
  font-size: var(--mp-text-caption, 0.75rem);
  line-height: 1.4;
}

.cv-downloader-status {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 0.375rem;
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 500;
  white-space: nowrap;
}

.cv-downloader-status__dot {
  inline-size: 0.45rem;
  block-size: 0.45rem;
  border-radius: 9999px;
}

.cv-downloader-status--online {
  color: var(--mp-success-fg, rgb(var(--v-theme-success)));
}

.cv-downloader-status--online .cv-downloader-status__dot {
  background: rgb(var(--v-theme-success, 52, 211, 153));
}

.cv-downloader-status--offline {
  color: var(--mp-warning-fg, rgb(var(--v-theme-warning)));
}

.cv-downloader-status--offline .cv-downloader-status__dot {
  background: rgb(var(--v-theme-warning, 245, 183, 79));
}

/* 行内失败原因与不可用原因，替代 VAlert 并在手机与玻璃主题下保持清晰对比度。 */
.cv-inline-error-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.625rem;
  padding: 0.55rem 0.75rem;
  border: 1px solid var(--mp-warning-border, rgba(245, 158, 11, 0.28));
  border-radius: var(--app-control-radius, 0.75rem);
  background: var(--mp-warning-soft, rgba(245, 158, 11, 0.1));
}

.cv-inline-error-row__text {
  flex: 1 1 12rem;
  min-inline-size: 0;
  color: rgba(var(--v-theme-on-surface), 0.9);
  font-size: var(--mp-text-subbody, 0.8125rem);
  line-height: 1.45;
}

.cv-action-hint {
  color: rgba(var(--v-theme-on-surface), 0.68);
  font-size: var(--mp-text-caption, 0.75rem);
  line-height: 1.4;
}

:global(html[data-theme='glass']) .cv-action-hint,
:global(html[data-theme='glass']) .cv-mapping-field-label,
:global(html[data-theme='glass']) .cv-release-remove-btn {
  color: rgba(var(--v-theme-on-surface), 0.78);
}

.cv-action-error {
  display: inline-flex;
  align-items: flex-start;
  gap: 0.3rem;
  color: var(--mp-destructive-fg, rgb(var(--v-theme-error)));
  font-size: var(--mp-text-caption, 0.75rem);
  line-height: 1.45;
}

.cv-mapping-list {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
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

.cv-mapping-col {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  min-inline-size: 0;
}

.cv-mapping-field-label {
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity, 0.72));
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 500;
  line-height: 1.3;
}

.cv-mapping-cloud-pair {
  display: grid;
  grid-template-columns: minmax(7.5rem, 0.75fr) minmax(0, 1fr);
  align-items: start;
  gap: 0.5rem;
  min-inline-size: 0;
}

.cv-storage-select {
  min-inline-size: 0;
}

.cv-mapping-arrow {
  flex: 0 0 auto;
  margin-block-start: 1.85rem;
}

.cv-mapping-remove {
  margin-block-start: 1.35rem;
}

.cv-mapping-sub {
  margin-block-start: 0.35rem;
}

.cv-no-shrink {
  flex: 0 0 auto;
}

.cv-release-row__end {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: nowrap;
  align-items: center;
  gap: 0.375rem;
  white-space: nowrap;
}

.cv-inline-actions,
.cv-tag-list,
.cv-tag-input-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
}

.cv-days-input {
  inline-size: 7rem;
}

.cv-subbox {
  padding: 0.75rem 0.875rem;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  border-radius: var(--app-control-radius, 0.75rem);
  background: rgba(var(--mp-surface-rgb, var(--v-theme-surface)), 0.72);
}

.cv-preview-groups {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}

.cv-preview-list {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  margin: 0;
  padding: 0;
  list-style: none;
}

.cv-preview-item + .cv-preview-item {
  padding-block-start: 0.75rem;
  border-block-start: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
}

.cv-preview-item__head {
  display: flex;
  align-items: center;
  gap: 0.4rem;
}

.cv-preview-paths {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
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

.cv-release-list {
  overscroll-behavior: contain;
}

.cv-release-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 0.75rem;
  padding-block: 0.55rem;
}

.cv-release-row--bordered {
  border-block-start: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
}

.cv-release-row__copy {
  min-inline-size: 0;
}

.cv-release-row__title-line {
  overflow-wrap: break-word;
}

.cv-release-remove-btn {
  padding: 0.25rem 0.5rem;
  border: 0;
  border-radius: var(--app-control-radius, 0.5rem);
  background: transparent;
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity, 0.72));
  font-size: var(--mp-text-subbody, 0.8125rem);
  line-height: 1.4;
  cursor: pointer;
}

.cv-release-remove-btn:hover {
  background: var(--mp-list-row-hover, rgba(var(--v-theme-on-surface), 0.06));
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
}

.cv-key-panel {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.625rem 0.75rem;
  padding: 0.5625rem 0.625rem 0.5625rem 0.875rem;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  border-radius: var(--app-control-radius, 0.75rem);
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.04));
}

.cv-key-panel__value {
  flex: 1 1 11rem;
  min-inline-size: 0;
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
  font-size: 0.84rem;
  overflow-wrap: anywhere;
  user-select: all;
}

.cv-key-panel__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.25rem;
}

@container (width <= 680px) {
  .cv-setting-row {
    gap: 0.625rem 0.875rem;
    padding: 0.875rem 0.9375rem;
  }

  .cv-nested-block {
    padding-inline: 1.25rem 0.9375rem;
  }

  .cv-nested-item--split {
    gap: 0.625rem 0.875rem;
  }

  .cv-days-input {
    inline-size: 6.25rem;
  }

  .cv-mapping-row {
    grid-template-columns: minmax(0, 1fr);
    gap: 0.5rem;
    padding: 0.625rem 0.75rem;
    border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
    border-radius: var(--app-control-radius, 0.75rem);
    background: rgba(var(--mp-surface-rgb, var(--v-theme-surface)), 0.58);
  }

  .cv-mapping-mobile-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
  }

  .cv-mapping-arrow,
  .cv-mapping-remove {
    display: none;
  }

  .cv-mapping-row > .cv-mapping-cloud-pair {
    grid-template-columns: minmax(0, 1fr);
    gap: 0.5rem;
  }

  .cv-release-row {
    gap: 0.5rem;
  }

  .cv-key-panel__actions {
    inline-size: 100%;
    justify-content: flex-end;
  }
}
</style>

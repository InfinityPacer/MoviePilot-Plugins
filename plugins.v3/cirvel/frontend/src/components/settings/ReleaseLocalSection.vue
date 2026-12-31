<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import ReleaseKeepLocalPanel from '@/components/settings/ReleaseKeepLocalPanel.vue'
import type { CirvelApiClient } from '@/data/cirvelApi'
import { notifyCirvelStatusChanged } from '@/data/cirvelApi'
import {
  normalizeSeedDays,
  parseSkipCollections,
  protectedTagsSignature,
  skipCollectionsPreviewKey,
} from '@/data/configModel'
import { ensureSentencePeriod, formatBytes } from '@/data/formatters'
import {
  applyReadyPreview,
  buildReleasePreviewSelection,
  createEmptyPreviewSnapshot,
  executeReleaseConfirmFlow,
  filterReleaseRows,
  isAdminRequiredError,
  isBuildingPreview,
  needsReleaseConfirmation,
  removeGroupsFromPreview,
  type ReleasePreviewSnapshot,
} from '@/data/releaseLocalState'
import type { HostConfirm, HostToast, ReleaseKeptItem, ReleaseLocalStatus, ReleasePreviewGroup } from '@/types/cirvel'

const PREVIEW_PAGE_LIMIT = 500

const props = withDefaults(
  defineProps<{
    enabled: boolean
    minDays: number
    includeUnseeded: boolean
    skipFavorites?: boolean
    skipCollections?: string[]
    availableCollections?: string[]
    protectedTags?: string[]
    confirmed: boolean
    confirmedMinDays: number | null
    confirmedIncludeUnseeded: boolean
    confirmedSkipFavorites?: boolean
    confirmedSkipCollections?: string[]
    statusLoaded?: boolean
    keptLocalCount: number
    keptItems?: ReleaseKeptItem[]
    runtimeActionsEnabled: boolean
    runtimeActionBlockedReason: string | null
    needsSaveBeforeConfirm: boolean
    api: CirvelApiClient
    toast: HostToast | null
    confirmDialog: HostConfirm
    saveBeforeConfirm: () => Promise<{ ok: boolean; message?: string }>
  }>(),
  {
    skipFavorites: false,
    skipCollections: () => [],
    availableCollections: () => [],
    protectedTags: () => [],
    confirmedSkipFavorites: false,
    confirmedSkipCollections: () => [],
    statusLoaded: true,
    keptItems: () => [],
  },
)

const emit = defineEmits<{
  'update:minDays': [number]
  'update:includeUnseeded': [boolean]
  'update:skipFavorites': [boolean]
  'update:skipCollections': [string[]]
  confirmed: [ReleaseLocalStatus | null]
  'kept-changed': [{ count: number; items: ReleaseKeptItem[] }]
}>()

const preview = ref<ReleasePreviewSnapshot>(createEmptyPreviewSnapshot())
const loadingInitial = ref(false)
const loadingMore = ref(false)
const confirming = ref(false)
const keepingGroupIds = ref<string[]>([])
const searchQuery = ref('')
const manualChecklistOpen = ref(false)
const minDaysInput = ref(String(props.minDays))
let pollTimer: ReturnType<typeof setTimeout> | undefined
let loadSeq = 0
let activeRequestKey: string | null = null

watch(
  () => props.minDays,
  next => {
    minDaysInput.value = String(next)
  },
)

function handleMinDaysInput(raw: string | number | null | undefined) {
  const text = raw === null || raw === undefined ? '' : String(raw)
  minDaysInput.value = text
  if (text.trim() === '') return
  emit('update:minDays', normalizeSeedDays(text, props.minDays))
}

function handleMinDaysBlur() {
  minDaysInput.value = String(props.minDays)
}

function stopPolling() {
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = undefined
  }
}
onBeforeUnmount(() => {
  loadSeq += 1
  activeRequestKey = null
  stopPolling()
})

const requiresConfirm = computed(() =>
  needsReleaseConfirmation({
    enabled: props.enabled,
    confirmed: props.confirmed,
    confirmedMinDays: props.confirmedMinDays,
    draftMinDays: props.minDays,
    confirmedIncludeUnseeded: props.confirmedIncludeUnseeded,
    draftIncludeUnseeded: props.includeUnseeded,
    confirmedSkipFavorites: props.confirmedSkipFavorites,
    draftSkipFavorites: props.skipFavorites,
    confirmedSkipCollections: props.confirmedSkipCollections,
    draftSkipCollections: normalizedSkipCollections.value,
  }),
)
const currentProtectedTagsSig = computed(() => protectedTagsSignature(props.protectedTags))
const normalizedSkipCollections = computed(() => parseSkipCollections(props.skipCollections))
const currentSkipCollectionsKey = computed(() => skipCollectionsPreviewKey(normalizedSkipCollections.value))
const currentRequestKey = computed(() =>
  buildPreviewRequestKey({
    minDays: normalizeSeedDays(props.minDays),
    includeUnseeded: props.includeUnseeded,
    protectedTagsSig: currentProtectedTagsSig.value,
    skipFavorites: props.skipFavorites,
    skipCollectionsKey: currentSkipCollectionsKey.value,
  }),
)
const checklistVisible = computed(
  () => props.enabled && props.statusLoaded && (requiresConfirm.value || manualChecklistOpen.value),
)
const minDaysChanged = computed(
  () =>
    preview.value.phase === 'ready' &&
    preview.value.minSeedingDays !== null &&
    preview.value.minSeedingDays !== normalizeSeedDays(props.minDays),
)
const includeUnseededChanged = computed(
  () =>
    preview.value.phase === 'ready' &&
    preview.value.includeUnseeded !== null &&
    preview.value.includeUnseeded !== props.includeUnseeded,
)
const protectedTagsChanged = computed(
  () =>
    preview.value.phase === 'ready' &&
    preview.value.protectedTagsSig !== null &&
    preview.value.protectedTagsSig !== currentProtectedTagsSig.value,
)
const skipFavoritesChanged = computed(
  () =>
    preview.value.phase === 'ready' &&
    preview.value.skipFavorites !== null &&
    preview.value.skipFavorites !== props.skipFavorites,
)
const skipCollectionsChanged = computed(
  () =>
    preview.value.phase === 'ready' &&
    preview.value.skipCollectionsSig !== null &&
    preview.value.skipCollectionsSig !== currentSkipCollectionsKey.value,
)
const staleNoticeText = computed(() => {
  const changed: string[] = []
  if (minDaysChanged.value) changed.push('最少做种天数')
  if (includeUnseededChanged.value) changed.push('释放范围')
  if (skipFavoritesChanged.value) changed.push('跳过收藏影片')
  if (skipCollectionsChanged.value) changed.push('跳过指定合集')
  if (protectedTagsChanged.value) changed.push('保护标签')
  return changed.length > 0 ? `${changed.join('、')}已改动，请先刷新清单核对后再确认。` : null
})
const selection = computed(() => buildReleasePreviewSelection(preview.value, []))
const filteredRows = computed(() => filterReleaseRows(selection.value.rows, searchQuery.value ?? ''))
const isSearching = computed(() => (searchQuery.value ?? '').trim().length > 0)
const previewMinDays = computed(() => preview.value.minSeedingDays ?? normalizeSeedDays(props.minDays))
const totalSpaceLabel = computed(() => formatBytes(selection.value.effectiveReadyBytes) || '0 B')
const displayKeptCount = computed(() => Math.max(props.keptLocalCount, props.keptItems.length))
const actionDisabledHint = computed(() =>
  props.runtimeActionsEnabled ? null : props.runtimeActionBlockedReason || '保存启用插件后可操作',
)
const confirmBlockedHint = computed(() => {
  if (!props.runtimeActionsEnabled) return props.runtimeActionBlockedReason || '保存启用插件后可操作'
  if (loadingInitial.value || preview.value.phase === 'building') return '正在生成释放清单，请稍候'
  if (preview.value.phase !== 'ready') return '读取释放清单失败，请先重试后再确认'
  return ''
})
const progressPct = computed(() =>
  preview.value.phase === 'building' && preview.value.total > 0
    ? Math.min(100, Math.round((preview.value.scanned / preview.value.total) * 100))
    : undefined,
)
const collectionPlaceholder = computed(() =>
  props.availableCollections.length > 0 ? '选择或输入 Plex 合集' : '输入合集名，如 4K 珍藏',
)

const formatSubtitle = (item: { year?: number | null; item_count: number; media_type?: 'movie' | 'tv' | null }) =>
  [
    item.year ? String(item.year) : '',
    item.item_count > 1 ? (item.media_type === 'tv' ? `共 ${item.item_count} 集` : `共 ${item.item_count} 个文件`) : '',
  ]
    .filter(Boolean)
    .join(' · ')

const formatDaysMeta = (item: ReleasePreviewGroup, seeding: boolean) => {
  if (seeding) {
    return item.seeding_days !== null && item.seeding_days !== undefined
      ? `已做种 ${Math.floor(item.seeding_days)} 天，满 ${previewMinDays.value} 天后释放`
      : `做种未满 ${previewMinDays.value} 天，满天后释放`
  }
  if (item.seeding_days !== null && item.seeding_days !== undefined) {
    return item.torrent_names.length > 0
      ? `已做种 ${Math.floor(item.seeding_days)} 天`
      : `整理满 ${Math.floor(item.seeding_days)} 天 · 仅移除媒体库本地版本`
  }
  return item.torrent_names.length === 0 ? '无关联种子 · 仅移除媒体库本地版本' : ''
}

function mergeKeptItem(existing: readonly ReleaseKeptItem[], incoming: ReleaseKeptItem): ReleaseKeptItem[] {
  const incomingSet = new Set(incoming.unit_keys)
  const filtered = existing.filter(entry => !entry.unit_keys.some(key => incomingSet.has(key)))
  return [incoming, ...filtered]
}

function buildPreviewRequestKey(params: {
  minDays: number
  includeUnseeded: boolean
  protectedTagsSig: string
  skipFavorites: boolean
  skipCollectionsKey: string
}): string {
  return JSON.stringify([
    params.minDays,
    params.includeUnseeded,
    params.protectedTagsSig,
    params.skipFavorites,
    params.skipCollectionsKey,
  ])
}

/** 只读异步预览（严禁旁路保存配置），支持 building 轮询与 ready 分页。 */
async function fetchPreview(options?: { cursor?: string }) {
  stopPolling()
  loadSeq += 1
  const seq = loadSeq
  const append = Boolean(options?.cursor)
  if (append) loadingMore.value = true
  else if (preview.value.phase !== 'building') loadingInitial.value = true

  const reqDays = normalizeSeedDays(props.minDays)
  const reqIncludeUnseeded = props.includeUnseeded
  const reqTagsSig = currentProtectedTagsSig.value
  const reqSkipFavorites = props.skipFavorites
  const reqSkipCollections = normalizedSkipCollections.value
  const reqSkipCollectionsKey = currentSkipCollectionsKey.value
  activeRequestKey = buildPreviewRequestKey({
    minDays: reqDays,
    includeUnseeded: reqIncludeUnseeded,
    protectedTagsSig: reqTagsSig,
    skipFavorites: reqSkipFavorites,
    skipCollectionsKey: reqSkipCollectionsKey,
  })
  try {
    const res = await props.api.getReleasePreview({
      min_seeding_days: reqDays,
      protected_tags: reqTagsSig,
      include_unseeded: reqIncludeUnseeded,
      skip_favorites: reqSkipFavorites,
      skip_collections: reqSkipCollections,
      cursor: options?.cursor,
      limit: PREVIEW_PAGE_LIMIT,
    })
    if (seq !== loadSeq || (!checklistVisible.value && !append)) return
    if (!res.ok || !res.data) {
      const adminErr = !res.ok && isAdminRequiredError(res)
      preview.value = {
        ...preview.value,
        phase: 'error',
        isAdminRequired: adminErr,
        errorMessage: adminErr
          ? 'MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请更换管理员令牌后再试。'
          : res.message,
      }
      return
    }
    if (isBuildingPreview(res.data)) {
      preview.value = {
        ...preview.value,
        phase: 'building',
        scanned: res.data.scanned,
        total: res.data.total,
        minSeedingDays: res.data.min_seeding_days ?? reqDays,
        includeUnseeded: res.data.include_unseeded ?? reqIncludeUnseeded,
        protectedTagsSig: reqTagsSig,
        skipFavorites: reqSkipFavorites,
        skipCollectionsSig: reqSkipCollectionsKey,
        errorMessage: null,
        isAdminRequired: false,
      }
      pollTimer = setTimeout(() => void fetchPreview(), 1000)
      return
    }
    preview.value = applyReadyPreview(preview.value, res.data, append, {
      protectedTagsSig: reqTagsSig,
      includeUnseeded: reqIncludeUnseeded,
      skipFavorites: reqSkipFavorites,
      skipCollectionsSig: reqSkipCollectionsKey,
    })
  } finally {
    if (seq === loadSeq) {
      loadingInitial.value = false
      loadingMore.value = false
    }
  }
}

watch(
  [checklistVisible, () => props.includeUnseeded, () => props.skipFavorites, currentSkipCollectionsKey] as const,
  ([vis, nextInclude, nextSkipFav, nextSkipColsKey], prev) => {
    const [prevVis, prevInclude, prevSkipFav, prevSkipColsKey] = prev ?? [false, false, false, '']
    if (!vis) {
      loadSeq += 1
      activeRequestKey = null
      loadingInitial.value = false
      loadingMore.value = false
      stopPolling()
      return
    }
    const opened = !prevVis
    const filterChanged =
      Boolean(prevVis) &&
      (nextInclude !== prevInclude || nextSkipFav !== prevSkipFav || nextSkipColsKey !== prevSkipColsKey)
    const snapshotOutdated =
      preview.value.phase === 'idle' ||
      preview.value.phase === 'error' ||
      preview.value.minSeedingDays !== normalizeSeedDays(props.minDays) ||
      preview.value.includeUnseeded !== nextInclude ||
      preview.value.protectedTagsSig !== currentProtectedTagsSig.value ||
      preview.value.skipFavorites !== nextSkipFav ||
      preview.value.skipCollectionsSig !== nextSkipColsKey
    if (
      (opened && snapshotOutdated && activeRequestKey !== currentRequestKey.value) ||
      (filterChanged && (snapshotOutdated || activeRequestKey !== currentRequestKey.value))
    ) {
      void fetchPreview()
    }
  },
  { immediate: true },
)

watch(
  () => props.enabled,
  en => {
    if (!en) {
      manualChecklistOpen.value = false
      loadSeq += 1
      activeRequestKey = null
      loadingInitial.value = false
      loadingMore.value = false
      stopPolling()
    }
  },
)

/** 立即将候选影片或剧集写入保留本地，不开启自动释放且无需等待确认清单。 */
async function handleKeepItem(item: ReleasePreviewGroup) {
  if (!props.runtimeActionsEnabled || keepingGroupIds.value.includes(item.group_id)) return
  keepingGroupIds.value = [...keepingGroupIds.value, item.group_id]
  const payloadItem: ReleaseKeptItem = {
    title: item.title,
    year: item.year,
    media_type: item.media_type,
    item_count: item.item_count,
    estimated_freed_bytes: item.estimated_freed_bytes,
    unit_keys: [...item.unit_keys],
  }
  try {
    const res = await props.api.keepReleaseLocal({ items: [payloadItem] })
    if (!res.ok) {
      props.toast?.error?.(res.message)
      return
    }
    preview.value = removeGroupsFromPreview(preview.value, item.unit_keys)
    const nextItems = Array.isArray(res.data?.kept_items)
      ? res.data.kept_items
      : mergeKeptItem(props.keptItems, payloadItem)
    const nextCount =
      res.data && typeof res.data.kept_local_count === 'number'
        ? Math.max(0, res.data.kept_local_count)
        : Math.max(props.keptLocalCount + 1, nextItems.length)
    emit('kept-changed', { count: nextCount, items: nextItems })
    props.toast?.success?.(res.message || `已将「${item.title}」设为保留本地`)
    notifyCirvelStatusChanged()
  } finally {
    keepingGroupIds.value = keepingGroupIds.value.filter(id => id !== item.group_id)
  }
}

function handlePanelKeptChanged(payload: {
  count: number
  items: ReleaseKeptItem[]
  keptKeys?: string[]
  restoredKeys?: string[]
  restoredAll?: boolean
}) {
  if (payload.keptKeys?.length) {
    preview.value = removeGroupsFromPreview(preview.value, payload.keptKeys)
    if (checklistVisible.value && preview.value.phase === 'ready') void fetchPreview()
  } else if ((payload.restoredKeys?.length || payload.restoredAll) && checklistVisible.value) {
    void fetchPreview()
  }
  emit('kept-changed', { count: payload.count, items: payload.items })
}

async function handleConfirm() {
  if (!props.runtimeActionsEnabled || confirming.value) return
  if (staleNoticeText.value) {
    props.toast?.info?.(staleNoticeText.value)
    return
  }
  const count = selection.value.effectiveReadyCount
  const seedingCount = selection.value.activeSeedingCount
  const unseededHint = props.includeUnseeded ? '（含无做种任务，无关联时只移除媒体库本地版本）' : ''
  const accepted = await props.confirmDialog({
    type: 'warn',
    title: requiresConfirm.value ? '确认开始自动释放本地' : '确认更新释放本地清单',
    content:
      count > 0
        ? `确认后先核验清单里的 ${count} 部影片（预计腾出 ${totalSpaceLabel.value}）。现在和今后符合条件的本地版本${unseededHint}都会通过 Plex 自动删除，无法恢复。STRM 无法打开或文件大小不一致时会跳过。`
        : seedingCount > 0
          ? `当前没有立即释放的候选影片，另有 ${seedingCount} 项仍在做种期内。确认后，今后满足条件的本地版本${unseededHint}会通过 Plex 自动删除，无法恢复。`
          : `当前没有候选影片。确认后，今后符合条件的本地版本${unseededHint}会通过 Plex 自动删除，无法恢复。`,
    confirmText: requiresConfirm.value ? '确认开始' : '确认更新',
    cancelText: '取消',
  })
  if (!accepted) return

  confirming.value = true
  try {
    const outcome = await executeReleaseConfirmFlow(
      {
        minSeedingDays: normalizeSeedDays(props.minDays),
        previewMinDays: preview.value.minSeedingDays,
        includeUnseeded: props.includeUnseeded,
        previewIncludeUnseeded: preview.value.includeUnseeded,
        protectedTagsSig: currentProtectedTagsSig.value,
        previewProtectedTagsSig: preview.value.protectedTagsSig,
        skipFavorites: props.skipFavorites,
        previewSkipFavorites: preview.value.skipFavorites,
        skipCollections: normalizedSkipCollections.value,
        skipCollectionsSig: currentSkipCollectionsKey.value,
        previewSkipCollectionsSig: preview.value.skipCollectionsSig,
        keepLocalUnitKeys: [],
        needsSave: props.needsSaveBeforeConfirm,
      },
      { saveBeforeConfirm: props.saveBeforeConfirm, confirmRelease: req => props.api.confirmReleaseLocal(req) },
    )
    if (!outcome.ok) {
      if (outcome.conflict) {
        props.toast?.warning?.(outcome.message)
        await fetchPreview()
      } else props.toast?.error?.(outcome.message)
      return
    }
    manualChecklistOpen.value = false
    props.toast?.success?.(outcome.message)
    emit('confirmed', outcome.status ?? null)
    notifyCirvelStatusChanged()
  } finally {
    confirming.value = false
  }
}
</script>

<template>
  <VExpandTransition>
    <div v-show="enabled" class="cv-nested-block">
      <!-- ① 释放规则 -->
      <div class="cv-nested-item cv-nested-item--split">
        <div class="cv-setting-row__copy">
          <label for="cv-min-seed-days" class="cv-sub-title cv-setting-label">最少做种天数</label>
          <div class="cv-desc mt-1">做种满这个天数且网盘版本可用后自动释放本地副本，0 表示不等。</div>
          <div v-if="minDaysChanged" class="mt-2">
            <VBtn
              color="primary"
              size="small"
              variant="tonal"
              :loading="loadingInitial || preview.phase === 'building'"
              @click="fetchPreview()"
            >
              按新天数刷新清单
            </VBtn>
          </div>
        </div>
        <VTextField
          id="cv-min-seed-days"
          :model-value="minDaysInput"
          class="cv-days-input cv-num"
          color="primary"
          density="compact"
          hide-details
          max="365"
          min="0"
          suffix="天"
          type="number"
          variant="outlined"
          @update:model-value="handleMinDaysInput"
          @blur="handleMinDaysBlur"
        />
      </div>

      <div class="cv-nested-item cv-nested-item--split">
        <div class="cv-setting-row__copy">
          <label for="cv-release-include-unseeded" class="cv-sub-title cv-setting-label">
            同时释放没有做种任务的本地文件
          </label>
          <div class="cv-desc mt-1">无关联做种任务时只移除 Plex 媒体库本地版本，不动下载源和种子。</div>
        </div>
        <VSwitch
          id="cv-release-include-unseeded"
          :model-value="includeUnseeded"
          color="primary"
          hide-details
          @update:model-value="emit('update:includeUnseeded', Boolean($event))"
        />
      </div>

      <div class="cv-nested-item cv-nested-item--split">
        <div class="cv-setting-row__copy">
          <label for="cv-release-skip-favorites" class="cv-sub-title cv-setting-label">跳过收藏影片</label>
          <div class="cv-desc mt-1">
            按 MoviePilot 所连 Plex 账号的五星收藏跳过（对应 Infuse 收藏），剧集按整部剧或单集核对。
          </div>
        </div>
        <VSwitch
          id="cv-release-skip-favorites"
          :model-value="skipFavorites"
          color="primary"
          hide-details
          @update:model-value="emit('update:skipFavorites', Boolean($event))"
        />
      </div>

      <div class="cv-nested-item d-flex flex-column ga-2">
        <div class="cv-setting-row__copy">
          <label for="cv-release-skip-collections" class="cv-sub-title cv-setting-label">跳过指定合集</label>
          <div class="cv-desc mt-1">
            属于这些 Plex 合集的电影或整部剧不会被自动释放，可直接点选或输入合集名按回车添加。
          </div>
        </div>
        <VCombobox
          id="cv-release-skip-collections"
          :items="availableCollections"
          :model-value="skipCollections"
          aria-label="跳过指定合集"
          chips
          closable-chips
          color="primary"
          density="compact"
          hide-details
          hide-no-data
          multiple
          :placeholder="collectionPlaceholder"
          variant="outlined"
          @update:model-value="emit('update:skipCollections', parseSkipCollections($event))"
        />
      </div>

      <!-- ② 常驻「保留本地」搜索与已保留名单 -->
      <ReleaseKeepLocalPanel
        :kept-local-count="keptLocalCount"
        :kept-items="keptItems"
        :runtime-actions-enabled="runtimeActionsEnabled"
        :runtime-action-blocked-reason="runtimeActionBlockedReason"
        :api="api"
        :toast="toast"
        :confirm-dialog="confirmDialog"
        @kept-changed="handlePanelKeptChanged"
      />

      <!-- ③ 待释放预览清单 -->
      <div v-if="checklistVisible" class="cv-nested-item d-flex flex-column ga-3">
        <div class="cv-checklist-head">
          <div class="cv-setting-row__copy cv-checklist-head__copy">
            <div class="cv-sub-title">{{ requiresConfirm ? '待确认释放清单' : '待释放清单' }}</div>
            <div class="cv-desc mt-1">
              {{
                requiresConfirm
                  ? '不想释放的影片点「保留本地」即刻记住，核对无误后再确认开启自动释放。'
                  : '核验通过后才会自动释放，不想释放的影片点「保留本地」即刻记住。'
              }}
            </div>
          </div>
          <div v-if="preview.phase === 'ready'" class="d-flex flex-wrap align-center ga-2">
            <VChip color="primary" size="small" variant="tonal" class="cv-num cv-no-shrink">
              将释放 {{ selection.effectiveReadyCount }} 部 · 预计腾出 {{ totalSpaceLabel }}
            </VChip>
            <VChip v-if="displayKeptCount > 0" color="default" size="small" variant="tonal" class="cv-num cv-no-shrink">
              已保留 {{ displayKeptCount }} 项
            </VChip>
          </div>
        </div>

        <div
          v-if="protectedTagsChanged || includeUnseededChanged || skipFavoritesChanged || skipCollectionsChanged"
          class="cv-stale-notice"
          role="status"
        >
          <VIcon icon="mdi-alert-circle-outline" color="warning" size="16" class="cv-no-shrink" />
          <span class="flex-grow-1 cv-desc">{{ staleNoticeText }}</span>
          <VBtn
            color="primary"
            size="small"
            variant="tonal"
            :loading="loadingInitial || preview.phase === 'building'"
            @click="fetchPreview()"
          >
            刷新释放清单
          </VBtn>
        </div>

        <div class="cv-subbox">
          <VSkeletonLoader v-if="loadingInitial" type="list-item-two-line@3" />
          <div v-else-if="preview.phase === 'building'" class="d-flex flex-column ga-2">
            <div class="cv-desc cv-num">
              {{
                preview.total > 0
                  ? `正在生成只读释放清单，已核对 ${preview.scanned} / ${preview.total}`
                  : '正在核对媒体库本地与 STRM 副本，生成只读释放清单…'
              }}
            </div>
            <VProgressLinear
              color="primary"
              :indeterminate="progressPct === undefined"
              :model-value="progressPct"
              rounded
              height="6"
            />
          </div>
          <div v-else-if="preview.phase === 'error'" class="d-flex flex-wrap align-center ga-2" role="alert">
            <VIcon
              :icon="preview.isAdminRequired ? 'mdi-shield-key-outline' : 'mdi-alert-circle-outline'"
              color="error"
              size="18"
              class="cv-no-shrink"
            />
            <span class="cv-desc">{{ ensureSentencePeriod(preview.errorMessage || '读取释放清单失败') }}</span>
            <VBtn color="default" size="small" variant="outlined" @click="fetchPreview()">重试</VBtn>
          </div>
          <template v-else>
            <div v-if="selection.rows.length > 0" class="cv-release-search">
              <VTextField
                :model-value="searchQuery"
                aria-label="搜索候选影片"
                clearable
                color="primary"
                density="compact"
                hide-details
                placeholder="搜索片名、年份或种子名"
                prepend-inner-icon="mdi-magnify"
                variant="outlined"
                @update:model-value="searchQuery = $event ?? ''"
              />
              <span v-if="isSearching" class="cv-meta cv-num cv-no-shrink">
                找到 {{ filteredRows.length }} / {{ selection.rows.length }} 部
              </span>
            </div>

            <div v-if="filteredRows.length > 0" class="cv-release-list" role="list">
              <div
                v-for="(item, index) in filteredRows"
                :key="item.group.group_id"
                role="listitem"
                class="cv-release-row"
                :class="{ 'cv-release-row--bordered': index > 0 }"
              >
                <div class="cv-setting-row__copy">
                  <div class="cv-release-row__head">
                    <span class="cv-item-title cv-break-word">{{ item.group.title }}</span>
                    <span v-if="formatSubtitle(item.group)" class="cv-meta cv-num cv-no-shrink">{{
                      formatSubtitle(item.group)
                    }}</span>
                    <VChip v-if="item.seeding" color="info" size="x-small" variant="tonal" class="cv-no-shrink">
                      仍在做种
                    </VChip>
                  </div>
                  <div v-if="formatDaysMeta(item.group, item.seeding)" class="cv-meta cv-num mt-1">
                    {{ formatDaysMeta(item.group, item.seeding) }}
                  </div>
                </div>
                <div class="d-flex align-center ga-1 flex-shrink-0">
                  <span :class="item.seeding ? 'cv-meta' : 'cv-item-title'" class="cv-num cv-no-shrink">{{
                    formatBytes(item.group.estimated_freed_bytes)
                  }}</span>
                  <VBtn
                    color="default"
                    size="small"
                    variant="text"
                    :disabled="!runtimeActionsEnabled"
                    :loading="keepingGroupIds.includes(item.group.group_id)"
                    :title="actionDisabledHint || undefined"
                    @click="handleKeepItem(item.group)"
                  >
                    保留本地
                  </VBtn>
                </div>
              </div>
            </div>

            <div v-else-if="isSearching" class="cv-search-empty">
              <span class="cv-desc">没有匹配的候选影片</span>
              <VBtn color="default" size="small" variant="text" @click="searchQuery = ''">清空搜索</VBtn>
            </div>

            <div v-else class="cv-desc">
              {{
                preview.nextCursor
                  ? '当前已加载条目均已设为保留本地，可继续加载其余候选。'
                  : includeUnseeded
                    ? '当前没有立即释放的影片，确认后会在后续影片满足条件时自动释放，无关联种子时只移除媒体库本地版本。'
                    : `当前没有立即释放的影片，确认后会在后续影片做种满 ${minDays} 天且核验通过时自动释放。`
              }}
            </div>

            <div v-if="preview.nextCursor" class="pt-2 text-center">
              <VBtn
                color="default"
                size="small"
                variant="tonal"
                :loading="loadingMore"
                @click="fetchPreview({ cursor: preview.nextCursor })"
              >
                {{
                  preview.groups.length > 0
                    ? `加载更多（已显示 ${preview.groups.length} / 共 ${preview.totalGroups} 部）`
                    : `加载更多（还有 ${preview.totalGroups} 部未显示）`
                }}
              </VBtn>
            </div>
          </template>
        </div>

        <div v-if="selection.activeSeedingCount > 0" class="cv-meta cv-num">
          其中 {{ selection.activeSeedingCount }} 项仍在做种期内，暂不计入上方数量与容量，满
          {{ previewMinDays }} 天且核验通过后自动释放。
        </div>
        <div v-if="preview.skippedNotes.length > 0" class="cv-meta cv-pretty">
          {{ ensureSentencePeriod(preview.skippedNotes.join(' · ')) }}
        </div>

        <div class="d-flex flex-wrap align-center justify-space-between ga-2">
          <div class="d-flex flex-wrap align-center ga-2">
            <span v-if="confirmBlockedHint" class="cv-action-hint">{{ confirmBlockedHint }}</span>
            <span v-else class="cv-meta">{{
              requiresConfirm ? '未确认前不会自动删除本地文件' : '已开启自动释放'
            }}</span>
          </div>
          <div class="d-flex flex-wrap align-center ga-2">
            <VBtn
              v-if="!requiresConfirm"
              color="default"
              size="small"
              variant="text"
              @click="manualChecklistOpen = false"
              >收起</VBtn
            >
            <VBtn
              color="primary"
              size="small"
              variant="flat"
              class="cv-confirm-release-btn"
              :loading="confirming"
              :disabled="!runtimeActionsEnabled || loadingInitial || preview.phase !== 'ready'"
              :title="confirmBlockedHint || undefined"
              @click="handleConfirm"
            >
              {{ requiresConfirm ? '确认释放清单' : '确认更新清单' }}
            </VBtn>
          </div>
        </div>
      </div>

      <div v-else-if="confirmed" class="cv-nested-item d-flex flex-wrap align-center justify-space-between ga-2">
        <span class="cv-desc">{{
          includeUnseeded
            ? '已开启自动释放（含无做种任务，无关联时只移除媒体库本地版本）。'
            : '已开启自动释放，满足条件的本地版本会通过 Plex 自动移除。'
        }}</span>
        <VBtn
          color="default"
          size="x-small"
          variant="outlined"
          class="cv-no-shrink"
          @click="
            () => {
              manualChecklistOpen = true
              void fetchPreview()
            }
          "
          >重新核对</VBtn
        >
      </div>
    </div>
  </VExpandTransition>
</template>

<style scoped>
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
.cv-checklist-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.5rem 1rem;
}
.cv-checklist-head__copy {
  flex: 1 1 16rem;
}
.cv-days-input {
  inline-size: 7rem;
}
.cv-days-input :deep(.v-field) {
  border-radius: var(--app-control-radius, 0.75rem) !important;
}
.cv-confirm-release-btn:disabled {
  opacity: 0.42 !important;
}
.cv-release-search {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.75rem;
  padding-block-end: 0.625rem;
  margin-block-end: 0.25rem;
  border-block-end: 1px solid var(--mp-border-subtle, rgba(var(--v-theme-on-surface), 0.07));
}
.cv-release-search :deep(.v-input) {
  flex: 1 1 14rem;
}
.cv-release-list {
  max-block-size: 24rem;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.cv-release-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 0.5rem 0.75rem;
  padding-block: 0.6rem;
}
.cv-release-row__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.25rem 0.45rem;
}
.cv-release-row--bordered {
  border-block-start: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
}
.cv-search-empty {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  padding-block: 1rem;
}
.cv-stale-notice {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 0.625rem;
  padding: 0.55rem 0.75rem;
  border: 1px solid var(--mp-warning-border, rgba(245, 158, 11, 0.28));
  border-radius: var(--app-control-radius, 0.75rem);
  background: var(--mp-warning-soft, rgba(245, 158, 11, 0.1));
}
@container (width <= 680px) {
  .cv-nested-block {
    padding-inline: 1.25rem 0.9375rem;
  }
  .cv-days-input {
    inline-size: 6.25rem;
  }
}
@container (width <= 480px) {
  .cv-release-row {
    grid-template-columns: minmax(0, 1fr);
    align-items: start;
    gap: 0.35rem;
  }
}
</style>

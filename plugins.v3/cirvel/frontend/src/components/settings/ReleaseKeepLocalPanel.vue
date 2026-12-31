<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import type { CirvelApiClient } from '@/data/cirvelApi'
import { notifyCirvelStatusChanged } from '@/data/cirvelApi'
import { ensureSentencePeriod, formatBytes } from '@/data/formatters'
import { isWorkLevelTvKeptItem } from '@/data/releaseLocalState'
import type { HostConfirm, HostToast, ReleaseKeptItem, ReleaseSearchItem } from '@/types/cirvel'

const SEARCH_DEBOUNCE_MS = 280
const SEARCH_LIMIT = 20

const props = withDefaults(
  defineProps<{
    keptLocalCount: number
    keptItems?: ReleaseKeptItem[]
    runtimeActionsEnabled: boolean
    runtimeActionBlockedReason: string | null
    api: CirvelApiClient
    toast: HostToast | null
    confirmDialog: HostConfirm
  }>(),
  { keptItems: () => [] },
)

const emit = defineEmits<{
  'kept-changed': [
    { count: number; items: ReleaseKeptItem[]; keptKeys?: string[]; restoredKeys?: string[]; restoredAll?: boolean },
  ]
}>()

const searchKeyword = ref('')
const searching = ref(false)
const searchCompletedQuery = ref('')
const searchError = ref<string | null>(null)
const searchResults = ref<ReleaseSearchItem[]>([])
const keepingKeys = ref<string[]>([])
const restoringKept = ref(false)
const restoringItemKey = ref<string | null>(null)
const keptListExpanded = ref(true)

let debounceTimer: ReturnType<typeof setTimeout> | undefined
let searchSeq = 0

function clearDebounce() {
  if (debounceTimer) {
    clearTimeout(debounceTimer)
    debounceTimer = undefined
  }
}

onBeforeUnmount(() => {
  searchSeq += 1
  clearDebounce()
})

const trimmedKeyword = computed(() => searchKeyword.value.trim())
const displayKeptCount = computed(() => Math.max(props.keptLocalCount, props.keptItems.length))
const actionDisabledHint = computed(() =>
  props.runtimeActionsEnabled ? null : props.runtimeActionBlockedReason || '保存启用插件后可操作',
)

const keptUnitKeySet = computed(() => {
  const keys = new Set<string>()
  for (const item of props.keptItems) {
    for (const key of item.unit_keys) keys.add(key)
  }
  return keys
})

const isResultKept = (item: ReleaseSearchItem): boolean => item.already_kept || keptUnitKeySet.value.has(item.unit_key)

const keptItemKey = (item: ReleaseKeptItem) => `${item.title}:${item.unit_keys.join(',')}`

const formatSearchSubtitle = (item: ReleaseSearchItem): string =>
  [item.year ? String(item.year) : '', item.media_type === 'tv' ? '剧集' : '电影'].filter(Boolean).join(' · ')

function formatSearchLibrary(item: ReleaseSearchItem): string {
  return [item.server_name.trim(), item.library_title.trim()].filter(Boolean).join(' · ')
}

function formatKeptSubtitle(item: ReleaseKeptItem): string {
  const parts: string[] = []
  if (item.year) parts.push(String(item.year))
  if (isWorkLevelTvKeptItem(item)) parts.push('整部剧')
  else if (item.item_count > 1) {
    parts.push(item.media_type === 'tv' ? `共 ${item.item_count} 集` : `共 ${item.item_count} 个文件`)
  } else if (item.media_type === 'movie' && (!item.estimated_freed_bytes || item.estimated_freed_bytes <= 0)) {
    parts.push('电影')
  }
  return parts.join(' · ')
}

function mergeKeptItem(existing: readonly ReleaseKeptItem[], incoming: ReleaseKeptItem): ReleaseKeptItem[] {
  const incomingSet = new Set(incoming.unit_keys)
  const filtered = existing.filter(entry => !entry.unit_keys.some(key => incomingSet.has(key)))
  return [incoming, ...filtered]
}

async function runSearch(query: string) {
  const kw = query.trim()
  clearDebounce()
  searchSeq += 1
  const seq = searchSeq
  if (!kw) {
    searching.value = false
    searchCompletedQuery.value = ''
    searchError.value = null
    searchResults.value = []
    return
  }
  searching.value = true
  searchError.value = null
  try {
    const res = await props.api.searchReleaseLocal({ q: kw, limit: SEARCH_LIMIT })
    if (seq !== searchSeq) return
    if (!res.ok || !Array.isArray(res.data)) {
      searchError.value = res.message || '搜索本地媒体库失败，请稍后重试'
      searchResults.value = []
      return
    }
    searchResults.value = res.data
    searchCompletedQuery.value = kw
  } finally {
    if (seq === searchSeq) searching.value = false
  }
}

function handleSearchInput(raw: string | null | undefined) {
  const next = raw ?? ''
  searchKeyword.value = next
  clearDebounce()
  searchSeq += 1
  searching.value = false
  const kw = next.trim()
  if (!kw) {
    searchCompletedQuery.value = ''
    searchError.value = null
    searchResults.value = []
    return
  }
  searchError.value = null
  debounceTimer = setTimeout(() => {
    void runSearch(kw)
  }, SEARCH_DEBOUNCE_MS)
}

watch(
  () => props.keptItems.length,
  (nextLen, prevLen) => {
    if (nextLen === 0) keptListExpanded.value = false
    else if (prevLen === 0) keptListExpanded.value = true
  },
)

/** 从本地库搜索候选一键写入作品级保留本地，整剧自动保护全季与后续新入库集。 */
async function handleKeepSearchItem(item: ReleaseSearchItem) {
  if (!props.runtimeActionsEnabled || isResultKept(item) || keepingKeys.value.includes(item.unit_key)) return
  keepingKeys.value = [...keepingKeys.value, item.unit_key]
  const payloadItem: ReleaseKeptItem = {
    title: item.title,
    year: item.year ?? null,
    media_type: item.media_type,
    item_count: 1,
    estimated_freed_bytes: 0,
    unit_keys: [item.unit_key],
  }
  try {
    const res = await props.api.keepReleaseLocal({ items: [payloadItem] })
    if (!res.ok) {
      props.toast?.error?.(res.message)
      return
    }
    searchResults.value = searchResults.value.map(entry =>
      entry.unit_key === item.unit_key ? { ...entry, already_kept: true } : entry,
    )
    const nextItems = Array.isArray(res.data?.kept_items)
      ? res.data.kept_items
      : mergeKeptItem(props.keptItems, payloadItem)
    const nextCount =
      res.data && typeof res.data.kept_local_count === 'number'
        ? Math.max(0, res.data.kept_local_count)
        : Math.max(props.keptLocalCount + 1, nextItems.length)
    keptListExpanded.value = true
    emit('kept-changed', { count: nextCount, items: nextItems, keptKeys: [item.unit_key] })
    props.toast?.success?.(res.message || `已将「${item.title}」设为保留本地`)
    notifyCirvelStatusChanged()
  } finally {
    keepingKeys.value = keepingKeys.value.filter(key => key !== item.unit_key)
  }
}

async function handleRestoreKeptItem(item: ReleaseKeptItem) {
  if (!props.runtimeActionsEnabled || restoringKept.value || restoringItemKey.value !== null) return
  const key = keptItemKey(item)
  restoringItemKey.value = key
  try {
    const res = await props.api.restoreKeptReleaseLocal(item.unit_keys)
    if (!res.ok) {
      props.toast?.error?.(res.message)
      return
    }
    const removedSet = new Set(item.unit_keys)
    let matchedSearchEntry = false
    let hasKeptSearchEntry = false
    searchResults.value = searchResults.value.map(entry => {
      if (removedSet.has(entry.unit_key)) {
        matchedSearchEntry = true
        return { ...entry, already_kept: false }
      }
      if (entry.already_kept) hasKeptSearchEntry = true
      return entry
    })
    const fallbackItems = props.keptItems.filter(entry => !entry.unit_keys.some(k => removedSet.has(k)))
    const nextItems = Array.isArray(res.data?.kept_items) ? res.data.kept_items : fallbackItems
    const nextCount =
      res.data && typeof res.data.kept_local_count === 'number'
        ? Math.max(0, res.data.kept_local_count)
        : nextItems.length
    if (nextItems.length === 0) keptListExpanded.value = false
    emit('kept-changed', { count: nextCount, items: nextItems, restoredKeys: [...item.unit_keys] })
    props.toast?.success?.(res.message || `已取消保留「${item.title}」`)
    notifyCirvelStatusChanged()
    // 跨等价保留键（如 plex:movie 与 movie:themoviedb）取消保留后，重跑一次当前搜索同步 already_kept。
    if (trimmedKeyword.value && !matchedSearchEntry && hasKeptSearchEntry) {
      void runSearch(trimmedKeyword.value)
    }
  } finally {
    restoringItemKey.value = null
  }
}

async function handleRestoreAllKept() {
  if (!props.runtimeActionsEnabled || restoringKept.value) return
  const accepted = await props.confirmDialog({
    type: 'warn',
    title: '重新允许自动释放',
    content: `确定后，这 ${displayKeptCount.value} 项已保留本地的条目会重新进入自动释放候选，满足条件后自动删除本地文件且无法恢复。`,
    confirmText: '重新允许释放',
    cancelText: '取消',
  })
  if (!accepted) return
  restoringKept.value = true
  try {
    const res = await props.api.restoreKeptReleaseLocal()
    if (!res.ok) {
      props.toast?.error?.(res.message)
      return
    }
    searchResults.value = searchResults.value.map(entry => ({ ...entry, already_kept: false }))
    keptListExpanded.value = false
    emit('kept-changed', {
      count: Math.max(0, res.data?.kept_local_count ?? 0),
      items: Array.isArray(res.data?.kept_items) ? res.data.kept_items : [],
      restoredAll: true,
    })
    props.toast?.success?.(res.message || '已重新允许这些条目进入自动释放')
    notifyCirvelStatusChanged()
  } finally {
    restoringKept.value = false
  }
}
</script>

<template>
  <div class="cv-nested-item d-flex flex-column ga-3">
    <div class="cv-keep-head">
      <div class="cv-setting-row__copy">
        <label for="cv-release-keep-search" class="cv-sub-title cv-setting-label">保留本地</label>
        <div class="cv-desc mt-1">搜索 Plex 本地库里的电影或剧集提前加入保留，整部剧会自动保护全季与后续新入库集。</div>
      </div>
    </div>

    <VTextField
      id="cv-release-keep-search"
      :model-value="searchKeyword"
      aria-label="搜索本地库影片加入保留"
      clearable
      color="primary"
      density="compact"
      hide-details
      placeholder="搜索本地库电影或剧集"
      prepend-inner-icon="mdi-magnify"
      variant="outlined"
      @update:model-value="handleSearchInput"
    />

    <div v-if="trimmedKeyword.length > 0" class="cv-subbox" aria-live="polite">
      <div v-if="searchError" class="d-flex flex-wrap align-center ga-2" role="alert">
        <VIcon icon="mdi-alert-circle-outline" color="error" size="16" class="cv-no-shrink" />
        <span class="cv-desc flex-grow-1">{{ ensureSentencePeriod(searchError) }}</span>
        <VBtn color="default" size="small" variant="outlined" @click="runSearch(trimmedKeyword)">重试</VBtn>
      </div>
      <div
        v-else-if="searching || searchCompletedQuery !== trimmedKeyword"
        class="d-flex align-center ga-2 py-1"
        role="status"
      >
        <VProgressCircular color="primary" indeterminate size="16" width="2" class="cv-no-shrink" />
        <span class="cv-desc">正在搜索 Plex 本地库…</span>
      </div>
      <div v-else-if="searchResults.length > 0" class="cv-keep-search-list" role="list">
        <div
          v-for="(item, index) in searchResults"
          :key="item.unit_key"
          role="listitem"
          class="cv-keep-search-row"
          :class="{ 'cv-keep-search-row--bordered': index > 0 }"
        >
          <div class="cv-setting-row__copy">
            <div class="cv-keep-row__head">
              <span class="cv-item-title cv-break-word">{{ item.title }}</span>
              <span class="cv-meta cv-num cv-no-shrink">{{ formatSearchSubtitle(item) }}</span>
            </div>
            <div v-if="formatSearchLibrary(item)" class="cv-meta mt-1">{{ formatSearchLibrary(item) }}</div>
          </div>
          <div class="flex-shrink-0">
            <VBtn
              v-if="isResultKept(item)"
              color="default"
              size="small"
              variant="tonal"
              disabled
              class="cv-kept-state-btn"
            >
              已保留
            </VBtn>
            <VBtn
              v-else
              color="primary"
              size="small"
              variant="tonal"
              :disabled="!runtimeActionsEnabled"
              :loading="keepingKeys.includes(item.unit_key)"
              :title="actionDisabledHint || undefined"
              @click="handleKeepSearchItem(item)"
            >
              保留本地
            </VBtn>
          </div>
        </div>
        <div v-if="searchResults.length >= SEARCH_LIMIT" class="cv-meta pt-2">
          最多显示 {{ SEARCH_LIMIT }} 条结果，可输入更完整的片名缩小范围。
        </div>
      </div>
      <div v-else class="cv-desc py-1">没有找到匹配的本地电影或剧集。</div>
    </div>

    <div v-if="displayKeptCount > 0" class="d-flex flex-column ga-2">
      <div class="d-flex flex-wrap align-center justify-space-between ga-2">
        <span class="cv-desc cv-num">已保留本地 {{ displayKeptCount }} 项，不会自动释放。</span>
        <div class="d-flex flex-wrap align-center ga-1 flex-shrink-0">
          <VBtn
            v-if="keptItems.length > 0"
            color="default"
            size="x-small"
            variant="text"
            :aria-expanded="keptListExpanded"
            @click="keptListExpanded = !keptListExpanded"
          >
            {{ keptListExpanded ? '收起' : '展开查看' }}
            <VIcon :icon="keptListExpanded ? 'mdi-chevron-up' : 'mdi-chevron-down'" size="15" end />
          </VBtn>
          <VBtn
            color="default"
            size="x-small"
            variant="outlined"
            class="cv-no-shrink"
            :disabled="!runtimeActionsEnabled"
            :loading="restoringKept"
            @click="handleRestoreAllKept"
          >
            全部重新允许释放
          </VBtn>
        </div>
      </div>

      <VExpandTransition>
        <div v-show="keptListExpanded && keptItems.length > 0" class="cv-subbox cv-kept-list" role="list">
          <div
            v-for="(item, idx) in keptItems"
            :key="keptItemKey(item)"
            role="listitem"
            class="cv-kept-row"
            :class="{ 'cv-kept-row--bordered': idx > 0 }"
          >
            <div class="cv-setting-row__copy">
              <div class="cv-keep-row__head">
                <span class="cv-item-title cv-break-word">{{ item.title }}</span>
                <span v-if="formatKeptSubtitle(item)" class="cv-meta cv-num cv-no-shrink">{{
                  formatKeptSubtitle(item)
                }}</span>
              </div>
            </div>
            <div class="d-flex align-center ga-2 flex-shrink-0">
              <span
                v-if="item.estimated_freed_bytes && item.estimated_freed_bytes > 0"
                class="cv-meta cv-num cv-no-shrink"
              >
                {{ formatBytes(item.estimated_freed_bytes) }}
              </span>
              <VBtn
                color="default"
                size="small"
                variant="text"
                :disabled="!runtimeActionsEnabled || restoringKept || restoringItemKey !== null"
                :loading="restoringItemKey === keptItemKey(item)"
                @click="handleRestoreKeptItem(item)"
              >
                取消保留
              </VBtn>
            </div>
          </div>
        </div>
      </VExpandTransition>
    </div>
  </div>
</template>

<style scoped>
.cv-keep-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.5rem 0.75rem;
}
.cv-keep-search-list {
  max-block-size: 16rem;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.cv-kept-list {
  max-block-size: 14rem;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.cv-keep-search-row,
.cv-kept-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 0.5rem 0.75rem;
  padding-block: 0.55rem;
}
.cv-keep-search-row:first-child,
.cv-kept-row:first-child {
  padding-block-start: 0.15rem;
}
.cv-keep-search-row:last-child,
.cv-kept-row:last-child {
  padding-block-end: 0.15rem;
}
.cv-keep-row__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.25rem 0.45rem;
}
.cv-keep-search-row--bordered,
.cv-kept-row--bordered {
  border-block-start: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
}
.cv-kept-state-btn:disabled {
  opacity: 0.56 !important;
}
@container (width <= 480px) {
  .cv-keep-search-row,
  .cv-kept-row {
    grid-template-columns: minmax(0, 1fr);
    align-items: start;
    gap: 0.35rem;
  }
  .cv-kept-row :deep(.v-btn--variant-text:first-child) {
    min-inline-size: auto;
    padding-inline: 0.5rem;
    margin-inline-start: -0.5rem;
  }
}
</style>

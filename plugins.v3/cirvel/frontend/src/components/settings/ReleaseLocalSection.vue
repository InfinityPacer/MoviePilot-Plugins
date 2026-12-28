<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import type { CirvelApiClient } from '@/data/cirvelApi'
import { notifyCirvelStatusChanged } from '@/data/cirvelApi'
import { normalizeSeedDays, protectedTagsSignature } from '@/data/configModel'
import { ensureSentencePeriod, formatBytes } from '@/data/formatters'
import {
  applyReadyPreview,
  createEmptyPreviewSnapshot,
  executeReleaseConfirmFlow,
  isAdminRequiredError,
  isBuildingPreview,
  needsReleaseConfirmation,
  resolveReleaseUnitKey,
  type ReleasePreviewSnapshot,
} from '@/data/releaseLocalState'
import type { HostConfirm, HostToast, ReleaseLocalStatus, ReleasePreviewGroup } from '@/types/cirvel'

const props = withDefaults(
  defineProps<{
    enabled: boolean
    minDays: number
    includeUnseeded: boolean
    protectedTags?: string[]
    confirmed: boolean
    confirmedMinDays: number | null
    confirmedIncludeUnseeded: boolean
    keptLocalCount: number
    runtimeActionsEnabled: boolean
    runtimeActionBlockedReason: string | null
    needsSaveBeforeConfirm: boolean
    api: CirvelApiClient
    toast: HostToast | null
    confirmDialog: HostConfirm
    saveBeforeConfirm: () => Promise<{ ok: boolean; message?: string }>
  }>(),
  { protectedTags: () => [] },
)

const emit = defineEmits<{
  'update:minDays': [number]
  'update:includeUnseeded': [boolean]
  confirmed: [ReleaseLocalStatus | null]
  'kept-restored': [number]
}>()

const preview = ref<ReleasePreviewSnapshot>(createEmptyPreviewSnapshot())
const loadingInitial = ref(false)
const loadingMore = ref(false)
const confirming = ref(false)
const restoringKept = ref(false)
const keepLocalUnitKeys = ref<string[]>([])
const manualChecklistOpen = ref(false)
let pollTimer: ReturnType<typeof setTimeout> | undefined
let loadSeq = 0

function stopPolling() {
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = undefined
  }
}
onBeforeUnmount(stopPolling)

const requiresConfirm = computed(() =>
  needsReleaseConfirmation({
    enabled: props.enabled,
    confirmed: props.confirmed,
    confirmedMinDays: props.confirmedMinDays,
    draftMinDays: props.minDays,
    confirmedIncludeUnseeded: props.confirmedIncludeUnseeded,
    draftIncludeUnseeded: props.includeUnseeded,
  }),
)
const currentProtectedTagsSig = computed(() => protectedTagsSignature(props.protectedTags))
const checklistVisible = computed(() => props.enabled && (requiresConfirm.value || manualChecklistOpen.value))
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
const staleNoticeText = computed(() => {
  const changed: string[] = []
  if (minDaysChanged.value) changed.push('最少做种天数')
  if (includeUnseededChanged.value) changed.push('释放范围')
  if (protectedTagsChanged.value) changed.push('保护标签')
  return changed.length > 0 ? `${changed.join('、')}已改动，请先刷新清单核对后再确认。` : null
})
const keepSet = computed(() => new Set(keepLocalUnitKeys.value))
const excludedItems = computed(() =>
  keepSet.value.size ? preview.value.groups.filter(i => keepSet.value.has(resolveReleaseUnitKey(i))) : [],
)
const activeItems = computed(() =>
  keepSet.value.size
    ? preview.value.groups.filter(i => !keepSet.value.has(resolveReleaseUnitKey(i)))
    : preview.value.groups,
)
const excludedCount = computed(() => excludedItems.value.length)
// 分页仅拉取前一批时按快照总量扣除用户本次排除项，确保总数与预计腾出容量准确。
const effectiveCount = computed(() =>
  Math.max(activeItems.value.length, preview.value.totalGroups - excludedItems.value.length),
)
const totalSpaceLabel = computed(() => {
  const loadedBytes = preview.value.groups.reduce((s, i) => s + i.estimated_freed_bytes, 0)
  const excludedBytes = excludedItems.value.reduce((s, i) => s + i.estimated_freed_bytes, 0)
  const effectiveBytes = Math.max(0, (preview.value.totalEstimatedFreedBytes || loadedBytes) - excludedBytes)
  return formatBytes(effectiveBytes) || '0 B'
})
const progressPct = computed(() =>
  preview.value.phase === 'building' && preview.value.total > 0
    ? Math.min(100, Math.round((preview.value.scanned / preview.value.total) * 100))
    : undefined,
)

const formatSubtitle = (item: ReleasePreviewGroup) =>
  [
    item.year ? String(item.year) : '',
    item.item_count > 1 ? (item.media_type === 'tv' ? `共 ${item.item_count} 集` : `共 ${item.item_count} 个文件`) : '',
  ]
    .filter(Boolean)
    .join(' · ')

const formatDaysMeta = (item: ReleasePreviewGroup) => {
  if (item.seeding_days !== null && item.seeding_days !== undefined) {
    return item.torrent_names.length > 0
      ? `已做种 ${Math.floor(item.seeding_days)} 天`
      : `整理满 ${Math.floor(item.seeding_days)} 天 · 仅移除媒体库本地版本`
  }
  return item.torrent_names.length === 0 ? '无关联种子 · 仅移除媒体库本地版本' : ''
}

/** 只读异步预览（严禁旁路保存配置），支持 building 轮询与 ready 分页。 */
async function fetchPreview(options?: { cursor?: string; resetKept?: boolean }) {
  stopPolling()
  loadSeq += 1
  const seq = loadSeq
  const append = Boolean(options?.cursor)
  if (options?.resetKept) keepLocalUnitKeys.value = []
  if (append) loadingMore.value = true
  else if (preview.value.phase !== 'building') loadingInitial.value = true

  const reqDays = normalizeSeedDays(props.minDays)
  const reqIncludeUnseeded = props.includeUnseeded
  const reqTagsSig = currentProtectedTagsSig.value
  try {
    const res = await props.api.getReleasePreview({
      min_seeding_days: reqDays,
      protected_tags: reqTagsSig,
      include_unseeded: reqIncludeUnseeded,
      cursor: options?.cursor,
      limit: 100,
    })
    if (seq !== loadSeq) return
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
        errorMessage: null,
        isAdminRequired: false,
      }
      pollTimer = setTimeout(() => void fetchPreview(), 1000)
      return
    }
    preview.value = applyReadyPreview(preview.value, res.data, append, {
      protectedTagsSig: reqTagsSig,
      includeUnseeded: reqIncludeUnseeded,
    })
  } finally {
    if (seq === loadSeq) {
      loadingInitial.value = false
      loadingMore.value = false
    }
  }
}

watch(
  [checklistVisible, () => props.includeUnseeded] as const,
  ([vis, nextInclude], [prevVis, prevInclude]) => {
    if (!vis) {
      stopPolling()
      return
    }
    const opened = !prevVis
    const scopeChanged = Boolean(prevVis) && nextInclude !== prevInclude
    if (
      (opened &&
        (preview.value.phase === 'idle' ||
          preview.value.minSeedingDays !== normalizeSeedDays(props.minDays) ||
          preview.value.includeUnseeded !== nextInclude ||
          preview.value.protectedTagsSig !== currentProtectedTagsSig.value)) ||
      (scopeChanged && preview.value.includeUnseeded !== nextInclude)
    ) {
      void fetchPreview({ resetKept: true })
    }
  },
  { immediate: true },
)
watch(
  () => props.enabled,
  en => {
    if (!en) {
      manualChecklistOpen.value = false
      stopPolling()
    }
  },
)

function excludeItem(item: ReleasePreviewGroup) {
  const key = resolveReleaseUnitKey(item)
  if (!keepSet.value.has(key)) keepLocalUnitKeys.value = [...keepLocalUnitKeys.value, key]
}

async function handleConfirm() {
  if (!props.runtimeActionsEnabled || confirming.value) return
  if (staleNoticeText.value) {
    props.toast?.info?.(staleNoticeText.value)
    return
  }
  const count = effectiveCount.value
  const unseededHint = props.includeUnseeded ? '（含无做种任务，无关联时只移除媒体库本地版本）' : ''
  const accepted = await props.confirmDialog({
    type: 'warn',
    title: requiresConfirm.value ? '确认开始自动释放本地' : '确认更新释放本地清单',
    content:
      count > 0
        ? `确认后会释放清单里的 ${count} 部影片（预计腾出 ${totalSpaceLabel.value}），后续满足条件${unseededHint}会自动通过 Plex 删除本地版本，需 Plex 开启「允许删除媒体」且本地目录可写，删除后无法恢复。`
        : `当前没有立即释放的影片，确认后会在后续影片满足条件${unseededHint}时自动释放，删除后无法恢复。`,
    confirmText: '确认开始',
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
        keepLocalUnitKeys: keepLocalUnitKeys.value,
        needsSave: props.needsSaveBeforeConfirm,
      },
      { saveBeforeConfirm: props.saveBeforeConfirm, confirmRelease: req => props.api.confirmReleaseLocal(req) },
    )
    if (!outcome.ok) {
      if (outcome.conflict) {
        props.toast?.warning?.(outcome.message)
        await fetchPreview({ resetKept: true })
      } else props.toast?.error?.(outcome.message)
      return
    }
    manualChecklistOpen.value = false
    keepLocalUnitKeys.value = []
    props.toast?.success?.(outcome.message)
    emit('confirmed', outcome.status ?? null)
    notifyCirvelStatusChanged()
  } finally {
    confirming.value = false
  }
}

async function handleRestoreKept() {
  if (!props.runtimeActionsEnabled || restoringKept.value) return
  const accepted = await props.confirmDialog({
    type: 'warn',
    title: '重新允许自动释放',
    content: `确定后，这 ${props.keptLocalCount} 部保留本地的影片会重新进入自动释放候选，满足条件后自动删除本地文件且无法恢复。`,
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
    emit('kept-restored', Math.max(0, res.data?.kept_local_count ?? 0))
    props.toast?.success?.(res.message || '已重新允许这些影片进入自动释放')
    if (checklistVisible.value) void fetchPreview({ resetKept: true })
    notifyCirvelStatusChanged()
  } finally {
    restoringKept.value = false
  }
}
</script>

<template>
  <VExpandTransition>
    <div v-show="enabled" class="cv-nested-block">
      <div class="cv-nested-item cv-nested-item--split">
        <div class="cv-setting-row__copy">
          <label for="cv-min-seed-days" class="cv-sub-title cv-setting-label">最少做种天数</label>
          <div class="cv-desc mt-1">
            关联做种任务满这个天数后才释放，无完成时间按整理时间算，0 表示不等。做种已满天数的影片后续补上
            STRM，核验通过会直接释放。
          </div>
          <div v-if="minDaysChanged" class="mt-2">
            <VBtn
              color="primary"
              size="small"
              variant="tonal"
              :loading="loadingInitial || preview.phase === 'building'"
              @click="fetchPreview({ resetKept: true })"
            >
              按新天数刷新清单
            </VBtn>
          </div>
        </div>
        <VTextField
          id="cv-min-seed-days"
          :model-value="minDays"
          class="cv-days-input cv-num"
          color="primary"
          density="compact"
          hide-details
          max="365"
          min="0"
          suffix="天"
          type="number"
          variant="outlined"
          @update:model-value="emit('update:minDays', normalizeSeedDays($event))"
        />
      </div>

      <div class="cv-nested-item cv-nested-item--split">
        <div class="cv-setting-row__copy">
          <label for="cv-release-include-unseeded" class="cv-sub-title cv-setting-label">
            同时释放没有做种任务的本地文件
          </label>
          <div class="cv-desc mt-1">
            没有做种任务或无法确认关联种子的本地版本也会释放，但只移除 Plex 媒体库本地版本，不动下载源和种子。
          </div>
        </div>
        <VSwitch
          id="cv-release-include-unseeded"
          :model-value="includeUnseeded"
          color="primary"
          hide-details
          @update:model-value="emit('update:includeUnseeded', Boolean($event))"
        />
      </div>

      <div v-if="checklistVisible" class="cv-nested-item d-flex flex-column ga-3">
        <div class="cv-checklist-head">
          <div class="cv-setting-row__copy cv-checklist-head__copy">
            <div class="cv-sub-title">{{ requiresConfirm ? '待确认释放清单' : '待释放清单' }}</div>
            <div class="cv-desc mt-1">
              {{
                requiresConfirm
                  ? '请先核对清单。不想释放的影片，点「保留本地」。本地和 STRM 分放在两个库时，MoviePilot 需同步这两个库。释放后只保留 STRM 库的海报。'
                  : '接下来会自动释放的影片，不想释放的点「保留本地」。'
              }}
            </div>
          </div>
          <VChip
            v-if="preview.phase === 'ready'"
            color="primary"
            size="small"
            variant="tonal"
            class="cv-num cv-no-shrink"
          >
            {{ effectiveCount }} 部 · 腾出 {{ totalSpaceLabel }}
          </VChip>
        </div>

        <div v-if="protectedTagsChanged || includeUnseededChanged" class="cv-stale-notice" role="status">
          <VIcon icon="mdi-alert-circle-outline" color="warning" size="16" class="cv-no-shrink" />
          <span class="flex-grow-1 cv-desc">{{ staleNoticeText }}</span>
          <VBtn
            color="primary"
            size="small"
            variant="tonal"
            :loading="loadingInitial || preview.phase === 'building'"
            @click="fetchPreview({ resetKept: true })"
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
            <VBtn color="default" size="small" variant="outlined" @click="fetchPreview({ resetKept: true })">重试</VBtn>
          </div>
          <template v-else-if="activeItems.length > 0">
            <VVirtualScroll :items="activeItems" :item-height="58" max-height="380" class="cv-release-list">
              <template #default="{ item, index }">
                <div class="cv-release-row" :class="{ 'cv-release-row--bordered': index > 0 }">
                  <div class="cv-setting-row__copy">
                    <div class="cv-break-word">
                      <span class="cv-item-title">{{ item.title }}</span>
                      <template v-if="formatSubtitle(item)"
                        >{{ ' ' }}<span class="cv-meta cv-num">{{ formatSubtitle(item) }}</span></template
                      >
                    </div>
                    <div v-if="formatDaysMeta(item)" class="cv-meta cv-num mt-1">{{ formatDaysMeta(item) }}</div>
                  </div>
                  <div class="d-flex align-center ga-1 flex-shrink-0">
                    <span class="cv-item-title cv-num cv-no-shrink">{{ formatBytes(item.estimated_freed_bytes) }}</span>
                    <VBtn color="default" size="small" variant="text" @click="excludeItem(item)">保留本地</VBtn>
                  </div>
                </div>
              </template>
            </VVirtualScroll>
            <div v-if="preview.nextCursor" class="pt-2 text-center">
              <VBtn
                color="default"
                size="small"
                variant="tonal"
                :loading="loadingMore"
                @click="fetchPreview({ cursor: preview.nextCursor })"
              >
                加载更多（共 {{ preview.totalGroups }} 部）
              </VBtn>
            </div>
          </template>
          <div v-else class="cv-desc">
            {{
              includeUnseeded
                ? '当前没有立即释放的影片，确认后会在后续影片满足条件时自动释放，无关联种子时只移除媒体库本地版本。'
                : `当前没有立即释放的影片，确认后会在后续影片做种满 ${minDays} 天且核验通过时自动释放。`
            }}
          </div>
        </div>

        <div v-if="preview.seedingCount > 0" class="cv-meta cv-num">
          另有 {{ preview.seedingCount }} 部仍在做种期内，满 {{ minDays }} 天后自动释放。
        </div>
        <div v-if="preview.skippedNotes.length > 0" class="cv-meta cv-pretty">
          {{ ensureSentencePeriod(preview.skippedNotes.join(' · ')) }}
        </div>

        <div class="d-flex flex-wrap align-center justify-space-between ga-2">
          <div class="d-flex flex-wrap align-center ga-2">
            <span v-if="runtimeActionBlockedReason" class="cv-action-hint">{{ runtimeActionBlockedReason }}</span>
            <span v-else class="cv-meta">{{
              requiresConfirm ? '未确认前不会自动删除本地文件' : '已开启自动释放'
            }}</span>
            <VBtn v-if="excludedCount > 0" color="default" size="small" variant="text" @click="keepLocalUnitKeys = []"
              >恢复已保留本地的 {{ excludedCount }} 项</VBtn
            >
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
              :loading="confirming"
              :disabled="!runtimeActionsEnabled || loadingInitial || preview.phase !== 'ready'"
              @click="handleConfirm"
            >
              {{ requiresConfirm ? '确认释放清单' : '确认更新清单' }}
            </VBtn>
          </div>
        </div>
      </div>

      <div v-if="(!checklistVisible && confirmed) || keptLocalCount > 0" class="cv-nested-item d-flex flex-column ga-2">
        <div v-if="!checklistVisible && confirmed" class="d-flex flex-wrap align-center justify-space-between ga-2">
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
                void fetchPreview({ resetKept: true })
              }
            "
            >重新核对</VBtn
          >
        </div>
        <div v-if="keptLocalCount > 0" class="d-flex flex-wrap align-center justify-space-between ga-2">
          <span class="cv-desc cv-num">已保留 {{ keptLocalCount }} 部本地影片，不会自动释放。</span>
          <VBtn
            color="default"
            size="x-small"
            variant="outlined"
            class="cv-no-shrink"
            :disabled="!runtimeActionsEnabled"
            :loading="restoringKept"
            @click="handleRestoreKept"
            >重新允许释放</VBtn
          >
        </div>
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
</style>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'

import PluginKeyBox from '@/components/PluginKeyBox.vue'
import CloudMappingsSection from '@/components/settings/CloudMappingsSection.vue'
import DownloaderStatusCard from '@/components/settings/DownloaderStatusCard.vue'
import NotifySection from '@/components/settings/NotifySection.vue'
import ReleaseLocalSection from '@/components/settings/ReleaseLocalSection.vue'
import SettingToggleRow from '@/components/settings/SettingToggleRow.vue'
import { createCirvelApi, notifyCirvelStatusChanged } from '@/data/cirvelApi'
import {
  cloneConfigDraft,
  cloudMappingsSignature,
  countConfigDiffs,
  normalizeConfigDraft,
  normalizeSeedDays,
  parseProtectedTags,
  parseSkipCollections,
  protectedTagsSignature,
  serializeConfigPayload,
  skipCollectionsSignature,
  type CirvelConfigDraft,
} from '@/data/configModel'
import { useHostBridge } from '@/data/hostBridge'
import { canKeepConfirmedOnSave } from '@/data/releaseLocalState'
import type {
  CirvelPluginConfig,
  HostPluginApi,
  HostPluginSdk,
  ReleaseKeptItem,
  ReleaseLocalStatus,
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
  { initialConfig: null, api: () => ({}), hostSdk: null, pluginId: 'Cirvel', nestedInDialog: false, loading: false },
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
    // 父组件回传本组件刚发出的 @saved 快照时跳过重置，避免冲掉同屏尚未保存的草稿改动。
    if (countConfigDiffs(normalized, baseline.value) === 0 && normalized.pluginKey === baseline.value.pluginKey) {
      return
    }
    baseline.value = cloneConfigDraft(normalized)
    Object.assign(draft, cloneConfigDraft(normalized))
    saveError.value = null
  },
  { deep: true },
)

const rotatingKey = ref(false)
const backfillingPlexmatch = ref(false)
const savingAll = ref(false)
const saveError = ref<string | null>(null)
const cloudValidation = ref({
  hasConfigured: false,
  hasIncomplete: false,
  needsPreview: false,
  missingRequired: false,
})
const statusLoaded = ref(false)
const releaseConfirmed = ref(false)
const releaseConfirmedMinDays = ref<number | null>(null)
const releaseConfirmedIncludeUnseeded = ref(false)
const releaseConfirmedSkipFavorites = ref(false)
const releaseConfirmedSkipCollections = ref<string[]>([])
const availableCollections = ref<string[]>([])
const keptLocalCount = ref(0)
const keptItems = ref<ReleaseKeptItem[]>([])
const cloudSectionRef = ref<InstanceType<typeof CloudMappingsSection> | null>(null)

const cardVariant = computed(() => (props.nestedInDialog ? 'flat' : 'elevated'))
const cardClass = computed(() => (props.nestedInDialog ? 'border cv-glass-card' : 'cv-glass-card'))
const runtimeActionsEnabled = computed(() => draft.enabled && baseline.value.enabled)
const runtimeActionBlockedReason = computed(() =>
  !draft.enabled ? '启用插件后可用' : !baseline.value.enabled ? '保存启用后可用' : null,
)
const showCloudDirMapping = computed(() => draft.cloudDeleteEnabled || draft.cloudStrmRemoveEnabled)
// 保护标签仅作用于本地种子与源文件，不绑定删除网盘文件开关。
const showProtectedTags = computed(() => draft.linkedCleanupEnabled || draft.releaseLocalEnabled)
const baselineMappingsSig = computed(() => cloudMappingsSignature(baseline.value.cloudMappings))
const dirtyCount = computed(() => countConfigDiffs(draft, baseline.value))
const isDirty = computed(() => dirtyCount.value > 0)

const saveBlockedReason = computed(() => {
  if (dirtyCount.value === 0) return null
  if (showCloudDirMapping.value && cloudValidation.value.hasIncomplete)
    return '网盘目录对应还有未选完整的项，请补齐或移除'
  if (showCloudDirMapping.value && (!cloudValidation.value.hasConfigured || cloudValidation.value.missingRequired))
    return '请先添加并试算至少一条「网盘目录对应」'
  if (cloudValidation.value.needsPreview) return '请先点「试算对应结果」核对后再保存'
  return null
})

const needsSaveBeforeReleaseConfirm = computed(
  () =>
    draft.enabled !== baseline.value.enabled ||
    draft.releaseLocalEnabled !== baseline.value.releaseLocalEnabled ||
    normalizeSeedDays(draft.releaseLocalMinDays) !== normalizeSeedDays(baseline.value.releaseLocalMinDays) ||
    draft.releaseLocalIncludeUnseeded !== baseline.value.releaseLocalIncludeUnseeded ||
    draft.releaseLocalSkipFavorites !== baseline.value.releaseLocalSkipFavorites ||
    skipCollectionsSignature(draft.releaseLocalSkipCollections) !==
      skipCollectionsSignature(baseline.value.releaseLocalSkipCollections) ||
    protectedTagsSignature(draft.protectedTags) !== protectedTagsSignature(baseline.value.protectedTags),
)

watch(
  () => JSON.stringify(draft),
  () => saveError.value && (saveError.value = null),
)
const saveBarState = computed<SettingsSaveBarState>(() => ({
  dirtyCount: dirtyCount.value,
  saving: savingAll.value,
  blockedReason: saveBlockedReason.value,
  saveError: saveError.value,
}))
watch(isDirty, dirty => emit('update:dirty', dirty), { immediate: true })
watch(saveBarState, state => emit('update:save-state', state), { immediate: true })

onMounted(async () => {
  try {
    const res = await cirvelApi.getStatus()
    if (!res.ok || !res.data) return
    const rl = res.data.release_local
    if (rl) {
      releaseConfirmed.value = Boolean(rl.confirmed)
      releaseConfirmedMinDays.value = rl.confirmed_min_days ?? (rl.confirmed ? rl.min_seeding_days : null)
      releaseConfirmedIncludeUnseeded.value = rl.confirmed ? Boolean(rl.include_unseeded) : false
      releaseConfirmedSkipFavorites.value = rl.confirmed
        ? Boolean(rl.confirmed_skip_favorites ?? rl.skip_favorites)
        : false
      releaseConfirmedSkipCollections.value = rl.confirmed
        ? parseSkipCollections(rl.confirmed_skip_collections ?? rl.skip_collections ?? [])
        : []
      availableCollections.value = Array.isArray(rl.available_collections) ? rl.available_collections : []
      keptItems.value = Array.isArray(rl.kept_items) ? rl.kept_items : []
    }
    keptLocalCount.value = Math.max(0, rl?.kept_local_count ?? res.data.kept_local_count ?? keptItems.value.length)
  } finally {
    statusLoaded.value = true
  }
})

async function requestRotateKey() {
  if (!runtimeActionsEnabled.value || rotatingKey.value) return
  if (
    !(await bridge.confirm({
      type: 'warn',
      title: '更换插件密钥',
      content: '旧密钥立即失效，要去 Cirvel 重新填写。',
      confirmText: '确认换新',
      cancelText: '取消',
    }))
  )
    return
  rotatingKey.value = true
  try {
    const res = await cirvelApi.regenerateKey()
    if (!res.ok || !res.data) return void bridge.getToast()?.error?.(res.message)
    const nextKey = res.data.connection.plugin_key
    draft.pluginKey = nextKey
    baseline.value = { ...cloneConfigDraft(baseline.value), pluginKey: nextKey }
    bridge.getToast()?.success?.(res.message || '已生成新密钥，旧密钥立即失效')
    notifyCirvelStatusChanged()
  } finally {
    rotatingKey.value = false
  }
}

async function handleBackfillPlexmatch() {
  if (!runtimeActionsEnabled.value || backfillingPlexmatch.value) return
  if (
    !(await bridge.confirm({
      type: 'warn',
      title: '按整理记录补全 .plexmatch',
      content:
        '仅适配默认重命名目录结构。将按本地剧集整理记录批量写入 .plexmatch（保留多行自定义规则，更新单行 TMDB 编号），可能触发 Plex 重新匹配已入库剧集并重新扫描片头片尾，确定继续吗？',
      confirmText: '确认补全',
      cancelText: '取消',
    }))
  )
    return
  backfillingPlexmatch.value = true
  try {
    const res = await cirvelApi.backfillPlexmatch()
    if (!res.ok) return void bridge.getToast()?.error?.(res.message)
    if (res.data && res.data.failed > 0)
      bridge.getToast()?.warning?.(`${res.message}，另有 ${res.data.failed} 个目录无写入权限，请在状态页查看`)
    else bridge.getToast()?.success?.(res.message || '已完成 .plexmatch 补全')
    notifyCirvelStatusChanged()
  } finally {
    backfillingPlexmatch.value = false
  }
}

function syncReleaseConfirmedAfterSave(savedDraft: CirvelConfigDraft) {
  const nextCollections = parseSkipCollections(savedDraft.releaseLocalSkipCollections)
  if (
    !canKeepConfirmedOnSave({
      enabled: savedDraft.releaseLocalEnabled,
      confirmed: releaseConfirmed.value,
      confirmedMinDays: releaseConfirmedMinDays.value,
      nextMinDays: normalizeSeedDays(savedDraft.releaseLocalMinDays),
      confirmedIncludeUnseeded: releaseConfirmedIncludeUnseeded.value,
      nextIncludeUnseeded: savedDraft.releaseLocalIncludeUnseeded,
      confirmedSkipFavorites: releaseConfirmedSkipFavorites.value,
      nextSkipFavorites: savedDraft.releaseLocalSkipFavorites,
      confirmedSkipCollections: releaseConfirmedSkipCollections.value,
      nextSkipCollections: nextCollections,
    })
  ) {
    releaseConfirmed.value = false
    releaseConfirmedMinDays.value = null
    releaseConfirmedIncludeUnseeded.value = false
    releaseConfirmedSkipFavorites.value = false
    releaseConfirmedSkipCollections.value = []
  } else {
    releaseConfirmedIncludeUnseeded.value = savedDraft.releaseLocalIncludeUnseeded
    releaseConfirmedSkipFavorites.value = savedDraft.releaseLocalSkipFavorites
    releaseConfirmedSkipCollections.value = nextCollections
  }
}

async function saveReleaseConfigBeforeConfirm(): Promise<{ ok: boolean; message?: string }> {
  const normalizedMinDays = normalizeSeedDays(draft.releaseLocalMinDays)
  const normalizedTags = parseProtectedTags(draft.protectedTags)
  const normalizedCollections = parseSkipCollections(draft.releaseLocalSkipCollections)
  const nextDraft: CirvelConfigDraft = {
    ...cloneConfigDraft(baseline.value),
    enabled: draft.enabled,
    releaseLocalEnabled: true,
    releaseLocalMinDays: normalizedMinDays,
    releaseLocalIncludeUnseeded: draft.releaseLocalIncludeUnseeded,
    releaseLocalSkipFavorites: draft.releaseLocalSkipFavorites,
    releaseLocalSkipCollections: normalizedCollections,
    protectedTags: normalizedTags,
  }
  const payload = serializeConfigPayload(nextDraft)
  const res = await cirvelApi.savePluginConfig(payload)
  if (!res.ok) return { ok: false, message: res.message }
  syncReleaseConfirmedAfterSave(nextDraft)
  draft.releaseLocalMinDays = normalizedMinDays
  draft.releaseLocalSkipCollections = [...normalizedCollections]
  draft.protectedTags = [...normalizedTags]
  baseline.value = nextDraft
  emit('saved', payload)
  return { ok: true }
}

function handleReleaseConfirmed(status: ReleaseLocalStatus | null) {
  releaseConfirmed.value = true
  releaseConfirmedMinDays.value = status?.confirmed_min_days ?? normalizeSeedDays(draft.releaseLocalMinDays)
  releaseConfirmedIncludeUnseeded.value =
    status?.include_unseeded !== undefined ? Boolean(status.include_unseeded) : draft.releaseLocalIncludeUnseeded
  releaseConfirmedSkipFavorites.value =
    status?.confirmed_skip_favorites !== undefined && status.confirmed_skip_favorites !== null
      ? Boolean(status.confirmed_skip_favorites)
      : status?.skip_favorites !== undefined
        ? Boolean(status.skip_favorites)
        : draft.releaseLocalSkipFavorites
  releaseConfirmedSkipCollections.value = Array.isArray(status?.confirmed_skip_collections)
    ? parseSkipCollections(status.confirmed_skip_collections)
    : Array.isArray(status?.skip_collections)
      ? parseSkipCollections(status.skip_collections)
      : parseSkipCollections(draft.releaseLocalSkipCollections)
  if (status) {
    keptLocalCount.value = Math.max(0, status.kept_local_count ?? keptLocalCount.value)
    if (Array.isArray(status.kept_items)) keptItems.value = status.kept_items
  }
}

function handleKeptChanged(payload: { count: number; items: ReleaseKeptItem[] }) {
  keptLocalCount.value = Math.max(0, payload.count)
  keptItems.value = payload.items
}

async function commitSave(): Promise<boolean> {
  if (savingAll.value || saveBlockedReason.value || dirtyCount.value === 0) return false
  draft.releaseLocalMinDays = normalizeSeedDays(draft.releaseLocalMinDays)
  draft.releaseLocalSkipCollections = parseSkipCollections(draft.releaseLocalSkipCollections)
  draft.protectedTags = parseProtectedTags(draft.protectedTags)
  savingAll.value = true
  saveError.value = null
  try {
    const payload = serializeConfigPayload(draft)
    const res = await cirvelApi.savePluginConfig(payload)
    if (!res.ok) {
      saveError.value = res.message
      return false
    }
    syncReleaseConfirmedAfterSave(draft)
    if (draft.enabled && !draft.pluginKey.trim()) {
      const statusRes = await cirvelApi.getStatus()
      const generatedKey = statusRes.ok ? statusRes.data?.connection?.plugin_key?.trim() : ''
      if (generatedKey) {
        draft.pluginKey = generatedKey
        payload.plugin_key = generatedKey
      }
    }
    baseline.value = cloneConfigDraft(draft)
    bridge.getToast()?.success?.('Cirvel 设置已保存')
    notifyCirvelStatusChanged()
    emit('saved', payload)
    return true
  } finally {
    savingAll.value = false
  }
}

function discardChanges() {
  Object.assign(draft, cloneConfigDraft(baseline.value))
  cloudSectionRef.value?.resetPreview()
  saveError.value = null
}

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
    <div v-if="props.loading" class="d-flex flex-column ga-5" aria-busy="true">
      <VCard :variant="cardVariant" :class="cardClass"
        ><div class="cv-reading-liner pa-3"><VSkeletonLoader type="list-item-two-line" /></div
      ></VCard>
      <VCard :variant="cardVariant" :class="cardClass"
        ><div class="cv-reading-liner pa-3">
          <VSkeletonLoader v-for="idx in 3" :key="idx" type="list-item-two-line" /></div
      ></VCard>
    </div>

    <div v-else class="d-flex flex-column ga-5">
      <!-- 1. 基础 -->
      <section class="cv-group" aria-label="基础">
        <div class="cv-group-head"><span class="cv-group-title cv-canvas-pill">基础</span></div>
        <VCard :variant="cardVariant" :class="cardClass">
          <div class="cv-reading-liner">
            <SettingToggleRow
              id="cv-enabled"
              v-model="draft.enabled"
              title="启用 Cirvel 插件"
              :badge="draft.enabled ? '' : '已停用'"
              badge-tone="neutral"
              :description="
                draft.enabled
                  ? '接收 Cirvel 的消息，在 MoviePilot 删本地文件时保住 STRM。'
                  : '下面可以先设好，打开后才生效。'
              "
            />
            <VDivider />
            <SettingToggleRow
              id="cv-sidebar-nav"
              v-model="draft.sidebarNavEnabled"
              title="在侧边栏显示入口"
              description="关闭后收起左侧导航栏的 Cirvel 入口，仍可从「系统 → 插件」打开弹窗查看状态与设置。"
            />
          </div>
        </VCard>
      </section>

      <!-- 2. 连接密钥 -->
      <section class="cv-group" aria-label="连接密钥">
        <div class="cv-group-head"><span class="cv-group-title cv-canvas-pill">连接密钥</span></div>
        <VCard :variant="cardVariant" :class="cardClass">
          <div class="cv-reading-liner">
            <div class="cv-setting-row cv-setting-row--stacked">
              <div class="cv-setting-row__copy">
                <div class="cv-item-title">插件密钥</div>
                <div class="cv-desc mt-1">填进 Cirvel 面板的「MoviePilot」页，换新后旧密钥立即失效。</div>
              </div>
              <PluginKeyBox
                :plugin-key="draft.pluginKey"
                tone="surface"
                can-rotate
                auto-reveal-on-change
                :rotating="rotatingKey"
                :rotate-disabled="!runtimeActionsEnabled"
                :rotate-hint="
                  runtimeActionBlockedReason
                    ? draft.enabled
                      ? '保存启用后才能换新密钥'
                      : '启用插件后才能换新密钥'
                    : null
                "
                @rotate="requestRotateKey"
                @copy-failed="bridge.getToast()?.error?.('未能访问剪贴板，请显示后手动复制')"
              />
            </div>
          </div>
        </VCard>
      </section>

      <!-- 3. 入库与订阅 -->
      <section class="cv-group" aria-label="入库与订阅">
        <div class="cv-group-head"><span class="cv-group-title cv-canvas-pill">入库与订阅</span></div>
        <VCard :variant="cardVariant" :class="cardClass">
          <div class="cv-reading-liner">
            <SettingToggleRow
              id="cv-refresh-plex"
              v-model="draft.transferRefreshEnabled"
              title="整理后刷新 Plex"
              description="整理完成后只刷新新片所在的文件夹，不用全库扫描。"
            />
            <VDivider />
            <SettingToggleRow
              id="cv-backfill-sub"
              v-model="draft.subscribeBackfillEnabled"
              title="同步在库剧集到订阅进度"
              description="把 Plex 已有但订阅漏记的集数标为已下载，防止手动下载或外部入库后又被订阅重下。"
            />
            <VDivider />
            <SettingToggleRow
              id="cv-delete-cancel-sub"
              v-model="draft.deleteCancelSubscribeEnabled"
              title="删片后取消订阅"
              description="在 Plex 删空整部电影或剧集某一季（含边看边删把当季删空）后自动取消对应订阅并发送提醒，整理历史中删除文件不触发。"
            />
            <VDivider />
            <SettingToggleRow
              id="cv-plexmatch"
              v-model="draft.plexmatchEnabled"
              title="生成 .plexmatch"
              description="整理剧集时写入识别文件，帮 Plex 准确认出剧集。"
              :align-top="draft.plexmatchEnabled"
            >
              <div v-if="draft.plexmatchEnabled" class="d-flex flex-wrap align-center ga-2 mt-2">
                <VBtn
                  color="default"
                  size="small"
                  variant="tonal"
                  :disabled="!runtimeActionsEnabled"
                  :loading="backfillingPlexmatch"
                  @click="handleBackfillPlexmatch"
                  >按整理记录补全一次</VBtn
                >
                <span v-if="runtimeActionBlockedReason" class="cv-action-hint">{{ runtimeActionBlockedReason }}</span>
              </div>
            </SettingToggleRow>
          </div>
        </VCard>
      </section>

      <!-- 4. 清理与空间释放 -->
      <section class="cv-group" aria-label="清理与空间释放">
        <div class="cv-group-head"><span class="cv-group-title cv-canvas-pill">清理与空间释放</span></div>
        <VCard :variant="cardVariant" :class="cardClass">
          <div class="cv-reading-liner">
            <DownloaderStatusCard :api="cirvelApi" />
            <VDivider />
            <SettingToggleRow
              id="cv-linked-cleanup"
              v-model="draft.linkedCleanupEnabled"
              title="联动清理"
              badge="会删文件"
              description="在 Plex 里删片时，一起删掉本地源文件、种子和整理记录，无法恢复。"
            />
            <VDivider />
            <SettingToggleRow
              id="cv-delete-cloud"
              v-model="draft.cloudDeleteEnabled"
              title="删除网盘文件"
              badge="会删文件"
              description="在 Plex 里删 STRM 时，一起删掉网盘里对应的视频、附属文件和变空的影片文件夹，无法恢复。"
            />
            <VDivider />
            <SettingToggleRow
              id="cv-remove-cloud-strm"
              v-model="draft.cloudStrmRemoveEnabled"
              title="同步移除 STRM"
              description="在 MoviePilot 整理历史里删网盘文件时，同步移除 Plex 里对应的 STRM，不碰网盘视频。"
            />
            <CloudMappingsSection
              ref="cloudSectionRef"
              :visible="showCloudDirMapping"
              :mappings="draft.cloudMappings"
              :baseline-sig="baselineMappingsSig"
              :api="cirvelApi"
              :toast="bridge.getToast()"
              @update:mappings="draft.cloudMappings = $event"
              @validation-change="cloudValidation = $event"
            />
            <VDivider />
            <SettingToggleRow
              id="cv-release-local"
              v-model="draft.releaseLocalEnabled"
              title="释放本地"
              badge="会删文件"
              description="做种期满且网盘 STRM 可用时自动移除 Plex 本地副本，需开启允许删除媒体。"
            />
            <ReleaseLocalSection
              :enabled="draft.releaseLocalEnabled"
              :min-days="draft.releaseLocalMinDays"
              :include-unseeded="draft.releaseLocalIncludeUnseeded"
              :skip-favorites="draft.releaseLocalSkipFavorites"
              :skip-collections="draft.releaseLocalSkipCollections"
              :available-collections="availableCollections"
              :protected-tags="draft.protectedTags"
              :confirmed="releaseConfirmed"
              :confirmed-min-days="releaseConfirmedMinDays"
              :confirmed-include-unseeded="releaseConfirmedIncludeUnseeded"
              :confirmed-skip-favorites="releaseConfirmedSkipFavorites"
              :confirmed-skip-collections="releaseConfirmedSkipCollections"
              :status-loaded="statusLoaded"
              :kept-local-count="keptLocalCount"
              :kept-items="keptItems"
              :runtime-actions-enabled="runtimeActionsEnabled"
              :runtime-action-blocked-reason="runtimeActionBlockedReason"
              :needs-save-before-confirm="needsSaveBeforeReleaseConfirm"
              :api="cirvelApi"
              :toast="bridge.getToast()"
              :confirm-dialog="bridge.confirm"
              :save-before-confirm="saveReleaseConfigBeforeConfirm"
              @update:min-days="draft.releaseLocalMinDays = $event"
              @update:include-unseeded="draft.releaseLocalIncludeUnseeded = $event"
              @update:skip-favorites="draft.releaseLocalSkipFavorites = $event"
              @update:skip-collections="draft.releaseLocalSkipCollections = $event"
              @confirmed="handleReleaseConfirmed"
              @kept-changed="handleKeptChanged"
            />
            <VExpandTransition>
              <div v-show="showProtectedTags">
                <VDivider />
                <div class="cv-setting-row cv-setting-row--stacked">
                  <div class="cv-setting-row__copy">
                    <label for="cv-protected-tags" class="cv-item-title cv-setting-label">保护标签</label>
                    <div class="cv-desc mt-1">带这些标签的种子和源文件不会被清理。</div>
                  </div>
                  <VCombobox
                    id="cv-protected-tags"
                    :model-value="draft.protectedTags"
                    aria-label="保护标签"
                    chips
                    closable-chips
                    color="primary"
                    density="compact"
                    hide-details
                    hide-no-data
                    multiple
                    placeholder="输入标签后按回车添加，例如 H&R、保种"
                    variant="outlined"
                    @update:model-value="draft.protectedTags = parseProtectedTags($event)"
                  />
                </div>
              </div>
            </VExpandTransition>
          </div>
        </VCard>
      </section>

      <!-- 5. 用 MoviePilot 发通知 -->
      <NotifySection
        v-model:ingest-enabled="draft.ingestNotifyEnabled"
        v-model:play-enabled="draft.playNotifyEnabled"
        v-model:delete-enabled="draft.deleteNotifyEnabled"
        v-model:alert-enabled="draft.alertNotifyEnabled"
        :runtime-actions-enabled="runtimeActionsEnabled"
        :runtime-action-blocked-reason="runtimeActionBlockedReason"
        :card-variant="cardVariant"
        :card-class="cardClass"
        :api="cirvelApi"
        :toast="bridge.getToast()"
      />
    </div>
  </div>
</template>

<style scoped>
.cv-settings-panel {
  container-type: inline-size;
  min-inline-size: 0;
}
</style>

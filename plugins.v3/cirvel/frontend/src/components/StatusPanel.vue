<script setup lang="ts">
import { computed, ref } from 'vue'
import { useDisplay } from 'vuetify'

import MediaPoster from '@/components/MediaPoster.vue'
import NewArrivalsStrip from '@/components/NewArrivalsStrip.vue'
import OnboardingGuide from '@/components/OnboardingGuide.vue'
import PendingRow from '@/components/PendingRow.vue'
import { ensureSentencePeriod } from '@/data/formatters'
import { useHostBridge } from '@/data/hostBridge'
import { clampTitleBeforeYear, splitBreakablePath } from '@/data/pendingMeta'
import { useCirvelStatus } from '@/data/useCirvelState'
import type {
  ActivityDetailEntry,
  ActivityViewItem,
  HostPluginApi,
  HostPluginSdk,
  PendingActionId,
  PendingViewItem,
} from '@/types/cirvel'

import '@/styles/layout.css'

const props = withDefaults(
  defineProps<{
    api?: HostPluginApi
    hostSdk?: HostPluginSdk | null
    pluginId?: string
    nestedInDialog?: boolean
    showSettingsEntry?: boolean
    twoColumn?: boolean
    hideNewArrivals?: boolean
    hideOnboarding?: boolean
    hideErrorState?: boolean
  }>(),
  {
    api: () => ({}),
    hostSdk: null,
    pluginId: 'Cirvel',
    nestedInDialog: false,
    showSettingsEntry: true,
    twoColumn: false,
    hideNewArrivals: false,
    hideOnboarding: false,
    hideErrorState: false,
  },
)

const emit = defineEmits<{ openSettings: []; refreshed: [] }>()

const ACTIVITY_INIT = 8
const ACTIVITY_STEP = 24
const WAITING_INIT = 10
const DETAIL_ICONS: Record<ActivityDetailEntry['kind'], string> = {
  file: 'mdi-file-remove',
  cloud: 'mdi-cloud-off-outline',
  torrent: 'mdi-download-outline',
  history: 'mdi-history',
  dir: 'mdi-folder-remove-outline',
  subscribe: 'mdi-playlist-check',
  summary: 'mdi-check-circle-outline',
  kept: 'mdi-shield-check-outline',
}

const display = useDisplay()
const isNarrow = computed(() => display.smAndDown.value)
const bridge = useHostBridge(props)
const {
  snapshot,
  decisionItems,
  waitingItems,
  activeDecisionCount,
  activeWaitingCount,
  isLoading,
  isError,
  errorMessage,
  refreshing,
  busyIds,
  refresh,
  retryPendingItem,
  ignorePendingItem,
  decideReleaseSmall,
} = useCirvelStatus(bridge.getApi, bridge.getPluginId, bridge.getToast)

const showAllDecisions = ref(false)
const waitingExpanded = ref(false)
const showAllWaiting = ref(false)
const activityLimit = ref(ACTIVITY_INIT)
const expandedIds = ref<string[]>([])

const cardVariant = computed(() => (props.nestedInDialog ? 'flat' : 'elevated'))
const cardClass = computed(() => (props.nestedInDialog ? 'border cv-glass-card' : 'cv-glass-card'))
const decisionLimit = computed(() => (props.twoColumn ? 3 : 6))
const visibleDecisions = computed(() =>
  showAllDecisions.value || decisionItems.value.length <= decisionLimit.value
    ? decisionItems.value
    : decisionItems.value.slice(0, decisionLimit.value),
)
const hiddenDecisions = computed(() => Math.max(0, decisionItems.value.length - visibleDecisions.value.length))
const hasReleaseConfirm = computed(() =>
  decisionItems.value.some(i => i.category === 'release_confirm' || i.category === 'release_unconfirmed'),
)
const visibleWaiting = computed(() =>
  showAllWaiting.value || waitingItems.value.length <= WAITING_INIT
    ? waitingItems.value
    : waitingItems.value.slice(0, WAITING_INIT),
)
const hiddenWaiting = computed(() => Math.max(0, waitingItems.value.length - visibleWaiting.value.length))
const hasAnyPending = computed(() => decisionItems.value.length > 0 || waitingItems.value.length > 0)

const systemNotices = computed(() => {
  const rows: Array<{
    id: string
    tone: 'warning' | 'error'
    icon: string
    title: string
    message: string
    canRetry?: boolean
  }> = []
  if (snapshot.value.hostCompatWarning) {
    rows.push({
      id: 'host-compat',
      tone: 'warning',
      icon: 'mdi-update',
      title: 'MoviePilot 版本需要升级',
      message: ensureSentencePeriod(snapshot.value.hostCompatWarning),
    })
  }
  for (const n of snapshot.value.serverNotices) {
    rows.push({
      id: n.id,
      tone: n.tone === 'error' ? 'error' : 'warning',
      icon: n.tone === 'error' ? 'mdi-server-network-off' : 'mdi-alert-outline',
      title: n.title,
      message: ensureSentencePeriod(n.message),
      canRetry: n.canRetry,
    })
  }
  return rows
})

const showInlineArrivals = computed(
  () => !props.hideNewArrivals && snapshot.value.connection.connected && snapshot.value.newArrivals.length > 0,
)
const filteredActivities = computed(() => snapshot.value.activities.filter(i => i.kind !== 'library_new'))
const visibleActivities = computed(() => filteredActivities.value.slice(0, activityLimit.value))
const hiddenActivities = computed(() => Math.max(0, filteredActivities.value.length - visibleActivities.value.length))
const isActivitiesExpanded = computed(() => activityLimit.value > ACTIVITY_INIT)

const groupedActivities = computed(() => {
  const groups: Array<{ day: string; items: ActivityViewItem[] }> = []
  const byDay = new Map<string, ActivityViewItem[]>()
  for (const item of visibleActivities.value) {
    let list = byDay.get(item.dayGroup)
    if (!list) {
      list = []
      byDay.set(item.dayGroup, list)
      groups.push({ day: item.dayGroup, items: list })
    }
    list.push(item)
  }
  return groups
})

const firstActivityDay = computed(() => groupedActivities.value[0]?.day ?? '')
const posterSize = computed<'md' | 'lg'>(() => (props.twoColumn && !isNarrow.value ? 'lg' : 'md'))
const formatTitle = (item: ActivityViewItem) =>
  item.year ? clampTitleBeforeYear(item.title, isNarrow.value ? 34 : 76) : item.title
const hasDetail = (item: ActivityViewItem) => item.removed.length > 0 || item.kept.length > 0
const isExpanded = (id: string) => expandedIds.value.includes(id)
const isPathDetail = (kind: ActivityDetailEntry['kind']) => kind === 'file' || kind === 'cloud' || kind === 'dir'

function detailBlocks(item: ActivityViewItem) {
  const out: Array<{ heading: string; entries: ActivityDetailEntry[]; kept: boolean }> = []
  if (item.removed.length) out.push({ heading: item.detailHeading || '已清理', entries: item.removed, kept: false })
  if (item.kept.length)
    out.push({ heading: item.removed.length === 0 ? '未清理原因' : '已保留与原因', entries: item.kept, kept: true })
  return out
}

function toggleActivity(item: ActivityViewItem) {
  if (!hasDetail(item)) return
  expandedIds.value = isExpanded(item.id)
    ? expandedIds.value.filter(e => e !== item.id)
    : [...expandedIds.value, item.id]
}

async function handlePendingAction(item: PendingViewItem, actionId: PendingActionId) {
  if (actionId === 'open_settings') return emit('openSettings')
  if (actionId === 'retry' || actionId === 'recheck') return retryPendingItem(item)
  if (actionId === 'keep_local') return decideReleaseSmall(item, 'keep_local')
  if (actionId === 'ignore') return ignorePendingItem(item)
  const confirmed = await bridge.confirm({
    type: 'warn',
    title: '确认释放本地文件',
    content: `确定后会删掉「${item.title}」本地 ${item.localSizeLabel || '本地'} 的文件与关联种子，网盘版本只有 ${item.cloudSizeLabel || '较小版本'}，删除后无法恢复。`,
    confirmText: '仍然释放',
    cancelText: '取消',
  })
  if (confirmed) await decideReleaseSmall(item, 'force_release')
}

async function triggerRefresh() {
  await refresh()
  emit('refreshed')
}

defineExpose({ refresh: triggerRefresh, refreshing, snapshot, activeDecisionCount, isLoading, isError, errorMessage })
</script>

<template>
  <div class="cv-status-panel cv-min-0">
    <VCard v-if="isLoading" :variant="cardVariant" :class="cardClass" aria-busy="true" aria-label="正在读取插件状态">
      <div class="cv-reading-liner pa-2">
        <VSkeletonLoader v-for="idx in 4" :key="idx" type="list-item-avatar-two-line" />
      </div>
    </VCard>

    <VCard v-else-if="isError && !props.hideErrorState" :variant="cardVariant" :class="cardClass" role="alert">
      <div class="cv-reading-liner pa-8 text-center">
        <VAvatar color="error" variant="tonal" size="52" rounded="lg" class="mb-4"
          ><VIcon icon="mdi-server-network-off" size="26"
        /></VAvatar>
        <div class="cv-section-title mb-1">暂时无法读取插件状态</div>
        <div class="cv-desc mb-5">
          {{ ensureSentencePeriod(errorMessage || '插件服务可能正在重启，或者网络连接暂时中断') }}
        </div>
        <VBtn color="primary" variant="flat" :loading="refreshing" @click="triggerRefresh">重新加载</VBtn>
      </div>
    </VCard>

    <div v-else-if="!isError" class="d-flex flex-column ga-5">
      <VCard
        v-if="systemNotices.length > 0"
        :variant="cardVariant"
        :class="cardClass"
        role="alert"
        aria-label="运行故障提示"
      >
        <div class="cv-reading-liner">
          <template v-for="(notice, idx) in systemNotices" :key="notice.id">
            <VDivider v-if="idx > 0" />
            <article class="cv-notice-row">
              <VAvatar :color="notice.tone" variant="tonal" size="34" rounded="lg" class="mt-1"
                ><VIcon :icon="notice.icon" size="18"
              /></VAvatar>
              <div class="cv-min-0">
                <div class="cv-item-title">{{ notice.title }}</div>
                <div class="cv-desc mt-1">{{ notice.message }}</div>
              </div>
              <VBtn
                v-if="notice.canRetry"
                color="primary"
                size="small"
                variant="tonal"
                class="cv-notice-action"
                :loading="refreshing"
                :disabled="refreshing"
                @click="triggerRefresh"
                >重新检查</VBtn
              >
            </article>
          </template>
        </div>
      </VCard>

      <OnboardingGuide
        v-if="!snapshot.connection.connected && !props.hideOnboarding"
        :plugin-key="snapshot.connection.pluginKey"
        variant="card"
        :show-settings-entry="props.showSettingsEntry"
        :card-variant="cardVariant"
        :card-class="cardClass"
        @open-settings="emit('openSettings')"
        @copy-failed="bridge.getToast()?.error?.('未能访问剪贴板，请显示后手动复制')"
      />
      <NewArrivalsStrip v-if="showInlineArrivals" :items="snapshot.newArrivals.slice(0, 8)" variant="inline" />

      <div
        v-if="hasAnyPending || snapshot.connection.connected || filteredActivities.length > 0"
        class="cv-main-grid cv-min-0"
        :class="{ 'cv-main-grid--split': props.twoColumn && hasAnyPending, 'cv-main-grid--two-col': props.twoColumn }"
      >
        <section
          v-if="hasAnyPending"
          id="cv-pending-anchor"
          class="d-flex flex-column ga-3 cv-min-0 cv-area-pending"
          aria-label="等你决定"
        >
          <div v-if="decisionItems.length > 0" class="d-flex flex-column ga-3">
            <div class="cv-section-head">
              <div class="d-flex align-center ga-2 cv-canvas-pill">
                <h2 class="cv-section-title">等你决定</h2>
                <VChip size="x-small" variant="tonal" color="warning" class="cv-num font-weight-bold">{{
                  activeDecisionCount
                }}</VChip>
              </div>
              <span v-if="hasReleaseConfirm" class="cv-meta cv-canvas-note">确认前不会自动删除文件</span>
            </div>

            <VCard :variant="cardVariant" :class="cardClass">
              <div class="cv-reading-liner">
                <template v-for="(item, idx) in visibleDecisions" :key="item.id">
                  <VDivider v-if="idx > 0" />
                  <PendingRow
                    :item="item"
                    :compact="props.twoColumn"
                    :busy="busyIds.includes(item.id)"
                    @action="handlePendingAction"
                  />
                </template>
                <template v-if="hiddenDecisions > 0 || showAllDecisions">
                  <VDivider />
                  <div class="pa-2 text-center">
                    <VBtn
                      color="default"
                      variant="text"
                      size="small"
                      block
                      @click="showAllDecisions = !showAllDecisions"
                    >
                      {{ showAllDecisions ? '收起部分待办' : `展开其余 ${hiddenDecisions} 项` }}
                      <VIcon :icon="showAllDecisions ? 'mdi-chevron-up' : 'mdi-chevron-down'" size="16" end />
                    </VBtn>
                  </div>
                </template>
              </div>
            </VCard>
          </div>

          <div v-if="waitingItems.length > 0" class="d-flex flex-column ga-3">
            <div v-if="decisionItems.length === 0" class="cv-section-head">
              <div class="d-flex align-center ga-2 cv-canvas-pill">
                <h2 class="cv-section-title">待继续</h2>
                <VChip size="x-small" variant="tonal" color="default" class="cv-num font-weight-bold">{{
                  activeWaitingCount
                }}</VChip>
              </div>
            </div>
            <VCard :variant="cardVariant" :class="cardClass">
              <div class="cv-reading-liner">
                <button
                  type="button"
                  class="cv-row-btn"
                  :aria-expanded="waitingExpanded"
                  @click="waitingExpanded = !waitingExpanded"
                >
                  <div class="d-flex align-center ga-2">
                    <VIcon icon="mdi-clock-outline" size="18" class="text-medium-emphasis" />
                    <span class="cv-desc cv-num">{{
                      waitingExpanded
                        ? `等条件恢复，会自动继续（${activeWaitingCount} 项）`
                        : `${activeWaitingCount} 项在等，会自动继续`
                    }}</span>
                  </div>
                  <VIcon
                    icon="mdi-chevron-down"
                    size="18"
                    class="cv-chevron text-medium-emphasis"
                    :class="{ 'cv-chevron--open': waitingExpanded }"
                  />
                </button>
                <VExpandTransition>
                  <div v-show="waitingExpanded">
                    <template v-for="item in visibleWaiting" :key="item.id">
                      <VDivider />
                      <PendingRow
                        :item="item"
                        :compact="props.twoColumn"
                        :busy="busyIds.includes(item.id)"
                        @action="handlePendingAction"
                      />
                    </template>
                    <template v-if="hiddenWaiting > 0 || showAllWaiting">
                      <VDivider />
                      <div class="pa-2 text-center">
                        <VBtn
                          color="default"
                          variant="text"
                          size="small"
                          block
                          @click="showAllWaiting = !showAllWaiting"
                        >
                          {{ showAllWaiting ? '收起到前 10 项' : `展开其余 ${hiddenWaiting} 项` }}
                          <VIcon :icon="showAllWaiting ? 'mdi-chevron-up' : 'mdi-chevron-down'" size="16" end />
                        </VBtn>
                      </div>
                    </template>
                  </div>
                </VExpandTransition>
              </div>
            </VCard>
          </div>
        </section>

        <!-- 「今天」日期胶囊与「替你做的」同行，保障左右首张卡片上沿严格齐平 -->
        <section
          v-if="snapshot.connection.connected || filteredActivities.length > 0"
          class="d-flex flex-column ga-3 cv-min-0 cv-area-activities"
          aria-label="替你做的"
        >
          <div class="cv-section-head">
            <div class="d-flex align-center ga-2">
              <h2 class="cv-section-title cv-canvas-pill">替你做的</h2>
              <span v-if="firstActivityDay" class="cv-day-pill cv-canvas-pill cv-num">{{ firstActivityDay }}</span>
            </div>
          </div>

          <VCard v-if="groupedActivities.length === 0" :variant="cardVariant" :class="cardClass">
            <div class="cv-reading-liner pa-8 text-center text-medium-emphasis">
              <VIcon icon="mdi-history" size="24" class="mb-2" />
              <div class="cv-desc">
                {{
                  props.hideNewArrivals
                    ? '最近还没有联动清理、释放本地或补订阅记录。'
                    : '最近还没有入库、清理或释放记录。'
                }}
              </div>
            </div>
          </VCard>

          <div v-else class="d-flex flex-column ga-5">
            <div
              v-for="(group, gIdx) in groupedActivities"
              :key="group.day"
              class="d-flex flex-column ga-2 cv-day-group"
            >
              <div v-if="gIdx > 0" class="px-1 cv-day-label-wrap">
                <span class="cv-day-pill cv-canvas-pill cv-num">{{ group.day }}</span>
              </div>
              <VCard :variant="cardVariant" :class="cardClass">
                <div class="cv-reading-liner">
                  <template v-for="(item, idx) in group.items" :key="item.id">
                    <VDivider v-if="idx > 0" />
                    <div>
                      <component
                        :is="hasDetail(item) ? 'button' : 'div'"
                        :type="hasDetail(item) ? 'button' : undefined"
                        class="cv-row-btn cv-activity-grid"
                        :class="{ 'cv-row-btn--static': !hasDetail(item) }"
                        :aria-expanded="hasDetail(item) ? isExpanded(item.id) : undefined"
                        @click="toggleActivity(item)"
                      >
                        <MediaPoster
                          :kind="item.visualKind"
                          :src="item.posterUrl"
                          :fallback-src="item.posterFallbackUrl"
                          :alt="item.title"
                          :media-type="item.mediaType"
                          :batch-count="item.batchCount"
                          :size="posterSize"
                        />
                        <div class="cv-min-0">
                          <div class="cv-break-word">
                            <span class="cv-item-title">{{ formatTitle(item) }}</span>
                            <template v-if="item.year"
                              >{{ ' ' }}<span class="cv-meta cv-num cv-no-shrink">{{ item.year }}</span></template
                            >
                          </div>
                          <div class="cv-desc mt-1">{{ item.summary }}</div>
                        </div>
                        <div class="d-flex align-center ga-2 flex-shrink-0">
                          <div class="d-flex flex-column align-end cv-no-shrink">
                            <span v-if="item.freedLabel" class="cv-activity-freed cv-num">{{ item.freedLabel }}</span>
                            <span class="cv-meta cv-num">{{ item.timeLabel }}</span>
                          </div>
                          <span class="cv-chevron-slot" aria-hidden="true">
                            <VIcon
                              v-if="hasDetail(item)"
                              icon="mdi-chevron-down"
                              size="18"
                              class="cv-chevron text-medium-emphasis"
                              :class="{ 'cv-chevron--open': isExpanded(item.id) }"
                            />
                          </span>
                        </div>
                      </component>

                      <VExpandTransition v-if="hasDetail(item)">
                        <div v-show="isExpanded(item.id)" class="cv-activity-detail">
                          <VDivider />
                          <div
                            class="cv-activity-detail__inner"
                            :class="{ 'cv-activity-detail__inner--lg': posterSize === 'lg' }"
                          >
                            <div
                              v-for="block in detailBlocks(item)"
                              :key="block.heading"
                              class="d-flex flex-column ga-2"
                            >
                              <div class="cv-group-title">{{ block.heading }}</div>
                              <ul class="d-flex flex-column ga-2 cv-list-reset">
                                <li v-for="(entry, eIdx) in block.entries" :key="eIdx" class="d-flex align-start ga-2">
                                  <VIcon
                                    :icon="block.kept ? 'mdi-shield-check-outline' : DETAIL_ICONS[entry.kind]"
                                    :color="block.kept ? 'success' : undefined"
                                    size="15"
                                    class="mt-1 flex-shrink-0"
                                    :class="{ 'text-medium-emphasis': !block.kept }"
                                  />
                                  <div class="flex-grow-1 cv-min-0 cv-break-word">
                                    <div
                                      :class="!block.kept && isPathDetail(entry.kind) ? 'cv-mono cv-meta' : 'cv-desc'"
                                    >
                                      <template
                                        v-if="block.kept || isPathDetail(entry.kind) || entry.kind === 'torrent'"
                                      >
                                        <template v-for="(part, pIdx) in splitBreakablePath(entry.label)" :key="pIdx"
                                          >{{ part }}<wbr
                                        /></template>
                                      </template>
                                      <template v-else>{{ entry.label }}</template>
                                    </div>
                                    <div v-if="entry.reason" class="cv-meta mt-1">{{ entry.reason }}</div>
                                  </div>
                                  <span v-if="entry.meta" class="cv-meta cv-num cv-no-shrink">{{ entry.meta }}</span>
                                </li>
                              </ul>
                            </div>
                          </div>
                        </div>
                      </VExpandTransition>
                    </div>
                  </template>
                </div>
              </VCard>
            </div>

            <div
              v-if="hiddenActivities > 0 || isActivitiesExpanded"
              class="d-flex flex-wrap align-center justify-center ga-2 pt-1"
            >
              <VBtn
                v-if="hiddenActivities > 0"
                color="default"
                variant="tonal"
                size="small"
                @click="
                  activityLimit =
                    hiddenActivities <= ACTIVITY_STEP ? filteredActivities.length : activityLimit + ACTIVITY_STEP
                "
              >
                展开更多动态（还有 {{ hiddenActivities }} 条）<VIcon icon="mdi-chevron-down" size="16" end />
              </VBtn>
              <VBtn
                v-if="isActivitiesExpanded"
                color="default"
                variant="text"
                size="small"
                @click="activityLimit = ACTIVITY_INIT"
              >
                收起到最近 {{ ACTIVITY_INIT }} 条<VIcon icon="mdi-chevron-up" size="16" end />
              </VBtn>
            </div>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cv-status-panel {
  container-type: inline-size;
}
.cv-day-pill {
  display: inline-flex;
  align-items: center;
  padding: 0.125rem 0.625rem;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
  border-radius: 9999px;
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.05));
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.88));
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 600;
  line-height: 1.45;
}
.cv-main-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 1.5rem;
}

@container (width >= 960px) {
  .cv-main-grid--split {
    grid-template-areas: 'activities pending';
    grid-template-columns: minmax(0, 1fr) minmax(21rem, 26.5rem);
    align-items: start;
  }
  .cv-main-grid--split .cv-area-activities {
    grid-area: activities;
  }
  .cv-main-grid--split .cv-area-pending {
    grid-area: pending;
  }
  .cv-main-grid--two-col:not(.cv-main-grid--split) .cv-area-activities {
    max-inline-size: 62rem;
  }
}

.cv-section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem 0.75rem;
  min-block-size: 2.125rem;
  padding-inline: 0.25rem;
}
.cv-notice-row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 0.875rem;
  align-items: start;
  padding: 0.9375rem 1.125rem;
}
.cv-row-btn {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.875rem;
  inline-size: 100%;
  padding: 0.875rem 1.125rem;
  border: 0;
  background: transparent;
  color: inherit;
  text-align: start;
  cursor: pointer;
}
.cv-activity-grid {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
}
.cv-row-btn--static {
  cursor: default;
}
.cv-row-btn:not(.cv-row-btn--static):hover {
  background: var(--mp-list-row-hover, rgba(var(--v-theme-on-surface), 0.04));
}
.cv-activity-freed {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.94));
  font-size: 1.0625rem;
  font-weight: 600;
  line-height: 1.2;
  letter-spacing: -0.015em;
}
.cv-chevron-slot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  inline-size: 1.125rem;
  block-size: 1.125rem;
}
.cv-chevron {
  transition: transform 180ms cubic-bezier(0.2, 0.8, 0.2, 1);
}
.cv-chevron--open {
  transform: rotate(180deg);
}
.cv-activity-detail {
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.03));
}
.cv-activity-detail__inner {
  display: flex;
  flex-direction: column;
  gap: 0.875rem;
  padding: 0.875rem 1.125rem 1rem 4.75rem;
}
.cv-activity-detail__inner--lg {
  padding-inline-start: 5.25rem;
}

@container (width <= 600px) {
  .cv-notice-row {
    grid-template-columns: auto minmax(0, 1fr);
    gap: 0.625rem 0.75rem;
    padding: 0.875rem 0.9375rem;
  }
  .cv-notice-action {
    grid-column: 2;
    justify-self: start;
  }
  .cv-activity-grid {
    gap: 0.75rem;
    padding: 0.8125rem 0.9375rem;
  }
  .cv-activity-freed {
    font-size: 0.9375rem;
  }
  .cv-activity-detail__inner,
  .cv-activity-detail__inner--lg {
    padding: 0.8125rem 0.9375rem 0.9375rem;
  }
}
@media (prefers-reduced-motion: reduce) {
  .cv-chevron {
    transition: none;
  }
}
</style>

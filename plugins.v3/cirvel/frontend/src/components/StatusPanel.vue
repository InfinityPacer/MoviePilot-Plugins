<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useDisplay } from 'vuetify'

import MediaPoster from '@/components/MediaPoster.vue'
import NewArrivalsStrip from '@/components/NewArrivalsStrip.vue'
import OnboardingGuide from '@/components/OnboardingGuide.vue'
import OverviewCard from '@/components/OverviewCard.vue'
import PendingRow from '@/components/PendingRow.vue'
import {
  countActivityCategories,
  filterActivitiesByCategory,
  foldActivitiesByDay,
  sliceFeedGroups,
  type ActivityBatchFeedEntry,
  type ActivityFeedEntry,
  type ActivityFilterId,
} from '@/data/activityFeed'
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
  note: 'mdi-information-outline',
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
} = useCirvelStatus(bridge.getApi, bridge.getPluginId, bridge.getToast)

const showAllDecisions = ref(false)
const waitingExpanded = ref(false)
const showAllWaiting = ref(false)
const activeFilter = ref<ActivityFilterId>('all')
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
const hasUnconfirmedRelease = computed(() => decisionItems.value.some(i => i.category === 'release_unconfirmed'))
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
const baseActivities = computed(() =>
  props.hideNewArrivals ? snapshot.value.activities.filter(i => i.kind !== 'library_new') : snapshot.value.activities,
)
const categoryCounts = computed(() => countActivityCategories(baseActivities.value))
const filterOptions = computed<Array<{ id: ActivityFilterId; label: string; count: number }>>(() => {
  const opts: Array<{ id: ActivityFilterId; label: string; count: number }> = [
    { id: 'all', label: '全部', count: categoryCounts.value.all },
    { id: 'cleanup', label: '清理与释放', count: categoryCounts.value.cleanup },
    { id: 'subscribe', label: '订阅进度', count: categoryCounts.value.subscribe },
  ]
  if (!props.hideNewArrivals && categoryCounts.value.arrivals > 0) {
    opts.push({ id: 'arrivals', label: '最近入库', count: categoryCounts.value.arrivals })
  }
  return opts
})

watch(filterOptions, opts => {
  if (!opts.some(o => o.id === activeFilter.value)) activeFilter.value = 'all'
})

const filteredActivities = computed(() => filterActivitiesByCategory(baseActivities.value, activeFilter.value))
const foldedAllGroups = computed(() => foldActivitiesByDay(filteredActivities.value))
const slicedFeed = computed(() => sliceFeedGroups(foldedAllGroups.value, activityLimit.value))
const groupedFeed = computed(() => slicedFeed.value.groups)
const hiddenActivities = computed(() => slicedFeed.value.hiddenEntries)
const totalFoldedEntries = computed(() => slicedFeed.value.totalEntries)
const isActivitiesExpanded = computed(() => activityLimit.value > ACTIVITY_INIT)

const emptyActivityMessage = computed(() => {
  if (activeFilter.value === 'cleanup') return '最近还没有清理或释放记录。'
  if (activeFilter.value === 'subscribe') return '最近还没有同步订阅进度记录。'
  if (activeFilter.value === 'arrivals') return '最近还没有新入库记录。'
  return props.hideNewArrivals ? '最近还没有联动清理、释放本地或同步订阅进度记录。' : '最近还没有入库、清理或释放记录。'
})

const showWorkspaceGrid = computed(
  () => hasAnyPending.value || snapshot.value.connection.connected || baseActivities.value.length > 0,
)
const posterSize = computed<'md' | 'lg'>(() => (props.twoColumn && !isNarrow.value ? 'lg' : 'md'))
const formatTitle = (item: ActivityViewItem) =>
  item.year ? clampTitleBeforeYear(item.title, isNarrow.value ? 34 : 72) : item.title
const hasSingleDetail = (item: ActivityViewItem) => item.removed.length > 0 || item.kept.length > 0
const isEntryExpandable = (entry: ActivityFeedEntry) => entry.isBatch || hasSingleDetail(entry.item)
const isExpanded = (id: string) => expandedIds.value.includes(id)
const isPathDetail = (kind: ActivityDetailEntry['kind']) => kind === 'file' || kind === 'cloud' || kind === 'dir'

function selectFilter(next: ActivityFilterId) {
  if (activeFilter.value === next) return
  activeFilter.value = next
  activityLimit.value = ACTIVITY_INIT
}

function detailBlocks(item: ActivityViewItem) {
  const out: Array<{ heading: string; entries: ActivityDetailEntry[]; kept: boolean }> = []
  if (item.removed.length) out.push({ heading: item.detailHeading || '已清理', entries: item.removed, kept: false })
  if (item.kept.length) {
    const heading =
      item.removed.length === 0 ? '未清理原因' : item.kept.some(e => e.kind === 'kept') ? '已保留与原因' : '其他说明'
    out.push({ heading, entries: item.kept, kept: true })
  }
  return out
}

function toggleEntry(entry: ActivityFeedEntry) {
  if (!isEntryExpandable(entry)) return
  expandedIds.value = isExpanded(entry.id)
    ? expandedIds.value.filter(e => e !== entry.id)
    : [...expandedIds.value, entry.id]
}

function dayEntryItemCount(entries: readonly ActivityFeedEntry[]): number {
  return entries.reduce((sum, entry) => sum + (entry.isBatch ? entry.items.length : 1), 0)
}

function batchShowsChildTimes(batch: ActivityBatchFeedEntry): boolean {
  return batch.items.some(child => child.timeLabel !== batch.timeLabel)
}

async function handlePendingAction(item: PendingViewItem, actionId: PendingActionId) {
  if (actionId === 'open_settings') return emit('openSettings')
  if (actionId === 'retry' || actionId === 'recheck') return retryPendingItem(item)
  if (actionId === 'ignore') return ignorePendingItem(item)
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
        v-if="showWorkspaceGrid"
        class="cv-main-grid cv-min-0"
        :class="{
          'cv-main-grid--two-col': props.twoColumn,
          'cv-main-grid--has-pending': hasAnyPending,
        }"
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
              <span v-if="hasUnconfirmedRelease" class="cv-meta cv-canvas-note">确认前不会自动删除文件</span>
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

        <section
          v-if="snapshot.connection.connected || baseActivities.length > 0"
          class="d-flex flex-column ga-3 cv-min-0 cv-area-activities"
          aria-label="替你做的"
        >
          <div class="cv-section-head">
            <h2 class="cv-section-title cv-canvas-pill">替你做的</h2>
            <div v-if="baseActivities.length > 0" class="cv-filter-bar" role="group" aria-label="筛选活动类型">
              <button
                v-for="opt in filterOptions"
                :key="opt.id"
                type="button"
                class="cv-filter-pill"
                :class="{ 'cv-filter-pill--active': activeFilter === opt.id }"
                :aria-pressed="activeFilter === opt.id"
                @click="selectFilter(opt.id)"
              >
                <span>{{ opt.label }}</span>
                <span v-if="opt.count > 0" class="cv-filter-pill__count cv-num">{{ opt.count }}</span>
              </button>
            </div>
          </div>

          <VCard v-if="groupedFeed.length === 0" :variant="cardVariant" :class="cardClass">
            <div class="cv-reading-liner pa-8 text-center text-medium-emphasis">
              <VIcon icon="mdi-history" size="24" class="mb-2" />
              <div class="cv-desc">{{ emptyActivityMessage }}</div>
            </div>
          </VCard>

          <div v-else class="d-flex flex-column ga-4">
            <div v-for="group in groupedFeed" :key="group.day" class="cv-day-group">
              <VCard :variant="cardVariant" :class="cardClass">
                <div class="cv-reading-liner">
                  <div class="cv-day-header">
                    <span class="cv-day-header__label cv-num">{{ group.day }}</span>
                    <span class="cv-meta cv-num">{{ dayEntryItemCount(group.entries) }} 条</span>
                  </div>
                  <VDivider />
                  <template v-for="(entry, idx) in group.entries" :key="entry.id">
                    <VDivider v-if="idx > 0" />
                    <div v-if="entry.isBatch">
                      <button
                        type="button"
                        class="cv-row-btn cv-activity-grid"
                        :aria-expanded="isExpanded(entry.id)"
                        @click="toggleEntry(entry)"
                      >
                        <MediaPoster
                          :kind="entry.visualKind"
                          :src="entry.posterUrl"
                          :fallback-src="entry.posterFallbackUrl"
                          :alt="entry.title"
                          media-type="tv"
                          :batch-count="entry.batchCount"
                          :size="posterSize"
                        />
                        <div class="cv-min-0">
                          <div class="cv-activity-head cv-break-word">
                            <span class="cv-item-title">{{ entry.title }}</span>
                            <span class="cv-outcome-meta">{{ entry.outcomeTag.label }}</span>
                          </div>
                          <div class="cv-desc mt-1">{{ entry.summary }}</div>
                        </div>
                        <div class="d-flex align-center ga-2 flex-shrink-0">
                          <div class="d-flex flex-column align-end cv-no-shrink">
                            <span class="cv-meta cv-num">{{ entry.timeLabel }}</span>
                          </div>
                          <span class="cv-chevron-slot" aria-hidden="true">
                            <VIcon
                              icon="mdi-chevron-down"
                              size="18"
                              class="cv-chevron text-medium-emphasis"
                              :class="{ 'cv-chevron--open': isExpanded(entry.id) }"
                            />
                          </span>
                        </div>
                      </button>

                      <VExpandTransition>
                        <div v-show="isExpanded(entry.id)" class="cv-activity-detail">
                          <VDivider />
                          <div
                            class="cv-activity-detail__inner"
                            :class="{ 'cv-activity-detail__inner--lg': posterSize === 'lg' }"
                          >
                            <div class="cv-group-title cv-num">本次同步的剧集（{{ entry.items.length }} 部）</div>
                            <ul class="d-flex flex-column ga-2 cv-list-reset">
                              <li v-for="child in entry.items" :key="child.id" class="d-flex align-start ga-2">
                                <VIcon
                                  icon="mdi-playlist-check"
                                  size="15"
                                  class="mt-1 flex-shrink-0 text-medium-emphasis"
                                />
                                <div class="flex-grow-1 cv-min-0 cv-break-word">
                                  <div class="cv-desc">
                                    <span class="cv-batch-child-title">{{ child.title }}</span>
                                    <template v-if="child.year"
                                      >{{ ' ' }}<span class="cv-meta cv-num">{{ child.year }}</span></template
                                    >
                                    <span class="cv-batch-child-sep" aria-hidden="true"> · </span>
                                    <span>{{ child.summary }}</span>
                                  </div>
                                </div>
                                <span
                                  v-if="batchShowsChildTimes(entry)"
                                  class="cv-meta cv-num cv-no-shrink cv-batch-child-time"
                                >
                                  {{ child.timeLabel }}
                                </span>
                              </li>
                            </ul>
                          </div>
                        </div>
                      </VExpandTransition>
                    </div>

                    <div v-else>
                      <component
                        :is="hasSingleDetail(entry.item) ? 'button' : 'div'"
                        :type="hasSingleDetail(entry.item) ? 'button' : undefined"
                        class="cv-row-btn cv-activity-grid"
                        :class="{ 'cv-row-btn--static': !hasSingleDetail(entry.item) }"
                        :aria-expanded="hasSingleDetail(entry.item) ? isExpanded(entry.id) : undefined"
                        @click="toggleEntry(entry)"
                      >
                        <MediaPoster
                          :kind="entry.item.visualKind"
                          :src="entry.item.posterUrl"
                          :fallback-src="entry.item.posterFallbackUrl"
                          :alt="entry.item.title"
                          :media-type="entry.item.mediaType"
                          :batch-count="entry.item.batchCount"
                          :size="posterSize"
                        />
                        <div class="cv-min-0">
                          <div class="cv-activity-head cv-break-word">
                            <span class="cv-item-title">{{ formatTitle(entry.item) }}</span>
                            <span v-if="entry.item.year" class="cv-meta cv-num cv-no-shrink">{{
                              entry.item.year
                            }}</span>
                            <span
                              class="cv-outcome-meta"
                              :class="{ 'cv-outcome-meta--warning': entry.item.outcomeTag.tone === 'warning' }"
                            >
                              {{ entry.item.outcomeTag.label }}
                            </span>
                          </div>
                          <div class="cv-desc mt-1">{{ entry.item.summary }}</div>
                        </div>
                        <div class="d-flex align-center ga-2 flex-shrink-0">
                          <div class="d-flex flex-column align-end cv-no-shrink">
                            <span v-if="entry.item.freedLabel" class="cv-activity-freed cv-num">{{
                              entry.item.freedLabel
                            }}</span>
                            <span class="cv-meta cv-num">{{ entry.item.timeLabel }}</span>
                          </div>
                          <span class="cv-chevron-slot" aria-hidden="true">
                            <VIcon
                              v-if="hasSingleDetail(entry.item)"
                              icon="mdi-chevron-down"
                              size="18"
                              class="cv-chevron text-medium-emphasis"
                              :class="{ 'cv-chevron--open': isExpanded(entry.id) }"
                            />
                          </span>
                        </div>
                      </component>

                      <VExpandTransition v-if="hasSingleDetail(entry.item)">
                        <div v-show="isExpanded(entry.id)" class="cv-activity-detail">
                          <VDivider />
                          <div
                            class="cv-activity-detail__inner"
                            :class="{ 'cv-activity-detail__inner--lg': posterSize === 'lg' }"
                          >
                            <div
                              v-for="block in detailBlocks(entry.item)"
                              :key="block.heading"
                              class="d-flex flex-column ga-2"
                            >
                              <div class="cv-group-title">{{ block.heading }}</div>
                              <ul class="d-flex flex-column ga-2 cv-list-reset">
                                <li v-for="(detail, eIdx) in block.entries" :key="eIdx" class="d-flex align-start ga-2">
                                  <VIcon
                                    :icon="DETAIL_ICONS[detail.kind]"
                                    size="15"
                                    class="mt-1 flex-shrink-0 text-medium-emphasis"
                                  />
                                  <div class="flex-grow-1 cv-min-0 cv-break-word">
                                    <div
                                      :class="!block.kept && isPathDetail(detail.kind) ? 'cv-mono cv-meta' : 'cv-desc'"
                                    >
                                      <template
                                        v-if="
                                          detail.kind === 'note' ||
                                          detail.kind === 'kept' ||
                                          isPathDetail(detail.kind) ||
                                          detail.kind === 'torrent'
                                        "
                                      >
                                        <template v-for="(part, pIdx) in splitBreakablePath(detail.label)" :key="pIdx"
                                          >{{ part }}<wbr
                                        /></template>
                                      </template>
                                      <template v-else>{{ detail.label }}</template>
                                    </div>
                                    <div v-if="detail.reason" class="cv-meta mt-1">{{ detail.reason }}</div>
                                  </div>
                                  <span v-if="detail.meta" class="cv-meta cv-num cv-no-shrink">{{ detail.meta }}</span>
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
                  activityLimit = hiddenActivities <= ACTIVITY_STEP ? totalFoldedEntries : activityLimit + ACTIVITY_STEP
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

        <div class="cv-area-overview cv-min-0">
          <OverviewCard
            :snapshot="snapshot"
            :card-variant="cardVariant"
            :card-class="cardClass"
            :show-settings-entry="props.showSettingsEntry"
            :refreshing="refreshing"
            @open-settings="emit('openSettings')"
            @refresh="triggerRefresh"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cv-status-panel {
  container-type: inline-size;
}
.cv-main-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 1.5rem;
}

@container (width >= 920px) {
  .cv-main-grid--two-col {
    grid-template-columns: minmax(0, 1fr) minmax(19.5rem, 24.5rem);
    grid-template-rows: auto;
    column-gap: 1.375rem;
    row-gap: 1.25rem;
    align-items: start;
  }
  .cv-main-grid--two-col .cv-area-activities {
    grid-column: 1;
    grid-row: 1;
  }
  .cv-main-grid--two-col .cv-area-overview {
    grid-column: 2;
    grid-row: 1;
  }
  .cv-main-grid--two-col.cv-main-grid--has-pending {
    grid-template-rows: auto 1fr;
  }
  .cv-main-grid--two-col.cv-main-grid--has-pending .cv-area-activities {
    grid-row: 1 / span 2;
  }
  .cv-main-grid--two-col.cv-main-grid--has-pending .cv-area-pending {
    grid-column: 2;
    grid-row: 1;
  }
  .cv-main-grid--two-col.cv-main-grid--has-pending .cv-area-overview {
    grid-column: 2;
    grid-row: 2;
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

.cv-filter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.375rem;
}
.cv-filter-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  appearance: none;
  margin: 0;
  padding: 0.22rem 0.65rem;
  border: 1px solid var(--mp-filter-pill-border, var(--mp-border, rgba(var(--v-theme-on-surface), 0.12)));
  border-radius: 9999px;
  background: var(--mp-filter-pill-bg, var(--mp-reading-surface, rgba(var(--v-theme-on-surface), 0.04)));
  box-shadow: var(--mp-filter-pill-shadow, none);
  color: var(--mp-filter-pill-fg, rgba(var(--v-theme-on-surface), 0.8));
  font-family: inherit;
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 500;
  line-height: 1.4;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background-color 140ms cubic-bezier(0.2, 0.8, 0.2, 1),
    border-color 140ms cubic-bezier(0.2, 0.8, 0.2, 1),
    color 140ms cubic-bezier(0.2, 0.8, 0.2, 1);
}
.cv-filter-pill:hover:not(.cv-filter-pill--active) {
  border-color: var(--mp-input, rgba(var(--v-theme-on-surface), 0.2));
  color: rgba(var(--v-theme-on-surface), 0.94);
}
.cv-filter-pill--active {
  border-color: var(--mp-primary-border, rgba(var(--v-theme-primary), 0.34));
  background: color-mix(
    in oklab,
    var(--mp-filter-pill-bg, rgb(var(--v-theme-surface))) 86%,
    rgb(var(--v-theme-primary)) 14%
  );
  color: var(--mp-primary-fg, rgb(var(--v-theme-primary)));
  font-weight: 600;
}
.cv-filter-pill:focus-visible {
  outline: 2px solid var(--mp-ring, rgb(var(--v-theme-primary)));
  outline-offset: 2px;
}
.cv-filter-pill__count {
  opacity: 0.76;
  font-size: var(--mp-text-micro, 0.6875rem);
}

.cv-day-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.5rem 1.125rem;
  background: var(--mp-list-group-bg, rgba(var(--v-theme-on-surface), 0.028));
}
.cv-day-header__label {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.86));
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 600;
  line-height: 1.4;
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
.cv-activity-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.18rem 0.4rem;
}
.cv-outcome-meta {
  color: var(--mp-faint, rgba(var(--v-theme-on-surface), 0.54));
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 500;
  line-height: 1.4;
  white-space: nowrap;
}
.cv-outcome-meta::before {
  margin-inline-end: 0.35rem;
  color: rgba(var(--v-theme-on-surface), 0.3);
  content: '·';
}
.cv-outcome-meta--warning {
  color: var(--mp-warning-fg, rgb(var(--v-theme-warning)));
}

.cv-activity-freed {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.94));
  font-size: var(--mp-text-title, 1rem);
  font-weight: 600;
  line-height: 1.25;
  letter-spacing: -0.015em;
}
.cv-chevron-slot {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  inline-size: 1.125rem;
  block-size: 1.125rem;
}
.cv-batch-child-time {
  padding-inline-end: 1.625rem;
}
.cv-chevron {
  flex: 0 0 auto;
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
.cv-batch-child-title {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.9));
  font-weight: 500;
}
.cv-batch-child-sep {
  color: rgba(var(--v-theme-on-surface), 0.35);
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
  .cv-day-header {
    padding: 0.45rem 0.9375rem;
  }
  .cv-activity-grid {
    gap: 0.75rem;
    padding: 0.8125rem 0.9375rem;
  }
  .cv-activity-freed {
    font-size: var(--mp-text-body, 0.875rem);
  }
  .cv-outcome-meta::before {
    display: none;
  }
  .cv-batch-child-time {
    padding-inline-end: 0;
  }
  .cv-activity-detail__inner,
  .cv-activity-detail__inner--lg {
    padding: 0.8125rem 0.9375rem 0.9375rem;
  }
}
@media (prefers-reduced-motion: reduce) {
  .cv-chevron,
  .cv-filter-pill {
    transition: none;
  }
}
</style>

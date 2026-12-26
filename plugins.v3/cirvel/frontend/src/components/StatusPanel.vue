<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useDisplay } from 'vuetify'

import MediaPoster from '@/components/MediaPoster.vue'
import { formatMaskedKey } from '@/data/configModel'
import { ensureSentencePeriod } from '@/data/formatters'
import { copyToClipboard, useHostBridge } from '@/data/hostBridge'
import { clampTitleBeforeYear, getPendingRenderSpec, splitBreakablePath } from '@/data/pendingMeta'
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
    /** 弹窗内嵌使用 outlined 卡片避免双层无边框融合；独立全页直接用宿主默认 VCard。 */
    nestedInDialog?: boolean
    showSettingsEntry?: boolean
    /** 独立全页开启桌面两栏（左宽「替你做的」、右窄「等你决定」；无待办时左栏限制阅读最大宽度）。 */
    twoColumn?: boolean
    /** 整页首屏舞台已展示新入库一排、未连接引导与异常态时，下方不再重复展示。 */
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

const emit = defineEmits<{
  openSettings: []
  refreshed: []
}>()

const ACTIVITY_INITIAL_LIMIT = 8
const ACTIVITY_PAGE_STEP = 24
const WAITING_INITIAL_LIMIT = 10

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
const activityLimit = ref(ACTIVITY_INITIAL_LIMIT)
const expandedActivityIds = ref<string[]>([])
const revealOnboardingKey = ref(false)
const keyCopied = ref(false)
let copyTimer: ReturnType<typeof setTimeout> | undefined

const cardVariant = computed(() => (props.nestedInDialog ? 'flat' : 'elevated'))
const cardClass = computed(() => (props.nestedInDialog ? 'border cv-glass-card' : 'cv-glass-card'))

const decisionCollapseLimit = computed(() => (props.twoColumn ? 3 : 6))
const visibleDecisionItems = computed(() => {
  if (showAllDecisions.value || decisionItems.value.length <= decisionCollapseLimit.value) {
    return decisionItems.value
  }
  return decisionItems.value.slice(0, decisionCollapseLimit.value)
})
const hiddenDecisionCount = computed(() => Math.max(0, decisionItems.value.length - visibleDecisionItems.value.length))
const hasReleaseConfirmDecision = computed(() => decisionItems.value.some(item => item.category === 'release_confirm'))

const visibleWaitingItems = computed(() => {
  if (showAllWaiting.value || waitingItems.value.length <= WAITING_INITIAL_LIMIT) {
    return waitingItems.value
  }
  return waitingItems.value.slice(0, WAITING_INITIAL_LIMIT)
})
const hiddenWaitingCount = computed(() => Math.max(0, waitingItems.value.length - visibleWaitingItems.value.length))
const hasAnyPending = computed(() => decisionItems.value.length > 0 || waitingItems.value.length > 0)

interface SystemNoticeRow {
  id: string
  tone: 'warning' | 'error'
  icon: string
  title: string
  message: string
  canRetry?: boolean
}

const systemNotices = computed<SystemNoticeRow[]>(() => {
  const rows: SystemNoticeRow[] = []
  if (snapshot.value.hostCompatWarning) {
    rows.push({
      id: 'host-compat-warning',
      tone: 'warning',
      icon: 'mdi-update',
      title: 'MoviePilot 版本需要升级',
      message: ensureSentencePeriod(snapshot.value.hostCompatWarning),
    })
  }
  for (const notice of snapshot.value.serverNotices) {
    rows.push({
      id: notice.id,
      tone: notice.tone === 'error' ? 'error' : 'warning',
      icon: notice.tone === 'error' ? 'mdi-server-network-off' : 'mdi-alert-outline',
      title: notice.title,
      message: ensureSentencePeriod(notice.message),
      canRetry: notice.canRetry,
    })
  }
  return rows
})

const showInlineArrivals = computed(
  () => !props.hideNewArrivals && snapshot.value.connection.connected && snapshot.value.newArrivals.length > 0,
)
const inlineArrivals = computed(() => snapshot.value.newArrivals.slice(0, 8))
const inlineTrackRef = ref<HTMLElement | null>(null)
const inlineCanScrollLeft = ref(false)
const inlineCanScrollRight = ref(false)
const inlineCardImgState = ref<Record<string, 'fallback' | 'broken'>>({})

function resolveInlineCardSrc(item: { id: string; cardBackdropUrl?: string; cardBackdropFallbackUrl?: string }) {
  const st = inlineCardImgState.value[item.id]
  if (st === 'broken') return undefined
  if (st === 'fallback') return item.cardBackdropFallbackUrl
  return item.cardBackdropUrl || item.cardBackdropFallbackUrl
}

function handleInlineCardImgError(item: { id: string; cardBackdropUrl?: string; cardBackdropFallbackUrl?: string }) {
  const st = inlineCardImgState.value[item.id]
  if (!st && item.cardBackdropFallbackUrl && item.cardBackdropFallbackUrl !== item.cardBackdropUrl) {
    inlineCardImgState.value = { ...inlineCardImgState.value, [item.id]: 'fallback' }
  } else {
    inlineCardImgState.value = { ...inlineCardImgState.value, [item.id]: 'broken' }
  }
}

function updateInlineScrollState() {
  const el = inlineTrackRef.value
  if (!el) {
    inlineCanScrollLeft.value = false
    inlineCanScrollRight.value = false
    return
  }
  inlineCanScrollLeft.value = el.scrollLeft > 4
  inlineCanScrollRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 4
}

function scrollInlineArrivals(direction: -1 | 1) {
  const el = inlineTrackRef.value
  if (!el) return
  const reduced = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  const delta = Math.max(220, Math.round(el.clientWidth * 0.7)) * direction
  el.scrollBy({ left: delta, behavior: reduced ? 'auto' : 'smooth' })
}

watch(
  inlineArrivals,
  () => {
    setTimeout(updateInlineScrollState, 50)
  },
  { flush: 'post' },
)

onMounted(() => {
  setTimeout(updateInlineScrollState, 80)
  if (typeof window !== 'undefined') {
    window.addEventListener('resize', updateInlineScrollState, { passive: true })
  }
})

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
  if (typeof window !== 'undefined') {
    window.removeEventListener('resize', updateInlineScrollState)
  }
})

const filteredActivities = computed<ActivityViewItem[]>(() =>
  snapshot.value.activities.filter(item => item.kind !== 'library_new'),
)

const visibleActivities = computed<ActivityViewItem[]>(() => filteredActivities.value.slice(0, activityLimit.value))
const hiddenActivityCount = computed(() =>
  Math.max(0, filteredActivities.value.length - visibleActivities.value.length),
)
const isActivitiesExpanded = computed(() => activityLimit.value > ACTIVITY_INITIAL_LIMIT)

interface ActivityDayGroup {
  day: string
  items: ActivityViewItem[]
}

const groupedActivities = computed<ActivityDayGroup[]>(() => {
  const groups: ActivityDayGroup[] = []
  const byDay = new Map<string, ActivityDayGroup>()
  for (const item of visibleActivities.value) {
    let group = byDay.get(item.dayGroup)
    if (!group) {
      group = { day: item.dayGroup, items: [] }
      byDay.set(item.dayGroup, group)
      groups.push(group)
    }
    group.items.push(item)
  }
  return groups
})

const activitiesHeading = computed(() => '替你做的')
const posterSize = computed<'md' | 'lg'>(() => (props.twoColumn && !isNarrow.value ? 'lg' : 'md'))

const displayOnboardingKey = computed(() => {
  const raw = snapshot.value.connection.pluginKey
  if (!raw) return '启用插件后自动生成密钥'
  return formatMaskedKey(raw, revealOnboardingKey.value)
})

function formatActivityTitle(item: ActivityViewItem): string {
  const limit = isNarrow.value ? 34 : 76
  return item.year ? clampTitleBeforeYear(item.title, limit) : item.title
}

function hasActivityDetail(item: ActivityViewItem): boolean {
  return item.removed.length > 0 || item.kept.length > 0
}

function isActivityExpanded(id: string): boolean {
  return expandedActivityIds.value.includes(id)
}

function toggleActivity(item: ActivityViewItem) {
  if (!hasActivityDetail(item)) return
  if (isActivityExpanded(item.id)) {
    expandedActivityIds.value = expandedActivityIds.value.filter(entry => entry !== item.id)
  } else {
    expandedActivityIds.value = [...expandedActivityIds.value, item.id]
  }
}

function showMoreActivities() {
  if (hiddenActivityCount.value <= ACTIVITY_PAGE_STEP) {
    activityLimit.value = filteredActivities.value.length
  } else {
    activityLimit.value += ACTIVITY_PAGE_STEP
  }
}

function collapseActivities() {
  activityLimit.value = ACTIVITY_INITIAL_LIMIT
}

async function handleCopyOnboardingKey() {
  if (!snapshot.value.connection.pluginKey) return
  const ok = await copyToClipboard(snapshot.value.connection.pluginKey)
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

async function handlePendingAction(item: PendingViewItem, actionId: PendingActionId) {
  switch (actionId) {
    case 'retry':
    case 'recheck':
      await retryPendingItem(item)
      break
    case 'keep_local':
      await decideReleaseSmall(item, 'keep_local')
      break
    case 'force_release': {
      const confirmed = await bridge.confirm({
        type: 'warn',
        title: '确认释放本地文件',
        content: `确定后会删掉「${item.title}」本地 ${item.localSizeLabel || '本地'} 的文件与关联种子，网盘版本只有 ${item.cloudSizeLabel || '较小版本'}，删除后无法恢复。`,
        confirmText: '仍然释放',
        cancelText: '取消',
      })
      if (confirmed) await decideReleaseSmall(item, 'force_release')
      break
    }
    case 'ignore':
      await ignorePendingItem(item)
      break
  }
}

function detailIcon(kind: ActivityDetailEntry['kind']): string {
  switch (kind) {
    case 'file':
      return 'mdi-file-remove'
    case 'cloud':
      return 'mdi-cloud-off-outline'
    case 'torrent':
      return 'mdi-download-outline'
    case 'history':
      return 'mdi-history'
    case 'dir':
      return 'mdi-folder-remove-outline'
    case 'subscribe':
      return 'mdi-playlist-check'
    case 'summary':
      return 'mdi-check-circle-outline'
    case 'kept':
      return 'mdi-shield-check-outline'
  }
}

function isPathLikeDetail(kind: ActivityDetailEntry['kind']): boolean {
  return kind === 'file' || kind === 'cloud' || kind === 'dir'
}

async function triggerRefresh() {
  await refresh()
  emit('refreshed')
}

defineExpose({
  refresh: triggerRefresh,
  refreshing,
  snapshot,
  activeDecisionCount,
  isLoading,
  isError,
  errorMessage,
})
</script>

<template>
  <div class="cv-status-panel">
    <!-- 加载中骨架 -->
    <div v-if="isLoading" class="cv-stack" aria-busy="true" aria-label="正在读取插件状态">
      <VCard :variant="cardVariant" :class="cardClass">
        <div class="cv-reading-liner pa-2">
          <VSkeletonLoader v-for="idx in 4" :key="idx" type="list-item-avatar-two-line" />
        </div>
      </VCard>
    </div>

    <!-- 读取失败（整页已由首屏舞台呈现时不再重复铺大卡片） -->
    <VCard v-else-if="isError && !props.hideErrorState" :variant="cardVariant" :class="cardClass" role="alert">
      <div class="cv-reading-liner pa-8 text-center">
        <VAvatar color="error" variant="tonal" size="52" rounded="lg" class="mb-4">
          <VIcon icon="mdi-server-network-off" size="26" />
        </VAvatar>
        <div class="cv-section-title mb-1">暂时无法读取插件状态</div>
        <div class="cv-desc mb-5">
          {{ ensureSentencePeriod(errorMessage || '插件服务可能正在重启，或者网络连接暂时中断') }}
        </div>
        <VBtn color="primary" variant="flat" :loading="refreshing" @click="triggerRefresh">重新加载</VBtn>
      </div>
    </VCard>

    <!-- 正常 / 待办 / 首次安装 -->
    <div v-else-if="!isError" class="cv-stack">
      <!-- 宿主版本不兼容与 Plex 连接故障：复用页面已有的「需要处理」卡片样式，不再使用 VAlert -->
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
            <article class="cv-pending-row">
              <VAvatar :color="notice.tone" variant="tonal" size="34" rounded="lg" class="mt-1">
                <VIcon :icon="notice.icon" size="18" />
              </VAvatar>

              <div class="cv-pending-row__body">
                <div class="cv-item-title">{{ notice.title }}</div>
                <div class="cv-desc mt-1">{{ notice.message }}</div>
              </div>

              <div v-if="notice.canRetry" class="cv-pending-row__actions">
                <VBtn
                  color="primary"
                  size="small"
                  variant="tonal"
                  :loading="refreshing"
                  :disabled="refreshing"
                  @click="triggerRefresh"
                >
                  重新检查
                </VBtn>
              </div>
            </article>
          </template>
        </div>
      </VCard>

      <!-- 首次安装引导（弹窗态显示；整页已融合进首屏舞台底部三步卡片） -->
      <VCard
        v-if="!snapshot.connection.connected && !props.hideOnboarding"
        :variant="cardVariant"
        :class="cardClass"
        aria-label="连接 Cirvel 引导"
      >
        <div class="cv-reading-liner pa-5">
          <div class="cv-onboarding-head">
            <VAvatar color="primary" variant="tonal" size="36" rounded="lg">
              <VIcon icon="mdi-link-variant" size="19" />
            </VAvatar>
            <div>
              <div class="cv-section-title">还没收到 Cirvel 的消息</div>
              <div class="cv-desc mt-1">完成下面三步，Plex 里的入库与删片就会自动同步到这里。</div>
            </div>
          </div>

          <ol class="cv-steps">
            <li class="cv-step">
              <VAvatar color="primary" variant="tonal" size="26" class="cv-num text-caption font-weight-bold"
                >1</VAvatar
              >
              <div class="cv-step__content">
                <div class="cv-item-title">复制插件密钥</div>
                <div class="cv-desc mt-1">启用插件时已自动生成密钥，点一下即可复制。</div>
                <div class="cv-key-box mt-2">
                  <code class="cv-mono cv-key-box__value">{{ displayOnboardingKey }}</code>
                  <div class="cv-key-box__actions">
                    <VBtn
                      v-if="snapshot.connection.pluginKey"
                      color="default"
                      size="small"
                      variant="text"
                      @click="revealOnboardingKey = !revealOnboardingKey"
                    >
                      <VIcon :icon="revealOnboardingKey ? 'mdi-eye-off-outline' : 'mdi-eye-outline'" size="16" start />
                      {{ revealOnboardingKey ? '隐藏' : '显示' }}
                    </VBtn>
                    <VBtn
                      color="primary"
                      size="small"
                      variant="tonal"
                      :disabled="!snapshot.connection.pluginKey"
                      @click="handleCopyOnboardingKey"
                    >
                      <VIcon :icon="keyCopied ? 'mdi-check' : 'mdi-content-copy'" size="15" start />
                      {{ keyCopied ? '已复制' : '复制' }}
                    </VBtn>
                  </div>
                </div>
              </div>
            </li>

            <li class="cv-step">
              <VAvatar color="primary" variant="tonal" size="26" class="cv-num text-caption font-weight-bold"
                >2</VAvatar
              >
              <div class="cv-step__content">
                <div class="cv-item-title">在 Cirvel 填写地址与密钥</div>
                <div class="cv-desc mt-1">
                  打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥。
                </div>
              </div>
            </li>

            <li class="cv-step">
              <VAvatar color="primary" variant="tonal" size="26" class="cv-num text-caption font-weight-bold"
                >3</VAvatar
              >
              <div class="cv-step__content">
                <div class="cv-item-title">测试连接并按需开启功能</div>
                <div class="cv-desc mt-1">测试连通后这里会自动更新状态，再回插件设置打开需要的功能。</div>
              </div>
            </li>
          </ol>

          <VDivider class="my-4" />
          <div class="cv-onboarding-foot">
            <span class="cv-meta cv-pretty">
              联动清理、删除网盘文件、释放本地和通知默认关闭，没打开前不会删除任何文件。
            </span>
            <VBtn
              v-if="props.showSettingsEntry"
              color="primary"
              size="small"
              variant="tonal"
              @click="emit('openSettings')"
            >
              前往设置
            </VBtn>
          </div>
        </div>
      </VCard>

      <!-- 弹窗态最近入库横图条：与整页保持同一套 16:9 语言，补齐边缘渐隐与左右翻页按钮 -->
      <section v-if="showInlineArrivals" class="cv-section" aria-label="最近入库">
        <div class="cv-section-head">
          <h2 class="cv-section-title">最近入库</h2>
          <div v-if="inlineCanScrollLeft || inlineCanScrollRight" class="cv-inline-nav">
            <VBtn
              aria-label="向左浏览新片"
              color="default"
              icon
              size="x-small"
              variant="tonal"
              :disabled="!inlineCanScrollLeft"
              @click="scrollInlineArrivals(-1)"
            >
              <VIcon icon="mdi-chevron-left" size="18" />
            </VBtn>
            <VBtn
              aria-label="向右浏览新片"
              color="default"
              icon
              size="x-small"
              variant="tonal"
              :disabled="!inlineCanScrollRight"
              @click="scrollInlineArrivals(1)"
            >
              <VIcon icon="mdi-chevron-right" size="18" />
            </VBtn>
          </div>
        </div>

        <div
          class="cv-inline-arrivals-wrap"
          :class="{
            'cv-inline-arrivals-wrap--fade-left': inlineCanScrollLeft,
            'cv-inline-arrivals-wrap--fade-right': inlineCanScrollRight,
          }"
        >
          <div ref="inlineTrackRef" class="cv-inline-arrivals" @scroll.passive="updateInlineScrollState">
            <div v-for="item in inlineArrivals" :key="item.id" class="cv-inline-arrival-card">
              <div class="cv-inline-arrival-card__media">
                <img
                  v-if="resolveInlineCardSrc(item)"
                  :src="resolveInlineCardSrc(item)"
                  :alt="item.title"
                  class="cv-inline-arrival-card__img"
                  loading="lazy"
                  @error="handleInlineCardImgError(item)"
                />
                <div v-else class="cv-inline-arrival-card__empty" aria-hidden="true">
                  <VIcon
                    :icon="
                      item.itemCount && item.itemCount > 1
                        ? 'mdi-filmstrip-box-multiple'
                        : item.mediaType === 'tv'
                          ? 'mdi-television-classic'
                          : 'mdi-filmstrip'
                    "
                    size="22"
                  />
                </div>
                <span v-if="item.itemCount && item.itemCount > 1" class="cv-inline-arrival-card__badge cv-num">
                  {{ item.itemCount }} 部
                </span>
                <span v-else-if="item.mediaType === 'tv'" class="cv-inline-arrival-card__badge">剧集</span>
                <div class="cv-inline-arrival-card__scrim" aria-hidden="true" />
                <div class="cv-inline-arrival-card__overlay">
                  <div class="cv-inline-arrival-card__title" :title="item.title">
                    {{ item.title
                    }}<span v-if="item.year" class="cv-inline-arrival-card__year cv-num">{{ item.year }}</span>
                  </div>
                  <div class="cv-inline-arrival-card__spec">{{ item.specLabel }}</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- 主内容区：桌面整页左宽「替你做的」+ 右窄「等你决定」（无待办时左栏占满），手机与弹窗单栏且待办在前 -->
      <div
        v-if="hasAnyPending || snapshot.connection.connected || filteredActivities.length > 0"
        class="cv-main-grid"
        :class="{
          'cv-main-grid--split': props.twoColumn && hasAnyPending,
          'cv-main-grid--two-col': props.twoColumn,
        }"
      >
        <!-- 待办栏：DOM 居前保障手机端优先展示，桌面双栏时由 grid-area 置右 -->
        <section v-if="hasAnyPending" id="cv-pending-anchor" class="cv-section cv-area-pending" aria-label="等你决定">
          <!-- 第一组：等你决定 -->
          <div v-if="decisionItems.length > 0" class="cv-subsection">
            <div class="cv-section-head">
              <div class="cv-section-head__left cv-canvas-pill">
                <h2 class="cv-section-title">等你决定</h2>
                <VChip size="x-small" variant="tonal" color="warning" class="cv-num font-weight-bold">
                  {{ activeDecisionCount }}
                </VChip>
              </div>
              <span v-if="hasReleaseConfirmDecision" class="cv-meta cv-canvas-note">确认前不会自动删除文件</span>
            </div>

            <VCard :variant="cardVariant" :class="cardClass">
              <div class="cv-reading-liner">
                <template v-for="(item, idx) in visibleDecisionItems" :key="item.id">
                  <VDivider v-if="idx > 0" />

                  <article class="cv-pending-row" :class="{ 'cv-pending-row--compact': props.twoColumn }">
                    <VAvatar
                      :color="getPendingRenderSpec(item).tone"
                      variant="tonal"
                      size="34"
                      rounded="lg"
                      class="mt-1"
                    >
                      <VIcon :icon="getPendingRenderSpec(item).icon" size="18" />
                    </VAvatar>

                    <div class="cv-pending-row__body">
                      <div class="cv-pending-row__title">
                        <span class="cv-item-title">{{ item.title }}</span><template v-if="item.subtitle"
                          >{{ ' ' }}<span class="cv-meta cv-num">{{ item.subtitle }}</span></template
                        >
                      </div>
                      <div class="cv-desc mt-1">{{ item.reason }}</div>
                      <div class="cv-meta cv-num mt-1">
                        <span v-if="item.meta" :class="{ 'cv-mono': item.metaIsPath }">
                          <template v-for="(part, pIdx) in splitBreakablePath(item.meta)" :key="pIdx"
                            >{{ part }}<wbr
                          /></template>
                        </span>
                        <span v-if="item.meta && item.timeLabel" aria-hidden="true"> · </span>
                        <span>{{ item.timeLabel }}</span>
                      </div>
                    </div>

                    <div class="cv-pending-row__actions">
                      <VBtn
                        v-for="action in getPendingRenderSpec(item).actions"
                        :key="action.id"
                        :color="
                          action.variant === 'tonal'
                            ? 'primary'
                            : action.variant === 'danger-text'
                              ? 'error'
                              : 'default'
                        "
                        :variant="action.variant === 'tonal' ? 'tonal' : 'text'"
                        size="small"
                        :loading="busyIds.includes(item.id)"
                        :disabled="busyIds.includes(item.id)"
                        @click="handlePendingAction(item, action.id)"
                      >
                        {{ action.label }}
                      </VBtn>
                    </div>
                  </article>
                </template>

                <template v-if="hiddenDecisionCount > 0 || showAllDecisions">
                  <VDivider />
                  <div class="pa-2 text-center">
                    <VBtn
                      color="default"
                      variant="text"
                      size="small"
                      block
                      @click="showAllDecisions = !showAllDecisions"
                    >
                      {{ showAllDecisions ? '收起部分待办' : `展开其余 ${hiddenDecisionCount} 项` }}
                      <VIcon :icon="showAllDecisions ? 'mdi-chevron-up' : 'mdi-chevron-down'" size="16" end />
                    </VBtn>
                  </div>
                </template>
              </div>
            </VCard>
          </div>

          <!-- 第二组：等条件恢复，会自动继续（默认收成一行，展开超过 10 条分段折叠） -->
          <VCard v-if="waitingItems.length > 0" :variant="cardVariant" :class="cardClass">
            <div class="cv-reading-liner">
              <button
                type="button"
                class="cv-waiting-toggle"
                :aria-expanded="waitingExpanded"
                @click="waitingExpanded = !waitingExpanded"
              >
                <div class="cv-waiting-toggle__left">
                  <VIcon icon="mdi-clock-outline" size="18" class="text-medium-emphasis" />
                  <span class="cv-desc cv-num">
                    {{
                      waitingExpanded
                        ? `等条件恢复，会自动继续（${activeWaitingCount} 项）`
                        : `${activeWaitingCount} 项在等，会自动继续`
                    }}
                  </span>
                </div>
                <VIcon
                  icon="mdi-chevron-down"
                  size="18"
                  class="cv-chevron text-medium-emphasis"
                  :class="{ 'cv-chevron--open': waitingExpanded }"
                />
              </button>

              <div class="cv-expand-wrap" :class="{ 'cv-expand-wrap--open': waitingExpanded }">
                <div class="cv-expand-wrap__inner">
                  <template v-for="item in visibleWaitingItems" :key="item.id">
                    <VDivider />

                    <article class="cv-pending-row" :class="{ 'cv-pending-row--compact': props.twoColumn }">
                      <VAvatar
                        :color="getPendingRenderSpec(item).tone"
                        variant="tonal"
                        size="34"
                        rounded="lg"
                        class="mt-1"
                      >
                        <VIcon :icon="getPendingRenderSpec(item).icon" size="18" />
                      </VAvatar>

                      <div class="cv-pending-row__body">
                        <div class="cv-pending-row__title">
                          <span class="cv-item-title">{{ item.title }}</span><template v-if="item.subtitle"
                            >{{ ' ' }}<span class="cv-meta cv-num">{{ item.subtitle }}</span></template
                          >
                        </div>
                        <div class="cv-desc mt-1">{{ item.reason }}</div>
                        <div class="cv-meta cv-num mt-1">
                          <span v-if="item.meta" :class="{ 'cv-mono': item.metaIsPath }">
                            <template v-for="(part, pIdx) in splitBreakablePath(item.meta)" :key="pIdx"
                              >{{ part }}<wbr
                            /></template>
                          </span>
                          <span v-if="item.meta && item.timeLabel" aria-hidden="true"> · </span>
                          <span>{{ item.timeLabel }}</span>
                        </div>
                      </div>

                      <div class="cv-pending-row__actions">
                        <VBtn
                          v-for="action in getPendingRenderSpec(item).actions"
                          :key="action.id"
                          :color="action.variant === 'tonal' ? 'primary' : 'default'"
                          :variant="action.variant === 'tonal' ? 'tonal' : 'text'"
                          size="small"
                          :loading="busyIds.includes(item.id)"
                          :disabled="busyIds.includes(item.id)"
                          @click="handlePendingAction(item, action.id)"
                        >
                          {{ action.label }}
                        </VBtn>
                      </div>
                    </article>
                  </template>

                  <template v-if="hiddenWaitingCount > 0 || showAllWaiting">
                    <VDivider />
                    <div class="pa-2 text-center">
                      <VBtn color="default" variant="text" size="small" block @click="showAllWaiting = !showAllWaiting">
                        {{ showAllWaiting ? '收起到前 10 项' : `展开其余 ${hiddenWaitingCount} 项` }}
                        <VIcon :icon="showAllWaiting ? 'mdi-chevron-up' : 'mdi-chevron-down'" size="16" end />
                      </VBtn>
                    </div>
                  </template>
                </div>
              </div>
            </div>
          </VCard>
        </section>

        <!-- 动态栏：清理、删网盘、释放、补订阅与故障按天分组；整页中不再重复新片一排 -->
        <section
          v-if="snapshot.connection.connected || filteredActivities.length > 0"
          class="cv-section cv-area-activities"
          :aria-label="activitiesHeading"
        >
          <div class="cv-section-head">
            <h2 class="cv-section-title cv-canvas-pill">{{ activitiesHeading }}</h2>
            <span v-if="groupedActivities.length > 0" class="cv-meta cv-canvas-note cv-hide-xs">
              有明细的条目可点开查看
            </span>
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

          <div v-else class="cv-day-groups">
            <div v-for="group in groupedActivities" :key="group.day" class="cv-day-group">
              <div class="cv-day-label-wrap">
                <span class="cv-group-title cv-canvas-pill cv-num">{{ group.day }}</span>
              </div>
              <VCard :variant="cardVariant" :class="cardClass">
                <div class="cv-reading-liner">
                  <template v-for="(item, idx) in group.items" :key="item.id">
                    <VDivider v-if="idx > 0" />
                    <div>
                      <component
                        :is="hasActivityDetail(item) ? 'button' : 'div'"
                        :type="hasActivityDetail(item) ? 'button' : undefined"
                        class="cv-activity-trigger"
                        :class="{ 'cv-activity-trigger--static': !hasActivityDetail(item) }"
                        :aria-expanded="hasActivityDetail(item) ? isActivityExpanded(item.id) : undefined"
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

                        <div class="cv-activity-copy">
                          <div class="cv-activity-title-line">
                            <span class="cv-item-title">{{ formatActivityTitle(item) }}</span><template v-if="item.year"
                              >{{ ' ' }}<span class="cv-meta cv-num cv-activity-year">{{ item.year }}</span></template
                            >
                          </div>
                          <div class="cv-desc mt-1">{{ item.summary }}</div>
                        </div>

                        <!-- 右侧大数字展示腾出空间，固定箭头槽位确保整列时间戳严格纵向对齐 -->
                        <div class="cv-activity-trailing">
                          <div class="cv-activity-metrics">
                            <span v-if="item.freedLabel" class="cv-activity-freed cv-num">{{ item.freedLabel }}</span>
                            <span class="cv-meta cv-num">{{ item.timeLabel }}</span>
                          </div>
                          <span class="cv-activity-chevron-slot" aria-hidden="true">
                            <VIcon
                              v-if="hasActivityDetail(item)"
                              icon="mdi-chevron-down"
                              size="18"
                              class="cv-chevron text-medium-emphasis"
                              :class="{ 'cv-chevron--open': isActivityExpanded(item.id) }"
                            />
                          </span>
                        </div>
                      </component>

                      <div
                        v-if="hasActivityDetail(item)"
                        class="cv-expand-wrap"
                        :class="{ 'cv-expand-wrap--open': isActivityExpanded(item.id) }"
                      >
                        <div class="cv-expand-wrap__inner cv-activity-detail">
                          <VDivider />
                          <div
                            class="cv-activity-detail__inner"
                            :class="{ 'cv-activity-detail__inner--lg': posterSize === 'lg' }"
                          >
                            <div v-if="item.removed.length > 0" class="cv-detail-block">
                              <div class="cv-group-title">{{ item.detailHeading || '已清理' }}</div>
                              <ul class="cv-detail-list">
                                <li v-for="(entry, eIdx) in item.removed" :key="eIdx" class="cv-detail-row">
                                  <VIcon
                                    :icon="detailIcon(entry.kind)"
                                    size="15"
                                    class="cv-detail-row__icon text-medium-emphasis"
                                  />
                                  <span
                                    v-if="isPathLikeDetail(entry.kind) || entry.kind === 'torrent'"
                                    class="cv-detail-row__text"
                                    :class="isPathLikeDetail(entry.kind) ? 'cv-mono cv-meta' : 'cv-desc'"
                                  >
                                    <template v-for="(part, pIdx) in splitBreakablePath(entry.label)" :key="pIdx"
                                      >{{ part }}<wbr
                                    /></template>
                                  </span>
                                  <span v-else class="cv-detail-row__text cv-desc">{{ entry.label }}</span>
                                  <span v-if="entry.meta" class="cv-meta cv-num cv-no-shrink">
                                    {{ entry.meta }}
                                  </span>
                                </li>
                              </ul>
                            </div>

                            <div v-if="item.kept.length > 0" class="cv-detail-block">
                              <div class="cv-group-title">
                                {{ item.removed.length === 0 ? '未清理原因' : '已保留与原因' }}
                              </div>
                              <ul class="cv-detail-list">
                                <li v-for="(entry, kIdx) in item.kept" :key="kIdx" class="cv-detail-row">
                                  <VIcon
                                    icon="mdi-shield-check-outline"
                                    size="15"
                                    color="success"
                                    class="cv-detail-row__icon"
                                  />
                                  <div class="cv-detail-row__text">
                                    <div class="cv-desc">
                                      <template v-for="(part, pIdx) in splitBreakablePath(entry.label)" :key="pIdx"
                                        >{{ part }}<wbr
                                      /></template>
                                    </div>
                                    <div v-if="entry.reason" class="cv-meta mt-1">
                                      {{ entry.reason }}
                                    </div>
                                  </div>
                                </li>
                              </ul>
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  </template>
                </div>
              </VCard>
            </div>

            <!-- 首屏默认最近 8 条，超量分段展开避免 200 条动态直接撑爆滚动高度 -->
            <div v-if="hiddenActivityCount > 0 || isActivitiesExpanded" class="cv-activities-more">
              <VBtn
                v-if="hiddenActivityCount > 0"
                color="default"
                variant="tonal"
                size="small"
                @click="showMoreActivities"
              >
                展开更多动态（还有 {{ hiddenActivityCount }} 条）
                <VIcon icon="mdi-chevron-down" size="16" end />
              </VBtn>
              <VBtn v-if="isActivitiesExpanded" color="default" variant="text" size="small" @click="collapseActivities">
                收起到最近 {{ ACTIVITY_INITIAL_LIMIT }} 条
                <VIcon icon="mdi-chevron-up" size="16" end />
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
  min-inline-size: 0;
}

.cv-stack,
.cv-section,
.cv-subsection,
.cv-day-groups {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
}

.cv-section,
.cv-subsection {
  gap: 0.75rem;
}

.cv-day-group {
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
}

.cv-day-label-wrap {
  padding-inline: 0.25rem;
}

/* 主体双栏容器：手机与弹窗默认一栏（待办在前），桌面宽屏时左宽「替你做的」+ 右窄「等你决定」 */
.cv-main-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 1.5rem;
  min-inline-size: 0;
}

.cv-area-pending,
.cv-area-activities {
  min-inline-size: 0;
}

@container (width >= 960px) {
  .cv-main-grid--split {
    grid-template-areas: 'activities pending';
    grid-template-columns: minmax(0, 1fr) minmax(21rem, 26.5rem);
    align-items: start;
    gap: 1.5rem;
  }

  .cv-main-grid--split .cv-area-activities {
    grid-area: activities;
  }

  .cv-main-grid--split .cv-area-pending {
    grid-area: pending;
  }

  /* 没有待办时限制单栏阅读最大宽度，避免 1920 宽屏左右相距过远 */
  .cv-main-grid--two-col:not(.cv-main-grid--split) .cv-area-activities {
    max-inline-size: 62rem;
  }
}

.cv-no-shrink {
  flex: 0 0 auto;
  white-space: nowrap;
}

.cv-onboarding-head,
.cv-step {
  display: grid;
  grid-template-columns: 2.25rem minmax(0, 1fr);
  align-items: start;
  gap: 0.875rem;
}

.cv-onboarding-head {
  margin-block-end: 1.25rem;
}

.cv-steps {
  display: flex;
  flex-direction: column;
  gap: 1.125rem;
  margin: 0;
  padding: 0;
  list-style: none;
}

.cv-step {
  justify-items: center;
}

.cv-step__content {
  justify-self: stretch;
  min-inline-size: 0;
}

.cv-key-box {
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

.cv-key-box__value {
  flex: 1 1 11rem;
  min-inline-size: 0;
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
  font-size: 0.84rem;
  overflow-wrap: anywhere;
  user-select: all;
}

.cv-key-box__actions,
.cv-section-head__left,
.cv-pending-row__actions,
.cv-waiting-toggle__left {
  display: flex;
  align-items: center;
  gap: 0.375rem;
}

.cv-section-head__left,
.cv-waiting-toggle__left {
  gap: 0.5rem;
}

.cv-onboarding-foot,
.cv-section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem 0.75rem;
}

.cv-section-head {
  padding-inline: 0.25rem;
}

.cv-pending-row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 0.875rem;
  align-items: start;
  padding: 0.9375rem 1.125rem;
}

/* 桌面右侧窄栏内：按钮稳稳落在文案下方，长片名也不与按钮互相挤压 */
.cv-pending-row--compact {
  grid-template-columns: auto minmax(0, 1fr);
  gap: 0.5rem 0.75rem;
  padding: 0.9375rem 1rem;
}

.cv-pending-row--compact .cv-pending-row__actions {
  grid-column: 2;
  flex-wrap: wrap;
}

/* 当待办首个/唯一按钮是纯文字按钮（如单独的「忽略」）时抵消按钮左内边距，与上方片名、说明左缘对齐。 */
.cv-pending-row__actions :deep(.v-btn--variant-text:first-child) {
  min-inline-size: auto;
  padding-inline: 0.5rem;
  margin-inline-start: -0.5rem;
}

.cv-pending-row__body,
.cv-activity-copy {
  min-inline-size: 0;
}

.cv-pending-row__title {
  overflow-wrap: break-word;
}

.cv-waiting-toggle,
.cv-activity-trigger {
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

.cv-activity-trigger {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
}

.cv-activity-trigger--static {
  cursor: default;
}

.cv-waiting-toggle:hover,
.cv-activity-trigger:not(.cv-activity-trigger--static):hover {
  background: var(--mp-list-row-hover, rgba(var(--v-theme-on-surface), 0.04));
}

.cv-activity-title-line {
  min-inline-size: 0;
  overflow-wrap: break-word;
}

.cv-activity-year {
  white-space: nowrap;
}

.cv-activity-trailing {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex: 0 0 auto;
}

.cv-activity-metrics {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 0.15rem;
  white-space: nowrap;
}

.cv-activity-freed {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.94));
  font-size: 1.0625rem;
  font-weight: 600;
  line-height: 1.2;
  letter-spacing: -0.015em;
}

.cv-activity-chevron-slot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  inline-size: 1.125rem;
  block-size: 1.125rem;
  flex: 0 0 auto;
}

.cv-chevron {
  transition: transform 180ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.cv-chevron--open {
  transform: rotate(180deg);
}

/* 统一 200ms 平滑展开收起过渡，适用于动态明细与等待项 */
.cv-expand-wrap {
  display: grid;
  grid-template-rows: 0fr;
  opacity: 0;
  transition:
    grid-template-rows 200ms cubic-bezier(0.2, 0.8, 0.2, 1),
    opacity 180ms ease;
}

.cv-expand-wrap--open {
  grid-template-rows: 1fr;
  opacity: 1;
}

.cv-expand-wrap__inner {
  overflow: hidden;
  min-block-size: 0;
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

.cv-detail-block,
.cv-detail-list {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  margin: 0;
  padding: 0;
  list-style: none;
}

.cv-detail-row {
  display: flex;
  align-items: flex-start;
  gap: 0.5rem;
}

.cv-detail-row__icon {
  flex: 0 0 auto;
  margin-block-start: 0.2rem;
}

.cv-detail-row__text {
  flex: 1 1 auto;
  min-inline-size: 0;
  overflow-wrap: break-word;
}

.cv-activities-more {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  padding-block-start: 0.25rem;
}

/* 弹窗态最近入库 16:9 横图卡轨道，配左右翻页按钮与边缘渐隐防硬切文字 */
.cv-inline-nav {
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
}

.cv-inline-arrivals-wrap {
  position: relative;
}

.cv-inline-arrivals-wrap::before,
.cv-inline-arrivals-wrap::after {
  position: absolute;
  inset-block: 0;
  z-index: 2;
  inline-size: 2.5rem;
  pointer-events: none;
  opacity: 0;
  transition: opacity 160ms ease;
  content: '';
}

.cv-inline-arrivals-wrap::before {
  inset-inline-start: 0;
  background: linear-gradient(90deg, rgb(var(--v-theme-surface)), transparent);
}

.cv-inline-arrivals-wrap::after {
  inset-inline-end: 0;
  background: linear-gradient(270deg, rgb(var(--v-theme-surface)), transparent);
}

.cv-inline-arrivals-wrap--fade-left::before {
  opacity: 1;
}

.cv-inline-arrivals-wrap--fade-right::after {
  opacity: 1;
}

.cv-inline-arrivals {
  display: flex;
  gap: 0.75rem;
  overflow-x: auto;
  padding-block: 0.125rem 0.25rem;
  scroll-snap-type: x proximity;
  scrollbar-width: none;
}

.cv-inline-arrivals::-webkit-scrollbar {
  display: none;
}

.cv-inline-arrival-card {
  flex: 0 0 13.75rem;
  overflow: hidden;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  border-radius: 0.75rem;
  background: #171d22;
  scroll-snap-align: start;
}

.cv-inline-arrival-card__media {
  position: relative;
  aspect-ratio: 16 / 9;
  inline-size: 100%;
  overflow: hidden;
}

.cv-inline-arrival-card__img {
  display: block;
  inline-size: 100%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 22%;
}

.cv-inline-arrival-card__empty {
  display: grid;
  inline-size: 100%;
  block-size: 100%;
  place-items: center;
  padding-block-end: 1.75rem;
  color: rgba(127, 214, 200, 0.65);
}

.cv-inline-arrival-card__badge {
  position: absolute;
  inset-block-start: 0.4rem;
  inset-inline-end: 0.4rem;
  z-index: 2;
  padding: 0.1rem 0.4rem;
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.8);
  color: #ffffff;
  font-size: 0.65rem;
  font-weight: 600;
}

.cv-inline-arrival-card__scrim {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, transparent 20%, rgba(9, 13, 16, 0.52) 56%, rgba(9, 13, 16, 0.94) 100%);
}

.cv-inline-arrival-card__overlay {
  position: absolute;
  inset-inline: 0;
  inset-block-end: 0;
  z-index: 1;
  padding: 0.45rem 0.625rem 0.5rem;
}

.cv-inline-arrival-card__title {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: #ffffff;
  font-size: 0.8125rem;
  font-weight: 600;
  line-height: 1.3;
}

.cv-inline-arrival-card__year {
  margin-inline-start: 0.35em;
  color: rgba(235, 242, 242, 0.74);
  font-size: 0.7rem;
  font-weight: 400;
  white-space: nowrap;
}

@media (prefers-reduced-motion: reduce) {
  .cv-expand-wrap,
  .cv-chevron {
    transition: none;
  }
}

.cv-inline-arrival-card__spec {
  margin-block-start: 0.1rem;
  overflow: hidden;
  color: rgba(235, 242, 242, 0.84);
  font-size: 0.6875rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}

@container (width <= 600px) {
  .cv-hide-xs {
    display: none !important;
  }

  .cv-pending-row {
    grid-template-columns: auto minmax(0, 1fr);
    gap: 0.625rem 0.75rem;
    padding: 0.875rem 0.9375rem;
  }

  .cv-pending-row__actions {
    grid-column: 2;
    flex-wrap: wrap;
  }

  .cv-activity-trigger {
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

  .cv-key-box__actions {
    inline-size: 100%;
    justify-content: flex-end;
  }
}
</style>

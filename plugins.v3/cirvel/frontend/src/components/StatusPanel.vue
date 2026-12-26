<script setup lang="ts">
import { computed, ref } from 'vue'
import { useDisplay, useTheme } from 'vuetify'

import MediaPoster from '@/components/MediaPoster.vue'
import { formatMaskedKey } from '@/data/configModel'
import { formatLastMessageText } from '@/data/formatters'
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
    /** 整页首屏舞台已展示连接态与新入库一排时，下方不再重复展示。 */
    hideConnectionBar?: boolean
    hideNewArrivals?: boolean
  }>(),
  {
    api: () => ({}),
    hostSdk: null,
    pluginId: 'Cirvel',
    nestedInDialog: false,
    showSettingsEntry: true,
    hideConnectionBar: false,
    hideNewArrivals: false,
  },
)

const emit = defineEmits<{
  openSettings: []
  refreshed: []
}>()

const DECISION_COLLAPSE_LIMIT = 6

const theme = useTheme()
const display = useDisplay()
const isDark = computed(() => Boolean(theme.current.value.dark))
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
const expandedActivityIds = ref<string[]>([])
const revealOnboardingKey = ref(false)
const keyCopied = ref(false)
let copyTimer: ReturnType<typeof setTimeout> | undefined

const cardVariant = computed(() => (props.nestedInDialog ? 'flat' : 'elevated'))
const cardClass = computed(() => (props.nestedInDialog ? 'border' : ''))
const visibleDecisionItems = computed(() => {
  if (showAllDecisions.value || decisionItems.value.length <= DECISION_COLLAPSE_LIMIT) {
    return decisionItems.value
  }
  return decisionItems.value.slice(0, DECISION_COLLAPSE_LIMIT)
})
const hiddenDecisionCount = computed(() => Math.max(0, decisionItems.value.length - visibleDecisionItems.value.length))
const hasAnyPending = computed(() => decisionItems.value.length > 0 || waitingItems.value.length > 0)

interface ActivityDayGroup {
  day: string
  items: ActivityViewItem[]
}

const groupedActivities = computed<ActivityDayGroup[]>(() => {
  const groups: ActivityDayGroup[] = []
  const byDay = new Map<string, ActivityDayGroup>()
  const source = props.hideNewArrivals
    ? snapshot.value.activities.filter(item => item.kind !== 'library_new')
    : snapshot.value.activities
  for (const item of source) {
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

const connectionMessageHint = computed(() => formatLastMessageText(snapshot.value.connection.lastMessageRelative))

const displayOnboardingKey = computed(() => {
  const raw = snapshot.value.connection.pluginKey
  if (!raw) return '启用插件后自动生成密钥'
  return formatMaskedKey(raw, revealOnboardingKey.value)
})

function formatActivityTitle(item: ActivityViewItem): string {
  const limit = isNarrow.value ? 36 : 80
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

async function handleCopyOnboardingKey() {
  if (!snapshot.value.connection.pluginKey) return
  const ok = await copyToClipboard(snapshot.value.connection.pluginKey)
  if (!ok) {
    bridge.getToast()?.error?.('未能访问剪贴板，请展开后手动复制')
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
        content: `确定后会删掉「${item.title}」本地 ${item.localSizeLabel || '本地'} 的文件与关联种子，网盘版本只有 ${item.cloudSizeLabel || '较小版本'}，删除后无法恢复`,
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
})
</script>

<template>
  <div class="cv-status-panel">
    <!-- 加载中骨架 -->
    <div v-if="isLoading" class="cv-stack" aria-busy="true" aria-label="正在读取插件状态">
      <VCard :variant="cardVariant" :class="['pa-3', cardClass]">
        <VSkeletonLoader type="text" />
      </VCard>
      <VCard :variant="cardVariant" :class="['pa-2', cardClass]">
        <VSkeletonLoader v-for="idx in 4" :key="idx" type="list-item-avatar-two-line" />
      </VCard>
    </div>

    <!-- 读取失败 -->
    <VCard v-else-if="isError" :variant="cardVariant" :class="['pa-8 text-center', cardClass]" role="alert">
      <VAvatar color="error" variant="tonal" size="52" rounded="lg" class="mb-4">
        <VIcon icon="mdi-server-network-off" size="26" />
      </VAvatar>
      <div class="cv-section-title mb-1">暂时无法读取插件状态</div>
      <div class="cv-desc mb-5">
        {{ errorMessage || '插件服务可能正在重启，或者网络连接暂时中断' }}
      </div>
      <VBtn color="primary" variant="flat" :loading="refreshing" @click="triggerRefresh">重新加载</VBtn>
    </VCard>

    <!-- 正常 / 待办 / 首次安装 -->
    <div v-else class="cv-stack">
      <!-- 插件已停用提示 -->
      <VAlert v-if="!snapshot.enabled" type="info" variant="tonal" density="compact" class="text-body-2">
        <div class="cv-alert-inline">
          <span>Cirvel 插件当前已停用，需要时可在设置里重新启用</span>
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
      </VAlert>

      <!-- 宿主版本不兼容提醒 -->
      <VAlert v-if="snapshot.hostCompatWarning" type="warning" variant="tonal" density="compact" class="text-body-2">
        {{ snapshot.hostCompatWarning }}
      </VAlert>

      <!-- 1. 与 Cirvel 的连接（弹窗态保留；整页已由首屏舞台呈现） -->
      <VCard
        v-if="snapshot.connection.connected && !props.hideConnectionBar"
        :variant="cardVariant"
        :class="['cv-conn-strip', cardClass]"
        aria-label="与 Cirvel 的连接"
      >
        <div class="cv-conn-strip__main">
          <span class="cv-conn-dot" :class="{ 'cv-conn-dot--dark': isDark }" aria-hidden="true" />
          <span class="cv-item-title cv-no-shrink">已连接 Cirvel</span>
          <template v-if="connectionMessageHint">
            <span class="cv-meta cv-no-shrink">·</span>
            <span class="cv-desc cv-conn-strip__msg">{{ connectionMessageHint }}</span>
          </template>
        </div>
        <span
          v-if="snapshot.connection.serverName"
          class="cv-meta cv-conn-strip__server"
          :title="snapshot.connection.serverName"
        >
          {{ snapshot.connection.serverName }}
        </span>
      </VCard>

      <!-- 首次安装引导（未收到过消息） -->
      <VCard
        v-else-if="!snapshot.connection.connected"
        :variant="cardVariant"
        :class="['pa-5', cardClass]"
        aria-label="连接 Cirvel 引导"
      >
        <div class="cv-onboarding-head">
          <VAvatar color="primary" variant="tonal" size="36" rounded="lg">
            <VIcon icon="mdi-link-variant" size="19" />
          </VAvatar>
          <div>
            <div class="cv-section-title">还没收到 Cirvel 的消息</div>
            <div class="cv-desc mt-1">完成下面三步，Plex 里的入库与删片就会自动同步到这里</div>
          </div>
        </div>

        <ol class="cv-steps">
          <li class="cv-step">
            <VAvatar color="primary" variant="tonal" size="26" class="cv-num text-caption font-weight-bold">1</VAvatar>
            <div class="cv-step__content">
              <div class="cv-item-title">复制插件密钥</div>
              <div class="cv-desc mt-1">启用插件时已自动生成密钥，点一下即可复制</div>
              <div class="cv-key-box mt-2">
                <code class="cv-mono cv-key-box__value">{{ displayOnboardingKey }}</code>
                <div class="cv-key-box__actions">
                  <VBtn
                    v-if="snapshot.connection.pluginKey"
                    :aria-label="revealOnboardingKey ? '隐藏密钥' : '显示密钥'"
                    color="default"
                    icon
                    size="small"
                    variant="text"
                    @click="revealOnboardingKey = !revealOnboardingKey"
                  >
                    <VIcon :icon="revealOnboardingKey ? 'mdi-eye-off-outline' : 'mdi-eye-outline'" size="18" />
                  </VBtn>
                  <VBtn
                    color="primary"
                    size="small"
                    variant="flat"
                    :disabled="!snapshot.connection.pluginKey"
                    @click="handleCopyOnboardingKey"
                  >
                    <VIcon :icon="keyCopied ? 'mdi-check' : 'mdi-content-copy'" size="15" start />
                    {{ keyCopied ? '已复制' : '复制密钥' }}
                  </VBtn>
                </div>
              </div>
            </div>
          </li>

          <li class="cv-step">
            <VAvatar color="primary" variant="tonal" size="26" class="cv-num text-caption font-weight-bold">2</VAvatar>
            <div class="cv-step__content">
              <div class="cv-item-title">在 Cirvel 填写地址与密钥</div>
              <div class="cv-desc mt-1">
                打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥
              </div>
            </div>
          </li>

          <li class="cv-step">
            <VAvatar color="primary" variant="tonal" size="26" class="cv-num text-caption font-weight-bold">3</VAvatar>
            <div class="cv-step__content">
              <div class="cv-item-title">测试连接并按需开启功能</div>
              <div class="cv-desc mt-1">测试连通后这里会自动更新状态，再回插件设置打开需要的功能</div>
            </div>
          </li>
        </ol>

        <VDivider class="my-4" />
        <div class="cv-onboarding-foot">
          <span class="cv-meta cv-pretty">
            联动清理、删除网盘文件、释放本地和通知默认关闭，没打开前不会删除任何文件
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
      </VCard>

      <!-- 2. 待办（联动清理、整理后刷新、.plexmatch、释放本地合并展示） -->
      <section v-if="hasAnyPending" id="cv-pending-anchor" class="cv-section" aria-label="要处理的事">
        <!-- 第一组：要你决定 -->
        <div v-if="decisionItems.length > 0" class="cv-subsection">
          <div class="cv-section-head">
            <div class="cv-section-head__left">
              <h2 class="cv-section-title">要你决定</h2>
              <VChip size="x-small" variant="tonal" color="warning" class="cv-num font-weight-bold">
                {{ activeDecisionCount }}
              </VChip>
            </div>
            <span class="cv-meta cv-hide-xs">确认前不会自动删除文件</span>
          </div>

          <VCard :variant="cardVariant" :class="cardClass">
            <template v-for="(item, idx) in visibleDecisionItems" :key="item.id">
              <VDivider v-if="idx > 0" />

              <article class="cv-pending-row">
                <VAvatar :color="getPendingRenderSpec(item).tone" variant="tonal" size="34" rounded="lg" class="mt-1">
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
                      action.variant === 'tonal' ? 'primary' : action.variant === 'danger-text' ? 'error' : 'default'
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
                <VBtn color="default" variant="text" size="small" block @click="showAllDecisions = !showAllDecisions">
                  {{ showAllDecisions ? '收起部分待办' : `展开其余 ${hiddenDecisionCount} 项` }}
                  <VIcon :icon="showAllDecisions ? 'mdi-chevron-up' : 'mdi-chevron-down'" size="16" end />
                </VBtn>
              </div>
            </template>
          </VCard>
        </div>

        <!-- 第二组：等条件恢复，会自动继续（默认收成一行） -->
        <VCard v-if="waitingItems.length > 0" :variant="cardVariant" :class="cardClass">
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

          <VExpandTransition>
            <div v-show="waitingExpanded">
              <template v-for="item in waitingItems" :key="item.id">
                <VDivider />

                <article class="cv-pending-row">
                  <VAvatar :color="getPendingRenderSpec(item).tone" variant="tonal" size="34" rounded="lg" class="mt-1">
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
            </div>
          </VExpandTransition>
        </VCard>
      </section>

      <!-- 3. 最近动态（清理、删网盘、释放、入库、订阅补集按天排在一起） -->
      <section
        v-if="snapshot.connection.connected || groupedActivities.length > 0"
        class="cv-section"
        aria-label="最近动态"
      >
        <div class="cv-section-head">
          <h2 class="cv-section-title">最近动态</h2>
          <span v-if="groupedActivities.length > 0" class="cv-meta cv-hide-xs">有明细的条目可点开查看</span>
        </div>

        <VCard
          v-if="groupedActivities.length === 0"
          :variant="cardVariant"
          :class="['pa-8 text-center text-medium-emphasis', cardClass]"
        >
          <VIcon icon="mdi-history" size="24" class="mb-2" />
          <div class="cv-desc">最近还没有入库、清理或释放记录</div>
        </VCard>

        <div v-else class="cv-day-groups">
          <div v-for="group in groupedActivities" :key="group.day" class="cv-day-group">
            <div class="cv-group-title px-1 cv-num">{{ group.day }}</div>
            <VCard :variant="cardVariant" :class="cardClass">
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
                      :alt="item.title"
                      :media-type="item.mediaType"
                      :batch-count="item.batchCount"
                      size="md"
                    />

                    <div class="cv-activity-copy">
                      <div class="cv-activity-title-line">
                        <span class="cv-item-title">{{ formatActivityTitle(item) }}</span><template v-if="item.year"
                          >{{ ' ' }}<span class="cv-meta cv-num cv-activity-year">{{ item.year }}</span></template
                        ><VChip
                          v-if="item.freedLabel"
                          size="x-small"
                          variant="tonal"
                          color="primary"
                          class="cv-num cv-activity-chip"
                        >
                          {{ item.freedLabel }}
                        </VChip>
                      </div>
                      <div class="cv-desc mt-1">{{ item.summary }}</div>
                    </div>

                    <div class="cv-activity-trailing">
                      <span class="cv-meta cv-num">{{ item.timeLabel }}</span>
                      <VIcon
                        v-if="hasActivityDetail(item)"
                        icon="mdi-chevron-down"
                        size="18"
                        class="cv-chevron text-medium-emphasis"
                        :class="{ 'cv-chevron--open': isActivityExpanded(item.id) }"
                      />
                    </div>
                  </component>

                  <VExpandTransition v-if="hasActivityDetail(item)">
                    <div v-show="isActivityExpanded(item.id)" class="cv-activity-detail">
                      <VDivider />
                      <div class="cv-activity-detail__inner">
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
                                <div class="cv-item-title cv-detail-kept-title">
                                  <template v-for="(part, pIdx) in splitBreakablePath(entry.label)" :key="pIdx"
                                    >{{ part }}<wbr
                                  /></template>
                                </div>
                                <div v-if="entry.reason" class="cv-desc mt-1">
                                  {{ entry.reason }}
                                </div>
                              </div>
                            </li>
                          </ul>
                        </div>
                      </div>
                    </div>
                  </VExpandTransition>
                </div>
              </template>
            </VCard>
          </div>
        </div>
      </section>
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

.cv-alert-inline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem 0.75rem;
}

.cv-conn-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.875rem 1.125rem;
}

.cv-conn-strip__main {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-inline-size: 0;
  overflow: hidden;
  white-space: nowrap;
}

.cv-conn-strip__msg {
  min-inline-size: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cv-conn-strip__server {
  flex: 0 1 42%;
  min-inline-size: 0;
  overflow: hidden;
  text-align: end;
  text-overflow: ellipsis;
  white-space: nowrap;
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
  gap: 0.5rem;
  padding: 0.5rem 0.625rem 0.5rem 0.875rem;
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
.cv-waiting-toggle__left,
.cv-activity-trailing {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.cv-onboarding-foot,
.cv-section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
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
  gap: 0.75rem;
  inline-size: 100%;
  padding: 0.8125rem 1.125rem;
  border: 0;
  background: transparent;
  color: inherit;
  text-align: start;
  cursor: pointer;
}

.cv-activity-trigger {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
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

.cv-activity-chip {
  margin-inline-start: 0.4rem;
  vertical-align: text-bottom;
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

.cv-detail-kept-title {
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 500;
}

@container (width <= 600px) {
  .cv-hide-xs {
    display: none;
  }

  .cv-pending-row {
    grid-template-columns: auto minmax(0, 1fr);
    gap: 0.625rem 0.75rem;
  }

  .cv-pending-row__actions {
    grid-column: 2;
  }

  .cv-activity-detail__inner {
    padding: 0.8125rem 0.9375rem 0.9375rem;
  }
}
</style>

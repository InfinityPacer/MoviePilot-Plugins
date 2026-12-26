<script setup lang="ts">
import { computed, onBeforeUnmount, watch } from 'vue'
import { useTheme } from 'vuetify'

import MediaPoster from '@/components/MediaPoster.vue'
import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import { useHostBridge } from '@/data/hostBridge'
import { useCirvelStatus } from '@/data/useCirvelState'
import type { HostPluginApi, HostPluginSdk } from '@/types/cirvel'

import '@/styles/layout.css'

const props = withDefaults(
  defineProps<{
    config?: { attrs?: { refresh?: number } } & Record<string, unknown>
    allowRefresh?: boolean
    api?: HostPluginApi
    hostSdk?: HostPluginSdk | null
    pluginId?: string
    sourcePluginId?: string
    nativeSubscribe?: ((...args: unknown[]) => unknown) | null
  }>(),
  {
    config: () => ({}),
    allowRefresh: true,
    api: () => ({}),
    hostSdk: null,
    pluginId: 'Cirvel',
    sourcePluginId: '',
    nativeSubscribe: null,
  },
)

const theme = useTheme()
const isDark = computed(() => Boolean(theme.current.value.dark))
const bridge = useHostBridge(props)

const { snapshot, decisionItems, activeDecisionCount, isLoading, isError, refreshing, refresh, silentPoll } =
  useCirvelStatus(bridge.getApi, bridge.getPluginId, bridge.getToast)

const firstDecisionTitle = computed(() => decisionItems.value[0]?.title ?? '')

// 有待决定项时展示 2 条最近动态，没有时展示 3 条，保证小尺寸卡片也不拥挤。
const visibleActivities = computed(() => {
  const limit = activeDecisionCount.value > 0 ? 2 : 3
  return snapshot.value.activities.slice(0, limit)
})

// 遵循宿主传入的 allowRefresh 与 attrs.refresh 周期。
let refreshTimer: ReturnType<typeof setInterval> | undefined

function stopRefreshTimer() {
  if (refreshTimer) {
    clearInterval(refreshTimer)
    refreshTimer = undefined
  }
}

watch(
  [() => props.allowRefresh, () => props.config?.attrs?.refresh],
  ([allowed, seconds]) => {
    stopRefreshTimer()
    const intervalSec = typeof seconds === 'number' && Number.isFinite(seconds) ? seconds : 0
    if (!allowed || intervalSec <= 0) return
    refreshTimer = setInterval(() => {
      if (!__CIRVEL_MOCK__) void silentPoll()
    }, intervalSec * 1000)
  },
  { immediate: true },
)

onBeforeUnmount(stopRefreshTimer)

function openFullPage() {
  void bridge.openAppPage('main')
}
</script>

<template>
  <VCard class="cv-dashboard dashboard-work-card dashboard-grid-fill">
    <VCardItem class="pb-2">
      <div class="cv-dash-brand">
        <CirvelMark :size="22" />
        <CirvelWordmark :height="12" />
      </div>

      <template #append>
        <div class="cv-dash-head-right">
          <span v-if="!isLoading && !isError && snapshot.connection.connected" class="cv-dash-status text-caption">
            <span class="cv-conn-dot" :class="{ 'cv-conn-dot--dark': isDark }" aria-hidden="true" />
            <span class="text-medium-emphasis">已连接</span>
          </span>
          <span v-else-if="!isLoading && !isError" class="text-caption text-medium-emphasis">未连接</span>

          <VBtn
            aria-label="打开 Cirvel 页面"
            color="default"
            size="x-small"
            variant="text"
            class="px-1"
            @click="openFullPage"
          >
            查看
            <VIcon icon="mdi-chevron-right" size="15" />
          </VBtn>
        </div>
      </template>
    </VCardItem>

    <VCardText class="cv-dash-body pt-1">
      <!-- 加载中 -->
      <div v-if="isLoading" data-layout-size-source aria-busy="true">
        <VSkeletonLoader v-for="idx in 3" :key="idx" type="list-item-avatar-two-line" />
      </div>

      <!-- 读取失败 -->
      <div v-else-if="isError" data-layout-size-source class="cv-dash-empty" role="alert">
        <VIcon icon="mdi-server-network-off" size="24" color="error" />
        <div class="cv-item-title">暂时无法读取状态</div>
        <VBtn
          v-if="props.allowRefresh"
          color="primary"
          size="small"
          variant="tonal"
          :loading="refreshing"
          @click="refresh"
        >
          重试
        </VBtn>
      </div>

      <!-- 首次安装 -->
      <div v-else-if="!snapshot.connection.connected" data-layout-size-source class="cv-dash-empty">
        <VAvatar color="primary" variant="tonal" size="38" rounded="lg">
          <VIcon icon="mdi-link-variant" size="20" />
        </VAvatar>
        <div class="cv-item-title">还没收到 Cirvel 的消息</div>
        <div class="cv-meta">复制插件密钥并在 Cirvel 完成连接</div>
        <VBtn color="primary" size="small" variant="tonal" @click="openFullPage">查看步骤</VBtn>
      </div>

      <!-- 已连接 -->
      <div v-else data-layout-size-source class="cv-dash-content">
        <button v-if="activeDecisionCount > 0" type="button" class="cv-dash-pending" @click="openFullPage">
          <div class="cv-dash-pending__left">
            <VIcon icon="mdi-alert-circle-outline" size="17" class="cv-no-shrink" />
            <span class="cv-dash-pending__title cv-num cv-no-shrink">要你决定 {{ activeDecisionCount }} 项</span>
            <span v-if="firstDecisionTitle" class="text-caption cv-dash-pending__preview">
              {{ firstDecisionTitle }}{{ activeDecisionCount > 1 ? ' 等' : '' }}
            </span>
          </div>
          <VIcon icon="mdi-chevron-right" size="16" class="cv-no-shrink" />
        </button>

        <div v-if="visibleActivities.length > 0" class="cv-dash-list">
          <template v-for="(item, idx) in visibleActivities" :key="item.id">
            <VDivider v-if="idx > 0" />
            <button type="button" class="cv-dash-row" @click="openFullPage">
              <MediaPoster
                :kind="item.visualKind"
                :src="item.posterUrl"
                :alt="item.title"
                :media-type="item.mediaType"
                :batch-count="item.batchCount"
                size="sm"
              />
              <div class="cv-dash-row__copy">
                <div class="cv-dash-row__title-line">
                  <span class="cv-item-title cv-dash-row__title">{{ item.title }}</span>
                  <VChip
                    v-if="item.freedLabel"
                    size="x-small"
                    variant="tonal"
                    color="primary"
                    class="cv-num cv-no-shrink"
                  >
                    {{ item.freedLabel }}
                  </VChip>
                </div>
                <div class="cv-desc cv-dash-row__summary">{{ item.summary }}</div>
              </div>
              <span class="cv-meta cv-num cv-dash-row__time">{{ item.timeLabel }}</span>
            </button>
          </template>
        </div>

        <div v-else class="cv-dash-empty cv-desc">最近还没有入库、清理或释放记录</div>
      </div>
    </VCardText>
  </VCard>
</template>

<style scoped>
.cv-dashboard {
  container-type: inline-size;
  display: flex;
  flex-direction: column;
  block-size: 100%;
}

.cv-dash-brand,
.cv-dash-head-right,
.cv-dash-status,
.cv-dash-pending__left {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  min-inline-size: 0;
}

.cv-dash-body {
  display: flex;
  overflow: hidden auto;
  flex: 1 1 auto;
  flex-direction: column;
  min-block-size: 0;
  scrollbar-width: none;
}

.cv-dash-content {
  display: flex;
  flex-direction: column;
  gap: 0.625rem;
}

.cv-dash-pending {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  inline-size: 100%;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--mp-warning-border, rgba(var(--v-theme-warning), 0.3));
  border-radius: var(--app-control-radius, 0.75rem);
  background: var(--mp-warning-soft, rgba(var(--v-theme-warning), 0.14));
  color: var(--mp-warning-fg, rgb(var(--v-theme-warning)));
  text-align: start;
  cursor: pointer;
}

.cv-dash-pending__title {
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 600;
}

.cv-dash-pending__preview {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  opacity: 0.85;
}

.cv-dash-row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: start;
  gap: 0.6875rem;
  inline-size: 100%;
  padding: 0.5rem 0.25rem;
  border: 0;
  background: transparent;
  color: inherit;
  text-align: start;
  cursor: pointer;
}

.cv-dash-row:hover {
  background: var(--mp-list-row-hover, rgba(var(--v-theme-on-surface), 0.04));
}

.cv-dash-row__copy {
  min-inline-size: 0;
}

.cv-dash-row__title-line {
  display: flex;
  align-items: center;
  gap: 0.375rem;
  min-inline-size: 0;
}

.cv-dash-row__title {
  flex: 0 1 auto;
  min-inline-size: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cv-dash-row__summary {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  margin-block-start: 0.15rem;
}

.cv-dash-row__time,
.cv-no-shrink {
  flex: 0 0 auto;
  white-space: nowrap;
}

.cv-dash-empty {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  padding-block: 1rem;
  text-align: center;
}

@container (width <= 360px) {
  .cv-dash-pending__title {
    font-size: var(--mp-text-subbody, 0.8125rem);
    font-weight: 600;
  }

  .cv-dash-pending__preview {
    display: none;
  }
}

@container (width <= 255px) {
  .cv-dash-row {
    grid-template-columns: auto minmax(0, 1fr);
  }

  .cv-dash-row__time {
    display: none;
  }
}
</style>

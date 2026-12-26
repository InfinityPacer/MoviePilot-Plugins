<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import { formatBytes } from '@/data/formatters'
import { useHostBridge } from '@/data/hostBridge'
import { useCirvelStatus } from '@/data/useCirvelState'
import type { HostPluginApi, HostPluginSdk } from '@/types/cirvel'

import '@/styles/layout.css'

interface HeadlineSegment {
  prefix?: string
  accent?: string
  suffix?: string
}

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

const bridge = useHostBridge(props)

const { snapshot, activeDecisionCount, isLoading, isError, refreshing, refresh, silentPoll } = useCirvelStatus(
  bridge.getApi,
  bridge.getPluginId,
  bridge.getToast,
)

const backdropFailed = ref(false)

const latestArrival = computed(() => snapshot.value.newArrivals[0] ?? null)
const stageBackdropSrc = computed(() => {
  if (backdropFailed.value || !snapshot.value.connection.connected || isError.value) return undefined
  return latestArrival.value?.cardBackdropUrl || latestArrival.value?.stageBackdropUrl
})

watch(latestArrival, () => {
  backdropFailed.value = false
})

/** 与整页首屏同源的大字口径：纯白文字 + 品牌青数字强调。 */
const widgetHeadline = computed<{ line1: HeadlineSegment; line2: HeadlineSegment }>(() => {
  if (!snapshot.value.connection.connected) {
    return {
      line1: { prefix: '连上 ', accent: 'Cirvel' },
      line2: { prefix: '入库与删片自动同步' },
    }
  }
  const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = snapshot.value.stats
  if (weekAddedTitles > 0 && weekFreedBytes > 0) {
    return {
      line1: { prefix: '新增 ', accent: String(weekAddedTitles), suffix: ' 部影片' },
      line2: { prefix: '腾出 ', accent: formatBytes(weekFreedBytes) },
    }
  }
  if (weekAddedTitles > 0) {
    return {
      line1: { prefix: '新增 ', accent: String(weekAddedTitles), suffix: ' 部影片' },
      line2: { prefix: 'Plex 里随时能看' },
    }
  }
  if (weekFreedBytes > 0) {
    return {
      line1: { prefix: '本地更轻了' },
      line2: { prefix: '腾出 ', accent: formatBytes(weekFreedBytes) },
    }
  }
  if (totalFreedBytes > 0) {
    return {
      line1: { prefix: '媒体库一切就绪' },
      line2: { prefix: '累计腾出 ', accent: formatBytes(totalFreedBytes) },
    }
  }
  return {
    line1: { prefix: '媒体库一切就绪' },
    line2: { prefix: '有新片会出现在这里' },
  }
})

const widgetSubline = computed<string>(() => {
  if (!snapshot.value.connection.connected) {
    return '复制插件密钥并在 Cirvel 完成连接'
  }
  if (snapshot.value.stats.totalFreedBytes > 0) {
    return `近 7 天 · 累计已腾出 ${formatBytes(snapshot.value.stats.totalFreedBytes)}`
  }
  return snapshot.value.connection.serverName ? `近 7 天 · ${snapshot.value.connection.serverName}` : '近 7 天'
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
  <VCard class="cv-dash-stage dashboard-work-card dashboard-grid-fill">
    <!-- 缩小版影院舞台背景：底层模糊剧照环境光 + 右侧清晰剧照，无剧照时静谧 Cirvel 环形图形 -->
    <div class="cv-dash-stage__bg" aria-hidden="true">
      <img v-if="stageBackdropSrc" :src="stageBackdropSrc" alt="" class="cv-dash-stage__ambient" />
      <img
        v-if="stageBackdropSrc"
        :src="stageBackdropSrc"
        alt=""
        class="cv-dash-stage__backdrop"
        @error="backdropFailed = true"
      />
      <svg v-else viewBox="0 0 64 64" class="cv-dash-stage__emblem" aria-hidden="true">
        <path d="M44 22a14 14 0 1 0 0 20" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" />
        <circle cx="46" cy="32" r="2.2" fill="#7fd6c8" />
      </svg>
      <div class="cv-dash-stage__scrim" />
    </div>

    <div class="cv-dash-stage__inner" data-layout-size-source>
      <!-- 顶部栏：品牌 + 连接圆点 + 进入整页入口 -->
      <header class="cv-dash-stage__head">
        <div class="cv-dash-stage__brand">
          <CirvelMark :size="24" />
          <CirvelWordmark :height="13" tone="light" />
        </div>

        <div class="cv-dash-stage__head-right">
          <span v-if="!isLoading && !isError" class="cv-dash-stage__conn">
            <span
              class="cv-dash-stage__dot"
              :class="{ 'cv-dash-stage__dot--idle': !snapshot.connection.connected }"
              aria-hidden="true"
            />
            <span>{{ snapshot.connection.connected ? '已连接' : '未连接' }}</span>
          </span>

          <button type="button" class="cv-dash-stage__open" aria-label="打开 Cirvel 页面" @click="openFullPage">
            <span>进入</span>
            <VIcon icon="mdi-chevron-right" size="15" />
          </button>
        </div>
      </header>

      <!-- 主体：加载 / 失败 / 缩小版大字与待办胶囊 -->
      <div v-if="isLoading" class="cv-dash-stage__skeleton" aria-busy="true" aria-label="正在读取 Cirvel 状态">
        <div class="cv-dash-skel cv-dash-skel--h1" />
        <div class="cv-dash-skel cv-dash-skel--h2" />
        <div class="cv-dash-skel cv-dash-skel--sub" />
      </div>

      <div v-else-if="isError" class="cv-dash-stage__body" role="alert">
        <div class="cv-dash-stage__headline">
          <span class="cv-dash-stage__line-1">暂时连不上插件</span>
        </div>
        <div class="cv-dash-stage__sub">刷新后再试一次</div>
        <div class="cv-dash-stage__foot">
          <button
            v-if="props.allowRefresh"
            type="button"
            class="cv-dash-stage__pill"
            :disabled="refreshing"
            @click="refresh"
          >
            <VIcon icon="mdi-refresh" size="15" :class="{ 'cv-spin': refreshing }" />
            <span>重试</span>
          </button>
        </div>
      </div>

      <div
        v-else
        class="cv-dash-stage__body"
        role="button"
        tabindex="0"
        @click="openFullPage"
        @keydown.enter="openFullPage"
      >
        <div class="cv-dash-stage__headline cv-num">
          <span class="cv-dash-stage__line-1">
            <template v-if="widgetHeadline.line1.prefix">{{ widgetHeadline.line1.prefix }}</template><span
              v-if="widgetHeadline.line1.accent"
              class="cv-dash-stage__accent"
              >{{ widgetHeadline.line1.accent }}</span
            ><template v-if="widgetHeadline.line1.suffix">{{ widgetHeadline.line1.suffix }}</template>
          </span>
          <br />
          <span class="cv-dash-stage__line-2">
            <template v-if="widgetHeadline.line2.prefix">{{ widgetHeadline.line2.prefix }}</template><span
              v-if="widgetHeadline.line2.accent"
              class="cv-dash-stage__accent"
              >{{ widgetHeadline.line2.accent }}</span
            ><template v-if="widgetHeadline.line2.suffix">{{ widgetHeadline.line2.suffix }}</template>
          </span>
        </div>

        <div class="cv-dash-stage__sub cv-num">{{ widgetSubline }}</div>

        <div class="cv-dash-stage__foot">
          <button
            v-if="snapshot.connection.connected && activeDecisionCount > 0"
            type="button"
            class="cv-dash-stage__pill"
            @click.stop="openFullPage"
          >
            <span class="cv-dash-stage__pill-dot" aria-hidden="true" />
            <span class="cv-num">{{ activeDecisionCount }} 件事等你决定</span>
            <VIcon icon="mdi-chevron-right" size="15" />
          </button>

          <button
            v-else-if="!snapshot.connection.connected"
            type="button"
            class="cv-dash-stage__pill cv-dash-stage__pill--tide"
            @click.stop="openFullPage"
          >
            <span>查看连接步骤</span>
            <VIcon icon="mdi-chevron-right" size="15" />
          </button>

          <span v-else-if="latestArrival" class="cv-dash-stage__latest">
            <VIcon icon="mdi-filmstrip" size="13" />
            <span class="cv-dash-stage__latest-title">最新入库 · {{ latestArrival.title }}</span>
          </span>
        </div>
      </div>
    </div>
  </VCard>
</template>

<style scoped>
.cv-dash-stage {
  --cv-w-bg: oklch(0.155 0.012 220);
  --cv-w-fg: #ffffff;
  --cv-w-muted: rgba(235, 242, 242, 0.8);
  --cv-w-tide: #7fd6c8;

  container-type: inline-size;
  position: relative;
  display: flex;
  flex-direction: column;
  block-size: 100%;
  min-block-size: 12.5rem;
  overflow: hidden;
  border: 1px solid oklch(1 0 0 / 10%);
  background: var(--cv-w-bg) !important;
  color: var(--cv-w-fg) !important;
  color-scheme: dark;
  isolation: isolate;
}

.cv-dash-stage__bg {
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
}

.cv-dash-stage__ambient {
  position: absolute;
  inset: -16%;
  inline-size: 132%;
  block-size: 132%;
  object-fit: cover;
  object-position: center;
  opacity: 0.72;
  filter: blur(42px) saturate(1.45) brightness(0.72);
}

.cv-dash-stage__backdrop {
  position: absolute;
  inset-block: 0;
  inset-inline-end: 0;
  inline-size: 72%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 22%;
  opacity: 0.96;
  filter: contrast(1.04) saturate(1.04);
  mask-image: linear-gradient(90deg, transparent 0%, rgba(0, 0, 0, 0.48) 20%, black 46%);
}

.cv-dash-stage__emblem {
  position: absolute;
  inset-block-start: 50%;
  inset-inline-end: -1.5rem;
  inline-size: 12rem;
  block-size: 12rem;
  transform: translateY(-50%);
  color: rgba(230, 240, 239, 0.14);
}

.cv-dash-stage__scrim {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(ellipse 62% 84% at 18% 58%, rgba(8, 12, 15, 0.68), transparent 74%),
    linear-gradient(
      90deg,
      rgba(9, 13, 16, 0.76) 0%,
      rgba(9, 13, 16, 0.56) 28%,
      rgba(9, 13, 16, 0.14) 52%,
      transparent 72%
    ),
    linear-gradient(180deg, rgba(9, 13, 16, 0.5) 0%, transparent 32%, rgba(9, 13, 16, 0.64) 100%);
}

.cv-dash-stage__inner {
  position: relative;
  z-index: 1;
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 1rem 1.125rem;
  min-block-size: 0;
}

.cv-dash-stage__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  min-inline-size: 0;
}

.cv-dash-stage__brand,
.cv-dash-stage__head-right,
.cv-dash-stage__conn {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  min-inline-size: 0;
}

.cv-dash-stage__conn {
  gap: 0.35rem;
  padding: 0.16rem 0.5rem;
  border: 1px solid oklch(1 0 0 / 14%);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.58);
  backdrop-filter: blur(10px);
  color: rgba(242, 247, 247, 0.9);
  font-size: 0.72rem;
  white-space: nowrap;
}

.cv-dash-stage__dot {
  inline-size: 0.4rem;
  block-size: 0.4rem;
  border-radius: 999px;
  background: #7fd6c8;
  box-shadow: 0 0 8px rgba(127, 214, 200, 0.65);
}

.cv-dash-stage__dot--idle {
  background: oklch(0.65 0.02 210);
  box-shadow: none;
}

.cv-dash-stage__open {
  display: inline-flex;
  align-items: center;
  gap: 0.1rem;
  padding: 0.18rem 0.45rem 0.18rem 0.55rem;
  border: 1px solid oklch(1 0 0 / 14%);
  border-radius: 0.5rem;
  background: rgba(11, 15, 19, 0.56);
  backdrop-filter: blur(10px);
  color: rgba(242, 247, 247, 0.92);
  font-size: 0.74rem;
  cursor: pointer;
  transition:
    border-color 140ms ease,
    background-color 140ms ease;
}

.cv-dash-stage__open:hover {
  border-color: rgba(127, 214, 200, 0.55);
  background: rgba(22, 28, 34, 0.78);
  color: #ffffff;
}

.cv-dash-stage__body {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  justify-content: flex-end;
  gap: 0.45rem;
  min-inline-size: 0;
  cursor: pointer;
}

.cv-dash-stage__body:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.72);
  outline-offset: 4px;
  border-radius: 0.5rem;
}

.cv-dash-stage__headline {
  font-size: clamp(1.375rem, 6.4cqi, 1.85rem);
  font-weight: 600;
  line-height: 1.15;
  letter-spacing: -0.025em;
  text-shadow: 0 2px 16px rgba(0, 0, 0, 0.5);
}

.cv-dash-stage__line-1 {
  color: #ffffff;
}

.cv-dash-stage__line-2 {
  color: rgba(255, 255, 255, 0.9);
}

.cv-dash-stage__accent {
  color: var(--cv-w-tide);
}

.cv-dash-stage__sub {
  color: var(--cv-w-muted);
  font-size: 0.78rem;
  line-height: 1.4;
  text-shadow: 0 1px 10px rgba(0, 0, 0, 0.55);
}

.cv-dash-stage__foot {
  display: flex;
  align-items: center;
  min-block-size: 1.85rem;
  margin-block-start: 0.2rem;
}

.cv-dash-stage__pill {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  padding: 0.3rem 0.68rem;
  border: 1px solid oklch(1 0 0 / 18%);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.62);
  backdrop-filter: blur(12px);
  color: #ffffff;
  font-size: 0.75rem;
  font-weight: 500;
  cursor: pointer;
  transition:
    border-color 140ms ease,
    background-color 140ms ease;
}

.cv-dash-stage__pill--tide {
  border-color: rgba(127, 214, 200, 0.42);
  background: rgba(127, 214, 200, 0.16);
  color: var(--cv-w-tide);
}

.cv-dash-stage__pill:hover {
  border-color: rgba(127, 214, 200, 0.58);
  background: rgba(22, 28, 34, 0.8);
}

.cv-dash-stage__pill-dot {
  inline-size: 0.4rem;
  block-size: 0.4rem;
  border-radius: 999px;
  background: #f5b342;
  box-shadow: 0 0 8px rgba(245, 179, 66, 0.75);
}

.cv-dash-stage__latest {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  max-inline-size: 100%;
  color: rgba(235, 242, 242, 0.86);
  font-size: 0.74rem;
  text-shadow: 0 1px 8px rgba(0, 0, 0, 0.55);
}

.cv-dash-stage__latest-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cv-dash-stage__skeleton {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  margin-block-start: auto;
}

.cv-dash-skel {
  border-radius: 0.375rem;
  background: oklch(1 0 0 / 9%);
}

.cv-dash-skel--h1 {
  inline-size: 62%;
  block-size: 1.5rem;
}

.cv-dash-skel--h2 {
  inline-size: 48%;
  block-size: 1.5rem;
}

.cv-dash-skel--sub {
  inline-size: 56%;
  block-size: 0.85rem;
}

@keyframes cv-spin {
  to {
    transform: rotate(360deg);
  }
}

.cv-spin {
  animation: cv-spin 760ms linear infinite;
}

@container (width <= 280px) {
  .cv-dash-stage__open span {
    display: none;
  }
}
</style>

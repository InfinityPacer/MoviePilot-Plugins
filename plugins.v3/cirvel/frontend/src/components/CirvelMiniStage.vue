<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import { formatBytes, formatLastMessageText } from '@/data/formatters'
import type { CirvelStatusViewModel } from '@/types/cirvel'

interface HeadlineSegment {
  prefix?: string
  accent?: string
  suffix?: string
}

const props = withDefaults(
  defineProps<{
    snapshot: CirvelStatusViewModel
    activeDecisionCount: number
    loading?: boolean
    error?: boolean
    refreshing?: boolean
    allowRefresh?: boolean
    /** 仪表盘小组件显示品牌头；插件市场弹窗顶栏已有品牌时隐藏重复品牌，显示服务器与最近消息。 */
    showBrand?: boolean
    /** 右上角动作文案：仪表盘「进入」、插件弹窗「打开整页」。 */
    openLabel?: string
    /** 弹窗内是否隐藏底部待办跳转胶囊（弹窗下方紧跟待办列表时可选跳过）。 */
    hidePendingPill?: boolean
    /** 插件未启用时是否在连接态内显示「去设置」入口。 */
    showSettingsEntry?: boolean
  }>(),
  {
    loading: false,
    error: false,
    refreshing: false,
    allowRefresh: true,
    showBrand: true,
    openLabel: '进入',
    hidePendingPill: false,
    showSettingsEntry: false,
  },
)

const emit = defineEmits<{
  open: []
  refresh: []
  openSettings: []
}>()

const backdropState = ref<'primary' | 'fallback' | 'broken'>('primary')

const latestArrival = computed(() => props.snapshot.newArrivals[0] ?? null)
const stageBackdropSrc = computed(() => {
  if (backdropState.value === 'broken' || !props.snapshot.connection.connected || props.error) return undefined
  const primary = latestArrival.value?.cardBackdropUrl || latestArrival.value?.stageBackdropUrl
  const fallback = latestArrival.value?.cardBackdropFallbackUrl || latestArrival.value?.stageBackdropFallbackUrl
  if (backdropState.value === 'fallback') return fallback
  return primary || fallback
})

watch(latestArrival, () => {
  backdropState.value = 'primary'
})

function handleBackdropError() {
  const fallback = latestArrival.value?.cardBackdropFallbackUrl || latestArrival.value?.stageBackdropFallbackUrl
  const primary = latestArrival.value?.cardBackdropUrl || latestArrival.value?.stageBackdropUrl
  if (backdropState.value === 'primary' && fallback && fallback !== primary) {
    backdropState.value = 'fallback'
  } else {
    backdropState.value = 'broken'
  }
}

/** 与整页首屏同源的大字口径：纯白文字 + 品牌青数字强调。 */
const widgetHeadline = computed<{ line1: HeadlineSegment; line2: HeadlineSegment }>(() => {
  if (!props.snapshot.connection.connected) {
    return {
      line1: { prefix: '连上 ', accent: 'Cirvel' },
      line2: { prefix: '入库与删片自动同步' },
    }
  }
  const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = props.snapshot.stats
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
  if (!props.snapshot.connection.connected) {
    return '复制插件密钥并在 Cirvel 完成连接'
  }
  if (props.snapshot.stats.totalFreedBytes > 0) {
    return `近 7 天 · 累计已腾出 ${formatBytes(props.snapshot.stats.totalFreedBytes)}`
  }
  return props.snapshot.connection.serverName ? `近 7 天 · ${props.snapshot.connection.serverName}` : '近 7 天'
})

const lastMsgText = computed(() => formatLastMessageText(props.snapshot.connection.lastMessageRelative))
</script>

<template>
  <div class="cv-mini-stage" :class="{ 'cv-mini-stage--dialog': !showBrand }">
    <!-- 缩小版影院舞台背景：底层模糊剧照环境光 + 右侧清晰剧照，无剧照时静谧 Cirvel 环形图形 -->
    <div class="cv-mini-stage__bg" aria-hidden="true">
      <img v-if="stageBackdropSrc" :src="stageBackdropSrc" alt="" class="cv-mini-stage__ambient" />
      <img
        v-if="stageBackdropSrc"
        :src="stageBackdropSrc"
        alt=""
        class="cv-mini-stage__backdrop"
        @error="handleBackdropError"
      />
      <svg v-else viewBox="0 0 64 64" class="cv-mini-stage__emblem" aria-hidden="true">
        <path d="M44 22a14 14 0 1 0 0 20" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" />
        <circle cx="46" cy="32" r="2.2" fill="#7fd6c8" />
      </svg>
      <div class="cv-mini-stage__scrim" />
    </div>

    <div class="cv-mini-stage__inner" data-layout-size-source>
      <!-- 顶部栏：仪表盘显示品牌+连接+进入；弹窗内已有外顶栏品牌则直接显示连接信息+打开整页 -->
      <header class="cv-mini-stage__head">
        <div v-if="showBrand" class="cv-mini-stage__brand">
          <CirvelMark :size="24" />
          <CirvelWordmark :height="13" tone="light" />
        </div>

        <div v-else-if="!loading && !error" class="cv-mini-stage__conn cv-mini-stage__conn--wide">
          <span
            class="cv-mini-stage__dot"
            :class="{
              'cv-mini-stage__dot--disabled': !snapshot.enabled,
              'cv-mini-stage__dot--idle': snapshot.enabled && !snapshot.connection.connected,
            }"
            aria-hidden="true"
          />
          <span class="cv-mini-stage__conn-state">
            {{ !snapshot.enabled ? '插件未启用' : snapshot.connection.connected ? '已连接' : '未连接' }}
          </span>
          <template v-if="!snapshot.enabled && showSettingsEntry">
            <span class="cv-mini-stage__sep" aria-hidden="true">·</span>
            <button type="button" class="cv-mini-stage__conn-action" @click.stop="emit('openSettings')">去设置</button>
          </template>
          <template v-else-if="snapshot.enabled && snapshot.connection.connected && snapshot.connection.serverName">
            <span class="cv-mini-stage__sep" aria-hidden="true">·</span>
            <span class="cv-mini-stage__server" :title="snapshot.connection.serverName">
              {{ snapshot.connection.serverName }}
            </span>
          </template>
          <template v-if="snapshot.enabled && snapshot.connection.connected && lastMsgText">
            <span class="cv-mini-stage__sep cv-hide-xs" aria-hidden="true">·</span>
            <span class="cv-mini-stage__time cv-hide-xs">{{ lastMsgText }}</span>
          </template>
        </div>

        <div class="cv-mini-stage__head-right">
          <span v-if="showBrand && !loading && !error" class="cv-mini-stage__conn">
            <span
              class="cv-mini-stage__dot"
              :class="{
                'cv-mini-stage__dot--disabled': !snapshot.enabled,
                'cv-mini-stage__dot--idle': snapshot.enabled && !snapshot.connection.connected,
              }"
              aria-hidden="true"
            />
            <span>{{ !snapshot.enabled ? '插件未启用' : snapshot.connection.connected ? '已连接' : '未连接' }}</span>
          </span>

          <button type="button" class="cv-mini-stage__open" aria-label="打开 Cirvel 整页" @click="emit('open')">
            <span>{{ openLabel }}</span>
            <VIcon icon="mdi-chevron-right" size="15" />
          </button>
        </div>
      </header>

      <!-- 主体：加载 / 失败 / 缩小版大字与胶囊 -->
      <div v-if="loading" class="cv-mini-stage__skeleton" aria-busy="true" aria-label="正在读取 Cirvel 状态">
        <div class="cv-mini-skel cv-mini-skel--h1" />
        <div class="cv-mini-skel cv-mini-skel--h2" />
        <div class="cv-mini-skel cv-mini-skel--sub" />
      </div>

      <div v-else-if="error" class="cv-mini-stage__body" role="alert">
        <div class="cv-mini-stage__headline">
          <span class="cv-mini-stage__line-1">暂时连不上插件</span>
        </div>
        <div class="cv-mini-stage__sub">刷新后再试一次</div>
        <div class="cv-mini-stage__foot">
          <button
            v-if="allowRefresh"
            type="button"
            class="cv-mini-stage__pill"
            :disabled="refreshing"
            @click="emit('refresh')"
          >
            <VIcon icon="mdi-refresh" size="15" :class="{ 'cv-spin': refreshing }" />
            <span>重试</span>
          </button>
        </div>
      </div>

      <div
        v-else
        class="cv-mini-stage__body"
        role="button"
        tabindex="0"
        @click="emit('open')"
        @keydown.enter="emit('open')"
      >
        <div class="cv-mini-stage__headline cv-num">
          <span class="cv-mini-stage__line-1">
            <template v-if="widgetHeadline.line1.prefix">{{ widgetHeadline.line1.prefix }}</template><span
              v-if="widgetHeadline.line1.accent"
              class="cv-mini-stage__accent"
              >{{ widgetHeadline.line1.accent }}</span
            ><template v-if="widgetHeadline.line1.suffix">{{ widgetHeadline.line1.suffix }}</template>
          </span>
          <br />
          <span class="cv-mini-stage__line-2">
            <template v-if="widgetHeadline.line2.prefix">{{ widgetHeadline.line2.prefix }}</template><span
              v-if="widgetHeadline.line2.accent"
              class="cv-mini-stage__accent"
              >{{ widgetHeadline.line2.accent }}</span
            ><template v-if="widgetHeadline.line2.suffix">{{ widgetHeadline.line2.suffix }}</template>
          </span>
        </div>

        <div class="cv-mini-stage__sub cv-num">{{ widgetSubline }}</div>

        <div v-if="!hidePendingPill || !snapshot.connection.connected" class="cv-mini-stage__foot">
          <button
            v-if="!hidePendingPill && snapshot.connection.connected && activeDecisionCount > 0"
            type="button"
            class="cv-mini-stage__pill"
            @click.stop="emit('open')"
          >
            <span class="cv-mini-stage__pill-dot" aria-hidden="true" />
            <span class="cv-num">{{ activeDecisionCount }} 件事等你决定</span>
            <VIcon icon="mdi-chevron-right" size="15" />
          </button>

          <button
            v-else-if="!snapshot.connection.connected"
            type="button"
            class="cv-mini-stage__pill cv-mini-stage__pill--tide"
            @click.stop="emit('open')"
          >
            <span>查看连接步骤</span>
            <VIcon icon="mdi-chevron-right" size="15" />
          </button>

          <span v-else-if="latestArrival" class="cv-mini-stage__latest">
            <VIcon icon="mdi-filmstrip" size="13" />
            <span class="cv-mini-stage__latest-title">最新入库 · {{ latestArrival.title }}</span>
          </span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cv-mini-stage {
  --cv-w-bg: #101519;
  --cv-w-fg: #ffffff;
  --cv-w-muted: rgba(235, 242, 242, 0.82);
  --cv-w-tide: #7fd6c8;

  container-type: inline-size;
  position: relative;
  display: flex;
  flex-direction: column;
  inline-size: 100%;
  block-size: 100%;
  min-block-size: 12.25rem;
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: inherit;
  background: var(--cv-w-bg);
  color: var(--cv-w-fg);
  color-scheme: dark;
  isolation: isolate;
}

.cv-mini-stage--dialog {
  min-block-size: 10.75rem;
  border-radius: 1rem;
}

.cv-mini-stage__bg {
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
}

.cv-mini-stage__ambient {
  position: absolute;
  inset: -16%;
  inline-size: 132%;
  block-size: 132%;
  object-fit: cover;
  object-position: center;
  opacity: 0.72;
  filter: blur(42px) saturate(1.45) brightness(0.7);
}

.cv-mini-stage__backdrop {
  position: absolute;
  inset-block: 0;
  inset-inline-end: 0;
  inline-size: 72%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 20%;
  opacity: 0.96;
  filter: contrast(1.04) saturate(1.04);
  mask-image: linear-gradient(90deg, transparent 0%, rgba(0, 0, 0, 0.48) 20%, black 46%);
}

.cv-mini-stage__emblem {
  position: absolute;
  inset-block-start: 50%;
  inset-inline-end: -1.25rem;
  inline-size: 11.5rem;
  block-size: 11.5rem;
  transform: translateY(-50%);
  color: rgba(230, 240, 239, 0.14);
}

.cv-mini-stage__scrim {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(ellipse 62% 84% at 18% 58%, rgba(8, 12, 15, 0.7), transparent 74%),
    linear-gradient(
      90deg,
      rgba(9, 13, 16, 0.78) 0%,
      rgba(9, 13, 16, 0.56) 28%,
      rgba(9, 13, 16, 0.14) 52%,
      transparent 72%
    ),
    linear-gradient(180deg, rgba(9, 13, 16, 0.5) 0%, transparent 32%, rgba(9, 13, 16, 0.72) 100%);
}

.cv-mini-stage__inner {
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

.cv-mini-stage__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  min-inline-size: 0;
}

.cv-mini-stage__brand,
.cv-mini-stage__head-right,
.cv-mini-stage__conn {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  min-inline-size: 0;
}

.cv-mini-stage__head-right {
  flex: 0 0 auto;
}

.cv-mini-stage__conn {
  gap: 0.35rem;
  padding: 0.18rem 0.55rem;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.78);
  color: rgba(242, 247, 247, 0.92);
  font-size: 0.74rem;
  white-space: nowrap;
}

.cv-mini-stage__conn--wide {
  max-inline-size: calc(100% - 6.25rem);
}

.cv-mini-stage__conn-state {
  flex: 0 0 auto;
  font-weight: 500;
}

.cv-mini-stage__sep {
  flex: 0 0 auto;
  color: rgba(255, 255, 255, 0.32);
}

.cv-mini-stage__server {
  flex: 0 1 auto;
  min-inline-size: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cv-mini-stage__time {
  flex: 0 0 auto;
  color: var(--cv-w-muted);
}

.cv-mini-stage__dot {
  flex: 0 0 auto;
  inline-size: 0.4rem;
  block-size: 0.4rem;
  border-radius: 999px;
  background: #7fd6c8;
  box-shadow: 0 0 8px rgba(127, 214, 200, 0.65);
}

.cv-mini-stage__dot--idle {
  background: rgba(200, 212, 216, 0.55);
  box-shadow: none;
}

.cv-mini-stage__dot--disabled {
  background: #f5b342;
  box-shadow: 0 0 8px rgba(245, 179, 66, 0.65);
}

.cv-mini-stage__conn-action {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--cv-w-tide);
  font-size: inherit;
  font-weight: 600;
  line-height: inherit;
  white-space: nowrap;
  cursor: pointer;
}

.cv-mini-stage__conn-action:hover {
  text-decoration: underline;
  text-underline-offset: 2px;
}

.cv-mini-stage__open {
  display: inline-flex;
  align-items: center;
  gap: 0.1rem;
  padding: 0.22rem 0.48rem 0.22rem 0.62rem;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 0.5rem;
  background: rgba(11, 15, 19, 0.78);
  color: rgba(242, 247, 247, 0.94);
  font-size: 0.75rem;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition:
    border-color 140ms ease,
    background-color 140ms ease;
}

.cv-mini-stage__open:hover {
  border-color: rgba(127, 214, 200, 0.58);
  background: rgba(22, 28, 34, 0.92);
  color: #ffffff;
}

.cv-mini-stage__body {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  justify-content: flex-end;
  gap: 0.4rem;
  min-inline-size: 0;
  cursor: pointer;
}

.cv-mini-stage__body:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.72);
  outline-offset: 4px;
  border-radius: 0.5rem;
}

.cv-mini-stage__headline {
  font-size: clamp(1.375rem, 6.2cqi, 1.95rem);
  font-weight: 600;
  line-height: 1.14;
  letter-spacing: -0.025em;
  text-shadow: 0 2px 16px rgba(0, 0, 0, 0.52);
}

.cv-mini-stage__line-1 {
  color: #ffffff;
}

.cv-mini-stage__line-2 {
  color: rgba(255, 255, 255, 0.92);
}

.cv-mini-stage__accent {
  color: var(--cv-w-tide);
}

.cv-mini-stage__sub {
  color: var(--cv-w-muted);
  font-size: 0.8rem;
  line-height: 1.4;
  text-shadow: 0 1px 10px rgba(0, 0, 0, 0.55);
}

.cv-mini-stage__foot {
  display: flex;
  align-items: center;
  min-block-size: 1.8rem;
  margin-block-start: 0.15rem;
}

.cv-mini-stage__pill {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  padding: 0.3rem 0.68rem;
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.82);
  color: #ffffff;
  font-size: 0.75rem;
  font-weight: 500;
  cursor: pointer;
}

.cv-mini-stage__pill--tide {
  border-color: rgba(127, 214, 200, 0.46);
  background: rgba(18, 38, 38, 0.88);
  color: var(--cv-w-tide);
}

.cv-mini-stage__pill:hover {
  border-color: rgba(127, 214, 200, 0.6);
  background: rgba(22, 28, 34, 0.92);
}

.cv-mini-stage__pill-dot {
  inline-size: 0.4rem;
  block-size: 0.4rem;
  border-radius: 999px;
  background: #f5b342;
  box-shadow: 0 0 8px rgba(245, 179, 66, 0.75);
}

.cv-mini-stage__latest {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  max-inline-size: 100%;
  color: rgba(235, 242, 242, 0.86);
  font-size: 0.75rem;
  text-shadow: 0 1px 8px rgba(0, 0, 0, 0.55);
}

.cv-mini-stage__latest-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cv-mini-stage__skeleton {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  margin-block-start: auto;
}

.cv-mini-skel {
  border-radius: 0.375rem;
  background: rgba(255, 255, 255, 0.1);
}

.cv-mini-skel--h1 {
  inline-size: 60%;
  block-size: 1.5rem;
}

.cv-mini-skel--h2 {
  inline-size: 46%;
  block-size: 1.5rem;
}

.cv-mini-skel--sub {
  inline-size: 54%;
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

@container (width <= 460px) {
  .cv-hide-xs {
    display: none;
  }
}

@container (width <= 280px) {
  .cv-mini-stage__open span {
    display: none;
  }
}
</style>

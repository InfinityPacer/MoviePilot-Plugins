<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import { formatBytes, formatLastMessageText, formatTrimmedNumber, splitBytesValue } from '@/data/formatters'
import type { CirvelHeroStats, NewArrivalItem } from '@/types/cirvel'

type AppTab = 'status' | 'settings'

const props = withDefaults(
  defineProps<{
    activeTab: AppTab
    connected: boolean
    lastMessageRelative?: string
    serverName?: string
    stats: CirvelHeroStats
    newArrivals: NewArrivalItem[]
    pendingDecisionCount: number
    loading?: boolean
    error?: boolean
    refreshing?: boolean
  }>(),
  {
    lastMessageRelative: undefined,
    serverName: undefined,
    loading: false,
    error: false,
    refreshing: false,
  },
)

const emit = defineEmits<{
  'update:activeTab': [AppTab]
  refresh: []
  jumpToPending: []
}>()

const activeArrivalId = ref<string | null>(null)
const failedStageUrls = ref<Record<string, 'fallback' | 'broken'>>({})
const failedCardUrls = ref<Record<string, 'fallback' | 'broken'>>({})
const arrivalTrackRef = ref<HTMLElement | null>(null)
const canScrollLeft = ref(false)
const canScrollRight = ref(false)
const entered = ref(false)
const prefersReducedMotion = ref(false)

// 首屏数字单次滚到位动画（<= 520ms，减弱动态效果下直接给终值）。
const animProgress = ref(1)
let animRaf: number | undefined
let hasPlayedIntro = false

function runCountUpOnce() {
  if (hasPlayedIntro) {
    animProgress.value = 1
    return
  }
  hasPlayedIntro = true
  if (prefersReducedMotion.value || typeof requestAnimationFrame === 'undefined') {
    animProgress.value = 1
    entered.value = true
    return
  }
  entered.value = true
  animProgress.value = 0
  const start = performance.now()
  const duration = 520
  const step = (now: number) => {
    const t = Math.min(1, (now - start) / duration)
    // cubic ease-out: 快起稳停，对齐官网 --ease-out 手感。
    animProgress.value = 1 - (1 - t) ** 3
    if (t < 1) {
      animRaf = requestAnimationFrame(step)
    } else {
      animProgress.value = 1
      animRaf = undefined
    }
  }
  animRaf = requestAnimationFrame(step)
}

onMounted(() => {
  if (typeof window !== 'undefined' && window.matchMedia) {
    prefersReducedMotion.value = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  }
  if (!props.loading) runCountUpOnce()
  updateTrackScrollState()
})

onBeforeUnmount(() => {
  if (animRaf !== undefined) cancelAnimationFrame(animRaf)
})

watch(
  () => props.loading,
  loading => {
    if (!loading) runCountUpOnce()
  },
)

const visibleArrivals = computed(() => props.newArrivals.slice(0, 12))

const activeArrival = computed<NewArrivalItem | null>(() => {
  if (visibleArrivals.value.length === 0) return null
  if (activeArrivalId.value) {
    const found = visibleArrivals.value.find(item => item.id === activeArrivalId.value)
    if (found) return found
  }
  return visibleArrivals.value[0]
})

function resolveStageSrc(item: NewArrivalItem | null): string | undefined {
  if (!item) return undefined
  const state = failedStageUrls.value[item.id]
  if (state === 'broken') return undefined
  if (state === 'fallback') return item.stageBackdropFallbackUrl
  return item.stageBackdropUrl || item.stageBackdropFallbackUrl
}

function handleStageImgError(item: NewArrivalItem | null) {
  if (!item) return
  const current = failedStageUrls.value[item.id]
  if (!current && item.stageBackdropFallbackUrl && item.stageBackdropFallbackUrl !== item.stageBackdropUrl) {
    failedStageUrls.value = { ...failedStageUrls.value, [item.id]: 'fallback' }
  } else {
    failedStageUrls.value = { ...failedStageUrls.value, [item.id]: 'broken' }
  }
}

function resolveCardSrc(item: NewArrivalItem): string | undefined {
  const state = failedCardUrls.value[item.id]
  if (state === 'broken') return undefined
  if (state === 'fallback') return item.cardBackdropFallbackUrl
  return item.cardBackdropUrl || item.cardBackdropFallbackUrl
}

function handleCardImgError(item: NewArrivalItem) {
  const current = failedCardUrls.value[item.id]
  if (!current && item.cardBackdropFallbackUrl && item.cardBackdropFallbackUrl !== item.cardBackdropUrl) {
    failedCardUrls.value = { ...failedCardUrls.value, [item.id]: 'fallback' }
  } else {
    failedCardUrls.value = { ...failedCardUrls.value, [item.id]: 'broken' }
  }
}

const activeStageSrc = computed(() => resolveStageSrc(activeArrival.value))
const activeStageKey = computed(() => `${activeArrival.value?.id ?? 'none'}:${activeStageSrc.value ?? 'empty'}`)

function formatAnimatedBytes(targetBytes: number): string {
  const split = splitBytesValue(targetBytes)
  const current = split.value * animProgress.value
  const formatted =
    split.decimals === 0
      ? Math.round(current).toString()
      : animProgress.value < 1
        ? current.toFixed(split.decimals)
        : formatTrimmedNumber(current, split.decimals)
  return `${formatted} ${split.unit}`
}

function formatAnimatedInt(target: number): string {
  return String(Math.round(target * animProgress.value))
}

/** 严格按 design-plugin-page.md 五种近 7 天组合与未连接/出错状态生成两行大字。 */
const headline = computed<{ eyebrow?: string; line1: string; line2: string }>(() => {
  if (props.error) {
    return {
      eyebrow: '连接中断',
      line1: '暂时连不上插件',
      line2: '刷新后再试一次',
    }
  }
  if (!props.connected) {
    return {
      eyebrow: '首次连接',
      line1: '连上 Cirvel',
      line2: '入库与删片自动同步',
    }
  }

  const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = props.stats
  const hasAdded = weekAddedTitles > 0
  const hasWeekFreed = weekFreedBytes > 0
  const hasTotalFreed = totalFreedBytes > 0

  if (hasAdded && hasWeekFreed) {
    return {
      line1: `新增 ${formatAnimatedInt(weekAddedTitles)} 部影片`,
      line2: `腾出 ${formatAnimatedBytes(weekFreedBytes)}`,
    }
  }
  if (hasAdded) {
    return {
      line1: `新增 ${formatAnimatedInt(weekAddedTitles)} 部影片`,
      line2: 'Plex 里随时能看',
    }
  }
  if (hasWeekFreed) {
    return {
      line1: '本地更轻了',
      line2: `腾出 ${formatAnimatedBytes(weekFreedBytes)}`,
    }
  }
  if (hasTotalFreed) {
    return {
      line1: '媒体库一切就绪',
      line2: `累计腾出 ${formatAnimatedBytes(totalFreedBytes)}`,
    }
  }
  return {
    line1: '媒体库一切就绪',
    line2: '有新片会出现在这里',
  }
})

/** 大字下方的真实统计小字：写明时间范围与累计数字，无数据时不造假。 */
const statsSubline = computed<string>(() => {
  if (!props.connected || props.error) {
    return '复制下方密钥填进 Cirvel，Plex 里的入库与删片就会自动同步到这里'
  }
  const parts: string[] = ['近 7 天']
  if (props.stats.totalFreedBytes > 0) {
    parts.push(`累计腾出 ${formatBytes(props.stats.totalFreedBytes)}`)
  }
  if (props.stats.totalCleanedCount > 0) {
    parts.push(`清理 ${props.stats.totalCleanedCount} 次`)
  }
  if (parts.length === 1 && props.lastMessageRelative) {
    parts.push(formatLastMessageText(props.lastMessageRelative))
  }
  return parts.join(' · ')
})

const connectionHintText = computed(() => formatLastMessageText(props.lastMessageRelative))

function selectArrival(id: string) {
  activeArrivalId.value = id
}

function updateTrackScrollState() {
  const el = arrivalTrackRef.value
  if (!el) return
  canScrollLeft.value = el.scrollLeft > 4
  canScrollRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 4
}

function scrollArrivals(direction: -1 | 1) {
  const el = arrivalTrackRef.value
  if (!el) return
  const delta = Math.max(260, Math.round(el.clientWidth * 0.72)) * direction
  el.scrollBy({ left: delta, behavior: prefersReducedMotion.value ? 'auto' : 'smooth' })
}

watch(
  visibleArrivals,
  () => {
    setTimeout(updateTrackScrollState, 50)
  },
  { flush: 'post' },
)
</script>

<template>
  <section class="cv-hero-wrap" :class="{ 'cv-hero-wrap--entered': entered }" aria-label="Cirvel 首屏舞台">
    <!-- 固定深色舞台：浅色与玻璃宿主主题下均保持影院深青黑底，保证剧照、青光与渐变大字成立 -->
    <div class="cv-stage" :class="{ 'cv-stage--with-strip': connected && visibleArrivals.length > 0 }">
      <!-- 背景层：横版剧照向右铺开并向左下融进深青黑 + 官网同款淡网格与青色环境光 -->
      <div class="cv-stage__bg" aria-hidden="true">
        <Transition name="cv-backdrop-fade">
          <img
            v-if="connected && activeStageSrc"
            :key="activeStageKey"
            :src="activeStageSrc"
            alt=""
            class="cv-stage__backdrop"
            @error="handleStageImgError(activeArrival)"
          />
        </Transition>
        <div class="cv-stage__scrim" />
        <div class="cv-stage__grid" />
        <div class="cv-stage__glow-primary" />
        <div class="cv-stage__glow-secondary" />
      </div>

      <!-- 舞台顶部栏：左 Cirvel 标识 + 紧凑连接态，右分段切换 + 教程 + 刷新 -->
      <header class="cv-stage__bar">
        <div class="cv-stage__brand-cluster">
          <div class="cv-stage__brand">
            <CirvelMark :size="34" />
            <CirvelWordmark :height="18" tone="light" />
          </div>

          <!-- 连接状态胶囊：桌面单行、手机最多紧凑两行，长服务器名省略绝不撑高 -->
          <div v-if="!loading && !error" class="cv-stage__conn" :aria-label="connected ? '已连接 Cirvel' : '等待连接'">
            <span class="cv-stage__conn-primary">
              <span class="cv-stage__conn-dot" :class="{ 'cv-stage__conn-dot--idle': !connected }" aria-hidden="true" />
              <span class="cv-stage__conn-state">{{ connected ? '已连接' : '未连接' }}</span>
            </span>

            <template v-if="connected && serverName">
              <span class="cv-stage__conn-sep" aria-hidden="true">·</span>
              <span class="cv-stage__conn-server" :title="serverName">{{ serverName }}</span>
            </template>

            <template v-if="connected && connectionHintText">
              <span class="cv-stage__conn-sep cv-hide-sm" aria-hidden="true">·</span>
              <span class="cv-stage__conn-time cv-hide-sm">{{ connectionHintText }}</span>
            </template>
          </div>
        </div>

        <div class="cv-stage__controls">
          <div class="cv-stage__seg" role="tablist" aria-label="Cirvel 页面视图">
            <button
              type="button"
              role="tab"
              class="cv-stage__seg-btn"
              :class="{ 'cv-stage__seg-btn--active': activeTab === 'status' }"
              :aria-selected="activeTab === 'status'"
              @click="emit('update:activeTab', 'status')"
            >
              状态
            </button>
            <button
              type="button"
              role="tab"
              class="cv-stage__seg-btn"
              :class="{ 'cv-stage__seg-btn--active': activeTab === 'settings' }"
              :aria-selected="activeTab === 'settings'"
              @click="emit('update:activeTab', 'settings')"
            >
              设置
            </button>
          </div>

          <div class="cv-stage__actions-right">
            <a
              href="https://cirvel.tidewren.com"
              target="_blank"
              rel="noopener noreferrer"
              class="cv-stage__icon-link"
              aria-label="打开 Cirvel 教程"
            >
              <VIcon icon="mdi-book-open-page-variant-outline" size="16" />
              <span class="cv-hide-xs">教程</span>
            </a>

            <button
              type="button"
              class="cv-stage__icon-btn"
              aria-label="刷新状态"
              :disabled="refreshing"
              @click="emit('refresh')"
            >
              <VIcon icon="mdi-refresh" size="18" :class="{ 'cv-spin': refreshing }" />
            </button>
          </div>
        </div>
      </header>

      <!-- 舞台主角区：两行官网级渐变大字 + 时间与累计小字 + 单枚待办胶囊 -->
      <div class="cv-stage__main">
        <div v-if="loading" class="cv-stage__skeleton" aria-busy="true" aria-label="正在读取插件状态">
          <div class="cv-skel-bar cv-skel-bar--h1" />
          <div class="cv-skel-bar cv-skel-bar--h2" />
          <div class="cv-skel-bar cv-skel-bar--sub" />
        </div>

        <div v-else class="cv-stage__copy">
          <div v-if="headline.eyebrow" class="cv-stage__eyebrow">{{ headline.eyebrow }}</div>

          <h1 class="cv-stage__title cv-num">
            <span class="cv-stage__line-1">{{ headline.line1 }}</span>
            <br />
            <span class="cv-stage__line-2">{{ headline.line2 }}</span>
          </h1>

          <p class="cv-stage__subline cv-num">{{ statsSubline }}</p>

          <div v-if="connected && !error && pendingDecisionCount > 0" class="cv-stage__meta-row">
            <button type="button" class="cv-stage__pending-pill" @click="emit('jumpToPending')">
              <span class="cv-stage__pending-dot" aria-hidden="true" />
              <span class="cv-num">{{ pendingDecisionCount }} 件事等你决定</span>
              <VIcon icon="mdi-arrow-down" size="15" />
            </button>
          </div>
        </div>
      </div>

      <!-- 舞台底部微栏：左标注最近入库，右承接当前背景剧照片名与横滑控制 -->
      <div v-if="connected && !loading && !error && visibleArrivals.length > 0" class="cv-stage__strip-head">
        <div class="cv-stage__strip-head-left">
          <span class="cv-stage__strip-label">最近入库</span>
          <span class="cv-stage__strip-count cv-num">{{ visibleArrivals.length }}</span>
        </div>

        <div class="cv-stage__strip-head-right cv-hide-xs">
          <span v-if="activeArrival && activeStageSrc" class="cv-stage__now-backdrop">
            <VIcon icon="mdi-filmstrip" size="13" />
            <span class="cv-stage__now-title">
              {{ activeArrival.title }}<template v-if="activeArrival.year"> · {{ activeArrival.year }}</template>
            </span>
          </span>

          <div v-if="canScrollLeft || canScrollRight" class="cv-stage__strip-nav">
            <button
              type="button"
              class="cv-stage__nav-btn"
              aria-label="向左浏览新片"
              :disabled="!canScrollLeft"
              @click="scrollArrivals(-1)"
            >
              <VIcon icon="mdi-chevron-left" size="18" />
            </button>
            <button
              type="button"
              class="cv-stage__nav-btn"
              aria-label="向右浏览新片"
              :disabled="!canScrollRight"
              @click="scrollArrivals(1)"
            >
              <VIcon icon="mdi-chevron-right" size="18" />
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 新片一排：横版 16:9 剧照卡，从深色舞台底部升起并压住舞台下沿 -->
    <div
      v-if="connected && !loading && !error && visibleArrivals.length > 0"
      class="cv-arrivals-shell"
      aria-label="最近入库影片"
    >
      <div
        ref="arrivalTrackRef"
        class="cv-arrivals-track"
        :class="{
          'cv-arrivals-track--fade-left': canScrollLeft,
          'cv-arrivals-track--fade-right': canScrollRight,
        }"
        @scroll.passive="updateTrackScrollState"
      >
        <button
          v-for="item in visibleArrivals"
          :key="item.id"
          type="button"
          class="cv-arrival-card"
          :class="{ 'cv-arrival-card--active': activeArrival?.id === item.id }"
          :aria-pressed="activeArrival?.id === item.id"
          @mouseenter="selectArrival(item.id)"
          @focus="selectArrival(item.id)"
          @click="selectArrival(item.id)"
        >
          <div class="cv-arrival-card__media">
            <img
              v-if="resolveCardSrc(item)"
              :src="resolveCardSrc(item)"
              :alt="item.title"
              class="cv-arrival-card__img"
              loading="lazy"
              @error="handleCardImgError(item)"
            />
            <div v-else class="cv-arrival-card__empty" aria-hidden="true">
              <div class="cv-arrival-card__empty-grid" />
              <VIcon :icon="item.mediaType === 'tv' ? 'mdi-television-classic' : 'mdi-filmstrip'" size="28" />
            </div>

            <span v-if="item.itemCount" class="cv-arrival-card__count cv-num">{{ item.itemCount }} 部</span>
            <div class="cv-arrival-card__scrim" aria-hidden="true" />
            <div class="cv-arrival-card__overlay">
              <div class="cv-arrival-card__title">
                <span class="cv-arrival-card__name">{{ item.title }}</span>
                <span v-if="item.year" class="cv-arrival-card__year cv-num">{{ item.year }}</span>
              </div>
              <div class="cv-arrival-card__spec">{{ item.specLabel }}</div>
            </div>
          </div>
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
/* 官网同款影院深青黑与潮汐青令牌，仅作用于首屏舞台与压边新片卡，舞台以下完全交回宿主主题。 */
.cv-hero-wrap {
  --cv-stage-bg: oklch(0.155 0.012 220);
  --cv-stage-fg: oklch(0.96 0.008 200);
  --cv-stage-muted: oklch(0.74 0.02 210);
  --cv-stage-tide: oklch(0.82 0.12 180);
  --cv-stage-tide-2: oklch(0.7 0.13 235);
  --cv-stage-ease: cubic-bezier(0.2, 0.8, 0.2, 1);

  position: relative;
  min-inline-size: 0;
  color-scheme: dark;
}

.cv-stage {
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-block-size: clamp(22rem, 48vh, 29rem);
  padding: 1.25rem clamp(1.25rem, 3vw, 2.75rem) 2.25rem;
  border: 1px solid oklch(1 0 0 / 9%);
  border-radius: 1.375rem;
  background: var(--cv-stage-bg);
  color: var(--cv-stage-fg);
  box-shadow:
    0 24px 56px -28px rgba(0, 0, 0, 0.65),
    inset 0 1px 0 oklch(1 0 0 / 7%);
  isolation: isolate;
}

.cv-stage--with-strip {
  min-block-size: clamp(26rem, 53vh, 33rem);
  padding-block-end: 6.25rem;
}

.cv-stage__bg {
  position: absolute;
  inset: 0;
  z-index: -1;
  overflow: hidden;
  border-radius: inherit;
  pointer-events: none;
}

.cv-stage__backdrop {
  position: absolute;
  inset-block: 0;
  inset-inline-end: 0;
  inline-size: 74%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 22%;
  opacity: 0.72;
  filter: saturate(0.92) contrast(1.04);
  mask-image: linear-gradient(90deg, transparent 0%, rgba(0, 0, 0, 0.52) 28%, black 66%);
}

/* 左侧与底部柔和溶入官网深青黑舞台，同时保留顶部微遮罩确保亮色剧照下顶栏按钮清晰可读。 */
.cv-stage__scrim {
  position: absolute;
  inset: 0;
  background:
    linear-gradient(
      90deg,
      oklch(0.155 0.012 220) 0%,
      oklch(0.155 0.012 220 / 0.92) 28%,
      oklch(0.155 0.012 220 / 0.42) 60%,
      oklch(0.155 0.012 220 / 0.14) 100%
    ),
    linear-gradient(
      180deg,
      oklch(0.14 0.014 220 / 0.68) 0%,
      oklch(0.155 0.012 220 / 0.14) 24%,
      oklch(0.155 0.012 220 / 0.32) 68%,
      oklch(0.155 0.012 220) 100%
    );
}

/* 对齐官网 site.css .grid-bg：56px 极淡结构网格 + 顶部径向淡出。 */
.cv-stage__grid {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(to right, oklch(1 0 0 / 5%) 1px, transparent 1px),
    linear-gradient(to bottom, oklch(1 0 0 / 5%) 1px, transparent 1px);
  background-size: 56px 56px;
  mask-image: radial-gradient(ellipse 78% 70% at 34% 0%, black 28%, transparent 80%);
}

/* 官网同款青色环境光，柔和照亮大字区域，不铺满屏、不做霓虹光边。 */
.cv-stage__glow-primary {
  position: absolute;
  inset-block-start: -8rem;
  inset-inline-start: 26%;
  inline-size: min(58rem, 95vw);
  block-size: 30rem;
  transform: translateX(-34%);
  border-radius: 999px;
  background: radial-gradient(closest-side, oklch(0.82 0.12 180 / 0.24), transparent);
}

.cv-stage__glow-secondary {
  position: absolute;
  inset-block-end: -5rem;
  inset-inline-end: 8%;
  inline-size: 34rem;
  block-size: 20rem;
  border-radius: 999px;
  background: radial-gradient(closest-side, oklch(0.7 0.13 235 / 0.15), transparent);
}

/* 舞台顶部栏 */
.cv-stage__bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem 1rem;
  min-inline-size: 0;
}

.cv-stage__brand-cluster {
  display: flex;
  flex: 1 1 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.75rem 1rem;
  min-inline-size: 0;
}

.cv-stage__brand {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 0.625rem;
}

.cv-stage__conn {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  max-inline-size: 100%;
  min-inline-size: 0;
  padding: 0.325rem 0.75rem;
  border: 1px solid oklch(1 0 0 / 10%);
  border-radius: 999px;
  background: oklch(0.18 0.015 220 / 0.72);
  backdrop-filter: blur(14px);
  font-size: 0.78rem;
  line-height: 1.35;
}

.cv-stage__conn-primary {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 0.4rem;
  white-space: nowrap;
}

.cv-stage__conn-dot {
  display: inline-block;
  flex: 0 0 auto;
  inline-size: 0.45rem;
  block-size: 0.45rem;
  border-radius: 999px;
  background: #7fd6c8;
  box-shadow: 0 0 10px oklch(0.82 0.12 180 / 0.6);
}

.cv-stage__conn-dot--idle {
  background: oklch(0.65 0.02 210);
  box-shadow: none;
}

.cv-stage__conn-state {
  color: var(--cv-stage-fg);
  font-weight: 500;
}

.cv-stage__conn-sep {
  flex: 0 0 auto;
  color: oklch(1 0 0 / 30%);
}

.cv-stage__conn-server {
  flex: 0 1 auto;
  min-inline-size: 0;
  max-inline-size: 16rem;
  overflow: hidden;
  color: oklch(0.84 0.016 205);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cv-stage__conn-time {
  flex: 0 0 auto;
  color: var(--cv-stage-muted);
  white-space: nowrap;
}

.cv-stage__controls {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 0.5rem;
}

.cv-stage__actions-right {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
}

/* 对齐官网页面级切换控件：glass rounded-xl p-1，选中态中性浅底 */
.cv-stage__seg {
  display: inline-flex;
  align-items: center;
  padding: 0.2rem;
  border: 1px solid oklch(1 0 0 / 13%);
  border-radius: 0.75rem;
  background: oklch(0.14 0.014 220 / 0.56);
  backdrop-filter: blur(16px);
  box-shadow: inset 0 1px 0 oklch(1 0 0 / 8%);
}

.cv-stage__seg-btn {
  padding: 0.3rem 0.85rem;
  border: 0;
  border-radius: 0.55rem;
  background: transparent;
  color: oklch(0.8 0.015 210);
  font-size: 0.8125rem;
  font-weight: 500;
  line-height: 1.3;
  cursor: pointer;
  transition:
    background-color 140ms var(--cv-stage-ease),
    color 140ms var(--cv-stage-ease);
}

.cv-stage__seg-btn:hover {
  color: var(--cv-stage-fg);
}

.cv-stage__seg-btn--active {
  background: oklch(1 0 0 / 16%);
  color: #ffffff;
  box-shadow: inset 0 1px 0 oklch(1 0 0 / 14%);
}

.cv-stage__icon-link,
.cv-stage__icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.35rem;
  block-size: 2rem;
  padding-inline: 0.68rem;
  border: 1px solid oklch(1 0 0 / 13%);
  border-radius: 0.65rem;
  background: oklch(0.14 0.014 220 / 0.56);
  backdrop-filter: blur(16px);
  color: oklch(0.88 0.012 205);
  font-size: 0.8125rem;
  text-decoration: none;
  cursor: pointer;
  transition:
    border-color 140ms var(--cv-stage-ease),
    background-color 140ms var(--cv-stage-ease),
    color 140ms var(--cv-stage-ease);
}

.cv-stage__icon-btn {
  inline-size: 2rem;
  padding-inline: 0;
}

.cv-stage__icon-link:hover,
.cv-stage__icon-btn:hover {
  border-color: oklch(1 0 0 / 24%);
  background: oklch(0.2 0.016 220 / 0.72);
  color: #ffffff;
}

.cv-stage__icon-btn:disabled {
  opacity: 0.5;
  cursor: default;
}

/* 舞台主角内容区 */
.cv-stage__main {
  padding-block: clamp(2.25rem, 5.6vh, 3.6rem) clamp(1.35rem, 3.2vh, 2.2rem);
  max-inline-size: 46rem;
}

.cv-stage__copy {
  opacity: 0;
  transform: translateY(10px);
  transition:
    opacity 460ms var(--cv-stage-ease),
    transform 460ms var(--cv-stage-ease);
}

.cv-hero-wrap--entered .cv-stage__copy {
  opacity: 1;
  transform: translateY(0);
}

.cv-stage__eyebrow {
  margin-block-end: 0.75rem;
  color: var(--cv-stage-tide);
  font-size: 0.8125rem;
  font-weight: 500;
  letter-spacing: 0.14em;
}

.cv-stage__title {
  margin: 0;
  font-size: clamp(2.65rem, 4.6vw, 4rem);
  font-weight: 600;
  line-height: 1.09;
  letter-spacing: -0.028em;
}

/* 对齐官网 .text-gradient 与第二行 from-tide to-tide-2 渐变，末字保留余量防止字形裁切。 */
.cv-stage__line-1 {
  display: inline-block;
  padding-inline-end: 0.08em;
  margin-inline-end: -0.08em;
  background: linear-gradient(135deg, #ffffff 0%, #f5fcfb 60%, var(--cv-stage-tide) 100%);
  background-clip: text;
  -webkit-background-clip: text;
  color: transparent;
}

.cv-stage__line-2 {
  display: inline-block;
  padding-inline-end: 0.08em;
  margin-inline-end: -0.08em;
  background: linear-gradient(90deg, var(--cv-stage-tide) 0%, var(--cv-stage-tide-2) 100%);
  background-clip: text;
  -webkit-background-clip: text;
  color: transparent;
}

.cv-stage__subline {
  margin: 1.05rem 0 0;
  color: oklch(0.76 0.018 210);
  font-size: 0.9375rem;
  line-height: 1.5;
}

.cv-stage__meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.75rem 1.25rem;
  margin-block-start: 1.35rem;
}

.cv-stage__pending-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.46rem 0.95rem;
  border: 1px solid oklch(1 0 0 / 15%);
  border-radius: 999px;
  background: oklch(1 0 0 / 7.5%);
  color: oklch(0.95 0.008 200);
  font-size: 0.8125rem;
  font-weight: 500;
  line-height: 1.3;
  backdrop-filter: blur(14px);
  box-shadow: inset 0 1px 0 oklch(1 0 0 / 8%);
  cursor: pointer;
  transition:
    border-color 140ms var(--cv-stage-ease),
    background-color 140ms var(--cv-stage-ease),
    transform 140ms var(--cv-stage-ease);
}

.cv-stage__pending-pill:hover {
  border-color: oklch(0.82 0.12 180 / 0.5);
  background: oklch(1 0 0 / 11%);
}

.cv-stage__pending-pill:active {
  transform: scale(0.98);
}

.cv-stage__pending-dot {
  inline-size: 0.45rem;
  block-size: 0.45rem;
  border-radius: 999px;
  background: #f5b342;
  box-shadow: 0 0 9px rgba(245, 179, 66, 0.72);
}

.cv-stage__now-backdrop {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  max-inline-size: 16rem;
  padding: 0.22rem 0.6rem;
  border: 1px solid oklch(1 0 0 / 10%);
  border-radius: 999px;
  background: oklch(0.14 0.014 220 / 0.58);
  backdrop-filter: blur(12px);
  color: oklch(0.86 0.016 205 / 0.9);
  font-size: 0.75rem;
}

.cv-stage__now-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 加载骨架 */
.cv-stage__skeleton {
  display: flex;
  flex-direction: column;
  gap: 0.875rem;
}

.cv-skel-bar {
  border-radius: 0.5rem;
  background: oklch(1 0 0 / 8%);
}

.cv-skel-bar--eyebrow {
  inline-size: 6rem;
  block-size: 0.9rem;
}

.cv-skel-bar--h1 {
  inline-size: min(20rem, 70%);
  block-size: 2.75rem;
}

.cv-skel-bar--h2 {
  inline-size: min(16rem, 58%);
  block-size: 2.75rem;
}

.cv-skel-bar--sub {
  inline-size: min(22rem, 75%);
  block-size: 1rem;
  margin-block-start: 0.25rem;
}

/* 新片一排标题微栏 */
.cv-stage__strip-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
}

.cv-stage__strip-head-left {
  display: flex;
  align-items: baseline;
  gap: 0.5rem;
}

.cv-stage__strip-head-right {
  display: inline-flex;
  align-items: center;
  gap: 0.625rem;
}

.cv-stage__strip-label {
  color: oklch(0.92 0.01 200);
  font-size: 0.875rem;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.cv-stage__strip-count {
  color: var(--cv-stage-tide);
  font-size: 0.75rem;
  font-weight: 600;
}

.cv-stage__strip-nav {
  display: flex;
  align-items: center;
  gap: 0.35rem;
}

.cv-stage__nav-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  inline-size: 1.75rem;
  block-size: 1.75rem;
  border: 1px solid oklch(1 0 0 / 15%);
  border-radius: 999px;
  background: oklch(0.16 0.015 220 / 0.72);
  backdrop-filter: blur(10px);
  color: var(--cv-stage-fg);
  cursor: pointer;
  transition:
    border-color 140ms var(--cv-stage-ease),
    background-color 140ms var(--cv-stage-ease);
}

.cv-stage__nav-btn:hover:not(:disabled) {
  border-color: oklch(0.82 0.12 180 / 0.55);
  background: oklch(0.24 0.02 210 / 0.85);
}

.cv-stage__nav-btn:disabled {
  opacity: 0.36;
  cursor: default;
}

/* 新片一排：从舞台底部升起并压住舞台下沿 */
.cv-arrivals-shell {
  position: relative;
  z-index: 2;
  margin-block-start: -5.25rem;
  padding-inline: clamp(1rem, 2.6vw, 2.5rem);
  opacity: 0;
  transform: translateY(14px);
  transition:
    opacity 540ms var(--cv-stage-ease) 100ms,
    transform 540ms var(--cv-stage-ease) 100ms;
}

.cv-hero-wrap--entered .cv-arrivals-shell {
  opacity: 1;
  transform: translateY(0);
}

.cv-arrivals-track {
  display: flex;
  gap: 0.875rem;
  overflow-x: auto;
  padding-block: 0.35rem 0.6rem;
  scroll-snap-type: x proximity;
  scrollbar-width: none;
}

/* 横向可滚动时在边缘柔和溶出，避免最后一张卡片文字被硬切或撞上舞台圆角 */
.cv-arrivals-track--fade-right {
  mask-image: linear-gradient(90deg, black 0%, black calc(100% - 4.5rem), transparent 100%);
}

.cv-arrivals-track--fade-left {
  mask-image: linear-gradient(90deg, transparent 0%, black 3.5rem, black 100%);
}

.cv-arrivals-track--fade-left.cv-arrivals-track--fade-right {
  mask-image: linear-gradient(90deg, transparent 0%, black 3.5rem, black calc(100% - 4.5rem), transparent 100%);
}

.cv-arrivals-track::-webkit-scrollbar {
  display: none;
}

.cv-arrival-card {
  position: relative;
  flex: 0 0 clamp(14.5rem, 22.8%, 18.5rem);
  padding: 0;
  border: 1px solid oklch(1 0 0 / 12%);
  border-radius: 0.9375rem;
  overflow: hidden;
  background: oklch(0.18 0.015 220);
  color: var(--cv-stage-fg);
  text-align: start;
  scroll-snap-align: start;
  cursor: pointer;
  box-shadow: 0 18px 38px -18px rgba(0, 0, 0, 0.72);
  transition:
    transform 180ms var(--cv-stage-ease),
    border-color 180ms var(--cv-stage-ease),
    box-shadow 180ms var(--cv-stage-ease);
}

.cv-arrival-card:hover,
.cv-arrival-card:focus-visible {
  outline: none;
  transform: translateY(-2px);
  border-color: oklch(0.82 0.12 180 / 0.56);
}

.cv-arrival-card--active {
  border-color: oklch(0.82 0.12 180 / 0.74);
  box-shadow:
    0 20px 42px -16px rgba(0, 0, 0, 0.84),
    0 0 0 1px oklch(0.82 0.12 180 / 0.34),
    0 0 26px -10px oklch(0.82 0.12 180 / 0.38);
}

.cv-arrival-card__media {
  position: relative;
  aspect-ratio: 16 / 9;
  inline-size: 100%;
  overflow: hidden;
  background: oklch(0.18 0.015 220);
}

.cv-arrival-card__img {
  display: block;
  inline-size: 100%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 24%;
  transition: transform 420ms var(--cv-stage-ease);
}

.cv-arrival-card:hover .cv-arrival-card__img {
  transform: scale(1.03);
}

.cv-arrival-card__empty {
  position: relative;
  display: grid;
  inline-size: 100%;
  block-size: 100%;
  place-items: center;
  background: radial-gradient(closest-side at 70% 25%, oklch(0.82 0.12 180 / 0.16), transparent), oklch(0.18 0.016 220);
  color: oklch(0.82 0.12 180 / 0.55);
}

.cv-arrival-card__empty-grid {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(to right, oklch(1 0 0 / 4%) 1px, transparent 1px),
    linear-gradient(to bottom, oklch(1 0 0 / 4%) 1px, transparent 1px);
  background-size: 28px 28px;
}

.cv-arrival-card__count {
  position: absolute;
  inset-block-start: 0.5rem;
  inset-inline-end: 0.5rem;
  z-index: 2;
  padding: 0.125rem 0.45rem;
  border: 1px solid oklch(1 0 0 / 16%);
  border-radius: 999px;
  background: oklch(0.14 0.014 220 / 0.78);
  color: var(--cv-stage-fg);
  font-size: 0.6875rem;
  font-weight: 600;
  backdrop-filter: blur(8px);
}

.cv-arrival-card__scrim {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    180deg,
    transparent 26%,
    oklch(0.12 0.012 220 / 0.45) 58%,
    oklch(0.1 0.012 220 / 0.92) 100%
  );
}

.cv-arrival-card__overlay {
  position: absolute;
  inset-inline: 0;
  inset-block-end: 0;
  z-index: 1;
  padding: 0.625rem 0.8rem 0.65rem;
}

.cv-arrival-card__title {
  display: flex;
  align-items: baseline;
  gap: 0.4rem;
  min-inline-size: 0;
  color: #f6fbfb;
  font-size: 0.875rem;
  font-weight: 600;
  line-height: 1.3;
  text-shadow: 0 1px 8px rgba(0, 0, 0, 0.65);
}

.cv-arrival-card__name {
  min-inline-size: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cv-arrival-card__year {
  flex: 0 0 auto;
  color: oklch(0.86 0.02 210 / 0.72);
  font-size: 0.75rem;
  font-weight: 400;
}

.cv-arrival-card__spec {
  margin-block-start: 0.15rem;
  overflow: hidden;
  color: oklch(0.84 0.03 200 / 0.86);
  font-size: 0.72rem;
  line-height: 1.3;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 舞台背景剧照切换短淡入 */
.cv-backdrop-fade-enter-active,
.cv-backdrop-fade-leave-active {
  transition: opacity 320ms var(--cv-stage-ease);
}

.cv-backdrop-fade-enter-from,
.cv-backdrop-fade-leave-to {
  opacity: 0;
}

@keyframes cv-spin {
  to {
    transform: rotate(360deg);
  }
}

.cv-spin {
  animation: cv-spin 760ms linear infinite;
}

/* 响应式：手机端保持自然一列，连接态紧凑不撑高，新片一排露出一张半提示可滑 */
@media (width <= 900px) {
  .cv-hide-sm {
    display: none;
  }

  .cv-stage__backdrop {
    inline-size: 100%;
    opacity: 0.45;
    mask-image: linear-gradient(180deg, black 0%, rgba(0, 0, 0, 0.6) 45%, transparent 100%);
  }

  .cv-stage__scrim {
    background: linear-gradient(
      180deg,
      oklch(0.155 0.012 220 / 0.68) 0%,
      oklch(0.155 0.012 220 / 0.76) 42%,
      oklch(0.155 0.012 220) 100%
    );
  }
}

@media (width <= 600px) {
  .cv-hide-xs {
    display: none;
  }

  .cv-stage {
    min-block-size: 19rem;
    padding: 1rem 1rem 1.75rem;
    border-radius: 1.125rem;
  }

  .cv-stage--with-strip {
    min-block-size: 21.5rem;
    padding-block-end: 4.5rem;
  }

  .cv-stage__bar {
    gap: 0.625rem;
  }

  .cv-stage__brand-cluster {
    flex-wrap: nowrap;
    justify-content: space-between;
    inline-size: 100%;
    gap: 0.5rem;
  }

  .cv-stage__controls {
    justify-content: space-between;
    inline-size: 100%;
  }

  .cv-stage__conn {
    flex: 0 1 auto;
    max-inline-size: calc(100% - 7.5rem);
    padding: 0.25rem 0.625rem;
    font-size: 0.75rem;
  }

  .cv-stage__conn-server {
    max-inline-size: 8.5rem;
  }

  .cv-stage__main {
    padding-block: 1.5rem 1.05rem;
  }

  .cv-stage__eyebrow {
    margin-block-end: 0.5rem;
    font-size: 0.75rem;
  }

  .cv-stage__title {
    font-size: clamp(2.05rem, 8.8vw, 2.55rem);
  }

  .cv-stage__subline {
    margin-block-start: 0.75rem;
    font-size: 0.8125rem;
  }

  .cv-stage__meta-row {
    margin-block-start: 1rem;
  }

  .cv-arrivals-shell {
    margin-block-start: -3.5rem;
    padding-inline: 0.75rem;
  }

  .cv-arrivals-track--fade-right {
    mask-image: linear-gradient(90deg, black 0%, black calc(100% - 2.75rem), transparent 100%);
  }

  /* 手机端一张占 66%，右侧稳稳露出下一张的一半，自然提示横向滑动 */
  .cv-arrival-card {
    flex: 0 0 66%;
  }
}

@media (prefers-reduced-motion: reduce) {
  .cv-stage__copy,
  .cv-arrivals-shell {
    opacity: 1;
    transform: none;
    transition: none;
  }

  .cv-backdrop-fade-enter-active,
  .cv-backdrop-fade-leave-active,
  .cv-arrival-card,
  .cv-arrival-card__img,
  .cv-stage__pending-pill,
  .cv-stage__seg-btn {
    transition: none;
  }

  .cv-spin {
    animation: none;
  }
}
</style>

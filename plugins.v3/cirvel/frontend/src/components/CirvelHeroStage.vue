<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import { formatMaskedKey } from '@/data/configModel'
import {
  ensureSentencePeriod,
  formatBytes,
  formatLastMessageText,
  formatTrimmedNumber,
  splitBytesValue,
} from '@/data/formatters'
import { copyToClipboard } from '@/data/hostBridge'
import type { CirvelHeroStats, NewArrivalItem } from '@/types/cirvel'

type AppTab = 'status' | 'settings'

interface HeadlineSegment {
  prefix?: string
  accent?: string
  suffix?: string
}

const props = withDefaults(
  defineProps<{
    activeTab: AppTab
    enabled?: boolean
    connected: boolean
    lastMessageRelative?: string
    serverName?: string
    pluginKey?: string
    stats: CirvelHeroStats
    newArrivals: NewArrivalItem[]
    pendingDecisionCount: number
    showSettingsEntry?: boolean
    /** 宿主顶栏已托管「状态 / 设置 / 刷新 / 教程」时隐藏舞台内重复控件，顶部仅留单行品牌与连接态。 */
    hideHeaderControls?: boolean
    loading?: boolean
    error?: boolean
    errorMessage?: string | null
    refreshing?: boolean
  }>(),
  {
    enabled: true,
    lastMessageRelative: undefined,
    serverName: undefined,
    pluginKey: '',
    showSettingsEntry: true,
    hideHeaderControls: false,
    loading: false,
    error: false,
    errorMessage: null,
    refreshing: false,
  },
)

const emit = defineEmits<{
  'update:activeTab': [AppTab]
  refresh: []
  jumpToPending: []
  openSettings: []
  copyFailed: []
}>()

const activeArrivalId = ref<string | null>(null)
const failedStageUrls = ref<Record<string, 'fallback' | 'broken'>>({})
const failedCardUrls = ref<Record<string, 'fallback' | 'broken'>>({})
const arrivalTrackRef = ref<HTMLElement | null>(null)
const canScrollLeft = ref(false)
const canScrollRight = ref(false)
const entered = ref(false)
const prefersReducedMotion = ref(false)

const revealKey = ref(false)
const keyCopied = ref(false)
let copyTimer: ReturnType<typeof setTimeout> | undefined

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
  if (typeof window !== 'undefined') {
    window.addEventListener('resize', updateTrackScrollState, { passive: true })
  }
})

onBeforeUnmount(() => {
  if (animRaf !== undefined) cancelAnimationFrame(animRaf)
  if (copyTimer) clearTimeout(copyTimer)
  if (typeof window !== 'undefined') {
    window.removeEventListener('resize', updateTrackScrollState)
  }
})

watch(
  () => props.loading,
  loading => {
    if (!loading) runCountUpOnce()
  },
)

const visibleArrivals = computed(() => props.newArrivals.slice(0, 12))
const showArrivalsStrip = computed(
  () => props.connected && !props.loading && !props.error && visibleArrivals.value.length > 0,
)
const isSoloArrival = computed(() => showArrivalsStrip.value && visibleArrivals.value.length === 1)
const showOnboardingStrip = computed(() => !props.connected && !props.loading && !props.error)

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

// 切换新片时保留上一张已就绪剧照，等新大图加载并解码完成后再淡入，避免首次悬停黑场闪空。
const displayedStageSrc = ref<string | undefined>(undefined)
const displayedStageKey = ref('none:empty')
let stageLoadSeq = 0

function commitStageBackdrop(src: string | undefined, key: string) {
  displayedStageSrc.value = src
  displayedStageKey.value = key
}

function loadStageBackdrop(targetSrc: string | undefined, targetKey: string, fallbackItem: NewArrivalItem | null) {
  stageLoadSeq += 1
  const seq = stageLoadSeq
  if (!targetSrc) {
    commitStageBackdrop(undefined, 'none:empty')
    return
  }
  if (targetSrc === displayedStageSrc.value) {
    displayedStageKey.value = targetKey
    return
  }
  if (typeof Image === 'undefined') {
    commitStageBackdrop(targetSrc, targetKey)
    return
  }
  const loader = new Image()
  const finish = () => {
    if (seq !== stageLoadSeq) return
    commitStageBackdrop(targetSrc, targetKey)
  }
  loader.onload = () => {
    if (typeof loader.decode === 'function') {
      loader.decode().then(finish, finish)
    } else {
      finish()
    }
  }
  loader.onerror = () => {
    if (seq !== stageLoadSeq) return
    handleStageImgError(fallbackItem)
  }
  loader.src = targetSrc
  if (loader.complete && loader.naturalWidth > 0) {
    finish()
  }
}

watch(
  [() => props.connected, () => props.error, activeStageSrc, activeStageKey],
  ([connected, error, src, key]) => {
    if (!connected || error) {
      stageLoadSeq += 1
      commitStageBackdrop(undefined, 'none:empty')
      return
    }
    loadStageBackdrop(src, key, activeArrival.value)
  },
  { immediate: true },
)

const hasStageBackdrop = computed(() => props.connected && !props.error && Boolean(displayedStageSrc.value))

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

/** 按 design-plugin-page.md 修正口径：纯白大字，仅数字用品牌青强调，不做整句渐变。 */
const headline = computed<{ eyebrow?: string; line1: HeadlineSegment; line2: HeadlineSegment }>(() => {
  if (props.error) {
    return {
      eyebrow: '连接中断',
      line1: { prefix: '暂时连不上插件' },
      line2: { prefix: '刷新后再试一次' },
    }
  }
  if (!props.connected) {
    return {
      eyebrow: '首次连接',
      line1: { prefix: '连上 ', accent: 'Cirvel' },
      line2: { prefix: '入库与删片自动同步' },
    }
  }

  const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = props.stats
  const hasAdded = weekAddedTitles > 0
  const hasWeekFreed = weekFreedBytes > 0
  const hasTotalFreed = totalFreedBytes > 0

  if (hasAdded && hasWeekFreed) {
    return {
      line1: { prefix: '新增 ', accent: formatAnimatedInt(weekAddedTitles), suffix: ' 部影片' },
      line2: { prefix: '腾出 ', accent: formatAnimatedBytes(weekFreedBytes) },
    }
  }
  if (hasAdded) {
    return {
      line1: { prefix: '新增 ', accent: formatAnimatedInt(weekAddedTitles), suffix: ' 部影片' },
      line2: { prefix: 'Plex 里随时能看' },
    }
  }
  if (hasWeekFreed) {
    return {
      line1: { prefix: '本地更轻了' },
      line2: { prefix: '腾出 ', accent: formatAnimatedBytes(weekFreedBytes) },
    }
  }
  if (hasTotalFreed) {
    return {
      line1: { prefix: '媒体库一切就绪' },
      line2: { prefix: '累计腾出 ', accent: formatAnimatedBytes(totalFreedBytes) },
    }
  }
  return {
    line1: { prefix: '媒体库一切就绪' },
    line2: { prefix: '有新片会出现在这里' },
  }
})

/** 大字下方的简洁时间范围与累计腾出说明，不与近 7 天混淆。 */
const statsSubline = computed<string>(() => {
  if (props.error) {
    return ensureSentencePeriod(props.errorMessage || '插件服务可能正在重启，或者网络连接暂时中断')
  }
  if (!props.connected) {
    return '完成下面三步，Plex 里的入库与删片就会自动同步到这里。'
  }
  if (props.stats.totalFreedBytes > 0) {
    return `近 7 天 · 累计已腾出 ${formatBytes(props.stats.totalFreedBytes)}`
  }
  return '近 7 天'
})

const connectionHintText = computed(() => formatLastMessageText(props.lastMessageRelative))

const displayPluginKey = computed(() => {
  if (!props.pluginKey) return '启用插件后自动生成密钥'
  return formatMaskedKey(props.pluginKey, revealKey.value)
})

function selectArrival(id: string) {
  activeArrivalId.value = id
}

function arrivalEmptyIcon(item: NewArrivalItem): string {
  if (item.itemCount && item.itemCount > 1) return 'mdi-filmstrip-box-multiple'
  return item.mediaType === 'tv' ? 'mdi-television-classic' : 'mdi-filmstrip'
}

function arrivalBadgeText(item: NewArrivalItem): string | null {
  if (item.itemCount && item.itemCount > 1) return `${item.itemCount} 部`
  if (item.mediaType === 'tv') return '剧集'
  return null
}

function updateTrackScrollState() {
  const el = arrivalTrackRef.value
  if (!el) {
    canScrollLeft.value = false
    canScrollRight.value = false
    return
  }
  canScrollLeft.value = el.scrollLeft > 4
  canScrollRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 4
}

function scrollArrivals(direction: -1 | 1) {
  const el = arrivalTrackRef.value
  if (!el) return
  const delta = Math.max(260, Math.round(el.clientWidth * 0.72)) * direction
  el.scrollBy({ left: delta, behavior: prefersReducedMotion.value ? 'auto' : 'smooth' })
}

async function handleCopyKey() {
  if (!props.pluginKey) return
  const ok = await copyToClipboard(props.pluginKey)
  if (!ok) {
    emit('copyFailed')
    return
  }
  keyCopied.value = true
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => {
    keyCopied.value = false
  }, 1800)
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
    <!-- 固定深色影院舞台：整排新片与三步引导完整收在舞台内，玻璃与浅色主题下零穿边、零脏影、零 backdrop-filter -->
    <div
      class="cv-stage"
      :class="{
        'cv-stage--has-backdrop': hasStageBackdrop,
        'cv-stage--with-strip': showArrivalsStrip || showOnboardingStrip,
      }"
    >
      <div class="cv-stage__bg" aria-hidden="true">
        <!-- 底层环境光：同一张剧照放大并重模糊铺满舞台，换片待新图就绪再淡入 -->
        <Transition name="cv-backdrop-fade">
          <img
            v-if="hasStageBackdrop"
            :key="`amb:${displayedStageKey}`"
            :src="displayedStageSrc"
            alt=""
            class="cv-stage__ambient"
          />
        </Transition>

        <!-- 上层清晰画面：桌面右侧约三分之二完整清晰，手机上半部露出完整人物与主体 -->
        <Transition name="cv-backdrop-fade">
          <img
            v-if="hasStageBackdrop"
            :key="`fg:${displayedStageKey}`"
            :src="displayedStageSrc"
            alt=""
            class="cv-stage__backdrop"
            @error="handleStageImgError(activeArrival)"
          />
        </Transition>

        <!-- 无剧照时的品牌静谧底图：深青黑底 + 大号 Cirvel 环形标志，不退回网格 -->
        <svg v-if="!hasStageBackdrop" viewBox="0 0 64 64" class="cv-stage__emblem" aria-hidden="true">
          <path
            d="M44 22a14 14 0 1 0 0 20"
            fill="none"
            stroke="currentColor"
            stroke-width="2.4"
            stroke-linecap="round"
          />
          <circle cx="46" cy="32" r="2.2" fill="#7fd6c8" />
        </svg>

        <!-- 克制压暗层：仅在文字背后与底部压暗，保证亮暗剧照大字均清楚可读 -->
        <div class="cv-stage__scrim" />
      </div>

      <!-- 舞台顶部栏：宿主托管页签时仅留单行「左品牌字标 + 右连接状态」，腾出上方剧照视野 -->
      <header class="cv-stage__bar" :class="{ 'cv-stage__bar--minimal': hideHeaderControls }">
        <div class="cv-stage__brand">
          <CirvelMark :size="30" class="cv-brand-mark" />
          <CirvelWordmark :height="16" tone="light" />
        </div>

        <div class="cv-stage__bar-right">
          <div
            v-if="!loading && !error"
            class="cv-stage__conn"
            :aria-label="!enabled ? '插件未启用' : connected ? '已连接 Cirvel' : '等待连接'"
          >
            <span class="cv-stage__conn-primary">
              <span
                class="cv-stage__conn-dot"
                :class="{
                  'cv-stage__conn-dot--disabled': !enabled,
                  'cv-stage__conn-dot--idle': enabled && !connected,
                }"
                aria-hidden="true"
              />
              <span class="cv-stage__conn-state">{{ !enabled ? '插件未启用' : connected ? '已连接' : '未连接' }}</span>
            </span>

            <template v-if="!enabled && showSettingsEntry">
              <span class="cv-stage__conn-sep" aria-hidden="true">·</span>
              <button type="button" class="cv-stage__conn-action" @click="emit('openSettings')">去设置</button>
            </template>

            <template v-else-if="enabled && connected && serverName">
              <span class="cv-stage__conn-sep" aria-hidden="true">·</span>
              <span class="cv-stage__conn-server" :title="serverName">{{ serverName }}</span>
            </template>

            <template v-if="enabled && connected && connectionHintText">
              <span class="cv-stage__conn-sep cv-hide-sm" aria-hidden="true">·</span>
              <span class="cv-stage__conn-time cv-hide-sm">{{ connectionHintText }}</span>
            </template>
          </div>

          <div v-if="!hideHeaderControls" class="cv-stage__controls">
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

      <!-- 舞台主角区：纯白大字 + 品牌青数字强调 + 简洁时间累计 + 单枚待办/重试胶囊 -->
      <div class="cv-stage__main">
        <div v-if="loading" class="cv-stage__skeleton" aria-busy="true" aria-label="正在读取插件状态">
          <div class="cv-skel-bar cv-skel-bar--h1" />
          <div class="cv-skel-bar cv-skel-bar--h2" />
          <div class="cv-skel-bar cv-skel-bar--sub" />
        </div>

        <div v-else class="cv-stage__copy">
          <div v-if="headline.eyebrow" class="cv-stage__eyebrow">{{ headline.eyebrow }}</div>

          <h1 class="cv-stage__title cv-num">
            <span class="cv-stage__line-1">
              <template v-if="headline.line1.prefix">{{ headline.line1.prefix }}</template><span
                v-if="headline.line1.accent"
                class="cv-stage__accent"
                >{{ headline.line1.accent }}</span
              ><template v-if="headline.line1.suffix">{{ headline.line1.suffix }}</template>
            </span>
            <br />
            <span class="cv-stage__line-2">
              <template v-if="headline.line2.prefix">{{ headline.line2.prefix }}</template><span
                v-if="headline.line2.accent"
                class="cv-stage__accent"
                >{{ headline.line2.accent }}</span
              ><template v-if="headline.line2.suffix">{{ headline.line2.suffix }}</template>
            </span>
          </h1>

          <p class="cv-stage__subline cv-num">{{ statsSubline }}</p>

          <div v-if="error" class="cv-stage__meta-row">
            <button type="button" class="cv-stage__retry-pill" :disabled="refreshing" @click="emit('refresh')">
              <VIcon icon="mdi-refresh" size="16" :class="{ 'cv-spin': refreshing }" />
              <span>重新加载</span>
            </button>
          </div>

          <div v-else-if="connected && pendingDecisionCount > 0" class="cv-stage__meta-row">
            <button type="button" class="cv-stage__pending-pill" @click="emit('jumpToPending')">
              <span class="cv-stage__pending-dot" aria-hidden="true" />
              <span class="cv-num">{{ pendingDecisionCount }} 件事等你决定</span>
              <VIcon icon="mdi-arrow-down" size="15" />
            </button>
          </div>
        </div>
      </div>

      <!-- 新片区（完整收在舞台内部，左缘与大字严格对齐，手机端可一直滑到舞台边缘） -->
      <div v-if="showArrivalsStrip" class="cv-stage__lower" aria-label="最近入库影片">
        <!-- 只有 1 部新片时：舞台本身就是这部片的剧照，底部只给一条不重复图、不重复规格的精简信息条 -->
        <div v-if="isSoloArrival" class="cv-solo-bar">
          <div class="cv-solo-bar__left">
            <span class="cv-solo-bar__kicker">最近入库</span>
            <span class="cv-solo-bar__sep" aria-hidden="true">·</span>
            <span class="cv-solo-bar__title">{{ visibleArrivals[0].title }}</span>
            <span v-if="visibleArrivals[0].year" class="cv-solo-bar__year cv-num">{{ visibleArrivals[0].year }}</span>
            <span v-if="arrivalBadgeText(visibleArrivals[0])" class="cv-solo-bar__badge cv-num">
              {{ arrivalBadgeText(visibleArrivals[0]) }}
            </span>
          </div>
          <div class="cv-solo-bar__right">
            <span class="cv-solo-bar__spec">{{ visibleArrivals[0].specLabel }}</span>
            <span class="cv-solo-bar__sep" aria-hidden="true">·</span>
            <span class="cv-solo-bar__time cv-num">{{ visibleArrivals[0].timeLabel }}</span>
          </div>
        </div>

        <!-- 2 部及以上：标题微栏 + 舞台内横向 16:9 剧照卡 -->
        <template v-else>
          <div class="cv-stage__strip-head">
            <span class="cv-stage__strip-label">最近入库</span>

            <div v-if="canScrollLeft || canScrollRight" class="cv-stage__strip-nav cv-hide-xs">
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

          <div
            class="cv-arrivals-viewport"
            :class="{
              'cv-arrivals-viewport--fade-left': canScrollLeft,
              'cv-arrivals-viewport--fade-right': canScrollRight,
            }"
          >
            <div
              ref="arrivalTrackRef"
              class="cv-arrivals-track"
              :class="{ 'cv-arrivals-track--pair': visibleArrivals.length === 2 }"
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
                    <VIcon :icon="arrivalEmptyIcon(item)" size="28" />
                  </div>

                  <span v-if="arrivalBadgeText(item)" class="cv-arrival-card__count cv-num">
                    {{ arrivalBadgeText(item) }}
                  </span>
                  <div class="cv-arrival-card__scrim" aria-hidden="true" />
                  <div class="cv-arrival-card__overlay">
                    <div class="cv-arrival-card__title" :title="item.title">
                      {{ item.title }}<span v-if="item.year" class="cv-arrival-card__year cv-num">{{ item.year }}</span>
                    </div>
                    <div class="cv-arrival-card__spec">{{ item.specLabel }}</div>
                  </div>
                </div>
              </button>
            </div>
          </div>
        </template>
      </div>

      <!-- 未连接三步引导：同样收在舞台内底部，玻璃与浅色主题下边界利落 -->
      <div v-else-if="showOnboardingStrip" class="cv-stage__lower" aria-label="连接 Cirvel 三步引导">
        <div class="cv-stage__strip-head">
          <span class="cv-stage__strip-label">三步完成连接</span>
        </div>

        <div class="cv-onboard-grid">
          <div class="cv-onboard-card">
            <div class="cv-onboard-card__head">
              <span class="cv-onboard-num cv-num">1</span>
              <span class="cv-onboard-title">复制插件密钥</span>
            </div>
            <p class="cv-onboard-desc">启用插件时已自动生成密钥，复制后填进 Cirvel。</p>
            <div class="cv-onboard-key">
              <code class="cv-mono cv-onboard-key__val">{{ displayPluginKey }}</code>
              <div class="cv-onboard-key__actions">
                <button
                  v-if="pluginKey"
                  type="button"
                  class="cv-onboard-btn cv-onboard-btn--ghost"
                  @click="revealKey = !revealKey"
                >
                  <VIcon :icon="revealKey ? 'mdi-eye-off-outline' : 'mdi-eye-outline'" size="15" />
                  <span>{{ revealKey ? '隐藏' : '显示' }}</span>
                </button>
                <button
                  type="button"
                  class="cv-onboard-btn cv-onboard-btn--primary"
                  :disabled="!pluginKey"
                  @click="handleCopyKey"
                >
                  <VIcon :icon="keyCopied ? 'mdi-check' : 'mdi-content-copy'" size="14" />
                  <span>{{ keyCopied ? '已复制' : '复制' }}</span>
                </button>
              </div>
            </div>
          </div>

          <div class="cv-onboard-card">
            <div class="cv-onboard-card__head">
              <span class="cv-onboard-num cv-num">2</span>
              <span class="cv-onboard-title">在 Cirvel 填写地址与密钥</span>
            </div>
            <p class="cv-onboard-desc">
              打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥。
            </p>
          </div>

          <div class="cv-onboard-card">
            <div class="cv-onboard-card__head">
              <span class="cv-onboard-num cv-num">3</span>
              <span class="cv-onboard-title">测试连接并按需开启功能</span>
            </div>
            <p class="cv-onboard-desc">
              测试连通后这里会自动更新状态，联动清理、删网盘与释放本地默认关闭，没打开前不会删文件。
            </p>
            <div v-if="showSettingsEntry" class="cv-onboard-card__foot">
              <button type="button" class="cv-onboard-btn cv-onboard-btn--ghost" @click="emit('openSettings')">
                <span>前往设置</span>
                <VIcon icon="mdi-chevron-right" size="16" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
/* 固定深色影院舞台：无网格、无固定青雾、无 backdrop-filter；环境光来自剧照本身，新片一排完整收在舞台内。 */
.cv-hero-wrap {
  --cv-stage-bg: #101519;
  --cv-stage-fg: #ffffff;
  --cv-stage-muted: rgba(235, 242, 242, 0.8);
  --cv-stage-tide: #7fd6c8;
  --cv-stage-ease: cubic-bezier(0.2, 0.8, 0.2, 1);
  --cv-stage-px: clamp(1.25rem, 3vw, 2.5rem);

  position: relative;
  min-inline-size: 0;
  color-scheme: dark;
}

.cv-stage {
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-block-size: clamp(20rem, 42vh, 26rem);
  padding: 1.25rem var(--cv-stage-px) 1.5rem;
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 1.375rem;
  background: var(--cv-stage-bg);
  color: var(--cv-stage-fg);
  box-shadow:
    0 18px 44px -26px rgba(0, 0, 0, 0.65),
    inset 0 1px 0 rgba(255, 255, 255, 0.08);
  isolation: isolate;
}

.cv-stage--with-strip {
  min-block-size: clamp(27rem, 56vh, 34rem);
}

.cv-stage__bg {
  position: absolute;
  inset: 0;
  z-index: -1;
  overflow: hidden;
  border-radius: inherit;
  pointer-events: none;
}

/* 底层环境光：同一张剧照放大、重模糊铺满舞台，换片时舞台色温随之变化。 */
.cv-stage__ambient {
  position: absolute;
  inset: -14%;
  inline-size: 128%;
  block-size: 128%;
  object-fit: cover;
  object-position: center;
  transform: scale(1.12);
  opacity: 0.72;
  filter: blur(56px) saturate(1.48) brightness(0.7);
  will-change: opacity;
}

/* 上层清晰剧照：桌面右侧约三分之二清透呈现，不蒙灰雾。 */
.cv-stage__backdrop {
  position: absolute;
  inset-block: 0;
  inset-inline-end: 0;
  inline-size: 74%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 20%;
  opacity: 0.98;
  filter: contrast(1.04) saturate(1.04);
  mask-image: linear-gradient(90deg, transparent 0%, rgba(0, 0, 0, 0.48) 18%, black 38%);
}

/* 克制压暗层：提高底部压暗起点以收敛剧照底部字幕干扰，同时保留右侧主体清透对比。 */
.cv-stage__scrim {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(ellipse 50% 74% at 17% 44%, rgba(8, 12, 15, 0.68), transparent 72%),
    linear-gradient(
      90deg,
      rgba(9, 13, 16, 0.74) 0%,
      rgba(9, 13, 16, 0.56) 24%,
      rgba(9, 13, 16, 0.16) 44%,
      transparent 60%
    ),
    linear-gradient(
      180deg,
      rgba(9, 13, 16, 0.48) 0%,
      rgba(9, 13, 16, 0.08) 16%,
      transparent 28%,
      transparent 46%,
      rgba(12, 16, 20, 0.74) 66%,
      rgba(12, 16, 20, 0.96) 100%
    );
}

/* 无剧照时的品牌静谧底图：右侧一圈大号 Cirvel 环形标志 */
.cv-stage__emblem {
  position: absolute;
  inset-block-start: 42%;
  inset-inline-end: clamp(-1.5rem, 4vw, 3.5rem);
  inline-size: clamp(16rem, 32vw, 27rem);
  block-size: clamp(16rem, 32vw, 27rem);
  transform: translateY(-50%);
  color: rgba(230, 240, 239, 0.14);
}

.cv-stage:not(.cv-stage--has-backdrop) .cv-stage__scrim {
  background:
    radial-gradient(ellipse 64% 72% at 76% 42%, rgba(127, 214, 200, 0.08), transparent 68%),
    linear-gradient(180deg, transparent 62%, rgba(12, 16, 20, 0.58) 100%);
}

/* 舞台顶部栏：单行左品牌 + 右连接态（宿主已接管页签与操作） */
.cv-stage__bar {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  min-inline-size: 0;
}

.cv-stage__brand {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 0.55rem;
}

.cv-stage__bar-right {
  display: flex;
  flex: 0 1 auto;
  align-items: center;
  justify-content: flex-end;
  gap: 0.625rem;
  min-inline-size: 0;
}

.cv-stage__conn {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  max-inline-size: 100%;
  min-inline-size: 0;
  padding: 0.3rem 0.72rem;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.76);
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
  box-shadow: 0 0 8px rgba(127, 214, 200, 0.65);
}

.cv-stage__conn-dot--idle {
  background: rgba(200, 212, 216, 0.55);
  box-shadow: none;
}

.cv-stage__conn-dot--disabled {
  background: #f5b342;
  box-shadow: 0 0 8px rgba(245, 179, 66, 0.65);
}

.cv-stage__conn-action {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--cv-stage-tide);
  font-size: inherit;
  font-weight: 600;
  line-height: inherit;
  white-space: nowrap;
  cursor: pointer;
}

.cv-stage__conn-action:hover {
  text-decoration: underline;
  text-underline-offset: 2px;
}

.cv-stage__conn-state {
  color: var(--cv-stage-fg);
  font-weight: 500;
}

.cv-stage__conn-sep {
  flex: 0 0 auto;
  color: rgba(255, 255, 255, 0.34);
}

.cv-stage__conn-server {
  flex: 0 1 auto;
  min-inline-size: 0;
  max-inline-size: 16rem;
  overflow: hidden;
  color: rgba(242, 247, 247, 0.9);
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

.cv-stage__seg {
  display: inline-flex;
  align-items: center;
  padding: 0.2rem;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 0.75rem;
  background: rgba(11, 15, 19, 0.76);
}

.cv-stage__seg-btn {
  padding: 0.28rem 0.8rem;
  border: 0;
  border-radius: 0.55rem;
  background: transparent;
  color: rgba(235, 242, 242, 0.78);
  font-size: 0.8125rem;
  font-weight: 500;
  line-height: 1.3;
  cursor: pointer;
}

.cv-stage__seg-btn--active {
  background: rgba(255, 255, 255, 0.18);
  color: #ffffff;
}

.cv-stage__icon-link,
.cv-stage__icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.35rem;
  block-size: 2rem;
  padding-inline: 0.65rem;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 0.65rem;
  background: rgba(11, 15, 19, 0.76);
  color: rgba(242, 247, 247, 0.92);
  font-size: 0.8125rem;
  text-decoration: none;
  cursor: pointer;
}

.cv-stage__icon-btn {
  inline-size: 2rem;
  padding-inline: 0;
}

/* 舞台主角内容区：纯白大字 + 仅数字品牌青强调 */
.cv-stage__main {
  padding-block: clamp(1.85rem, 4.6vh, 3rem) clamp(1rem, 2.2vh, 1.5rem);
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
  margin-block-end: 0.65rem;
  color: var(--cv-stage-tide);
  font-size: 0.8125rem;
  font-weight: 500;
  letter-spacing: 0.14em;
}

.cv-stage__title {
  margin: 0;
  font-size: clamp(2.55rem, 4.5vw, 3.9rem);
  font-weight: 600;
  line-height: 1.1;
  letter-spacing: -0.028em;
  text-shadow: 0 2px 22px rgba(0, 0, 0, 0.52);
}

.cv-stage__line-1 {
  color: #ffffff;
}

.cv-stage__line-2 {
  color: rgba(255, 255, 255, 0.92);
}

.cv-stage__accent {
  color: var(--cv-stage-tide);
}

.cv-stage__subline {
  margin: 0.875rem 0 0;
  color: rgba(235, 242, 242, 0.86);
  font-size: 0.9375rem;
  line-height: 1.5;
  text-shadow: 0 1px 12px rgba(0, 0, 0, 0.55);
}

.cv-stage__meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.75rem;
  margin-block-start: 1.125rem;
}

.cv-stage__pending-pill,
.cv-stage__retry-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.44rem 0.9rem;
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.78);
  color: #ffffff;
  font-size: 0.8125rem;
  font-weight: 500;
  line-height: 1.3;
  cursor: pointer;
  transition:
    border-color 140ms var(--cv-stage-ease),
    background-color 140ms var(--cv-stage-ease),
    transform 140ms var(--cv-stage-ease);
}

.cv-stage__retry-pill {
  border-color: rgba(127, 214, 200, 0.48);
  background: rgba(18, 38, 38, 0.88);
}

.cv-stage__pending-pill:hover,
.cv-stage__retry-pill:hover {
  border-color: rgba(127, 214, 200, 0.58);
  background: rgba(22, 28, 34, 0.9);
}

.cv-stage__pending-pill:active,
.cv-stage__retry-pill:active {
  transform: scale(0.98);
}

.cv-stage__pending-dot {
  inline-size: 0.45rem;
  block-size: 0.45rem;
  border-radius: 999px;
  background: #f5b342;
  box-shadow: 0 0 8px rgba(245, 179, 66, 0.75);
}

/* 加载骨架 */
.cv-stage__skeleton {
  display: flex;
  flex-direction: column;
  gap: 0.875rem;
}

.cv-skel-bar {
  border-radius: 0.5rem;
  background: rgba(255, 255, 255, 0.09);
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
  inline-size: min(20rem, 72%);
  block-size: 1rem;
  margin-block-start: 0.25rem;
}

/* 舞台内下半部：新片一排或三步引导，完整收在舞台内 */
.cv-stage__lower {
  display: flex;
  flex-direction: column;
  gap: 0.625rem;
  opacity: 0;
  transform: translateY(10px);
  transition:
    opacity 500ms var(--cv-stage-ease) 80ms,
    transform 500ms var(--cv-stage-ease) 80ms;
}

.cv-hero-wrap--entered .cv-stage__lower {
  opacity: 1;
  transform: translateY(0);
}

.cv-stage__strip-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
}

.cv-stage__strip-label {
  color: rgba(246, 250, 250, 0.92);
  font-size: 0.875rem;
  font-weight: 600;
  letter-spacing: 0.02em;
  text-shadow: 0 1px 10px rgba(0, 0, 0, 0.5);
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
  inline-size: 1.85rem;
  block-size: 1.85rem;
  border: 1px solid rgba(255, 255, 255, 0.24);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.86);
  color: #ffffff;
  cursor: pointer;
  transition:
    border-color 140ms var(--cv-stage-ease),
    background-color 140ms var(--cv-stage-ease);
}

.cv-stage__nav-btn:hover:not(:disabled) {
  border-color: rgba(127, 214, 200, 0.65);
  background: rgba(24, 30, 36, 0.96);
}

.cv-stage__nav-btn:disabled {
  opacity: 0.56;
  cursor: default;
}

/* 只有 1 部新片时的精简信息条：不重复剧照、不重复规格 */
.cv-solo-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.45rem 1rem;
  padding: 0.75rem 1rem;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 0.875rem;
  background: rgba(11, 15, 19, 0.78);
}

.cv-solo-bar__left,
.cv-solo-bar__right {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.4rem;
  min-inline-size: 0;
}

.cv-solo-bar__kicker {
  color: var(--cv-stage-tide);
  font-size: 0.75rem;
  font-weight: 600;
}

.cv-solo-bar__title {
  color: #ffffff;
  font-size: 0.9375rem;
  font-weight: 600;
}

.cv-solo-bar__year {
  color: rgba(235, 242, 242, 0.72);
  font-size: 0.8125rem;
}

.cv-solo-bar__badge {
  padding: 0.08rem 0.45rem;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.08);
  color: #ffffff;
  font-size: 0.6875rem;
  font-weight: 600;
}

.cv-solo-bar__spec {
  color: rgba(235, 242, 242, 0.88);
  font-size: 0.8125rem;
}

.cv-solo-bar__time {
  color: rgba(215, 226, 228, 0.68);
  font-size: 0.78rem;
}

.cv-solo-bar__sep {
  color: rgba(255, 255, 255, 0.3);
}

/* 新片一排横滑视口：贴边滑至舞台边缘，边缘渐变用舞台深底遮罩而非镂空 mask */
.cv-arrivals-viewport {
  position: relative;
  margin-inline: calc(var(--cv-stage-px) * -1);
}

.cv-arrivals-viewport::before,
.cv-arrivals-viewport::after {
  position: absolute;
  inset-block: 0;
  z-index: 2;
  inline-size: 2.75rem;
  pointer-events: none;
  opacity: 0;
  transition: opacity 160ms var(--cv-stage-ease);
  content: '';
}

.cv-arrivals-viewport::before {
  inset-inline-start: 0;
  background: linear-gradient(90deg, rgba(12, 16, 20, 0.88), transparent);
}

.cv-arrivals-viewport::after {
  inset-inline-end: 0;
  background: linear-gradient(270deg, rgba(12, 16, 20, 0.88), transparent);
}

.cv-arrivals-viewport--fade-left::before {
  opacity: 1;
}

.cv-arrivals-viewport--fade-right::after {
  opacity: 1;
}

.cv-arrivals-track {
  display: flex;
  gap: 0.875rem;
  overflow-x: auto;
  padding-inline: var(--cv-stage-px);
  padding-block: 0.25rem 0.5rem;
  scroll-padding-inline: var(--cv-stage-px);
  scroll-snap-type: x proximity;
  scrollbar-width: none;
}

.cv-arrivals-track--pair {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 26rem));
  overflow-x: visible;
}

.cv-arrivals-track::-webkit-scrollbar {
  display: none;
}

/* 1440 下完整放 4 张并露第 5 张边缘，1920 下完整放 5 张并露第 6 张半张提示可滑。 */
.cv-arrival-card {
  position: relative;
  flex: 0 0 clamp(14.5rem, 21.5%, 17.75rem);
  padding: 0;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 0.875rem;
  overflow: hidden;
  background: #171d22;
  color: var(--cv-stage-fg);
  text-align: start;
  scroll-snap-align: start;
  cursor: pointer;
  transition:
    transform 180ms var(--cv-stage-ease),
    border-color 180ms var(--cv-stage-ease);
}

.cv-arrival-card:hover,
.cv-arrival-card:focus-visible {
  outline: none;
  transform: translateY(-2px);
  border-color: rgba(255, 255, 255, 0.42);
}

.cv-arrival-card--active {
  border-color: rgba(127, 214, 200, 0.82);
  box-shadow: 0 0 0 1px rgba(127, 214, 200, 0.32);
}

.cv-arrival-card__media {
  position: relative;
  aspect-ratio: 16 / 9;
  inline-size: 100%;
  overflow: hidden;
  background: #171d22;
}

.cv-arrival-card__img {
  display: block;
  inline-size: 100%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 22%;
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
  padding-block-end: 2.25rem;
  background: linear-gradient(155deg, #1d242a 0%, #14191e 100%);
  color: rgba(127, 214, 200, 0.68);
}

.cv-arrival-card__count {
  position: absolute;
  inset-block-start: 0.5rem;
  inset-inline-end: 0.5rem;
  z-index: 2;
  padding: 0.125rem 0.48rem;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.82);
  color: #ffffff;
  font-size: 0.6875rem;
  font-weight: 600;
}

.cv-arrival-card__scrim {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, transparent 18%, rgba(9, 13, 16, 0.52) 52%, rgba(9, 13, 16, 0.94) 100%);
}

.cv-arrival-card__overlay {
  position: absolute;
  inset-inline: 0;
  inset-block-end: 0;
  z-index: 1;
  padding: 0.6rem 0.78rem 0.62rem;
}

/* 长片名最多两行省略，不向上盖满剧照主体 */
.cv-arrival-card__title {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: #ffffff;
  font-size: 0.875rem;
  font-weight: 600;
  line-height: 1.3;
  text-shadow: 0 1px 8px rgba(0, 0, 0, 0.68);
}

.cv-arrival-card__year {
  margin-inline-start: 0.42em;
  color: rgba(235, 242, 242, 0.76);
  font-size: 0.75rem;
  font-weight: 400;
  white-space: nowrap;
}

.cv-arrival-card__spec {
  margin-block-start: 0.15rem;
  overflow: hidden;
  color: rgba(235, 242, 242, 0.86);
  font-size: 0.72rem;
  line-height: 1.3;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 未连接三步引导卡片条：收在舞台内底部 */
.cv-onboard-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0.875rem;
}

.cv-onboard-card {
  display: flex;
  flex-direction: column;
  gap: 0.55rem;
  padding: 1rem 1.05rem;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 0.875rem;
  background: rgba(18, 24, 29, 0.92);
  color: var(--cv-stage-fg);
}

.cv-onboard-card__head {
  display: flex;
  align-items: center;
  gap: 0.55rem;
}

.cv-onboard-num {
  display: inline-grid;
  flex: 0 0 auto;
  inline-size: 1.5rem;
  block-size: 1.5rem;
  place-items: center;
  border: 1px solid rgba(127, 214, 200, 0.36);
  border-radius: 999px;
  background: rgba(127, 214, 200, 0.14);
  color: var(--cv-stage-tide);
  font-size: 0.75rem;
  font-weight: 700;
}

.cv-onboard-title {
  color: #ffffff;
  font-size: 0.9rem;
  font-weight: 600;
}

.cv-onboard-desc {
  margin: 0;
  color: var(--cv-stage-muted);
  font-size: 0.8125rem;
  line-height: 1.5;
}

/* 密钥单行置顶、操作按钮置下右对齐，桌面三栏与手机均不折断密钥 */
.cv-onboard-key {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 0.5rem;
  margin-block-start: auto;
  padding: 0.55rem 0.65rem 0.55rem 0.75rem;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 0.625rem;
  background: rgba(10, 14, 18, 0.84);
}

.cv-onboard-key__val {
  min-inline-size: 0;
  overflow: hidden;
  color: rgba(240, 247, 247, 0.92);
  font-size: 0.78rem;
  text-overflow: ellipsis;
  white-space: nowrap;
  user-select: all;
}

.cv-onboard-key__actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 0.35rem;
}

.cv-onboard-card__foot {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  margin-block-start: auto;
  padding-block-start: 0.25rem;
}

.cv-onboard-btn {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  padding: 0.3rem 0.65rem;
  border-radius: 0.5rem;
  font-size: 0.78rem;
  font-weight: 500;
  cursor: pointer;
}

.cv-onboard-btn--primary {
  border: 1px solid rgba(127, 214, 200, 0.42);
  background: rgba(127, 214, 200, 0.16);
  color: var(--cv-stage-tide);
}

.cv-onboard-btn--primary:disabled {
  opacity: 0.45;
  cursor: default;
}

.cv-onboard-btn--ghost {
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(255, 255, 255, 0.06);
  color: rgba(235, 242, 242, 0.9);
}

/* 舞台背景剧照切换短淡入 */
.cv-backdrop-fade-enter-active,
.cv-backdrop-fade-leave-active {
  transition: opacity 340ms var(--cv-stage-ease);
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

/* 平板与窄屏：上层清晰剧照铺上半部，大字落于其下压暗区域 */
@media (width <= 960px) {
  .cv-hide-sm {
    display: none;
  }

  .cv-onboard-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .cv-stage__backdrop {
    inset-block-end: auto;
    inline-size: 100%;
    block-size: 56%;
    opacity: 0.96;
    object-position: center 16%;
    mask-image: linear-gradient(180deg, black 0%, black 58%, transparent 100%);
  }

  /* 手机左上角补局部暗衬保护白色 Cirvel 字标，下方压暗保住大字清晰 */
  .cv-stage__scrim {
    background:
      radial-gradient(ellipse 56% 28% at 14% 7%, rgba(9, 13, 16, 0.72), transparent 76%),
      linear-gradient(
        180deg,
        rgba(9, 13, 16, 0.46) 0%,
        rgba(9, 13, 16, 0.06) 16%,
        rgba(9, 13, 16, 0.14) 32%,
        rgba(12, 16, 20, 0.8) 50%,
        rgba(12, 16, 20, 0.96) 64%,
        rgba(12, 16, 20, 0.98) 100%
      );
  }
}

/* 手机端：单行极简顶栏 + 上半部完整露出剧照人物 + 大字紧贴下方压暗区 + 零多余空黑 + 整排新片收在舞台内 */
@media (width <= 600px) {
  .cv-hero-wrap {
    --cv-stage-px: 1rem;
  }

  .cv-hide-xs {
    display: none;
  }

  .cv-stage {
    min-block-size: auto;
    padding: 0.875rem var(--cv-stage-px) 1.05rem;
    border-radius: 1.125rem;
  }

  .cv-stage--with-strip {
    min-block-size: auto;
  }

  .cv-stage__conn {
    max-inline-size: 100%;
    padding: 0.24rem 0.6rem;
    font-size: 0.74rem;
  }

  .cv-stage__conn-server {
    max-inline-size: 8.5rem;
  }

  /* 有剧照时顶部留出清晰画面视窗，让人物头身完整露出来，大字落在其下方的压暗区 */
  .cv-stage--has-backdrop .cv-stage__main {
    padding-block: clamp(7.25rem, 38vw, 9.75rem) 0.75rem;
  }

  .cv-stage:not(.cv-stage--has-backdrop) .cv-stage__main {
    padding-block: 1.35rem 0.9rem;
  }

  .cv-stage__eyebrow {
    margin-block-end: 0.45rem;
    font-size: 0.75rem;
  }

  .cv-stage__title {
    font-size: clamp(1.95rem, 8.4vw, 2.45rem);
  }

  .cv-stage__subline {
    margin-block-start: 0.55rem;
    font-size: 0.8125rem;
  }

  .cv-stage__meta-row {
    margin-block-start: 0.8rem;
  }

  .cv-stage__lower {
    margin-block-start: 0.35rem;
    gap: 0.5rem;
  }

  .cv-arrivals-viewport::before,
  .cv-arrivals-viewport::after {
    display: none;
  }

  .cv-arrivals-track {
    gap: 0.6875rem;
  }

  .cv-arrivals-track--pair {
    display: flex;
    overflow-x: auto;
  }

  /* 手机端一张占 68%，右侧自然露出下一张并一直滑到舞台边缘 */
  .cv-arrival-card {
    flex: 0 0 68%;
  }

  /* 手机窄屏不叠背景圆环，避免压住「入库与删片自动同步」两行大字 */
  .cv-stage__emblem {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .cv-stage__copy,
  .cv-stage__lower {
    opacity: 1;
    transform: none;
    transition: none;
  }

  .cv-backdrop-fade-enter-active,
  .cv-backdrop-fade-leave-active,
  .cv-arrival-card,
  .cv-arrival-card__img,
  .cv-stage__pending-pill,
  .cv-stage__retry-pill {
    transition: none;
  }

  .cv-spin {
    animation: none;
  }
}
</style>

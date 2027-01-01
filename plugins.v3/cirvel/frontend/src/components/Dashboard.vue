<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import fallbackStageStillUrl from '@/assets/still.webp'
import PosterCollage from '@/components/PosterCollage.vue'
import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import { buildDashboardViewModel, type DashboardArrivalSlide } from '@/data/dashboardModel'
import { buildCollageKey, ensureSentencePeriod, formatBytes } from '@/data/formatters'
import { useHostBridge } from '@/data/hostBridge'
import { useCirvelStatus } from '@/data/useCirvelState'
import type { HostPluginApi, HostPluginSdk } from '@/types/cirvel'

import '@/styles/layout.css'

const AUTOPLAY_INTERVAL = 8000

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
const {
  snapshot,
  decisionItems,
  activeDecisionCount,
  isLoading,
  isError,
  errorMessage,
  refreshing,
  refresh,
  silentPoll,
} = useCirvelStatus(bridge.getApi, bridge.getPluginId, bridge.getToast)

let refreshTimer: ReturnType<typeof setInterval> | undefined
const stopRefreshTimer = () => {
  if (refreshTimer) {
    clearInterval(refreshTimer)
    refreshTimer = undefined
  }
}

watch(
  [() => props.allowRefresh, () => props.config?.attrs?.refresh],
  ([allowed, seconds]) => {
    stopRefreshTimer()
    const sec = typeof seconds === 'number' && Number.isFinite(seconds) ? seconds : 0
    if (allowed && sec > 0) refreshTimer = setInterval(() => void silentPoll(), sec * 1000)
  },
  { immediate: true },
)

const vm = computed(() =>
  buildDashboardViewModel(snapshot.value, decisionItems.value, activeDecisionCount.value, isError.value),
)
const canNavigate = computed(() => snapshot.value.sidebarNavEnabled && !isLoading.value && !isError.value)

function openMainPage() {
  if (canNavigate.value) void bridge.openAppPage('main')
}

const activeIndex = ref(0)
const isHovered = ref(false)
const isFocusWithin = ref(false)
const touchStartX = ref<number | null>(null)
const failedBackdrop = ref<Record<string, 'fallback' | 'broken'>>({})
const exhaustedCollages = ref<Record<string, boolean>>({})
let pointerActivating = false
let autoplayTimer: ReturnType<typeof setInterval> | undefined

const slides = computed(() => vm.value.slides)
watch(
  () => slides.value.length,
  len => {
    if (activeIndex.value >= len) activeIndex.value = 0
  },
)

const activeSlide = computed<DashboardArrivalSlide | null>(() => slides.value[activeIndex.value] ?? null)

function hasSlideCollage(slide: DashboardArrivalSlide): boolean {
  return Boolean(
    slide.collagePosters?.length && !exhaustedCollages.value[buildCollageKey(slide.id, slide.collagePosters)],
  )
}

function markCollageExhausted(slide: DashboardArrivalSlide) {
  const key = buildCollageKey(slide.id, slide.collagePosters)
  if (!exhaustedCollages.value[key]) exhaustedCollages.value = { ...exhaustedCollages.value, [key]: true }
}

function resolveSlideSrc(slide: DashboardArrivalSlide): string | undefined {
  const st = failedBackdrop.value[slide.id]
  if (st === 'broken') return undefined
  return st === 'fallback' ? slide.backdropFallbackUrl : slide.backdropUrl || slide.backdropFallbackUrl
}

function onBackdropError(slide: DashboardArrivalSlide) {
  const cur = failedBackdrop.value[slide.id]
  failedBackdrop.value = {
    ...failedBackdrop.value,
    [slide.id]:
      !cur && slide.backdropFallbackUrl && slide.backdropFallbackUrl !== slide.backdropUrl ? 'fallback' : 'broken',
  }
}

const alwaysShowStatusPill = computed(
  () =>
    !snapshot.value.connection.connected ||
    !snapshot.value.enabled ||
    isError.value ||
    activeDecisionCount.value > 0 ||
    slides.value.length === 0,
)

const topStatusText = computed(() => {
  if (isError.value || !snapshot.value.enabled || !snapshot.value.connection.connected) return vm.value.badge.label
  if (activeDecisionCount.value > 0) return vm.value.badge.label
  return activeSlide.value ? vm.value.serverLabel : '已连接'
})

const standbyHeadline = computed(() => {
  if (vm.value.primaryNotice) return vm.value.primaryNotice.text
  if (snapshot.value.stats.totalFreedBytes > 0) {
    return `累计已腾出 ${formatBytes(snapshot.value.stats.totalFreedBytes)}`
  }
  return 'Cirvel 联动已就绪'
})

const standbyMeta = computed(() => {
  const parts = [vm.value.serverLabel]
  if (vm.value.lastContactText) parts.push(vm.value.lastContactText)
  return parts.filter(Boolean).join(' · ')
})

function showPrev() {
  if (slides.value.length < 2) return
  activeIndex.value = (activeIndex.value - 1 + slides.value.length) % slides.value.length
}

function showNext() {
  if (slides.value.length < 2) return
  activeIndex.value = (activeIndex.value + 1) % slides.value.length
}

function handlePointerDown() {
  pointerActivating = true
  isFocusWithin.value = false
}

function handlePointerRelease() {
  pointerActivating = false
}

function handleKeyDown() {
  pointerActivating = false
}

function releaseControlPointerFocus(ev: MouseEvent) {
  if (pointerActivating || ev.detail > 0) {
    pointerActivating = false
    isFocusWithin.value = false
    ;(ev.currentTarget as HTMLElement | null)?.blur?.()
  }
}

function handlePrevClick(ev: MouseEvent) {
  releaseControlPointerFocus(ev)
  showPrev()
}

function handleNextClick(ev: MouseEvent) {
  releaseControlPointerFocus(ev)
  showNext()
}

function handleSelectSlide(idx: number, ev: MouseEvent) {
  releaseControlPointerFocus(ev)
  activeIndex.value = idx
}

function handleTouchStart(ev: TouchEvent) {
  pointerActivating = true
  isFocusWithin.value = false
  touchStartX.value = ev.changedTouches[0]?.clientX ?? null
}

function handleTouchEnd(ev: TouchEvent) {
  pointerActivating = false
  if (touchStartX.value === null) return
  const dx = (ev.changedTouches[0]?.clientX ?? touchStartX.value) - touchStartX.value
  touchStartX.value = null
  if (Math.abs(dx) < 48) return
  if (dx > 0) showPrev()
  else showNext()
}

function handleTouchCancel() {
  pointerActivating = false
  touchStartX.value = null
}

function matchesFocusVisible(el: Element | null): boolean {
  if (!el || typeof el.matches !== 'function') return false
  try {
    return el.matches(':focus-visible')
  } catch {
    return false
  }
}

function hasFocusVisibleInCard(card: HTMLElement | null): boolean {
  if (!card) return false
  if (matchesFocusVisible(card)) return true
  if (typeof card.querySelector !== 'function') return false
  try {
    return Boolean(card.querySelector(':focus-visible'))
  } catch {
    return false
  }
}

function handleFocusIn(ev: FocusEvent) {
  if (!pointerActivating && matchesFocusVisible(ev.target as HTMLElement | null)) {
    isFocusWithin.value = true
  }
  pointerActivating = false
}

function handleMouseLeave(ev: Event) {
  isHovered.value = false
  if (!hasFocusVisibleInCard(ev.currentTarget as HTMLElement | null)) isFocusWithin.value = false
}

function handleFocusOut(ev: FocusEvent) {
  const card = ev.currentTarget as HTMLElement | null
  const next = ev.relatedTarget as Node | null
  if (card && next && card.contains(next)) return
  isFocusWithin.value = false
}

function clearAmbientHover() {
  isHovered.value = false
}

function handleVisibilityChange() {
  if (typeof document !== 'undefined' && document.hidden) {
    isHovered.value = false
  }
}

function stopAutoplay() {
  if (autoplayTimer) {
    clearInterval(autoplayTimer)
    autoplayTimer = undefined
  }
}

function startAutoplay() {
  stopAutoplay()
  if (typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
  if (slides.value.length < 2) return
  autoplayTimer = setInterval(() => {
    if (!isHovered.value && !isFocusWithin.value) showNext()
  }, AUTOPLAY_INTERVAL)
}

watch(
  () => [slides.value.length, activeIndex.value],
  () => startAutoplay(),
)
onMounted(() => {
  startAutoplay()
  if (typeof document !== 'undefined') {
    document.documentElement?.addEventListener('mouseleave', clearAmbientHover)
    document.documentElement?.addEventListener('pointerleave', clearAmbientHover)
    document.addEventListener('visibilitychange', handleVisibilityChange)
  }
  if (typeof window !== 'undefined') {
    window.addEventListener('blur', clearAmbientHover)
  }
})
onBeforeUnmount(() => {
  stopRefreshTimer()
  stopAutoplay()
  if (typeof document !== 'undefined') {
    document.documentElement?.removeEventListener('mouseleave', clearAmbientHover)
    document.documentElement?.removeEventListener('pointerleave', clearAmbientHover)
    document.removeEventListener('visibilitychange', handleVisibilityChange)
  }
  if (typeof window !== 'undefined') {
    window.removeEventListener('blur', clearAmbientHover)
  }
})
</script>

<template>
  <VCard
    :data-glass-optical-mode="!isLoading ? 'excluded' : undefined"
    class="cv-dashboard-card dashboard-grid-adaptive-size dashboard-grid-fill dashboard-grid-no-drag"
    :class="{
      'cv-dashboard-card--clickable': canNavigate,
    }"
    :role="canNavigate ? 'link' : undefined"
    :tabindex="canNavigate ? '0' : undefined"
    :aria-label="canNavigate ? '打开 Cirvel 状态页' : undefined"
    @pointerdown="handlePointerDown"
    @pointerup="handlePointerRelease"
    @pointercancel="handlePointerRelease"
    @mousedown="handlePointerDown"
    @mouseup="handlePointerRelease"
    @mouseenter="isHovered = true"
    @mouseleave="handleMouseLeave"
    @pointerleave="handleMouseLeave"
    @focusin="handleFocusIn"
    @focusout="handleFocusOut"
    @touchstart.passive="handleTouchStart"
    @touchend.passive="handleTouchEnd"
    @touchcancel.passive="handleTouchCancel"
    @click="openMainPage"
    @keydown="handleKeyDown"
    @keydown.enter.self.prevent="openMainPage"
    @keydown.space.self.prevent="openMainPage"
  >
    <VSkeletonLoader v-if="isLoading" type="image" class="cv-cinema-skeleton" />

    <template v-else>
      <VWindow v-if="slides.length > 0" v-model="activeIndex" class="cv-cinema-window" :touch="false">
        <VWindowItem v-for="slide in slides" :key="slide.id" class="cv-cinema-slide">
          <div class="cv-cinema-bg" aria-hidden="true">
            <PosterCollage
              v-if="hasSlideCollage(slide)"
              :posters="slide.collagePosters!"
              @exhausted="markCollageExhausted(slide)"
            />
            <img
              v-else
              :src="resolveSlideSrc(slide) || fallbackStageStillUrl"
              alt=""
              class="cv-cinema-image"
              :class="{ 'cv-cinema-image--fallback': !resolveSlideSrc(slide) }"
              @error="resolveSlideSrc(slide) && onBackdropError(slide)"
            />
          </div>
        </VWindowItem>
      </VWindow>
      <div v-else class="cv-cinema-bg" aria-hidden="true">
        <img :src="fallbackStageStillUrl" alt="" class="cv-cinema-image cv-cinema-image--fallback" />
      </div>

      <div class="cv-cinema-shade" aria-hidden="true" />

      <header class="cv-cinema-topbar">
        <div class="cv-cinema-pill cv-cinema-pill--brand">
          <CirvelMark :size="20" />
          <CirvelWordmark :height="11" tone="light" />
        </div>

        <div
          class="cv-cinema-pill cv-cinema-pill--status cv-num"
          :class="[`cv-cinema-pill--${vm.badge.tone}`, { 'cv-cinema-pill--pinned': alwaysShowStatusPill }]"
        >
          <span class="cv-cinema-dot" :class="`cv-cinema-dot--${vm.badge.tone}`" aria-hidden="true" />
          <span class="text-truncate">{{ topStatusText }}</span>
        </div>
      </header>

      <div v-if="isError" class="cv-cinema-content" role="alert">
        <h2 class="cv-cinema-title">暂时无法读取插件状态</h2>
        <p class="cv-cinema-overview">
          {{ ensureSentencePeriod(errorMessage || '插件服务可能正在重启，或者网络连接暂时中断') }}
        </p>
        <button
          v-if="props.allowRefresh"
          type="button"
          class="cv-cinema-retry-btn mt-3"
          :disabled="refreshing"
          @click.stop="refresh"
        >
          <VIcon icon="mdi-refresh" size="15" />
          <span>重试</span>
        </button>
      </div>

      <div v-else-if="!snapshot.enabled" class="cv-cinema-content">
        <h2 class="cv-cinema-title">Cirvel 插件已停用</h2>
        <p class="cv-cinema-overview">启用后自动恢复 Plex 入库同步、删片联动清理与消息通知。</p>
      </div>

      <div v-else-if="!snapshot.connection.connected" class="cv-cinema-content">
        <h2 class="cv-cinema-title">连上 Cirvel 开启双向联动</h2>
        <div class="cv-cinema-meta cv-num">{{ vm.disconnectedHint }}</div>
        <p class="cv-cinema-overview">
          将插件密钥填入 Cirvel 面板的「MoviePilot」页，整理入库、订阅进度与删片清理就会自动同步。
        </p>
      </div>

      <div v-else-if="activeSlide" class="cv-cinema-content">
        <h2 class="cv-cinema-title">{{ activeSlide.title }}</h2>
        <div v-if="activeSlide.meta" class="cv-cinema-meta cv-num">{{ activeSlide.meta }}</div>
        <p class="cv-cinema-overview cv-num">{{ activeSlide.overview }}</p>
      </div>

      <div v-else class="cv-cinema-content">
        <h2 class="cv-cinema-title cv-num">{{ standbyHeadline }}</h2>
        <div v-if="standbyMeta" class="cv-cinema-meta cv-num">{{ standbyMeta }}</div>
        <p class="cv-cinema-overview">{{ vm.standbyNote }}</p>
      </div>

      <template v-if="slides.length > 1">
        <button
          type="button"
          class="cv-cinema-arrow cv-cinema-arrow--prev"
          aria-label="上一部入库影片"
          @click.stop="handlePrevClick"
        >
          <VIcon icon="mdi-chevron-left" size="22" />
        </button>

        <div class="cv-cinema-pagination" role="tablist" aria-label="切换最近入库影片" @click.stop>
          <button
            v-for="(slide, idx) in slides"
            :key="slide.id"
            type="button"
            class="cv-cinema-page"
            :class="{ 'is-active': activeIndex === idx }"
            :aria-label="`第 ${idx + 1} 部入库影片 ${slide.title}`"
            :aria-current="activeIndex === idx ? 'true' : undefined"
            @click.stop="handleSelectSlide(idx, $event)"
          />
        </div>

        <button
          type="button"
          class="cv-cinema-arrow cv-cinema-arrow--next"
          aria-label="下一部入库影片"
          @click.stop="handleNextClick"
        >
          <VIcon icon="mdi-chevron-right" size="22" />
        </button>
      </template>
    </template>
  </VCard>
</template>

<style scoped>
/* 与宿主 MediaRecommend.vue 严格 1:1 对齐几何参数（桌面 2:1 + min-block-size:0，窄屏 <=740px 28.75rem，正文距底 4.8rem 距左 1.9rem）。 */
.cv-dashboard-card {
  position: relative;
  overflow: hidden;
  aspect-ratio: 2 / 1;
  block-size: auto;
  min-block-size: 0;
  min-inline-size: 0;
  padding: 0;
  background: rgb(8, 18, 28) !important;
  color: #ffffff;
  color-scheme: dark;
  isolation: isolate;
}
.cv-dashboard-card--clickable {
  cursor: pointer;
}
.cv-dashboard-card--clickable:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.85);
  outline-offset: 2px;
}

.cv-cinema-skeleton,
.cv-cinema-window,
.cv-cinema-slide,
.cv-cinema-bg {
  inline-size: 100%;
  block-size: 100%;
}
.cv-cinema-window,
.cv-cinema-bg {
  position: absolute;
  inset: 0;
  background: rgb(8, 18, 28);
}

.cv-cinema-image {
  display: block;
  inline-size: 100%;
  block-size: 100%;
  object-fit: cover;
  object-position: center top;
}
/* 兜底剧照同样 100% 全画幅铺满不留左侧黑边，水平镜像将人物置于右侧避开左下标题。 */
.cv-cinema-image--fallback {
  object-position: center 36%;
  transform: scale(-1.08, 1.14);
}

.cv-cinema-shade {
  position: absolute;
  inset: 0;
  z-index: 1;
  background:
    linear-gradient(180deg, rgba(3, 8, 14, 0.08) 0%, rgba(5, 12, 19, 0.04) 42%, rgba(5, 14, 22, 0.74) 100%),
    linear-gradient(90deg, rgba(5, 14, 22, 0.46) 0%, rgba(5, 14, 22, 0.14) 48%, transparent 70%);
  pointer-events: none;
}

.cv-cinema-topbar {
  position: absolute;
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  inset-block-start: 1.25rem;
  inset-inline: 1.4rem;
  pointer-events: none;
}
.cv-cinema-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  padding: 0.5rem 0.85rem;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 999px;
  background: rgba(8, 18, 28, 0.56);
  backdrop-filter: blur(10px);
  color: #ffffff;
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 600;
  line-height: 1.25;
}
.cv-cinema-pill--status {
  max-inline-size: min(20rem, 52vw);
  font-size: var(--mp-text-caption, 0.75rem);
}
.cv-cinema-pill--warning {
  border-color: rgba(245, 179, 66, 0.38);
  background: rgba(34, 24, 10, 0.72);
  color: #fbd38d;
}
.cv-cinema-pill--error {
  border-color: rgba(240, 112, 106, 0.42);
  background: rgba(38, 14, 14, 0.74);
  color: #feb2b2;
}

.cv-cinema-dot {
  inline-size: 0.4375rem;
  block-size: 0.4375rem;
  flex: 0 0 auto;
  border-radius: 999px;
}
.cv-cinema-dot--success {
  background: #7fd6c8;
  box-shadow: 0 0 8px rgba(127, 214, 200, 0.65);
}
.cv-cinema-dot--warning {
  background: #f5b342;
}
.cv-cinema-dot--error {
  background: #f0706a;
}
.cv-cinema-dot--neutral {
  background: rgba(210, 220, 224, 0.5);
}

.cv-cinema-content {
  position: absolute;
  z-index: 2;
  max-inline-size: min(40rem, 58%);
  inset-block-end: 4.8rem;
  inset-inline-start: 1.9rem;
}
.cv-cinema-title {
  margin: 0;
  color: var(--mp-on-media, #ffffff);
  font-size: clamp(var(--mp-text-display, 1.5rem), 2.5vw, var(--mp-text-hero, 2.25rem));
  font-weight: 600;
  letter-spacing: 0;
  line-height: 1.15;
  text-shadow:
    0 3px 20px rgba(0, 0, 0, 0.82),
    0 1px 2px rgba(0, 0, 0, 0.72);
}
.cv-cinema-meta {
  margin-block-start: 0.55rem;
  color: var(--mp-on-media-muted, rgba(232, 240, 242, 0.84));
  font-size: var(--mp-text-body, 0.875rem);
  line-height: 1.4;
}
.cv-cinema-overview {
  display: -webkit-box;
  overflow: hidden;
  margin: 0.75rem 0 0;
  color: var(--mp-on-media-muted, rgba(232, 240, 242, 0.82));
  font-size: var(--mp-text-body, 0.875rem);
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-height: 1.65;
  text-overflow: ellipsis;
}

.cv-cinema-retry-btn {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  appearance: none;
  padding: 0.36rem 0.85rem;
  border: 1px solid rgba(127, 214, 200, 0.48);
  border-radius: 999px;
  background: rgba(18, 38, 38, 0.88);
  color: #8ee2d4;
  font-family: inherit;
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 600;
  cursor: pointer;
}

.cv-cinema-arrow {
  position: absolute;
  z-index: 3;
  display: inline-grid;
  place-items: center;
  appearance: none;
  inline-size: 2.5rem;
  block-size: 2.5rem;
  inset-block-end: 1.15rem;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 999px;
  background: rgba(8, 18, 28, 0.52);
  color: #ffffff;
  cursor: pointer;
  transition:
    opacity 0.2s ease,
    transform 0.2s ease,
    background-color 0.2s ease;
}
.cv-cinema-arrow :deep(.v-icon) {
  color: currentColor;
}
.cv-cinema-arrow:hover {
  background: rgba(16, 28, 40, 0.82);
}
.cv-cinema-arrow:focus {
  outline: none;
}
.cv-cinema-arrow:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.85);
  outline-offset: 2px;
}
.cv-cinema-arrow--prev {
  inset-inline-start: 1.4rem;
}
.cv-cinema-arrow--next {
  inset-inline-end: 1.4rem;
}

.cv-cinema-pagination {
  position: absolute;
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  inset-block-end: 1.8rem;
  inset-inline: 25%;
}
.cv-cinema-page {
  overflow: hidden;
  appearance: none;
  border: 0;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.24);
  block-size: 0.25rem;
  inline-size: 3.375rem;
  padding: 0;
  cursor: pointer;
  transition:
    background-color 0.2s ease,
    inline-size 0.2s ease;
}
.cv-cinema-page.is-active {
  background: rgb(var(--v-theme-primary));
  inline-size: 4.5rem;
}
.cv-cinema-page:focus {
  outline: none;
}
.cv-cinema-page:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.85);
  outline-offset: 2px;
}

@media (min-width: 741px) and (hover: hover) {
  .cv-cinema-pill--status:not(.cv-cinema-pill--pinned),
  .cv-cinema-arrow {
    opacity: 0;
    pointer-events: none;
    transition:
      opacity 0.2s ease,
      transform 0.2s ease;
  }
  .cv-cinema-pill--status:not(.cv-cinema-pill--pinned) {
    transform: translateY(-4px);
  }
  .cv-cinema-arrow--prev {
    transform: translateX(-4px);
  }
  .cv-cinema-arrow--next {
    transform: translateX(4px);
  }
  .cv-dashboard-card:hover .cv-cinema-pill--status,
  .cv-dashboard-card:focus-within .cv-cinema-pill--status,
  .cv-dashboard-card:hover .cv-cinema-arrow,
  .cv-dashboard-card:focus-within .cv-cinema-arrow {
    opacity: 1;
    transform: none;
  }
  .cv-dashboard-card:hover .cv-cinema-arrow,
  .cv-dashboard-card:focus-within .cv-cinema-arrow {
    pointer-events: auto;
  }
}

@media (max-width: 740px) {
  .cv-dashboard-card {
    aspect-ratio: auto;
    inline-size: 100%;
    max-inline-size: 100%;
    min-inline-size: 0;
    min-block-size: 28.75rem;
  }
  .cv-cinema-image--fallback {
    object-position: 28% 36%;
  }
  .cv-cinema-topbar {
    inset-block-start: 0.85rem;
    inset-inline: 0.85rem;
  }
  .cv-cinema-content {
    max-inline-size: calc(100% - 1.7rem);
    inset-block-end: 4.4rem;
    inset-inline: 0.85rem;
  }
  .cv-cinema-title {
    font-size: var(--mp-text-display, 1.5rem);
  }
  .cv-cinema-overview {
    font-size: var(--mp-text-subbody, 0.8125rem);
    -webkit-line-clamp: 2;
    line-height: 1.5;
  }
  .cv-cinema-arrow {
    display: none;
  }
  .cv-cinema-pagination {
    gap: 0.3rem;
    inset-block-end: 1.75rem;
    inset-inline: 22%;
  }
  .cv-cinema-page {
    inline-size: 1.375rem;
  }
  .cv-cinema-page.is-active {
    inline-size: 2rem;
  }
}

@media (prefers-reduced-motion: reduce) {
  .cv-cinema-pill--status,
  .cv-cinema-arrow,
  .cv-cinema-page {
    transition: none;
  }
}
</style>

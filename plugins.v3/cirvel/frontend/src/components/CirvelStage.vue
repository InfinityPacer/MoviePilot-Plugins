<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import fallbackStageStillUrl from '@/assets/still.webp'
import NewArrivalsStrip from '@/components/NewArrivalsStrip.vue'
import OnboardingGuide from '@/components/OnboardingGuide.vue'
import PosterCollage from '@/components/PosterCollage.vue'
import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import { buildCollageKey, formatLastMessageText } from '@/data/formatters'
import { buildStageHeadline, buildStageSubline, resolveConnectionState } from '@/data/stageModel'
import type { CirvelHeroStats, NewArrivalItem } from '@/types/cirvel'

const props = withDefaults(
  defineProps<{
    compact?: boolean
    enabled?: boolean
    connected: boolean
    lastMessageRelative?: string
    serverName?: string
    pluginKey?: string
    stats: CirvelHeroStats
    newArrivals: NewArrivalItem[]
    pendingDecisionCount: number
    showBrand?: boolean
    showSettingsEntry?: boolean
    openLabel?: string
    hidePendingPill?: boolean
    allowRefresh?: boolean
    loading?: boolean
    error?: boolean
    errorMessage?: string | null
    refreshing?: boolean
  }>(),
  {
    compact: false,
    enabled: true,
    lastMessageRelative: undefined,
    serverName: undefined,
    pluginKey: '',
    showBrand: true,
    showSettingsEntry: true,
    openLabel: '进入',
    hidePendingPill: false,
    allowRefresh: true,
    loading: false,
    error: false,
    errorMessage: null,
    refreshing: false,
  },
)

const emit = defineEmits<{ open: []; refresh: []; jumpToPending: []; openSettings: []; copyFailed: [] }>()

const activeArrivalId = ref<string | null>(null)
const failedUrls = ref<Record<string, 'fallback' | 'broken'>>({})
const exhaustedCollages = ref<Record<string, boolean>>({})
const collageLeadSrc = ref<string | undefined>(undefined)
const entered = ref(props.compact)
const animProgress = ref(1)
const displayedSrc = ref<string | undefined>(undefined)
const displayedKey = ref('none:empty')
let animRaf: number | undefined
let hasPlayedIntro = false
let loadSeq = 0

function runCountUpOnce() {
  if (props.compact || hasPlayedIntro) {
    animProgress.value = 1
    entered.value = true
    return
  }
  hasPlayedIntro = true
  const reduced = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  if (reduced || typeof requestAnimationFrame === 'undefined') {
    animProgress.value = 1
    entered.value = true
    return
  }
  entered.value = true
  animProgress.value = 0
  const start = performance.now()
  const step = (now: number) => {
    const t = Math.min(1, (now - start) / 520)
    animProgress.value = 1 - (1 - t) ** 3
    animRaf = t < 1 ? requestAnimationFrame(step) : undefined
  }
  animRaf = requestAnimationFrame(step)
}

onMounted(() => !props.loading && runCountUpOnce())
onBeforeUnmount(() => animRaf !== undefined && cancelAnimationFrame(animRaf))
watch(
  () => props.loading,
  loading => !loading && runCountUpOnce(),
)

const visibleArrivals = computed(() => props.newArrivals.slice(0, 12))
const latestArrival = computed(() => visibleArrivals.value[0] ?? null)
const showArrivalsStrip = computed(
  () => !props.compact && props.connected && !props.loading && !props.error && visibleArrivals.value.length > 0,
)
const showOnboardingStrip = computed(() => !props.compact && !props.connected && !props.loading && !props.error)
const isIdleHeadline = computed(
  () =>
    props.connected &&
    !props.loading &&
    !props.error &&
    props.stats.weekAddedTitles <= 0 &&
    props.stats.weekFreedBytes <= 0,
)
const isIdleStage = computed(() => !props.compact && visibleArrivals.value.length === 0 && isIdleHeadline.value)
const activeArrival = computed(() =>
  !visibleArrivals.value.length
    ? null
    : (!props.compact && visibleArrivals.value.find(i => i.id === activeArrivalId.value)) || visibleArrivals.value[0],
)

const pickSrc = (item: NewArrivalItem | null) =>
  !item
    ? { primary: undefined, fallback: undefined }
    : props.compact
      ? {
          primary: item.cardBackdropUrl || item.stageBackdropUrl,
          fallback: item.cardBackdropFallbackUrl || item.stageBackdropFallbackUrl,
        }
      : { primary: item.stageBackdropUrl, fallback: item.stageBackdropFallbackUrl }

const activeStageSrc = computed(() => {
  const item = activeArrival.value
  if (!item) return undefined
  const st = failedUrls.value[item.id]
  if (st === 'broken') return undefined
  const { primary, fallback } = pickSrc(item)
  return st === 'fallback' ? fallback : primary || fallback
})

function handleImgError(item: NewArrivalItem | null) {
  if (!item) return
  const { primary, fallback } = pickSrc(item)
  const cur = failedUrls.value[item.id]
  failedUrls.value = {
    ...failedUrls.value,
    [item.id]: !cur && fallback && fallback !== primary ? 'fallback' : 'broken',
  }
}

watch(
  [() => props.connected, () => props.error, activeStageSrc],
  ([connected, error, src]) => {
    loadSeq += 1
    const seq = loadSeq
    if (!connected || error || !src) {
      displayedSrc.value = undefined
      displayedKey.value = 'none:empty'
      return
    }
    const key = `${activeArrival.value?.id ?? 'none'}:${src}`
    if (src === displayedSrc.value || props.compact || typeof Image === 'undefined') {
      displayedSrc.value = src
      displayedKey.value = key
      return
    }
    const loader = new Image()
    const commit = () => {
      if (seq !== loadSeq) return
      displayedSrc.value = src
      displayedKey.value = key
    }
    loader.onload = () => (typeof loader.decode === 'function' ? loader.decode().then(commit, commit) : commit())
    loader.onerror = () => seq === loadSeq && handleImgError(activeArrival.value)
    loader.src = src
    if (loader.complete && loader.naturalWidth > 0) commit()
  },
  { immediate: true },
)

function markCollageExhausted(item: NewArrivalItem | null) {
  if (!item) return
  const key = buildCollageKey(item.id, item.collagePosters)
  if (!exhaustedCollages.value[key]) exhaustedCollages.value = { ...exhaustedCollages.value, [key]: true }
}

const isCollageActive = computed(() => {
  const item = activeArrival.value
  if (!props.connected || props.error || !item?.collagePosters?.length) return false
  return !exhaustedCollages.value[buildCollageKey(item.id, item.collagePosters)]
})

const hasRealStageBackdrop = computed(
  () => props.connected && !props.error && (isCollageActive.value || Boolean(displayedSrc.value)),
)
const activeBgSrc = computed(() => (hasRealStageBackdrop.value ? displayedSrc.value : fallbackStageStillUrl))
const activeBgKey = computed(() => (hasRealStageBackdrop.value ? displayedKey.value : 'fallback:still'))
const ambientBgSrc = computed(() => {
  if (isCollageActive.value) {
    return collageLeadSrc.value || activeArrival.value?.collagePosters?.[0]?.primary || fallbackStageStillUrl
  }
  return activeBgSrc.value
})
const ambientBgKey = computed(() =>
  isCollageActive.value ? `collage:${activeArrival.value?.id ?? 'none'}:${ambientBgSrc.value}` : activeBgKey.value,
)
const isFallbackBackdrop = computed(() => !hasRealStageBackdrop.value)
const connState = computed(() => resolveConnectionState(props.enabled, props.connected))
const canOpen = computed(() => props.compact && Boolean(props.openLabel))
const showConnDetails = computed(() => !props.compact || !props.showBrand)
const normalizedServerName = computed(() => props.serverName?.trim() || undefined)
const headerShowsServerName = computed(
  () => showConnDetails.value && props.enabled && props.connected && Boolean(normalizedServerName.value),
)
const lastMsgText = computed(() => formatLastMessageText(props.lastMessageRelative))
const headline = computed(() =>
  buildStageHeadline({
    connected: props.connected,
    error: props.error,
    stats: props.stats,
    animProgress: props.compact ? 1 : animProgress.value,
  }),
)
const subline = computed(() =>
  buildStageSubline({
    connected: props.connected,
    error: props.error,
    errorMessage: props.errorMessage,
    stats: props.stats,
    serverName: headerShowsServerName.value ? undefined : normalizedServerName.value,
    compact: props.compact,
  }),
)
const visibleLines = computed(() => (props.error && props.compact ? [headline.value.lines[0]] : headline.value.lines))
</script>

<template>
  <section
    class="cv-stage-wrap"
    :class="{ 'cv-stage-wrap--entered': entered, 'cv-stage-wrap--compact': compact }"
    aria-label="Cirvel 影院舞台"
  >
    <div
      class="cv-stage"
      :class="{
        'cv-stage--full': !compact,
        'cv-stage--idle': isIdleStage,
        'cv-stage--idle-headline': isIdleHeadline,
        'cv-stage--compact': compact,
        'cv-stage--dialog': compact && !showBrand,
        'cv-stage--fallback-backdrop': isFallbackBackdrop,
        'cv-stage--with-strip': showArrivalsStrip || showOnboardingStrip,
      }"
      :data-layout-size-source="compact ? '' : undefined"
    >
      <div class="cv-stage__bg" aria-hidden="true">
        <Transition name="cv-fade">
          <img
            :key="`amb:${ambientBgKey}`"
            :src="ambientBgSrc"
            alt=""
            class="cv-stage__ambient"
            :class="{ 'cv-stage__ambient--fallback': isFallbackBackdrop }"
          />
        </Transition>
        <Transition name="cv-fade">
          <PosterCollage
            v-if="isCollageActive && activeArrival"
            :key="`fg:collage:${activeArrival.id}`"
            :posters="activeArrival.collagePosters!"
            class="cv-stage__backdrop cv-stage__backdrop--collage"
            @lead-src="collageLeadSrc = $event"
            @exhausted="markCollageExhausted(activeArrival)"
          />
          <img
            v-else
            :key="`fg:${activeBgKey}`"
            :src="activeBgSrc"
            alt=""
            class="cv-stage__backdrop"
            :class="{ 'cv-stage__backdrop--fallback': isFallbackBackdrop }"
            @error="!isFallbackBackdrop && handleImgError(activeArrival)"
          />
        </Transition>
        <div class="cv-stage__scrim" />
      </div>

      <header class="d-flex align-center justify-space-between ga-3 cv-min-0">
        <div v-if="showBrand" class="d-flex align-center ga-2 flex-shrink-0">
          <CirvelMark :size="compact ? 24 : 30" />
          <CirvelWordmark :height="compact ? 13 : 16" tone="light" />
        </div>

        <div
          class="d-flex align-center ga-2 cv-min-0"
          :class="showBrand ? 'justify-end' : 'flex-grow-1 justify-space-between'"
        >
          <div v-if="!loading && !error" class="cv-stage__conn" :aria-label="connState.ariaLabel">
            <span class="d-inline-flex align-center ga-2 cv-no-shrink">
              <span class="cv-dot" :class="`cv-dot--${connState.dotTone}`" aria-hidden="true" />
              <span class="text-white font-weight-medium">{{ connState.label }}</span>
            </span>
            <template v-if="showConnDetails && !enabled && showSettingsEntry">
              <span class="cv-sep" aria-hidden="true">·</span>
              <button type="button" class="cv-conn-btn" @click.stop="emit('openSettings')">去设置</button>
            </template>
            <template v-else-if="headerShowsServerName">
              <span class="cv-sep" aria-hidden="true">·</span>
              <span class="cv-conn-server text-truncate" :title="normalizedServerName">{{ normalizedServerName }}</span>
            </template>
            <template v-if="showConnDetails && enabled && connected && lastMsgText">
              <span class="cv-sep cv-hide-sm" aria-hidden="true">·</span>
              <span class="cv-conn-time cv-num cv-no-shrink cv-hide-sm">{{ lastMsgText }}</span>
            </template>
          </div>

          <button
            v-if="canOpen"
            type="button"
            class="cv-stage-btn cv-open-btn"
            aria-label="打开 Cirvel 整页"
            @click="emit('open')"
          >
            <span class="cv-open-label">{{ openLabel }}</span>
            <VIcon icon="mdi-chevron-right" size="15" aria-hidden="true" />
          </button>
        </div>
      </header>

      <div
        class="cv-stage__main"
        :class="{ 'cv-stage__main--clickable': canOpen && !loading && !error }"
        :role="canOpen && !loading && !error ? 'button' : undefined"
        :tabindex="canOpen && !loading && !error ? 0 : undefined"
        @click="canOpen && !loading && !error && emit('open')"
        @keydown.enter="canOpen && !loading && !error && emit('open')"
      >
        <div v-if="loading" class="cv-skel" aria-busy="true" aria-label="正在读取插件状态">
          <VSkeletonLoader theme="dark" type="heading, text" class="bg-transparent" />
        </div>

        <div v-else class="cv-stage__copy" :role="error ? 'alert' : undefined">
          <div v-if="!compact && headline.eyebrow" class="cv-eyebrow">{{ headline.eyebrow }}</div>

          <component :is="compact ? 'div' : 'h1'" class="cv-stage__title cv-num">
            <template v-for="(seg, idx) in visibleLines" :key="idx">
              <br v-if="idx > 0" />
              <span :class="idx === 0 ? 'text-white' : 'cv-line-2'">
                <template v-if="seg.prefix">{{ seg.prefix }}</template><span v-if="seg.accent" class="cv-accent">{{
                  seg.accent
                }}</span
                ><template v-if="seg.suffix">{{ seg.suffix }}</template>
              </span>
            </template>
          </component>

          <p v-if="subline" class="cv-stage__subline cv-num">{{ subline }}</p>

          <div v-if="error && allowRefresh" class="d-flex flex-wrap align-center ga-3 cv-meta-row">
            <button
              type="button"
              class="cv-stage-btn cv-pill cv-pill--tide"
              :class="{ 'cv-pill--sm': compact }"
              :disabled="refreshing"
              :aria-busy="refreshing || undefined"
              @click.stop="emit('refresh')"
            >
              <VIcon icon="mdi-refresh" size="15" :class="{ 'cv-spin': refreshing }" aria-hidden="true" />
              <span>{{ compact ? '重试' : '重新加载' }}</span>
            </button>
          </div>

          <div
            v-else-if="!compact && connected && pendingDecisionCount > 0"
            class="d-flex flex-wrap align-center ga-3 cv-meta-row"
          >
            <button type="button" class="cv-stage-btn cv-pill" @click="emit('jumpToPending')">
              <span class="cv-dot cv-dot--disabled" aria-hidden="true" />
              <span class="cv-num">{{ pendingDecisionCount }} 件事等你决定</span>
              <VIcon icon="mdi-arrow-down" size="15" aria-hidden="true" />
            </button>
          </div>

          <div
            v-else-if="compact && (!hidePendingPill || (!connected && canOpen))"
            class="d-flex flex-wrap align-center ga-2 cv-meta-row"
          >
            <button
              v-if="!hidePendingPill && connected && pendingDecisionCount > 0 && canOpen"
              type="button"
              class="cv-stage-btn cv-pill cv-pill--sm"
              @click.stop="emit('open')"
            >
              <span class="cv-dot cv-dot--disabled" aria-hidden="true" />
              <span class="cv-num">{{ pendingDecisionCount }} 件事等你决定</span>
              <VIcon icon="mdi-chevron-right" size="15" aria-hidden="true" />
            </button>
            <span
              v-else-if="!hidePendingPill && connected && pendingDecisionCount > 0"
              class="cv-stage-pill cv-pill cv-pill--sm"
            >
              <span class="cv-dot cv-dot--disabled" aria-hidden="true" />
              <span class="cv-num">{{ pendingDecisionCount }} 件事等你决定</span>
            </span>
            <button
              v-else-if="!connected && canOpen"
              type="button"
              class="cv-stage-btn cv-pill cv-pill--sm cv-pill--tide"
              @click.stop="emit('open')"
            >
              <span>查看连接步骤</span>
              <VIcon icon="mdi-chevron-right" size="15" aria-hidden="true" />
            </button>
            <span v-else-if="latestArrival" class="d-inline-flex align-center ga-1 cv-latest">
              <VIcon icon="mdi-filmstrip" size="13" />
              <span class="text-truncate">最新入库 · {{ latestArrival.title }}</span>
            </span>
          </div>
        </div>
      </div>

      <div v-if="showArrivalsStrip || showOnboardingStrip" class="cv-stage__lower">
        <NewArrivalsStrip
          v-if="showArrivalsStrip"
          :items="visibleArrivals"
          variant="stage"
          interactive
          :active-id="activeArrival?.id ?? null"
          @select="activeArrivalId = $event"
        />
        <OnboardingGuide
          v-else
          :plugin-key="pluginKey"
          variant="stage"
          :show-settings-entry="showSettingsEntry"
          @open-settings="emit('openSettings')"
          @copy-failed="emit('copyFailed')"
        />
      </div>
    </div>
  </section>
</template>

<style scoped>
.cv-stage-wrap {
  --cv-stage-ease: cubic-bezier(0.2, 0.8, 0.2, 1);
  --cv-stage-px: clamp(1.25rem, 3vw, 2.5rem);
  position: relative;
  min-inline-size: 0;
  color-scheme: dark;
}
.cv-stage-wrap--compact {
  container-type: inline-size;
  block-size: 100%;
  border-radius: inherit;
}

.cv-stage {
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, 0.1);
  background: #101519;
  color: #ffffff;
  isolation: isolate;
}
.cv-stage--full {
  min-block-size: clamp(20rem, 42vh, 26rem);
  padding: 1.25rem var(--cv-stage-px) 1.5rem;
  border-radius: 1.25rem;
  box-shadow:
    var(--app-surface-shadow, 0 8px 22px -14px rgba(15, 23, 42, 0.18)),
    inset 0 1px 0 rgba(255, 255, 255, 0.08);
}
.cv-stage--with-strip {
  min-block-size: clamp(27rem, 56vh, 34rem);
}
.cv-stage--idle {
  min-block-size: auto;
  gap: 0.75rem;
  padding: 1.15rem var(--cv-stage-px) 1.25rem;
}
.cv-stage--compact {
  block-size: 100%;
  min-block-size: 12.25rem;
  gap: 0.75rem;
  padding: 1rem 1.125rem;
  border-radius: inherit;
}
.cv-stage--dialog {
  min-block-size: 10.75rem;
  border-radius: 1rem;
}

.cv-stage__bg {
  position: absolute;
  inset: 0;
  z-index: -1;
  overflow: hidden;
  border-radius: inherit;
  pointer-events: none;
}
.cv-stage__ambient {
  position: absolute;
  inset: -14%;
  inline-size: 128%;
  block-size: 128%;
  object-fit: cover;
  transform: scale(1.12);
  opacity: 0.72;
  filter: blur(56px) saturate(1.48) brightness(0.7);
}
.cv-stage__ambient--fallback {
  transform: scale(-1.12, 1.12);
}
.cv-stage--compact .cv-stage__ambient {
  filter: blur(42px) saturate(1.45) brightness(0.7);
}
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
/* 仅兜底剧照水平镜像，将原图左 24% 人物移至右侧避开大数字，并略微外扩裁去原图边缘内嵌暗框；mask-image 同步取 270deg 维持左侧渐隐。 */
.cv-stage__backdrop--fallback {
  object-position: 32% 40%;
  transform: scale(-1.12, 1.22);
  transform-origin: center center;
  mask-image: linear-gradient(270deg, transparent 0%, rgba(0, 0, 0, 0.48) 18%, black 38%);
}
.cv-stage--idle .cv-stage__backdrop {
  inline-size: 56%;
  opacity: 0.86;
}
.cv-stage--idle .cv-stage__backdrop--fallback {
  object-position: 28% 36%;
  transform: scale(-1.16, 1.28);
}
.cv-stage--compact .cv-stage__backdrop {
  inline-size: 72%;
  opacity: 0.96;
  mask-image: linear-gradient(90deg, transparent 0%, rgba(0, 0, 0, 0.48) 20%, black 46%);
}
.cv-stage--compact .cv-stage__backdrop--fallback {
  object-position: 26% 36%;
  mask-image: linear-gradient(270deg, transparent 0%, rgba(0, 0, 0, 0.48) 20%, black 46%);
}
.cv-stage--dialog .cv-stage__backdrop--fallback {
  object-position: 30% 34%;
}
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
      transparent 46%,
      rgba(12, 16, 20, 0.74) 66%,
      rgba(12, 16, 20, 0.96) 100%
    );
}
.cv-stage--compact .cv-stage__scrim {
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

.cv-stage__conn {
  display: inline-flex;
  align-items: center;
  gap: 0.42rem;
  max-inline-size: 100%;
  min-inline-size: 0;
  padding: 0.28rem 0.7rem;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.76);
  font-size: var(--mp-text-caption, 0.75rem);
  line-height: 1.35;
}
.cv-stage--compact .cv-stage__conn {
  gap: 0.35rem;
  padding: 0.18rem 0.55rem;
  font-size: var(--mp-text-caption, 0.75rem);
  white-space: nowrap;
}
.cv-dot {
  inline-size: 0.44rem;
  block-size: 0.44rem;
  border-radius: 999px;
  flex: 0 0 auto;
}
.cv-dot--connected {
  background: #7fd6c8;
  box-shadow: 0 0 8px rgba(127, 214, 200, 0.65);
}
.cv-dot--idle {
  background: rgba(200, 212, 216, 0.55);
}
.cv-dot--disabled {
  background: #f5b342;
  box-shadow: 0 0 8px rgba(245, 179, 66, 0.65);
}
.cv-sep {
  color: rgba(255, 255, 255, 0.34);
}
.cv-conn-server {
  max-inline-size: 16rem;
  color: rgba(242, 247, 247, 0.9);
}
.cv-conn-time {
  color: rgba(235, 242, 242, 0.8);
}
.cv-conn-btn {
  display: inline-flex;
  align-items: center;
  flex: 0 0 auto;
  appearance: none;
  margin: 0;
  padding: 0.05rem 0.32rem;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: #7fd6c8;
  font-family: inherit;
  font-size: inherit;
  font-weight: 600;
  line-height: inherit;
  cursor: pointer;
  transition:
    background-color 160ms var(--cv-stage-ease),
    color 160ms var(--cv-stage-ease);
}
.cv-conn-btn:hover {
  background: rgba(127, 214, 200, 0.14);
  color: #a6e9de;
}
.cv-conn-btn:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.85);
  outline-offset: 2px;
}

/* 舞台按钮使用原生 button 隔离宿主 Vuetify .text-primary 与 .v-theme--glass 覆写，确保四套主题下深色舞台对比度一致。 */
.cv-stage-btn,
.cv-stage-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.3rem;
  flex: 0 0 auto;
  margin: 0;
  border: 1px solid rgba(255, 255, 255, 0.2);
  background: rgba(11, 15, 19, 0.78);
  color: #ffffff;
  font-family: inherit;
  font-weight: 500;
  line-height: 1.2;
  letter-spacing: 0.01em;
  white-space: nowrap;
}
.cv-stage-btn {
  appearance: none;
  cursor: pointer;
  user-select: none;
  transition:
    background-color 160ms var(--cv-stage-ease),
    border-color 160ms var(--cv-stage-ease),
    color 160ms var(--cv-stage-ease),
    opacity 160ms var(--cv-stage-ease);
}
.cv-stage-btn :deep(.v-icon) {
  color: currentColor;
}
.cv-stage-btn:hover:not(:disabled) {
  border-color: rgba(255, 255, 255, 0.34);
  background: rgba(18, 25, 31, 0.88);
  color: #ffffff;
}
.cv-stage-btn:active:not(:disabled) {
  background: rgba(24, 33, 41, 0.94);
}
.cv-stage-btn:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.85);
  outline-offset: 2px;
}
.cv-stage-btn:disabled {
  opacity: 0.68;
  cursor: progress;
}
.cv-open-btn {
  min-block-size: 1.55rem;
  padding: 0.2rem 0.45rem 0.2rem 0.62rem;
  gap: 0.18rem;
  border-radius: 0.5rem;
  color: #f2f7f7;
  font-size: var(--mp-text-caption, 0.75rem);
}

.cv-stage__main {
  padding-block: clamp(1.85rem, 4.6vh, 3rem) clamp(1rem, 2.2vh, 1.5rem);
  max-inline-size: 46rem;
}
.cv-stage--idle .cv-stage__main {
  padding-block: 0.3rem 0.1rem;
  max-inline-size: none;
}
.cv-stage--idle .cv-stage__copy {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 0.75rem 1.5rem;
}
.cv-stage--compact .cv-stage__main {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  justify-content: flex-end;
  padding-block: 0;
  max-inline-size: none;
}
.cv-stage__main--clickable {
  cursor: pointer;
}
.cv-stage__main--clickable:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.72);
  outline-offset: 4px;
  border-radius: 0.5rem;
}

.cv-stage__copy,
.cv-stage__lower {
  opacity: 0;
  transform: translateY(10px);
  transition:
    opacity 460ms var(--cv-stage-ease),
    transform 460ms var(--cv-stage-ease);
}
.cv-stage__lower {
  transition-delay: 80ms;
}
.cv-stage-wrap--entered .cv-stage__copy,
.cv-stage-wrap--entered .cv-stage__lower {
  opacity: 1;
  transform: translateY(0);
}

.cv-eyebrow {
  margin-block-end: 0.65rem;
  color: #7fd6c8;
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
.cv-stage--idle .cv-stage__title {
  font-size: clamp(var(--mp-text-page-title, 1.25rem), 2vw, var(--mp-text-display, 1.5rem));
  line-height: 1.25;
  letter-spacing: -0.02em;
}
.cv-stage--idle .cv-line-2,
.cv-stage--compact.cv-stage--idle-headline .cv-line-2 {
  display: inline-block;
  margin-block-start: 0.3rem;
  color: rgba(235, 242, 242, 0.82);
  font-size: var(--mp-text-body, 0.875rem);
  font-weight: 400;
  line-height: 1.45;
  letter-spacing: 0;
}
.cv-stage--dialog.cv-stage--idle-headline {
  min-block-size: 8.75rem;
}
.cv-stage--dialog.cv-stage--idle-headline .cv-stage__title {
  font-size: var(--mp-text-display, 1.5rem);
  line-height: 1.25;
}
.cv-stage--compact:not(.cv-stage--dialog).cv-stage--idle-headline .cv-stage__title {
  font-size: var(--mp-text-page-title, 1.25rem);
  line-height: 1.22;
}
.cv-stage--idle .cv-accent {
  font-weight: 600;
}
.cv-stage--compact .cv-stage__title {
  font-size: clamp(var(--mp-text-page-title, 1.25rem), 5.6cqi, var(--mp-text-display, 1.5rem));
  line-height: 1.18;
  letter-spacing: -0.022em;
}
.cv-line-2 {
  color: rgba(255, 255, 255, 0.92);
}
.cv-accent {
  color: #7fd6c8;
}
.cv-stage__subline {
  margin: 0.875rem 0 0;
  color: rgba(235, 242, 242, 0.86);
  font-size: var(--mp-text-body, 0.875rem);
  line-height: 1.5;
  text-shadow: 0 1px 12px rgba(0, 0, 0, 0.55);
}
.cv-stage--compact .cv-stage__subline {
  margin-block-start: 0.4rem;
  font-size: var(--mp-text-subbody, 0.8125rem);
  line-height: 1.4;
}
.cv-meta-row {
  margin-block-start: 1.125rem;
}
.cv-stage--idle .cv-meta-row {
  margin-block-start: 0;
}
.cv-stage--compact .cv-meta-row {
  min-block-size: 1.8rem;
  margin-block-start: 0.45rem;
}
.cv-pill {
  min-block-size: 1.85rem;
  padding: 0.3rem 0.78rem;
  gap: 0.42rem;
  border-radius: 999px;
  border-color: rgba(255, 255, 255, 0.2);
  background: rgba(11, 15, 19, 0.78);
  color: #ffffff;
  font-size: 0.8125rem;
}
.cv-pill--sm {
  min-block-size: 1.55rem;
  padding: 0.2rem 0.6rem;
  gap: 0.3rem;
  font-size: 0.75rem;
}
.cv-pill--tide {
  border-color: rgba(127, 214, 200, 0.48);
  background: rgba(18, 38, 38, 0.88);
  color: #7fd6c8;
}
.cv-pill--tide:hover:not(:disabled) {
  border-color: rgba(127, 214, 200, 0.72);
  background: rgba(24, 52, 52, 0.94);
  color: #9de4d8;
}
.cv-pill--tide:active:not(:disabled) {
  background: rgba(29, 62, 62, 0.96);
}
.cv-spin {
  animation: cv-spin 0.9s linear infinite;
}
@keyframes cv-spin {
  to {
    transform: rotate(360deg);
  }
}
.cv-latest {
  max-inline-size: 100%;
  color: rgba(235, 242, 242, 0.86);
  font-size: 0.75rem;
  text-shadow: 0 1px 8px rgba(0, 0, 0, 0.55);
}
.cv-skel {
  max-inline-size: 22rem;
}

.cv-fade-enter-active,
.cv-fade-leave-active {
  transition: opacity 340ms var(--cv-stage-ease);
}
.cv-fade-enter-from,
.cv-fade-leave-to {
  opacity: 0;
}

@container (width <= 460px) {
  .cv-stage--compact .cv-hide-sm {
    display: none;
  }
}
@container (width <= 280px) {
  .cv-open-label {
    display: none;
  }
  .cv-open-btn {
    padding-inline: 0.35rem;
  }
}

@media (width <= 960px) {
  .cv-stage--full .cv-hide-sm {
    display: none;
  }
  .cv-stage--full:not(.cv-stage--idle) .cv-stage__backdrop {
    inset-block-end: auto;
    inline-size: 100%;
    block-size: 56%;
    max-block-size: clamp(14rem, 44vw, 22rem);
    opacity: 0.96;
    object-position: center 16%;
    mask-image: linear-gradient(180deg, black 0%, black 58%, transparent 100%);
  }
  .cv-stage--full:not(.cv-stage--idle) .cv-stage__backdrop--fallback {
    object-position: 34% 38%;
  }
  .cv-stage--full:not(.cv-stage--idle) .cv-stage__scrim {
    background:
      radial-gradient(ellipse 56% 28% at 14% 7%, rgba(9, 13, 16, 0.72), transparent 76%),
      linear-gradient(
        180deg,
        rgba(9, 13, 16, 0.46) 0%,
        rgba(9, 13, 16, 0.06) 16%,
        rgba(12, 16, 20, 0.8) 50%,
        rgba(12, 16, 20, 0.98) 100%
      );
  }
}

@media (width <= 600px) {
  .cv-stage-wrap:not(.cv-stage-wrap--compact) {
    --cv-stage-px: 1rem;
  }
  .cv-stage--full {
    min-block-size: auto;
    padding: 0.875rem var(--cv-stage-px) 1.05rem;
    border-radius: 1.125rem;
  }
  .cv-stage--idle {
    padding: 0.95rem var(--cv-stage-px) 1.05rem;
  }
  .cv-stage--full .cv-stage__conn {
    padding: 0.24rem 0.6rem;
    font-size: 0.74rem;
  }
  .cv-stage--full .cv-conn-server {
    max-inline-size: 8.5rem;
  }
  .cv-stage--full:not(.cv-stage--idle) .cv-stage__main {
    padding-block: clamp(7.25rem, 38vw, 9.75rem) 0.75rem;
  }
  .cv-stage--full:not(.cv-stage--idle) .cv-stage__title {
    font-size: clamp(1.95rem, 8.4vw, 2.45rem);
  }
  .cv-stage--idle .cv-stage__title {
    font-size: 1.375rem;
  }
  .cv-stage--full .cv-stage__subline {
    margin-block-start: 0.55rem;
    font-size: 0.8125rem;
  }
}

@media (prefers-reduced-motion: reduce) {
  .cv-stage__copy,
  .cv-stage__lower {
    opacity: 1;
    transform: none;
    transition: none;
  }
  .cv-stage-btn,
  .cv-conn-btn,
  .cv-fade-enter-active,
  .cv-fade-leave-active {
    transition: none;
  }
  .cv-spin {
    animation: none;
  }
}
</style>

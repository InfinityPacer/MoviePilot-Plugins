<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import PosterCollage from '@/components/PosterCollage.vue'
import { buildCollageKey } from '@/data/formatters'
import type { NewArrivalItem } from '@/types/cirvel'

const props = withDefaults(
  defineProps<{
    items: NewArrivalItem[]
    variant?: 'stage' | 'inline'
    activeId?: string | null
    interactive?: boolean
  }>(),
  { variant: 'inline', activeId: null, interactive: false },
)
const emit = defineEmits<{ select: [id: string] }>()

const trackRef = ref<HTMLElement | null>(null)
const canScrollLeft = ref(false)
const canScrollRight = ref(false)
const imgState = ref<Record<string, 'fallback' | 'broken'>>({})
const exhaustedCollages = ref<Record<string, boolean>>({})
const isSoloStage = computed(() => props.variant === 'stage' && props.items.length === 1)

function hasCardCollage(item: NewArrivalItem): boolean {
  return Boolean(item.collagePosters?.length && !exhaustedCollages.value[buildCollageKey(item.id, item.collagePosters)])
}

function markCollageExhausted(item: NewArrivalItem) {
  const key = buildCollageKey(item.id, item.collagePosters)
  if (!exhaustedCollages.value[key]) exhaustedCollages.value = { ...exhaustedCollages.value, [key]: true }
}

function resolveCardSrc(item: NewArrivalItem): string | undefined {
  const st = imgState.value[item.id]
  return st === 'broken'
    ? undefined
    : st === 'fallback'
      ? item.cardBackdropFallbackUrl
      : item.cardBackdropUrl || item.cardBackdropFallbackUrl
}

function handleImgError(item: NewArrivalItem) {
  const st = imgState.value[item.id]
  imgState.value = {
    ...imgState.value,
    [item.id]:
      !st && item.cardBackdropFallbackUrl && item.cardBackdropFallbackUrl !== item.cardBackdropUrl
        ? 'fallback'
        : 'broken',
  }
}

const emptyIcon = (i: NewArrivalItem) =>
  i.itemCount && i.itemCount > 1
    ? 'mdi-filmstrip-box-multiple'
    : i.mediaType === 'tv'
      ? 'mdi-television-classic'
      : 'mdi-filmstrip'
const badgeText = (i: NewArrivalItem) =>
  i.itemCount && i.itemCount > 1 ? `${i.itemCount} 部` : i.mediaType === 'tv' ? '剧集' : null

function updateScrollState() {
  const el = trackRef.value
  canScrollLeft.value = Boolean(el && el.scrollLeft > 4)
  canScrollRight.value = Boolean(el && el.scrollLeft + el.clientWidth < el.scrollWidth - 4)
}

function scrollTrack(dir: -1 | 1) {
  const el = trackRef.value
  if (!el) return
  const reduced = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  el.scrollBy({ left: Math.max(220, Math.round(el.clientWidth * 0.72)) * dir, behavior: reduced ? 'auto' : 'smooth' })
}

watch(
  () => props.items,
  () => setTimeout(updateScrollState, 50),
  { flush: 'post' },
)
onMounted(() => {
  setTimeout(updateScrollState, 80)
  if (typeof window !== 'undefined') window.addEventListener('resize', updateScrollState, { passive: true })
})
onBeforeUnmount(() => typeof window !== 'undefined' && window.removeEventListener('resize', updateScrollState))
</script>

<template>
  <div
    class="d-flex flex-column ga-2 cv-arrivals cv-min-0"
    :class="`cv-arrivals--${variant}`"
    aria-label="最近入库影片"
  >
    <div v-if="isSoloStage" class="cv-solo-bar">
      <div class="d-flex flex-wrap align-baseline ga-2">
        <span class="cv-solo-kicker text-caption font-weight-semibold">最近入库</span>
        <span class="cv-solo-sep" aria-hidden="true">·</span>
        <span class="text-white text-body-2 font-weight-semibold">{{ items[0].title }}</span>
        <span v-if="items[0].year" class="cv-solo-muted text-caption cv-num">{{ items[0].year }}</span>
        <span v-if="badgeText(items[0])" class="cv-card__badge cv-solo-badge cv-num">{{ badgeText(items[0]) }}</span>
      </div>
      <div class="d-flex flex-wrap align-baseline ga-2 text-caption">
        <span class="cv-solo-spec">{{ items[0].specLabel }}</span>
        <span class="cv-solo-sep" aria-hidden="true">·</span>
        <span class="cv-solo-muted cv-num">{{ items[0].timeLabel }}</span>
      </div>
    </div>

    <template v-else>
      <div class="d-flex align-center justify-space-between ga-3" :class="{ 'px-1': variant === 'inline' }">
        <h2 v-if="variant === 'inline'" class="cv-section-title">最近入库</h2>
        <span v-else class="cv-stage-label">最近入库</span>
        <div
          v-if="canScrollLeft || canScrollRight"
          class="d-inline-flex align-center ga-1"
          :class="{ 'cv-hide-xs': variant === 'stage' }"
        >
          <template v-if="variant === 'stage'">
            <button
              type="button"
              aria-label="向左浏览新片"
              class="cv-stage-nav"
              :disabled="!canScrollLeft"
              @click="scrollTrack(-1)"
            >
              <VIcon icon="mdi-chevron-left" size="18" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="向右浏览新片"
              class="cv-stage-nav"
              :disabled="!canScrollRight"
              @click="scrollTrack(1)"
            >
              <VIcon icon="mdi-chevron-right" size="18" aria-hidden="true" />
            </button>
          </template>
          <template v-else>
            <VBtn
              aria-label="向左浏览新片"
              color="default"
              icon
              size="x-small"
              variant="tonal"
              :disabled="!canScrollLeft"
              @click="scrollTrack(-1)"
              ><VIcon icon="mdi-chevron-left" size="18"
            /></VBtn>
            <VBtn
              aria-label="向右浏览新片"
              color="default"
              icon
              size="x-small"
              variant="tonal"
              :disabled="!canScrollRight"
              @click="scrollTrack(1)"
              ><VIcon icon="mdi-chevron-right" size="18"
            /></VBtn>
          </template>
        </div>
      </div>

      <div
        class="cv-viewport"
        :class="{ 'cv-viewport--fade-left': canScrollLeft, 'cv-viewport--fade-right': canScrollRight }"
      >
        <div
          ref="trackRef"
          class="cv-track"
          :class="{ 'cv-track--pair': variant === 'stage' && items.length === 2 }"
          @scroll.passive="updateScrollState"
        >
          <component
            :is="interactive ? 'button' : 'div'"
            v-for="item in items"
            :key="item.id"
            :type="interactive ? 'button' : undefined"
            class="cv-card"
            :class="{ 'cv-card--interactive': interactive, 'cv-card--active': interactive && activeId === item.id }"
            :aria-pressed="interactive ? activeId === item.id : undefined"
            @mouseenter="interactive && emit('select', item.id)"
            @focus="interactive && emit('select', item.id)"
            @click="interactive && emit('select', item.id)"
          >
            <div class="cv-card__media">
              <PosterCollage
                v-if="hasCardCollage(item)"
                :posters="item.collagePosters!"
                loading="lazy"
                class="cv-card__collage"
                @exhausted="markCollageExhausted(item)"
              />
              <img
                v-else-if="resolveCardSrc(item)"
                :src="resolveCardSrc(item)"
                :alt="item.title"
                class="cv-card__img"
                loading="lazy"
                @error="handleImgError(item)"
              />
              <div v-else class="cv-card__empty" aria-hidden="true">
                <VIcon :icon="emptyIcon(item)" :size="variant === 'stage' ? 28 : 22" />
              </div>
              <span v-if="badgeText(item)" class="cv-card__badge cv-num">{{ badgeText(item) }}</span>
              <div class="cv-card__scrim" aria-hidden="true" />
              <div class="cv-card__overlay">
                <div class="cv-card__title" :title="item.title">
                  {{ item.title }}<span v-if="item.year" class="cv-card__year cv-num">{{ item.year }}</span>
                </div>
                <div class="cv-card__spec text-truncate">{{ item.specLabel }}</div>
              </div>
            </div>
          </component>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.cv-arrivals {
  --cv-fade: rgb(var(--v-theme-surface));
  --cv-card-basis: 13.75rem;
  --cv-card-radius: 0.75rem;
  --cv-card-border: var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
}
.cv-arrivals--stage {
  --cv-fade: rgba(12, 16, 20, 0.88);
  --cv-card-basis: clamp(14.5rem, 21.5%, 17.75rem);
  --cv-card-radius: 0.875rem;
  --cv-card-border: rgba(255, 255, 255, 0.14);
}
.cv-stage-label {
  color: rgba(246, 250, 250, 0.92);
  font-size: 0.875rem;
  font-weight: 600;
  text-shadow: 0 1px 10px rgba(0, 0, 0, 0.5);
}
.cv-stage-nav {
  display: inline-grid;
  place-items: center;
  appearance: none;
  inline-size: 1.75rem;
  block-size: 1.75rem;
  padding: 0;
  border: 1px solid rgba(255, 255, 255, 0.24);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.86);
  color: #ffffff;
  cursor: pointer;
  transition:
    background-color 160ms ease,
    border-color 160ms ease,
    opacity 160ms ease;
}
.cv-stage-nav :deep(.v-icon) {
  color: currentColor;
}
.cv-stage-nav:hover:not(:disabled) {
  border-color: rgba(255, 255, 255, 0.4);
  background: rgba(22, 30, 38, 0.94);
}
.cv-stage-nav:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.85);
  outline-offset: 2px;
}
.cv-stage-nav:disabled {
  opacity: 0.36;
  cursor: default;
}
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
.cv-solo-kicker {
  color: #7fd6c8;
}
.cv-solo-spec {
  color: rgba(235, 242, 242, 0.88);
}
.cv-solo-muted {
  color: rgba(215, 226, 228, 0.7);
}
.cv-solo-sep {
  color: rgba(255, 255, 255, 0.3);
}
.cv-solo-badge {
  position: static;
}

.cv-viewport {
  position: relative;
}
.cv-arrivals--stage .cv-viewport {
  margin-inline: calc(var(--cv-stage-px, 1.5rem) * -1);
}
.cv-viewport::before,
.cv-viewport::after {
  position: absolute;
  inset-block: 0;
  z-index: 2;
  inline-size: 2.5rem;
  pointer-events: none;
  opacity: 0;
  transition: opacity 160ms ease;
  content: '';
}
.cv-viewport::before {
  inset-inline-start: 0;
  background: linear-gradient(90deg, var(--cv-fade), transparent);
}
.cv-viewport::after {
  inset-inline-end: 0;
  background: linear-gradient(270deg, var(--cv-fade), transparent);
}
.cv-viewport--fade-left::before,
.cv-viewport--fade-right::after {
  opacity: 1;
}

.cv-track {
  display: flex;
  gap: 0.75rem;
  overflow-x: auto;
  padding-block: 0.125rem 0.35rem;
  scroll-snap-type: x proximity;
  scrollbar-width: none;
}
.cv-track::-webkit-scrollbar {
  display: none;
}
.cv-arrivals--stage .cv-track {
  gap: 0.875rem;
  padding-inline: var(--cv-stage-px, 1.5rem);
  padding-block: 0.25rem 0.5rem;
  scroll-padding-inline: var(--cv-stage-px, 1.5rem);
}
.cv-track--pair {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 26rem));
  overflow-x: visible;
}

.cv-card {
  position: relative;
  flex: 0 0 var(--cv-card-basis);
  padding: 0;
  border: 1px solid var(--cv-card-border);
  border-radius: var(--cv-card-radius);
  overflow: hidden;
  background: #171d22;
  color: #ffffff;
  text-align: start;
  scroll-snap-align: start;
}
.cv-card--interactive {
  cursor: pointer;
  transition:
    transform 180ms cubic-bezier(0.2, 0.8, 0.2, 1),
    border-color 180ms ease;
}
.cv-card--interactive:hover,
.cv-card--interactive:focus-visible {
  outline: none;
  transform: translateY(-2px);
  border-color: rgba(255, 255, 255, 0.42);
}
.cv-card--active {
  border-color: rgba(127, 214, 200, 0.82);
  box-shadow: 0 0 0 1px rgba(127, 214, 200, 0.32);
}

.cv-card__media {
  position: relative;
  aspect-ratio: 16 / 9;
  inline-size: 100%;
  overflow: hidden;
}
.cv-card__img {
  display: block;
  inline-size: 100%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 22%;
  transition: transform 420ms cubic-bezier(0.2, 0.8, 0.2, 1);
}
.cv-card__collage {
  transition: transform 420ms cubic-bezier(0.2, 0.8, 0.2, 1);
}
.cv-card--interactive:hover .cv-card__img,
.cv-card--interactive:hover .cv-card__collage {
  transform: scale(1.03);
}
.cv-card__empty {
  display: grid;
  inline-size: 100%;
  block-size: 100%;
  place-items: center;
  padding-block-end: 2rem;
  background: linear-gradient(155deg, #1d242a 0%, #14191e 100%);
  color: rgba(127, 214, 200, 0.68);
}
.cv-card__badge {
  position: absolute;
  inset-block-start: 0.45rem;
  inset-inline-end: 0.45rem;
  z-index: 2;
  padding: 0.12rem 0.46rem;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 999px;
  background: rgba(11, 15, 19, 0.82);
  color: #ffffff;
  font-size: 0.6875rem;
  font-weight: 600;
}
.cv-card__scrim {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, transparent 18%, rgba(9, 13, 16, 0.52) 52%, rgba(9, 13, 16, 0.94) 100%);
}
.cv-card__overlay {
  position: absolute;
  inset-inline: 0;
  inset-block-end: 0;
  z-index: 1;
  padding: 0.55rem 0.72rem 0.58rem;
}
.cv-card__title {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: #ffffff;
  font-size: 0.85rem;
  font-weight: 600;
  line-height: 1.3;
  text-shadow: 0 1px 8px rgba(0, 0, 0, 0.68);
}
.cv-card__year {
  margin-inline-start: 0.4em;
  color: rgba(235, 242, 242, 0.76);
  font-size: 0.73rem;
  font-weight: 400;
  white-space: nowrap;
}
.cv-card__spec {
  margin-block-start: 0.12rem;
  color: rgba(235, 242, 242, 0.86);
  font-size: 0.71rem;
  line-height: 1.3;
}

@media (width <= 600px) {
  .cv-hide-xs,
  .cv-arrivals--stage .cv-viewport::before,
  .cv-arrivals--stage .cv-viewport::after {
    display: none;
  }
  .cv-arrivals--stage .cv-track {
    gap: 0.6875rem;
  }
  .cv-arrivals--stage .cv-track--pair {
    display: flex;
    overflow-x: auto;
  }
  .cv-arrivals--stage {
    --cv-card-basis: 68%;
  }
}
@media (prefers-reduced-motion: reduce) {
  .cv-card--interactive,
  .cv-card__img,
  .cv-card__collage,
  .cv-stage-nav {
    transition: none;
  }
}
</style>

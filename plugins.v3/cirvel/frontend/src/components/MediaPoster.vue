<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import type { ActivityVisualKind } from '@/types/cirvel'

const props = withDefaults(
  defineProps<{
    kind: ActivityVisualKind
    src?: string
    fallbackSrc?: string
    alt: string
    mediaType?: 'movie' | 'tv'
    batchCount?: number
    size?: 'sm' | 'md' | 'lg'
  }>(),
  { src: undefined, fallbackSrc: undefined, mediaType: 'movie', batchCount: undefined, size: 'md' },
)

const imageState = ref<'primary' | 'fallback' | 'broken'>('primary')
const isLandscape = ref(false)
watch(
  () => [props.src, props.fallbackSrc],
  () => {
    imageState.value = 'primary'
    isLandscape.value = false
  },
)

const activeSrc = computed(() =>
  imageState.value === 'broken'
    ? undefined
    : imageState.value === 'fallback'
      ? props.fallbackSrc
      : props.src || props.fallbackSrc,
)

function handleError() {
  imageState.value =
    imageState.value === 'primary' && props.fallbackSrc && props.fallbackSrc !== props.src ? 'fallback' : 'broken'
}

function handleLoad(event: Event) {
  const img = event.target as HTMLImageElement | null
  if (img?.naturalHeight) isLandscape.value = img.naturalWidth > img.naturalHeight * 1.15
}

const showRealPoster = computed(
  () => Boolean(activeSrc.value) && imageState.value !== 'broken' && props.kind !== 'missing' && props.kind !== 'alert',
)
const isStacked = computed(() => Boolean(props.batchCount && props.batchCount > 1))
const fallbackIcon = computed(() =>
  props.kind === 'alert'
    ? 'mdi-alert-circle-outline'
    : props.kind === 'batch'
      ? 'mdi-filmstrip-box-multiple'
      : props.kind === 'release'
        ? 'mdi-harddisk'
        : props.mediaType === 'tv'
          ? 'mdi-television-classic'
          : 'mdi-filmstrip',
)
</script>

<template>
  <div class="cv-poster-wrap" :class="[`cv-poster-wrap--${size}`, { 'cv-poster-wrap--icon-tile': kind === 'alert' }]">
    <div v-if="kind === 'alert'" class="cv-alert-tile" :aria-label="alt">
      <VIcon :icon="fallbackIcon" :size="size === 'sm' ? 16 : 19" />
    </div>
    <template v-else>
      <div v-if="isStacked" class="cv-poster-back" aria-hidden="true" />
      <div class="cv-poster" :aria-label="alt">
        <img
          v-if="showRealPoster"
          :src="activeSrc"
          :alt="alt"
          class="cv-poster__img"
          :class="{ 'cv-poster__img--landscape': isLandscape }"
          loading="lazy"
          @load="handleLoad"
          @error="handleError"
        />
        <div v-else class="cv-poster__placeholder" aria-hidden="true">
          <VIcon :icon="fallbackIcon" :size="size === 'sm' ? 15 : size === 'lg' ? 20 : 18" />
        </div>
        <span v-if="isStacked && batchCount" class="cv-poster__badge cv-num">{{ batchCount }}</span>
      </div>
    </template>
  </div>
</template>

<style scoped>
.cv-poster-wrap {
  position: relative;
  flex: 0 0 auto;
}
.cv-poster-wrap--lg {
  inline-size: 3rem;
  block-size: 4.5rem;
}
.cv-poster-wrap--md {
  inline-size: 2.625rem;
  block-size: 3.9375rem;
}
.cv-poster-wrap--sm {
  inline-size: 2.125rem;
  block-size: 3.1875rem;
}
.cv-poster-wrap--icon-tile {
  display: flex;
  align-items: center;
  justify-content: center;
  block-size: auto;
}
.cv-alert-tile {
  display: grid;
  place-items: center;
  inline-size: 2.5rem;
  block-size: 2.5rem;
  border: 1px solid var(--mp-warning-border, rgba(217, 119, 6, 0.24));
  border-radius: 0.625rem;
  background: var(--mp-warning-soft, rgba(217, 119, 6, 0.1));
  color: var(--mp-warning-fg, rgb(var(--v-theme-warning)));
}
.cv-poster-wrap--sm .cv-alert-tile {
  inline-size: 2.125rem;
  block-size: 2.125rem;
  border-radius: 0.5rem;
}
.cv-poster-back {
  position: absolute;
  inset-block-start: -3px;
  inset-inline-end: -3px;
  inline-size: calc(100% - 2px);
  block-size: calc(100% - 2px);
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
  border-radius: 0.5rem;
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.05));
}
.cv-poster {
  position: relative;
  z-index: 1;
  inline-size: 100%;
  block-size: 100%;
  overflow: hidden;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
  border-radius: 0.5rem;
  background: linear-gradient(
    165deg,
    rgba(var(--v-theme-on-surface), 0.07) 0%,
    rgba(var(--v-theme-on-surface), 0.03) 100%
  );
}
.cv-poster__img {
  display: block;
  inline-size: 100%;
  block-size: 100%;
  object-fit: cover;
  object-position: center;
}
.cv-poster__img--landscape {
  object-position: center 24%;
}
.cv-poster__placeholder {
  display: grid;
  inline-size: 100%;
  block-size: 100%;
  place-items: center;
  color: rgba(var(--v-theme-on-surface), 0.4);
}
.cv-poster__badge {
  position: absolute;
  inset-block-end: 0.2rem;
  inset-inline-end: 0.2rem;
  padding: 0.05rem 0.32rem;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 0.25rem;
  background: rgba(13, 14, 17, 0.82);
  color: var(--mp-on-media, #f8fafc);
  font-size: 0.6875rem;
  font-weight: 600;
  line-height: 1.25;
  white-space: nowrap;
}
</style>

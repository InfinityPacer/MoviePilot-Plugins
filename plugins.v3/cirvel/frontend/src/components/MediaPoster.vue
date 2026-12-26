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
  {
    src: undefined,
    fallbackSrc: undefined,
    mediaType: 'movie',
    batchCount: undefined,
    size: 'md',
  },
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

const activeSrc = computed(() => {
  if (imageState.value === 'broken') return undefined
  if (imageState.value === 'fallback') return props.fallbackSrc
  return props.src || props.fallbackSrc
})

function handleImageError() {
  if (imageState.value === 'primary' && props.fallbackSrc && props.fallbackSrc !== props.src) {
    imageState.value = 'fallback'
  } else {
    imageState.value = 'broken'
  }
}

function handleImageLoad(event: Event) {
  const img = event.target as HTMLImageElement | null
  if (!img || !img.naturalHeight) return
  isLandscape.value = img.naturalWidth > img.naturalHeight * 1.15
}

const showRealPoster = computed(
  () => Boolean(activeSrc.value) && imageState.value !== 'broken' && props.kind !== 'missing' && props.kind !== 'alert',
)
const isStackedMulti = computed(() => Boolean(props.batchCount && props.batchCount > 1))
const fallbackIcon = computed(() => {
  if (props.kind === 'alert') return 'mdi-alert-circle-outline'
  if (props.kind === 'batch') return 'mdi-filmstrip-box-multiple'
  if (props.kind === 'release') return 'mdi-harddisk'
  return props.mediaType === 'tv' ? 'mdi-television-classic' : 'mdi-filmstrip'
})
</script>

<template>
  <div class="cv-poster-wrap" :class="`cv-poster-wrap--${size}`">
    <div v-if="isStackedMulti" class="cv-poster-back" aria-hidden="true" />
    <div
      class="cv-poster"
      :class="[
        `cv-poster--${size}`,
        {
          'cv-poster--tinted': kind === 'batch',
          'cv-poster--alert': kind === 'alert',
        },
      ]"
      :aria-label="alt"
    >
      <img
        v-if="showRealPoster"
        :src="activeSrc"
        :alt="alt"
        class="cv-poster__img"
        :class="{ 'cv-poster__img--landscape': isLandscape }"
        loading="lazy"
        @load="handleImageLoad"
        @error="handleImageError"
      />
      <div v-else class="cv-poster__placeholder" aria-hidden="true">
        <VIcon :icon="fallbackIcon" :size="size === 'sm' ? 16 : size === 'lg' ? 22 : 20" />
      </div>

      <span v-if="isStackedMulti && batchCount" class="cv-poster__badge cv-num">
        {{ batchCount }}
      </span>
    </div>
  </div>
</template>

<style scoped>
.cv-poster-wrap {
  position: relative;
  flex: 0 0 auto;
}

.cv-poster-wrap--lg {
  inline-size: 3.25rem;
  block-size: 4.875rem;
}

.cv-poster-wrap--md {
  inline-size: 2.75rem;
  block-size: 4.125rem;
}

.cv-poster-wrap--sm {
  inline-size: 2.125rem;
  block-size: 3.1875rem;
}

.cv-poster-back {
  position: absolute;
  inset-block-start: -3px;
  inset-inline-end: -3px;
  inline-size: calc(100% - 2px);
  block-size: calc(100% - 2px);
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
  border-radius: 0.4375rem;
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.05));
}

.cv-poster {
  position: relative;
  z-index: 1;
  inline-size: 100%;
  block-size: 100%;
  overflow: hidden;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
  border-radius: 0.4375rem;
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.06));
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
  color: var(--mp-muted-fg, rgba(var(--v-theme-on-surface), 0.5));
}

.cv-poster--tinted .cv-poster__placeholder {
  background: var(--mp-primary-soft, rgba(var(--v-theme-primary), 0.12));
  color: var(--mp-primary-fg, rgb(var(--v-theme-primary)));
}

.cv-poster--alert .cv-poster__placeholder {
  background: var(--mp-warning-soft, rgba(var(--v-theme-warning), 0.14));
  color: var(--mp-warning-fg, rgb(var(--v-theme-warning)));
}

.cv-poster__badge {
  position: absolute;
  inset-block-end: 0.2rem;
  inset-inline-end: 0.2rem;
  padding: 0.05rem 0.3rem;
  border-radius: 0.25rem;
  background: rgba(13, 14, 17, 0.84);
  color: var(--mp-on-media, #f8fafc);
  font-size: 0.625rem;
  font-weight: 700;
  line-height: 1.25;
  white-space: nowrap;
}
</style>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import type { CollagePosterSource } from '@/types/cirvel'

const props = withDefaults(
  defineProps<{
    posters: readonly CollagePosterSource[]
    loading?: 'lazy' | 'eager'
  }>(),
  { loading: 'eager' },
)

const emit = defineEmits<{
  exhausted: []
  leadSrc: [src: string | undefined]
}>()

const slotStates = ref<Record<number, 'fallback' | 'broken'>>({})

const boundedPosters = computed(() => props.posters.slice(0, 4))
const postersKey = computed(() => boundedPosters.value.map(p => `${p.primary}|${p.fallback ?? ''}`).join('\n'))

watch(postersKey, () => {
  slotStates.value = {}
})

const validSlots = computed(() => {
  const out: Array<{ index: number; src: string }> = []
  for (let i = 0; i < boundedPosters.value.length; i += 1) {
    const item = boundedPosters.value[i]
    const st = slotStates.value[i]
    if (st === 'broken') continue
    const src = st === 'fallback' ? item.fallback : item.primary || item.fallback
    if (!src) continue
    out.push({ index: i, src })
  }
  return out
})

const mode = computed<'grid' | 'single' | 'empty'>(() =>
  validSlots.value.length >= 2 ? 'grid' : validSlots.value.length === 1 ? 'single' : 'empty',
)

const gridStyle = computed(() => ({
  '--cv-collage-cols': String(validSlots.value.length),
}))

function handleSlotError(slotIndex: number, failedSrc: string) {
  const item = boundedPosters.value[slotIndex]
  if (!item) return
  const cur = slotStates.value[slotIndex]
  const expectedSrc = cur === 'fallback' ? item.fallback : item.primary || item.fallback
  // 同一失败地址不重复推进状态机，避免主图与倒影并发失败跳过 fallback。
  if (failedSrc !== expectedSrc) return
  const nextState: 'fallback' | 'broken' =
    !cur && item.fallback && item.fallback !== item.primary ? 'fallback' : 'broken'
  slotStates.value = { ...slotStates.value, [slotIndex]: nextState }
}

watch(
  validSlots,
  slots => {
    emit('leadSrc', slots[0]?.src)
    if (slots.length === 0) emit('exhausted')
  },
  { immediate: true },
)
</script>

<template>
  <div class="cv-collage" :data-collage-mode="mode" :data-collage-count="validSlots.length" aria-hidden="true">
    <div v-if="mode === 'grid'" class="cv-collage__stage" :style="gridStyle">
      <div class="cv-collage__posters">
        <div v-for="slot in validSlots" :key="`p:${slot.index}`" class="cv-collage__slot">
          <img
            :src="slot.src"
            alt=""
            class="cv-collage__img"
            :loading="loading"
            @error="handleSlotError(slot.index, slot.src)"
          />
        </div>
      </div>
      <div class="cv-collage__reflections">
        <div v-for="slot in validSlots" :key="`r:${slot.index}`" class="cv-collage__ref-slot">
          <img :src="slot.src" alt="" class="cv-collage__ref-img" :loading="loading" />
        </div>
      </div>
    </div>

    <img
      v-else-if="mode === 'single'"
      :src="validSlots[0].src"
      alt=""
      class="cv-collage__single"
      :loading="loading"
      @error="handleSlotError(validSlots[0].index, validSlots[0].src)"
    />
  </div>
</template>

<style scoped>
/* 根类使用 :where() 降权，确保联邦 CSS 加载顺序不会让组件默认尺寸覆盖父级舞台定位类。 */
:where(.cv-collage) {
  position: relative;
  inline-size: 100%;
  block-size: 100%;
  overflow: hidden;
  background: #11151b;
}

.cv-collage__stage {
  display: grid;
  grid-template-rows: minmax(0, 72fr) minmax(0, 28fr);
  row-gap: 3px;
  inline-size: 100%;
  block-size: 100%;
  padding-inline: 2.5%;
  padding-block-start: 2.5%;
  box-sizing: border-box;
}

.cv-collage__posters,
.cv-collage__reflections {
  display: grid;
  grid-template-columns: repeat(var(--cv-collage-cols, 4), minmax(0, 1fr));
  column-gap: 2%;
  min-block-size: 0;
}

.cv-collage__slot {
  min-inline-size: 0;
  min-block-size: 0;
  overflow: hidden;
  border-radius: 4px 4px 0 0;
  background: #19202a;
}

.cv-collage__img {
  display: block;
  inline-size: 100%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 20%;
}

/* 渐变遮罩加在未翻转的容器上，保证透明度自上而下淡出而非随子图倒置。 */
.cv-collage__reflections {
  opacity: 0.42;
  pointer-events: none;
  -webkit-mask-image: linear-gradient(to bottom, rgba(0, 0, 0, 0.85), transparent 88%);
  mask-image: linear-gradient(to bottom, rgba(0, 0, 0, 0.85), transparent 88%);
}

.cv-collage__ref-slot {
  position: relative;
  min-inline-size: 0;
  min-block-size: 0;
  overflow: hidden;
}

/* 与上排 72:28 保持同一渲染高度与裁切锚点，垂直翻转后顶边严格镜像上排底边。 */
.cv-collage__ref-img {
  position: absolute;
  inset-block-start: 0;
  inset-inline-start: 0;
  display: block;
  inline-size: 100%;
  block-size: calc(72 / 28 * 100%);
  object-fit: cover;
  object-position: center 20%;
  transform: scaleY(-1);
}

.cv-collage__single {
  display: block;
  inline-size: 100%;
  block-size: 100%;
  object-fit: cover;
  object-position: center 22%;
}
</style>

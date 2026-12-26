<script setup lang="ts">
import { computed } from 'vue'
import { useTheme } from 'vuetify'

// 路径直接取自 Cirvel brand/cirvel-wordmark-*.svg，深色用薄荷白、浅色用深墨，不拉伸、不改字距、不加阴影。
const props = withDefaults(
  defineProps<{
    height?: number
    tone?: 'auto' | 'light' | 'dark'
  }>(),
  {
    height: 15,
    tone: 'auto',
  },
)

const theme = useTheme()

const strokeColor = computed(() => {
  if (props.tone === 'light') return '#e6f0ef'
  if (props.tone === 'dark') return '#0f2a2a'
  return theme.current.value.dark ? '#e6f0ef' : '#0f2a2a'
})
</script>

<template>
  <svg
    :style="{ height: `${height}px`, width: 'auto' }"
    viewBox="0 0 255.35 72"
    role="img"
    aria-label="Cirvel"
    class="cirvel-wordmark"
  >
    <path
      d="M54.35,9.79 A32 32 0 1 0 54.35,62.21 M75.35,26 V68 M75.35,8 v0 M96.35,26 V68 M96.35,47 A19 19 0 0 1 115.35,26 M131.35,26 L150.35,68 L169.35,26 M188.35,47 H230.35 A21 21 0 1 0 224.2,61.85 M251.35,4 V68"
      fill="none"
      :stroke="strokeColor"
      stroke-width="8"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
  </svg>
</template>

<style scoped>
.cirvel-wordmark {
  display: block;
  flex: 0 0 auto;
}
</style>

<script setup lang="ts">
// 路径直接取自 Cirvel brand/cirvel-mark.svg，保持原比例且不加阴影或描边。
withDefaults(
  defineProps<{
    size?: number
  }>(),
  {
    size: 28,
  },
)
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 64 64" aria-hidden="true" class="cirvel-mark">
    <rect width="64" height="64" rx="16" fill="#0f5c6e" />
    <path d="M44 22a14 14 0 1 0 0 20" fill="none" stroke="#e6f0ef" stroke-width="6" stroke-linecap="round" />
    <circle cx="46" cy="32" r="4" fill="#7fd6c8" />
  </svg>
</template>

<style scoped>
.cirvel-mark {
  display: block;
  flex: 0 0 auto;
}
</style>

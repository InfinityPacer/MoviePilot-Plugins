<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import { formatMaskedKey } from '@/data/configModel'
import { copyToClipboard } from '@/data/hostBridge'

const props = withDefaults(
  defineProps<{
    pluginKey: string
    tone?: 'surface' | 'stage'
    canRotate?: boolean
    rotating?: boolean
    rotateDisabled?: boolean
    rotateHint?: string | null
    autoRevealOnChange?: boolean
  }>(),
  {
    tone: 'surface',
    canRotate: false,
    rotating: false,
    rotateDisabled: false,
    rotateHint: null,
    autoRevealOnChange: false,
  },
)

const emit = defineEmits<{ rotate: []; copyFailed: [] }>()

const revealed = ref(false)
const copied = ref(false)
let copyTimer: ReturnType<typeof setTimeout> | undefined

watch(
  () => props.pluginKey,
  (next, prev) => {
    if (props.autoRevealOnChange && prev && next && next !== prev) revealed.value = true
  },
)
onBeforeUnmount(() => copyTimer && clearTimeout(copyTimer))

const displayKey = computed(() =>
  props.pluginKey ? formatMaskedKey(props.pluginKey, revealed.value) : '启用插件后自动生成密钥',
)

async function handleCopy() {
  if (!props.pluginKey) return
  if (!(await copyToClipboard(props.pluginKey))) {
    emit('copyFailed')
    return
  }
  copied.value = true
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => (copied.value = false), 1800)
}
</script>

<template>
  <div class="d-flex flex-column ga-2 cv-min-0">
    <div class="cv-keybox" :class="`cv-keybox--${tone}`">
      <code class="cv-mono cv-keybox__val">{{ displayKey }}</code>
      <div class="cv-keybox__actions">
        <VBtn
          v-if="pluginKey"
          :color="tone === 'stage' ? undefined : 'default'"
          size="small"
          :variant="tone === 'stage' ? 'outlined' : 'text'"
          :class="{ 'cv-btn-ghost': tone === 'stage' }"
          @click="revealed = !revealed"
        >
          <VIcon :icon="revealed ? 'mdi-eye-off-outline' : 'mdi-eye-outline'" size="15" start />{{
            revealed ? '隐藏' : '显示'
          }}
        </VBtn>
        <VBtn
          :color="tone === 'stage' ? undefined : 'primary'"
          size="small"
          :variant="tone === 'stage' ? 'outlined' : 'tonal'"
          :class="{ 'cv-btn-tide': tone === 'stage' }"
          :disabled="!pluginKey"
          @click="handleCopy"
        >
          <VIcon :icon="copied ? 'mdi-check' : 'mdi-content-copy'" size="14" start />{{ copied ? '已复制' : '复制' }}
        </VBtn>
        <VBtn
          v-if="canRotate"
          color="default"
          size="small"
          variant="text"
          :disabled="rotateDisabled"
          :loading="rotating"
          @click="emit('rotate')"
        >
          <VIcon icon="mdi-refresh" size="16" start />换新
        </VBtn>
      </div>
    </div>
    <div v-if="canRotate && rotateHint" class="cv-action-hint">{{ rotateHint }}</div>
  </div>
</template>

<style scoped>
.cv-keybox {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.625rem 0.75rem;
  padding: 0.5625rem 0.625rem 0.5625rem 0.875rem;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  border-radius: var(--app-control-radius, 0.75rem);
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.04));
}
.cv-keybox--stage {
  flex-direction: column;
  align-items: stretch;
  gap: 0.5rem;
  padding: 0.55rem 0.65rem 0.55rem 0.75rem;
  border-color: rgba(255, 255, 255, 0.12);
  border-radius: 0.625rem;
  background: rgba(10, 14, 18, 0.84);
}
.cv-keybox__val {
  flex: 1 1 11rem;
  min-inline-size: 0;
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
  font-size: 0.84rem;
  overflow-wrap: anywhere;
  user-select: all;
}
.cv-keybox--stage .cv-keybox__val {
  flex: none;
  overflow: hidden;
  color: rgba(240, 247, 247, 0.92);
  font-size: 0.78rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cv-keybox__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.35rem;
}
.cv-keybox--stage .cv-keybox__actions {
  justify-content: flex-end;
}
.cv-btn-ghost {
  border-color: rgba(255, 255, 255, 0.16);
  background: rgba(255, 255, 255, 0.06);
  color: rgba(235, 242, 242, 0.92);
}
.cv-btn-tide {
  border-color: rgba(127, 214, 200, 0.44);
  background: rgba(127, 214, 200, 0.16);
  color: #7fd6c8;
}
@container (width <= 600px) {
  .cv-keybox--surface .cv-keybox__actions {
    inline-size: 100%;
    justify-content: flex-end;
  }
}
</style>

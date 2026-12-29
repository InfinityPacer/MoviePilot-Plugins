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
        <template v-if="tone === 'stage'">
          <button v-if="pluginKey" type="button" class="cv-stage-key-btn cv-btn-ghost" @click="revealed = !revealed">
            <VIcon :icon="revealed ? 'mdi-eye-off-outline' : 'mdi-eye-outline'" size="15" aria-hidden="true" />
            <span>{{ revealed ? '隐藏' : '显示' }}</span>
          </button>
          <button type="button" class="cv-stage-key-btn cv-btn-tide" :disabled="!pluginKey" @click="handleCopy">
            <VIcon :icon="copied ? 'mdi-check' : 'mdi-content-copy'" size="14" aria-hidden="true" />
            <span>{{ copied ? '已复制' : '复制' }}</span>
          </button>
        </template>
        <template v-else>
          <VBtn v-if="pluginKey" color="default" size="small" variant="text" @click="revealed = !revealed">
            <VIcon :icon="revealed ? 'mdi-eye-off-outline' : 'mdi-eye-outline'" size="15" start />{{
              revealed ? '隐藏' : '显示'
            }}
          </VBtn>
          <VBtn color="primary" size="small" variant="tonal" :disabled="!pluginKey" @click="handleCopy">
            <VIcon :icon="copied ? 'mdi-check' : 'mdi-content-copy'" size="14" start />{{ copied ? '已复制' : '复制' }}
          </VBtn>
        </template>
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
.cv-stage-key-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.3rem;
  appearance: none;
  margin: 0;
  min-block-size: 1.75rem;
  padding: 0.25rem 0.65rem;
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 0.45rem;
  background: rgba(11, 15, 19, 0.78);
  color: #f2f7f7;
  font-family: inherit;
  font-size: 0.8125rem;
  font-weight: 500;
  line-height: 1.2;
  white-space: nowrap;
  cursor: pointer;
  user-select: none;
  transition:
    background-color 160ms ease,
    border-color 160ms ease,
    color 160ms ease,
    opacity 160ms ease;
}
.cv-stage-key-btn :deep(.v-icon) {
  color: currentColor;
}
.cv-stage-key-btn:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.85);
  outline-offset: 2px;
}
.cv-stage-key-btn:disabled {
  opacity: 0.48;
  cursor: not-allowed;
}
.cv-btn-ghost:hover:not(:disabled) {
  border-color: rgba(255, 255, 255, 0.34);
  background: rgba(20, 27, 34, 0.9);
  color: #ffffff;
}
.cv-btn-tide {
  border-color: rgba(127, 214, 200, 0.48);
  background: rgba(18, 38, 38, 0.88);
  color: #7fd6c8;
}
.cv-btn-tide:hover:not(:disabled) {
  border-color: rgba(127, 214, 200, 0.72);
  background: rgba(24, 52, 52, 0.94);
  color: #9de4d8;
}
@container (width <= 600px) {
  .cv-keybox--surface .cv-keybox__actions {
    inline-size: 100%;
    justify-content: flex-end;
  }
}
@media (prefers-reduced-motion: reduce) {
  .cv-stage-key-btn {
    transition: none;
  }
}
</style>

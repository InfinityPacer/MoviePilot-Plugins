<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const props = withDefaults(
  defineProps<{
    dirtyCount: number
    saving?: boolean
    blocked?: string | null
    error?: string | null
    mode?: 'page' | 'dialog'
  }>(),
  { saving: false, blocked: null, error: null, mode: 'page' },
)
const emit = defineEmits<{ save: []; discard: [] }>()

const visible = computed(() => props.dirtyCount > 0 || Boolean(props.error))
const keyboardOpen = ref(false)
const statusTone = computed<'error' | 'blocked' | 'saving' | 'dirty'>(() =>
  props.error ? 'error' : props.saving ? 'saving' : props.dirtyCount > 0 && props.blocked ? 'blocked' : 'dirty',
)
const statusText = computed(() =>
  props.error
    ? props.error
    : props.saving
      ? '正在保存…'
      : props.dirtyCount > 0 && props.blocked
        ? props.blocked
        : props.dirtyCount > 0
          ? `${props.dirtyCount} 项修改尚未保存`
          : '',
)

function updateKeyboard() {
  if (typeof window !== 'undefined' && window.visualViewport) {
    keyboardOpen.value = window.innerHeight - window.visualViewport.height > 120
  }
}

onMounted(() => {
  updateKeyboard()
  window.visualViewport?.addEventListener('resize', updateKeyboard)
})
onBeforeUnmount(() => window.visualViewport?.removeEventListener('resize', updateKeyboard))
</script>

<template>
  <Transition name="cv-savebar-slide">
    <div
      v-if="visible"
      :class="[
        props.mode === 'page' ? 'cv-savebar-wrap--page' : 'cv-savebar-wrap--dialog',
        { 'cv-savebar-wrap--static': keyboardOpen },
      ]"
    >
      <div
        class="cv-savebar-card"
        :class="{ 'cv-savebar-card--dialog': props.mode === 'dialog' }"
        role="region"
        aria-label="保存设置"
      >
        <p class="cv-savebar__text cv-num" :class="`cv-savebar__text--${statusTone}`" role="status" aria-live="polite">
          <VIcon
            v-if="statusTone === 'error'"
            icon="mdi-alert-circle-outline"
            size="16"
            class="cv-no-shrink"
            aria-hidden="true"
          />
          <VIcon
            v-else-if="statusTone === 'blocked'"
            icon="mdi-information-outline"
            size="16"
            class="cv-no-shrink"
            aria-hidden="true"
          />
          <span>{{ statusText }}</span>
        </p>
        <div v-if="props.dirtyCount > 0" class="d-flex align-center ga-2 ms-auto flex-shrink-0">
          <VBtn color="default" size="small" variant="text" :disabled="props.saving" @click="emit('discard')"
            >放弃</VBtn
          >
          <VBtn
            color="primary"
            size="small"
            variant="flat"
            :loading="props.saving"
            :disabled="props.saving || Boolean(props.blocked)"
            @click="emit('save')"
          >
            {{ props.saving ? '保存中' : '保存' }}
          </VBtn>
        </div>
      </div>
    </div>
  </Transition>
</template>

<style scoped>
/* 桌面端维持 1rem 边距，移动端才应用宿主底部避让令牌与安全区。 */
.cv-savebar-wrap--page {
  position: sticky;
  inset-block-end: 1rem;
  z-index: 25;
  margin-block-start: 1.25rem;
}
.cv-savebar-wrap--dialog {
  position: sticky;
  inset-block-end: 0;
  z-index: 12;
  border-block-start: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  background: rgb(var(--v-theme-surface));
  padding-block-end: env(safe-area-inset-bottom, 0px);
}
.cv-savebar-wrap--static {
  position: static;
  margin-block-start: 1rem;
}

.cv-savebar-card {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.625rem 0.875rem;
  padding: 0.6875rem 0.75rem 0.6875rem 1.0625rem;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.14));
  border-radius: var(--app-surface-radius, 1rem);
  background: rgb(var(--v-theme-surface));
  box-shadow: var(--app-overlay-shadow, 0 12px 28px rgba(15, 23, 42, 0.16));
}
.cv-savebar-card--dialog {
  max-inline-size: 54rem;
  margin-inline: auto;
  padding: 0.75rem 1.5rem;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
}

:global([data-theme='glass']) .cv-savebar-card:not(.cv-savebar-card--dialog) {
  border-color: var(--mp-reading-border, rgba(255, 255, 255, 0.18));
  background: rgba(var(--mp-popover-rgb, 24, 26, 32), 0.94);
  box-shadow:
    0 14px 36px rgba(0, 0, 0, 0.56),
    inset 0 1px 0 rgba(255, 255, 255, 0.08);
}
:global([data-theme='glass'][data-glass-color-scheme='light']) .cv-savebar-card:not(.cv-savebar-card--dialog) {
  border-color: var(--mp-reading-border, rgba(15, 23, 42, 0.14));
  background: rgba(var(--mp-popover-rgb, 255, 255, 255), 0.96);
  box-shadow:
    0 12px 30px rgba(15, 23, 42, 0.14),
    inset 0 1px 0 rgba(255, 255, 255, 0.92);
}
:global([data-theme='glass']) .cv-savebar-wrap--dialog {
  border-block-start-color: var(--mp-reading-border, rgba(255, 255, 255, 0.14));
  background: rgba(var(--mp-popover-rgb, 24, 26, 32), 0.96);
}
:global([data-theme='glass'][data-glass-color-scheme='light']) .cv-savebar-wrap--dialog {
  border-block-start-color: var(--mp-reading-border, rgba(15, 23, 42, 0.12));
  background: rgba(var(--mp-popover-rgb, 255, 255, 255), 0.96);
}

.cv-savebar__text {
  display: inline-flex;
  flex: 1 1 10rem;
  align-items: center;
  gap: 0.4rem;
  margin: 0;
  min-inline-size: 0;
  color: rgba(var(--v-theme-on-surface), 0.86);
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 500;
  line-height: 1.4;
}
.cv-savebar__text--blocked {
  color: var(--mp-primary-fg, rgb(var(--v-theme-primary)));
}
.cv-savebar__text--error {
  color: var(--mp-destructive-fg, rgb(var(--v-theme-error)));
}

.cv-savebar-slide-enter-active,
.cv-savebar-slide-leave-active {
  transition:
    opacity 180ms cubic-bezier(0.2, 0.8, 0.2, 1),
    transform 200ms cubic-bezier(0.2, 0.8, 0.2, 1);
}
.cv-savebar-slide-enter-from,
.cv-savebar-slide-leave-to {
  opacity: 0;
  transform: translateY(10px);
}

@media (width <= 960px) {
  .cv-savebar-wrap--page {
    inset-block-end: calc(var(--mp-bottom-clearance, 5.5rem) + env(safe-area-inset-bottom, 0px));
  }
}
@media (width <= 600px) {
  .cv-savebar-card {
    padding: 0.625rem 0.625rem 0.625rem 0.9375rem;
  }
  .cv-savebar-card--dialog {
    padding: 0.6875rem 0.75rem;
  }
}
@media (prefers-reduced-motion: reduce) {
  .cv-savebar-slide-enter-active,
  .cv-savebar-slide-leave-active {
    transition: none;
  }
}
</style>

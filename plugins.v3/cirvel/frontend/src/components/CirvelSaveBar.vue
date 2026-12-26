<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    dirtyCount: number
    saving?: boolean
    blocked?: string | null
    error?: string | null
    /** page 为独立设置页悬浮底条，dialog 为设置弹窗贴底操作栏。 */
    mode?: 'page' | 'dialog'
  }>(),
  {
    saving: false,
    blocked: null,
    error: null,
    mode: 'page',
  },
)

const emit = defineEmits<{
  save: []
  discard: []
}>()

const visible = computed(() => props.dirtyCount > 0 || Boolean(props.error))
const wrapRef = ref<HTMLElement | null>(null)
const bottomClearancePx = ref<number | null>(null)
const keyboardOpen = ref(false)
let measureRaf = 0
let resizeObserver: ResizeObserver | null = null
let rootObserver: MutationObserver | null = null

const statusTone = computed<'error' | 'blocked' | 'saving' | 'dirty'>(() => {
  if (props.error) return 'error'
  if (props.saving) return 'saving'
  if (props.dirtyCount > 0 && props.blocked) return 'blocked'
  return 'dirty'
})

const statusText = computed(() => {
  if (props.error) return props.error
  if (props.saving) return '正在保存…'
  if (props.dirtyCount > 0 && props.blocked) return props.blocked
  if (props.dirtyCount > 0) return `${props.dirtyCount} 项修改尚未保存`
  return ''
})

const pageStyle = computed<Record<string, string>>(() => {
  if (props.mode !== 'page' || keyboardOpen.value || bottomClearancePx.value === null) {
    return {} as Record<string, string>
  }
  return { '--cv-savebar-bottom': `${bottomClearancePx.value}px` }
})

function isElementVisible(el: HTMLElement | null): el is HTMLElement {
  if (!el || !el.isConnected) return false
  if (el.getClientRects().length === 0) return false
  const style = window.getComputedStyle(el)
  return style.display !== 'none' && style.visibility !== 'hidden' && Number(style.opacity || '1') > 0
}

/** 测量宿主底部导航与底角悬浮按钮占位，使保存条在手机上稳稳让开底栏与悬浮按钮。 */
function measureBottomEnvironment() {
  measureRaf = 0
  if (typeof window === 'undefined' || typeof document === 'undefined') return

  const vv = window.visualViewport
  keyboardOpen.value = Boolean(vv && window.innerHeight - vv.height > 120)

  if (props.mode !== 'page' || keyboardOpen.value) {
    bottomClearancePx.value = null
    return
  }

  const vh = window.innerHeight
  const isCompact = window.innerWidth <= 960
  let clearance = 16

  const footerDock = document.querySelector<HTMLElement>('.footer-nav-container')
  if (isElementVisible(footerDock)) {
    const dockCard = footerDock.querySelector<HTMLElement>('[data-footer-nav-role], .footer-nav-card') ?? footerDock
    const rect = dockCard.getBoundingClientRect()
    if (rect.height > 0 && rect.top < vh) {
      clearance = Math.max(clearance, Math.ceil(vh - rect.top) + 10)
    }
  }

  if (isCompact) {
    const floatingCandidates = Array.from(
      document.querySelectorAll<HTMLElement>('.compact-fab-stack, .agent-assistant-fab'),
    )
    for (const el of floatingCandidates) {
      if (!isElementVisible(el)) continue
      const rect = el.getBoundingClientRect()
      // 仅避让停靠在屏幕底部的悬浮按钮，忽略停在中上方的可拖拽助手。
      if (rect.height > 0 && rect.bottom >= vh - 96 && vh - rect.top <= 160) {
        clearance = Math.max(clearance, Math.ceil(vh - rect.top) + 10)
      }
    }
  }

  bottomClearancePx.value = clearance > 16 ? clearance : null
}

function scheduleMeasure() {
  if (typeof window === 'undefined' || measureRaf) return
  measureRaf = window.requestAnimationFrame(measureBottomEnvironment)
}

function handleFocusIn(event: FocusEvent) {
  if (!visible.value || keyboardOpen.value) return
  const target = event.target
  if (!(target instanceof HTMLElement)) return
  if (!target.matches('input, textarea, select, [contenteditable="true"]')) return

  window.requestAnimationFrame(() => {
    measureBottomEnvironment()
    if (keyboardOpen.value || !wrapRef.value) return
    const barRect = wrapRef.value.getBoundingClientRect()
    const inputRect = target.getBoundingClientRect()
    const overlap = inputRect.bottom - (barRect.top - 16)
    if (overlap > 0 && barRect.height > 0) {
      const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      const scrollParent = props.mode === 'dialog' ? wrapRef.value.closest('.v-card-text') : null
      if (scrollParent instanceof HTMLElement) {
        scrollParent.scrollBy({ top: overlap + 16, behavior: reduced ? 'auto' : 'smooth' })
      } else {
        window.scrollBy({ top: overlap + 16, behavior: reduced ? 'auto' : 'smooth' })
      }
    }
  })
}

onMounted(() => {
  if (typeof window === 'undefined') return
  measureBottomEnvironment()
  window.addEventListener('resize', scheduleMeasure, { passive: true })
  window.visualViewport?.addEventListener('resize', scheduleMeasure)
  window.visualViewport?.addEventListener('scroll', scheduleMeasure)
  document.addEventListener('focusin', handleFocusIn, true)

  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(scheduleMeasure)
    const footerDock = document.querySelector<HTMLElement>('.footer-nav-container')
    if (footerDock) resizeObserver.observe(footerDock)
  }
  if (typeof MutationObserver !== 'undefined') {
    rootObserver = new MutationObserver(scheduleMeasure)
    rootObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme-customizer-open', 'data-agent-assistant-open', 'data-native-chrome'],
    })
  }
})

onBeforeUnmount(() => {
  if (typeof window === 'undefined') return
  if (measureRaf) window.cancelAnimationFrame(measureRaf)
  window.removeEventListener('resize', scheduleMeasure)
  window.visualViewport?.removeEventListener('resize', scheduleMeasure)
  window.visualViewport?.removeEventListener('scroll', scheduleMeasure)
  document.removeEventListener('focusin', handleFocusIn, true)
  resizeObserver?.disconnect()
  rootObserver?.disconnect()
})

watch(visible, next => {
  if (next) scheduleMeasure()
})
</script>

<template>
  <Transition name="cv-savebar-slide">
    <div
      v-if="visible"
      ref="wrapRef"
      class="cv-savebar-wrap"
      :class="{
        'cv-savebar-wrap--page': props.mode === 'page',
        'cv-savebar-wrap--dialog': props.mode === 'dialog',
        'cv-savebar-wrap--static': keyboardOpen,
      }"
      :style="pageStyle"
    >
      <div
        class="cv-savebar-card"
        :class="{ 'cv-savebar-card--dialog': props.mode === 'dialog' }"
        role="region"
        aria-label="保存设置"
      >
        <p
          class="cv-savebar__text cv-num"
          :class="{
            'cv-savebar__text--error': statusTone === 'error',
            'cv-savebar__text--blocked': statusTone === 'blocked',
          }"
          role="status"
          aria-live="polite"
        >
          <VIcon
            v-if="statusTone === 'error'"
            icon="mdi-alert-circle-outline"
            size="16"
            class="cv-savebar__icon"
            aria-hidden="true"
          />
          <VIcon
            v-else-if="statusTone === 'blocked'"
            icon="mdi-information-outline"
            size="16"
            class="cv-savebar__icon"
            aria-hidden="true"
          />
          <span>{{ statusText }}</span>
        </p>

        <div v-if="props.dirtyCount > 0" class="cv-savebar__actions">
          <VBtn color="default" size="small" variant="text" :disabled="props.saving" @click="emit('discard')">
            放弃
          </VBtn>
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
/* 独立页模式：贴合设置内容区宽度，自然流位于最后一张设置卡下方，不遮挡最后一项且零 backdrop-filter。 */
.cv-savebar-wrap--page {
  --cv-savebar-bottom: max(1rem, calc(env(safe-area-inset-bottom, 0px) + 1rem));

  position: sticky;
  inset-block-end: var(--cv-savebar-bottom);
  z-index: 25;
  margin-block-start: 1.25rem;
}

/* 弹窗模式：贴在弹窗滚动区底部，与弹窗吸顶顶栏对齐。 */
.cv-savebar-wrap--dialog {
  position: sticky;
  inset-block-end: 0;
  z-index: 12;
  border-block-start: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  background: rgb(var(--v-theme-surface));
  padding-block-end: env(safe-area-inset-bottom, 0px);
}

/* 虚拟键盘弹起时退回静态定位，绝不浮在正在输入的表单框之上。 */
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

/* 玻璃主题下使用高不透明度宿主底色，不用 backdrop-filter，保证复杂壁纸与滚动内容之上依然清晰。 */
:global(html[data-theme='glass']:not([data-glass-color-scheme='light']))
  .cv-savebar-card:not(.cv-savebar-card--dialog) {
  border-color: var(--mp-reading-border, rgba(255, 255, 255, 0.18));
  background: rgba(var(--mp-popover-rgb, 24, 26, 32), 0.94);
  box-shadow:
    0 14px 36px rgba(0, 0, 0, 0.56),
    inset 0 1px 0 rgba(255, 255, 255, 0.08);
}

:global(html[data-theme='glass'][data-glass-color-scheme='light']) .cv-savebar-card:not(.cv-savebar-card--dialog) {
  border-color: var(--mp-reading-border, rgba(15, 23, 42, 0.14));
  background: rgba(var(--mp-popover-rgb, 255, 255, 255), 0.96);
  box-shadow:
    0 12px 30px rgba(15, 23, 42, 0.14),
    inset 0 1px 0 rgba(255, 255, 255, 0.92);
}

:global(html[data-theme='glass']:not([data-glass-color-scheme='light'])) .cv-savebar-wrap--dialog {
  border-block-start-color: var(--mp-reading-border, rgba(255, 255, 255, 0.14));
  background: rgba(var(--mp-popover-rgb, 24, 26, 32), 0.96);
}

:global(html[data-theme='glass'][data-glass-color-scheme='light']) .cv-savebar-wrap--dialog {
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

.cv-savebar__icon {
  flex: 0 0 auto;
}

.cv-savebar__actions {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 0.375rem;
  margin-inline-start: auto;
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

<script setup lang="ts">
import { ref } from 'vue'

import CirvelSaveBar from '@/components/CirvelSaveBar.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'
import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import type { HostPluginApi, HostPluginSdk, SettingsSaveBarState } from '@/types/cirvel'

const props = withDefaults(
  defineProps<{
    initialConfig?: Record<string, unknown> | null
    api?: HostPluginApi
    hostSdk?: HostPluginSdk | null
    pluginId?: string
    sourcePluginId?: string
    nativeSubscribe?: ((...args: unknown[]) => unknown) | null
  }>(),
  {
    initialConfig: null,
    api: () => ({}),
    hostSdk: null,
    pluginId: 'Cirvel',
    sourcePluginId: '',
    nativeSubscribe: null,
  },
)

const emit = defineEmits<{
  switch: []
  close: []
  layout: [{ maxWidth: string }]
}>()

// 与状态弹窗统一 58rem，切换状态与设置时不跳宽，网盘目录对应列宽更充裕。
emit('layout', { maxWidth: '58rem' })

const panelRef = ref<InstanceType<typeof SettingsPanel> | null>(null)
const saveBarState = ref<SettingsSaveBarState>({
  dirtyCount: 0,
  saving: false,
  blockedReason: null,
  saveError: null,
})

async function handleLeave(action: 'switch' | 'close') {
  const canLeave = (await panelRef.value?.confirmLeaveIfDirty()) ?? true
  if (!canLeave) return
  if (action === 'switch') emit('switch')
  else emit('close')
}

async function handleSubmit() {
  if (saveBarState.value.dirtyCount === 0 || saveBarState.value.saving || saveBarState.value.blockedReason) return
  await panelRef.value?.commitSave()
}
</script>

<template>
  <section class="cv-dialog-config">
    <form @submit.prevent="handleSubmit">
      <header class="cv-dialog-head">
        <div class="cv-dialog-head__inner">
          <div class="cv-dialog-head__brand">
            <CirvelMark :size="28" />
            <CirvelWordmark :height="15" />
            <span class="text-medium-emphasis cv-hide-xs">·</span>
            <span class="text-body-2 text-medium-emphasis cv-hide-xs">设置</span>
          </div>

          <div class="cv-dialog-head__actions">
            <VBtn
              color="default"
              href="https://cirvel.tidewren.com"
              rel="noopener noreferrer"
              size="small"
              target="_blank"
              variant="text"
              class="cv-docs-link cv-hide-xs"
            >
              <VIcon icon="mdi-book-open-page-variant-outline" size="16" start />
              教程
            </VBtn>

            <VBtn
              aria-label="打开 Cirvel 教程"
              color="default"
              href="https://cirvel.tidewren.com"
              rel="noopener noreferrer"
              icon
              size="small"
              target="_blank"
              variant="text"
              class="cv-docs-link cv-show-xs"
            >
              <VIcon icon="mdi-book-open-page-variant-outline" size="18" />
            </VBtn>

            <VBtn color="default" size="small" variant="text" class="cv-compact-btn" @click="handleLeave('switch')">
              <VIcon icon="mdi-pulse" size="17" start class="cv-hide-xs" />
              状态
            </VBtn>

            <VBtn aria-label="关闭" color="default" icon size="small" variant="text" @click="handleLeave('close')">
              <VIcon icon="mdi-close" size="19" />
            </VBtn>
          </div>
        </div>
      </header>

      <div class="cv-dialog-body">
        <SettingsPanel
          ref="panelRef"
          :initial-config="props.initialConfig"
          :api="props.api"
          :host-sdk="props.hostSdk"
          :plugin-id="props.pluginId"
          nested-in-dialog
          @update:save-state="saveBarState = $event"
        />
      </div>

      <CirvelSaveBar
        mode="dialog"
        :dirty-count="saveBarState.dirtyCount"
        :saving="saveBarState.saving"
        :blocked="saveBarState.blockedReason"
        :error="saveBarState.saveError"
        @save="panelRef?.commitSave()"
        @discard="panelRef?.discardChanges()"
      />
    </form>
  </section>
</template>

<style scoped>
.cv-dialog-config {
  container-type: inline-size;
  min-inline-size: 0;
}

/* 弹窗顶栏吸顶，长设置页滚动时保存与关闭始终可见 */
.cv-dialog-head {
  position: sticky;
  inset-block-start: 0;
  z-index: 10;
  border-block-end: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  background: rgb(var(--v-theme-surface));
}

.cv-dialog-head__inner,
.cv-dialog-body {
  max-inline-size: 54rem;
  margin-inline: auto;
  padding-inline: 1.5rem;
}

.cv-dialog-head__inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  min-block-size: 3.75rem;
  padding-block: 0.5rem;
}

.cv-dialog-head__brand,
.cv-dialog-head__actions {
  display: flex;
  align-items: center;
  gap: 0.375rem;
  min-inline-size: 0;
  flex-shrink: 0;
}

.cv-docs-link {
  opacity: 0.72;
}

.cv-docs-link:hover {
  opacity: 1;
}

.cv-show-xs {
  display: none;
}

.cv-dialog-body {
  padding-block: 1.25rem 1.75rem;
}

@container (width <= 600px) {
  .cv-dialog-head__inner,
  .cv-dialog-body {
    padding-inline: 0.75rem;
  }

  .cv-dialog-head__actions {
    gap: 0.15rem;
  }

  .cv-compact-btn {
    min-inline-size: auto;
    padding-inline: 0.55rem;
  }

  .cv-hide-xs {
    display: none;
  }

  .cv-show-xs {
    display: inline-flex;
  }
}
</style>

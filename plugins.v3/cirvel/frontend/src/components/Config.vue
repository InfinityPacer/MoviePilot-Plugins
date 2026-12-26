<script setup lang="ts">
import { ref } from 'vue'

import SettingsPanel from '@/components/SettingsPanel.vue'
import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import type { CirvelPluginConfig, HostPluginApi, HostPluginSdk } from '@/types/cirvel'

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
  save: [CirvelPluginConfig]
  switch: []
  close: []
  layout: [{ maxWidth: string }]
}>()

emit('layout', { maxWidth: '50rem' })

const panelRef = ref<InstanceType<typeof SettingsPanel> | null>(null)
const isDirty = ref(false)

async function handleLeave(action: 'switch' | 'close') {
  const canLeave = (await panelRef.value?.confirmLeaveIfDirty()) ?? true
  if (!canLeave) return
  if (action === 'switch') emit('switch')
  else emit('close')
}

async function handleSubmit() {
  if (!isDirty.value) return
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
            <span class="text-medium-emphasis">·</span>
            <span class="text-body-2 text-medium-emphasis">设置</span>
          </div>

          <div class="cv-dialog-head__actions">
            <VBtn
              color="default"
              href="https://cirvel.tidewren.com"
              rel="noopener noreferrer"
              size="small"
              target="_blank"
              variant="text"
              class="cv-docs-link"
            >
              <VIcon icon="mdi-book-open-page-variant-outline" size="16" start />
              教程
            </VBtn>

            <VBtn color="default" size="small" variant="text" @click="handleLeave('switch')">
              <VIcon icon="mdi-pulse" size="17" start />
              状态
            </VBtn>

            <VChip v-if="isDirty" color="primary" size="x-small" variant="tonal">未保存</VChip>

            <VBtn
              :color="isDirty ? 'primary' : 'default'"
              :disabled="!isDirty"
              size="small"
              type="submit"
              :variant="isDirty ? 'flat' : 'tonal'"
            >
              保存
            </VBtn>

            <VBtn aria-label="关闭" color="default" icon size="small" variant="text" @click="handleLeave('close')">
              <VIcon icon="mdi-close" size="19" />
            </VBtn>
          </div>
        </div>
      </header>

      <VDivider />

      <div class="cv-dialog-body">
        <SettingsPanel
          ref="panelRef"
          :initial-config="props.initialConfig"
          :api="props.api"
          :host-sdk="props.hostSdk"
          :plugin-id="props.pluginId"
          nested-in-dialog
          @save="emit('save', $event)"
          @update:dirty="isDirty = $event"
        />
      </div>
    </form>
  </section>
</template>

<style scoped>
.cv-dialog-config {
  container-type: inline-size;
  min-inline-size: 0;
}

.cv-dialog-head__inner,
.cv-dialog-body {
  max-inline-size: 46rem;
  margin-inline: auto;
  padding-inline: 1.5rem;
}

.cv-dialog-head__inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  min-block-size: 3.75rem;
  padding-block: 0.625rem;
}

.cv-dialog-head__brand,
.cv-dialog-head__actions {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.cv-docs-link {
  opacity: 0.72;
}

.cv-docs-link:hover {
  opacity: 1;
}

.cv-dialog-body {
  padding-block: 1.25rem 1.75rem;
}

@container (width <= 600px) {
  .cv-dialog-head__inner,
  .cv-dialog-body {
    padding-inline: 0.875rem;
  }
}
</style>

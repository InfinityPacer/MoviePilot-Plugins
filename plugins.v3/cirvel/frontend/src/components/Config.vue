<script setup lang="ts">
import { ref } from 'vue'

import CirvelSaveBar from '@/components/CirvelSaveBar.vue'
import DialogHeader from '@/components/DialogHeader.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'
import type { CirvelPluginConfig, HostPluginApi, HostPluginSdk, SettingsSaveBarState } from '@/types/cirvel'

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
const emit = defineEmits<{ saved: [CirvelPluginConfig]; switch: []; close: []; layout: [{ maxWidth: string }] }>()

emit('layout', { maxWidth: '72rem' })

const panelRef = ref<InstanceType<typeof SettingsPanel> | null>(null)
const saveBarState = ref<SettingsSaveBarState>({ dirtyCount: 0, saving: false, blockedReason: null, saveError: null })

async function handleLeave(action: 'switch' | 'close') {
  if (!((await panelRef.value?.confirmLeaveIfDirty()) ?? true)) return
  if (action === 'switch') emit('switch')
  else emit('close')
}

async function handleSubmit() {
  if (saveBarState.value.dirtyCount > 0 && !saveBarState.value.saving && !saveBarState.value.blockedReason) {
    await panelRef.value?.commitSave()
  }
}
</script>

<template>
  <section class="cv-dialog-config">
    <form @submit.prevent="handleSubmit">
      <DialogHeader
        subtitle="设置"
        show-switch
        switch-label="状态"
        switch-icon="mdi-pulse"
        @switch="handleLeave('switch')"
        @close="handleLeave('close')"
      />
      <div class="cv-dialog-body">
        <SettingsPanel
          ref="panelRef"
          :initial-config="props.initialConfig"
          :api="props.api"
          :host-sdk="props.hostSdk"
          :plugin-id="props.pluginId"
          nested-in-dialog
          @saved="emit('saved', $event)"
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
.cv-dialog-body {
  max-inline-size: 64rem;
  margin-inline: auto;
  padding: 1.25rem 1.5rem 3.75rem;
}
@container (width <= 600px) {
  .cv-dialog-body {
    padding-inline: 0.75rem;
  }
}
</style>

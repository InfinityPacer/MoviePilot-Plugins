<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import CirvelSaveBar from '@/components/CirvelSaveBar.vue'
import DialogHeader from '@/components/DialogHeader.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'
import { createCirvelApi } from '@/data/cirvelApi'
import { useHostBridge } from '@/data/hostBridge'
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

function hasNonEmptyConfig(val: Record<string, unknown> | null | undefined): val is Record<string, unknown> {
  return Boolean(val && typeof val === 'object' && Object.keys(val).length > 0)
}

const bridge = useHostBridge(props)
const cirvelApi = createCirvelApi(bridge.getApi, bridge.getPluginId)
const panelRef = ref<InstanceType<typeof SettingsPanel> | null>(null)
const fetchedConfig = ref<Record<string, unknown> | null>(null)
const loadingConfig = ref(!hasNonEmptyConfig(props.initialConfig))
const saveBarState = ref<SettingsSaveBarState>({ dirtyCount: 0, saving: false, blockedReason: null, saveError: null })

const effectiveInitialConfig = computed(() =>
  hasNonEmptyConfig(props.initialConfig) ? props.initialConfig : fetchedConfig.value,
)

watch(
  () => props.initialConfig,
  next => {
    if (hasNonEmptyConfig(next)) {
      fetchedConfig.value = { ...next }
      loadingConfig.value = false
    }
  },
  { deep: true },
)

onMounted(async () => {
  // MoviePilot-App 从状态页切换到设置页时宿主仅传入空对象 {}，此处主动拉取已保存配置防止回显为默认值。
  if (hasNonEmptyConfig(props.initialConfig)) {
    loadingConfig.value = false
    return
  }
  loadingConfig.value = true
  try {
    const res = await cirvelApi.getPluginConfig()
    if (res.ok && res.data) fetchedConfig.value = res.data
  } finally {
    loadingConfig.value = false
  }
})

function handleSaved(payload: CirvelPluginConfig) {
  fetchedConfig.value = { ...payload }
  emit('saved', payload)
}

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
          :initial-config="effectiveInitialConfig"
          :api="props.api"
          :host-sdk="props.hostSdk"
          :plugin-id="props.pluginId"
          :loading="loadingConfig"
          nested-in-dialog
          @saved="handleSaved"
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

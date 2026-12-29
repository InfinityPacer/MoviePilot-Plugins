<script setup lang="ts">
import { computed, ref } from 'vue'

import CirvelStage from '@/components/CirvelStage.vue'
import DialogHeader from '@/components/DialogHeader.vue'
import StatusPanel from '@/components/StatusPanel.vue'
import { useHostBridge } from '@/data/hostBridge'
import { createEmptyStatusViewModel } from '@/data/statusMapper'
import type { HostPluginApi, HostPluginSdk } from '@/types/cirvel'

const props = withDefaults(
  defineProps<{
    api?: HostPluginApi
    hostSdk?: HostPluginSdk | null
    pluginId?: string
    sourcePluginId?: string
    nativeSubscribe?: ((...args: unknown[]) => unknown) | null
    show_switch?: boolean
  }>(),
  { api: () => ({}), hostSdk: null, pluginId: 'Cirvel', sourcePluginId: '', nativeSubscribe: null, show_switch: true },
)
const emit = defineEmits<{ action: []; switch: []; close: []; layout: [{ maxWidth: string }] }>()

emit('layout', { maxWidth: '58rem' })

const bridge = useHostBridge(props)
const panelRef = ref<InstanceType<typeof StatusPanel> | null>(null)
const miniSnapshot = computed(() => panelRef.value?.snapshot ?? createEmptyStatusViewModel())

async function handleOpenFullPage() {
  if (await bridge.openAppPage('main')) emit('close')
}
</script>

<template>
  <section class="cv-dialog-page">
    <DialogHeader
      show-refresh
      :refreshing="Boolean(panelRef?.refreshing)"
      :show-switch="props.show_switch"
      switch-label="设置"
      switch-icon="mdi-cog-outline"
      @refresh="panelRef?.refresh()"
      @switch="emit('switch')"
      @close="emit('close')"
    />
    <div class="cv-dialog-body">
      <CirvelStage
        compact
        :show-brand="false"
        :enabled="miniSnapshot.enabled"
        :connected="miniSnapshot.connection.connected"
        :last-message-relative="miniSnapshot.connection.lastMessageRelative"
        :server-name="miniSnapshot.connection.serverName"
        :stats="miniSnapshot.stats"
        :new-arrivals="miniSnapshot.newArrivals"
        :pending-decision-count="panelRef?.activeDecisionCount ?? 0"
        :show-settings-entry="props.show_switch"
        :loading="panelRef?.isLoading ?? true"
        :error="panelRef?.isError ?? false"
        :refreshing="Boolean(panelRef?.refreshing)"
        open-label="打开整页"
        hide-pending-pill
        @open="handleOpenFullPage"
        @refresh="panelRef?.refresh()"
        @open-settings="emit('switch')"
      />
      <StatusPanel
        ref="panelRef"
        :api="props.api"
        :host-sdk="props.hostSdk"
        :plugin-id="props.pluginId"
        :show-settings-entry="props.show_switch"
        nested-in-dialog
        hide-error-state
        @open-settings="emit('switch')"
        @refreshed="emit('action')"
      />
    </div>
  </section>
</template>

<style scoped>
.cv-dialog-page {
  container-type: inline-size;
  min-inline-size: 0;
}
.cv-dialog-body {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
  max-inline-size: 54rem;
  margin-inline: auto;
  padding: 1.25rem 1.5rem 1.75rem;
}
@container (width <= 600px) {
  .cv-dialog-body {
    padding-inline: 0.75rem;
  }
}
</style>

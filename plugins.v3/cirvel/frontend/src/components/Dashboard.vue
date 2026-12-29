<script setup lang="ts">
import { onBeforeUnmount, watch } from 'vue'

import CirvelStage from '@/components/CirvelStage.vue'
import { useHostBridge } from '@/data/hostBridge'
import { useCirvelStatus } from '@/data/useCirvelState'
import type { HostPluginApi, HostPluginSdk } from '@/types/cirvel'

import '@/styles/layout.css'

const props = withDefaults(
  defineProps<{
    config?: { attrs?: { refresh?: number } } & Record<string, unknown>
    allowRefresh?: boolean
    api?: HostPluginApi
    hostSdk?: HostPluginSdk | null
    pluginId?: string
    sourcePluginId?: string
    nativeSubscribe?: ((...args: unknown[]) => unknown) | null
  }>(),
  {
    config: () => ({}),
    allowRefresh: true,
    api: () => ({}),
    hostSdk: null,
    pluginId: 'Cirvel',
    sourcePluginId: '',
    nativeSubscribe: null,
  },
)

const bridge = useHostBridge(props)
const { snapshot, activeDecisionCount, isLoading, isError, refreshing, refresh, silentPoll } = useCirvelStatus(
  bridge.getApi,
  bridge.getPluginId,
  bridge.getToast,
)

let refreshTimer: ReturnType<typeof setInterval> | undefined
const stopTimer = () => {
  if (refreshTimer) {
    clearInterval(refreshTimer)
    refreshTimer = undefined
  }
}

watch(
  [() => props.allowRefresh, () => props.config?.attrs?.refresh],
  ([allowed, seconds]) => {
    stopTimer()
    const sec = typeof seconds === 'number' && Number.isFinite(seconds) ? seconds : 0
    if (allowed && sec > 0) refreshTimer = setInterval(() => void silentPoll(), sec * 1000)
  },
  { immediate: true },
)
onBeforeUnmount(stopTimer)
</script>

<template>
  <VCard class="cv-dashboard-card dashboard-work-card dashboard-grid-fill">
    <CirvelStage
      compact
      show-brand
      :enabled="snapshot.enabled"
      :connected="snapshot.connection.connected"
      :last-message-relative="snapshot.connection.lastMessageRelative"
      :server-name="snapshot.connection.serverName"
      :stats="snapshot.stats"
      :new-arrivals="snapshot.newArrivals"
      :pending-decision-count="activeDecisionCount"
      :loading="isLoading"
      :error="isError"
      :refreshing="refreshing"
      :allow-refresh="props.allowRefresh"
      :open-label="snapshot.sidebarNavEnabled ? '进入' : ''"
      @open="snapshot.sidebarNavEnabled && bridge.openAppPage('main')"
      @refresh="refresh"
    />
  </VCard>
</template>

<style scoped>
.cv-dashboard-card {
  display: flex;
  flex-direction: column;
  block-size: 100%;
  overflow: hidden;
  padding: 0;
  background: #101519 !important;
}
</style>

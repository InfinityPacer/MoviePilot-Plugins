<script setup lang="ts">
import { onBeforeUnmount, watch } from 'vue'

import CirvelMiniStage from '@/components/CirvelMiniStage.vue'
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

// 遵循宿主传入的 allowRefresh 与 attrs.refresh 周期。
let refreshTimer: ReturnType<typeof setInterval> | undefined

function stopRefreshTimer() {
  if (refreshTimer) {
    clearInterval(refreshTimer)
    refreshTimer = undefined
  }
}

watch(
  [() => props.allowRefresh, () => props.config?.attrs?.refresh],
  ([allowed, seconds]) => {
    stopRefreshTimer()
    const intervalSec = typeof seconds === 'number' && Number.isFinite(seconds) ? seconds : 0
    if (!allowed || intervalSec <= 0) return
    refreshTimer = setInterval(() => {
      if (!__CIRVEL_MOCK__) void silentPoll()
    }, intervalSec * 1000)
  },
  { immediate: true },
)

onBeforeUnmount(stopRefreshTimer)

function openFullPage() {
  void bridge.openAppPage('main')
}
</script>

<template>
  <VCard class="cv-dashboard-card dashboard-work-card dashboard-grid-fill">
    <CirvelMiniStage
      :snapshot="snapshot"
      :active-decision-count="activeDecisionCount"
      :loading="isLoading"
      :error="isError"
      :refreshing="refreshing"
      :allow-refresh="props.allowRefresh"
      show-brand
      open-label="进入"
      @open="openFullPage"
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

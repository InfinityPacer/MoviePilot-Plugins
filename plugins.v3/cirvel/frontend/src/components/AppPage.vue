<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import CirvelSaveBar from '@/components/CirvelSaveBar.vue'
import CirvelStage from '@/components/CirvelStage.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'
import StatusPanel from '@/components/StatusPanel.vue'
import { createCirvelApi } from '@/data/cirvelApi'
import { useHostDynamicHeaderTab } from '@/data/dynamicHeaderTab'
import { useHostBridge } from '@/data/hostBridge'
import { createEmptyStatusViewModel } from '@/data/statusMapper'
import type { CirvelPluginConfig, HostPluginApi, HostPluginSdk, SettingsSaveBarState } from '@/types/cirvel'

type AppTab = 'status' | 'settings'

const props = withDefaults(
  defineProps<{
    api?: HostPluginApi
    hostSdk?: HostPluginSdk | null
    navKey?: string
    pluginId?: string
    sourcePluginId?: string
    nativeSubscribe?: ((...args: unknown[]) => unknown) | null
  }>(),
  { api: () => ({}), hostSdk: null, navKey: 'main', pluginId: 'Cirvel', sourcePluginId: '', nativeSubscribe: null },
)
const emit = defineEmits<{ action: []; saved: [CirvelPluginConfig] }>()

const bridge = useHostBridge(props)
const cirvelApi = createCirvelApi(bridge.getApi, bridge.getPluginId)
const activeTab = ref<AppTab>('status')
const statusRef = ref<InstanceType<typeof StatusPanel> | null>(null)
const settingsRef = ref<InstanceType<typeof SettingsPanel> | null>(null)
const loadedConfig = ref<Record<string, unknown> | null>(null)
const loadingConfig = ref(false)
const saveBarState = ref<SettingsSaveBarState>({ dirtyCount: 0, saving: false, blockedReason: null, saveError: null })

const heroSnapshot = computed(() => statusRef.value?.snapshot ?? createEmptyStatusViewModel())

const { hasHostHeaderTab, syncHeaderTab } = useHostDynamicHeaderTab({
  items: [
    { title: '状态', tab: 'status', icon: 'mdi-pulse' },
    { title: '设置', tab: 'settings', icon: 'mdi-cog-outline' },
  ],
  modelValue: activeTab,
  appendButtons: [
    {
      title: '刷新状态',
      icon: 'mdi-refresh',
      variant: 'text',
      show: computed(() => activeTab.value === 'status'),
      loading: computed(() => Boolean(statusRef.value?.refreshing)),
      action: () => statusRef.value?.refresh(),
    },
    {
      title: 'Cirvel 教程',
      icon: 'mdi-book-open-page-variant-outline',
      variant: 'text',
      action: () =>
        typeof window !== 'undefined' &&
        window.open(
          'https://cirvel.tidewren.com/guide/integrations/#integrations-moviepilot',
          '_blank',
          'noopener,noreferrer',
        ),
    },
  ],
  onSelectTab: next => switchTab(next as AppTab),
})

async function loadPluginConfig() {
  loadingConfig.value = true
  try {
    const res = await cirvelApi.getPluginConfig()
    if (res.ok && res.data) loadedConfig.value = res.data
  } finally {
    loadingConfig.value = false
  }
}

async function switchTab(next: AppTab) {
  if (next === activeTab.value) return
  if (activeTab.value === 'settings') {
    if (!((await settingsRef.value?.confirmLeaveIfDirty()) ?? true)) {
      syncHeaderTab()
      return
    }
  }
  activeTab.value = next
  if (next === 'settings') void loadPluginConfig()
  else saveBarState.value = { dirtyCount: 0, saving: false, blockedReason: null, saveError: null }
}

function handleConfigSaved(payload: CirvelPluginConfig) {
  loadedConfig.value = { ...payload }
  emit('saved', payload)
  emit('action')
}

function scrollToPending() {
  if (typeof document === 'undefined' || typeof window === 'undefined') return
  const el = document.getElementById('cv-pending-anchor')
  if (!el) return
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  window.scrollTo({
    top: Math.max(0, window.scrollY + el.getBoundingClientRect().top - 108),
    behavior: reduced ? 'auto' : 'smooth',
  })
}

onMounted(() => void loadPluginConfig())
</script>

<template>
  <section class="cv-app-page">
    <div v-if="!hasHostHeaderTab" class="d-flex align-center justify-space-between ga-3 mb-3 px-2">
      <VTabs
        :model-value="activeTab"
        color="primary"
        density="compact"
        @update:model-value="switchTab($event as AppTab)"
      >
        <VTab value="status" prepend-icon="mdi-pulse">状态</VTab>
        <VTab value="settings" prepend-icon="mdi-cog-outline">设置</VTab>
      </VTabs>
      <div class="d-flex align-center ga-1">
        <VBtn
          v-if="activeTab === 'status'"
          aria-label="刷新状态"
          color="default"
          icon
          size="small"
          variant="text"
          :loading="Boolean(statusRef?.refreshing)"
          @click="statusRef?.refresh()"
        >
          <VIcon icon="mdi-refresh" size="18" />
        </VBtn>
        <VBtn
          color="default"
          href="https://cirvel.tidewren.com/guide/integrations/#integrations-moviepilot"
          rel="noopener noreferrer"
          size="small"
          target="_blank"
          variant="text"
        >
          <VIcon icon="mdi-book-open-page-variant-outline" size="16" start />教程
        </VBtn>
      </div>
    </div>

    <div v-if="activeTab === 'status'" class="cv-app-page__full">
      <CirvelStage
        :show-brand="false"
        :enabled="heroSnapshot.enabled"
        :connected="heroSnapshot.connection.connected"
        :last-message-relative="heroSnapshot.connection.lastMessageRelative"
        :server-name="heroSnapshot.connection.serverName"
        :plugin-key="heroSnapshot.connection.pluginKey"
        :stats="heroSnapshot.stats"
        :new-arrivals="heroSnapshot.newArrivals"
        :pending-decision-count="statusRef?.activeDecisionCount ?? 0"
        :loading="statusRef?.isLoading ?? true"
        :error="statusRef?.isError ?? false"
        :error-message="statusRef?.errorMessage ?? null"
        :refreshing="Boolean(statusRef?.refreshing)"
        show-settings-entry
        @refresh="statusRef?.refresh()"
        @jump-to-pending="scrollToPending"
        @open-settings="switchTab('settings')"
        @copy-failed="bridge.getToast()?.error?.('未能访问剪贴板，请显示后手动复制')"
      />
      <div class="cv-app-lower">
        <StatusPanel
          ref="statusRef"
          :api="props.api"
          :host-sdk="props.hostSdk"
          :plugin-id="props.pluginId"
          show-settings-entry
          two-column
          hide-new-arrivals
          hide-onboarding
          hide-error-state
          @open-settings="switchTab('settings')"
          @refreshed="emit('action')"
        />
      </div>
    </div>

    <div v-else class="cv-app-page__settings">
      <SettingsPanel
        ref="settingsRef"
        :initial-config="loadedConfig"
        :api="props.api"
        :host-sdk="props.hostSdk"
        :plugin-id="props.pluginId"
        :loading="loadingConfig"
        @saved="handleConfigSaved"
        @update:save-state="saveBarState = $event"
      />
      <CirvelSaveBar
        mode="page"
        :dirty-count="saveBarState.dirtyCount"
        :saving="saveBarState.saving"
        :blocked="saveBarState.blockedReason"
        :error="saveBarState.saveError"
        @save="settingsRef?.commitSave()"
        @discard="settingsRef?.discardChanges()"
      />
    </div>
  </section>
</template>

<style scoped>
.cv-app-page {
  container-type: inline-size;
  min-inline-size: 0;
}
.cv-app-page__full {
  inline-size: 100%;
  padding: 0.25rem 0.5rem 2.5rem;
}
.cv-app-lower {
  padding-block-start: 1.5rem;
}
.cv-app-page__settings {
  max-inline-size: 62rem;
  margin-inline: auto;
  padding: 0.25rem 0.5rem 2.5rem;
}
@media (width <= 960px) {
  .cv-app-page__full,
  .cv-app-page__settings {
    padding-block-end: calc(6.5rem + env(safe-area-inset-bottom, 0px));
  }
}
@media (width <= 600px) {
  .cv-app-page__full,
  .cv-app-page__settings {
    padding: 0.125rem 0.125rem calc(6.5rem + env(safe-area-inset-bottom, 0px));
  }
  .cv-app-lower {
    padding-block-start: 1.25rem;
  }
}
</style>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import CirvelHeroStage from '@/components/CirvelHeroStage.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'
import StatusPanel from '@/components/StatusPanel.vue'
import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import { createCirvelApi, notifyCirvelStatusChanged } from '@/data/cirvelApi'
import { useHostBridge } from '@/data/hostBridge'
import { createEmptyStatusViewModel } from '@/data/statusMapper'
import type { CirvelPluginConfig, HostPluginApi, HostPluginSdk } from '@/types/cirvel'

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
  {
    api: () => ({}),
    hostSdk: null,
    navKey: 'main',
    pluginId: 'Cirvel',
    sourcePluginId: '',
    nativeSubscribe: null,
  },
)

const emit = defineEmits<{
  action: []
}>()

const bridge = useHostBridge(props)
const cirvelApi = createCirvelApi(bridge.getApi, bridge.getPluginId)

const activeTab = ref<AppTab>('status')
const statusRef = ref<InstanceType<typeof StatusPanel> | null>(null)
const settingsRef = ref<InstanceType<typeof SettingsPanel> | null>(null)
const loadedConfig = ref<Record<string, unknown> | null>(null)
const loadingConfig = ref(false)
const savingConfig = ref(false)
const settingsDirty = ref(false)

const heroSnapshot = computed(() => statusRef.value?.snapshot ?? createEmptyStatusViewModel())
const heroPendingCount = computed(() => statusRef.value?.activeDecisionCount ?? 0)
const heroLoading = computed(() => statusRef.value?.isLoading ?? true)
const heroError = computed(() => statusRef.value?.isError ?? false)

/** 读取宿主当前持久化的插件配置，供侧栏独立全页的设置标签复用。 */
async function loadPluginConfig() {
  loadingConfig.value = true
  try {
    const res = await cirvelApi.getPluginConfig()
    if (res.ok && res.data) {
      loadedConfig.value = res.data
    }
  } finally {
    loadingConfig.value = false
  }
}

async function switchTab(next: AppTab) {
  if (next === activeTab.value) return
  if (activeTab.value === 'settings' && settingsDirty.value) {
    const canLeave = (await settingsRef.value?.confirmLeaveIfDirty()) ?? true
    if (!canLeave) return
  }
  activeTab.value = next
  if (next === 'settings') {
    void loadPluginConfig()
  }
}

async function handleSaveConfig(payload: CirvelPluginConfig) {
  savingConfig.value = true
  try {
    const res = await cirvelApi.savePluginConfig(payload)
    if (!res.ok) {
      bridge.getToast()?.error?.(res.message)
      return
    }
    loadedConfig.value = { ...payload }
    bridge.getToast()?.success?.('Cirvel 设置已保存')
    notifyCirvelStatusChanged()
    emit('action')
  } finally {
    savingConfig.value = false
  }
}

async function handleSaveClick() {
  if (!settingsDirty.value || savingConfig.value) return
  savingConfig.value = true
  try {
    await settingsRef.value?.commitSave()
  } finally {
    savingConfig.value = false
  }
}

function scrollToPendingSection() {
  if (typeof document === 'undefined' || typeof window === 'undefined') return
  const target = document.getElementById('cv-pending-anchor')
  if (!target) return
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  const top = Math.max(0, window.scrollY + target.getBoundingClientRect().top - 84)
  window.scrollTo({ top, behavior: reduced ? 'auto' : 'smooth' })
}

onMounted(() => {
  void loadPluginConfig()
})
</script>

<template>
  <section class="cv-app-page">
    <!-- 状态视图：满宽首屏舞台 + 下方主体 -->
    <div v-if="activeTab === 'status'" class="cv-app-page__full">
      <CirvelHeroStage
        :active-tab="activeTab"
        :connected="heroSnapshot.connection.connected"
        :last-message-relative="heroSnapshot.connection.lastMessageRelative"
        :server-name="heroSnapshot.connection.serverName"
        :stats="heroSnapshot.stats"
        :new-arrivals="heroSnapshot.newArrivals"
        :pending-decision-count="heroPendingCount"
        :loading="heroLoading"
        :error="heroError"
        :refreshing="Boolean(statusRef?.refreshing)"
        @update:active-tab="switchTab"
        @refresh="statusRef?.refresh()"
        @jump-to-pending="scrollToPendingSection"
      />

      <div class="cv-app-lower">
        <StatusPanel
          ref="statusRef"
          :api="props.api"
          :host-sdk="props.hostSdk"
          :plugin-id="props.pluginId"
          :show-settings-entry="true"
          hide-connection-bar
          hide-new-arrivals
          @open-settings="switchTab('settings')"
          @refreshed="emit('action')"
        />
      </div>
    </div>

    <!-- 设置视图：第二步再与新版面进一步协调，保留现有清晰表单与保存入口 -->
    <div v-else class="cv-app-page__settings">
      <header class="cv-app-head">
        <div class="cv-app-head__row">
          <div class="cv-app-head__brand">
            <CirvelMark :size="30" />
            <CirvelWordmark :height="16" />
          </div>

          <div class="cv-app-head__actions">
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

            <VChip v-if="settingsDirty" color="primary" size="x-small" variant="tonal">未保存</VChip>
            <VBtn
              :color="settingsDirty ? 'primary' : 'default'"
              :disabled="!settingsDirty"
              :loading="savingConfig"
              size="small"
              :variant="settingsDirty ? 'flat' : 'tonal'"
              @click="handleSaveClick"
            >
              保存
            </VBtn>
          </div>
        </div>

        <VTabs
          :model-value="activeTab"
          color="primary"
          density="comfortable"
          :show-arrows="false"
          class="cv-app-tabs mt-2"
          @update:model-value="value => switchTab(value as AppTab)"
        >
          <VTab value="status">状态</VTab>
          <VTab value="settings">设置</VTab>
        </VTabs>
      </header>

      <div class="cv-app-body">
        <SettingsPanel
          ref="settingsRef"
          :initial-config="loadedConfig"
          :api="props.api"
          :host-sdk="props.hostSdk"
          :plugin-id="props.pluginId"
          :loading="loadingConfig"
          @save="handleSaveConfig"
          @update:dirty="settingsDirty = $event"
        />
      </div>
    </div>
  </section>
</template>

<style scoped>
.cv-app-page {
  container-type: inline-size;
  min-inline-size: 0;
}

/* 与宿主仪表盘和推荐页同宽：用满主内容区宽度，不再局限在 56rem 居中窄栏 */
.cv-app-page__full {
  inline-size: 100%;
  padding: 0.25rem 0.5rem 2.25rem;
}

.cv-app-lower {
  padding-block-start: 1.75rem;
}

.cv-app-page__settings {
  max-inline-size: 56rem;
  margin-inline: auto;
  padding: 0.5rem 0.25rem 2rem;
}

.cv-app-head__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
}

.cv-app-head__brand,
.cv-app-head__actions {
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

.cv-app-tabs :deep(.v-slide-group__prev),
.cv-app-tabs :deep(.v-slide-group__next) {
  display: none;
}

.cv-app-body {
  padding-block-start: 1.25rem;
}

@media (width <= 600px) {
  .cv-app-page__full {
    padding: 0.125rem 0.125rem 2rem;
  }
}
</style>

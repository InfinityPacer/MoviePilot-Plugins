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
const heroErrorMessage = computed(() => statusRef.value?.errorMessage ?? null)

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

function handleCopyFailed() {
  bridge.getToast()?.error?.('未能访问剪贴板，请显示后手动复制')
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
    <!-- 状态视图：满宽首屏舞台 + 下方桌面双栏（左宽替你做的，右窄等你决定） -->
    <div v-if="activeTab === 'status'" class="cv-app-page__full">
      <CirvelHeroStage
        :active-tab="activeTab"
        :connected="heroSnapshot.connection.connected"
        :last-message-relative="heroSnapshot.connection.lastMessageRelative"
        :server-name="heroSnapshot.connection.serverName"
        :plugin-key="heroSnapshot.connection.pluginKey"
        :stats="heroSnapshot.stats"
        :new-arrivals="heroSnapshot.newArrivals"
        :pending-decision-count="heroPendingCount"
        :show-settings-entry="true"
        :loading="heroLoading"
        :error="heroError"
        :error-message="heroErrorMessage"
        :refreshing="Boolean(statusRef?.refreshing)"
        @update:active-tab="switchTab"
        @refresh="statusRef?.refresh()"
        @jump-to-pending="scrollToPendingSection"
        @open-settings="switchTab('settings')"
        @copy-failed="handleCopyFailed"
      />

      <div class="cv-app-lower">
        <StatusPanel
          ref="statusRef"
          :api="props.api"
          :host-sdk="props.hostSdk"
          :plugin-id="props.pluginId"
          :show-settings-entry="true"
          two-column
          hide-connection-bar
          hide-new-arrivals
          hide-onboarding
          hide-error-state
          @open-settings="switchTab('settings')"
          @refreshed="emit('action')"
        />
      </div>
    </div>

    <!-- 设置视图：吸顶顶栏保持切换与保存始终触手可及，并与整页状态视图协调 -->
    <div v-else class="cv-app-page__settings">
      <header class="cv-settings-sticky">
        <div class="cv-settings-head">
          <div class="cv-settings-head__left">
            <div class="cv-settings-head__brand">
              <CirvelMark :size="30" />
              <CirvelWordmark :height="16" />
            </div>

            <div class="cv-settings-seg" role="tablist" aria-label="Cirvel 页面视图">
              <button
                type="button"
                role="tab"
                class="cv-settings-seg__btn"
                :aria-selected="false"
                @click="switchTab('status')"
              >
                状态
              </button>
              <button
                type="button"
                role="tab"
                class="cv-settings-seg__btn cv-settings-seg__btn--active"
                :aria-selected="true"
                @click="switchTab('settings')"
              >
                设置
              </button>
            </div>
          </div>

          <div class="cv-settings-head__actions">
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

            <VChip v-if="settingsDirty" color="primary" size="x-small" variant="tonal" class="cv-hide-xs">
              未保存
            </VChip>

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

/* 与宿主仪表盘和推荐页同宽：用满主内容区宽度，不再局限在窄居中栏 */
.cv-app-page__full {
  inline-size: 100%;
  padding: 0.25rem 0.5rem 2.25rem;
}

.cv-app-lower {
  padding-block-start: 1.75rem;
}

.cv-app-page__settings {
  max-inline-size: 62rem;
  margin-inline: auto;
  padding: 0.25rem 0.5rem 2.5rem;
}

/* 长设置页滚动时顶栏吸顶，实底防透字，随时可看到未保存状态并保存 */
.cv-settings-sticky {
  position: sticky;
  inset-block-start: var(--v-layout-top, 4rem);
  z-index: 6;
  margin-inline: -0.25rem;
  padding: 0.625rem 0.75rem;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  border-radius: var(--app-card-radius, 0.875rem);
  background: rgb(var(--v-theme-surface));
  box-shadow: 0 8px 24px -14px rgba(0, 0, 0, 0.38);
}

.cv-settings-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  min-inline-size: 0;
}

.cv-settings-head__left,
.cv-settings-head__brand,
.cv-settings-head__actions {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-inline-size: 0;
}

.cv-settings-head__left {
  gap: 0.875rem;
}

.cv-settings-seg {
  display: inline-flex;
  align-items: center;
  padding: 0.1875rem;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  border-radius: 0.6875rem;
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.04));
}

.cv-settings-seg__btn {
  padding: 0.25rem 0.75rem;
  border: 0;
  border-radius: 0.5rem;
  background: transparent;
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity, 0.7));
  font-size: 0.8125rem;
  font-weight: 500;
  line-height: 1.3;
  cursor: pointer;
  transition:
    background-color 140ms ease,
    color 140ms ease;
}

.cv-settings-seg__btn:hover {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
}

.cv-settings-seg__btn--active {
  background: rgb(var(--v-theme-surface));
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.94));
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.14);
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

.cv-app-body {
  padding-block-start: 1.25rem;
}

@media (width <= 600px) {
  .cv-app-page__full,
  .cv-app-page__settings {
    padding: 0.125rem 0.125rem 2rem;
  }

  .cv-settings-sticky {
    margin-inline: 0;
    padding: 0.5rem 0.625rem;
  }

  .cv-settings-head__left {
    gap: 0.5rem;
  }

  .cv-hide-xs {
    display: none;
  }

  .cv-show-xs {
    display: inline-flex;
  }
}
</style>

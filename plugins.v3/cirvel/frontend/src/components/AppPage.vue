<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import CirvelHeroStage from '@/components/CirvelHeroStage.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'
import StatusPanel from '@/components/StatusPanel.vue'
import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
import { createCirvelApi, notifyCirvelStatusChanged } from '@/data/cirvelApi'
import { useHostDynamicHeaderTab } from '@/data/dynamicHeaderTab'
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

function openDocs() {
  if (typeof window !== 'undefined') {
    window.open('https://cirvel.tidewren.com', '_blank', 'noopener,noreferrer')
  }
}

/** 将「状态、设置」页签与刷新、保存、教程动作并入宿主单条顶栏，避免双顶栏与滚动露缝。 */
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
      action: () => {
        statusRef.value?.refresh()
      },
    },
    {
      title: '保存设置',
      icon: 'mdi-content-save-outline',
      variant: 'tonal',
      color: computed(() => (settingsDirty.value ? 'primary' : 'default')),
      show: computed(() => activeTab.value === 'settings'),
      disabled: computed(() => !settingsDirty.value),
      loading: computed(() => savingConfig.value),
      action: () => {
        void handleSaveClick()
      },
    },
    {
      title: 'Cirvel 教程',
      icon: 'mdi-book-open-page-variant-outline',
      variant: 'text',
      action: openDocs,
    },
  ],
  onSelectTab: next => switchTab(next as AppTab),
})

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
    if (!canLeave) {
      syncHeaderTab()
      return
    }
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
  const top = Math.max(0, window.scrollY + target.getBoundingClientRect().top - 108)
  window.scrollTo({ top, behavior: reduced ? 'auto' : 'smooth' })
}

onMounted(() => {
  void loadPluginConfig()
})
</script>

<template>
  <section class="cv-app-page">
    <!-- 状态视图：满宽影院舞台（新片一排完整收在舞台内）+ 下方桌面双栏 -->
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
        :hide-header-controls="hasHostHeaderTab"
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
          hide-new-arrivals
          hide-onboarding
          hide-error-state
          @open-settings="switchTab('settings')"
          @refreshed="emit('action')"
        />
      </div>
    </div>

    <!-- 设置视图：页签与保存已并入宿主顶栏，无第二条吸顶栏；仅当宿主不支持动态页签时显示轻量回退条 -->
    <div v-else class="cv-app-page__settings">
      <header v-if="!hasHostHeaderTab" class="cv-settings-fallback">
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
              class="cv-docs-link"
            >
              <VIcon icon="mdi-book-open-page-variant-outline" size="16" start />
              教程
            </VBtn>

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

      <div class="cv-app-body" :class="{ 'cv-app-body--flush': hasHostHeaderTab }">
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

/* 与宿主仪表盘和推荐页同宽：用满主内容区宽度 */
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

/* 仅无宿主动态顶栏时的静态回退头，不吸顶避免与外层栏叠层 */
.cv-settings-fallback {
  margin-block-end: 1rem;
  padding: 0.625rem 0.75rem;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  border-radius: var(--app-card-radius, 0.875rem);
  background: rgb(var(--v-theme-surface));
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
}

.cv-settings-seg__btn--active {
  background: rgb(var(--v-theme-surface));
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.94));
}

.cv-docs-link {
  opacity: 0.72;
}

.cv-docs-link:hover {
  opacity: 1;
}

.cv-app-body {
  padding-block-start: 0.25rem;
}

.cv-app-body--flush {
  padding-block-start: 0;
}

/* 手机端预留底部安全留白，防止宿主悬浮底栏挡住最后一项动态或连接密钥卡片 */
@media (width <= 960px) {
  .cv-app-page__full,
  .cv-app-page__settings {
    padding-block-end: 6.5rem;
  }
}

@media (width <= 600px) {
  .cv-app-page__full,
  .cv-app-page__settings {
    padding: 0.125rem 0.125rem 6.5rem;
  }

  .cv-app-lower {
    padding-block-start: 1.25rem;
  }
}
</style>

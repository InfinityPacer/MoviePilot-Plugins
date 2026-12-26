<script setup lang="ts">
import { computed, ref } from 'vue'

import CirvelMiniStage from '@/components/CirvelMiniStage.vue'
import StatusPanel from '@/components/StatusPanel.vue'
import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'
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
  {
    api: () => ({}),
    hostSdk: null,
    pluginId: 'Cirvel',
    sourcePluginId: '',
    nativeSubscribe: null,
    show_switch: true,
  },
)

const emit = defineEmits<{
  action: []
  switch: []
  close: []
  layout: [{ maxWidth: string }]
}>()

// 弹窗状态页与设置页统一 58rem，避免切页时外框宽度跳变。
emit('layout', { maxWidth: '58rem' })

const bridge = useHostBridge(props)
const panelRef = ref<InstanceType<typeof StatusPanel> | null>(null)

const miniSnapshot = computed(() => panelRef.value?.snapshot ?? createEmptyStatusViewModel())
const miniPendingCount = computed(() => panelRef.value?.activeDecisionCount ?? 0)
const miniLoading = computed(() => panelRef.value?.isLoading ?? true)
const miniError = computed(() => panelRef.value?.isError ?? false)

function handleRefresh() {
  panelRef.value?.refresh()
}

function handleOpenFullPage() {
  emit('close')
  void bridge.openAppPage('main')
}
</script>

<template>
  <section class="cv-dialog-page">
    <header class="cv-dialog-head">
      <div class="cv-dialog-head__inner">
        <div class="cv-dialog-head__brand">
          <CirvelMark :size="28" />
          <CirvelWordmark :height="15" />
        </div>

        <div class="cv-dialog-head__actions">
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

          <VBtn
            aria-label="刷新状态"
            color="default"
            icon
            size="small"
            variant="text"
            :loading="panelRef?.refreshing"
            @click="handleRefresh"
          >
            <VIcon icon="mdi-refresh" size="19" />
          </VBtn>

          <VBtn v-if="props.show_switch" color="default" size="small" variant="text" @click="emit('switch')">
            <VIcon icon="mdi-cog-outline" size="18" start />
            设置
          </VBtn>

          <VBtn aria-label="关闭" color="default" icon size="small" variant="text" @click="emit('close')">
            <VIcon icon="mdi-close" size="19" />
          </VBtn>
        </div>
      </div>
    </header>

    <div class="cv-dialog-body">
      <!-- 复用首页小组件同款小舞台：展示连接态、7 天与累计腾出大数字，并提供「打开整页」入口 -->
      <div class="cv-dialog-stage">
        <CirvelMiniStage
          :snapshot="miniSnapshot"
          :active-decision-count="miniPendingCount"
          :loading="miniLoading"
          :error="miniError"
          :refreshing="Boolean(panelRef?.refreshing)"
          :show-brand="false"
          :show-settings-entry="props.show_switch"
          open-label="打开整页"
          hide-pending-pill
          @open="handleOpenFullPage"
          @refresh="handleRefresh"
          @open-settings="emit('switch')"
        />
      </div>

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

/* 弹窗顶栏吸顶，长列表滚动时操作与关闭始终可见 */
.cv-dialog-head {
  position: sticky;
  inset-block-start: 0;
  z-index: 10;
  border-block-end: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.12));
  background: rgb(var(--v-theme-surface));
}

.cv-dialog-head__inner,
.cv-dialog-body {
  max-inline-size: 54rem;
  margin-inline: auto;
  padding-inline: 1.5rem;
}

.cv-dialog-head__inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  min-block-size: 3.75rem;
  padding-block: 0.5rem;
}

.cv-dialog-head__brand,
.cv-dialog-head__actions {
  display: flex;
  align-items: center;
  gap: 0.375rem;
  min-inline-size: 0;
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

.cv-dialog-body {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
  padding-block: 1.25rem 1.75rem;
}

.cv-dialog-stage {
  min-inline-size: 0;
}

@container (width <= 600px) {
  .cv-dialog-head__inner,
  .cv-dialog-body {
    padding-inline: 0.75rem;
  }

  .cv-hide-xs {
    display: none;
  }

  .cv-show-xs {
    display: inline-flex;
  }
}
</style>

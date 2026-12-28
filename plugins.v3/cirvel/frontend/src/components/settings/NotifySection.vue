<script setup lang="ts">
import { ref } from 'vue'

import SettingToggleRow from '@/components/settings/SettingToggleRow.vue'
import type { CirvelApiClient } from '@/data/cirvelApi'
import { ensureSentencePeriod } from '@/data/formatters'
import type { HostToast } from '@/types/cirvel'

const props = defineProps<{
  ingestEnabled: boolean
  playEnabled: boolean
  deleteEnabled: boolean
  alertEnabled: boolean
  runtimeActionsEnabled: boolean
  runtimeActionBlockedReason: string | null
  cardVariant: 'flat' | 'elevated'
  cardClass: string
  api: CirvelApiClient
  toast: HostToast | null
}>()

const emit = defineEmits<{
  'update:ingestEnabled': [boolean]
  'update:playEnabled': [boolean]
  'update:deleteEnabled': [boolean]
  'update:alertEnabled': [boolean]
}>()

const sendingTest = ref(false)
const testError = ref<string | null>(null)

async function handleSendTest() {
  if (!props.runtimeActionsEnabled || sendingTest.value) return
  testError.value = null
  sendingTest.value = true
  try {
    const res = await props.api.sendTestNotification()
    if (res.ok) props.toast?.success?.(res.message || '已发送测试通知')
    else testError.value = ensureSentencePeriod(res.message)
  } finally {
    sendingTest.value = false
  }
}
</script>

<template>
  <section class="cv-group" aria-label="用 MoviePilot 发通知">
    <div class="cv-group-head">
      <span class="cv-group-title cv-canvas-pill">用 MoviePilot 发通知</span>
      <span class="cv-meta cv-canvas-note">和 Cirvel 都开会收到两条</span>
    </div>
    <VCard :variant="cardVariant" :class="cardClass">
      <div class="cv-reading-liner">
        <SettingToggleRow
          id="cv-notify-library"
          title="入库通知"
          description="新片入库时用 MoviePilot 的渠道发通知，同一季合并成一条。"
          :model-value="ingestEnabled"
          @update:model-value="emit('update:ingestEnabled', $event)"
        />
        <VDivider />
        <SettingToggleRow
          id="cv-notify-play"
          title="播放通知"
          description="有人开始或停止播放时发通知，范围在 Cirvel 面板里设置。"
          :model-value="playEnabled"
          @update:model-value="emit('update:playEnabled', $event)"
        />
        <VDivider />
        <SettingToggleRow
          id="cv-notify-delete"
          title="删除通知"
          description="在 Plex 删片或释放本地完成后发一条汇总通知。"
          :model-value="deleteEnabled"
          @update:model-value="emit('update:deleteEnabled', $event)"
        />
        <VDivider />
        <SettingToggleRow
          id="cv-notify-alert"
          title="故障通知"
          description="网盘受限或媒体库目录读不到时发通知，关闭后状态页仍会记录。"
          :model-value="alertEnabled"
          @update:model-value="emit('update:alertEnabled', $event)"
        />
        <VDivider />
        <div class="cv-setting-row" :class="{ 'cv-setting-row--top': Boolean(testError) }">
          <div class="cv-setting-row__copy">
            <div class="cv-desc">向当前已配置的 MoviePilot 通知渠道发一条示例入库通知。</div>
            <div v-if="testError" class="cv-action-error mt-1" role="alert">
              <VIcon icon="mdi-alert-circle-outline" size="15" class="cv-no-shrink" /><span>{{ testError }}</span>
            </div>
            <div v-else-if="runtimeActionBlockedReason" class="cv-action-hint mt-1">
              {{ runtimeActionBlockedReason }}
            </div>
          </div>
          <VBtn
            color="primary"
            size="small"
            variant="tonal"
            class="cv-no-shrink"
            :disabled="!runtimeActionsEnabled"
            :loading="sendingTest"
            @click="handleSendTest"
          >
            <VIcon icon="mdi-bell-ring-outline" size="16" start />发一条测试
          </VBtn>
        </div>
      </div>
    </VCard>
  </section>
</template>

<style scoped>
.cv-action-error {
  display: inline-flex;
  align-items: flex-start;
  gap: 0.3rem;
  color: var(--mp-destructive-fg, rgb(var(--v-theme-error)));
  font-size: var(--mp-text-caption, 0.75rem);
  line-height: 1.45;
}
</style>

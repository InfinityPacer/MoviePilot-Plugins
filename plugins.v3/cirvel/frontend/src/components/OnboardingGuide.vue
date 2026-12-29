<script setup lang="ts">
import PluginKeyBox from '@/components/PluginKeyBox.vue'

withDefaults(
  defineProps<{
    pluginKey: string
    variant?: 'stage' | 'card'
    showSettingsEntry?: boolean
    cardVariant?: 'flat' | 'elevated'
    cardClass?: string
  }>(),
  { variant: 'card', showSettingsEntry: true, cardVariant: 'elevated', cardClass: 'cv-glass-card' },
)

const emit = defineEmits<{ openSettings: []; copyFailed: [] }>()

const STEPS = [
  {
    num: 1,
    title: '复制插件密钥',
    stageDesc: '启用插件时已自动生成密钥，复制后填进 Cirvel。',
    cardDesc: '启用插件时已自动生成密钥，点一下即可复制。',
  },
  {
    num: 2,
    title: '在 Cirvel 填写地址与密钥',
    stageDesc: '打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥。',
    cardDesc: '打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥。',
  },
  {
    num: 3,
    title: '测试连接并按需开启功能',
    stageDesc: '测试连通后这里会自动更新状态，联动清理、删网盘与释放本地默认关闭，没打开前不会删文件。',
    cardDesc: '测试连通后这里会自动更新状态，再回插件设置打开需要的功能。',
  },
] as const
</script>

<template>
  <div v-if="variant === 'stage'" class="d-flex flex-column ga-2" aria-label="连接 Cirvel 三步引导">
    <div class="cv-stage-label">三步完成连接</div>
    <div class="cv-onboard-grid">
      <div v-for="step in STEPS" :key="step.num" class="cv-onboard-card">
        <div class="d-flex align-center ga-2">
          <span class="cv-onboard-num cv-num">{{ step.num }}</span>
          <span class="cv-onboard-title">{{ step.title }}</span>
        </div>
        <p class="cv-onboard-desc">{{ step.stageDesc }}</p>
        <div v-if="step.num === 1" class="mt-auto pt-1">
          <PluginKeyBox :plugin-key="pluginKey" tone="stage" @copy-failed="emit('copyFailed')" />
        </div>
        <div v-else-if="step.num === 3 && showSettingsEntry" class="mt-auto pt-1">
          <button type="button" class="cv-onboard-btn" @click="emit('openSettings')">
            <span>前往设置</span>
            <VIcon icon="mdi-chevron-right" size="16" aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  </div>

  <VCard v-else :variant="cardVariant" :class="cardClass" aria-label="连接 Cirvel 引导">
    <div class="cv-reading-liner pa-5">
      <div class="cv-step-grid mb-5">
        <VAvatar color="primary" variant="tonal" size="36" rounded="lg"
          ><VIcon icon="mdi-link-variant" size="19"
        /></VAvatar>
        <div>
          <div class="cv-section-title">还没收到 Cirvel 的消息</div>
          <div class="cv-desc mt-1">完成下面三步，Plex 里的入库与删片就会自动同步到这里。</div>
        </div>
      </div>
      <ol class="d-flex flex-column ga-4 ma-0 pa-0 cv-list-reset">
        <li v-for="step in STEPS" :key="step.num" class="cv-step-grid">
          <VAvatar
            color="primary"
            variant="tonal"
            size="26"
            class="cv-num text-caption font-weight-bold justify-self-center"
          >
            {{ step.num }}
          </VAvatar>
          <div class="min-w-0">
            <div class="cv-item-title">{{ step.title }}</div>
            <div class="cv-desc mt-1">{{ step.cardDesc }}</div>
            <div v-if="step.num === 1" class="mt-2">
              <PluginKeyBox :plugin-key="pluginKey" tone="surface" @copy-failed="emit('copyFailed')" />
            </div>
          </div>
        </li>
      </ol>
      <VDivider class="my-4" />
      <div class="d-flex flex-wrap align-center justify-space-between ga-2">
        <span class="cv-meta cv-pretty"
          >联动清理、删除网盘文件、释放本地和通知默认关闭，没打开前不会删除任何文件。</span
        >
        <VBtn v-if="showSettingsEntry" color="primary" size="small" variant="tonal" @click="emit('openSettings')"
          >前往设置</VBtn
        >
      </div>
    </div>
  </VCard>
</template>

<style scoped>
.cv-stage-label {
  color: rgba(246, 250, 250, 0.92);
  font-size: 0.875rem;
  font-weight: 600;
  text-shadow: 0 1px 10px rgba(0, 0, 0, 0.5);
}
.cv-onboard-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0.875rem;
}
.cv-onboard-card {
  display: flex;
  flex-direction: column;
  gap: 0.55rem;
  padding: 1rem 1.05rem;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 0.875rem;
  background: rgba(18, 24, 29, 0.92);
  color: #ffffff;
}
.cv-onboard-num {
  display: inline-grid;
  flex: 0 0 auto;
  inline-size: 1.5rem;
  block-size: 1.5rem;
  place-items: center;
  border: 1px solid rgba(127, 214, 200, 0.36);
  border-radius: 999px;
  background: rgba(127, 214, 200, 0.14);
  color: #7fd6c8;
  font-size: 0.75rem;
  font-weight: 700;
}
.cv-onboard-title {
  color: #ffffff;
  font-size: 0.9rem;
  font-weight: 600;
}
.cv-onboard-desc {
  margin: 0;
  color: rgba(235, 242, 242, 0.8);
  font-size: 0.8125rem;
  line-height: 1.5;
}
.cv-onboard-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.22rem;
  appearance: none;
  margin: 0;
  min-block-size: 1.85rem;
  padding: 0.3rem 0.62rem 0.3rem 0.78rem;
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 0.5rem;
  background: rgba(11, 15, 19, 0.78);
  color: #f2f7f7;
  font-family: inherit;
  font-size: 0.8125rem;
  font-weight: 500;
  line-height: 1.2;
  white-space: nowrap;
  cursor: pointer;
  user-select: none;
  transition:
    background-color 160ms ease,
    border-color 160ms ease,
    color 160ms ease;
}
.cv-onboard-btn :deep(.v-icon) {
  color: currentColor;
}
.cv-onboard-btn:hover {
  border-color: rgba(255, 255, 255, 0.34);
  background: rgba(20, 27, 34, 0.9);
  color: #ffffff;
}
.cv-onboard-btn:active {
  background: rgba(26, 35, 44, 0.96);
}
.cv-onboard-btn:focus-visible {
  outline: 2px solid rgba(127, 214, 200, 0.85);
  outline-offset: 2px;
}
.cv-step-grid {
  display: grid;
  grid-template-columns: 2.25rem minmax(0, 1fr);
  align-items: start;
  gap: 0.875rem;
}
@media (width <= 960px) {
  .cv-onboard-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (prefers-reduced-motion: reduce) {
  .cv-onboard-btn {
    transition: none;
  }
}
</style>

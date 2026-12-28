<script setup lang="ts">
import { onMounted, ref } from 'vue'

import type { CirvelApiClient } from '@/data/cirvelApi'
import type { DownloaderStatusItem } from '@/types/cirvel'

const props = defineProps<{ api: CirvelApiClient }>()

const downloaders = ref<DownloaderStatusItem[]>([])
const loading = ref(false)
const loaded = ref(false)
const hasError = ref(false)

const TYPE_LABELS: Record<string, string> = {
  qbittorrent: 'qBittorrent',
  transmission: 'Transmission',
  rtorrent: 'rTorrent',
}
const formatType = (raw: string) => TYPE_LABELS[raw.trim().toLowerCase()] || raw.trim()
const showType = (item: DownloaderStatusItem) => {
  const label = formatType(item.type)
  return Boolean(label) && item.name.trim().toLowerCase() !== label.toLowerCase()
}

async function loadDownloaders() {
  if (loading.value) return
  loading.value = true
  hasError.value = false
  try {
    const res = await props.api.getDownloaders()
    if (res.ok && Array.isArray(res.data)) {
      downloaders.value = res.data
      loaded.value = true
    } else {
      hasError.value = true
    }
  } finally {
    loading.value = false
  }
}

onMounted(() => void loadDownloaders())
</script>

<template>
  <div class="cv-setting-row cv-setting-row--stacked">
    <div class="d-flex align-start justify-space-between ga-3">
      <div class="cv-setting-row__copy">
        <div class="cv-item-title">下载器</div>
        <div class="cv-desc mt-1">清理和释放本地会处理下面这些下载器里的种子。</div>
      </div>
      <VBtn
        aria-label="刷新下载器状态"
        color="default"
        icon
        size="small"
        variant="text"
        :loading="loading"
        @click="loadDownloaders"
      >
        <VIcon icon="mdi-refresh" size="18" />
      </VBtn>
    </div>

    <VSkeletonLoader v-if="loading && !loaded" type="list-item" />
    <div v-else-if="hasError" class="cv-desc">暂时读不到下载器状态。</div>
    <div v-else-if="loaded && downloaders.length === 0" class="cv-desc">MoviePilot 里还没有启用下载器。</div>
    <ul v-else-if="downloaders.length > 0" class="cv-dl-list">
      <li v-for="dl in downloaders" :key="dl.name" class="cv-dl-item">
        <div class="d-flex align-center justify-space-between ga-3">
          <div class="d-flex flex-wrap align-center ga-2 cv-min-0">
            <VIcon icon="mdi-download-box-outline" size="16" class="text-medium-emphasis flex-shrink-0" />
            <span class="cv-dl-name">{{ dl.name }}</span>
            <span v-if="showType(dl)" class="cv-meta">{{ formatType(dl.type) }}</span>
          </div>
          <span class="cv-dl-status" :class="dl.online ? 'cv-dl-status--online' : 'cv-dl-status--offline'">
            <span class="cv-dl-dot" aria-hidden="true" />{{ dl.online ? '在线' : '连不上' }}
          </span>
        </div>
        <div v-if="!dl.online" class="cv-dl-note">恢复后会自动继续清理。</div>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.cv-dl-list {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.1));
  border-radius: var(--app-control-radius, 0.75rem);
  background: var(--mp-list-group-bg, rgba(var(--v-theme-on-surface), 0.03));
  overflow: hidden;
}
.cv-dl-item {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  padding: 0.625rem 0.875rem;
}
.cv-dl-item + .cv-dl-item {
  border-block-start: 1px solid var(--mp-border-subtle, rgba(var(--v-theme-on-surface), 0.08));
}
.cv-dl-name {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 600;
  overflow-wrap: anywhere;
}
.cv-dl-note {
  padding-inline-start: 1.45rem;
  color: var(--mp-warning-fg, rgb(var(--v-theme-warning)));
  font-size: var(--mp-text-caption, 0.75rem);
  line-height: 1.4;
}
.cv-dl-status {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 0.375rem;
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 500;
  white-space: nowrap;
}
.cv-dl-dot {
  inline-size: 0.45rem;
  block-size: 0.45rem;
  border-radius: 9999px;
}
.cv-dl-status--online {
  color: var(--mp-success-fg, rgb(var(--v-theme-success)));
}
.cv-dl-status--online .cv-dl-dot {
  background: rgb(var(--v-theme-success, 52, 211, 153));
}
.cv-dl-status--offline {
  color: var(--mp-warning-fg, rgb(var(--v-theme-warning)));
}
.cv-dl-status--offline .cv-dl-dot {
  background: rgb(var(--v-theme-warning, 245, 183, 79));
}
</style>

<script setup lang="ts">
import CirvelMark from '@/components/brand/CirvelMark.vue'
import CirvelWordmark from '@/components/brand/CirvelWordmark.vue'

withDefaults(
  defineProps<{
    subtitle?: string
    showRefresh?: boolean
    refreshing?: boolean
    showSwitch?: boolean
    switchLabel?: string
    switchIcon?: string
  }>(),
  { subtitle: '', showRefresh: false, refreshing: false, showSwitch: false, switchLabel: '', switchIcon: '' },
)
const emit = defineEmits<{ refresh: []; switch: []; close: [] }>()
</script>

<template>
  <header class="cv-dialog-head">
    <VToolbar color="surface" density="comfortable" flat class="px-0">
      <div class="cv-dialog-head__inner">
        <div class="d-flex align-center ga-2 flex-shrink-0">
          <CirvelMark :size="28" />
          <CirvelWordmark :height="15" />
          <template v-if="subtitle">
            <span class="text-medium-emphasis cv-hide-xs">·</span>
            <span class="text-body-2 text-medium-emphasis cv-hide-xs">{{ subtitle }}</span>
          </template>
        </div>

        <div class="d-flex align-center ga-1 flex-shrink-0">
          <VBtn
            color="default"
            href="https://cirvel.tidewren.com/guide/integrations/#integrations-moviepilot"
            rel="noopener noreferrer"
            size="small"
            target="_blank"
            variant="text"
            class="cv-docs-link cv-hide-xs"
          >
            <VIcon icon="mdi-book-open-page-variant-outline" size="16" start />教程
          </VBtn>
          <VBtn
            aria-label="打开 Cirvel 教程"
            color="default"
            href="https://cirvel.tidewren.com/guide/integrations/#integrations-moviepilot"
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
            v-if="showRefresh"
            aria-label="刷新状态"
            color="default"
            icon
            size="small"
            variant="text"
            :loading="refreshing"
            @click="emit('refresh')"
          >
            <VIcon icon="mdi-refresh" size="19" />
          </VBtn>
          <VBtn
            v-if="showSwitch && switchLabel"
            color="default"
            size="small"
            variant="text"
            class="cv-compact-btn"
            @click="emit('switch')"
          >
            <VIcon v-if="switchIcon" :icon="switchIcon" size="17" start class="cv-hide-xs" />{{ switchLabel }}
          </VBtn>
          <VDialogCloseBtn inner-class="cv-dialog-close-btn" @click="emit('close')" />
        </div>
      </div>
    </VToolbar>
    <VDivider />
  </header>
</template>

<style scoped>
.cv-dialog-head {
  position: sticky;
  inset-block-start: 0;
  z-index: 10;
  background: rgb(var(--v-theme-surface));
}
.cv-dialog-head__inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  inline-size: 100%;
  max-inline-size: 54rem;
  margin-inline: auto;
  padding-inline: 1.5rem;
}
.cv-dialog-close-btn {
  position: static;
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
@container (width <= 600px) {
  .cv-dialog-head__inner {
    padding-inline: 0.75rem;
  }
  .cv-compact-btn {
    min-inline-size: auto;
    padding-inline: 0.55rem;
  }
  .cv-hide-xs {
    display: none;
  }
  .cv-show-xs {
    display: inline-flex;
  }
}
</style>

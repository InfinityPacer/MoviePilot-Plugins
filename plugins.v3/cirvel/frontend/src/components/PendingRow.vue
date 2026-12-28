<script setup lang="ts">
import { computed } from 'vue'

import { getPendingRenderSpec, splitBreakablePath } from '@/data/pendingMeta'
import type { PendingActionId, PendingViewItem } from '@/types/cirvel'

const props = withDefaults(defineProps<{ item: PendingViewItem; compact?: boolean; busy?: boolean }>(), {
  compact: false,
  busy: false,
})
const emit = defineEmits<{ action: [item: PendingViewItem, actionId: PendingActionId] }>()
const spec = computed(() => getPendingRenderSpec(props.item))
</script>

<template>
  <article class="cv-pending-row" :class="{ 'cv-pending-row--compact': compact }">
    <VAvatar :color="spec.tone" variant="tonal" size="34" rounded="lg" class="mt-1">
      <VIcon :icon="spec.icon" size="18" />
    </VAvatar>

    <div class="cv-pending-row__body">
      <div class="cv-pending-row__title">
        <span class="cv-item-title">{{ item.title }}</span>
        <template v-if="item.subtitle"
          >{{ ' ' }}<span class="cv-meta cv-num">{{ item.subtitle }}</span></template
        >
      </div>
      <div class="cv-desc mt-1">{{ item.reason }}</div>
      <div v-if="item.meta || item.timeLabel" class="cv-meta cv-num mt-1">
        <span v-if="item.meta" :class="{ 'cv-mono': item.metaIsPath }">
          <template v-for="(part, pIdx) in splitBreakablePath(item.meta)" :key="pIdx">{{ part }}<wbr /></template>
        </span>
        <span v-if="item.meta && item.timeLabel" aria-hidden="true"> · </span>
        <span v-if="item.timeLabel">{{ item.timeLabel }}</span>
      </div>
    </div>

    <div v-if="spec.actions.length > 0 || spec.waitingHint" class="cv-pending-row__actions">
      <VBtn
        v-for="action in spec.actions"
        :key="action.id"
        :color="action.variant === 'tonal' ? 'primary' : action.variant === 'danger-text' ? 'error' : 'default'"
        :variant="action.variant === 'tonal' ? 'tonal' : 'text'"
        size="small"
        :loading="busy"
        :disabled="busy"
        @click="emit('action', item, action.id)"
      >
        {{ action.label }}
      </VBtn>
      <span v-if="spec.actions.length === 0 && spec.waitingHint" class="cv-meta cv-no-shrink">{{
        spec.waitingHint
      }}</span>
    </div>
  </article>
</template>

<style scoped>
.cv-pending-row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 0.875rem;
  align-items: start;
  padding: 0.9375rem 1.125rem;
}
.cv-pending-row--compact {
  grid-template-columns: auto minmax(0, 1fr);
  gap: 0.5rem 0.75rem;
  padding: 0.9375rem 1rem;
}
.cv-pending-row--compact .cv-pending-row__actions {
  grid-column: 2;
  flex-wrap: wrap;
}
.cv-pending-row__body {
  min-inline-size: 0;
}
.cv-pending-row__title {
  overflow-wrap: break-word;
}
.cv-pending-row__actions {
  display: flex;
  align-items: center;
  gap: 0.375rem;
}
.cv-pending-row__actions :deep(.v-btn--variant-text:first-child) {
  min-inline-size: auto;
  padding-inline: 0.5rem;
  margin-inline-start: -0.5rem;
}
@container (width <= 600px) {
  .cv-pending-row {
    grid-template-columns: auto minmax(0, 1fr);
    gap: 0.625rem 0.75rem;
    padding: 0.875rem 0.9375rem;
  }
  .cv-pending-row__actions {
    grid-column: 2;
    flex-wrap: wrap;
  }
}
</style>

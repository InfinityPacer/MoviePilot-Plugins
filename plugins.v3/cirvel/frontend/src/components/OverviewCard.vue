<script setup lang="ts">
import { computed } from 'vue'

import { buildOverviewSummary } from '@/data/overviewModel'
import type { CirvelStatusViewModel } from '@/types/cirvel'

const props = withDefaults(
  defineProps<{
    snapshot: CirvelStatusViewModel
    cardVariant?: 'flat' | 'elevated'
    cardClass?: string
    showSettingsEntry?: boolean
    refreshing?: boolean
  }>(),
  {
    cardVariant: 'elevated',
    cardClass: 'cv-glass-card',
    showSettingsEntry: true,
    refreshing: false,
  },
)

const emit = defineEmits<{ openSettings: []; refresh: [] }>()

const summary = computed(() => buildOverviewSummary(props.snapshot))
</script>

<template>
  <section class="d-flex flex-column ga-3 cv-min-0" aria-label="联动概况">
    <div class="cv-overview-section-head">
      <h2 class="cv-section-title cv-canvas-pill">联动概况</h2>
    </div>

    <VCard :variant="cardVariant" :class="cardClass">
      <div class="cv-reading-liner">
        <div class="cv-overview-head">
          <div class="d-flex align-center ga-2 cv-min-0">
            <span class="cv-status-dot" :class="`cv-status-dot--${summary.serverTone}`" aria-hidden="true" />
            <span class="cv-overview-server cv-num text-truncate" :title="summary.serverLabel">
              {{ summary.serverLabel }}
            </span>
          </div>
          <div class="d-flex align-center ga-1 flex-shrink-0">
            <VBtn
              color="default"
              icon
              size="x-small"
              variant="text"
              aria-label="刷新联动概况"
              title="刷新状态"
              :loading="refreshing"
              :disabled="refreshing"
              @click="emit('refresh')"
            >
              <VIcon icon="mdi-refresh" size="16" />
            </VBtn>
            <VBtn
              v-if="showSettingsEntry"
              color="default"
              size="small"
              variant="text"
              class="cv-overview-settings-btn"
              @click="emit('openSettings')"
            >
              设置
            </VBtn>
          </div>
        </div>

        <template v-if="summary.showMetrics">
          <VDivider />
          <div
            class="cv-overview-metrics"
            :class="{ 'cv-overview-metrics--triple': summary.metrics.length >= 3 }"
            aria-label="累计统计"
          >
            <div v-for="(cell, idx) in summary.metrics" :key="cell.id" class="cv-overview-metric">
              <div class="cv-overview-metric__inner" :class="{ 'cv-overview-metric__inner--bordered': idx > 0 }">
                <div class="cv-overview-metric__value cv-num">{{ cell.value }}</div>
                <div class="cv-meta cv-overview-metric__label">{{ cell.label }}</div>
              </div>
            </div>
          </div>
        </template>

        <VDivider />
        <ul class="cv-list-reset cv-overview-caps" aria-label="能力状态">
          <li
            v-for="(cap, idx) in summary.capabilities"
            :key="cap.id"
            class="cv-overview-cap"
            :class="{ 'cv-overview-cap--bordered': idx > 0 }"
          >
            <div class="d-flex align-center ga-2 cv-no-shrink">
              <span class="cv-cap-dot" :class="`cv-cap-dot--${cap.tone}`" aria-hidden="true" />
              <span class="cv-overview-cap__label">{{ cap.label }}</span>
            </div>

            <button
              v-if="cap.clickable && showSettingsEntry"
              type="button"
              class="cv-cap-pill cv-cap-pill--warning"
              @click="emit('openSettings')"
            >
              <span>{{ cap.statusText }}</span>
              <VIcon icon="mdi-chevron-right" size="14" aria-hidden="true" />
            </button>
            <span v-else class="cv-overview-cap__status cv-num" :class="`cv-overview-cap__status--${cap.tone}`">
              {{ cap.statusText }}
            </span>
          </li>
        </ul>
      </div>
    </VCard>
  </section>
</template>

<style scoped>
.cv-overview-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-block-size: 2.125rem;
  padding-inline: 0.25rem;
}
.cv-overview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.8125rem 0.75rem 0.8125rem 1rem;
}
.cv-overview-server {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.92));
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 600;
  line-height: 1.4;
}
.cv-overview-settings-btn {
  min-inline-size: auto;
  padding-inline: 0.5rem;
  color: var(--mp-primary-fg, rgba(var(--v-theme-on-surface), 0.88)) !important;
}
.cv-status-dot,
.cv-cap-dot {
  flex: 0 0 auto;
  border-radius: 9999px;
}
.cv-status-dot {
  inline-size: 0.5rem;
  block-size: 0.5rem;
}
.cv-cap-dot {
  inline-size: 0.375rem;
  block-size: 0.375rem;
}
.cv-status-dot--success,
.cv-cap-dot--success {
  background: rgb(var(--v-theme-success, var(--mp-success-rgb, 36, 138, 61)));
}
.cv-status-dot--warning,
.cv-cap-dot--warning {
  background: rgb(var(--v-theme-warning, var(--mp-warning-rgb, 217, 119, 6)));
}
.cv-status-dot--error,
.cv-cap-dot--error {
  background: rgb(var(--v-theme-error, var(--mp-destructive-rgb, 220, 38, 38)));
}
.cv-status-dot--neutral,
.cv-cap-dot--neutral {
  background: rgba(var(--v-theme-on-surface), 0.28);
}

.cv-overview-metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  background: var(--mp-list-group-bg, rgba(var(--v-theme-on-surface), 0.028));
}
.cv-overview-metrics--triple {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.cv-overview-metric {
  min-inline-size: 0;
  padding-block: 0.75rem;
}
.cv-overview-metric__inner {
  display: flex;
  flex-direction: column;
  gap: 0.15rem;
  padding-inline: 0.875rem;
}
.cv-overview-metric__inner--bordered {
  border-inline-start: 1px solid var(--mp-border-subtle, rgba(var(--v-theme-on-surface), 0.07));
}
.cv-overview-metric__value {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.94));
  font-size: var(--mp-text-title, 1rem);
  font-weight: 600;
  line-height: 1.25;
  letter-spacing: -0.015em;
  white-space: nowrap;
}
.cv-overview-metric__label {
  white-space: nowrap;
}

.cv-overview-caps {
  padding-block: 0.25rem;
}
.cv-overview-cap {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.65rem 1rem;
}
.cv-overview-cap--bordered {
  border-block-start: 1px solid var(--mp-border-subtle, rgba(var(--v-theme-on-surface), 0.06));
}
.cv-overview-cap__label {
  color: rgba(var(--v-theme-on-surface), var(--v-high-emphasis-opacity, 0.9));
  font-size: var(--mp-text-subbody, 0.8125rem);
  font-weight: 500;
  line-height: 1.4;
}
.cv-overview-cap__status {
  min-inline-size: 0;
  text-align: end;
  font-size: var(--mp-text-caption, 0.75rem);
  line-height: 1.4;
}
.cv-overview-cap__status--success {
  color: rgba(var(--v-theme-on-surface), 0.82);
}
.cv-overview-cap__status--neutral {
  color: var(--mp-faint, rgba(var(--v-theme-on-surface), 0.5));
}
.cv-overview-cap__status--warning {
  color: var(--mp-warning-fg, #b45309);
  font-weight: 600;
}
.cv-cap-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.125rem;
  flex: 0 0 auto;
  appearance: none;
  margin: 0;
  padding: 0.14rem 0.42rem 0.14rem 0.55rem;
  border-radius: 9999px;
  font-family: inherit;
  font-size: var(--mp-text-caption, 0.75rem);
  font-weight: 600;
  line-height: 1.35;
  white-space: nowrap;
  cursor: pointer;
  transition: opacity 140ms cubic-bezier(0.2, 0.8, 0.2, 1);
}
.cv-cap-pill--warning {
  border: 1px solid var(--mp-warning-border, rgba(217, 119, 6, 0.3));
  background: var(--mp-warning-soft, rgba(217, 119, 6, 0.13));
  color: var(--mp-warning-fg, #b45309);
}
.cv-cap-pill:hover {
  opacity: 0.84;
}
.cv-cap-pill:focus-visible {
  outline: 2px solid var(--mp-ring, rgb(var(--v-theme-primary)));
  outline-offset: 2px;
}

@media (prefers-reduced-motion: reduce) {
  .cv-cap-pill {
    transition: none;
  }
}
</style>

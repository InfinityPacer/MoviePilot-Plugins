<script setup lang="ts">
withDefaults(
  defineProps<{
    id: string
    title: string
    description: string
    modelValue: boolean
    badge?: string
    badgeTone?: 'danger' | 'neutral'
    alignTop?: boolean
  }>(),
  {
    badge: '',
    badgeTone: 'danger',
    alignTop: false,
  },
)

const emit = defineEmits<{
  'update:modelValue': [boolean]
}>()
</script>

<template>
  <div class="cv-setting-row" :class="{ 'cv-setting-row--top': alignTop }">
    <div class="cv-setting-row__copy">
      <div class="d-flex flex-wrap align-center ga-2">
        <label :for="id" class="cv-item-title cv-setting-label">{{ title }}</label>
        <span v-if="badge" :class="badgeTone === 'danger' ? 'cv-tag-danger' : 'cv-tag-neutral'">{{ badge }}</span>
      </div>
      <div class="cv-desc mt-1">{{ description }}</div>
      <slot />
    </div>
    <VSwitch
      :id="id"
      :model-value="modelValue"
      color="primary"
      hide-details
      @update:model-value="emit('update:modelValue', Boolean($event))"
    />
  </div>
</template>

<style scoped>
.cv-tag-danger,
.cv-tag-neutral {
  display: inline-flex;
  align-items: center;
  padding: 0.08rem 0.45rem;
  border-radius: 9999px;
  font-size: 0.6875rem;
  line-height: 1.35;
  white-space: nowrap;
}
.cv-tag-danger {
  border: 1px solid var(--mp-warning-border, rgba(245, 158, 11, 0.34));
  background: var(--mp-warning-soft, rgba(245, 158, 11, 0.14));
  color: var(--mp-warning-fg, #d97706);
  font-weight: 600;
}
.cv-tag-neutral {
  border: 1px solid var(--mp-border, rgba(var(--v-theme-on-surface), 0.14));
  background: var(--mp-muted, rgba(var(--v-theme-on-surface), 0.06));
  color: rgba(var(--v-theme-on-surface), 0.76);
  font-weight: 500;
}
</style>

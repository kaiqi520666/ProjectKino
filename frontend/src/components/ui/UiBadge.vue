<script setup lang="ts">
import type { RouteLocationRaw } from 'vue-router'

export type UiBadgeTone = 'neutral' | 'gold' | 'success' | 'danger' | 'info' | 'purple'

withDefaults(
  defineProps<{
    tone?: UiBadgeTone
    variant?: 'soft' | 'chip'
    pill?: boolean
    truncate?: boolean
    to?: RouteLocationRaw
    title?: string
  }>(),
  {
    tone: 'neutral',
    variant: 'soft',
    pill: false,
    truncate: false,
  },
)
</script>

<template>
  <RouterLink
    v-if="to"
    :to="to"
    :title="title"
    class="ui-badge ui-badge--link"
    :class="[
      `ui-badge--${variant}`,
      `ui-badge--${tone}`,
      { 'is-pill': pill, 'is-truncate': truncate },
    ]"
  >
    <slot name="leading" />
    <span class="ui-badge__label"><slot /></span>
  </RouterLink>
  <span
    v-else
    :title="title"
    class="ui-badge"
    :class="[
      `ui-badge--${variant}`,
      `ui-badge--${tone}`,
      { 'is-pill': pill, 'is-truncate': truncate },
    ]"
  >
    <slot name="leading" />
    <span class="ui-badge__label"><slot /></span>
  </span>
</template>

<style scoped>
.ui-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: var(--badge-height);
  padding: 0 7px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-badge);
  background: var(--surface-soft);
  color: var(--color-muted);
  font-size: 11px;
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
  vertical-align: middle;
}

.ui-badge.is-pill {
  border-radius: 999px;
  padding: 0 8px;
}

.ui-badge.is-truncate {
  max-width: 136px;
}

.ui-badge.is-truncate .ui-badge__label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ui-badge__label {
  display: inline-flex;
  align-items: center;
  min-width: 0;
}

.ui-badge--chip {
  font-weight: 400;
  background: var(--surface-subtle);
}

.ui-badge--link {
  text-decoration: none;
  transition: border-color 0.14s ease, color 0.14s ease, background-color 0.14s ease;
}

.ui-badge--link:hover {
  border-color: var(--gold-border);
  color: var(--color-gold-soft);
  background: var(--gold-tint-subtle);
}

.ui-badge--gold {
  border-color: var(--gold-border);
  background: var(--gold-tint);
  color: var(--color-gold-soft);
}

.ui-badge--success {
  border-color: var(--success-border);
  background: var(--success-tint);
  color: var(--color-success);
}

.ui-badge--danger {
  border-color: var(--error-border);
  background: var(--error-tint);
  color: var(--color-error);
}

.ui-badge--info {
  border-color: var(--info-border);
  background: var(--info-tint);
  color: var(--color-info);
}

.ui-badge--purple {
  border-color: var(--purple-border);
  background: var(--purple-tint);
  color: var(--color-accent-purple);
}
</style>

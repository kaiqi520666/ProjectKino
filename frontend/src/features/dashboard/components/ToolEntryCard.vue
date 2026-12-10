<script setup lang="ts">
import type { Component } from 'vue'
import { ArrowUpRight } from 'lucide-vue-next'

defineProps<{
  title: string
  description?: string
  icon: Component
  imageUrl?: string
  imageAlt?: string
  disabled?: boolean
}>()
defineEmits<{ select: [] }>()
</script>

<template>
  <button type="button" class="tool-entry-card" :disabled="disabled" @click="$emit('select')">
    <img
      v-if="imageUrl"
      :src="imageUrl"
      :alt="imageAlt || ''"
      class="tool-entry-bg"
      loading="eager"
      decoding="async"
      aria-hidden="true"
    />
    <span class="tool-entry-symbol" aria-hidden="true">
      <component :is="icon" :size="20" :stroke-width="1.6" />
    </span>
    <div class="tool-entry-text">
      <strong>{{ title }}</strong>
      <span v-if="description" class="tool-entry-description">{{ description }}</span>
    </div>
    <ArrowUpRight :size="17" class="tool-entry-arrow" aria-hidden="true" />
  </button>
</template>

<style scoped>
.tool-entry-card { position: relative; isolation: isolate; overflow: hidden; display: flex; flex-direction: column; justify-content: center; align-items: flex-start; gap: 14px; min-width: 0; min-height: 184px; padding: 24px 28px; border: 1px solid var(--border-subtle); border-radius: 8px; background: linear-gradient(135deg, var(--color-surface-raised) 0%, var(--color-surface) 100%); color: var(--color-text); text-align: left; cursor: pointer; transition: border-color .2s ease, background .2s ease; }
.tool-entry-card:hover:not(:disabled) { border-color: var(--gold-border); }
.tool-entry-bg { position: absolute; top: 0; right: 0; z-index: -1; height: 100%; width: auto; max-width: none; pointer-events: none; user-select: none; opacity: .94; -webkit-mask-image: linear-gradient(90deg, transparent 0%, rgb(0 0 0 / 78%) 34%, var(--color-black) 54%); mask-image: linear-gradient(90deg, transparent 0%, rgb(0 0 0 / 78%) 34%, var(--color-black) 54%); transition: transform .35s ease, opacity .25s ease; }
.tool-entry-card:hover:not(:disabled) .tool-entry-bg { transform: scale(1.03) translateX(-2px); opacity: 1; }
.tool-entry-symbol { position: relative; z-index: 1; display: grid; place-items: center; width: 40px; height: 40px; flex-shrink: 0; border: 1px solid var(--gold-border-subtle); border-radius: 8px; background: var(--gold-tint); color: var(--color-gold-soft); }
.tool-entry-text { position: relative; z-index: 1; display: flex; flex-direction: column; gap: 4px; max-width: 58%; }
.tool-entry-text strong { font-size: 18px; font-weight: 500; line-height: 1.4; }
.tool-entry-description { color: var(--color-muted); font-size: 12px; line-height: 1.5; }
.tool-entry-arrow { position: absolute; top: 22px; right: 22px; z-index: 1; color: var(--color-muted); transition: color .2s ease, transform .2s ease; }
.tool-entry-card:hover:not(:disabled) .tool-entry-arrow { color: var(--color-gold-soft); transform: translate(2px, -2px); }
.tool-entry-card:disabled { opacity: .45; cursor: not-allowed; }
@media (max-width: 560px) {
  .tool-entry-card { min-height: 156px; padding: 20px; }
  .tool-entry-arrow { top: 18px; right: 16px; }
  .tool-entry-text { max-width: 100%; }
  .tool-entry-bg { opacity: .42; }
}
@media (prefers-reduced-motion: reduce) {
  .tool-entry-bg, .tool-entry-arrow { transition: none; }
}
</style>

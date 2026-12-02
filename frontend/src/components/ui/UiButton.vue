<script setup lang="ts">
import { computed } from 'vue'
import type { RouteLocationRaw } from 'vue-router'
import { LoaderCircle } from 'lucide-vue-next'

const props = withDefaults(
  defineProps<{
    variant?: 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger'
    size?: 'xs' | 'sm' | 'md' | 'lg'
    type?: 'button' | 'submit' | 'reset'
    to?: RouteLocationRaw
    href?: string
    download?: string | boolean
    target?: string
    rel?: string
    disabled?: boolean
    loading?: boolean
  }>(),
  { variant: 'secondary', size: 'md', type: 'button' },
)

const spinnerSize = computed(() => (props.size === 'xs' ? 13 : props.size === 'sm' ? 14 : 16))
const isDisabled = computed(() => Boolean(props.disabled || props.loading))
const resolvedRel = computed(() => props.rel || (props.target === '_blank' ? 'noopener noreferrer' : undefined))
const resolvedDownload = computed(() => {
  if (props.download === false || props.download === undefined) return undefined
  return props.download === true ? '' : props.download
})

function onLinkClick(event: MouseEvent) {
  if (!isDisabled.value) return
  event.preventDefault()
  event.stopImmediatePropagation()
}
</script>

<template>
  <RouterLink
    v-if="to"
    :to="to"
    class="ui-button"
    :class="[`ui-button--${variant}`, `ui-button--${size}`]"
    :tabindex="isDisabled ? -1 : undefined"
    :aria-disabled="isDisabled ? 'true' : undefined"
    :aria-busy="loading ? 'true' : undefined"
    @click="onLinkClick"
  >
    <LoaderCircle v-if="loading" class="ui-spin" :size="spinnerSize" aria-hidden="true" />
    <slot v-else name="leading" />
    <span v-if="$slots.default" class="ui-button__label"><slot /></span>
    <slot name="trailing" />
  </RouterLink>
  <a
    v-else-if="href"
    :href="isDisabled ? undefined : href"
    :download="isDisabled ? undefined : resolvedDownload"
    :target="target"
    :rel="resolvedRel"
    class="ui-button"
    :class="[`ui-button--${variant}`, `ui-button--${size}`]"
    :tabindex="isDisabled ? -1 : undefined"
    :aria-disabled="isDisabled ? 'true' : undefined"
    :aria-busy="loading ? 'true' : undefined"
    @click="onLinkClick"
  >
    <LoaderCircle v-if="loading" class="ui-spin" :size="spinnerSize" aria-hidden="true" />
    <slot v-else name="leading" />
    <span v-if="$slots.default" class="ui-button__label"><slot /></span>
    <slot name="trailing" />
  </a>
  <button
    v-else
    :type="type"
    class="ui-button"
    :class="[`ui-button--${variant}`, `ui-button--${size}`]"
    :disabled="disabled || loading"
    :aria-busy="loading || undefined"
  >
    <LoaderCircle v-if="loading" class="ui-spin" :size="spinnerSize" aria-hidden="true" />
    <slot v-else name="leading" />
    <span v-if="$slots.default" class="ui-button__label"><slot /></span>
    <slot name="trailing" />
  </button>
</template>

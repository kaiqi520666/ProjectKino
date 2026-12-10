<script setup lang="ts">
import type { Component } from 'vue'
import { Check } from 'lucide-vue-next'
import { DropdownMenuContent, DropdownMenuItem, DropdownMenuPortal, DropdownMenuRoot, DropdownMenuSeparator, DropdownMenuTrigger } from 'reka-ui'

export interface UiDropdownItem {
  value: string
  label: string
  icon?: Component
  active?: boolean
  disabled?: boolean
  danger?: boolean
  separator?: boolean
}

defineProps<{ items: readonly UiDropdownItem[] }>()
defineEmits<{ select: [value: string] }>()
</script>

<template>
  <DropdownMenuRoot>
    <DropdownMenuTrigger as-child><slot /></DropdownMenuTrigger>
    <DropdownMenuPortal>
      <DropdownMenuContent class="ui-popover ui-dropdown" align="end" :side-offset="6" :collision-padding="12">
        <template v-for="item in items" :key="item.value">
          <DropdownMenuSeparator v-if="item.separator" class="ui-menu-separator" />
          <DropdownMenuItem :disabled="item.disabled" class="ui-menu-item" :class="{ 'is-danger': item.danger, 'is-active': item.active }" @select="$emit('select', item.value)">
            <component :is="item.icon" v-if="item.icon" class="ui-menu-item-icon" :size="15" :stroke-width="1.75" aria-hidden="true" />
            <span class="ui-menu-item-label">{{ item.label }}</span>
            <Check v-if="item.active" class="ui-menu-item-check" :size="14" :stroke-width="2.2" aria-hidden="true" />
          </DropdownMenuItem>
        </template>
      </DropdownMenuContent>
    </DropdownMenuPortal>
  </DropdownMenuRoot>
</template>

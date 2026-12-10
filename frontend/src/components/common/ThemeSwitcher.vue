<script setup lang="ts">
import { computed } from 'vue'
import { Monitor, Moon, Sun } from 'lucide-vue-next'
import UiDropdown, { type UiDropdownItem } from '@/components/ui/UiDropdown.vue'
import type { ThemePreference } from '@/lib/theme'
import { useThemeStore } from '@/stores/theme'

const theme = useThemeStore()

const items = computed<UiDropdownItem[]>(() => [
  { value: 'system', label: '跟随系统', icon: Monitor, active: theme.preference === 'system' },
  { value: 'light', label: '明亮模式', icon: Sun, active: theme.preference === 'light' },
  { value: 'dark', label: '暗黑模式', icon: Moon, active: theme.preference === 'dark' },
])

const triggerLabel = computed(() => {
  if (theme.preference === 'light') return '主题：明亮模式'
  if (theme.preference === 'dark') return '主题：暗黑模式'
  return `主题：跟随系统（当前${theme.isLight ? '明亮' : '暗黑'}）`
})

function handleSelect(value: string) {
  if (value === 'system' || value === 'light' || value === 'dark') {
    theme.setPreference(value as ThemePreference)
  }
}
</script>

<template>
  <UiDropdown :items="items" @select="handleSelect">
    <button
      type="button"
      class="ui-icon-button theme-switcher-trigger"
      :aria-label="triggerLabel"
      :title="triggerLabel"
    >
      <Monitor v-if="theme.preference === 'system'" :size="17" :stroke-width="1.75" aria-hidden="true" />
      <Sun v-else-if="theme.preference === 'light'" :size="17" :stroke-width="1.75" aria-hidden="true" />
      <Moon v-else :size="17" :stroke-width="1.75" aria-hidden="true" />
    </button>
  </UiDropdown>
</template>

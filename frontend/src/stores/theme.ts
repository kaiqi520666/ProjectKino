import { acceptHMRUpdate, defineStore } from 'pinia'
import { computed, ref } from 'vue'
import {
  applyResolvedThemeToDocument,
  detectSystemPrefersDark,
  isForceDarkPath,
  readStoredThemePreference,
  resolveEffectiveTheme,
  THEME_STORAGE_KEY,
  writeStoredThemePreference,
  type ResolvedTheme,
  type ThemePreference,
} from '@/lib/theme'

export const useThemeStore = defineStore('theme', () => {
  const preference = ref<ThemePreference>(readStoredThemePreference())
  const systemPrefersDark = ref<boolean>(detectSystemPrefersDark())
  const routeForceDark = ref<boolean>(
    typeof window !== 'undefined' ? isForceDarkPath(window.location.pathname) : false,
  )

  const resolvedTheme = computed<ResolvedTheme>(() =>
    resolveEffectiveTheme(preference.value, systemPrefersDark.value, routeForceDark.value),
  )
  const isLight = computed(() => resolvedTheme.value === 'light')
  const isDark = computed(() => resolvedTheme.value === 'dark')

  let initialized = false

  function syncDom() {
    applyResolvedThemeToDocument(resolvedTheme.value)
  }

  function setPreference(next: ThemePreference) {
    preference.value = next
    writeStoredThemePreference(next)
    syncDom()
  }

  function setRouteForceDark(forceDark: boolean) {
    if (routeForceDark.value === forceDark) {
      syncDom()
      return
    }
    routeForceDark.value = forceDark
    syncDom()
  }

  function init() {
    if (initialized) {
      syncDom()
      return
    }
    initialized = true
    preference.value = readStoredThemePreference()
    systemPrefersDark.value = detectSystemPrefersDark()
    syncDom()

    if (typeof window === 'undefined') return

    if (typeof window.matchMedia === 'function') {
      const mql = window.matchMedia('(prefers-color-scheme: dark)')
      const onChange = (event: MediaQueryListEvent) => {
        systemPrefersDark.value = event.matches
        syncDom()
      }
      if (typeof mql.addEventListener === 'function') {
        mql.addEventListener('change', onChange)
      }
    }

    window.addEventListener('storage', (event) => {
      if (event.key !== THEME_STORAGE_KEY) return
      preference.value = readStoredThemePreference()
      syncDom()
    })
  }

  return {
    preference,
    systemPrefersDark,
    routeForceDark,
    resolvedTheme,
    isLight,
    isDark,
    setPreference,
    setRouteForceDark,
    init,
  }
})

if (import.meta.hot) {
  import.meta.hot.accept(acceptHMRUpdate(useThemeStore, import.meta.hot))
}

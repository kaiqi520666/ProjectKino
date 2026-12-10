import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import { resetSessionStores } from './session-reset'
import { useUserAssetsStore } from './features/assets/user-assets-store'
import { extractErrorMessage } from './lib/format'
import { setUnauthorizedHandler } from './lib/http'
import { isJobWatchAbortedError } from './lib/jobs'
import { registerMediaLibraryCollector } from './lib/media-library-collector'
import { useThemeStore } from './stores/theme'
import { useUiStore } from './stores/ui'
import './styles/index.css'

const pinia = createPinia()
const app = createApp(App).use(pinia).use(router)

const themeStore = useThemeStore(pinia)
themeStore.init()
router.afterEach((to) => {
  const forceDark = to.matched.some((record) => Boolean(record.meta.forceDark))
  themeStore.setRouteForceDark(forceDark)
})

registerMediaLibraryCollector({
  ensureLoaded: () => useUserAssetsStore(pinia).ensureLoaded(),
  isSaved: (kind, mediaUrl, mediaKey) => useUserAssetsStore(pinia).isSaved(kind, mediaUrl, mediaKey),
  toggleMediaAsset: (input) => useUserAssetsStore(pinia).toggleMediaAsset(input),
})

let lastGlobalErrorAt = 0
function reportUnhandledError(error: unknown, context: string) {
  if (isJobWatchAbortedError(error)) return
  if (import.meta.env.DEV) {
    console.error(`[FrameDrama:${context}]`, error)
  }
  const now = Date.now()
  if (now - lastGlobalErrorAt < 3000) return
  lastGlobalErrorAt = now
  useUiStore(pinia).notify(extractErrorMessage(error, '页面发生异常，请刷新后重试'), 'error')
}

app.config.errorHandler = (err, _instance, info) => {
  reportUnhandledError(err, `vue:${info}`)
}

if (typeof window !== 'undefined') {
  window.addEventListener('unhandledrejection', (event) => {
    reportUnhandledError(event.reason, 'unhandledrejection')
  })
}

let handlingUnauthorized = false

setUnauthorizedHandler(() => {
  const current = router.currentRoute.value
  const onProtectedRoute = current.matched.some((record) => record.meta.requiresAuth)
  resetSessionStores(pinia)
  if (!onProtectedRoute || handlingUnauthorized) return

  handlingUnauthorized = true
  useUiStore(pinia).notify('登录已过期，请重新登录', 'error')
  void router.replace({ name: 'login', query: { next: current.fullPath } }).finally(() => {
    handlingUnauthorized = false
  })
})

app.mount('#app')

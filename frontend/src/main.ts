import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import { extractErrorMessage } from './lib/format'
import { setUnauthorizedHandler } from './lib/http'
import { useAuthStore } from './stores/auth'
import { useUiStore } from './stores/ui'
import { clearModelCatalogCache } from './features/studio/composables/useModelCatalog'
import { useAnnouncementStore } from './features/announcements/announcement-store'
import { useCanvasStore } from './features/canvas/canvas-store'
import { useAssetExtractStore } from './features/studio/asset-extract-store'
import { isJobWatchAbortedError } from './features/studio/job-stream'
import { useScriptJobStore } from './features/studio/script-job-store'
import { useStoryboardJobStore } from './features/studio/storyboard-job-store'
import { useStudioStore } from './features/studio/studio-store'
import './styles/index.css'

const pinia = createPinia()
const app = createApp(App).use(pinia).use(router)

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
  const auth = useAuthStore(pinia)
  const studio = useStudioStore(pinia)
  const canvas = useCanvasStore(pinia)
  const current = router.currentRoute.value
  const onProtectedRoute = current.matched.some((record) => record.meta.requiresAuth)
  auth.clearSession()
  useAnnouncementStore(pinia).clearSession()
  useScriptJobStore(pinia).clearAll()
  useAssetExtractStore(pinia).clearAll()
  useStoryboardJobStore(pinia).clearAll()
  studio.clearProjects()
  canvas.clearAll()
  clearModelCatalogCache()
  if (!onProtectedRoute || handlingUnauthorized) return

  handlingUnauthorized = true
  useUiStore(pinia).notify('登录已过期，请重新登录', 'error')
  void router.replace({ name: 'login', query: { next: current.fullPath } }).finally(() => {
    handlingUnauthorized = false
  })
})

app.mount('#app')

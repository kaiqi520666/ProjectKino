import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { adminRoutes } from './admin'
import { canvasEditorRoute } from './canvas'
import { workspaceRoutes } from './workspace'

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  scrollBehavior(to, _from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) {
      return { el: to.hash, top: 88, behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }
    }
    return { top: 0 }
  },
  routes: [
    { path: '/', name: 'home', component: () => import('@/views/HomeView.vue'), meta: { forceDark: true } },
    { path: '/api-docs', name: 'api-docs', component: () => import('@/features/open-api/views/ApiDocsView.vue'), meta: { title: 'API 对接文档', forceDark: true } },
    { path: '/login', name: 'login', component: () => import('@/views/AuthView.vue'), meta: { forceDark: true } },
    { path: '/register', redirect: to => ({ path: '/login', query: { ...to.query, mode: 'register' } }) },
    ...workspaceRoutes,
    ...adminRoutes,
    canvasEditorRoute,
    ...(import.meta.env.DEV ? [{
          path: '/__dev/components',
          name: 'component-preview',
          component: () => import('@/dev/ComponentPreview.vue'),
        }] : []),
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: () => import('@/views/NotFoundView.vue'),
      meta: { title: '页面未找到' },
    },
  ],
})

const CHUNK_RELOAD_KEY = 'framedrama_chunk_reload'

function isDynamicImportError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error ?? '')
  return /Failed to fetch dynamically imported module|Importing a module script failed|Loading chunk .* failed|ChunkLoadError/i.test(message)
}

router.onError((error, to) => {
  if (!isDynamicImportError(error) || typeof window === 'undefined') return
  try {
    const target = to?.fullPath || window.location.pathname
    if (sessionStorage.getItem(CHUNK_RELOAD_KEY) === target) {
      sessionStorage.removeItem(CHUNK_RELOAD_KEY)
      useUiStore().notify('页面资源加载失败，请手动刷新浏览器', 'error')
      return
    }
    sessionStorage.setItem(CHUNK_RELOAD_KEY, target)
    window.location.assign(target)
  } catch {
    window.location.reload()
  }
})

router.isReady().then(() => {
  try {
    sessionStorage.removeItem(CHUNK_RELOAD_KEY)
  } catch {
    // Ignore storage access errors in restricted contexts.
  }
}).catch(() => {})

router.beforeEach(async (to, from) => {
  const requiresAuth = to.matched.some((record) => record.meta.requiresAuth)
  const requiresAdmin = to.matched.some((record) => record.meta.requiresAdmin)
  if (!requiresAuth && !requiresAdmin) return true

  const auth = useAuthStore()
  const user = auth.user ?? await auth.hydrate()
  if (!user) {
    if (auth.token && auth.hydrateError) {
      useUiStore().notify(auth.hydrateError, 'error')
      if (from.matched.length > 0) return false
      return { name: 'home' }
    }
    return { name: 'login', query: { next: to.fullPath } }
  }

  if (requiresAdmin && user.role !== 'admin') {
    useUiStore().notify('需要管理员权限', 'error')
    return { path: '/workspace' }
  }
  return true
})

const DEFAULT_DOCUMENT_TITLE = '有嘉短剧 · AI 漫剧创作'

router.afterEach((to) => {
  if (typeof document === 'undefined') return
  const title = typeof to.meta.title === 'string' ? to.meta.title.trim() : ''
  if (!title) {
    document.title = DEFAULT_DOCUMENT_TITLE
    return
  }
  const isAdmin = to.matched.some((record) => Boolean(record.meta.requiresAdmin))
  document.title = isAdmin ? `后台 · ${title} | 有嘉短剧` : `${title} | 有嘉短剧`
})

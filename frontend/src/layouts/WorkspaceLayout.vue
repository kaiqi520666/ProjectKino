<script setup lang="ts">
import { computed, onMounted, provide, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import UiDialog from '@/components/ui/UiDialog.vue'
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue'
import WorkspacePriceDialog from '@/components/workspace/WorkspacePriceDialog.vue'
import WorkspaceRechargeDialog from '@/components/workspace/WorkspaceRechargeDialog.vue'
import WorkspaceSidebar from '@/components/workspace/WorkspaceSidebar.vue'
import type { WorkspaceBreadcrumb, WorkspaceUser } from '@/components/workspace/workspace-navigation'
import AnnouncementsDialog from '@/features/announcements/components/AnnouncementsDialog.vue'
import { useAnnouncementStore } from '@/features/announcements/announcement-store'
import { useArtStylesStore } from '@/features/art-styles/art-styles-store'
import { useBannersStore } from '@/features/banners/banners-store'
import { resetSessionStores } from '@/session-reset'
import { useAuthStore } from '@/stores/auth'
import '@/styles/workspace.css'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const announcements = useAnnouncementStore()
const artStylesStore = useArtStylesStore()
const bannersStore = useBannersStore()

const mobileOpen = ref(false)
const pricesOpen = ref(false)
const rechargeOpen = ref(false)
const announcementsOpen = ref(false)
const adminReviewCount = ref(0)
const adminArchivedCount = ref(0)

const isAdminRoute = computed(() => route.matched.some((r) => Boolean(r.meta.requiresAdmin)))
const canRenderView = computed(() => auth.isAuthenticated && (!isAdminRoute.value || auth.isAdmin))
const user = computed<WorkspaceUser | null>(() =>
  auth.user ? { name: auth.user.nickname || auth.user.email } : null,
)
const breadcrumbs = computed<WorkspaceBreadcrumb[]>(() => {
  const title = String(route.meta.title || '创作首页')
  if (isAdminRoute.value) {
    return [{ label: '后台', to: '/admin' }, { label: title }]
  }
  if (route.meta.workspaceNav === 'account') {
    return [{ label: '我的', to: '/account/credits' }, { label: title }]
  }
  return [{ label: title }]
})

async function refreshAdminReviewBadge() {
  if (!auth.isAdmin) return
  try {
    const { getAdminOverview } = await import('@/features/admin/api')
    const overview = await getAdminOverview()
    adminReviewCount.value = overview.reviewJobs
    adminArchivedCount.value = overview.archivedProjects
  } catch {
    // Ignore transient badge error.
  }
}

provide('refreshAdminReviewBadge', refreshAdminReviewBadge)

watch(() => route.fullPath, () => {
  mobileOpen.value = false
})

onMounted(async () => {
  void artStylesStore.ensureLoaded()
  void bannersStore.ensureLoaded()
  if (auth.isAdmin) await refreshAdminReviewBadge()
})

async function handleLogout() {
  await auth.logout()
  resetSessionStores()
  await router.replace('/login')
}
</script>

<template>
  <div class="workspace-shell">
    <a class="workspace-skip-link" href="#workspace-main">跳到主要内容</a>
    <div class="workspace-desktop-sidebar">
      <WorkspaceSidebar
        :admin-review-count="adminReviewCount"
        :admin-archived-count="adminArchivedCount"
      />
    </div>
    <div class="workspace-body">
      <WorkspaceHeader
        :breadcrumbs="breadcrumbs"
        :balance="auth.numericBalance"
        :user="user"
        :is-admin="auth.isAdmin"
        :preview="false"
        :unread-announcements="announcements.unreadCount"
        @menu="mobileOpen = true"
        @prices="pricesOpen = true"
        @announcements="announcementsOpen = true"
        @recharge="rechargeOpen = true"
        @account="router.push('/account')"
        @admin="router.push('/admin')"
        @login="router.push({ path: '/login', query: { next: route.fullPath } })"
        @logout="handleLogout"
        @home="router.push('/')"
      />
      <main id="workspace-main" class="workspace-main" tabindex="-1">
        <RouterView v-if="canRenderView" />
      </main>
    </div>

    <UiDialog v-model:open="mobileOpen" title="有嘉工作台" description="短剧 · 画布 · 素材">
      <div class="workspace-mobile-navigation">
        <WorkspaceSidebar
          :admin-review-count="adminReviewCount"
          :admin-archived-count="adminArchivedCount"
          @navigate="mobileOpen = false"
        />
      </div>
    </UiDialog>

    <WorkspacePriceDialog v-model:open="pricesOpen" />

    <WorkspaceRechargeDialog
      v-model:open="rechargeOpen"
      @open-bills="router.push({ name: 'account-credits' })"
    />

    <AnnouncementsDialog v-model:open="announcementsOpen" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowUpRight, Menu } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiIconButton from '@/components/ui/UiIconButton.vue'
import { useAuthStore } from '@/stores/auth'
import { siteNavigation } from './site-navigation'
import type { SiteNavItem } from './site-navigation'
import '@/styles/site.css'

withDefaults(defineProps<{ items?: readonly SiteNavItem[] }>(), { items: () => siteNavigation })
defineEmits<{ account: [mode: 'login' | 'register'] }>()
const route = useRoute()
const auth = useAuthStore()
const menuOpen = ref(false)
const authHydrating = computed(() => Boolean(auth.token && !auth.user && !auth.hydrateError))
watch(() => route.fullPath, () => { menuOpen.value = false })
</script>

<template>
  <header class="site-header">
    <div class="site-header-inner">
      <RouterLink to="/" class="site-brand" aria-label="有嘉短剧首页">
        <img src="/brand/framedrama-logo.svg" alt="" width="36" height="36" />
        <span>有嘉<span class="site-brand-sub">短剧</span><small>YOUJIA</small></span>
      </RouterLink>
      <nav class="site-desktop-nav" aria-label="主导航">
        <RouterLink v-for="item in items" :key="item.to" :to="item.to">
          <component :is="item.icon" v-if="item.icon" :size="15" :stroke-width="1.8" aria-hidden="true" />
          <span>{{ item.label }}</span>
        </RouterLink>
      </nav>
      <div class="site-header-actions">
        <template v-if="auth.isAuthenticated">
          <UiButton to="/workspace" variant="primary" size="sm">进入工作台<template #trailing><ArrowUpRight :size="15" aria-hidden="true" /></template></UiButton>
        </template>
        <template v-else-if="authHydrating">
          <UiButton to="/workspace" variant="primary" size="sm" loading>进入工作台</UiButton>
        </template>
        <template v-else>
          <UiButton class="site-login" variant="ghost" @click="$emit('account', 'login')">登录</UiButton>
          <UiButton variant="primary" size="sm" @click="$emit('account', 'register')">开始创作<template #trailing><ArrowUpRight :size="15" aria-hidden="true" /></template></UiButton>
        </template>
        <div class="site-mobile-menu">
          <UiDialog v-model:open="menuOpen" title="探索有嘉" description="让每一份想象，都有自己的画面。">
            <template #trigger><UiIconButton label="打开导航"><Menu :size="20" /></UiIconButton></template>
            <nav class="site-mobile-nav" aria-label="手机导航">
              <RouterLink v-for="item in items" :key="item.to" :to="item.to" @click="menuOpen = false">
                <span class="site-mobile-nav-label">
                  <component :is="item.icon" v-if="item.icon" :size="16" :stroke-width="1.8" aria-hidden="true" />
                  <span>{{ item.label }}</span>
                </span>
                <ArrowUpRight :size="16" aria-hidden="true" />
              </RouterLink>
              <RouterLink v-if="auth.isAuthenticated" to="/workspace" @click="menuOpen = false">进入工作台<ArrowUpRight :size="16" aria-hidden="true" /></RouterLink>
              <button v-else type="button" @click="menuOpen = false; $emit('account', 'login')">登录账号<ArrowUpRight :size="16" aria-hidden="true" /></button>
            </nav>
          </UiDialog>
        </div>
      </div>
    </div>
  </header>
</template>

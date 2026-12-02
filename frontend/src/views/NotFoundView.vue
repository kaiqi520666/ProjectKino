<script setup lang="ts">
import { useRouter } from 'vue-router'
import EmptyState from '@/components/business/EmptyState.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()

function goHome() {
  void router.replace(auth.token ? { name: 'workspace' } : { name: 'home' })
}
</script>

<template>
  <main class="not-found-page">
    <EmptyState title="页面不存在" description="当前访问的地址无效或已被移除。">
      <div class="not-found-actions">
        <UiButton variant="secondary" size="sm" @click="router.back()">返回上一页</UiButton>
        <UiButton variant="primary" size="sm" @click="goHome">
          {{ auth.token ? '返回工作台' : '返回首页' }}
        </UiButton>
      </div>
    </EmptyState>
  </main>
</template>

<style scoped>
.not-found-page {
  display: grid;
  place-items: center;
  min-height: 100dvh;
  padding: 24px;
  background: var(--color-canvas);
  color: var(--color-text);
}

.not-found-actions {
  display: flex;
  gap: 10px;
}
</style>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Headphones } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import UiButton from '@/components/ui/UiButton.vue'
import { useSiteStore } from '@/stores/site'

const siteStore = useSiteStore()
const qrCodeUrl = computed(() => siteStore.customerServiceQrUrl)
const imgError = ref(false)

watch(qrCodeUrl, () => {
  imgError.value = false
})

onMounted(() => {
  void siteStore.ensureCustomerServiceLoaded()
})
</script>

<template>
  <PopoverRoot v-if="qrCodeUrl">
    <PopoverTrigger as-child>
      <UiButton
        variant="ghost"
        size="sm"
        class="workspace-header-action"
        title="联系客服"
        aria-label="联系客服"
      >
        <template #leading><Headphones :size="15" :stroke-width="1.7" aria-hidden="true" /></template>
        <span class="workspace-header-action-label">客服</span>
      </UiButton>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        class="cs-popover"
        side="bottom"
        align="end"
        :side-offset="8"
        :collision-padding="12"
      >
        <img
          v-if="!imgError"
          class="cs-popover__qr"
          :src="qrCodeUrl"
          alt="客服二维码"
          @error="imgError = true"
        />
        <span v-else class="cs-popover__error">二维码加载失败</span>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style scoped>
:global(.cs-popover) {
  z-index: var(--z-popover);
  width: 280px;
  padding: 12px;
  border-radius: 12px;
  border: 1px solid var(--border-control);
  background: var(--color-surface);
  box-shadow: var(--shadow-lg);
}

.cs-popover__qr {
  display: block;
  width: 100%;
  height: auto;
  max-height: 60dvh;
  object-fit: contain;
  border-radius: 8px;
  background: var(--color-white);
}

.cs-popover__error {
  display: block;
  padding: 24px 8px;
  color: var(--color-muted);
  font-size: 13px;
  text-align: center;
}
</style>

import { ref } from 'vue'
import { defineStore } from 'pinia'

import {
  fetchPromoBanners,
  type PromoBannerItem,
  type WorkspaceEntryImages,
} from './api'

const DEFAULT_ENTRY_IMAGES: WorkspaceEntryImages = {
  studio: '/images/workspace/entry-studio.webp',
  canvas: '/images/workspace/entry-canvas.webp',
}

export const useBannersStore = defineStore('promo-banners', () => {
  const items = ref<PromoBannerItem[]>([])
  const entryImages = ref<WorkspaceEntryImages>({ ...DEFAULT_ENTRY_IMAGES })
  const loaded = ref(false)
  const loading = ref(false)
  let inflight: Promise<PromoBannerItem[]> | null = null

  async function ensureLoaded(force = false): Promise<PromoBannerItem[]> {
    if (loaded.value && !force) return items.value
    if (inflight && !force) return inflight

    loading.value = true
    const request = fetchPromoBanners()
      .then((res) => {
        items.value = res.items
        if (res.entryImages) {
          entryImages.value = {
            studio: res.entryImages.studio || DEFAULT_ENTRY_IMAGES.studio,
            canvas: res.entryImages.canvas || DEFAULT_ENTRY_IMAGES.canvas,
          }
        }
        loaded.value = true
        return res.items
      })
      .catch(() => items.value)
      .finally(() => {
        loading.value = false
        if (inflight === request) inflight = null
      })

    inflight = request
    return request
  }

  function refresh() {
    return ensureLoaded(true)
  }

  function clear() {
    items.value = []
    entryImages.value = { ...DEFAULT_ENTRY_IMAGES }
    loaded.value = false
    inflight = null
  }

  return {
    items,
    entryImages,
    loaded,
    loading,
    ensureLoaded,
    refresh,
    clear,
  }
})

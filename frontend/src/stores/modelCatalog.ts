import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { http, unwrap } from '@/lib/http'

export interface TextModelPriceOut {
  inputPricePerMillion: string
  cachedInputPricePerMillion: string
  outputPricePerMillion: string
}

export interface ImageModelPriceOut {
  tier: 'web' | '1k' | '2k' | '4k'
  creditPrice: string
}

export interface VideoModelPriceOut {
  ruleKey: string
  unit: 'second' | 'call'
  creditPrice: string
}

export interface ModelCatalogItemOut {
  id: string
  mediaType: 'text' | 'image' | 'video'
  category?: string
  displayName: string
  isDefault: boolean
  isDefaultLong?: boolean
  capabilities: Record<string, unknown>
  defaults: Record<string, unknown>
  textPrice?: TextModelPriceOut | null
  imagePrices: ImageModelPriceOut[]
  videoPrices: VideoModelPriceOut[]
}

export interface ModelCatalogOut {
  text: ModelCatalogItemOut[]
  image: ModelCatalogItemOut[]
  video: ModelCatalogItemOut[]
}

export const useModelCatalogStore = defineStore('model-catalog', () => {
  const catalog = ref<ModelCatalogOut | null>(null)
  const loading = ref(false)
  const error = ref('')
  let inflight: Promise<ModelCatalogOut | null> | null = null

  const textModels = computed<ModelCatalogItemOut[]>(() => catalog.value?.text ?? [])
  const imageModels = computed<ModelCatalogItemOut[]>(() => catalog.value?.image ?? [])
  const videoModels = computed<ModelCatalogItemOut[]>(() => catalog.value?.video ?? [])
  const loaded = computed(() => catalog.value !== null)

  async function fetchCatalog(force = false): Promise<ModelCatalogOut | null> {
    if (!force && catalog.value) return catalog.value
    if (inflight) return inflight

    loading.value = true
    error.value = ''
    const request = unwrap<ModelCatalogOut>(http.get('/models'))
      .then((data) => {
        catalog.value = data
        return data
      })
      .catch((err: unknown) => {
        error.value = err instanceof Error && err.message ? err.message : '加载模型目录失败'
        return null
      })
      .finally(() => {
        loading.value = false
        if (inflight === request) inflight = null
      })

    inflight = request
    return request
  }

  function ensureLoaded() {
    return fetchCatalog(false)
  }

  function refresh() {
    return fetchCatalog(true)
  }

  function clear() {
    catalog.value = null
    error.value = ''
    inflight = null
  }

  return {
    catalog,
    textModels,
    imageModels,
    videoModels,
    loading,
    error,
    loaded,
    ensureLoaded,
    refresh,
    clear,
  }
})

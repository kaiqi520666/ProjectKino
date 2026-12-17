import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { filterModelsByScope, type ModelCatalogItemOut, type ModelCatalogOut } from '@/domain/model-catalog'
import { http, unwrap } from '@/lib/http'
import { isJobWatchAbortedError } from '@/lib/jobs'

export const useModelCatalogStore = defineStore('model-catalog', () => {
  const catalog = ref<ModelCatalogOut | null>(null)
  const loading = ref(false)
  const error = ref('')
  let inflight: Promise<ModelCatalogOut | null> | null = null
  let inflightController: AbortController | null = null
  let epoch = 0

  const textModels = computed<ModelCatalogItemOut[]>(() => catalog.value?.text ?? [])
  const canvasTextModels = computed<ModelCatalogItemOut[]>(() => filterModelsByScope(textModels.value, 'canvas'))
  const studioTextModels = computed<ModelCatalogItemOut[]>(() => filterModelsByScope(textModels.value, 'studio'))
  const imageModels = computed<ModelCatalogItemOut[]>(() => catalog.value?.image ?? [])
  const videoModels = computed<ModelCatalogItemOut[]>(() => catalog.value?.video ?? [])
  const loaded = computed(() => catalog.value !== null)

  async function fetchCatalog(force = false): Promise<ModelCatalogOut | null> {
    if (!force && catalog.value) return catalog.value
    if (!force && inflight) return inflight

    if (force && inflightController) {
      inflightController.abort()
      inflightController = null
      inflight = null
    }

    const requestEpoch = ++epoch
    const controller = new AbortController()
    inflightController = controller
    loading.value = true
    error.value = ''

    const request = unwrap<ModelCatalogOut>(http.get('/models', { signal: controller.signal }))
      .then((data) => {
        if (requestEpoch !== epoch) return null
        catalog.value = data
        return data
      })
      .catch((err: unknown) => {
        if (requestEpoch !== epoch || controller.signal.aborted || isJobWatchAbortedError(err)) {
          return null
        }
        error.value = err instanceof Error && err.message ? err.message : '加载模型目录失败'
        return null
      })
      .finally(() => {
        if (requestEpoch === epoch) {
          loading.value = false
        }
        if (inflight === request) inflight = null
        if (inflightController === controller) inflightController = null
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
    epoch += 1
    inflightController?.abort()
    inflightController = null
    inflight = null
    catalog.value = null
    loading.value = false
    error.value = ''
  }

  return {
    catalog,
    textModels,
    canvasTextModels,
    studioTextModels,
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

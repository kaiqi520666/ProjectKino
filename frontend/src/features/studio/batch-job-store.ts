import { acceptHMRUpdate, defineStore } from 'pinia'
import { ref } from 'vue'
import type { BatchTrackerState } from './composables/useBatchJobTracker.ts'

export interface PersistedPendingVariantWave {
  assetIds: string[]
  modelId: string
  tier: 'web' | '1k' | '2k' | '4k'
  ratio?: string
}

export type PersistedAssetBatchPhase = 'single' | 'phase1-roots' | 'phase2-variants'
export type PersistedSceneViewMeta = { modelId: string; tier: '2k' | '4k' }

export const useBatchJobStore = defineStore('studioBatchJobs', () => {
  const trackersByScope = ref<Record<string, BatchTrackerState<unknown> | null>>({})
  const pendingVariantWaves = ref<Record<string, PersistedPendingVariantWave | null>>({})
  const batchPhases = ref<Record<string, PersistedAssetBatchPhase>>({})
  const sceneViewMetaByProject = ref<Record<string, Record<string, PersistedSceneViewMeta>>>({})

  const checkedTerminalsByScope = new Map<string, Set<string>>()
  const fetchFailuresByScope = new Map<string, Map<string, number>>()

  function getTracker<TMeta>(scopeKey: string): BatchTrackerState<TMeta> | null {
    return (trackersByScope.value[scopeKey] as BatchTrackerState<TMeta> | null) ?? null
  }

  function setTracker<TMeta>(scopeKey: string, state: BatchTrackerState<TMeta> | null) {
    trackersByScope.value = { ...trackersByScope.value, [scopeKey]: state }
  }

  function getCheckedTerminals(scopeKey: string): Set<string> {
    let set = checkedTerminalsByScope.get(scopeKey)
    if (!set) {
      set = new Set<string>()
      checkedTerminalsByScope.set(scopeKey, set)
    }
    return set
  }

  function getFetchFailures(scopeKey: string): Map<string, number> {
    let map = fetchFailuresByScope.get(scopeKey)
    if (!map) {
      map = new Map<string, number>()
      fetchFailuresByScope.set(scopeKey, map)
    }
    return map
  }

  function clearAll() {
    trackersByScope.value = {}
    pendingVariantWaves.value = {}
    batchPhases.value = {}
    sceneViewMetaByProject.value = {}
    checkedTerminalsByScope.clear()
    fetchFailuresByScope.clear()
  }

  return {
    trackersByScope,
    pendingVariantWaves,
    batchPhases,
    sceneViewMetaByProject,
    getTracker,
    setTracker,
    getCheckedTerminals,
    getFetchFailures,
    clearAll,
  }
})

if (import.meta.hot) {
  import.meta.hot.accept(acceptHMRUpdate(useBatchJobStore, import.meta.hot))
}

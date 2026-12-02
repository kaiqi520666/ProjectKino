import { computed, ref, type ComputedRef, type Ref } from 'vue'
import type { MediaHistoryItem } from '@/components/business/MediaHistoryDialog.vue'
import { apiErrorMessage } from '@/lib/api-error'
import { useUiStore } from '@/stores/ui'
import {
  createAssetApi,
  deleteAssetApi,
  deleteAssetImageHistoryApi,
  getProjectDetail,
  selectAssetImageHistoryApi,
  startExtractAssets,
  updateAssetApi,
} from '../api'
import type { PersistedAssetOut } from '../api-types'
import { useAssetExtractStore } from '../asset-extract-store'
import type { StudioAsset, StudioAssetDraft, StudioAssetKind } from '../studio-assets'
import type { StudioProject } from '../studio-project'
import { useStudioStore } from '../studio-store'

export interface UseStudioAssetCrudOptions {
  project: ComputedRef<StudioProject>
  category: Ref<StudioAssetKind>
  extractBusy: ComputedRef<boolean>
  submittingExtract: Ref<boolean>
  activeVariantByRoot: Ref<Record<string, string>>
  isAssetGenerating: (asset: StudioAsset) => boolean
  isSceneViewsGenerating: (asset: StudioAsset) => boolean
  closeEditor: () => void
  syncEditorAsset: (asset: StudioAsset) => void
}

export function useStudioAssetCrud(options: UseStudioAssetCrudOptions) {
  const studio = useStudioStore()
  const assetExtractJobs = useAssetExtractStore()
  const ui = useUiStore()

  const deleteOpen = ref(false)
  const refreshOpen = ref(false)
  const assetToDelete = ref<StudioAsset>()
  const historyAssetId = ref<string | null>(null)
  const historySelecting = ref(false)
  const historyDeletingId = ref<string | null>(null)

  const historyAsset = computed(() =>
    historyAssetId.value
      ? (options.project.value.assets ?? []).find((item) => item.backendId === historyAssetId.value) ?? null
      : null,
  )

  const historyOpen = computed({
    get: () => historyAsset.value !== null,
    set: (value: boolean) => {
      if (!value) historyAssetId.value = null
    },
  })

  const missingScriptAssetIds = computed(() => {
    const scriptResult = options.project.value.scriptResult
    if (!scriptResult) return []
    const existing = new Set((options.project.value.assets ?? []).map(({ id }) => id))
    const needed = new Set<string>()
    for (const episode of scriptResult.episodes) {
      for (const scene of episode.scenes) {
        if (scene.sceneId) needed.add(scene.sceneId)
        for (const id of scene.characters) needed.add(id)
        for (const id of scene.props) needed.add(id)
      }
    }
    return [...needed].filter((id) => !existing.has(id))
  })

  const hasExistingAssets = computed(() => !!options.project.value.assets?.length)
  const canIncrementalSync = computed(
    () => !!options.project.value.scriptResult && hasExistingAssets.value && missingScriptAssetIds.value.length > 0,
  )

  const deleteVariantChildCount = computed(() => {
    const target = assetToDelete.value
    if (!target?.backendId || target.parentAssetId) return 0
    return (options.project.value.assets ?? []).filter((a) => a.parentAssetId === target.backendId).length
  })

  function openAssetHistory(asset: StudioAsset) {
    if (!asset.backendId) return
    historyAssetId.value = asset.backendId
  }

  async function handleSelectAssetHistory(item: MediaHistoryItem) {
    const target = historyAsset.value
    if (!target?.backendId || historySelecting.value) return
    historySelecting.value = true
    try {
      const updated = await selectAssetImageHistoryApi(options.project.value.id, target.backendId, item.id)
      studio.applyPersistedAsset(options.project.value.id, updated)
      const synced = (options.project.value.assets ?? []).find((a) => a.backendId === updated.id)
      if (synced) options.syncEditorAsset(synced)
      historyAssetId.value = null
      ui.notify(`已将「${target.name}」切换为所选历史图片`, 'success')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      historySelecting.value = false
    }
  }

  async function handleDeleteAssetHistory(item: MediaHistoryItem) {
    const target = historyAsset.value
    if (!target?.backendId || historyDeletingId.value) return
    historyDeletingId.value = item.id
    try {
      const updated = await deleteAssetImageHistoryApi(options.project.value.id, target.backendId, item.id)
      studio.applyPersistedAsset(options.project.value.id, updated)
      const synced = (options.project.value.assets ?? []).find((a) => a.backendId === updated.id)
      if (synced) options.syncEditorAsset(synced)
      ui.notify('已移除该条历史记录', 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      historyDeletingId.value = null
    }
  }

  function handleRecognizeClick() {
    if (!options.project.value.scriptResult) {
      ui.notify('当前项目尚未生成结构化剧本，请先返回剧本页生成剧本', 'info')
      return
    }
    if (!hasExistingAssets.value) {
      void generateFromScript('full')
      return
    }
    if (canIncrementalSync.value) {
      void generateFromScript('incremental')
      return
    }
    refreshOpen.value = true
  }

  async function generateFromScript(mode: 'full' | 'incremental' = 'full') {
    if (!options.project.value.scriptResult) {
      ui.notify('当前项目尚未生成结构化剧本，请先返回剧本页生成剧本', 'info')
      return
    }
    if (options.extractBusy.value) return

    const incremental = mode === 'incremental'
    refreshOpen.value = false
    options.submittingExtract.value = true
    try {
      const accepted = await startExtractAssets(options.project.value.id, mode)
      assetExtractJobs.trackExtractJob(options.project.value.id, accepted.job, { mode })
      ui.notify(
        incremental
          ? '已开始增量识别新增资产，完成后自动补充到列表'
          : '已开始识别项目资产，角色、场景与道具完成一类将实时呈现',
        'info',
      )
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      options.submittingExtract.value = false
    }
  }

  async function createAsset(kind: StudioAssetKind, draft: StudioAssetDraft) {
    const project = options.project.value
    if (project.persisted) {
      try {
        const created = await createAssetApi(project.id, kind, draft)
        const detail = await getProjectDetail(project.id)
        studio.hydrateProjectDetail(detail)
        options.category.value = kind
        if (created.parentAssetId) {
          options.activeVariantByRoot.value = {
            ...options.activeVariantByRoot.value,
            [created.parentAssetId]: created.id,
          }
        }
        options.closeEditor()
        return
      } catch (error) {
        ui.notify(apiErrorMessage(error), 'error')
        return
      }
    }
    if (!studio.createAsset(project.id, kind, draft)) return
    options.category.value = kind
    options.closeEditor()
  }

  async function saveAsset(assetId: string, draft: StudioAssetDraft) {
    const project = options.project.value
    const target = project.assets?.find((item) => item.id === assetId)
    if (project.persisted && target?.backendId) {
      try {
        await updateAssetApi(project.id, target.backendId, draft, {
          previousImageUrl: target.imageUrl ?? null,
        })
        const detail = await getProjectDetail(project.id)
        studio.hydrateProjectDetail(detail)
        options.closeEditor()
        return
      } catch (error) {
        ui.notify(apiErrorMessage(error), 'error')
        return
      }
    }
    if (studio.saveAsset(project.id, assetId, draft)) options.closeEditor()
  }

  function confirmAssetDeletion(asset: StudioAsset) {
    if (options.extractBusy.value || options.isAssetGenerating(asset) || options.isSceneViewsGenerating(asset)) return
    assetToDelete.value = asset
    deleteOpen.value = true
  }

  async function deleteAsset() {
    const project = options.project.value
    const target = assetToDelete.value
    if (target) {
      if (project.persisted && target.backendId) {
        try {
          await deleteAssetApi(project.id, target.backendId)
          const detail = await getProjectDetail(project.id)
          studio.hydrateProjectDetail(detail)
        } catch (error) {
          ui.notify(apiErrorMessage(error), 'error')
        }
      } else {
        studio.removeAsset(project.id, target.id)
      }
    }
    deleteOpen.value = false
  }

  function handleSceneViewsUpdated(updated: PersistedAssetOut) {
    studio.applyPersistedAsset(options.project.value.id, updated)
    const synced = (options.project.value.assets ?? []).find((a) => a.backendId === updated.id)
    if (synced) options.syncEditorAsset(synced)
  }

  return {
    deleteOpen,
    refreshOpen,
    assetToDelete,
    historyAsset,
    historyOpen,
    historySelecting,
    historyDeletingId,
    missingScriptAssetIds,
    hasExistingAssets,
    canIncrementalSync,
    deleteVariantChildCount,
    openAssetHistory,
    handleSelectAssetHistory,
    handleDeleteAssetHistory,
    handleRecognizeClick,
    generateFromScript,
    createAsset,
    saveAsset,
    confirmAssetDeletion,
    deleteAsset,
    handleSceneViewsUpdated,
  }
}

import { computed, onMounted, ref, type ComputedRef } from 'vue'
import { formatBatchCollectSummary, isCollectableMediaUrl } from '@/features/assets/user-assets-helpers'
import { useUserAssetsStore } from '@/features/assets/user-assets-store'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import { assetDisplayName, type StudioAsset } from '../studio-assets'
import type { StudioProject } from '../studio-project'

interface UseAssetSelectionAndLibraryOptions {
  project: ComputedRef<StudioProject>
  extractBusy: ComputedRef<boolean>
  isAssetGenerating: (asset: StudioAsset) => boolean
}

export function useAssetSelectionAndLibrary(options: UseAssetSelectionAndLibraryOptions) {
  const userAssets = useUserAssetsStore()
  const ui = useUiStore()

  const selectMode = ref(false)
  const checkedAssetIds = ref<string[]>([])
  const togglingLibraryId = ref<string | null>(null)
  const batchCollecting = ref(false)

  onMounted(() => {
    if (options.project.value.persisted) {
      void userAssets.ensureLoaded().catch(() => {})
    }
  })

  const checkedSet = computed(() => new Set(checkedAssetIds.value))

  const checkedCollectableAssets = computed(() =>
    (options.project.value.assets ?? []).filter(
      (asset) =>
        !!asset.backendId
        && checkedSet.value.has(asset.backendId)
        && isCollectableMediaUrl(asset.imageUrl),
    ),
  )

  function clearSelection() {
    checkedAssetIds.value = []
  }

  function exitSelectMode() {
    selectMode.value = false
    checkedAssetIds.value = []
  }

  function toggleSelectMode() {
    if (options.extractBusy.value) return
    selectMode.value = !selectMode.value
    if (!selectMode.value) checkedAssetIds.value = []
  }

  function toggleCardCheck(asset: StudioAsset) {
    if (!asset.backendId || options.isAssetGenerating(asset)) return
    const id = asset.backendId
    if (checkedSet.value.has(id)) {
      checkedAssetIds.value = checkedAssetIds.value.filter((item) => item !== id)
    } else {
      checkedAssetIds.value = [...checkedAssetIds.value, id]
    }
  }

  function isAssetInLibrary(asset: StudioAsset): boolean {
    return isCollectableMediaUrl(asset.imageUrl) && userAssets.isSaved('image', asset.imageUrl, asset.imageKey)
  }

  async function toggleAssetLibrary(asset: StudioAsset) {
    if (!options.project.value.persisted || !isCollectableMediaUrl(asset.imageUrl)) return
    const lockId = asset.backendId || asset.id
    if (togglingLibraryId.value === lockId) return
    togglingLibraryId.value = lockId
    const title = assetDisplayName(asset)
    try {
      const result = await userAssets.toggleMediaAsset({
        kind: 'image',
        title,
        mediaUrl: asset.imageUrl,
        mediaKey: asset.imageKey ?? null,
        mediaName: `${title}.png`,
        sourceType: 'studio',
        sourceId: asset.backendId ?? null,
      })
      ui.notify(
        result.saved ? `已加入「${title}」到素材库` : `已从素材库移除「${title}」`,
        result.saved ? 'success' : 'info',
      )
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      if (togglingLibraryId.value === lockId) togglingLibraryId.value = null
    }
  }

  async function collectSelectedAssets() {
    if (!options.project.value.persisted || batchCollecting.value || !checkedCollectableAssets.value.length) return
    batchCollecting.value = true
    try {
      const result = await userAssets.collectBatchMediaAssets(
        checkedCollectableAssets.value.map((asset) => {
          const title = assetDisplayName(asset)
          return {
            kind: 'image' as const,
            title,
            mediaUrl: asset.imageUrl,
            mediaKey: asset.imageKey ?? null,
            mediaName: `${title}.png`,
            sourceType: 'studio' as const,
            sourceId: asset.backendId ?? null,
          }
        }),
      )
      const feedback = formatBatchCollectSummary(result)
      ui.notify(feedback.message, feedback.tone)
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      batchCollecting.value = false
    }
  }

  return {
    selectMode,
    checkedAssetIds,
    checkedSet,
    togglingLibraryId,
    batchCollecting,
    checkedCollectableAssets,
    clearSelection,
    exitSelectMode,
    toggleSelectMode,
    toggleCardCheck,
    isAssetInLibrary,
    toggleAssetLibrary,
    collectSelectedAssets,
  }
}

import { computed, onBeforeUnmount, ref, type Ref } from 'vue'
import { apiErrorMessage } from '@/lib/api-error'
import { useUiStore } from '@/stores/ui'
import type { AssetLibraryItem } from './asset-library-types'
import { useUserAssetsStore } from './user-assets-store'

interface UseAssetLibraryMediaOptions {
  audioPlayer: Ref<HTMLAudioElement | null>
  onDeleted?: (id: string) => void
}

export function useAssetLibraryMedia(options: UseAssetLibraryMediaOptions) {
  const ui = useUiStore()
  const userAssets = useUserAssetsStore()

  const playingAudioId = ref<string | null>(null)
  const previewItem = ref<AssetLibraryItem | null>(null)
  const previewOpen = computed({
    get: () => previewItem.value !== null,
    set: (val: boolean) => {
      if (!val) previewItem.value = null
    },
  })

  const deletingId = ref<string | null>(null)
  const pendingDeleteId = ref<string | null>(null)
  let deleteConfirmTimer: ReturnType<typeof setTimeout> | null = null

  function stopAudio() {
    if (options.audioPlayer.value) {
      options.audioPlayer.value.pause()
      options.audioPlayer.value.currentTime = 0
    }
    playingAudioId.value = null
  }

  function toggleAudio(item: AssetLibraryItem) {
    const el = options.audioPlayer.value
    if (!el || !item.mediaUrl) return
    if (playingAudioId.value === item.id) {
      stopAudio()
      return
    }
    el.src = item.mediaUrl
    playingAudioId.value = item.id
    void el.play().catch(() => {
      playingAudioId.value = null
    })
  }

  function openPreview(item: AssetLibraryItem) {
    if (!item.mediaUrl || (item.kind !== 'image' && item.kind !== 'video')) return
    stopAudio()
    previewItem.value = item
  }

  async function executeDelete(id: string) {
    deletingId.value = id
    try {
      if (playingAudioId.value === id) stopAudio()
      await userAssets.removeAsset(id)
      options.onDeleted?.(id)
      ui.notify('已删除素材', 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      deletingId.value = null
    }
  }

  function requestDelete(id: string) {
    if (deletingId.value) return
    if (pendingDeleteId.value === id) {
      if (deleteConfirmTimer) clearTimeout(deleteConfirmTimer)
      pendingDeleteId.value = null
      void executeDelete(id)
      return
    }
    pendingDeleteId.value = id
    if (deleteConfirmTimer) clearTimeout(deleteConfirmTimer)
    deleteConfirmTimer = setTimeout(() => {
      if (pendingDeleteId.value === id) pendingDeleteId.value = null
    }, 3000)
  }

  function reset() {
    stopAudio()
    previewItem.value = null
    pendingDeleteId.value = null
  }

  onBeforeUnmount(() => {
    stopAudio()
    if (deleteConfirmTimer) clearTimeout(deleteConfirmTimer)
  })

  return {
    playingAudioId,
    previewItem,
    previewOpen,
    deletingId,
    pendingDeleteId,
    stopAudio,
    toggleAudio,
    openPreview,
    requestDelete,
    reset,
  }
}

import { computed, onMounted, ref, type ComputedRef, type Ref } from 'vue'
import { useUiStore } from '@/stores/ui'
import {
  isHttpMediaUrl,
  type AssetLibraryItem,
  type AssetLibrarySource,
  type AssetMediaKind,
  type UploadableMediaKind,
} from './asset-library-types'
import { ASSET_KIND_LABELS, type AssetLibraryProps } from './useAssetLibraryFilter'
import { useUserAssetsStore } from './user-assets-store'

interface UseAssetLibrarySelectionOptions {
  props: AssetLibraryProps
  fileInput: Ref<HTMLInputElement | null>
  source: Ref<AssetLibrarySource>
  personalKindFilter: Ref<AssetMediaKind | 'all'>
  allowedKindSet: ComputedRef<Set<AssetMediaKind>>
  uploadableKinds: ComputedRef<UploadableMediaKind[]>
  allPersonalItems: ComputedRef<AssetLibraryItem[]>
  allLookupItems: ComputedRef<AssetLibraryItem[]>
  stopAudio: () => void
  toggleAudio: (item: AssetLibraryItem) => void
  openPreview: (item: AssetLibraryItem) => void
  onSelect: (item: AssetLibraryItem) => void
  onConfirm: (items: AssetLibraryItem[]) => void
}

export function useAssetLibrarySelection(options: UseAssetLibrarySelectionOptions) {
  const { props } = options
  const ui = useUiStore()
  const userAssets = useUserAssetsStore()

  const selectedItems = ref<AssetLibraryItem[]>([])
  const dragOver = ref(false)

  const disabledKeySet = computed(() => new Set(props.disabledKeys))
  const selectedIndexMap = computed(() => {
    const map = new Map<string, number>()
    selectedItems.value.forEach((item, idx) => {
      map.set(item.key, idx + 1)
      map.set(item.id, idx + 1)
    })
    return map
  })

  function isItemDisabled(item: AssetLibraryItem): boolean {
    if (disabledKeySet.value.has(item.id) || disabledKeySet.value.has(item.key)) return true
    if (item.mediaUrl && disabledKeySet.value.has(item.mediaUrl)) return true
    if (props.mode !== 'manage' && item.kind !== 'text') {
      if (props.requireHttpUrl && !isHttpMediaUrl(item.mediaUrl)) return true
      if (!item.mediaUrl) return true
    }
    return false
  }

  function disabledTag(item: AssetLibraryItem): string {
    if (
      disabledKeySet.value.has(item.id)
      || disabledKeySet.value.has(item.key)
      || (item.mediaUrl && disabledKeySet.value.has(item.mediaUrl))
    ) {
      return '已添加'
    }
    if (item.source === 'project' && !item.mediaUrl) return '未生图'
    return ''
  }

  function selectedOrder(item: AssetLibraryItem): number | undefined {
    return selectedIndexMap.value.get(item.key) ?? selectedIndexMap.value.get(item.id)
  }

  function countSelectedByKind(kind: AssetMediaKind): number {
    return selectedItems.value.filter((item) => item.kind === kind).length
  }

  const selectedSummaryText = computed(() => {
    if (!props.maxByKind) {
      if (props.maxSelect) return `已选 ${selectedItems.value.length} / ${props.maxSelect}`
      return `已选 ${selectedItems.value.length}`
    }
    const parts: string[] = []
    const order: Array<[AssetMediaKind, string]> = [
      ['image', '图'],
      ['video', '视'],
      ['audio', '音'],
    ]
    for (const [kind, short] of order) {
      const cap = props.maxByKind[kind]
      if (cap === undefined || !options.allowedKindSet.value.has(kind)) continue
      parts.push(`${short} ${countSelectedByKind(kind)}/${cap}`)
    }
    return parts.length ? parts.join(' · ') : `已选 ${selectedItems.value.length}`
  })

  function syncInitialSelection() {
    if (props.mode !== 'multiple') {
      selectedItems.value = []
      return
    }
    const initialSet = new Set(props.initialSelectedKeys)
    if (!initialSet.size) {
      selectedItems.value = []
      return
    }
    const matched: AssetLibraryItem[] = []
    const seen = new Set<string>()
    for (const item of options.allLookupItems.value) {
      if (seen.has(item.key)) continue
      if (initialSet.has(item.key) || initialSet.has(item.id) || (item.mediaUrl && initialSet.has(item.mediaUrl))) {
        seen.add(item.key)
        matched.push(item)
      }
    }
    selectedItems.value = matched
  }

  function removeSelectedById(id: string) {
    selectedItems.value = selectedItems.value.filter((item) => item.id !== id)
  }

  onMounted(() => {
    void userAssets.ensureLoaded().then(() => {
      if (props.mode === 'multiple' && props.initialSelectedKeys.length && !selectedItems.value.length) {
        syncInitialSelection()
      }
    }).catch(() => {})
    syncInitialSelection()
  })

  function handleCardClick(item: AssetLibraryItem) {
    if (props.mode === 'manage') {
      if (item.kind === 'audio') {
        options.toggleAudio(item)
      } else if (item.kind === 'image' || item.kind === 'video') {
        options.openPreview(item)
      }
      return
    }

    if (isItemDisabled(item)) return

    if (props.mode === 'single') {
      options.stopAudio()
      options.onSelect(item)
      return
    }

    const existingIdx = selectedItems.value.findIndex(
      (s) => s.key === item.key || s.id === item.id,
    )
    if (existingIdx >= 0) {
      selectedItems.value = selectedItems.value.filter((_, idx) => idx !== existingIdx)
      return
    }

    const kindCap = props.maxByKind?.[item.kind]
    if (kindCap !== undefined && countSelectedByKind(item.kind) >= kindCap) {
      const label = ASSET_KIND_LABELS[item.kind]
      ui.notify(kindCap <= 0 ? `当前模型不支持参考${label}` : `最多选择 ${kindCap} 个${label}`, 'info')
      return
    }
    if (props.maxSelect !== undefined && selectedItems.value.length >= props.maxSelect) {
      ui.notify(`最多选择 ${props.maxSelect} 项`, 'info')
      return
    }
    selectedItems.value = [...selectedItems.value, item]
  }

  function triggerFilePick() {
    if (userAssets.uploadingCount > 0) return
    options.fileInput.value?.click()
  }

  async function handleFiles(fileList: FileList | File[]) {
    const files = Array.from(fileList)
    if (!files.length || !options.uploadableKinds.value.length) return

    const { uploaded, failed } = await userAssets.uploadFiles(files, options.uploadableKinds.value)
    if (failed.length) {
      const first = failed[0]!
      ui.notify(
        failed.length === 1 ? `${first.name}：${first.reason}` : `${failed.length} 个文件上传失败（${first.reason}）`,
        'error',
      )
    }
    if (!uploaded.length) return

    if (options.source.value !== 'personal') {
      options.source.value = 'personal'
    }
    if (
      options.personalKindFilter.value !== 'all'
      && uploaded.every((u) => u.kind !== options.personalKindFilter.value)
    ) {
      options.personalKindFilter.value = 'all'
    }

    if (props.mode === 'multiple') {
      for (const created of uploaded) {
        const mapped = options.allPersonalItems.value.find((item) => item.id === created.id)
        if (!mapped || selectedOrder(mapped)) continue
        const kindCap = props.maxByKind?.[mapped.kind]
        if (kindCap !== undefined && countSelectedByKind(mapped.kind) >= kindCap) continue
        if (props.maxSelect !== undefined && selectedItems.value.length >= props.maxSelect) continue
        selectedItems.value = [...selectedItems.value, mapped]
      }
    }

    ui.notify(uploaded.length === 1 ? '已上传至素材库' : `已上传 ${uploaded.length} 个素材`, 'success')
  }

  function onFileInputChange(event: Event) {
    const input = event.currentTarget as HTMLInputElement
    const files = input.files
    if (files?.length) void handleFiles(files)
    input.value = ''
  }

  function onDropFiles(event: DragEvent) {
    dragOver.value = false
    if (event.dataTransfer?.files?.length) {
      void handleFiles(event.dataTransfer.files)
    }
  }

  function confirmSelection() {
    options.stopAudio()
    options.onConfirm([...selectedItems.value])
  }

  return {
    dragOver,
    selectedSummaryText,
    isItemDisabled,
    disabledTag,
    selectedOrder,
    syncInitialSelection,
    removeSelectedById,
    handleCardClick,
    triggerFilePick,
    onFileInputChange,
    onDropFiles,
    confirmSelection,
  }
}

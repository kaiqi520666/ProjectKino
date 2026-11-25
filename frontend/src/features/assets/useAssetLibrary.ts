import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import {
  FileText,
  Film,
  Image as ImageIcon,
  LayoutGrid,
  Music,
  Package,
  UserRound,
} from 'lucide-vue-next'
import type { UiSegmentedOption } from '@/components/ui/UiSegmented.vue'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/features/studio/api'
import {
  assetDisplayName,
  assetStateLabel,
  type StudioAsset,
  type StudioAssetKind,
} from '@/features/studio/studio-assets'
import {
  buildAcceptAttribute,
  isHttpMediaUrl,
  type AssetLibraryItem,
  type AssetLibraryMode,
  type AssetLibrarySource,
  type AssetMediaKind,
  type UploadableMediaKind,
} from './asset-library-types'
import { useUserAssetsStore } from './user-assets-store'

export interface AssetLibraryProps {
  mode: AssetLibraryMode
  allowedKinds: readonly AssetMediaKind[]
  projectAssets?: readonly StudioAsset[]
  defaultSource: AssetLibrarySource
  initialSelectedKeys: readonly string[]
  disabledKeys: readonly string[]
  maxByKind?: Partial<Record<AssetMediaKind, number>>
  maxSelect?: number
  requireHttpUrl: boolean
  deletable: boolean
  fullPage: boolean
}

export const ASSET_KIND_LABELS: Record<AssetMediaKind, string> = {
  image: '图片',
  video: '视频',
  audio: '音频',
  text: '文本',
}

export const ASSET_KIND_ICONS: Record<AssetMediaKind, typeof ImageIcon> = {
  image: ImageIcon,
  video: Film,
  audio: Music,
  text: FileText,
}

export const PROJECT_KIND_LABELS: Record<StudioAssetKind, string> = {
  character: '角色',
  scene: '场景',
  prop: '物品',
}

export const PROJECT_KIND_ICONS: Record<StudioAssetKind, typeof UserRound> = {
  character: UserRound,
  scene: ImageIcon,
  prop: Package,
}

interface UseAssetLibraryOptions {
  props: AssetLibraryProps
  fileInput: Ref<HTMLInputElement | null>
  audioPlayer: Ref<HTMLAudioElement | null>
  onSelect: (item: AssetLibraryItem) => void
  onConfirm: (items: AssetLibraryItem[]) => void
}

export function useAssetLibrary(options: UseAssetLibraryOptions) {
  const { props, fileInput, audioPlayer } = options
  const ui = useUiStore()
  const userAssets = useUserAssetsStore()

  const hasProjectSource = computed(() => props.projectAssets !== undefined)
  const source = ref<AssetLibrarySource>(
    props.projectAssets !== undefined ? props.defaultSource : 'personal',
  )
  const personalKindFilter = ref<AssetMediaKind | 'all'>('all')
  const projectKindFilter = ref<StudioAssetKind | 'all'>('all')
  const keyword = ref('')
  const dragOver = ref(false)
  const deletingId = ref<string | null>(null)
  const pendingDeleteId = ref<string | null>(null)
  let deleteConfirmTimer: ReturnType<typeof setTimeout> | null = null

  const playingAudioId = ref<string | null>(null)
  const previewItem = ref<AssetLibraryItem | null>(null)
  const previewOpen = computed({
    get: () => previewItem.value !== null,
    set: (val: boolean) => {
      if (!val) previewItem.value = null
    },
  })

  const selectedItems = ref<AssetLibraryItem[]>([])

  const allowedKindSet = computed(() => new Set<AssetMediaKind>(props.allowedKinds))
  const uploadableKinds = computed<UploadableMediaKind[]>(() =>
    props.allowedKinds.filter(
      (k): k is UploadableMediaKind => k === 'image' || k === 'video' || k === 'audio',
    ),
  )
  const acceptAttr = computed(() => buildAcceptAttribute(uploadableKinds.value))

  const uploadTypeCaption = computed(() => {
    const labels: string[] = []
    if (uploadableKinds.value.includes('image')) labels.push('图片')
    if (uploadableKinds.value.includes('video')) labels.push('视频')
    if (uploadableKinds.value.includes('audio')) labels.push('音频')
    return labels.join(' · ')
  })

  const sourceOptions: readonly UiSegmentedOption[] = [
    { value: 'project', label: '本项目' },
    { value: 'personal', label: '我的素材' },
  ]

  const sourceModel = computed({
    get: () => source.value,
    set: (val: string) => {
      source.value = val as AssetLibrarySource
    },
  })

  const projectKindOptions: readonly UiSegmentedOption[] = [
    { value: 'all', label: '全部', icon: LayoutGrid },
    { value: 'character', label: '角色', icon: UserRound },
    { value: 'scene', label: '场景', icon: ImageIcon },
    { value: 'prop', label: '物品', icon: Package },
  ]

  const projectKindModel = computed({
    get: () => projectKindFilter.value,
    set: (val: string) => {
      projectKindFilter.value = val as StudioAssetKind | 'all'
    },
  })

  const personalKindOptions = computed<UiSegmentedOption[]>(() => [
    { value: 'all', label: '全部', icon: LayoutGrid },
    ...props.allowedKinds.map((k) => ({ value: k, label: ASSET_KIND_LABELS[k], icon: ASSET_KIND_ICONS[k] })),
  ])

  const personalKindModel = computed({
    get: () => personalKindFilter.value,
    set: (val: string) => {
      personalKindFilter.value = val as AssetMediaKind | 'all'
    },
  })

  const allPersonalItems = computed<AssetLibraryItem[]>(() =>
    userAssets.items
      .filter((item) => allowedKindSet.value.has(item.kind))
      .map((item) => ({
        id: item.id,
        key: item.mediaUrl || item.id,
        source: 'personal' as const,
        kind: item.kind,
        title: item.title,
        mediaUrl: item.mediaUrl ?? undefined,
        mediaKey: item.mediaKey ?? undefined,
        mediaName: item.mediaName ?? undefined,
        text: item.textContent ?? undefined,
        userAsset: item,
        createdAt: item.createdAt,
      })),
  )

  const allProjectItems = computed<AssetLibraryItem[]>(() => {
    if (!props.projectAssets || !allowedKindSet.value.has('image')) return []
    return props.projectAssets.map((asset) => {
      const id = asset.backendId || asset.id
      const state = assetStateLabel(asset)
      return {
        id,
        key: asset.imageUrl || id,
        source: 'project' as const,
        kind: 'image' as const,
        title: assetDisplayName(asset),
        mediaUrl: asset.imageUrl,
        mediaKey: asset.imageKey,
        tag: asset.parentAssetId ? state : PROJECT_KIND_LABELS[asset.kind],
        projectAsset: asset,
      }
    })
  })

  const allLookupItems = computed(() => [...allProjectItems.value, ...allPersonalItems.value])

  const visibleItems = computed<AssetLibraryItem[]>(() => {
    const q = keyword.value.trim().toLowerCase()
    const base =
      source.value === 'project'
        ? allProjectItems.value.filter(
            (item) =>
              projectKindFilter.value === 'all' || item.projectAsset?.kind === projectKindFilter.value,
          )
        : allPersonalItems.value.filter(
            (item) => personalKindFilter.value === 'all' || item.kind === personalKindFilter.value,
          )

    if (!q) return base
    return base.filter(
      (item) =>
        item.title.toLowerCase().includes(q)
        || (item.tag && item.tag.toLowerCase().includes(q))
        || (item.text && item.text.toLowerCase().includes(q)),
    )
  })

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
      if (cap === undefined || !allowedKindSet.value.has(kind)) continue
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
    for (const item of allLookupItems.value) {
      if (seen.has(item.key)) continue
      if (initialSet.has(item.key) || initialSet.has(item.id) || (item.mediaUrl && initialSet.has(item.mediaUrl))) {
        seen.add(item.key)
        matched.push(item)
      }
    }
    selectedItems.value = matched
  }

  function stopAudio() {
    if (audioPlayer.value) {
      audioPlayer.value.pause()
      audioPlayer.value.currentTime = 0
    }
    playingAudioId.value = null
  }

  function resetState() {
    stopAudio()
    source.value = props.projectAssets !== undefined ? props.defaultSource : 'personal'
    personalKindFilter.value = 'all'
    projectKindFilter.value = 'all'
    keyword.value = ''
    pendingDeleteId.value = null
    syncInitialSelection()
    void userAssets.ensureLoaded().catch(() => {})
  }

  onMounted(() => {
    void userAssets.ensureLoaded().then(() => {
      if (props.mode === 'multiple' && props.initialSelectedKeys.length && !selectedItems.value.length) {
        syncInitialSelection()
      }
    }).catch(() => {})
    syncInitialSelection()
  })

  watch(
    () => [props.defaultSource, props.projectAssets?.length, props.allowedKinds.join(',')] as const,
    () => {
      if (!hasProjectSource.value) source.value = 'personal'
      if (personalKindFilter.value !== 'all' && !allowedKindSet.value.has(personalKindFilter.value)) {
        personalKindFilter.value = 'all'
      }
    },
  )

  function toggleAudio(item: AssetLibraryItem) {
    const el = audioPlayer.value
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

  function handleCardClick(item: AssetLibraryItem) {
    if (props.mode === 'manage') {
      if (item.kind === 'audio') {
        toggleAudio(item)
      } else if (item.kind === 'image' || item.kind === 'video') {
        openPreview(item)
      }
      return
    }

    if (isItemDisabled(item)) return

    if (props.mode === 'single') {
      stopAudio()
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

  async function executeDelete(id: string) {
    deletingId.value = id
    try {
      if (playingAudioId.value === id) stopAudio()
      await userAssets.removeAsset(id)
      selectedItems.value = selectedItems.value.filter((item) => item.id !== id)
      ui.notify('已删除素材', 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      deletingId.value = null
    }
  }

  function triggerFilePick() {
    if (userAssets.uploadingCount > 0) return
    fileInput.value?.click()
  }

  async function handleFiles(fileList: FileList | File[]) {
    const files = Array.from(fileList)
    if (!files.length || !uploadableKinds.value.length) return

    const { uploaded, failed } = await userAssets.uploadFiles(files, uploadableKinds.value)
    if (failed.length) {
      const first = failed[0]!
      ui.notify(
        failed.length === 1 ? `${first.name}：${first.reason}` : `${failed.length} 个文件上传失败（${first.reason}）`,
        'error',
      )
    }
    if (!uploaded.length) return

    if (source.value !== 'personal') {
      source.value = 'personal'
    }
    if (personalKindFilter.value !== 'all' && uploaded.every((u) => u.kind !== personalKindFilter.value)) {
      personalKindFilter.value = 'all'
    }

    if (props.mode === 'multiple') {
      for (const created of uploaded) {
        const mapped = allPersonalItems.value.find((item) => item.id === created.id)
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
    stopAudio()
    options.onConfirm([...selectedItems.value])
  }

  onBeforeUnmount(() => {
    stopAudio()
    if (deleteConfirmTimer) clearTimeout(deleteConfirmTimer)
  })

  return {
    userAssets,
    hasProjectSource,
    source,
    sourceOptions,
    sourceModel,
    projectKindOptions,
    projectKindModel,
    personalKindOptions,
    personalKindModel,
    keyword,
    dragOver,
    deletingId,
    pendingDeleteId,
    playingAudioId,
    previewItem,
    previewOpen,
    uploadableKinds,
    acceptAttr,
    uploadTypeCaption,
    visibleItems,
    selectedSummaryText,
    isItemDisabled,
    disabledTag,
    selectedOrder,
    stopAudio,
    resetState,
    toggleAudio,
    openPreview,
    handleCardClick,
    requestDelete,
    triggerFilePick,
    onFileInputChange,
    onDropFiles,
    confirmSelection,
  }
}

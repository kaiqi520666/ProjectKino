import { computed, ref, watch } from 'vue'
import { LayoutGrid } from 'lucide-vue-next'
import type { UiSegmentedOption } from '@/components/ui/UiSegmented.vue'
import {
  assetDisplayName,
  assetStateLabel,
  type StudioAssetKind,
} from '@/features/studio/studio-assets'
import { ASSET_KIND_ICONS, PROJECT_KIND_ICONS } from './asset-library-icons'
import {
  ASSET_KIND_LABELS,
  buildAcceptAttribute,
  PROJECT_KIND_LABELS,
  type AssetLibraryItem,
  type AssetLibraryProps,
  type AssetLibrarySource,
  type AssetMediaKind,
  type UploadableMediaKind,
} from './asset-library-types'
import { useUserAssetsStore } from './user-assets-store'

export function useAssetLibraryFilter(props: AssetLibraryProps) {
  const userAssets = useUserAssetsStore()

  const hasProjectSource = computed(() => props.projectAssets !== undefined)
  const source = ref<AssetLibrarySource>(
    props.projectAssets !== undefined ? props.defaultSource : 'personal',
  )
  const personalKindFilter = ref<AssetMediaKind | 'all'>('all')
  const projectKindFilter = ref<StudioAssetKind | 'all'>('all')
  const keyword = ref('')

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
    { value: 'character', label: PROJECT_KIND_LABELS.character, icon: PROJECT_KIND_ICONS.character },
    { value: 'scene', label: PROJECT_KIND_LABELS.scene, icon: PROJECT_KIND_ICONS.scene },
    { value: 'prop', label: PROJECT_KIND_LABELS.prop, icon: PROJECT_KIND_ICONS.prop },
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

  watch(
    () => [props.defaultSource, props.projectAssets?.length, props.allowedKinds.join(',')] as const,
    () => {
      if (!hasProjectSource.value) source.value = 'personal'
      if (personalKindFilter.value !== 'all' && !allowedKindSet.value.has(personalKindFilter.value)) {
        personalKindFilter.value = 'all'
      }
    },
  )

  function reset() {
    source.value = props.projectAssets !== undefined ? props.defaultSource : 'personal'
    personalKindFilter.value = 'all'
    projectKindFilter.value = 'all'
    keyword.value = ''
  }

  return {
    userAssets,
    hasProjectSource,
    source,
    personalKindFilter,
    keyword,
    allowedKindSet,
    uploadableKinds,
    acceptAttr,
    uploadTypeCaption,
    sourceOptions,
    sourceModel,
    projectKindOptions,
    projectKindModel,
    personalKindOptions,
    personalKindModel,
    allPersonalItems,
    allLookupItems,
    visibleItems,
    reset,
  }
}

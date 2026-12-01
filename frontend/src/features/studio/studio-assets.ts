import type { JobOut, MediaHistoryItemOut, SceneViewKey, SceneViewsDataOut } from './api-types.ts'

export const SCENE_VIEW_KEYS: readonly SceneViewKey[] = ['reverse', 'left', 'high'] as const

export const SCENE_VIEW_LABELS: Record<'front' | SceneViewKey, string> = {
  front: '主视角',
  reverse: '反打视角',
  left: '侧面视角',
  high: '俯拍全景',
}

export const assetKindOptions = [
  { value: 'character', label: '角色' },
  { value: 'scene', label: '场景' },
  { value: 'prop', label: '物品' },
] as const

export type StudioAssetKind = (typeof assetKindOptions)[number]['value']

export interface StudioAsset {
  id: string
  backendId?: string
  parentAssetId?: string
  variantLabel?: string
  kind: StudioAssetKind
  name: string
  description: string
  prompt: string
  imageUrl?: string
  imageKey?: string
  voice?: string
  imageModelId?: string
  imageTier?: string
  imageStatus?: string
  imageHistory?: MediaHistoryItemOut[]
  sceneViews?: SceneViewsDataOut | null
  sceneViewsStale?: boolean
  sceneViewRecommended?: boolean
  lastJobId?: string
  lastJobStatus?: JobOut['status']
  lastJobError?: string
}

export function resolveAssetSceneViewUrl(
  asset: Pick<StudioAsset, 'imageUrl' | 'sceneViews'> | undefined,
  viewKey?: string,
): string | undefined {
  if (!asset) return undefined
  if (!viewKey || viewKey === 'front') return asset.imageUrl
  const tile = asset.sceneViews?.views?.[viewKey as SceneViewKey]
  return tile?.url || undefined
}

export function countAssetSceneViews(
  asset: Pick<StudioAsset, 'kind' | 'imageUrl' | 'sceneViews'> | undefined,
): number {
  if (!asset || asset.kind !== 'scene') return 0
  const views = asset.sceneViews?.views
  let extra = 0
  if (views) {
    for (const key of SCENE_VIEW_KEYS) {
      const url = views[key]?.url?.trim()
      if (url && /^https?:\/\//i.test(url)) extra += 1
    }
  }
  if (extra === 0) return 0
  return asset.imageUrl ? extra + 1 : extra
}

export type StudioAssetDraft = Pick<
  StudioAsset,
  'name' | 'description' | 'prompt' | 'imageUrl' | 'imageKey' | 'voice' | 'parentAssetId' | 'variantLabel'
>

export interface StudioAssetGroup {
  root: StudioAsset
  items: StudioAsset[]
}

export const variantLabelSuggestions: Record<StudioAssetKind, readonly string[]> = {
  character: ['晚宴礼服', '便装', '受伤战损', '雨中湿身', '回忆/年轻'],
  scene: [],
  prop: ['碎裂', '拆封', '沾血', '启动/发光', '陈旧破损'],
}

export function assetStateLabel(asset: Pick<StudioAsset, 'variantLabel'>): string {
  return asset.variantLabel?.trim() || '默认'
}

export function assetDisplayName(asset: Pick<StudioAsset, 'name' | 'variantLabel'>): string {
  const label = asset.variantLabel?.trim()
  return label ? `${asset.name} · ${label}` : asset.name
}

export function groupStudioAssets(assets: readonly StudioAsset[]): StudioAssetGroup[] {
  const roots = new Map<string, StudioAssetGroup>()
  const ordered: StudioAssetGroup[] = []
  const variants: StudioAsset[] = []

  for (const asset of assets) {
    if (asset.parentAssetId) {
      variants.push(asset)
      continue
    }
    const group: StudioAssetGroup = { root: asset, items: [asset] }
    if (asset.backendId) roots.set(asset.backendId, group)
    ordered.push(group)
  }

  for (const variant of variants) {
    const parentGroup = variant.parentAssetId ? roots.get(variant.parentAssetId) : undefined
    if (parentGroup) {
      parentGroup.items.push(variant)
    } else {
      ordered.push({ root: variant, items: [variant] })
    }
  }

  return ordered
}

export function findParentAsset(
  assets: readonly StudioAsset[],
  asset: StudioAsset,
): StudioAsset | undefined {
  if (!asset.parentAssetId) return undefined
  return assets.find((item) => item.backendId === asset.parentAssetId)
}

export interface AssetImageWavePlan {
  wave1Ids: string[]
  wave2VariantIds: string[]
  orphanVariantIds: string[]
  missingParentIds: string[]
}

function hasHttpImage(asset?: StudioAsset): boolean {
  return !!asset?.imageUrl && /^https?:\/\//i.test(asset.imageUrl.trim())
}

/**
 * Partition selected asset backend IDs into two waves:
 * - Wave 1: root assets + variants whose parent already has an http(s) image and isn't being redrawn.
 * - Wave 2: variants whose parent IS in this batch (wait for Wave 1 so they inherit the fresh parent image).
 * When `rootsOnly` is true, all variants are excluded so the user can review generated root images first.
 */
export function planAssetImageWaves(
  allAssets: readonly StudioAsset[],
  selectedIds: readonly string[],
  options?: { rootsOnly?: boolean },
): AssetImageWavePlan {
  const rootsOnly = Boolean(options?.rootsOnly)
  const byBackendId = new Map<string, StudioAsset>()
  for (const asset of allAssets) {
    if (asset.backendId) byBackendId.set(asset.backendId, asset)
  }

  const dedupedIds: string[] = []
  const selectedSet = new Set<string>()
  for (const id of selectedIds) {
    if (!id || selectedSet.has(id) || !byBackendId.has(id)) continue
    selectedSet.add(id)
    dedupedIds.push(id)
  }

  const wave1Ids: string[] = []
  const wave2VariantIds: string[] = []
  const orphanVariantIds: string[] = []
  const missingParentIdSet = new Set<string>()

  for (const id of dedupedIds) {
    const asset = byBackendId.get(id)!
    if (!asset.parentAssetId) {
      wave1Ids.push(id)
      continue
    }
    if (rootsOnly) continue

    const parentId = asset.parentAssetId
    if (selectedSet.has(parentId)) {
      wave2VariantIds.push(id)
      continue
    }
    const parent = byBackendId.get(parentId)
    if (hasHttpImage(parent)) {
      wave1Ids.push(id)
    } else {
      orphanVariantIds.push(id)
      wave1Ids.push(id)
      if (parent?.backendId && parent.prompt.trim()) {
        missingParentIdSet.add(parent.backendId)
      }
    }
  }

  return {
    wave1Ids,
    wave2VariantIds,
    orphanVariantIds,
    missingParentIds: [...missingParentIdSet],
  }
}

export function findAssetSiblings(
  assets: readonly StudioAsset[],
  target: StudioAsset,
): StudioAsset[] {
  const rootId = target.parentAssetId ?? target.backendId
  if (!rootId) return [target]
  const root = assets.find((item) => item.backendId === rootId)
  const variants = assets.filter((item) => item.parentAssetId === rootId)
  if (!root) return variants.length ? variants : [target]
  return [root, ...variants]
}

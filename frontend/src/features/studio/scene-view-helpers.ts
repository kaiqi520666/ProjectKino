import type { PersistedClipReference, SceneViewKey } from './api-types.ts'
import {
  resolveAssetSceneViewUrl,
  SCENE_VIEW_LABELS,
  type StudioAsset,
} from './studio-assets.ts'

export interface GridReferenceCandidate {
  id: string
  kind: string
  viewKey?: string
  displayName: string
  mediaKind: 'image' | 'video' | 'audio'
  imageUrl?: string
}

export interface GridImageReferenceItem {
  id: string
  slotIndex: number
  tokenKey: string
  label: string
  displayName: string
  kind: string
  viewKey?: string
  imageUrl: string
}

export function resolveReferenceViewLabel(viewKey?: string, explicitLabel?: string): string | undefined {
  const cleanLabel = explicitLabel?.trim()
  if (cleanLabel) return cleanLabel
  if (!viewKey) return undefined
  if (viewKey === 'front') return SCENE_VIEW_LABELS.front
  return SCENE_VIEW_LABELS[viewKey as SceneViewKey] ?? viewKey
}

export function resolveReferenceMediaUrl(
  reference: Pick<PersistedClipReference, 'viewKey' | 'mediaUrl'>,
  live?: Pick<StudioAsset, 'imageUrl' | 'sceneViews'>,
  boardImageUrl?: string,
): string | undefined {
  if (reference.viewKey && reference.viewKey !== 'front') {
    return resolveAssetSceneViewUrl(live, reference.viewKey) ?? reference.mediaUrl
  }
  return live?.imageUrl ?? boardImageUrl ?? reference.mediaUrl
}

export function selectGridImageReferences(
  references: readonly GridReferenceCandidate[],
  maxRefs: number,
): { items: GridImageReferenceItem[]; totalCount: number } {
  const candidates: Array<{
    id: string
    displayName: string
    kind: string
    viewKey?: string
    imageUrl: string
  }> = []
  const seenUrls = new Set<string>()
  let firstSceneAssetId: string | undefined

  for (const refItem of references) {
    if (refItem.kind === 'storyboard_grid' || refItem.id.startsWith('grid:')) continue
    if (refItem.mediaKind !== 'image') continue
    const url = (refItem.imageUrl ?? '').trim()
    if (!/^https?:\/\//i.test(url) || seenUrls.has(url)) continue
    seenUrls.add(url)
    if (refItem.kind === 'scene' && !firstSceneAssetId) {
      firstSceneAssetId = refItem.id
    }
    candidates.push({
      id: refItem.id,
      displayName: refItem.displayName,
      kind: refItem.kind,
      viewKey: refItem.viewKey,
      imageUrl: url,
    })
  }

  let chosen = candidates
  if (maxRefs > 0 && candidates.length > maxRefs) {
    const priorityOf = (entry: (typeof candidates)[number]): number => {
      if (entry.kind === 'character') return 0
      if (entry.kind === 'scene' && (!entry.viewKey || entry.viewKey === 'front')) return 1
      if (entry.kind === 'scene' && entry.viewKey === 'reverse' && entry.id === firstSceneAssetId) return 2
      if (entry.kind === 'prop' || entry.kind === 'image') return 3
      return 4
    }
    const keepIndices = new Set(
      candidates
        .map((entry, idx) => ({ idx, prio: priorityOf(entry) }))
        .sort((a, b) => (a.prio - b.prio) || (a.idx - b.idx))
        .slice(0, maxRefs)
        .map((pair) => pair.idx),
    )
    chosen = candidates.filter((_, idx) => keepIndices.has(idx))
  }

  const items: GridImageReferenceItem[] = chosen.map((entry, idx) => {
    const slotIndex = idx + 1
    const tokenKey = `图片${slotIndex}`
    return {
      id: entry.viewKey ? `${entry.id}:${entry.viewKey}` : entry.id,
      slotIndex,
      tokenKey,
      label: `${tokenKey} · ${entry.displayName}`,
      displayName: entry.displayName,
      kind: entry.kind,
      ...(entry.viewKey ? { viewKey: entry.viewKey } : {}),
      imageUrl: entry.imageUrl,
    }
  })

  return { items, totalCount: candidates.length }
}

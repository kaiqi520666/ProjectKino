import { resolveAssetSceneViewUrl, type StudioAsset } from './studio-assets.ts'
import type { StudioProject } from './studio-project.ts'
import type { StoryboardClip } from './studio-storyboard.ts'

export interface EpisodeMissingAssets {
  totalCount: number
  missingCount: number
  missingScenes: StudioAsset[]
  missingCharacters: StudioAsset[]
  missingProps: StudioAsset[]
}

const CUSTOM_REF_KINDS = new Set(['image', 'video', 'audio', 'storyboard_grid'])

function collectEpisodeRootAssetIds(project: StudioProject, episodeNumber: number): string[] {
  const ordered = new Set<string>()
  const scriptEp = project.scriptResult?.episodes.find((item) => item.number === episodeNumber)
  if (scriptEp?.scenes?.length) {
    for (const scene of scriptEp.scenes) {
      if (scene.sceneId) ordered.add(scene.sceneId)
      for (const cid of scene.characters ?? []) {
        if (cid) ordered.add(cid)
      }
      for (const pid of scene.props ?? []) {
        if (pid) ordered.add(pid)
      }
    }
    return [...ordered]
  }

  const outlineEp = project.scriptResult?.outline?.episodes?.find((item) => item.number === episodeNumber)
  if (outlineEp) {
    for (const sid of outlineEp.sceneIds ?? []) {
      if (sid) ordered.add(sid)
    }
    for (const cid of outlineEp.characterIds ?? []) {
      if (cid) ordered.add(cid)
    }
    for (const pid of outlineEp.propIds ?? []) {
      if (pid) ordered.add(pid)
    }
    if (ordered.size > 0) return [...ordered]
  }

  for (const item of project.assetResult?.assets ?? []) {
    if ((item.episodeNumbers ?? []).includes(episodeNumber) && item.id) {
      ordered.add(item.id)
    }
  }
  return [...ordered]
}

export function findEpisodeMissingAssetImages(
  project: StudioProject,
  episodeNumber: number,
): EpisodeMissingAssets {
  const rootIds = collectEpisodeRootAssetIds(project, episodeNumber)
  const rootAssetById = new Map<string, StudioAsset>()
  for (const asset of project.assets ?? []) {
    if (!asset.parentAssetId && !rootAssetById.has(asset.id)) {
      rootAssetById.set(asset.id, asset)
    }
  }

  const missingScenes: StudioAsset[] = []
  const missingCharacters: StudioAsset[] = []
  const missingProps: StudioAsset[] = []
  let totalCount = 0

  for (const id of rootIds) {
    const asset = rootAssetById.get(id)
    if (!asset) continue
    totalCount += 1
    if (asset.imageUrl?.trim()) continue
    if (asset.kind === 'scene') missingScenes.push(asset)
    else if (asset.kind === 'character') missingCharacters.push(asset)
    else missingProps.push(asset)
  }

  return {
    totalCount,
    missingCount: missingScenes.length + missingCharacters.length + missingProps.length,
    missingScenes,
    missingCharacters,
    missingProps,
  }
}

export function findClipStaleSceneReferences(
  clip: StoryboardClip | undefined,
  projectAssets: readonly StudioAsset[],
): string[] {
  if (!clip?.references?.length) return []
  const byId = new Map<string, StudioAsset>()
  for (const asset of projectAssets) {
    byId.set(asset.id, asset)
    if (asset.backendId) byId.set(asset.backendId, asset)
  }

  const staleNames: string[] = []
  const seen = new Set<string>()
  for (const ref of clip.references) {
    if (ref.kind !== 'scene' || ref.syncedImageUrl === undefined) continue
    const live = byId.get(ref.assetId)
    const liveUrl = (resolveAssetSceneViewUrl(live, ref.viewKey) ?? '').trim()
    const syncedUrl = ref.syncedImageUrl.trim()
    if (!liveUrl || liveUrl === syncedUrl) continue
    const displayName = (live?.name || ref.name).trim()
    if (displayName && !seen.has(displayName)) {
      seen.add(displayName)
      staleNames.push(displayName)
    }
  }
  return staleNames
}

export function shouldRefreshRefsOnStaleRewrite(clip: StoryboardClip): boolean {
  for (const ref of clip.references ?? []) {
    if (CUSTOM_REF_KINDS.has(ref.kind) || (ref.mediaUrl && !ref.viewKey)) {
      return false
    }
  }
  return true
}

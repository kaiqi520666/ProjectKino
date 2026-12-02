export type CollectableMediaKind = 'image' | 'video' | 'audio'

export interface MediaCollectToggleInput {
  kind: CollectableMediaKind
  title: string
  mediaUrl: string
  mediaKey?: string | null
  mediaName?: string | null
  sourceType?: 'studio' | 'canvas' | 'upload'
  sourceId?: string | null
}

export interface MediaLibraryCollector {
  ensureLoaded: () => Promise<unknown>
  isSaved: (kind: CollectableMediaKind, mediaUrl?: string | null, mediaKey?: string | null) => boolean
  toggleMediaAsset: (input: MediaCollectToggleInput) => Promise<{ saved: boolean }>
}

let activeCollector: MediaLibraryCollector | null = null

export function isCollectableMediaUrl(url?: string | null): url is string {
  if (typeof url !== 'string') return false
  const trimmed = url.trim()
  if (!trimmed) return false
  return /^https?:\/\//i.test(trimmed) || trimmed.startsWith('/')
}

export function registerMediaLibraryCollector(collector: MediaLibraryCollector | null): void {
  activeCollector = collector
}

export function getMediaLibraryCollector(): MediaLibraryCollector | null {
  return activeCollector
}

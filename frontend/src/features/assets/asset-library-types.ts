import type { UserAssetOut } from '@/features/canvas/api'
import type { StudioAsset, StudioAssetKind } from '@/features/studio/studio-assets'

export type AssetMediaKind = 'image' | 'video' | 'audio' | 'text'
export type UploadableMediaKind = 'image' | 'video' | 'audio'
export type AssetLibrarySource = 'project' | 'personal'
export type AssetLibraryMode = 'single' | 'multiple' | 'manage'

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

export const PROJECT_KIND_LABELS: Record<StudioAssetKind, string> = {
  character: '角色',
  scene: '场景',
  prop: '物品',
}

export interface AssetLibraryItem {
  id: string
  key: string
  source: AssetLibrarySource
  kind: AssetMediaKind
  title: string
  mediaUrl?: string
  mediaKey?: string
  mediaName?: string
  text?: string
  tag?: string
  projectAsset?: StudioAsset
  userAsset?: UserAssetOut
  createdAt?: string
}

const IMAGE_EXTS = new Set(['jpg', 'jpeg', 'png', 'webp', 'gif', 'avif', 'bmp'])
const VIDEO_EXTS = new Set(['mp4', 'mov', 'webm', 'mkv', 'm4v'])
const AUDIO_EXTS = new Set(['mp3', 'wav', 'm4a', 'aac', 'ogg', 'flac'])

const IMAGE_MIMES = new Set([
  'image/jpeg',
  'image/jpg',
  'image/png',
  'image/webp',
  'image/gif',
  'image/avif',
  'image/bmp',
])
const VIDEO_MIMES = new Set([
  'video/mp4',
  'video/quicktime',
  'video/webm',
  'video/x-matroska',
  'video/x-m4v',
  'video/mpeg',
])
const AUDIO_MIMES = new Set([
  'audio/mpeg',
  'audio/mp3',
  'audio/wav',
  'audio/x-wav',
  'audio/wave',
  'audio/mp4',
  'audio/x-m4a',
  'audio/m4a',
  'audio/aac',
  'audio/ogg',
  'audio/flac',
  'audio/x-flac',
  'audio/webm',
])

export function detectFileMediaKind(file: File): UploadableMediaKind | null {
  const mime = (file.type || '').trim().toLowerCase().split(';', 1)[0]?.trim() ?? ''
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (mime === 'image/svg+xml' || ext === 'svg') return null
  if (IMAGE_MIMES.has(mime)) return 'image'
  if (VIDEO_MIMES.has(mime)) return 'video'
  if (AUDIO_MIMES.has(mime)) return 'audio'
  if (mime && mime !== 'application/octet-stream') return null

  if (IMAGE_EXTS.has(ext)) return 'image'
  if (VIDEO_EXTS.has(ext)) return 'video'
  if (AUDIO_EXTS.has(ext)) return 'audio'
  return null
}

export function buildAcceptAttribute(kinds: readonly AssetMediaKind[]): string {
  const tokens: string[] = []
  if (kinds.includes('image')) tokens.push('image/*')
  if (kinds.includes('video')) tokens.push('video/*')
  if (kinds.includes('audio')) tokens.push('audio/*')
  return tokens.join(',')
}

export function stripFileExtension(filename: string): string {
  const trimmed = filename.trim()
  if (!trimmed) return '未命名素材'
  const lastDot = trimmed.lastIndexOf('.')
  if (lastDot <= 0) return trimmed
  return trimmed.slice(0, lastDot).trim() || trimmed
}

export function isHttpMediaUrl(url?: string | null): url is string {
  return typeof url === 'string' && /^https?:\/\//i.test(url.trim())
}

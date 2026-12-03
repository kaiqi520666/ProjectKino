import type { ImageAspectRatio } from '@/components/ui/image-types'
import type { JobOut } from '@/lib/jobs'
import type {
  ImageModelPriceOut,
  ModelCatalogItemOut,
  ModelCatalogOut,
  TextModelPriceOut,
  VideoModelPriceOut,
} from '@/domain/model-catalog'

import type { StudioAssetKind } from './studio-assets'

export type {
  ImageModelPriceOut,
  JobOut,
  ModelCatalogItemOut,
  ModelCatalogOut,
  TextModelPriceOut,
  VideoModelPriceOut,
}

export type ScriptLanguage = 'zh-CN' | 'zh-TW' | 'en'

export interface BackendSettings {
  name: string
  ratio: ImageAspectRatio
  language: ScriptLanguage
  visualStyle: string
  visualStyleLabel?: string
  episodeCount: number
  maxSegmentDuration: 15 | 30
  secondsPerEpisode?: number
  backgroundMusic?: boolean
  imageModelId?: string | null
  imageTier?: 'web' | '1k' | '2k' | '4k' | null
  videoModelId?: string | null
}

export interface BackendBeat {
  action?: string | null
  speaker?: string | null
  line?: string | null
  delivery?: string | null
}

export interface BackendScene {
  sceneId: string
  lighting: string
  characters: string[]
  props: string[]
  flow: BackendBeat[]
}

export interface BackendEpisode {
  number: number
  title: string
  summary: string
  targetSeconds: number
  hook: string
  cliff: string
  hookBeat: [number, number]
  seconds: number
  scenes: BackendScene[]
  script: string
  warnings?: string[]
}

export interface BackendWorld {
  kind: 'historical' | 'modern' | 'scifi' | 'fantasy'
  era: string
  baseline: string
}

export interface BackendOutlineCharacter {
  id: string
  name: string
  role?: string
  voice?: string
}

export interface BackendOutlineScene {
  id: string
  name: string
  kind: string
  time: string
  note?: string
}

export interface BackendOutlineProp {
  id: string
  name: string
  role?: string
}

export interface BackendOutlineEpisode {
  number: number
  title?: string
  summary?: string
  hook?: string
  suspense?: string
  ending?: string
  characterIds?: string[]
  sceneIds?: string[]
  propIds?: string[]
}

export interface BackendOutline {
  continuity?: string
  world?: BackendWorld
  characters?: BackendOutlineCharacter[]
  scenes?: BackendOutlineScene[]
  props?: BackendOutlineProp[]
  episodes?: BackendOutlineEpisode[]
  [key: string]: unknown
}

export interface ScriptResult {
  settings: BackendSettings
  outline: BackendOutline
  episodes: BackendEpisode[]
}

export interface BackendAsset {
  id: string
  kind: StudioAssetKind
  name: string
  description: string
  prompt: string
  episodeNumbers: number[]
  voice?: string
}

export interface AssetResult {
  settings: BackendSettings
  assets: BackendAsset[]
}

export interface BackendCut {
  index: number
  seconds: number
  shotSize: '特写' | '近景' | '中景' | '全景' | '远景'
  camera: string
  framePrompt: string
  beats: [number, number]
}

export interface BackendReference {
  index: number
  assetId: string
  name: string
  kind: StudioAssetKind
}

export interface BackendClip {
  id: number
  durationSeconds: number
  prompt: string
  assetIds: string[]
  references?: BackendReference[]
  beats?: [number, number]
  blocking?: string
  cuts?: BackendCut[]
}

export interface BackendStoryboardAsset {
  id: string
  kind: StudioAssetKind
  name: string
}

export interface BackendEpisodeStoryboard {
  number: number
  assets: BackendStoryboardAsset[]
  clips: BackendClip[]
}

export interface StoryboardResult {
  settings: BackendSettings
  episodes: BackendEpisodeStoryboard[]
}

export interface ProjectJobAcceptedOut {
  projectId: string
  job: JobOut
}

export interface BatchSkippedAssetOut {
  assetId: string
  name: string
  reason: string
}

export interface BatchAssetImageAcceptedOut {
  projectId: string
  batchId: string
  acceptedCount: number
  totalFrozenCredits: string
  jobs: JobOut[]
  skipped: BatchSkippedAssetOut[]
}

export interface BatchSkippedClipOut {
  clipId: string
  clipIndex?: number | null
  reason: string
}

export interface BatchClipVideoAcceptedOut {
  projectId: string
  episodeNumber: number
  batchId: string
  acceptedCount: number
  totalDurationSeconds: number
  totalFrozenCredits: string
  jobs: JobOut[]
  skipped: BatchSkippedClipOut[]
}

export interface ProjectSummaryOut {
  id: string
  name: string
  mode: 'story' | 'upload'
  settings: BackendSettings
  coverUrl?: string | null
  coverKey?: string | null
  autoCoverUrl?: string | null
  isExample?: boolean
  scriptConfirmed: boolean
  episodeCount: number
  plannedEpisodeCount?: number
  assetCount: number
  assetImageReadyCount?: number
  storyboardEpisodeCount?: number
  clipCount?: number
  clipVideoReadyCount?: number
  composedEpisodeCount?: number
  createdAt: string
  updatedAt: string
}

export interface ProjectMetaUpdatePayload {
  name?: string
  ratio?: ImageAspectRatio
  visualStyle?: string
  visualStyleLabel?: string | null
  maxSegmentDuration?: 15 | 30
  backgroundMusic?: boolean
  imageModelId?: string | null
  imageTier?: 'web' | '1k' | '2k' | '4k' | null
  videoModelId?: string | null
  coverUrl?: string | null
  coverKey?: string | null
}

export interface ProjectMetaOut {
  id: string
  name: string
  settings: BackendSettings
  coverUrl?: string | null
  coverKey?: string | null
  updatedAt: string
}

export interface AssistStoryPayload {
  genres: string[]
  visualStyle?: string
  language?: string
  characterCount?: number
  sceneCount?: number
  propCount?: number
}

export interface AssistStoryOut {
  name: string
  story: string
}

export interface PersistedEpisodeOut {
  id: string
  number: number
  title: string
  summary: string
  targetSeconds: number
  seconds: number
  hook: string
  cliff: string
  hookBeat: [number, number]
  scenes: BackendScene[]
  script: string
  warnings: string[]
  composedVideoUrl?: string | null
  composedDuration?: number | null
}

export interface MediaHistoryItemOut {
  id: string
  url: string
  key?: string | null
  source: 'ai' | 'upload' | 'rescue'
  jobId?: string | null
  modelId?: string | null
  tier?: string | null
  resolution?: string | null
  ratio?: string | null
  duration?: number | null
  createdAt: string
}

export type SceneViewKey = 'reverse' | 'left' | 'high'

export interface SceneViewTileOut {
  url: string
  key?: string | null
  width?: number | null
  height?: number | null
}

export interface SceneViewsDataOut {
  sourceImageUrl?: string | null
  sheetImageUrl?: string | null
  sheetImageKey?: string | null
  modelId?: string | null
  tier?: string | null
  ratio?: string | null
  status?: 'ready' | 'failed_crop' | string
  warning?: string | null
  updatedAt?: string | null
  views?: Partial<Record<SceneViewKey, SceneViewTileOut>>
}

export interface PersistedAssetOut {
  id: string
  assetCode: string
  kind: StudioAssetKind
  name: string
  description: string
  prompt: string
  voice: string
  episodeNumbers: number[]
  parentAssetId?: string | null
  variantLabel?: string
  imageUrl?: string | null
  imageKey?: string | null
  imageModelId?: string | null
  imageTier?: string | null
  imageStatus: string
  imageHistory: MediaHistoryItemOut[]
  sceneViews?: SceneViewsDataOut | null
  sceneViewsStale?: boolean
  sceneViewRecommended?: boolean
  lastJobId?: string | null
  lastJobStatus?: JobOut['status'] | null
  lastJobError?: string | null
}

export type ClipReferenceKind = StudioAssetKind | 'image' | 'video' | 'audio' | 'storyboard_grid'
export type ClipReferenceMediaKind = 'image' | 'video' | 'audio'

export interface StoryboardGridCellMappingItem {
  cutIndex: number
  cells: number[]
}

export interface StoryboardGridPlanOut {
  prompt: string
  gridLayout: string
  cellMapping: StoryboardGridCellMappingItem[]
  ratio?: string
  modelId?: string
  tier?: 'web' | '1k' | '2k' | '4k'
  usedReferenceCount?: number | null
  totalReferenceCount?: number | null
}

export interface PersistedClipReference {
  index: number
  assetId: string
  assetCode?: string
  name: string
  kind: ClipReferenceKind
  viewKey?: string
  viewLabel?: string
  mediaKind?: ClipReferenceMediaKind
  mediaUrl?: string
  syncedImageUrl?: string
  prompt?: string
  modelId?: string
  tier?: 'web' | '1k' | '2k' | '4k'
  ratio?: string
  jobId?: string
  imageHistory?: MediaHistoryItemOut[]
  gridLayout?: string
  cellMapping?: StoryboardGridCellMappingItem[]
}

export interface PersistedClipOut {
  id: string
  episodeId: string
  clipIndex: number
  durationSeconds: number
  prompt: string
  promptCustomized: boolean
  references: PersistedClipReference[]
  gridPlan?: StoryboardGridPlanOut | null
  beats?: [number, number] | null
  blocking?: string | null
  cuts?: BackendCut[] | null
  previewUrl?: string | null
  videoUrl?: string | null
  videoModelId?: string | null
  videoStatus: string
  videoHistory: MediaHistoryItemOut[]
  lastJobId?: string | null
  lastJobStatus?: JobOut['status'] | null
  lastJobError?: string | null
}

export interface ProjectDetailOut {
  id: string
  name: string
  mode: 'story' | 'upload'
  sourceText: string
  settings: BackendSettings
  coverUrl?: string | null
  coverKey?: string | null
  isExample?: boolean
  readOnly?: boolean
  outline?: BackendOutline | null
  scriptConfirmed: boolean
  episodes: PersistedEpisodeOut[]
  assets: PersistedAssetOut[]
  storyboards: Record<string, PersistedClipOut[]>
  activeJobs: JobOut[]
  createdAt: string
  updatedAt: string
}

export type { OssUploadPolicyOut } from '@/lib/oss-upload'

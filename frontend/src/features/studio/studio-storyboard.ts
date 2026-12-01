import type { JobOut, MediaHistoryItemOut, StoryboardGridPlanOut } from './api-types.ts'

export interface StoryboardAsset {
  id: string
  kind: 'character' | 'scene' | 'prop'
  name: string
  imageUrl?: string
}

export interface StoryboardCut {
  index: number
  seconds: number
  shotSize: '特写' | '近景' | '中景' | '全景' | '远景'
  camera: string
  framePrompt: string
  beats: [number, number]
}

export interface StoryboardReference {
  index: number
  assetId: string
  name: string
  kind: 'character' | 'scene' | 'prop' | 'image' | 'video' | 'audio' | 'storyboard_grid'
  viewKey?: string
  viewLabel?: string
  mediaKind?: 'image' | 'video' | 'audio'
  mediaUrl?: string
  syncedImageUrl?: string
  prompt?: string
  modelId?: string
  tier?: 'web' | '1k' | '2k' | '4k'
  ratio?: string
  jobId?: string
  imageHistory?: MediaHistoryItemOut[]
  gridLayout?: string
  cellMapping?: Array<{ cutIndex: number; cells: number[] }>
}

export interface StoryboardClip {
  id: number
  backendId?: string
  durationSeconds: number
  prompt: string
  assetIds: string[]
  references?: StoryboardReference[]
  gridPlan?: StoryboardGridPlanOut
  beats?: [number, number]
  blocking?: string
  cuts?: StoryboardCut[]
  previewUrl?: string
  videoUrl?: string
  videoModelId?: string
  videoStatus?: string
  videoHistory?: MediaHistoryItemOut[]
  lastJobId?: string
  lastJobStatus?: JobOut['status']
  lastJobError?: string
}

export interface EpisodeStoryboard {
  assets: StoryboardAsset[]
  clips: StoryboardClip[]
}

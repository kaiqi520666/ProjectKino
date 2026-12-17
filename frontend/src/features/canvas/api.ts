import type { Viewport } from '@xyflow/vue'
import { encodePathSegment, http, idempotencyConfig, unwrap } from '@/lib/http'
import type { JobOut } from '@/lib/jobs'
import type { CanvasAsset, CanvasImageTier, PersistedCanvasGraph } from './canvas-model'
import type { DirectorSceneState } from './director/types'

export interface CanvasSummaryOut {
  id: string
  name: string
  description: string
  coverUrl?: string | null
  sourceProjectId?: string | null
  sourceEpisodeNumber?: number | null
  sourceProjectName?: string | null
  status: string
  version: number
  nodeCount: number
  createdAt: string
  updatedAt: string
}

export interface CanvasDetailOut extends CanvasSummaryOut {
  coverKey?: string | null
  schemaVersion: number
  viewport?: Viewport | null
  graphData: PersistedCanvasGraph
  activeJobs: JobOut[]
}

export interface CanvasUpdateBody {
  expectedVersion?: number
  name?: string
  description?: string
  coverKey?: string | null
  coverUrl?: string | null
  viewport?: Viewport | null
  graphData?: PersistedCanvasGraph
}

export interface UserAssetOut {
  id: string
  kind: CanvasAsset['kind']
  title: string
  textContent?: string | null
  mediaKey?: string | null
  mediaUrl?: string | null
  mediaName?: string | null
  sourceType: 'canvas' | 'studio' | 'upload'
  sourceId?: string | null
  createdAt: string
  updatedAt: string
}

export function listCanvasesApi() {
  return unwrap<{ items: CanvasSummaryOut[] }>(http.get('/canvases')).then((res) => res.items)
}

export function createCanvasApi(body: { name: string; description?: string }) {
  return unwrap<CanvasDetailOut>(http.post('/canvases', body))
}

export function getCanvasDetailApi(canvasId: string) {
  return unwrap<CanvasDetailOut>(http.get(`/canvases/${encodePathSegment(canvasId)}`))
}

export function updateCanvasApi(canvasId: string, body: CanvasUpdateBody) {
  return unwrap<CanvasDetailOut>(http.patch(`/canvases/${encodePathSegment(canvasId)}`, body))
}

export function archiveCanvasApi(canvasId: string) {
  return unwrap<{ id: string; archived: boolean }>(http.delete(`/canvases/${encodePathSegment(canvasId)}`))
}

export function listUserAssetsApi(kind?: CanvasAsset['kind']) {
  return unwrap<{ items: UserAssetOut[] }>(
    http.get('/assets', { params: kind ? { kind } : undefined }),
  ).then((res) => res.items)
}

export function createUserAssetApi(body: {
  kind: CanvasAsset['kind']
  title: string
  textContent?: string | null
  mediaKey?: string | null
  mediaUrl?: string | null
  mediaName?: string | null
  sourceType?: 'canvas' | 'studio' | 'upload'
  sourceId?: string | null
}) {
  return unwrap<UserAssetOut>(http.post('/assets', body))
}

export interface CanvasGenerateReference {
  nodeId: string
  kind: CanvasAsset['kind']
  title: string
  text?: string | null
  mediaUrl?: string | null
}

export interface CanvasGenerateBody {
  kind: 'text' | 'image' | 'video'
  prompt: string
  currentText?: string | null
  modelId?: string | null
  ratio?: string | null
  tier?: CanvasImageTier | null
  resolution?: string | null
  durationSeconds?: number | null
  references: CanvasGenerateReference[]
}

export interface CanvasJobAcceptedOut {
  canvasId: string
  nodeId: string
  job: JobOut
}

export function generateCanvasNodeApi(
  canvasId: string,
  nodeId: string,
  body: CanvasGenerateBody,
  idempotencyKey?: string,
) {
  return unwrap<CanvasJobAcceptedOut>(
    http.post(
      `/canvases/${encodePathSegment(canvasId)}/nodes/${encodePathSegment(nodeId)}/generate`,
      body,
      idempotencyConfig(idempotencyKey),
    ),
  )
}

export function deleteUserAssetApi(assetId: string) {
  return unwrap<{ id: string; deleted: boolean }>(http.delete(`/assets/${encodePathSegment(assetId)}`))
}

export interface StudioImportTargetCanvasOut {
  id: string
  name: string
  nodeCount: number
  updatedAt: string
  importedClipIds: string[]
}

export interface StudioCanvasImportPreviewOut {
  projectId: string
  projectName: string
  episodeNumber: number
  episodeTitle: string
  totalClips: number
  targetClipIds: string[]
  defaultCanvasName: string
  existingCanvases: StudioImportTargetCanvasOut[]
}

export interface StudioCanvasImportRequest {
  scope: 'episode' | 'clip'
  projectId: string
  episodeNumber: number
  clipId?: string
  targetMode: 'existing' | 'new'
  targetCanvasId?: string
  canvasName?: string
  existingClipAction: 'skip' | 'update' | 'append'
}

export interface StudioCanvasImportOut {
  canvas: CanvasSummaryOut
  createdCanvas: boolean
  addedClips: number
  updatedClips: number
  skippedClips: number
  addedAssets: number
  mergedAssetHistories: number
}

export function previewStudioCanvasImportApi(params: {
  projectId: string
  episodeNumber: number
  clipId?: string
}) {
  return unwrap<StudioCanvasImportPreviewOut>(
    http.get('/canvases/studio-import/preview', { params }),
  )
}

export function importStudioToCanvasApi(body: StudioCanvasImportRequest) {
  return unwrap<StudioCanvasImportOut>(http.post('/canvases/studio-import', body))
}

export interface CanvasDirectorStageBody {
  prompt: string
  mode: 'edit' | 'replace'
  modelId?: string | null
  currentScene?: DirectorSceneState | null
  referenceImageUrls?: string[]
}

export interface CanvasDirectorStageOut {
  scene: DirectorSceneState
  summary: string
  modelId: string
  tokenUsage?: Record<string, unknown> | null
}

export function generateDirectorStageApi(
  canvasId: string,
  nodeId: string,
  body: CanvasDirectorStageBody,
  options?: { idempotencyKey?: string; signal?: AbortSignal },
) {
  return unwrap<CanvasDirectorStageOut>(
    http.post(
      `/canvases/${encodePathSegment(canvasId)}/nodes/${encodePathSegment(nodeId)}/director-stage`,
      body,
      {
        ...idempotencyConfig(options?.idempotencyKey),
        signal: options?.signal,
        timeout: 120_000,
      },
    ),
  )
}

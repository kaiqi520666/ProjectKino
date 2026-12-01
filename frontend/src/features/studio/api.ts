import { http, idempotencyConfig, unwrap } from '@/lib/http'

import type { DramaSettings } from './components/drama-creation'
import type {
  BackendScene,
  BatchAssetImageAcceptedOut,
  BatchClipVideoAcceptedOut,
  PersistedAssetOut,
  PersistedClipOut,
  PersistedClipReference,
  PersistedEpisodeOut,
  ProjectDetailOut,
  ProjectJobAcceptedOut,
  ProjectMetaOut,
  ProjectMetaUpdatePayload,
  ProjectSummaryOut,
  SceneViewKey,
  StoryboardGridCellMappingItem,
  StoryboardGridPlanOut,
} from './api-types'
import type { StudioAssetDraft, StudioAssetKind } from './studio-assets'

export interface ScriptRequest {
  settings: DramaSettings & { visualStyleLabel?: string }
  mode: 'story' | 'upload'
  text: string
  feedback?: string
}

export function listProjects() {
  return unwrap<ProjectSummaryOut[]>(http.get('/projects'))
}

export function getProjectDetail(projectId: string) {
  return unwrap<ProjectDetailOut>(http.get(`/projects/${projectId}`))
}

export function updateProjectApi(projectId: string, body: ProjectMetaUpdatePayload) {
  return unwrap<ProjectMetaOut>(http.patch(`/projects/${projectId}`, body))
}

export function renameProjectApi(projectId: string, name: string) {
  return updateProjectApi(projectId, { name })
}

export function archiveProjectApi(projectId: string) {
  return unwrap<{ id: string; archived: boolean }>(http.delete(`/projects/${projectId}`))
}

export function confirmScriptApi(projectId: string) {
  return unwrap<{ projectId: string; scriptConfirmed: boolean }>(
    http.post(`/projects/${projectId}/confirm-script`),
  )
}

export function startGenerateProject(body: ScriptRequest, idempotencyKey?: string) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post('/projects/generate', body, idempotencyConfig(idempotencyKey)),
  )
}

export function startRegenerateStory(projectId: string, feedback = '') {
  return unwrap<ProjectJobAcceptedOut>(http.post(`/projects/${projectId}/regenerate`, { feedback }))
}

export function startRewriteEpisode(projectId: string, episodeNumber: number, feedback = '') {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(`/projects/${projectId}/episodes/${episodeNumber}/rewrite`, { feedback }),
  )
}

export function startAppendEpisode(projectId: string, feedback = '') {
  return unwrap<ProjectJobAcceptedOut>(http.post(`/projects/${projectId}/episodes/append`, { feedback }))
}

export function startResumeScript(projectId: string) {
  return unwrap<ProjectJobAcceptedOut>(http.post(`/projects/${projectId}/episodes/resume`))
}

export function saveStructuredEpisodeApi(
  projectId: string,
  episodeNumber: number,
  title: string,
  scenes: BackendScene[],
) {
  return unwrap<PersistedEpisodeOut>(
    http.put(`/projects/${projectId}/episodes/${episodeNumber}`, { title, scenes }),
  )
}

export function startExtractAssets(projectId: string, mode: 'full' | 'incremental' = 'incremental') {
  return unwrap<ProjectJobAcceptedOut>(http.post(`/projects/${projectId}/assets/extract`, { mode }))
}

export function createAssetApi(projectId: string, kind: StudioAssetKind, draft: StudioAssetDraft) {
  return unwrap<PersistedAssetOut>(
    http.post(`/projects/${projectId}/assets`, {
      kind,
      name: draft.name,
      description: draft.description,
      prompt: draft.prompt,
      voice: draft.voice ?? '',
      imageUrl: draft.imageUrl ?? null,
      imageKey: draft.imageKey ?? null,
      parentAssetId: draft.parentAssetId ?? null,
      variantLabel: draft.variantLabel ?? '',
    }),
  )
}

export function updateAssetApi(projectId: string, assetId: string, draft: StudioAssetDraft) {
  return unwrap<PersistedAssetOut>(
    http.patch(`/projects/${projectId}/assets/${assetId}`, {
      name: draft.name,
      description: draft.description,
      prompt: draft.prompt,
      voice: draft.voice ?? '',
      imageUrl: draft.imageUrl ?? null,
      imageKey: draft.imageKey ?? null,
      clearImage: !draft.imageUrl,
      ...(draft.variantLabel !== undefined ? { variantLabel: draft.variantLabel } : {}),
    }),
  )
}

export function deleteAssetApi(projectId: string, assetId: string) {
  return unwrap<{ deleted: boolean }>(http.delete(`/projects/${projectId}/assets/${assetId}`))
}

export function selectAssetImageHistoryApi(projectId: string, assetId: string, historyId: string) {
  return unwrap<PersistedAssetOut>(
    http.post(`/projects/${projectId}/assets/${assetId}/history/select`, { historyId }),
  )
}

export function deleteAssetImageHistoryApi(projectId: string, assetId: string, historyId: string) {
  return unwrap<PersistedAssetOut>(
    http.delete(`/projects/${projectId}/assets/${assetId}/history/${encodeURIComponent(historyId)}`),
  )
}

export function startGenerateAssetImage(
  projectId: string,
  assetId: string,
  body: {
    modelId: string
    tier: 'web' | '1k' | '2k' | '4k'
    ratio?: string
    referenceUrls?: string[]
  },
  idempotencyKey?: string,
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(
      `/projects/${projectId}/assets/${assetId}/generate-image`,
      body,
      idempotencyConfig(idempotencyKey),
    ),
  )
}

export function startGenerateAssetSceneViews(
  projectId: string,
  assetId: string,
  body: {
    modelId: string
    tier: '2k' | '4k'
  },
  idempotencyKey?: string,
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(
      `/projects/${projectId}/assets/${assetId}/scene-views/generate`,
      body,
      idempotencyConfig(idempotencyKey),
    ),
  )
}

export function updateAssetSceneViewApi(
  projectId: string,
  assetId: string,
  viewKey: SceneViewKey,
  body: {
    url?: string | null
    key?: string | null
    width?: number | null
    height?: number | null
  },
) {
  return unwrap<PersistedAssetOut>(
    http.patch(`/projects/${projectId}/assets/${assetId}/scene-views/${viewKey}`, body),
  )
}

export function suggestVariantPromptApi(
  projectId: string,
  parentAssetId: string,
  body: { variantLabel: string; note?: string },
) {
  return unwrap<{ description: string; prompt: string }>(
    http.post(`/projects/${projectId}/assets/${parentAssetId}/suggest-variant-prompt`, body),
  )
}

export function startBatchGenerateAssetImages(
  projectId: string,
  body: {
    assetIds: string[]
    modelId: string
    tier: 'web' | '1k' | '2k' | '4k'
    ratio?: string
    useParentReference?: boolean
  },
) {
  return unwrap<BatchAssetImageAcceptedOut>(
    http.post(`/projects/${projectId}/assets/batch-generate-image`, body),
  )
}

export function startGenerateStoryboard(
  projectId: string,
  episodeNumber: number,
  body?: { feedback?: string },
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(`/projects/${projectId}/episodes/${episodeNumber}/storyboard/generate`, body ?? {}),
  )
}

export function startRegenerateClipStoryboard(
  projectId: string,
  clipId: string,
  body: { feedback?: string; refreshReferences: boolean },
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(`/projects/${projectId}/clips/${clipId}/regenerate`, body),
  )
}

export function startGenerateNewClip(
  projectId: string,
  episodeNumber: number,
  body: {
    durationSeconds: number
    feedback?: string
    insertAfterClipId?: string
  },
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(`/projects/${projectId}/episodes/${episodeNumber}/clips/generate`, body),
  )
}

export function startGenerateClipVideo(
  projectId: string,
  clipId: string,
  body: {
    modelId: string
    resolution: '480p' | '720p' | '1080p'
    ratio?: string
    durationSeconds?: number
  },
  idempotencyKey?: string,
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(
      `/projects/${projectId}/clips/${clipId}/generate-video`,
      body,
      idempotencyConfig(idempotencyKey),
    ),
  )
}

export function planClipStoryboardGridApi(
  projectId: string,
  clipId: string,
  body: { ratio?: string; modelId?: string } = {},
) {
  return unwrap<StoryboardGridPlanOut>(
    http.post(`/projects/${projectId}/clips/${clipId}/plan-storyboard-grid`, body, {
      timeout: 120_000,
    }),
  )
}

export function startGenerateClipStoryboardGrid(
  projectId: string,
  clipId: string,
  body: {
    modelId: string
    tier: 'web' | '1k' | '2k' | '4k'
    ratio?: string
    prompt?: string
    gridLayout?: string
    cellMapping?: StoryboardGridCellMappingItem[]
  },
  idempotencyKey?: string,
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(
      `/projects/${projectId}/clips/${clipId}/generate-storyboard-grid`,
      body,
      idempotencyConfig(idempotencyKey),
    ),
  )
}

export function startBatchGenerateClipVideos(
  projectId: string,
  episodeNumber: number,
  body: {
    clipIds: string[]
    modelId: string
    resolution: '480p' | '720p' | '1080p'
    ratio?: string
    durationSeconds?: number
  },
) {
  return unwrap<BatchClipVideoAcceptedOut>(
    http.post(`/projects/${projectId}/episodes/${episodeNumber}/clips/batch-generate-video`, body),
  )
}

export function startComposeEpisode(projectId: string, episodeNumber: number) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(`/projects/${projectId}/episodes/${episodeNumber}/compose`),
  )
}

export function createClipApi(
  projectId: string,
  episodeNumber: number,
  durationSeconds: number,
  prompt = '',
  insertAfterClipId?: string,
) {
  return unwrap<PersistedClipOut>(
    http.post(`/projects/${projectId}/episodes/${episodeNumber}/clips`, {
      durationSeconds,
      prompt,
      ...(insertAfterClipId ? { insertAfterClipId } : {}),
    }),
  )
}

export function updateClipApi(
  projectId: string,
  clipId: string,
  patch: {
    durationSeconds?: number
    prompt?: string
    references?: PersistedClipReference[]
  },
) {
  return unwrap<PersistedClipOut>(http.patch(`/projects/${projectId}/clips/${clipId}`, patch))
}

export function deleteClipApi(projectId: string, clipId: string) {
  return unwrap<{ deleted: boolean }>(http.delete(`/projects/${projectId}/clips/${clipId}`))
}

export function reorderClipsApi(projectId: string, episodeNumber: number, clipIds: string[]) {
  return unwrap<PersistedClipOut[]>(
    http.put(`/projects/${projectId}/episodes/${episodeNumber}/clips/reorder`, { clipIds }),
  )
}

export function selectClipVideoHistoryApi(
  projectId: string,
  episodeNumber: number,
  clipId: string,
  historyId: string,
) {
  return unwrap<PersistedClipOut>(
    http.post(`/projects/${projectId}/episodes/${episodeNumber}/clips/${clipId}/history/select`, {
      historyId,
    }),
  )
}

export function deleteClipVideoHistoryApi(
  projectId: string,
  episodeNumber: number,
  clipId: string,
  historyId: string,
) {
  return unwrap<PersistedClipOut>(
    http.delete(
      `/projects/${projectId}/episodes/${episodeNumber}/clips/${clipId}/history/${encodeURIComponent(historyId)}`,
    ),
  )
}

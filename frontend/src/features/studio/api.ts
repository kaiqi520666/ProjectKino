import axios from 'axios'

import { extractErrorMessage } from '@/lib/format'
import { API_BASE_URL, http, readStoredToken, unwrap } from '@/lib/http'
import { uploadFileWithOssPolicy, type OssUploadPolicyOut } from '@/lib/oss-upload'

import type { DramaSettings } from './components/drama-creation'
import type {
  BackendScene,
  BatchAssetImageAcceptedOut,
  BatchClipVideoAcceptedOut,
  JobOut,
  ModelCatalogOut,
  PersistedAssetOut,
  PersistedClipOut,
  PersistedClipReference,
  PersistedEpisodeOut,
  ProjectDetailOut,
  ProjectJobAcceptedOut,
  ProjectMetaOut,
  ProjectMetaUpdatePayload,
  ProjectSummaryOut,
} from './api-types'
import { JobFailureError, isJobWatchAbortedError, watchJobStream } from './job-stream'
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

export function startGenerateProject(body: ScriptRequest) {
  return unwrap<ProjectJobAcceptedOut>(http.post('/projects/generate', body))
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

export function getModelCatalog() {
  return unwrap<ModelCatalogOut>(http.get('/models'))
}

export function requestOssUploadPolicy(body: {
  kind: 'image' | 'video' | 'audio'
  fileName: string
  mimeType: string
  size: number
}) {
  return unwrap<OssUploadPolicyOut>(http.post('/uploads/oss-policy', body))
}

export async function uploadFileToOss(
  file: File,
  kind: 'image' | 'video' | 'audio' = 'image',
): Promise<{ key: string; url: string }> {
  const defaultExt = kind === 'image' ? 'png' : kind === 'audio' ? 'mp3' : 'mp4'
  const defaultMime = kind === 'image' ? 'image/png' : kind === 'audio' ? 'audio/mpeg' : 'video/mp4'
  const uploaded = await uploadFileWithOssPolicy({
    file,
    defaultFileName: `upload.${defaultExt}`,
    defaultMimeType: defaultMime,
    timeoutMs: kind === 'video' ? 180_000 : 60_000,
    requestPolicy: (meta) =>
      requestOssUploadPolicy({
        kind,
        ...meta,
      }),
  })
  return { key: uploaded.key, url: uploaded.url }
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
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(`/projects/${projectId}/assets/${assetId}/generate-image`, body),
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
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(`/projects/${projectId}/clips/${clipId}/generate-video`, body),
  )
}

export function startGenerateClipStoryboardGrid(
  projectId: string,
  clipId: string,
  body: {
    modelId: string
    tier: 'web' | '1k' | '2k' | '4k'
    ratio?: string
  },
) {
  return unwrap<ProjectJobAcceptedOut>(
    http.post(`/projects/${projectId}/clips/${clipId}/generate-storyboard-grid`, body),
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

export function getJob(jobId: string, signal?: AbortSignal) {
  return unwrap<JobOut>(http.get(`/jobs/${jobId}`, { signal }))
}

export { JobFailureError, isJobWatchAbortedError }

export interface WatchJobOptions {
  signal?: AbortSignal
  maxPollDurationMs?: number
}

export async function watchJob(
  jobId: string,
  onProgress?: (job: JobOut) => void,
  options?: WatchJobOptions,
): Promise<JobOut> {
  const token = readStoredToken()

  return watchJobStream({
    fetchEvents: (signal) =>
      fetch(`${API_BASE_URL}/jobs/${jobId}/events`, {
        headers: {
          Accept: 'text/event-stream',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        signal,
      }),
    fetchJob: (signal) => getJob(jobId, signal),
    onProgress,
    signal: options?.signal,
    maxPollDurationMs: options?.maxPollDurationMs,
  })
}

export function apiErrorMessage(error: unknown): string {
  return extractErrorMessage(error, '请求失败')
}

export function isRetryableApiError(error: unknown): boolean {
  if (error instanceof JobFailureError) return error.retryable
  if (axios.isAxiosError(error)) {
    const status = error.response?.status
    if (!status) return true
    if (status === 402 || status === 401 || status === 403 || status === 400 || status === 422) return false
    if (status === 408 || status === 429 || status >= 500) return true
    return false
  }
  return true
}

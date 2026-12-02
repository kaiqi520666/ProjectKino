import type { ImageModelPriceOut, VideoModelPriceOut } from '@/domain/model-catalog'
import { http, unwrap } from '@/lib/http'
import type { JobStatus } from '@/lib/job-stream'

export type ApiKeyStatus = 'active' | 'disabled'

export interface ApiKeyItem {
  id: string
  name: string
  apiKey: string
  keyPreview: string
  status: ApiKeyStatus
  requestCount: number
  lastUsedAt?: string | null
  lastUsedIp?: string | null
  createdAt: string
  updatedAt: string
}

export interface ApiKeyListOut {
  items: ApiKeyItem[]
  total: number
  maxKeys: number
}

export interface ApiTaskRecordItem {
  id: string
  taskId: string
  jobType: 'api_image' | 'api_video'
  status: JobStatus
  progress: number
  apiKeyId?: string | null
  apiKeyName: string
  modelId: string
  modelName?: string | null
  prompt: string
  specSummary: string
  creditsAmount?: string | null
  reservationStatus?: string | null
  mediaUrl?: string | null
  mediaExpiresAt?: string | null
  mediaExpired: boolean
  errorCode?: string | null
  errorMessage?: string | null
  createdAt: string
  startedAt?: string | null
  finishedAt?: string | null
}

export interface ApiTaskRecordListOut {
  items: ApiTaskRecordItem[]
  total: number
}

export interface PublicApiModelItem {
  id: string
  mediaType: 'image' | 'video'
  category: string
  displayName: string
  isDefault: boolean
  isDefaultLong: boolean
  capabilities: Record<string, unknown>
  defaults: Record<string, unknown>
  imagePrices: ImageModelPriceOut[]
  videoPrices: VideoModelPriceOut[]
}

export interface PublicApiLimits {
  imagePollIntervalSeconds: number
  videoPollIntervalSeconds: number
  mediaRetentionHours: number
  maxInflightImages: number
  maxInflightVideos: number
  submitRpmLimit: number
  pollRpmLimit: number
}

export interface PublicApiCatalogOut {
  image: PublicApiModelItem[]
  video: PublicApiModelItem[]
  limits: PublicApiLimits
}

export function fetchPublicApiCatalog() {
  return unwrap<PublicApiCatalogOut>(http.get('/public/api-models'))
}

export function listApiKeys() {
  return unwrap<ApiKeyListOut>(http.get('/api-keys'))
}

export function createApiKey(name: string) {
  return unwrap<ApiKeyItem>(http.post('/api-keys', { name: name.trim() }))
}

export function updateApiKey(id: string, payload: { name?: string; status?: ApiKeyStatus }) {
  return unwrap<ApiKeyItem>(http.patch(`/api-keys/${id}`, payload))
}

export function deleteApiKey(id: string) {
  return unwrap<{ deleted: boolean; id: string }>(http.delete(`/api-keys/${id}`))
}

export function listApiTasks(params: {
  jobType?: 'api_image' | 'api_video'
  status?: string
  apiKeyId?: string
  limit: number
  offset: number
}) {
  return unwrap<ApiTaskRecordListOut>(
    http.get('/api-keys/tasks', {
      params: {
        job_type: params.jobType,
        status: params.status,
        api_key_id: params.apiKeyId,
        limit: params.limit,
        offset: params.offset,
      },
    }),
  )
}

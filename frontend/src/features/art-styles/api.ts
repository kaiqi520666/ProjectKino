import { http, unwrap } from '@/lib/http'
import { uploadFileWithOssPolicy, type OssUploadPolicyOut } from '@/lib/oss-upload'

export interface ArtStyleItem {
  id: number
  code: string
  label: string
  prompt: string
  imageUrl: string
  isEnabled: boolean
  isDefault: boolean
  sortOrder: number
}

export interface AdminArtStyleItem extends ArtStyleItem {
  imageKey: string
  projectCount: number
  createdAt: string
  updatedAt: string
}

export interface AdminArtStyleCreatePayload {
  code: string
  label: string
  prompt: string
  imageKey: string
  imageUrl: string
  isEnabled?: boolean
  isDefault?: boolean
  sortOrder?: number
}

export interface AdminArtStyleUpdatePayload {
  label?: string
  prompt?: string
  imageKey?: string
  imageUrl?: string
  isEnabled?: boolean
  isDefault?: boolean
  sortOrder?: number
}

export function fetchArtStyles() {
  return unwrap<{ items: ArtStyleItem[] }>(http.get('/art-styles'))
}

export function listAdminArtStyles(
  params: {
    keyword?: string
    status?: 'all' | 'enabled' | 'disabled'
    limit?: number
    offset?: number
  } = {},
) {
  return unwrap<{ items: AdminArtStyleItem[]; total: number }>(
    http.get('/admin/art-styles', { params }),
  )
}

export function requestArtStyleUploadPolicy(body: {
  fileName: string
  mimeType: string
  size: number
  code?: string
}) {
  return unwrap<OssUploadPolicyOut>(http.post('/admin/art-styles/upload-policy', body))
}

export function uploadArtStyleImageToOss(
  rawFile: File,
  code?: string,
): Promise<{ key: string; url: string; size: number; mimeType: string }> {
  return uploadFileWithOssPolicy({
    file: rawFile,
    compress: true,
    requestPolicy: (meta) =>
      requestArtStyleUploadPolicy({
        ...meta,
        code: code?.trim() || undefined,
      }),
  })
}

export function createAdminArtStyle(body: AdminArtStyleCreatePayload) {
  return unwrap<AdminArtStyleItem>(http.post('/admin/art-styles', body))
}

export function updateAdminArtStyle(id: number, body: AdminArtStyleUpdatePayload) {
  return unwrap<AdminArtStyleItem>(http.patch(`/admin/art-styles/${id}`, body))
}

export function deleteAdminArtStyle(id: number) {
  return unwrap<{ id: number; deleted: boolean }>(http.delete(`/admin/art-styles/${id}`))
}

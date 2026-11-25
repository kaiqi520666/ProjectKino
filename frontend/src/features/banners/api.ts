import { http, unwrap } from '@/lib/http'
import { uploadFileWithOssPolicy, type OssUploadPolicyOut } from '@/lib/oss-upload'

export interface PromoBannerItem {
  id: number
  title: string
  imageUrl: string
  linkUrl: string
  isEnabled: boolean
  sortOrder: number
}

export interface AdminPromoBannerItem extends PromoBannerItem {
  imageKey: string
  createdAt: string
  updatedAt: string
}

export interface AdminBannerCreatePayload {
  title: string
  imageKey: string
  imageUrl: string
  linkUrl?: string
  isEnabled?: boolean
  sortOrder?: number
}

export interface AdminBannerUpdatePayload {
  title?: string
  imageKey?: string
  imageUrl?: string
  linkUrl?: string
  isEnabled?: boolean
  sortOrder?: number
}

export interface WorkspaceEntryImages {
  studio: string
  canvas: string
}

export function fetchPromoBanners() {
  return unwrap<{ items: PromoBannerItem[]; entryImages?: WorkspaceEntryImages }>(http.get('/banners'))
}

export function listAdminBanners(
  params: {
    keyword?: string
    status?: 'all' | 'enabled' | 'disabled'
    limit?: number
    offset?: number
  } = {},
) {
  return unwrap<{ items: AdminPromoBannerItem[]; total: number }>(
    http.get('/admin/banners', { params }),
  )
}

export function requestBannerUploadPolicy(body: {
  fileName: string
  mimeType: string
  size: number
}) {
  return unwrap<OssUploadPolicyOut>(http.post('/admin/banners/upload-policy', body))
}

export function uploadBannerImageToOss(
  rawFile: File,
): Promise<{ key: string; url: string; size: number; mimeType: string }> {
  return uploadFileWithOssPolicy({
    file: rawFile,
    compress: {
      maxWidth: 1680,
      maxHeight: 720,
      quality: 0.86,
    },
    requestPolicy: requestBannerUploadPolicy,
  })
}

export function createAdminBanner(body: AdminBannerCreatePayload) {
  return unwrap<AdminPromoBannerItem>(http.post('/admin/banners', body))
}

export function updateAdminBanner(id: number, body: AdminBannerUpdatePayload) {
  return unwrap<AdminPromoBannerItem>(http.patch(`/admin/banners/${id}`, body))
}

export function deleteAdminBanner(id: number) {
  return unwrap<{ id: number; deleted: boolean }>(http.delete(`/admin/banners/${id}`))
}

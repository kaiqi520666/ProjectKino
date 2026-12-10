import { http, unwrap } from './http'
import {
  buildCanvasDownloadBaseName,
  buildDownloadFilename,
  formatDownloadTimestamp,
  needsOssSignedDownload,
  resolveMediaDownload,
  sanitizeDownloadSegment,
  stripMediaExtension,
  type BuildDownloadFilenameOptions,
  type CanvasDownloadBaseNameInput,
  type OssDownloadUrlOut,
  type ResolvedMediaDownload,
} from './media-download-core'

export {
  buildCanvasDownloadBaseName,
  buildDownloadFilename,
  formatDownloadTimestamp,
  needsOssSignedDownload,
  resolveMediaDownload,
  sanitizeDownloadSegment,
  stripMediaExtension,
}
export type {
  BuildDownloadFilenameOptions,
  CanvasDownloadBaseNameInput,
  OssDownloadUrlOut,
  ResolvedMediaDownload,
}

export function requestOssDownloadUrl(body: {
  url: string
  fileName?: string
}): Promise<OssDownloadUrlOut> {
  return unwrap<OssDownloadUrlOut>(http.post('/uploads/download-url', body))
}

export function triggerBrowserDownload(target: ResolvedMediaDownload): void {
  if (!target.href) return
  const link = document.createElement('a')
  link.href = target.href
  if (!target.nativeAttachment && target.fileName) {
    link.download = target.fileName
  }
  if (target.openInNewTab) {
    link.target = '_blank'
    link.rel = 'noopener noreferrer'
  }
  link.style.display = 'none'
  document.body.appendChild(link)
  link.click()
  link.remove()
}

export async function downloadMediaUrl(url: string, fileName?: string): Promise<void> {
  const target = await resolveMediaDownload(url, fileName, requestOssDownloadUrl)
  triggerBrowserDownload(target)
}

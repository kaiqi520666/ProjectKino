import { http, unwrap } from './http'
import { uploadFileWithOssPolicy, type OssUploadPolicyOut } from './oss-upload'

export function requestOssUploadPolicy(
  body: {
    kind: 'image' | 'video' | 'audio'
    fileName: string
    mimeType: string
    size: number
  },
  signal?: AbortSignal,
) {
  return unwrap<OssUploadPolicyOut>(http.post('/uploads/oss-policy', body, { signal }))
}

export async function uploadFileToOss(
  file: File,
  kind: 'image' | 'video' | 'audio' = 'image',
  options?: { signal?: AbortSignal },
): Promise<{ key: string; url: string }> {
  const defaultExt = kind === 'image' ? 'png' : kind === 'audio' ? 'mp3' : 'mp4'
  const defaultMime = kind === 'image' ? 'image/png' : kind === 'audio' ? 'audio/mpeg' : 'video/mp4'
  const uploaded = await uploadFileWithOssPolicy({
    file,
    defaultFileName: `upload.${defaultExt}`,
    defaultMimeType: defaultMime,
    timeoutMs: kind === 'video' ? 180_000 : 60_000,
    signal: options?.signal,
    requestPolicy: (meta, signal) =>
      requestOssUploadPolicy(
        {
          kind,
          ...meta,
        },
        signal,
      ),
  })
  return { key: uploaded.key, url: uploaded.url }
}

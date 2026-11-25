import axios from 'axios'

import { convertImageFileToWebp } from '../features/art-styles/webp-compress.ts'

export type WebpCompressOptions = NonNullable<Parameters<typeof convertImageFileToWebp>[1]>

export interface OssUploadPolicyOut {
  host: string
  key: string
  url: string
  fields: Record<string, string>
  expiresAt: string
}

export interface OssUploadFileMeta {
  fileName: string
  mimeType: string
  size: number
}

export interface OssUploadResult {
  key: string
  url: string
  size: number
  mimeType: string
}

export interface UploadToOssOptions {
  file: File
  requestPolicy: (meta: OssUploadFileMeta) => Promise<OssUploadPolicyOut>
  defaultFileName?: string
  defaultMimeType?: string
  compress?: WebpCompressOptions | true | false
  timeoutMs?: number
  postForm?: (host: string, form: FormData, timeoutMs: number) => Promise<void>
}

export function buildOssUploadFormData(policy: OssUploadPolicyOut, file: File): FormData {
  const form = new FormData()
  for (const [key, value] of Object.entries(policy.fields)) {
    form.append(key, value)
  }
  // OSS POST 表单要求 file 字段必须位于最后一个字段。
  form.append('file', file)
  return form
}

async function defaultPostForm(host: string, form: FormData, timeoutMs: number): Promise<void> {
  await axios.post(host, form, { timeout: timeoutMs })
}

export async function uploadFileWithOssPolicy(options: UploadToOssOptions): Promise<OssUploadResult> {
  const {
    requestPolicy,
    defaultFileName = 'upload.bin',
    defaultMimeType = 'application/octet-stream',
    compress = false,
    timeoutMs = 60_000,
    postForm = defaultPostForm,
  } = options

  const preparedFile =
    compress === false
      ? options.file
      : await convertImageFileToWebp(options.file, compress === true ? undefined : compress)

  const fileName = preparedFile.name || defaultFileName
  const mimeType = preparedFile.type || (compress !== false ? 'image/webp' : defaultMimeType)
  const policy = await requestPolicy({
    fileName,
    mimeType,
    size: preparedFile.size,
  })

  const form = buildOssUploadFormData(policy, preparedFile)
  await postForm(policy.host, form, timeoutMs)

  return {
    key: policy.key,
    url: policy.url,
    size: preparedFile.size,
    mimeType,
  }
}

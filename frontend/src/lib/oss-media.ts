export type OssImagePreset = 'thumb' | 'card' | 'stage' | 'original'
export type OssVideoSnapshotPreset = 'thumb' | 'card' | 'poster'

const IMAGE_PRESET_PROCESS: Record<Exclude<OssImagePreset, 'original'>, string> = {
  thumb: 'image/resize,w_320,m_lfit/format,webp/quality,q_78',
  card: 'image/resize,w_640,m_lfit/format,webp/quality,q_80',
  stage: 'image/resize,w_1280,m_lfit/format,webp/quality,q_85',
}

const VIDEO_SNAPSHOT_WIDTH: Record<OssVideoSnapshotPreset, number> = {
  thumb: 320,
  card: 640,
  poster: 960,
}

const SIGNED_OR_PROCESSED_PARAMS = [
  'x-oss-process',
  'OSSAccessKeyId',
  'Signature',
  'x-oss-signature',
  'x-oss-credential',
  'Expires',
]

function parseOssCandidate(rawUrl?: string | null): URL | null {
  const trimmed = rawUrl?.trim()
  if (!trimmed) return null
  if (
    trimmed.startsWith('blob:')
    || trimmed.startsWith('data:')
    || trimmed.startsWith('/')
  ) {
    return null
  }

  let parsed: URL
  try {
    parsed = new URL(trimmed)
  } catch {
    return null
  }

  if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
    return null
  }

  const host = parsed.hostname.toLowerCase()
  if (host === 'localhost' || host === '127.0.0.1' || host === '::1') {
    return null
  }

  const isOssHost =
    host === 'image.nodepass.net'
    || host.endsWith('.aliyuncs.com')
    || parsed.pathname.startsWith('/framedrama/')

  if (!isOssHost) {
    return null
  }

  for (const key of SIGNED_OR_PROCESSED_PARAMS) {
    if (parsed.searchParams.has(key)) {
      return null
    }
  }

  return parsed
}

function appendOssProcess(parsed: URL, process: string): string {
  parsed.hash = ''
  const base = parsed.toString()
  const sep = base.includes('?') ? '&' : '?'
  return `${base}${sep}x-oss-process=${process}`
}

export function isOssMediaUrl(rawUrl?: string | null): boolean {
  return parseOssCandidate(rawUrl) !== null
}

/**
 * Derive an Aliyun OSS WebP resized preview URL for display-only image surfaces.
 * Always keeps original URL untouched for `preset === 'original'`, non-OSS URLs,
 * signed URLs, SVG/GIF assets, and local/blob/data URLs.
 */
export function ossImageUrl(
  rawUrl?: string | null,
  preset: OssImagePreset = 'card',
): string {
  const trimmed = rawUrl?.trim() ?? ''
  if (!trimmed || preset === 'original') return trimmed

  const parsed = parseOssCandidate(trimmed)
  if (!parsed) return trimmed

  if (/\.(svg|gif)$/i.test(parsed.pathname)) {
    return trimmed
  }

  return appendOssProcess(parsed, IMAGE_PRESET_PROCESS[preset])
}

/**
 * Derive an Aliyun OSS video snapshot JPEG URL for thumbnail / poster previews.
 * Returns empty string when the URL is not a processable OSS video URL so callers
 * can cleanly fall back to a placeholder or local `<video>` (e.g. `blob:` preview).
 */
export function ossVideoSnapshotUrl(
  rawUrl?: string | null,
  preset: OssVideoSnapshotPreset = 'card',
): string {
  const parsed = parseOssCandidate(rawUrl)
  if (!parsed) return ''

  const width = VIDEO_SNAPSHOT_WIDTH[preset]
  return appendOssProcess(parsed, `video/snapshot,t_100,f_jpg,w_${width},h_0,m_fast`)
}

/**
 * Graceful `<img>` error handler: if an OSS processed URL fails, fall back once to
 * the original unprocessed URL so images never break on unexpected OSS errors.
 */
export function fallbackImgToOriginal(event: Event, originalUrl?: string | null): void {
  const target = event.currentTarget as HTMLImageElement | null
  const cleanOriginal = originalUrl?.trim()
  if (!target || !cleanOriginal) return
  if (target.dataset.ossFallback === '1') return
  if (target.currentSrc === cleanOriginal || target.src === cleanOriginal) return
  target.dataset.ossFallback = '1'
  target.src = cleanOriginal
}

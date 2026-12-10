const KNOWN_MEDIA_EXTENSION_RE =
  /\.(png|jpe?g|webp|gif|bmp|avif|svg|mp4|mov|webm|m4v|mkv|mp3|wav|m4a|ogg|aac|flac|md|txt)$/iu

const GENERIC_CANVAS_NODE_TITLES = new Set([
  '图片',
  '视频',
  '音频',
  '文本',
  '图片生成',
  '视频生成',
  '文本生成',
  '图片节点',
  '视频节点',
  '音频节点',
  '文本节点',
  '未命名节点',
])

export function stripMediaExtension(name: string): string {
  const trimmed = name.trim()
  if (!trimmed) return ''
  return trimmed.replace(KNOWN_MEDIA_EXTENSION_RE, '').trim()
}

export function sanitizeDownloadSegment(raw: string, maxLen = 28): string {
  const withoutExt = stripMediaExtension(raw)
  if (!withoutExt) return ''
  const cleaned = withoutExt
    .replace(/[:：]/gu, '-')
    .replace(/[\\/*?"<>|\r\n\t]+/gu, '_')
    .replace(/[\s·•・]+/gu, '_')
    .replace(/_*-+_*/gu, '-')
    .replace(/_+/gu, '_')
    .replace(/-+/gu, '-')
    .replace(/^[._-]+|[._-]+$/gu, '')
  if (!cleaned) return ''
  const chars = Array.from(cleaned)
  if (chars.length <= maxLen) return cleaned
  return chars.slice(0, maxLen).join('').replace(/[._-]+$/u, '')
}

export function formatDownloadTimestamp(dateInput?: Date | string | number | null): string {
  let date: Date
  if (dateInput instanceof Date) {
    date = dateInput
  } else if (typeof dateInput === 'string' || typeof dateInput === 'number') {
    const parsed = new Date(dateInput)
    date = Number.isNaN(parsed.getTime()) ? new Date() : parsed
  } else {
    date = new Date()
  }
  const pad = (n: number) => String(n).padStart(2, '0')
  const month = pad(date.getMonth() + 1)
  const day = pad(date.getDate())
  const hours = pad(date.getHours())
  const minutes = pad(date.getMinutes())
  const seconds = pad(date.getSeconds())
  return `${month}${day}-${hours}${minutes}${seconds}`
}

export interface BuildDownloadFilenameOptions {
  fallback?: string
  timestamp?: Date | string | number | null | false
  maxStemLength?: number
  extension?: string
}

export function buildDownloadFilename(
  parts: ReadonlyArray<string | null | undefined>,
  options: BuildDownloadFilenameOptions = {},
): string {
  const maxStemLength = options.maxStemLength ?? 48
  const cleanedParts: string[] = []
  for (const part of parts) {
    if (!part) continue
    const segment = sanitizeDownloadSegment(part)
    if (!segment) continue
    if (cleanedParts[cleanedParts.length - 1] === segment) continue
    cleanedParts.push(segment)
  }

  let stem = cleanedParts.join('_')
  const stemChars = Array.from(stem)
  if (stemChars.length > maxStemLength) {
    stem = stemChars.slice(0, maxStemLength).join('').replace(/[._-]+$/u, '')
  }
  if (!stem) {
    stem = sanitizeDownloadSegment(options.fallback ?? 'download') || 'download'
  }

  const withTime =
    options.timestamp === false
      ? stem
      : `${stem}_${formatDownloadTimestamp(options.timestamp)}`

  const ext = options.extension?.trim().replace(/^\.+/u, '').toLowerCase()
  return ext ? `${withTime}.${ext}` : withTime
}

function extractPromptSnippet(prompt?: string | null, maxLen = 14): string {
  if (!prompt?.trim()) return ''
  const stripped = prompt
    .replace(/@\[[^\]]*\]/gu, ' ')
    .replace(/[#>*`~[\]()（）【】]/gu, ' ')
    .replace(/\s+/gu, ' ')
    .trim()
  return sanitizeDownloadSegment(stripped, maxLen)
}

export interface CanvasDownloadBaseNameInput {
  canvasName?: string | null
  nodeTitle?: string | null
  prompt?: string | null
  mediaName?: string | null
  isGenerated?: boolean
  kindLabel?: string | null
  extraGenericTitles?: readonly string[]
}

export function buildCanvasDownloadBaseName(input: CanvasDownloadBaseNameInput): string {
  const genericTitles = new Set(GENERIC_CANVAS_NODE_TITLES)
  for (const item of input.extraGenericTitles ?? []) {
    if (item.trim()) genericTitles.add(item.trim())
  }

  const rawTitle = input.nodeTitle?.trim() ?? ''
  if (rawTitle && !genericTitles.has(rawTitle)) {
    const cleanTitle = sanitizeDownloadSegment(rawTitle, 36)
    if (cleanTitle) return cleanTitle
  }

  const cleanCanvas = sanitizeDownloadSegment(input.canvasName ?? '', 20)
  const cleanMediaStem = !input.isGenerated
    ? sanitizeDownloadSegment(input.mediaName ?? '', 24)
    : ''
  if (cleanMediaStem && cleanMediaStem.toLowerCase() !== 'generated') {
    if (!cleanCanvas || cleanMediaStem.startsWith(cleanCanvas)) {
      return cleanMediaStem
    }
    return `${cleanCanvas}_${cleanMediaStem}`
  }

  const promptSnippet = extractPromptSnippet(input.prompt, 14)
  if (promptSnippet) {
    return cleanCanvas ? `${cleanCanvas}_${promptSnippet}` : promptSnippet
  }

  const fallbackKind = sanitizeDownloadSegment(input.kindLabel ?? '画布素材', 12) || '画布素材'
  return cleanCanvas ? `${cleanCanvas}_${fallbackKind}` : fallbackKind
}

function inferExtensionFromUrl(rawUrl: string): string {
  const dataMatch = rawUrl.match(/^data:(?:image|video|audio)\/([a-z0-9.+-]+);/iu)
  if (dataMatch?.[1]) {
    const subtype = dataMatch[1].toLowerCase()
    if (subtype === 'jpeg') return 'jpg'
    if (subtype === 'svg+xml') return 'svg'
    if (subtype === 'quicktime') return 'mov'
    if (subtype === 'mpeg') return 'mp3'
    if (/^[a-z0-9]{1,8}$/u.test(subtype)) return subtype
  }
  const pathPart = rawUrl.split(/[?#]/u)[0] ?? ''
  const extMatch = pathPart.match(/\.([a-z0-9]{1,8})$/iu)
  if (extMatch?.[1]) {
    const ext = extMatch[1].toLowerCase()
    return ext === 'jpeg' ? 'jpg' : ext
  }
  return ''
}

function ensureLocalExtension(fileName: string | undefined, rawUrl: string): string | undefined {
  if (!fileName) return undefined
  if (/\.[a-z0-9]{1,8}$/iu.test(fileName)) return fileName
  const inferred = inferExtensionFromUrl(rawUrl)
  return inferred ? `${fileName}.${inferred}` : fileName
}

export interface OssDownloadUrlOut {
  url: string
  fileName: string
  signed: boolean
}

export interface ResolvedMediaDownload {
  href: string
  fileName?: string
  openInNewTab: boolean
  nativeAttachment: boolean
}

export type RequestOssDownloadUrlFn = (body: {
  url: string
  fileName?: string
}) => Promise<OssDownloadUrlOut>

function parseHttpUrl(rawUrl?: string | null): URL | null {
  const trimmed = rawUrl?.trim()
  if (!trimmed) return null
  if (
    trimmed.startsWith('blob:')
    || trimmed.startsWith('data:')
    || trimmed.startsWith('/')
  ) {
    return null
  }
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null
    return parsed
  } catch {
    return null
  }
}

function isAlreadySignedAttachment(parsed: URL): boolean {
  return (
    parsed.searchParams.has('response-content-disposition')
    && (parsed.searchParams.has('Signature') || parsed.searchParams.has('x-oss-signature'))
  )
}

export function needsOssSignedDownload(rawUrl?: string | null): boolean {
  const parsed = parseHttpUrl(rawUrl)
  if (!parsed) return false

  const host = parsed.hostname.toLowerCase()
  if (host === 'localhost' || host === '127.0.0.1' || host === '::1') {
    return false
  }

  const isOssHost =
    host === 'image.nodepass.net'
    || host.endsWith('.aliyuncs.com')
    || parsed.pathname.startsWith('/framedrama/')

  if (!isOssHost) return false
  if (isAlreadySignedAttachment(parsed)) return false
  return true
}

export async function resolveMediaDownload(
  rawUrl: string,
  fileName: string | undefined,
  requestSignedUrl: RequestOssDownloadUrlFn,
): Promise<ResolvedMediaDownload> {
  const trimmed = rawUrl.trim()
  const cleanedName = fileName?.trim() || undefined
  if (!trimmed) {
    return {
      href: '',
      fileName: cleanedName,
      openInNewTab: false,
      nativeAttachment: false,
    }
  }

  if (
    trimmed.startsWith('blob:')
    || trimmed.startsWith('data:')
    || trimmed.startsWith('/')
  ) {
    return {
      href: trimmed,
      fileName: ensureLocalExtension(cleanedName, trimmed),
      openInNewTab: false,
      nativeAttachment: false,
    }
  }

  const parsed = parseHttpUrl(trimmed)
  if (parsed && isAlreadySignedAttachment(parsed)) {
    return {
      href: trimmed,
      fileName: cleanedName,
      openInNewTab: false,
      nativeAttachment: true,
    }
  }

  if (needsOssSignedDownload(trimmed)) {
    try {
      const signed = await requestSignedUrl({
        url: trimmed,
        fileName: cleanedName,
      })
      if (signed.signed && signed.url) {
        return {
          href: signed.url,
          fileName: signed.fileName || cleanedName,
          openInNewTab: false,
          nativeAttachment: true,
        }
      }
      return {
        href: signed.url || trimmed,
        fileName: signed.fileName || cleanedName,
        openInNewTab: true,
        nativeAttachment: false,
      }
    } catch {
      return {
        href: trimmed,
        fileName: cleanedName,
        openInNewTab: true,
        nativeAttachment: false,
      }
    }
  }

  return {
    href: trimmed,
    fileName: cleanedName,
    openInNewTab: true,
    nativeAttachment: false,
  }
}

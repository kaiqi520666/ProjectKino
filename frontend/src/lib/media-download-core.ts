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
      fileName: cleanedName,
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

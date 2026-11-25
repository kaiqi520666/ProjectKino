import DOMPurify from 'dompurify'

let markedModulePromise: Promise<typeof import('marked')> | null = null
let cachedMarked: (typeof import('marked'))['marked'] | null = null
let linkHookRegistered = false

function ensureExternalLinkHook() {
  if (linkHookRegistered || typeof window === 'undefined') return
  linkHookRegistered = true
  DOMPurify.addHook('afterSanitizeAttributes', (node) => {
    if (node.tagName === 'A') {
      const href = node.getAttribute('href') ?? ''
      if (href.startsWith('http://') || href.startsWith('https://')) {
        node.setAttribute('target', '_blank')
        node.setAttribute('rel', 'noopener noreferrer')
      }
    }
  })
}

async function loadMarked() {
  if (cachedMarked) return cachedMarked
  markedModulePromise ??= import('marked')
  const mod = await markedModulePromise
  cachedMarked = mod.marked
  return cachedMarked
}

export interface RenderMarkdownOptions {
  allowedTags?: string[]
  allowedAttr?: string[]
}

export async function renderSanitizedMarkdown(
  raw: string,
  options?: RenderMarkdownOptions,
): Promise<string> {
  const text = (raw ?? '').trim()
  if (!text) return ''
  ensureExternalLinkHook()
  const marked = await loadMarked()
  const parsed = marked.parse(text, { async: false, gfm: true, breaks: true })
  const html = typeof parsed === 'string' ? parsed : ''
  if (options?.allowedTags) {
    return DOMPurify.sanitize(html, {
      ALLOWED_TAGS: options.allowedTags,
      ALLOWED_ATTR: options.allowedAttr ?? [],
    })
  }
  return DOMPurify.sanitize(html)
}

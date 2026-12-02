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

export const DEFAULT_ALLOWED_TAGS = [
  'p',
  'br',
  'strong',
  'b',
  'em',
  'i',
  'del',
  's',
  'code',
  'pre',
  'blockquote',
  'ul',
  'ol',
  'li',
  'h1',
  'h2',
  'h3',
  'h4',
  'h5',
  'h6',
  'hr',
  'a',
  'table',
  'thead',
  'tbody',
  'tr',
  'th',
  'td',
  'img',
  'span',
]

export const DEFAULT_ALLOWED_ATTR = ['href', 'title', 'target', 'rel', 'src', 'alt', 'class']

export interface RenderMarkdownOptions {
  allowedTags?: string[]
  allowedAttr?: string[]
}

function parseAndSanitize(
  markedInstance: (typeof import('marked'))['marked'],
  text: string,
  options?: RenderMarkdownOptions,
): string {
  ensureExternalLinkHook()
  const parsed = markedInstance.parse(text, { async: false, gfm: true, breaks: true })
  const html = typeof parsed === 'string' ? parsed : ''
  return DOMPurify.sanitize(html, {
    ALLOWED_TAGS: options?.allowedTags ?? DEFAULT_ALLOWED_TAGS,
    ALLOWED_ATTR: options?.allowedTags ? (options.allowedAttr ?? []) : (options?.allowedAttr ?? DEFAULT_ALLOWED_ATTR),
    ALLOW_DATA_ATTR: false,
  })
}

/**
 * 同步快路径：当 marked 分包已缓存时立即返回消毒后的 HTML（避免非首次渲染空白闪动）；
 * 若尚未加载则返回 null，由调用方回退到异步 renderSanitizedMarkdown。
 */
export function renderSanitizedMarkdownSync(
  raw: string,
  options?: RenderMarkdownOptions,
): string | null {
  const text = (raw ?? '').trim()
  if (!text) return ''
  if (!cachedMarked) return null
  return parseAndSanitize(cachedMarked, text, options)
}

export async function renderSanitizedMarkdown(
  raw: string,
  options?: RenderMarkdownOptions,
): Promise<string> {
  const text = (raw ?? '').trim()
  if (!text) return ''
  const markedInstance = await loadMarked()
  return parseAndSanitize(markedInstance, text, options)
}

import axios from 'axios'

export function formatDateTime(iso?: string | null): string {
  if (!iso) return '-'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  const hh = String(date.getHours()).padStart(2, '0')
  const mm = String(date.getMinutes()).padStart(2, '0')
  const ss = String(date.getSeconds()).padStart(2, '0')
  return `${y}-${m}-${d} ${hh}:${mm}:${ss}`
}

export function formatElapsedSeconds(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds))
  const minutes = Math.floor(safe / 60)
  const seconds = safe % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}

export function formatCredits(value?: string | number | null): string {
  if (value === null || value === undefined || value === '') return '0'
  const num = Number(value)
  if (!Number.isFinite(num)) return String(value)
  return num.toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 2 })
}

export function formatSignedCredits(value?: string | number | null): string {
  if (value === null || value === undefined || value === '') return '0'
  const num = Number(value)
  if (!Number.isFinite(num)) return String(value)
  if (num > 0) return `+${formatCredits(num)}`
  return formatCredits(num)
}

export function formatCompactCount(value: unknown): string {
  const num = Number(value)
  if (!Number.isFinite(num)) return String(value)
  if (Math.abs(num) >= 1_000_000) return `${(num / 1_000_000).toFixed(2).replace(/\.?0+$/, '')}M`
  if (Math.abs(num) >= 1_000) return `${(num / 1_000).toFixed(1).replace(/\.0$/, '')}k`
  return String(Math.round(num))
}

export function formatTokenUsage(
  usage?: Record<string, unknown> | null,
  options?: { includeModel?: boolean },
): string {
  if (!usage || typeof usage !== 'object') return ''
  const parts: string[] = []
  const input = usage.inputTokens ?? usage.input_tokens ?? usage.prompt_tokens
  const output = usage.outputTokens ?? usage.output_tokens ?? usage.completion_tokens
  const cacheHit = usage.cacheReadTokens ?? usage.cache_hit_tokens ?? usage.cache_read_tokens
  if (options?.includeModel) {
    const model = usage.modelId ?? usage.model
    if (model) parts.push(String(model))
  }
  if (input !== undefined && input !== null) parts.push(`输入 ${formatCompactCount(input)}`)
  if (cacheHit !== undefined && cacheHit !== null && Number(cacheHit) > 0) {
    parts.push(`缓存命中 ${formatCompactCount(cacheHit)}`)
  }
  if (output !== undefined && output !== null) parts.push(`输出 ${formatCompactCount(output)}`)
  return parts.join(' · ')
}

const RUNTIME_ERROR_NAMES = new Set([
  'TypeError',
  'ReferenceError',
  'SyntaxError',
  'RangeError',
  'URIError',
  'EvalError',
  'DOMException',
])

function fallbackForHttpStatus(status: number | undefined, fallback: string): string {
  if (status === 401) return '登录状态已失效，请重新登录'
  if (status === 403) return '无权执行此操作'
  if (status === 404) return '请求的资源不存在'
  if (status === 429) return '请求过于频繁，请稍后重试'
  if (status !== undefined && status >= 500) return '服务暂时不可用，请稍后重试'
  return fallback
}

export function extractErrorMessage(err: unknown, fallback = '操作失败，请稍后重试'): string {
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as { message?: unknown; detail?: unknown } | undefined
    if (typeof data?.message === 'string' && data.message.trim()) return data.message.trim()
    if (typeof data?.detail === 'string' && data.detail.trim()) return data.detail.trim()
    if (err.code === 'ECONNABORTED') return '请求超时，请稍后重试'
    if (!err.response) return '网络连接异常，请稍后重试'
    return fallbackForHttpStatus(err.response.status, fallback)
  }
  if (err && typeof err === 'object' && 'response' in err) {
    const resp = (err as { response?: { status?: number; data?: { message?: unknown; detail?: unknown } } }).response
    const data = resp?.data
    if (typeof data?.message === 'string' && data.message.trim()) return data.message.trim()
    if (typeof data?.detail === 'string' && data.detail.trim()) return data.detail.trim()
    if (resp?.status !== undefined) return fallbackForHttpStatus(resp.status, fallback)
  }
  if (err instanceof Error) {
    if (RUNTIME_ERROR_NAMES.has(err.name)) return fallback
    const msg = err.message.trim()
    if (!msg) return fallback
    if (/^Request failed with status code \d+/i.test(msg)) return fallback
    return msg
  }
  return fallback
}

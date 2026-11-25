export interface JobOut {
  id: string
  projectId?: string | null
  jobType: string
  targetId?: string | null
  status: 'queued' | 'running' | 'polling' | 'succeeded' | 'failed' | 'review'
  stepIndex: number
  stepTotal: number
  stepLabel: string
  progress: number
  resultPayload?: Record<string, unknown> | null
  jobMeta?: Record<string, unknown> | null
  errorCode?: string | null
  errorMessage?: string | null
  usageSummary?: Record<string, unknown> | null
  createdAt: string
  startedAt?: string | null
  finishedAt?: string | null
}

export const TERMINAL_JOB_STATUSES = new Set(['succeeded', 'failed', 'canceled', 'review'])
export const DEFAULT_MAX_POLL_DURATION_MS = 30 * 60 * 1000

const NON_RETRYABLE_CODES = new Set([
  'insufficient_credits',
  'validation_error',
  'assets_required',
  'provider_not_configured',
  'oss_not_configured',
  'duration_exceeds_model_limit',
  'reference_image_missing',
])

export class JobFailureError extends Error {
  code?: string
  retryable: boolean
  status?: JobOut['status']

  constructor(message: string, code?: string, retryable = true, status?: JobOut['status']) {
    super(message)
    this.name = 'JobFailureError'
    this.code = code
    this.retryable = retryable
    this.status = status
  }
}

export class JobWatchAbortedError extends Error {
  constructor(message = '任务监听已取消') {
    super(message)
    this.name = 'JobWatchAbortedError'
  }
}

export function isJobWatchAbortedError(error: unknown): boolean {
  if (error instanceof JobWatchAbortedError) return true
  if (error instanceof DOMException && error.name === 'AbortError') return true
  if (error && typeof error === 'object') {
    const candidate = error as { name?: unknown; code?: unknown }
    if (candidate.name === 'AbortError' || candidate.name === 'CanceledError' || candidate.code === 'ERR_CANCELED') {
      return true
    }
  }
  return false
}

function throwIfAborted(signal?: AbortSignal): void {
  if (signal?.aborted) {
    throw new JobWatchAbortedError()
  }
}

function sleepWithSignal(ms: number, signal?: AbortSignal): Promise<void> {
  if (signal?.aborted) {
    return Promise.reject(new JobWatchAbortedError())
  }
  return new Promise<void>((resolve, reject) => {
    const onAbort = () => {
      clearTimeout(timer)
      reject(new JobWatchAbortedError())
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    signal?.addEventListener('abort', onAbort, { once: true })
  })
}

export function finalizeJob(job: JobOut): JobOut {
  if (job.status === 'succeeded') return job
  const retryable = !job.errorCode || !NON_RETRYABLE_CODES.has(job.errorCode)
  throw new JobFailureError(
    job.errorMessage || '生成任务失败，请稍后重试',
    job.errorCode ?? undefined,
    retryable,
    job.status,
  )
}

/**
 * 从累积的 SSE 文本缓冲中切分完整事件帧（兼容 \n\n 与 \r\n\r\n），解析合法的 JobOut JSON，
 * 忽略注释心跳与损坏片段，并返回尚未闭合的尾部缓冲。
 */
export function consumeSseBuffer(buffer: string): { events: JobOut[]; rest: string } {
  const normalized = buffer.replace(/\r\n/gu, '\n')
  const events: JobOut[] = []
  let rest = normalized
  let splitIdx = rest.indexOf('\n\n')

  while (splitIdx >= 0) {
    const frame = rest.slice(0, splitIdx)
    rest = rest.slice(splitIdx + 2)
    for (const line of frame.split('\n')) {
      if (!line.startsWith('data:')) continue
      const raw = line.slice(5).trim()
      if (!raw) continue
      try {
        events.push(JSON.parse(raw) as JobOut)
      } catch {
        // Ignore malformed keepalive fragments.
      }
    }
    splitIdx = rest.indexOf('\n\n')
  }

  return { events, rest }
}

export interface WatchJobStreamOptions {
  fetchEvents: (signal?: AbortSignal) => Promise<Response>
  fetchJob: (signal?: AbortSignal) => Promise<JobOut>
  onProgress?: (job: JobOut) => void
  pollIntervalMs?: number
  maxPollDurationMs?: number
  signal?: AbortSignal
}

export async function watchJobStream(options: WatchJobStreamOptions): Promise<JobOut> {
  const {
    fetchEvents,
    fetchJob,
    onProgress,
    pollIntervalMs = 2000,
    maxPollDurationMs = DEFAULT_MAX_POLL_DURATION_MS,
    signal,
  } = options

  throwIfAborted(signal)

  try {
    const response = await fetchEvents(signal)
    throwIfAborted(signal)
    if (response.ok && response.body) {
      const reader = response.body.getReader()
      const onAbort = () => {
        void reader.cancel().catch(() => {})
      }
      signal?.addEventListener('abort', onAbort, { once: true })
      const decoder = new TextDecoder()
      let buffer = ''
      let latest: JobOut | undefined

      try {
        while (true) {
          throwIfAborted(signal)
          const { done, value } = await reader.read()
          throwIfAborted(signal)
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const parsed = consumeSseBuffer(buffer)
          buffer = parsed.rest
          for (const job of parsed.events) {
            latest = job
            onProgress?.(job)
            if (TERMINAL_JOB_STATUSES.has(job.status)) {
              await reader.cancel().catch(() => {})
              return finalizeJob(job)
            }
          }
        }
        if (buffer.trim()) {
          const tail = consumeSseBuffer(`${buffer}\n\n`)
          for (const job of tail.events) {
            latest = job
            onProgress?.(job)
            if (TERMINAL_JOB_STATUSES.has(job.status)) {
              return finalizeJob(job)
            }
          }
        }
        if (latest && TERMINAL_JOB_STATUSES.has(latest.status)) {
          return finalizeJob(latest)
        }
      } finally {
        signal?.removeEventListener('abort', onAbort)
      }
    }
  } catch (error) {
    if (signal?.aborted || isJobWatchAbortedError(error)) {
      throw new JobWatchAbortedError()
    }
    if (error instanceof JobFailureError) {
      throw error
    }
    // Fall back to polling if SSE stream is interrupted.
  }

  const pollStartedAt = Date.now()
  while (true) {
    throwIfAborted(signal)
    let job: JobOut
    try {
      job = await fetchJob(signal)
    } catch (error) {
      if (signal?.aborted || isJobWatchAbortedError(error)) {
        throw new JobWatchAbortedError()
      }
      throw error
    }
    throwIfAborted(signal)
    onProgress?.(job)
    if (TERMINAL_JOB_STATUSES.has(job.status)) {
      return finalizeJob(job)
    }
    if (Date.now() - pollStartedAt >= maxPollDurationMs) {
      throw new JobFailureError('任务等待超时，请刷新查看最新状态', 'poll_timeout', true)
    }
    await sleepWithSignal(pollIntervalMs, signal)
  }
}

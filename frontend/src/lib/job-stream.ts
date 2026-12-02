export type JobStatus = 'queued' | 'running' | 'polling' | 'succeeded' | 'failed' | 'review'

export interface JobOut {
  id: string
  projectId?: string | null
  jobType: string
  targetId?: string | null
  status: JobStatus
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

const VALID_JOB_STATUSES = new Set<string>([
  'queued',
  'running',
  'polling',
  'succeeded',
  'failed',
  'review',
])
export const TERMINAL_JOB_STATUSES = new Set<JobStatus>(['succeeded', 'failed', 'review'])
export const DEFAULT_MAX_POLL_DURATION_MS = 30 * 60 * 1000
export const DEFAULT_SSE_FIRST_BYTE_TIMEOUT_MS = 15_000
export const DEFAULT_SSE_IDLE_TIMEOUT_MS = 60_000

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
  const fallbackMessage =
    job.status === 'review'
      ? '任务待平台核对，核实未生成后将自动退还冻结积分'
      : '生成任务失败，请稍后重试'
  throw new JobFailureError(
    job.errorMessage || fallbackMessage,
    job.errorCode ?? undefined,
    retryable,
    job.status,
  )
}

function isValidJobEvent(candidate: unknown): candidate is JobOut {
  if (!candidate || typeof candidate !== 'object' || Array.isArray(candidate)) return false
  const record = candidate as Record<string, unknown>
  return (
    typeof record.id === 'string'
    && record.id.trim().length > 0
    && typeof record.status === 'string'
    && VALID_JOB_STATUSES.has(record.status)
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
        const parsed: unknown = JSON.parse(raw)
        if (isValidJobEvent(parsed)) {
          events.push(parsed)
        }
      } catch {
        // Ignore malformed keepalive fragments.
      }
    }
    splitIdx = rest.indexOf('\n\n')
  }

  return { events, rest }
}

class SseStreamTimeoutError extends Error {
  constructor() {
    super('SSE stream timeout')
    this.name = 'SseStreamTimeoutError'
  }
}

function readChunkWithTimeout(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  timeoutMs: number,
  onTimeout: () => void,
): Promise<ReadableStreamReadResult<Uint8Array>> {
  return new Promise<ReadableStreamReadResult<Uint8Array>>((resolve, reject) => {
    const timer = setTimeout(() => {
      onTimeout()
      reject(new SseStreamTimeoutError())
    }, Math.max(1, timeoutMs))
    reader.read().then(
      (result) => {
        clearTimeout(timer)
        resolve(result)
      },
      (error) => {
        clearTimeout(timer)
        reject(error)
      },
    )
  })
}

export interface WatchJobStreamOptions {
  fetchEvents: (signal?: AbortSignal) => Promise<Response>
  fetchJob: (signal?: AbortSignal) => Promise<JobOut>
  onProgress?: (job: JobOut) => void
  pollIntervalMs?: number
  maxPollDurationMs?: number
  sseFirstByteTimeoutMs?: number
  sseIdleTimeoutMs?: number
  signal?: AbortSignal
}

export async function watchJobStream(options: WatchJobStreamOptions): Promise<JobOut> {
  const {
    fetchEvents,
    fetchJob,
    onProgress,
    pollIntervalMs = 2000,
    maxPollDurationMs = DEFAULT_MAX_POLL_DURATION_MS,
    sseFirstByteTimeoutMs = DEFAULT_SSE_FIRST_BYTE_TIMEOUT_MS,
    sseIdleTimeoutMs = DEFAULT_SSE_IDLE_TIMEOUT_MS,
    signal,
  } = options

  throwIfAborted(signal)
  const watchStartedAt = Date.now()

  const sseController = new AbortController()
  const onExternalAbort = () => sseController.abort()
  signal?.addEventListener('abort', onExternalAbort, { once: true })

  try {
    const connectBudget = Math.min(sseFirstByteTimeoutMs, Math.max(1, maxPollDurationMs))
    const firstByteTimer = setTimeout(() => sseController.abort(), connectBudget)
    let response: Response
    try {
      response = await fetchEvents(sseController.signal)
    } finally {
      clearTimeout(firstByteTimer)
    }
    throwIfAborted(signal)
    if (response.ok && response.body) {
      const reader = response.body.getReader()
      const onSseAbort = () => {
        void reader.cancel().catch(() => {})
      }
      sseController.signal.addEventListener('abort', onSseAbort, { once: true })
      const decoder = new TextDecoder()
      let buffer = ''
      let latest: JobOut | undefined
      let lastEventAt = Date.now()

      try {
        while (true) {
          throwIfAborted(signal)
          const now = Date.now()
          const remaining = maxPollDurationMs - (now - watchStartedAt)
          if (remaining <= 0) {
            throw new JobFailureError('任务等待超时，请刷新查看最新状态', 'poll_timeout', true)
          }
          const idleRemaining = sseIdleTimeoutMs - (now - lastEventAt)
          if (idleRemaining <= 0) {
            sseController.abort()
            throw new SseStreamTimeoutError()
          }
          const { done, value } = await readChunkWithTimeout(
            reader,
            Math.min(idleRemaining, remaining),
            () => sseController.abort(),
          )
          throwIfAborted(signal)
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const parsed = consumeSseBuffer(buffer)
          buffer = parsed.rest
          if (parsed.events.length > 0) {
            lastEventAt = Date.now()
          }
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
        sseController.signal.removeEventListener('abort', onSseAbort)
        void reader.cancel().catch(() => {})
      }
    }
  } catch (error) {
    if (signal?.aborted) {
      throw new JobWatchAbortedError()
    }
    if (error instanceof JobFailureError) {
      throw error
    }
    // Fall back to polling if SSE stream times out or is interrupted.
  } finally {
    signal?.removeEventListener('abort', onExternalAbort)
  }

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
    if (Date.now() - watchStartedAt >= maxPollDurationMs) {
      throw new JobFailureError('任务等待超时，请刷新查看最新状态', 'poll_timeout', true)
    }
    await sleepWithSignal(pollIntervalMs, signal)
  }
}

import { ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import { isJobWatchAbortedError, JobFailureError, watchJob } from '@/lib/jobs'
import { getProjectDetail } from './api'
import type { JobOut, ProjectDetailOut } from './api-types'
import { useStudioStore } from './studio-store'

export interface TrackedJobBaseSnapshot {
  jobId: string
  projectId: string
  status: 'running' | 'failed'
  stepIndex: number
  stepTotal: number
  stepLabel: string
  progress: number
  startedAt: number
  errorMessage?: string
}

export type JobCompletionHandler = (
  detail: ProjectDetailOut,
  finalJob: JobOut,
) => void | Promise<void>

interface CoalescedRefreshState {
  inFlight: boolean
  pending: boolean
}

export interface TrackProjectJobParams<TSnapshot extends TrackedJobBaseSnapshot> {
  key: string
  projectId: string
  job: JobOut
  initialSnapshot: TSnapshot
  onCompleted?: JobCompletionHandler
  onProgress: (current: TSnapshot, updated: JobOut) => { nextSnapshot: TSnapshot; shouldRefresh: boolean }
  onSucceeded: (detail: ProjectDetailOut, finalJob: JobOut) => string | null | undefined
  onFinally?: (aborted: boolean) => void
}

export function resolveJobStartedAt(job: JobOut): number {
  const raw = job.startedAt || job.createdAt
  const parsed = raw ? Date.parse(raw) : Number.NaN
  return Number.isFinite(parsed) ? parsed : Date.now()
}

export function createProjectJobTracker<TSnapshot extends TrackedJobBaseSnapshot>() {
  const jobsByKey = ref<Record<string, TSnapshot>>({})
  const activeControllers = new Map<string, AbortController>()
  const completionHandlers = new Map<string, JobCompletionHandler[]>()
  const projectRefreshMap = new Map<string, CoalescedRefreshState>()

  function getByKey(key: string): TSnapshot | undefined {
    return jobsByKey.value[key]
  }

  function isKeyRunning(key: string): boolean {
    return jobsByKey.value[key]?.status === 'running'
  }

  function isWatchingJob(jobId: string): boolean {
    return activeControllers.has(jobId)
  }

  function dismissByKey(key: string): void {
    const current = jobsByKey.value[key]
    if (!current || current.status === 'running') return
    const next = { ...jobsByKey.value }
    delete next[key]
    jobsByKey.value = next
  }

  function clearByKey(key: string): void {
    const current = jobsByKey.value[key]
    if (!current) return
    const controller = activeControllers.get(current.jobId)
    if (controller) {
      controller.abort()
      activeControllers.delete(current.jobId)
    }
    completionHandlers.delete(current.jobId)
    const next = { ...jobsByKey.value }
    delete next[key]
    jobsByKey.value = next
  }

  function pruneKeys(shouldRemove: (key: string, snap: TSnapshot) => boolean): void {
    let changed = false
    const next = { ...jobsByKey.value }
    for (const [key, snap] of Object.entries(next)) {
      if (shouldRemove(key, snap)) {
        delete next[key]
        changed = true
      }
    }
    if (changed) {
      jobsByKey.value = next
    }
  }

  function clearAll(): void {
    for (const controller of activeControllers.values()) {
      controller.abort()
    }
    activeControllers.clear()
    completionHandlers.clear()
    projectRefreshMap.clear()
    jobsByKey.value = {}
  }

  function scheduleDetailRefresh(projectId: string): void {
    const studio = useStudioStore()
    let state = projectRefreshMap.get(projectId)
    if (!state) {
      state = { inFlight: false, pending: false }
      projectRefreshMap.set(projectId, state)
    }
    if (state.inFlight) {
      state.pending = true
      return
    }
    state.inFlight = true
    const refreshSeq = studio.beginDetailFetch(projectId)
    void getProjectDetail(projectId)
      .then((detail) => {
        studio.hydrateProjectDetail(detail, refreshSeq)
      })
      .catch(() => {
        // 忽略中间态刷新波动，下一次进度推送或终态会重新同步。
      })
      .finally(() => {
        const latest = projectRefreshMap.get(projectId)
        if (!latest) return
        latest.inFlight = false
        if (latest.pending) {
          latest.pending = false
          scheduleDetailRefresh(projectId)
        }
      })
  }

  function track(params: TrackProjectJobParams<TSnapshot>): void {
    const { key, projectId, job, initialSnapshot, onCompleted, onProgress, onSucceeded, onFinally } = params

    const existing = jobsByKey.value[key]
    if (activeControllers.has(job.id) && existing?.jobId === job.id) {
      if (onCompleted) {
        const list = completionHandlers.get(job.id) ?? []
        if (!list.includes(onCompleted)) {
          list.push(onCompleted)
          completionHandlers.set(job.id, list)
        }
      }
      return
    }

    if (onCompleted) {
      completionHandlers.set(job.id, [onCompleted])
    }

    const controller = new AbortController()
    activeControllers.set(job.id, controller)
    jobsByKey.value = { ...jobsByKey.value, [key]: initialSnapshot }

    const studio = useStudioStore()
    const auth = useAuthStore()
    const ui = useUiStore()
    let wasAborted = false

    void watchJob(
      job.id,
      (updated) => {
        const current = jobsByKey.value[key]
        if (!current || current.jobId !== job.id) return

        const { nextSnapshot, shouldRefresh } = onProgress(current, updated)
        jobsByKey.value = { ...jobsByKey.value, [key]: nextSnapshot }
        if (shouldRefresh) {
          scheduleDetailRefresh(projectId)
        }
      },
      { signal: controller.signal },
    )
      .then(async (finalJob) => {
        const detail = await getProjectDetail(projectId, )
        studio.hydrateProjectDetail(detail)

        if (jobsByKey.value[key]?.jobId === job.id) {
          const next = { ...jobsByKey.value }
          delete next[key]
          jobsByKey.value = next
        }

        const handlers = completionHandlers.get(job.id) ?? []
        completionHandlers.delete(job.id)
        for (const handler of handlers) {
          await handler(detail, finalJob)
        }

        const message = onSucceeded(detail, finalJob)
        if (message) {
          ui.notify(message, 'success')
        }
      })
      .catch(async (error: unknown) => {
        completionHandlers.delete(job.id)
        if (controller.signal.aborted || isJobWatchAbortedError(error)) {
          wasAborted = true
          return
        }

        try {
          const detail = await getProjectDetail(projectId)
          studio.hydrateProjectDetail(detail)
        } catch {
          // 忽略拉取异常，保留错误提示。
        }

        const isReview = error instanceof JobFailureError && error.status === 'review'
        const message = apiErrorMessage(error)
        const current = jobsByKey.value[key]
        if (!current || current.jobId === job.id) {
          const failedSnapshot: TSnapshot = Object.assign({}, current ?? initialSnapshot, {
            status: 'failed' as const,
            errorMessage: message,
          })
          jobsByKey.value = {
            ...jobsByKey.value,
            [key]: failedSnapshot,
          }
        }
        ui.notify(message, isReview ? 'info' : 'error')
      })
      .finally(() => {
        if (activeControllers.get(job.id) === controller) {
          activeControllers.delete(job.id)
        }
        if (!wasAborted) {
          void auth.refreshBalance()
        }
        onFinally?.(wasAborted)
      })
  }

  return {
    jobsByKey,
    getByKey,
    isKeyRunning,
    isWatchingJob,
    dismissByKey,
    clearByKey,
    pruneKeys,
    clearAll,
    scheduleDetailRefresh,
    track,
  }
}

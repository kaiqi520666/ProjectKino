import { defineStore } from 'pinia'
import { listProjects } from './api'
import type { JobOut, ProjectDetailOut } from './api-types'
import { createProjectJobTracker, resolveJobStartedAt } from './create-project-job-tracker'
import {
  isScriptJobType,
  parseTargetEpisodeNumber,
  scriptJobSuccessMessage,
  shouldRefreshDetailOnProgress,
  type ScriptJobSnapshot,
} from './script-job-helpers'
import { useStudioStore } from './studio-store'

export interface TrackScriptJobOptions {
  targetEpisodeNumber?: number
  onCompleted?: (detail: ProjectDetailOut) => void | Promise<void>
}

export const useScriptJobStore = defineStore('script-jobs', () => {
  const tracker = createProjectJobTracker<ScriptJobSnapshot>()

  function trackScriptJob(projectId: string, job: JobOut, options: TrackScriptJobOptions = {}) {
    if (!isScriptJobType(job.jobType)) return
    const jobType = job.jobType
    const targetEpisodeNumber = options.targetEpisodeNumber ?? parseTargetEpisodeNumber(job)

    const initialSnapshot: ScriptJobSnapshot = {
      jobId: job.id,
      projectId,
      jobType,
      status: 'running',
      stepIndex: job.stepIndex,
      stepTotal: job.stepTotal,
      stepLabel: job.stepLabel || '正在排队等待后台开始生成',
      progress: Math.max(0, Math.min(100, job.progress || 0)),
      startedAt: resolveJobStartedAt(job),
      ...(targetEpisodeNumber ? { targetEpisodeNumber } : {}),
    }

    let lastLabel = initialSnapshot.stepLabel
    const studio = useStudioStore()

    tracker.track({
      key: projectId,
      projectId,
      job,
      initialSnapshot,
      onCompleted: options.onCompleted ? (detail) => options.onCompleted?.(detail) : undefined,
      onProgress: (current, updated) => {
        const nextLabel = updated.stepLabel || current.stepLabel
        const shouldRefresh = shouldRefreshDetailOnProgress(lastLabel, nextLabel)
        lastLabel = nextLabel
        return {
          shouldRefresh,
          nextSnapshot: {
            ...current,
            status: 'running',
            stepIndex: updated.stepIndex,
            stepTotal: updated.stepTotal,
            stepLabel: nextLabel,
            progress: Math.max(current.progress, Math.min(99, updated.progress || 0)),
            ...(current.targetEpisodeNumber ? { targetEpisodeNumber: current.targetEpisodeNumber } : {}),
          },
        }
      },
      onSucceeded: (detail) =>
        scriptJobSuccessMessage(jobType, detail.name, detail.episodes.length, targetEpisodeNumber),
      onFinally: (aborted) => {
        if (!aborted) {
          void listProjects().then((summaries) => studio.syncProjectSummaries(summaries)).catch(() => {})
        }
      },
    })
  }

  return {
    jobsByProject: tracker.jobsByKey,
    getJob: tracker.getByKey,
    isRunning: tracker.isKeyRunning,
    dismiss: tracker.dismissByKey,
    clearProject: tracker.clearByKey,
    clearAll: tracker.clearAll,
    trackScriptJob,
  }
})

import { defineStore } from 'pinia'
import type { JobOut, ProjectDetailOut } from './api-types'
import { createProjectJobTracker, resolveJobStartedAt } from './create-project-job-tracker'
import {
  episodeStoryboardKey,
  extractStoryboardJobMeta,
  isStoryboardOrComposeJobType,
  shouldRefreshStoryboardOnProgress,
  type EpisodeStoryboardJobSnapshot,
} from './storyboard-job-helpers'

export type { EpisodeStoryboardJobSnapshot } from './storyboard-job-helpers'

export interface TrackStoryboardJobOptions {
  episodeNumber?: number
  onCompleted?: (detail: ProjectDetailOut, finalJob: JobOut) => void | Promise<void>
}

export const useStoryboardJobStore = defineStore('storyboard-jobs', () => {
  const tracker = createProjectJobTracker<EpisodeStoryboardJobSnapshot>()

  function getEpisodeJob(
    projectId: string,
    episodeNumber: number,
  ): EpisodeStoryboardJobSnapshot | undefined {
    return tracker.getByKey(episodeStoryboardKey(projectId, episodeNumber))
  }

  function isEpisodeRunning(projectId: string, episodeNumber: number): boolean {
    return tracker.isKeyRunning(episodeStoryboardKey(projectId, episodeNumber))
  }

  function dismissEpisodeJob(projectId: string, episodeNumber: number) {
    tracker.dismissByKey(episodeStoryboardKey(projectId, episodeNumber))
  }

  function resolveEpisodeNumberForDetail(detail: ProjectDetailOut, job: JobOut): number | undefined {
    const parsed = extractStoryboardJobMeta(job)
    if (parsed.episodeNumber) return parsed.episodeNumber
    if (parsed.clipId) {
      for (const [epKey, clips] of Object.entries(detail.storyboards ?? {})) {
        if (clips.some((clip) => clip.id === parsed.clipId)) {
          const epNumber = Number(epKey)
          if (Number.isInteger(epNumber) && epNumber > 0) return epNumber
        }
      }
    }
    if (job.jobType === 'episode_compose' && job.targetId) {
      const ep = detail.episodes.find((item) => item.id === job.targetId)
      if (ep) return ep.number
    }
    return undefined
  }

  function trackFromProjectDetail(detail: ProjectDetailOut) {
    const activeByKey = new Map<string, JobOut>()
    for (const activeJob of detail.activeJobs ?? []) {
      if (!isStoryboardOrComposeJobType(activeJob.jobType)) continue
      const epNum = resolveEpisodeNumberForDetail(detail, activeJob)
      if (!epNum) continue
      const key = episodeStoryboardKey(detail.id, epNum)
      activeByKey.set(key, activeJob)
      trackStoryboardJob(detail.id, activeJob, { episodeNumber: epNum })
    }

    // 仅清理当前详情页中确认已结束但仍停留在 running 状态的旧快照。
    const prefix = `${detail.id}:ep:`
    tracker.pruneKeys(
      (key, snap) =>
        key.startsWith(prefix)
        && snap.status === 'running'
        && !activeByKey.has(key)
        && !tracker.isWatchingJob(snap.jobId),
    )
  }

  function trackStoryboardJob(
    projectId: string,
    job: JobOut,
    options: TrackStoryboardJobOptions = {},
  ) {
    if (!isStoryboardOrComposeJobType(job.jobType)) return

    const meta = extractStoryboardJobMeta(job)
    const episodeNumber = options.episodeNumber ?? meta.episodeNumber
    if (!episodeNumber) return

    const defaultLabel =
      job.jobType === 'episode_compose'
        ? `第 ${episodeNumber} 集视频合成任务已排队`
        : meta.action === 'clip_regenerate'
          ? '片段分镜重生成已排队'
          : meta.action === 'clip_create'
            ? `第 ${episodeNumber} 集新增片段已排队`
            : `第 ${episodeNumber} 集分镜任务已排队`

    const initialSnapshot: EpisodeStoryboardJobSnapshot = {
      jobId: job.id,
      projectId,
      episodeNumber,
      jobType: job.jobType,
      action: meta.action,
      targetClipId: meta.clipId,
      insertAfterClipId: meta.insertAfterClipId,
      completedBatches: meta.completedBatches,
      totalBatches: meta.totalBatches,
      segmentCount: meta.segmentCount,
      status: 'running',
      stepIndex: job.stepIndex,
      stepTotal: job.stepTotal,
      stepLabel: job.stepLabel || defaultLabel,
      progress: Math.max(0, Math.min(100, job.progress || 0)),
      startedAt: resolveJobStartedAt(job),
    }

    let lastLabel = initialSnapshot.stepLabel
    let lastBatches = initialSnapshot.completedBatches

    tracker.track({
      key: episodeStoryboardKey(projectId, episodeNumber),
      projectId,
      job,
      initialSnapshot,
      onCompleted: options.onCompleted,
      onProgress: (current, updated) => {
        const nextMeta = extractStoryboardJobMeta(updated)
        const nextLabel = updated.stepLabel || current.stepLabel
        const nextBatches = nextMeta.completedBatches ?? current.completedBatches
        const shouldRefresh = shouldRefreshStoryboardOnProgress(
          lastLabel,
          nextLabel,
          lastBatches,
          nextBatches,
        )
        lastLabel = nextLabel
        lastBatches = nextBatches
        return {
          shouldRefresh,
          nextSnapshot: {
            ...current,
            status: 'running',
            completedBatches: nextBatches,
            totalBatches: nextMeta.totalBatches ?? current.totalBatches,
            segmentCount: nextMeta.segmentCount ?? current.segmentCount,
            targetClipId: nextMeta.clipId ?? current.targetClipId,
            stepIndex: updated.stepIndex,
            stepTotal: updated.stepTotal,
            stepLabel: nextLabel,
            progress: Math.max(current.progress, Math.min(99, updated.progress || 0)),
          },
        }
      },
      onSucceeded: (detail) => {
        if (job.jobType === 'episode_compose') {
          return `第 ${episodeNumber} 集成片已合成，可点击播放或下载`
        }
        if (meta.action === 'clip_regenerate') {
          return `第 ${episodeNumber} 集片段分镜已更新，可继续生成视频`
        }
        if (meta.action === 'clip_create') {
          return `第 ${episodeNumber} 集已新增 AI 片段`
        }
        const clipCount = detail.storyboards?.[String(episodeNumber)]?.length ?? 0
        return `第 ${episodeNumber} 集已拆分出 ${clipCount} 个分镜片段`
      },
    })
  }

  return {
    jobsByKey: tracker.jobsByKey,
    getEpisodeJob,
    isEpisodeRunning,
    dismissEpisodeJob,
    clearAll: tracker.clearAll,
    trackFromProjectDetail,
    trackStoryboardJob,
  }
})

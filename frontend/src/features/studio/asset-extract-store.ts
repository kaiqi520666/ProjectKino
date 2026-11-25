import { defineStore } from 'pinia'
import type { JobOut, ProjectDetailOut } from './api-types'
import { createProjectJobTracker, resolveJobStartedAt } from './create-project-job-tracker'

export type AssetExtractMode = 'full' | 'incremental'

export interface AssetExtractJobSnapshot {
  jobId: string
  projectId: string
  mode: AssetExtractMode
  status: 'running' | 'failed'
  stepIndex: number
  stepTotal: number
  stepLabel: string
  progress: number
  startedAt: number
  errorMessage?: string
}

export interface TrackAssetExtractOptions {
  mode?: AssetExtractMode
  onCompleted?: (detail: ProjectDetailOut) => void | Promise<void>
}

export function shouldRefreshAssetsOnProgress(prevLabel: string, nextLabel: string): boolean {
  const cleanNext = nextLabel.trim()
  if (!cleanNext || cleanNext === prevLabel.trim()) return false
  return cleanNext.includes('已保存')
}

export const useAssetExtractStore = defineStore('asset-extract-jobs', () => {
  const tracker = createProjectJobTracker<AssetExtractJobSnapshot>()

  function trackExtractJob(projectId: string, job: JobOut, options: TrackAssetExtractOptions = {}) {
    if (job.jobType !== 'assets_extract') return
    const mode: AssetExtractMode = options.mode ?? 'full'

    const initialSnapshot: AssetExtractJobSnapshot = {
      jobId: job.id,
      projectId,
      mode,
      status: 'running',
      stepIndex: job.stepIndex,
      stepTotal: job.stepTotal,
      stepLabel: job.stepLabel || '正在排队等待后台识别角色、场景与道具',
      progress: Math.max(0, Math.min(100, job.progress || 0)),
      startedAt: resolveJobStartedAt(job),
    }

    let lastLabel = initialSnapshot.stepLabel

    tracker.track({
      key: projectId,
      projectId,
      job,
      initialSnapshot,
      onCompleted: options.onCompleted ? (detail) => options.onCompleted?.(detail) : undefined,
      onProgress: (current, updated) => {
        const nextLabel = updated.stepLabel || current.stepLabel
        const shouldRefresh = shouldRefreshAssetsOnProgress(lastLabel, nextLabel)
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
          },
        }
      },
      onSucceeded: (detail) =>
        mode === 'incremental'
          ? `已完成增量资产补充，当前共 ${detail.assets.length} 项资产`
          : `已识别并生成 ${detail.assets.length} 项项目资产`,
    })
  }

  return {
    jobsByProject: tracker.jobsByKey,
    getJob: tracker.getByKey,
    isRunning: tracker.isKeyRunning,
    dismiss: tracker.dismissByKey,
    clearAll: tracker.clearAll,
    trackExtractJob,
  }
})

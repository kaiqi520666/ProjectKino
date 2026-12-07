import { computed, onMounted, ref, watch, type ComputedRef } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import { createActionIdempotencyTracker } from '@/lib/http'
import { getJob } from '@/lib/jobs'
import {
  getProjectDetail,
  startBatchGenerateClipVideos,
  startGenerateClipVideo,
} from '../api'
import type { ModelCatalogItemOut, ModelCatalogOut } from '../api-types'
import { defaultSegmentDuration } from '../components/drama-creation'
import type { ClipJobAlertInfo } from '../components/EpisodeClipPromptPanel.vue'
import { useBatchJobTracker } from './useBatchJobTracker'
import {
  isClipDurationExceededByModel,
  modelMaxDuration,
  modelMinDuration,
  resolveDefaultVideoModel,
} from '../model-defaults'
import type { StudioProject } from '../studio-project'
import type { StoryboardClip } from '../studio-storyboard'
import { useStudioStore } from '../studio-store'

export interface VideoBatchMeta {
  episodeNumber: number
  modelId: string
  resolution: '480p' | '720p' | '1080p' | '4k'
  ratio?: string
  durationSeconds?: number
}

interface UseEpisodeVideoBatchOptions {
  project: ComputedRef<StudioProject>
  episodeNumber: ComputedRef<number>
  clips: ComputedRef<StoryboardClip[]>
  clip: ComputedRef<StoryboardClip | undefined>
  videoModels: ComputedRef<ModelCatalogItemOut[]>
  ensureModelCatalog: () => Promise<ModelCatalogOut | null>
  isEpisodeActionsLocked: () => boolean
  isCurrentClipLocked: () => boolean
  flushPromptSave: () => Promise<void>
  onAfterBatchSubmitted?: () => void
}

export function useEpisodeVideoBatch(options: UseEpisodeVideoBatchOptions) {
  const auth = useAuthStore()
  const studio = useStudioStore()
  const ui = useUiStore()

  const batchOpen = ref(false)
  const batchInitialIds = ref<string[]>([])
  const idemTracker = createActionIdempotencyTracker()
  const batchSubmitting = ref(false)
  const submittingClipId = ref<string | null>(null)
  const selectedVideoModelId = ref('')
  const selectedResolution = ref<'480p' | '720p' | '1080p' | '4k'>('720p')
  const selectedRatio = ref(options.project.value.creation.settings.ratio || '16:9')
  const selectedDuration = ref(10)
  const dismissedClipJobIds = ref<Set<string>>(new Set())

  const videoModelNames = computed<Record<string, string>>(() => {
    const map: Record<string, string> = {}
    for (const model of options.videoModels.value) map[model.id] = model.displayName
    return map
  })

  const currentVideoModel = computed(
    () =>
      options.videoModels.value.find((m) => m.id === selectedVideoModelId.value)
      ?? options.videoModels.value[0]
      ?? null,
  )

  function syncDefaultVideoModel(force = false) {
    if (!options.videoModels.value.length) return
    const currentValid =
      !force
      && selectedVideoModelId.value
      && options.videoModels.value.some((m) => m.id === selectedVideoModelId.value)
    if (currentValid) return
    const projectCap = options.project.value.creation.settings.maxSegmentDuration ?? defaultSegmentDuration
    const preferred = options.project.value.creation.settings.videoModelId
    const resolved = resolveDefaultVideoModel(options.videoModels.value, projectCap, preferred)
    if (resolved) selectedVideoModelId.value = resolved.id
  }

  onMounted(async () => {
    await options.ensureModelCatalog()
    syncDefaultVideoModel()
  })

  watch(
    () => [
      options.project.value.id,
      options.project.value.creation.settings.videoModelId,
      options.project.value.creation.settings.maxSegmentDuration,
    ] as const,
    () => {
      syncDefaultVideoModel(true)
    },
  )

  watch(
    () => [options.clip.value?.id, options.clip.value?.durationSeconds, currentVideoModel.value?.id] as const,
    ([, dur]) => {
      if (!dur) return
      const minD = modelMinDuration(currentVideoModel.value)
      const maxD = modelMaxDuration(currentVideoModel.value)
      selectedDuration.value = dur > maxD ? dur : Math.max(dur, minD)
    },
    { immediate: true },
  )

  watch(
    () => options.project.value.creation.settings.ratio,
    (ratio) => {
      if (ratio) selectedRatio.value = ratio
    },
  )

  const episodeClipBackendIds = computed(
    () => new Set(options.clips.value.map((c) => c.backendId).filter((id): id is string => Boolean(id))),
  )

  const activeVideoJobsByClipId = computed(() => {
    const map = new Map<string, { id: string; status: string; progress: number; stepLabel: string }>()
    for (const job of options.project.value.activeJobs ?? []) {
      if (job.jobType === 'clip_video' && job.targetId && episodeClipBackendIds.value.has(job.targetId)) {
        map.set(job.targetId, {
          id: job.id,
          status: job.status,
          progress: job.progress,
          stepLabel: job.stepLabel,
        })
      }
    }
    return map
  })

  const activeClipIds = computed(() => {
    const ids = new Set<string>(activeVideoJobsByClipId.value.keys())
    for (const item of options.clips.value) {
      if (item.videoStatus === 'generating' && item.backendId) {
        ids.add(item.backendId)
      }
    }
    return ids
  })

  const hasActiveVideoJobs = computed(() => activeClipIds.value.size > 0)
  const activeClipCount = computed(() => activeClipIds.value.size)

  let pendingDetailSeq = 0
  const {
    tracker: batchTracker,
    summary: batchSummary,
    trackJobs: trackVideoBatchJobs,
    startPolling: startBatchPolling,
    failedReason: failedReasonForClipId,
    dismiss: dismissBatchBanner,
  } = useBatchJobTracker<VideoBatchMeta>({
    jobType: 'clip_video',
    storageKey: () => `${options.project.value.id}:clip_video:${options.episodeNumber.value}`,
    pollIntervalMs: 5000,
    fallbackErrorMessage: '视频生成失败',
    canPoll: () => Boolean(options.project.value.persisted),
    activeCount: activeClipCount,
    hasActiveJobs: hasActiveVideoJobs,
    isInScope: (meta) => meta.episodeNumber === options.episodeNumber.value,
    fetchProjectDetail: () => {
      pendingDetailSeq = studio.beginDetailFetch(options.project.value.id)
      return getProjectDetail(options.project.value.id)
    },
    fetchJob: getJob,
    onDetail: (detail) => {
      studio.hydrateProjectDetail(detail, pendingDetailSeq)
      void auth.refreshBalance()
    },
    isStillRunning: (detail) => {
      const epClips = detail.storyboards[String(options.episodeNumber.value)] ?? []
      const epClipIds = new Set(epClips.map((c) => c.id))
      return (
        (detail.activeJobs ?? []).some(
          (j) => j.jobType === 'clip_video' && j.targetId && epClipIds.has(j.targetId),
        ) || epClips.some((c) => c.videoStatus === 'generating')
      )
    },
    onBatchComplete: ({ okCount, failCount }) => {
      ui.notify(
        failCount > 0
          ? `第 ${options.episodeNumber.value} 集批量生视频结束：成功 ${okCount} 段，失败 ${failCount} 段（失败已自动退还积分）`
          : `第 ${options.episodeNumber.value} 集批量生视频完成：共生成 ${okCount} 段视频`,
        failCount > 0 ? 'info' : 'success',
      )
    },
  })

  function isClipGenerating(item?: StoryboardClip): boolean {
    return Boolean(item?.backendId && activeClipIds.value.has(item.backendId))
  }

  function clipJobProgress(item: StoryboardClip): string {
    if (!item.backendId) return '生成中'
    const job = activeVideoJobsByClipId.value.get(item.backendId)
    if (!job || job.status === 'queued') return '排队中'
    if (job.progress > 0) return `${job.progress}%`
    return '生成中'
  }

  function clipJobAlert(item?: StoryboardClip): ClipJobAlertInfo | null {
    if (!item || isClipGenerating(item)) return null
    const transient = failedReasonForClipId(item.backendId)
    if (transient) {
      return { status: 'failed', message: transient, jobId: item.lastJobId }
    }
    if (item.lastJobStatus === 'review' || item.lastJobStatus === 'failed') {
      if (item.lastJobId && dismissedClipJobIds.value.has(item.lastJobId)) return null
      return {
        status: item.lastJobStatus,
        message:
          item.lastJobError
          || (item.lastJobStatus === 'review'
            ? '状态待系统核对，积分暂冻结'
            : '最近一次生视频失败，请重试'),
        jobId: item.lastJobId,
      }
    }
    return null
  }

  function dismissClipJobAlert(jobId?: string) {
    if (!jobId) return
    const next = new Set(dismissedClipJobIds.value)
    next.add(jobId)
    dismissedClipJobIds.value = next
  }

  function clipFailedReason(item: StoryboardClip): string {
    return clipJobAlert(item)?.message ?? ''
  }

  const estimatedVideoQuote = computed(() => {
    const dur = selectedDuration.value || options.clip.value?.durationSeconds || 10
    const model = currentVideoModel.value
    const price = model?.videoPrices.find((p) => p.ruleKey === selectedResolution.value)
      ?? model?.videoPrices.find((p) => p.ruleKey === 'default')
    if (!price) return null
    const unitPrice = Number(price.creditPrice)
    if (!Number.isFinite(unitPrice)) return null
    const unitVal = Number(unitPrice.toFixed(2))
    const totalVal = Number((price.unit === 'second' ? unitPrice * dur : unitPrice).toFixed(2))
    const hint = price.unit === 'second'
      ? `按秒计费：${unitVal} 积分/秒 × ${dur}s = ${totalVal} 积分`
      : `按条计费：${totalVal} 积分/条`
    return {
      amount: String(totalVal),
      unitHint: price.unit === 'second' ? `${unitVal}/秒` : '',
      hint,
    }
  })

  const durationMismatch = computed(() =>
    isClipDurationExceededByModel(options.clip.value?.durationSeconds, currentVideoModel.value),
  )

  const recommendedLongVideoModel = computed(() => {
    const targetDur = options.clip.value?.durationSeconds ?? 30
    const candidate = resolveDefaultVideoModel(
      options.videoModels.value,
      30,
      options.project.value.creation.settings.videoModelId,
    )
    if (!candidate || modelMaxDuration(candidate) < targetDur) return null
    return candidate
  })

  function switchToLongVideoModel() {
    if (!recommendedLongVideoModel.value) return
    selectedVideoModelId.value = recommendedLongVideoModel.value.id
  }

  async function openBatchDialog(presetIds: string[] = []) {
    if (options.isEpisodeActionsLocked()) return
    if (!options.project.value.persisted) {
      ui.notify('示例项目暂不支持批量生视频', 'info')
      return
    }
    try {
      await options.flushPromptSave()
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
      return
    }
    batchInitialIds.value = presetIds
    batchOpen.value = true
  }

  async function submitBatchClipVideos(payload: {
    clipIds: string[]
    modelId: string
    resolution: '480p' | '720p' | '1080p' | '4k'
    ratio?: string
    durationSeconds?: number
  }) {
    if (batchSubmitting.value) return
    batchSubmitting.value = true
    const batchScope = `batch-vid:${options.project.value.id}:${options.episodeNumber.value}:${payload.clipIds.join(',')}:${payload.modelId}:${payload.resolution}`
    const idempotencyKey = idemTracker.acquire(batchScope)
    try {
      await options.flushPromptSave()
      const res = await startBatchGenerateClipVideos(
        options.project.value.id,
        options.episodeNumber.value,
        payload,
        idempotencyKey,
      )
      idemTracker.release(batchScope)
      batchOpen.value = false
      options.onAfterBatchSubmitted?.()

      trackVideoBatchJobs(res.jobs, {
        episodeNumber: options.episodeNumber.value,
        modelId: payload.modelId,
        resolution: payload.resolution,
        ratio: payload.ratio,
        durationSeconds: payload.durationSeconds,
      })

      const detail = await getProjectDetail(options.project.value.id)
      studio.hydrateProjectDetail(detail)
      void auth.refreshBalance()
      startBatchPolling()

      const skipHint = res.skipped.length ? `，已跳过 ${res.skipped.length} 段` : ''
      ui.notify(
        `已提交 ${res.acceptedCount} 段批量生视频（共 ${res.totalDurationSeconds}s，预冻结 ${Number(Number(res.totalFrozenCredits).toFixed(2))} 积分${skipHint}），后台并发渲染中`,
        'success',
      )
    } catch (error) {
      idemTracker.releaseOnError(batchScope, error)
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      batchSubmitting.value = false
    }
  }

  function retryFailedBatchClips() {
    const tracker = batchTracker.value
    if (!tracker) return
    const ids = Object.keys(tracker.failedById)
    if (!ids.length) return
    void submitBatchClipVideos({
      clipIds: ids,
      modelId: tracker.meta.modelId,
      resolution: tracker.meta.resolution,
      ratio: tracker.meta.ratio,
      durationSeconds: tracker.meta.durationSeconds,
    })
  }

  async function generateClipVideo() {
    const activeClip = options.clip.value
    if (!activeClip || !options.project.value.persisted || !activeClip.backendId) {
      ui.notify('示例项目暂不支持真实视频生成', 'info')
      return
    }
    if (
      options.isEpisodeActionsLocked()
      || options.isCurrentClipLocked()
      || !activeClip.prompt.trim()
      || submittingClipId.value === activeClip.backendId
      || isClipGenerating(activeClip)
    ) {
      return
    }

    if (durationMismatch.value.exceeded) {
      ui.notify(
        `当前片段 ${activeClip.durationSeconds} 秒超出所选模型上限 ${durationMismatch.value.maxDuration} 秒，请先切换支持 30 秒的模型或调短片段时长`,
        'error',
      )
      return
    }
    const clipIndex = activeClip.id
    const backendClipId = activeClip.backendId
    const isRedraw = Boolean(activeClip.videoUrl)
    const modelId = currentVideoModel.value?.id
    if (!modelId) {
      ui.notify('视频模型目录尚未加载完成，请稍后重试', 'error')
      void options.ensureModelCatalog()
      return
    }
    const resolution = selectedResolution.value
    const ratio = selectedRatio.value
    const durationSeconds = selectedDuration.value
    submittingClipId.value = backendClipId
    const clipScope = `vid:${options.project.value.id}:${backendClipId}`
    const idempotencyKey = idemTracker.acquire(clipScope)

    try {
      await options.flushPromptSave()
      const accepted = await startGenerateClipVideo(
        options.project.value.id,
        backendClipId,
        {
          modelId,
          resolution,
          ratio,
          durationSeconds,
        },
        idempotencyKey,
      )
      idemTracker.release(clipScope)
      trackVideoBatchJobs([accepted.job], {
        episodeNumber: options.episodeNumber.value,
        modelId,
        resolution,
        ratio,
        durationSeconds,
      })

      const detail = await getProjectDetail(options.project.value.id)
      studio.hydrateProjectDetail(detail)
      void auth.refreshBalance()
      startBatchPolling()

      ui.notify(`已提交片段 ${clipIndex} ${isRedraw ? '重新生成' : '视频生成'}任务，后台渲染中`, 'success')
    } catch (error) {
      idemTracker.releaseOnError(clipScope, error)
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      if (submittingClipId.value === backendClipId) submittingClipId.value = null
    }
  }

  return {
    batchOpen,
    batchInitialIds,
    batchSubmitting,
    submittingClipId,
    selectedVideoModelId,
    selectedResolution,
    selectedRatio,
    selectedDuration,
    videoModelNames,
    currentVideoModel,
    activeClipIds,
    hasActiveVideoJobs,
    batchSummary,
    dismissBatchBanner,
    isClipGenerating,
    clipJobProgress,
    clipJobAlert,
    dismissClipJobAlert,
    clipFailedReason,
    estimatedVideoQuote,
    durationMismatch,
    recommendedLongVideoModel,
    switchToLongVideoModel,
    openBatchDialog,
    submitBatchClipVideos,
    retryFailedBatchClips,
    generateClipVideo,
  }
}

import { computed, onBeforeUnmount, ref, watch, type ComputedRef } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import { getJob, isJobWatchAbortedError, JobFailureError, watchJob } from '@/lib/jobs'
import {
  getProjectDetail,
  startBatchGenerateAssetImages,
  startGenerateAssetImage,
  startGenerateAssetSceneViews,
  updateAssetApi,
} from '../api'
import { useBatchJobTracker } from './useBatchJobTracker'
import { assetDisplayName } from '../studio-assets'
import type { StudioAsset, StudioAssetDraft } from '../studio-assets'
import type { StudioProject } from '../studio-project'
import { useStudioStore } from '../studio-store'

export interface ImageBatchMeta {
  modelId: string
  tier: 'web' | '1k' | '2k' | '4k'
  ratio?: string
}

export interface PendingVariantWave {
  assetIds: string[]
  modelId: string
  tier: 'web' | '1k' | '2k' | '4k'
  ratio?: string
}

export type AssetBatchPhase = 'single' | 'phase1-roots' | 'phase2-variants'

export interface AssetJobAlertInfo {
  status: 'failed' | 'review'
  message: string
  jobId?: string
}

interface UseAssetImageBatchOptions {
  project: ComputedRef<StudioProject>
  extractBusy: ComputedRef<boolean>
  onAfterBatchSubmitted?: () => void
  closeEditor?: () => void
  onAssetSynced?: (asset: StudioAsset) => void
}

export function useAssetImageBatch(options: UseAssetImageBatchOptions) {
  const auth = useAuthStore()
  const studio = useStudioStore()
  const ui = useUiStore()

  const batchOpen = ref(false)
  const batchInitialIds = ref<string[]>([])
  const batchSubmitting = ref(false)
  const submittingAssetId = ref<string | null>(null)
  const dismissedJobIds = ref<Set<string>>(new Set())
  const pendingVariantWave = ref<PendingVariantWave | null>(null)
  const batchPhase = ref<AssetBatchPhase>('single')
  const submittingSceneViewAssetIds = ref<Set<string>>(new Set())
  const liveSceneViewAssetIds = ref<Set<string>>(new Set())
  const sceneViewControllers = new Map<string, AbortController>()

  onBeforeUnmount(() => {
    for (const controller of sceneViewControllers.values()) {
      controller.abort()
    }
    sceneViewControllers.clear()
  })

  const activeImageJobs = computed(() =>
    (options.project.value.activeJobs ?? []).filter(
      (job) =>
        job.jobType === 'asset_image'
        && job.jobMeta?.action !== 'clip_storyboard_grid'
        && job.jobMeta?.action !== 'scene_views_2x2',
    ),
  )

  const activeSceneViewJobs = computed(() =>
    (options.project.value.activeJobs ?? []).filter(
      (job) => job.jobType === 'asset_image' && job.jobMeta?.action === 'scene_views_2x2',
    ),
  )

  const activeSceneViewAssetIds = computed(() => {
    const ids = new Set<string>(submittingSceneViewAssetIds.value)
    for (const id of liveSceneViewAssetIds.value) ids.add(id)
    for (const job of activeSceneViewJobs.value) {
      if (job.targetId) ids.add(job.targetId)
    }
    return ids
  })

  function setSceneViewTracking(assetId: string, active: boolean) {
    const next = new Set(liveSceneViewAssetIds.value)
    if (active) next.add(assetId)
    else next.delete(assetId)
    liveSceneViewAssetIds.value = next
  }

  function trackSceneViewsJob(jobId: string, targetAssetId: string, assetName: string) {
    if (sceneViewControllers.has(jobId)) return
    const controller = new AbortController()
    sceneViewControllers.set(jobId, controller)
    setSceneViewTracking(targetAssetId, true)

    void watchJob(jobId, undefined, { signal: controller.signal })
      .then(async () => {
        try {
          const detail = await getProjectDetail(options.project.value.id)
          studio.hydrateProjectDetail(detail)
        } catch {
          // Ignore transient refresh error; next hydration will sync.
        }
        void auth.refreshBalance()
        const updated = (options.project.value.assets ?? []).find(
          (item) => item.backendId === targetAssetId,
        )
        if (updated) options.onAssetSynced?.(updated)
        if (updated?.sceneViews?.status === 'failed_crop') {
          ui.notify(`「${assetName}」未检测到 2×2 分屏，请重新生成`, 'info')
        } else {
          ui.notify(`「${assetName}」多视角已生成`, 'success')
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || isJobWatchAbortedError(error)) return
        void auth.refreshBalance()
        if (error instanceof JobFailureError && error.status === 'review') {
          ui.notify(error.message || `「${assetName}」多视角待后台核对（积分冻结中）`, 'info')
        } else if (error instanceof JobFailureError) {
          ui.notify(error.message || `「${assetName}」多视角生成失败（已退还冻结积分）`, 'error')
        } else {
          ui.notify(apiErrorMessage(error), 'error')
        }
      })
      .finally(() => {
        if (sceneViewControllers.get(jobId) === controller) {
          sceneViewControllers.delete(jobId)
        }
        setSceneViewTracking(targetAssetId, false)
      })
  }

  watch(
    activeSceneViewJobs,
    (jobs) => {
      for (const job of jobs) {
        if (!job.targetId) continue
        const matched = (options.project.value.assets ?? []).find(
          (item) => item.backendId === job.targetId,
        )
        trackSceneViewsJob(job.id, job.targetId, matched?.name || '场景')
      }
    },
    { immediate: true },
  )

  const activeImageAssetIds = computed(() => {
    const ids = new Set<string>()
    for (const job of activeImageJobs.value) {
      if (job.targetId) ids.add(job.targetId)
    }
    for (const asset of options.project.value.assets ?? []) {
      if (asset.imageStatus === 'generating' && asset.backendId) {
        ids.add(asset.backendId)
      }
    }
    return ids
  })

  const hasActiveImageJobs = computed(
    () => activeImageJobs.value.length > 0 || activeImageAssetIds.value.size > 0,
  )

  const activeImageCount = computed(() => activeImageAssetIds.value.size)

  const missingImageCount = computed(() =>
    (options.project.value.assets ?? []).filter(
      (a) =>
        !!a.backendId
        && !a.imageUrl
        && !!a.prompt.trim()
        && !activeImageAssetIds.value.has(a.backendId),
    ).length,
  )

  function cancelPendingVariantWave() {
    if (!pendingVariantWave.value) return
    const count = pendingVariantWave.value.assetIds.length
    pendingVariantWave.value = null
    batchPhase.value = 'single'
    ui.notify(`已取消后续 ${count} 项变体生图，仅保留当前主图任务`, 'info')
  }

  async function launchPendingVariantWave(wave: PendingVariantWave) {
    const allAssets = options.project.value.assets ?? []
    const byBackendId = new Map<string, StudioAsset>()
    for (const item of allAssets) {
      if (item.backendId) byBackendId.set(item.backendId, item)
    }

    const readyVariantIds: string[] = []
    let skippedNoParentCount = 0
    for (const vid of wave.assetIds) {
      const variant = byBackendId.get(vid)
      if (!variant?.parentAssetId) continue
      const parent = byBackendId.get(variant.parentAssetId)
      if (parent?.imageUrl && /^https?:\/\//i.test(parent.imageUrl.trim())) {
        readyVariantIds.push(vid)
      } else {
        skippedNoParentCount += 1
      }
    }

    if (!readyVariantIds.length) {
      batchPhase.value = 'single'
      ui.notify('第 1 阶段主图未成功出图，已自动跳过后续变体生图（未扣费）', 'info')
      return
    }

    batchPhase.value = 'phase2-variants'
    try {
      const res = await startBatchGenerateAssetImages(options.project.value.id, {
        assetIds: readyVariantIds,
        modelId: wave.modelId,
        tier: wave.tier,
        ratio: wave.ratio,
        useParentReference: true,
      })
      trackImageBatchJobs(res.jobs, {
        modelId: wave.modelId,
        tier: wave.tier,
        ratio: wave.ratio,
      })
      const detail = await getProjectDetail(options.project.value.id)
      studio.hydrateProjectDetail(detail)
      void auth.refreshBalance()
      startBatchPolling()

      const skippedHint = skippedNoParentCount > 0 ? `（另有 ${skippedNoParentCount} 项因主图失败已跳过）` : ''
      ui.notify(
        `主图已完成，已自动以主图垫图启动第 2 阶段变体生图 ${res.acceptedCount} 张${skippedHint}`,
        'success',
      )
    } catch (error) {
      batchPhase.value = 'single'
      ui.notify(`自动启动第 2 阶段变体生图失败：${apiErrorMessage(error)}`, 'error')
    }
  }

  const {
    tracker: batchTracker,
    summary: batchSummary,
    trackJobs: trackImageBatchJobs,
    startPolling: startBatchPolling,
    failedReason: failedReasonForId,
    dismiss: rawDismissBatchBanner,
  } = useBatchJobTracker<ImageBatchMeta>({
    jobType: 'asset_image',
    pollIntervalMs: 3000,
    fallbackErrorMessage: '图片生成失败',
    canPoll: () => !!options.project.value.persisted,
    activeCount: activeImageCount,
    hasActiveJobs: hasActiveImageJobs,
    fetchProjectDetail: () => getProjectDetail(options.project.value.id),
    fetchJob: getJob,
    onDetail: (detail) => {
      studio.hydrateProjectDetail(detail)
      void auth.refreshBalance()
    },
    isStillRunning: (detail) =>
      (detail.activeJobs ?? []).some(
        (j) =>
          j.jobType === 'asset_image'
          && j.jobMeta?.action !== 'clip_storyboard_grid'
          && j.jobMeta?.action !== 'scene_views_2x2',
      )
      || detail.assets.some((a) => a.imageStatus === 'generating'),
    onBatchComplete: ({ okCount, failCount }) => {
      if (pendingVariantWave.value) {
        const nextWave = pendingVariantWave.value
        pendingVariantWave.value = null
        void launchPendingVariantWave(nextWave)
        return
      }
      const phasePrefix = batchPhase.value === 'phase2-variants' ? '第 2 阶段变体' : '批量'
      batchPhase.value = 'single'
      ui.notify(
        failCount > 0
          ? `${phasePrefix}生图结束：成功 ${okCount} 张，失败 ${failCount} 张（失败已自动退还冻结积分）`
          : `${phasePrefix}生图完成：共生成 ${okCount} 张资产图片`,
        failCount > 0 ? 'info' : 'success',
      )
    },
  })

  function dismissBatchBanner() {
    pendingVariantWave.value = null
    batchPhase.value = 'single'
    rawDismissBatchBanner()
  }

  function isAssetGenerating(asset: StudioAsset): boolean {
    return !!asset.backendId && activeImageAssetIds.value.has(asset.backendId)
  }

  function isSceneViewsGenerating(asset: StudioAsset): boolean {
    return !!asset.backendId && activeSceneViewAssetIds.value.has(asset.backendId)
  }

  function assetJobAlert(asset: StudioAsset): AssetJobAlertInfo | null {
    if (isAssetGenerating(asset)) return null
    const transient = failedReasonForId(asset.backendId)
    if (transient) {
      return { status: 'failed', message: transient, jobId: asset.lastJobId }
    }
    if (asset.lastJobStatus === 'review' || asset.lastJobStatus === 'failed') {
      if (asset.lastJobId && dismissedJobIds.value.has(asset.lastJobId)) return null
      return {
        status: asset.lastJobStatus,
        message:
          asset.lastJobError
          || (asset.lastJobStatus === 'review'
            ? '状态待系统核对，积分暂冻结'
            : '最近一次生图失败，请重试'),
        jobId: asset.lastJobId,
      }
    }
    return null
  }

  function dismissAssetJobAlert(jobId?: string) {
    if (!jobId) return
    const next = new Set(dismissedJobIds.value)
    next.add(jobId)
    dismissedJobIds.value = next
  }

  function openBatchDialog(presetIds: string[] = []) {
    if (options.extractBusy.value) return
    if (!options.project.value.persisted) {
      ui.notify('示例项目暂不支持批量生图', 'info')
      return
    }
    batchInitialIds.value = presetIds
    batchOpen.value = true
  }

  async function submitBatchImageGeneration(payload: {
    assetIds: string[]
    wave2VariantIds?: string[]
    modelId: string
    tier: 'web' | '1k' | '2k' | '4k'
    ratio?: string
  }) {
    if (batchSubmitting.value) return
    batchSubmitting.value = true
    try {
      const wave2Ids = payload.wave2VariantIds ?? []
      const res = await startBatchGenerateAssetImages(options.project.value.id, {
        assetIds: payload.assetIds,
        modelId: payload.modelId,
        tier: payload.tier,
        ratio: payload.ratio,
        useParentReference: true,
      })
      batchOpen.value = false
      options.onAfterBatchSubmitted?.()

      if (wave2Ids.length > 0) {
        pendingVariantWave.value = {
          assetIds: wave2Ids,
          modelId: payload.modelId,
          tier: payload.tier,
          ratio: payload.ratio,
        }
        batchPhase.value = 'phase1-roots'
      } else {
        pendingVariantWave.value = null
        batchPhase.value = 'single'
      }

      trackImageBatchJobs(res.jobs, {
        modelId: payload.modelId,
        tier: payload.tier,
        ratio: payload.ratio,
      })

      const detail = await getProjectDetail(options.project.value.id)
      studio.hydrateProjectDetail(detail)
      void auth.refreshBalance()
      startBatchPolling()

      const skipHint = res.skipped.length ? `，已自动跳过 ${res.skipped.length} 项` : ''
      const phaseHint = wave2Ids.length > 0
        ? `（第 1/2 阶段主图，完成后将自动垫图生成 ${wave2Ids.length} 张变体）`
        : ''
      ui.notify(
        `已提交 ${res.acceptedCount} 项批量生图任务${phaseHint}（预冻结 ${Number(Number(res.totalFrozenCredits).toFixed(2))} 积分${skipHint}）`,
        'success',
      )
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      batchSubmitting.value = false
    }
  }

  function retryFailedBatchAssets() {
    const tracker = batchTracker.value
    if (!tracker) return
    const ids = Object.keys(tracker.failedById)
    if (!ids.length) return
    void submitBatchImageGeneration({
      assetIds: ids,
      modelId: tracker.meta.modelId,
      tier: tracker.meta.tier,
      ratio: tracker.meta.ratio,
    })
  }

  async function generateAssetImage(
    asset: StudioAsset,
    genOptions: {
      modelId: string
      tier: 'web' | '1k' | '2k' | '4k'
      ratio?: string
      referenceUrls?: string[]
      draft?: StudioAssetDraft
    },
  ) {
    if (!options.project.value.persisted || !asset.backendId) {
      ui.notify('示例项目暂不支持真实 AI 生图', 'info')
      return
    }
    if (submittingAssetId.value === asset.backendId || isAssetGenerating(asset)) return

    const assetName = assetDisplayName({
      name: genOptions.draft?.name.trim() || asset.name,
      variantLabel: genOptions.draft?.variantLabel ?? asset.variantLabel,
    })
    const isRedraw = !!asset.imageUrl
    const refUrls = (genOptions.referenceUrls ?? []).filter((u) => /^https?:\/\//i.test(u))
    submittingAssetId.value = asset.backendId

    try {
      if (genOptions.draft) {
        await updateAssetApi(options.project.value.id, asset.backendId, genOptions.draft)
        options.closeEditor?.()
      }

      const accepted = await startGenerateAssetImage(options.project.value.id, asset.backendId, {
        modelId: genOptions.modelId,
        tier: genOptions.tier,
        ratio: genOptions.ratio,
        ...(refUrls.length ? { referenceUrls: refUrls } : {}),
      })
      trackImageBatchJobs([accepted.job], {
        modelId: genOptions.modelId,
        tier: genOptions.tier,
        ratio: genOptions.ratio,
      })

      const detail = await getProjectDetail(options.project.value.id)
      studio.hydrateProjectDetail(detail)
      void auth.refreshBalance()
      startBatchPolling()

      const refHint = refUrls.length ? `（已带 ${refUrls.length} 张参考图垫图）` : ''
      ui.notify(`已提交「${assetName}」${isRedraw ? '重绘' : '生图'}任务${refHint}，后台生成中`, 'success')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      if (submittingAssetId.value === asset.backendId) submittingAssetId.value = null
    }
  }

  async function generateAssetSceneViews(
    asset: StudioAsset,
    genOptions: {
      modelId: string
      tier: '2k' | '4k'
    },
  ) {
    if (!options.project.value.persisted || !asset.backendId) {
      ui.notify('示例项目暂不支持生成场景多视角', 'info')
      return
    }
    if (asset.kind !== 'scene') return
    if (!asset.imageUrl || !/^https?:\/\//i.test(asset.imageUrl.trim())) {
      ui.notify('请先生成或上传该场景的主图', 'info')
      return
    }
    if (isSceneViewsGenerating(asset) || isAssetGenerating(asset)) return

    const targetAssetId = asset.backendId
    const nextSubmitting = new Set(submittingSceneViewAssetIds.value)
    nextSubmitting.add(targetAssetId)
    submittingSceneViewAssetIds.value = nextSubmitting
    try {
      const accepted = await startGenerateAssetSceneViews(options.project.value.id, targetAssetId, {
        modelId: genOptions.modelId,
        tier: genOptions.tier === '4k' ? '4k' : '2k',
      })
      void auth.refreshBalance()
      trackSceneViewsJob(accepted.job.id, targetAssetId, asset.name)
      try {
        const detail = await getProjectDetail(options.project.value.id)
        studio.hydrateProjectDetail(detail)
      } catch {
        // Tracking is already active via watchJob.
      }
      ui.notify(`已提交「${asset.name}」多视角生成`, 'success')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      const cleaned = new Set(submittingSceneViewAssetIds.value)
      cleaned.delete(targetAssetId)
      submittingSceneViewAssetIds.value = cleaned
    }
  }

  return {
    batchOpen,
    batchInitialIds,
    batchSubmitting,
    submittingAssetId,
    activeImageAssetIds,
    activeSceneViewAssetIds,
    missingImageCount,
    pendingVariantWave,
    batchPhase,
    batchSummary,
    cancelPendingVariantWave,
    dismissBatchBanner,
    isAssetGenerating,
    isSceneViewsGenerating,
    assetJobAlert,
    dismissAssetJobAlert,
    openBatchDialog,
    submitBatchImageGeneration,
    retryFailedBatchAssets,
    generateAssetImage,
    generateAssetSceneViews,
  }
}

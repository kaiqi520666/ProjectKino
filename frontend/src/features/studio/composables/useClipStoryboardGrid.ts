import { computed, onBeforeUnmount, ref, watch, type ComputedRef, type Ref } from 'vue'
import type { PromptReferenceOption } from '@/components/business/prompt-references'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import { isJobWatchAbortedError, JobFailureError, watchJob } from '@/lib/jobs'
import { getProjectDetail, planClipStoryboardGridApi, startGenerateClipStoryboardGrid } from '../api'
import type { ModelCatalogItemOut, StoryboardGridCellMappingItem } from '../api-types'
import { resolveDefaultImageModel, resolveImageTierForModel, type ImageTier } from '../model-defaults'
import type { StudioProject } from '../studio-project'
import type { StoryboardClip } from '../studio-storyboard'
import { useStudioStore } from '../studio-store'

interface ReferenceLike {
  id: string
  kind: string
  displayName: string
  mediaKind: 'image' | 'video' | 'audio'
  imageUrl?: string
}

export interface GridImageReferenceItem {
  id: string
  slotIndex: number
  tokenKey: string
  label: string
  displayName: string
  kind: string
  imageUrl: string
}

interface UseClipStoryboardGridOptions {
  project: ComputedRef<StudioProject>
  clips: ComputedRef<StoryboardClip[]>
  clip: ComputedRef<StoryboardClip | undefined>
  references: ComputedRef<ReferenceLike[]>
  selectedRatio: Ref<string>
  imageModels: Ref<ModelCatalogItemOut[]>
  ensureModelCatalog: () => Promise<unknown>
  flushPromptSave: () => Promise<void>
}

export function useClipStoryboardGrid(options: UseClipStoryboardGridOptions) {
  const auth = useAuthStore()
  const studio = useStudioStore()
  const ui = useUiStore()

  const gridDialogOpen = ref(false)
  const gridModelId = ref('')
  const gridTier = ref<ImageTier>('1k')
  const gridRatio = ref<string>(options.project.value.creation.settings.ratio || '16:9')
  const gridPrompt = ref('')
  const gridLayout = ref<string | undefined>()
  const gridCellMapping = ref<StoryboardGridCellMappingItem[] | undefined>()
  const planningGridPrompt = ref(false)
  const submittingGridClipId = ref<string | null>(null)
  const liveGridStateByClipId = ref<Record<string, { jobId: string; label: string }>>({})
  const activeGridControllers = new Map<string, AbortController>()

  onBeforeUnmount(() => {
    for (const controller of activeGridControllers.values()) {
      controller.abort()
    }
    activeGridControllers.clear()
  })

  const activeGridJobsByClipId = computed(() => {
    const map = new Map<string, { id: string; status: string; progress: number; stepLabel: string }>()
    for (const job of options.project.value.activeJobs ?? []) {
      if (
        job.jobType === 'asset_image'
        && job.jobMeta?.action === 'clip_storyboard_grid'
        && job.targetId
      ) {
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

  const currentStoryboardGridRef = computed(() =>
    options.references.value.find((item) => item.kind === 'storyboard_grid' || item.id.startsWith('grid:')) ?? null,
  )

  const hasStoryboardGrid = computed(() => currentStoryboardGridRef.value !== null)

  const isCurrentClipGridGenerating = computed(() => {
    const id = options.clip.value?.backendId
    if (!id) return false
    return (
      submittingGridClipId.value === id
      || Boolean(liveGridStateByClipId.value[id])
      || activeGridJobsByClipId.value.has(id)
    )
  })

  const currentClipGridProgressLabel = computed(() => {
    const id = options.clip.value?.backendId
    if (!id) return ''
    const live = liveGridStateByClipId.value[id]
    if (live?.label) return live.label
    const active = activeGridJobsByClipId.value.get(id)
    if (!active) return submittingGridClipId.value === id ? '规划宫格中…' : ''
    if (active.progress > 0) return `宫格 ${active.progress}%`
    return active.stepLabel || '生成宫格中…'
  })

  function setLiveGridLabel(targetClipId: string, jobId: string, label: string) {
    liveGridStateByClipId.value = {
      ...liveGridStateByClipId.value,
      [targetClipId]: { jobId, label },
    }
  }

  function clearLiveGridState(targetClipId: string, jobId: string) {
    const existing = liveGridStateByClipId.value[targetClipId]
    if (existing && existing.jobId === jobId) {
      const next = { ...liveGridStateByClipId.value }
      delete next[targetClipId]
      liveGridStateByClipId.value = next
    }
  }

  function trackClipGridJob(
    jobId: string,
    targetClipId: string,
    targetClipNo: number | null,
    initialLabel = '规划宫格中…',
  ) {
    if (activeGridControllers.has(jobId)) return
    const controller = new AbortController()
    activeGridControllers.set(jobId, controller)
    setLiveGridLabel(targetClipId, jobId, initialLabel)

    void watchJob(
      jobId,
      (liveJob) => {
        const label =
          liveJob.progress > 0 ? `宫格 ${liveJob.progress}%` : (liveJob.stepLabel || '生成宫格中…')
        setLiveGridLabel(targetClipId, jobId, label)
      },
      { signal: controller.signal },
    )
      .then(async () => {
        const prefix = targetClipNo ? `片段 ${targetClipNo} ` : ''
        try {
          const detail = await getProjectDetail(options.project.value.id)
          studio.hydrateProjectDetail(detail)
        } catch {
          // Ignore transient refresh errors; next load will sync.
        }
        void auth.refreshBalance()
        ui.notify(`${prefix}分镜宫格图已生成并自动挂载`, 'success')
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || isJobWatchAbortedError(error)) return
        void auth.refreshBalance()
        if (error instanceof JobFailureError && error.status === 'review') {
          ui.notify(error.message || '分镜宫格生成待后台核对（积分冻结中）', 'info')
        } else if (error instanceof JobFailureError) {
          ui.notify(error.message || '分镜宫格生成失败（已退还冻结积分）', 'error')
        } else {
          ui.notify(apiErrorMessage(error), 'error')
        }
      })
      .finally(() => {
        if (activeGridControllers.get(jobId) === controller) {
          activeGridControllers.delete(jobId)
        }
        clearLiveGridState(targetClipId, jobId)
      })
  }

  watch(
    activeGridJobsByClipId,
    (jobsMap) => {
      for (const [targetClipId, activeJob] of jobsMap.entries()) {
        const matchedClip = options.clips.value.find((item) => item.backendId === targetClipId)
        const label =
          activeJob.progress > 0 ? `宫格 ${activeJob.progress}%` : (activeJob.stepLabel || '生成宫格中…')
        trackClipGridJob(activeJob.id, targetClipId, matchedClip?.id ?? null, label)
      }
    },
    { immediate: true },
  )

  watch(
    () => options.project.value.creation.settings.ratio,
    (ratio) => {
      if (ratio) gridRatio.value = ratio
    },
  )

  const currentGridModel = computed(
    () => options.imageModels.value.find((m) => m.id === gridModelId.value) ?? options.imageModels.value[0] ?? null,
  )

  const gridImageReferences = computed<GridImageReferenceItem[]>(() => {
    const rawMax = Number(currentGridModel.value?.capabilities?.maxReferenceImages)
    const maxRefs = Number.isFinite(rawMax) && rawMax > 0 ? Math.round(rawMax) : 9
    const items: GridImageReferenceItem[] = []
    const seenUrls = new Set<string>()
    for (const refItem of options.references.value) {
      if (refItem.kind === 'storyboard_grid' || refItem.id.startsWith('grid:')) continue
      if (refItem.mediaKind !== 'image') continue
      const url = (refItem.imageUrl ?? '').trim()
      if (!/^https?:\/\//i.test(url) || seenUrls.has(url)) continue
      seenUrls.add(url)
      const slotIndex = items.length + 1
      const tokenKey = `图片${slotIndex}`
      items.push({
        id: refItem.id,
        slotIndex,
        tokenKey,
        label: `${tokenKey} · ${refItem.displayName}`,
        displayName: refItem.displayName,
        kind: refItem.kind,
        imageUrl: url,
      })
      if (items.length >= maxRefs) break
    }
    return items
  })

  const gridPromptReferences = computed<PromptReferenceOption[]>(() =>
    gridImageReferences.value.map((item) => ({
      tokenKey: item.tokenKey,
      label: item.label,
      kind: 'image',
      thumbnailUrl: item.imageUrl,
    })),
  )

  const estimatedGridQuote = computed(() => {
    const model = currentGridModel.value
    const price = model?.imagePrices.find((p) => p.tier === gridTier.value) ?? model?.imagePrices[0]
    if (!price) return null
    const val = Number(price.creditPrice)
    return Number.isFinite(val) ? String(Number(val.toFixed(2))) : null
  })

  const plannedGridSummary = computed(() => {
    const cutCount = options.clip.value?.cuts?.length ?? 0
    if (cutCount <= 0) {
      return '系统将按本片段内容规划 2×2（4 格）无字分镜宫格图，生成后自动挂入参考素材并写入分镜构图参考。'
    }
    const layout = cutCount <= 4 ? '2×2（4 格）' : cutCount <= 6 ? '2×3（6 格）' : '3×3（9 格）'
    return `本片段共 ${cutCount} 个镜头，将自动拆满 ${layout} 无字零黑块宫格图，生成后自动挂入参考素材并写入分镜构图参考。`
  })

  function openGridDialog(clipLocked: boolean) {
    const activeClip = options.clip.value
    if (!activeClip?.backendId || !options.project.value.persisted || clipLocked) return

    const gridRef = activeClip.references?.find(
      (item) => item.kind === 'storyboard_grid' || item.assetId.startsWith('grid:'),
    )
    const savedPlan = activeClip.gridPlan
    gridPrompt.value = gridRef?.prompt || savedPlan?.prompt || ''
    gridLayout.value = gridRef?.gridLayout || savedPlan?.gridLayout
    gridCellMapping.value = gridRef?.cellMapping || savedPlan?.cellMapping

    const savedRatio = gridRef?.ratio || savedPlan?.ratio
    const savedModelId = gridRef?.modelId || savedPlan?.modelId
    const savedTier = gridRef?.tier || savedPlan?.tier

    gridRatio.value =
      savedRatio || options.selectedRatio.value || options.project.value.creation.settings.ratio || '16:9'
    void options.ensureModelCatalog().then(() => {
      const models = options.imageModels.value
      if (!models.length) return
      const preferred = resolveDefaultImageModel(
        models,
        savedModelId || options.project.value.creation.settings.imageModelId,
      )
      if (preferred) {
        gridModelId.value = preferred.id
        gridTier.value = resolveImageTierForModel(
          preferred,
          savedTier || options.project.value.creation.settings.imageTier,
        )
      }
    })
    gridDialogOpen.value = true
  }

  async function planGridPrompt() {
    const activeClip = options.clip.value
    if (!activeClip?.backendId || !options.project.value.persisted || planningGridPrompt.value) return
    planningGridPrompt.value = true
    const ratio =
      gridRatio.value || options.selectedRatio.value || options.project.value.creation.settings.ratio || '16:9'
    try {
      await options.flushPromptSave()
      const planned = await planClipStoryboardGridApi(
        options.project.value.id,
        activeClip.backendId,
        { ratio },
      )
      gridPrompt.value = planned.prompt
      gridLayout.value = planned.gridLayout
      gridCellMapping.value = planned.cellMapping
      activeClip.gridPlan = {
        ...activeClip.gridPlan,
        prompt: planned.prompt,
        gridLayout: planned.gridLayout,
        cellMapping: planned.cellMapping,
        ratio: planned.ratio || ratio,
      }
      void auth.refreshBalance()
      ui.notify('分镜宫格提示词已生成', 'success')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      planningGridPrompt.value = false
    }
  }

  async function submitClipStoryboardGrid() {
    const activeClip = options.clip.value
    if (!activeClip?.backendId || !options.project.value.persisted) return
    const promptText = gridPrompt.value.trim()
    if (!promptText) {
      ui.notify('请先生成或填写分镜宫格提示词', 'error')
      return
    }
    if (!currentGridModel.value) {
      ui.notify('暂无可用的图片生成模型', 'error')
      return
    }
    const targetClipId = activeClip.backendId
    const targetClipNo = activeClip.id
    const ratio =
      gridRatio.value || options.selectedRatio.value || options.project.value.creation.settings.ratio || '16:9'
    activeClip.gridPlan = {
      ...activeClip.gridPlan,
      prompt: promptText,
      gridLayout: gridLayout.value || activeClip.gridPlan?.gridLayout || '',
      cellMapping: gridCellMapping.value || activeClip.gridPlan?.cellMapping || [],
      ratio,
      modelId: currentGridModel.value.id,
      tier: gridTier.value,
    }
    gridDialogOpen.value = false
    submittingGridClipId.value = targetClipId
    try {
      await options.flushPromptSave()
      const accepted = await startGenerateClipStoryboardGrid(options.project.value.id, targetClipId, {
        modelId: currentGridModel.value.id,
        tier: gridTier.value,
        ratio,
        prompt: promptText,
        ...(gridLayout.value ? { gridLayout: gridLayout.value } : {}),
        ...(gridCellMapping.value?.length ? { cellMapping: gridCellMapping.value } : {}),
      })
      void auth.refreshBalance()
      trackClipGridJob(accepted.job.id, targetClipId, targetClipNo, '生成宫格中…')
      try {
        const detail = await getProjectDetail(options.project.value.id)
        studio.hydrateProjectDetail(detail)
      } catch {
        // Tracking is already active via watchJob.
      }
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      if (submittingGridClipId.value === targetClipId) {
        submittingGridClipId.value = null
      }
    }
  }

  return {
    gridDialogOpen,
    gridModelId,
    gridTier,
    gridRatio,
    gridPrompt,
    planningGridPrompt,
    hasStoryboardGrid,
    isCurrentClipGridGenerating,
    currentClipGridProgressLabel,
    currentGridModel,
    gridImageReferences,
    gridPromptReferences,
    estimatedGridQuote,
    plannedGridSummary,
    openGridDialog,
    planGridPrompt,
    submitClipStoryboardGrid,
  }
}

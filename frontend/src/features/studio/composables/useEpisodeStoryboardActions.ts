import { computed, nextTick, ref, watch, type ComputedRef, type Ref } from 'vue'
import type { MediaHistoryItem } from '@/components/business/MediaHistoryDialog.vue'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import { createActionIdempotencyTracker } from '@/lib/http'
import {
  createClipApi,
  deleteClipApi,
  deleteClipVideoHistoryApi,
  getProjectDetail,
  reorderClipsApi,
  selectClipVideoHistoryApi,
  startComposeEpisode,
  startGenerateNewClip,
  startGenerateStoryboard,
  startRegenerateClipStoryboard,
} from '../api'
import type { StoryboardLockState } from '../storyboard-job-helpers'
import { useStoryboardJobStore } from '../storyboard-job-store'
import {
  shouldRefreshRefsOnStaleRewrite,
  type EpisodeMissingAssets,
} from '../storyboard-asset-readiness'
import type { StudioProject } from '../studio-project'
import type { StoryboardClip } from '../studio-storyboard'
import { useStudioStore } from '../studio-store'

interface UseEpisodeStoryboardActionsOptions {
  project: ComputedRef<StudioProject>
  episodeNumber: ComputedRef<number>
  cap: ComputedRef<number>
  clips: ComputedRef<StoryboardClip[]>
  clip: ComputedRef<StoryboardClip | undefined>
  selectedId: Ref<number | undefined>
  selectedDuration: Ref<number>
  submittingAction: Ref<boolean>
  reorderingClips: Ref<boolean>
  locks: ComputedRef<StoryboardLockState>
  hasActiveVideoJobs: ComputedRef<boolean>
  canCompose: ComputedRef<boolean>
  episodeMissingAssets: ComputedRef<EpisodeMissingAssets>
  isClipGenerating: (item?: StoryboardClip) => boolean
  flushPromptSave: () => Promise<void>
  scrollToEnd: () => void
  focusSelectedOrAdd: () => void
  goToAssets: () => void
}

export function useEpisodeStoryboardActions(options: UseEpisodeStoryboardActionsOptions) {
  const studio = useStudioStore()
  const storyboardJobs = useStoryboardJobStore()
  const ui = useUiStore()
  const idemTracker = createActionIdempotencyTracker()

  const deleteOpen = ref(false)
  const clipToDelete = ref<number>()
  let deleteTrigger: HTMLButtonElement | undefined

  const clipHistoryOpen = ref(false)
  const clipHistorySelecting = ref(false)
  const clipHistoryDeletingId = ref<string | null>(null)

  const regenOpen = ref(false)
  const regenScope = ref<'clip' | 'episode'>('clip')
  const regenRefreshRefs = ref(true)
  const regenFeedback = ref('')
  const missingAssetsConfirmOpen = ref(false)

  const addClipOpen = ref(false)
  const addClipFeedback = ref('')
  const addClipPosition = ref<'after' | 'end'>('after')
  const addClipDuration = ref(10)
  const addClipBusy = ref(false)

  const addClipMaxDuration = computed(() => Math.max(4, Math.min(30, options.cap.value)))
  const addClipDurationPresets = computed(() =>
    addClipMaxDuration.value >= 30 ? [5, 10, 15, 20, 25, 30] : [5, 8, 10, 12, 15],
  )

  watch(deleteOpen, (open) => {
    if (open) return
    const trigger = deleteTrigger
    deleteTrigger = undefined
    requestAnimationFrame(() => {
      if (trigger?.isConnected) {
        trigger.focus({ preventScroll: true })
      } else {
        options.focusSelectedOrAdd()
      }
    })
  })

  function resetEpisodeDialogs() {
    deleteOpen.value = false
    regenOpen.value = false
    missingAssetsConfirmOpen.value = false
    addClipOpen.value = false
    clipHistoryOpen.value = false
  }

  async function handleSelectClipHistory(item: MediaHistoryItem) {
    const target = options.clip.value
    if (!target?.backendId || clipHistorySelecting.value) return
    clipHistorySelecting.value = true
    try {
      const updated = await selectClipVideoHistoryApi(
        options.project.value.id,
        options.episodeNumber.value,
        target.backendId,
        item.id,
      )
      studio.applyPersistedClip(options.project.value.id, options.episodeNumber.value, updated)
      clipHistoryOpen.value = false
      ui.notify(`已将片段 ${target.id} 切换为所选历史视频`, 'success')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      clipHistorySelecting.value = false
    }
  }

  async function handleDeleteClipHistory(item: MediaHistoryItem) {
    const target = options.clip.value
    if (!target?.backendId || clipHistoryDeletingId.value) return
    clipHistoryDeletingId.value = item.id
    try {
      const updated = await deleteClipVideoHistoryApi(
        options.project.value.id,
        options.episodeNumber.value,
        target.backendId,
        item.id,
      )
      studio.applyPersistedClip(options.project.value.id, options.episodeNumber.value, updated)
      ui.notify('已移除该条历史记录', 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      clipHistoryDeletingId.value = null
    }
  }

  async function moveClipOrder(fromIndex: number, toIndex: number) {
    if (
      options.locks.value.structureLocked
      || options.reorderingClips.value
      || fromIndex < 0
      || toIndex < 0
      || fromIndex >= options.clips.value.length
      || toIndex >= options.clips.value.length
      || fromIndex === toIndex
    ) {
      return
    }

    if (!options.project.value.persisted) {
      if (studio.reorderClips(options.project.value.id, options.episodeNumber.value, fromIndex, toIndex)) {
        options.selectedId.value = toIndex + 1
      }
      return
    }

    const ordered = [...options.clips.value]
    const [moved] = ordered.splice(fromIndex, 1)
    if (!moved) return
    ordered.splice(toIndex, 0, moved)
    const clipIds = ordered.map((item) => item.backendId).filter((id): id is string => Boolean(id))
    if (clipIds.length !== ordered.length) return

    options.reorderingClips.value = true
    try {
      await options.flushPromptSave()
      await reorderClipsApi(options.project.value.id, options.episodeNumber.value, clipIds)
      const detail = await getProjectDetail(options.project.value.id)
      studio.hydrateProjectDetail(detail)
      options.selectedId.value = toIndex + 1
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      options.reorderingClips.value = false
    }
  }

  async function openRegenDialog() {
    if (
      options.submittingAction.value
      || options.locks.value.episodeActionsLocked
      || options.hasActiveVideoJobs.value
    ) {
      return
    }
    if (!options.project.value.scriptResult) {
      ui.notify('当前项目尚未生成结构化剧本，请先返回剧本页生成剧本', 'info')
      return
    }
    if (!options.project.value.assetResult) {
      ui.notify('请先在资产生成页生成资产', 'info')
      return
    }
    try {
      await options.flushPromptSave()
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
      return
    }
    regenScope.value = options.clip.value?.backendId ? 'clip' : 'episode'
    regenRefreshRefs.value = true
    regenFeedback.value = ''
    regenOpen.value = true
  }

  async function generateFromScript(feedback = '') {
    const { scriptResult, assetResult } = options.project.value
    if (!scriptResult) {
      ui.notify('当前项目尚未生成结构化剧本，请先返回剧本页生成剧本', 'info')
      return
    }
    if (!assetResult) {
      ui.notify('请先在资产生成页生成资产', 'info')
      return
    }
    if (options.submittingAction.value || options.locks.value.episodeActionsLocked) return

    const episodeNumber = options.episodeNumber.value
    const cleanFeedback = feedback.trim()
    const sbScope = `sb:${options.project.value.id}:${episodeNumber}`
    const idempotencyKey = idemTracker.acquire(sbScope)
    options.submittingAction.value = true
    try {
      await options.flushPromptSave()
      const accepted = await startGenerateStoryboard(
        options.project.value.id,
        episodeNumber,
        cleanFeedback ? { feedback: cleanFeedback } : undefined,
        idempotencyKey,
      )
      idemTracker.release(sbScope)
      storyboardJobs.trackStoryboardJob(options.project.value.id, accepted.job, {
        episodeNumber,
        onCompleted: () => {
          if (options.episodeNumber.value === episodeNumber) {
            options.selectedId.value = undefined
          }
        },
      })
      ui.notify(`第 ${episodeNumber} 集分镜已在后台开始拆解，首批片段落库后将实时呈现`, 'info')
    } catch (error) {
      idemTracker.releaseOnError(sbScope, error)
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      options.submittingAction.value = false
    }
  }

  function requestGenerateFromScript() {
    const { scriptResult, assetResult } = options.project.value
    if (!scriptResult) {
      ui.notify('当前项目尚未生成结构化剧本，请先返回剧本页生成剧本', 'info')
      return
    }
    if (!assetResult) {
      ui.notify('请先在资产生成页生成资产', 'info')
      return
    }
    if (options.submittingAction.value || options.locks.value.episodeActionsLocked) return
    if (options.episodeMissingAssets.value.missingCount > 0) {
      missingAssetsConfirmOpen.value = true
      return
    }
    void generateFromScript()
  }

  function confirmGenerateWithMissingAssets() {
    missingAssetsConfirmOpen.value = false
    void generateFromScript()
  }

  function goToAssetsFromConfirm() {
    missingAssetsConfirmOpen.value = false
    options.goToAssets()
  }

  async function rewriteClipForUpdatedScene(targetClip?: StoryboardClip) {
    const activeClip = targetClip ?? options.clip.value
    if (
      !activeClip?.backendId
      || options.submittingAction.value
      || options.locks.value.episodeActionsLocked
      || options.isClipGenerating(activeClip)
    ) {
      return
    }
    const episodeNumber = options.episodeNumber.value
    const clipBackendId = activeClip.backendId
    const clipNumber = activeClip.id
    const refreshReferences = shouldRefreshRefsOnStaleRewrite(activeClip)

    options.submittingAction.value = true
    try {
      await options.flushPromptSave()
      const accepted = await startRegenerateClipStoryboard(options.project.value.id, clipBackendId, {
        feedback: '',
        refreshReferences,
      })
      storyboardJobs.trackStoryboardJob(options.project.value.id, accepted.job, {
        episodeNumber,
        onCompleted: () => {
          if (options.episodeNumber.value === episodeNumber) {
            options.selectedId.value = clipNumber
          }
        },
      })
      ui.notify(`片段 ${clipNumber} 正在按最新资产图重写提示词`, 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      options.submittingAction.value = false
    }
  }

  async function submitRegenDialog() {
    if (options.submittingAction.value || options.locks.value.episodeActionsLocked) return
    const feedback = regenFeedback.value.trim()
    if (regenScope.value === 'episode') {
      regenOpen.value = false
      await generateFromScript(feedback)
      return
    }
    const activeClip = options.clip.value
    if (!activeClip?.backendId) {
      regenOpen.value = false
      await generateFromScript(feedback)
      return
    }
    const episodeNumber = options.episodeNumber.value
    const clipBackendId = activeClip.backendId
    const clipNumber = activeClip.id
    const refreshReferences = regenRefreshRefs.value
    regenOpen.value = false

    options.submittingAction.value = true
    try {
      await options.flushPromptSave()
      const accepted = await startRegenerateClipStoryboard(options.project.value.id, clipBackendId, {
        feedback,
        refreshReferences,
      })
      storyboardJobs.trackStoryboardJob(options.project.value.id, accepted.job, {
        episodeNumber,
        onCompleted: () => {
          if (options.episodeNumber.value === episodeNumber) {
            options.selectedId.value = clipNumber
          }
        },
      })
      ui.notify(`片段 ${clipNumber} 分镜正在后台重生成，可继续浏览其他片段或分集`, 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      options.submittingAction.value = false
    }
  }

  async function composeEpisode() {
    if (!options.project.value.persisted || !options.canCompose.value || options.submittingAction.value) return
    const epNum = options.episodeNumber.value
    const cmpScope = `compose:${options.project.value.id}:${epNum}`
    const idempotencyKey = idemTracker.acquire(cmpScope)
    options.submittingAction.value = true
    try {
      await options.flushPromptSave()
      const accepted = await startComposeEpisode(options.project.value.id, epNum, idempotencyKey)
      idemTracker.release(cmpScope)
      storyboardJobs.trackStoryboardJob(options.project.value.id, accepted.job, {
        episodeNumber: epNum,
      })
      ui.notify(`第 ${epNum} 集视频已在后台开始合成（免费 0 积分），完成后自动更新成片入口`, 'info')
    } catch (error) {
      idemTracker.releaseOnError(cmpScope, error)
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      options.submittingAction.value = false
    }
  }

  async function addClip() {
    if (options.locks.value.structureLocked) return
    if (!options.project.value.persisted) {
      const id = studio.appendClip(options.project.value.id, options.episodeNumber.value)
      if (id === undefined) return
      options.selectedId.value = id
      await nextTick()
      options.scrollToEnd()
      return
    }
    try {
      await options.flushPromptSave()
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
      return
    }
    addClipFeedback.value = ''
    addClipPosition.value = options.clip.value?.backendId ? 'after' : 'end'
    addClipDuration.value = Math.min(addClipMaxDuration.value, Math.max(4, options.selectedDuration.value || 10))
    addClipOpen.value = true
  }

  function clampAddClipDuration(raw: number): number {
    const parsed = Number.isFinite(raw) ? Math.round(raw) : 10
    return Math.min(addClipMaxDuration.value, Math.max(4, parsed))
  }

  async function createBlankClipFromDialog() {
    if (addClipBusy.value || options.locks.value.structureLocked) return
    addClipBusy.value = true
    const durationSeconds = clampAddClipDuration(addClipDuration.value)
    const insertAfterClipId =
      addClipPosition.value === 'after' && options.clip.value?.backendId ? options.clip.value.backendId : undefined
    try {
      const created = await createClipApi(
        options.project.value.id,
        options.episodeNumber.value,
        durationSeconds,
        '',
        insertAfterClipId,
      )
      addClipOpen.value = false
      const detail = await getProjectDetail(options.project.value.id)
      studio.hydrateProjectDetail(detail)
      options.selectedId.value = created.clipIndex
      if (!insertAfterClipId) {
        await nextTick()
        options.scrollToEnd()
      }
      ui.notify(`已新增空白片段 ${created.clipIndex}`, 'success')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      addClipBusy.value = false
    }
  }

  async function submitAiAddClip() {
    if (options.submittingAction.value || options.locks.value.episodeActionsLocked || addClipBusy.value) return
    if (!options.project.value.assetResult) {
      ui.notify('请先在资产生成页生成资产后再使用 AI 新增片段', 'info')
      return
    }
    const episodeNumber = options.episodeNumber.value
    const durationSeconds = clampAddClipDuration(addClipDuration.value)
    const feedback = addClipFeedback.value.trim()
    const insertAfterClipId =
      addClipPosition.value === 'after' && options.clip.value?.backendId ? options.clip.value.backendId : undefined
    addClipOpen.value = false

    options.submittingAction.value = true
    try {
      await options.flushPromptSave()
      const accepted = await startGenerateNewClip(options.project.value.id, episodeNumber, {
        durationSeconds,
        feedback,
        insertAfterClipId,
      })
      storyboardJobs.trackStoryboardJob(options.project.value.id, accepted.job, {
        episodeNumber,
        onCompleted: async (_detail, finalJob) => {
          if (options.episodeNumber.value !== episodeNumber) return
          const createdIndex = Number(finalJob.resultPayload?.clipIndex)
          if (Number.isInteger(createdIndex) && createdIndex >= 1) {
            options.selectedId.value = createdIndex
          }
          if (!insertAfterClipId) {
            await nextTick()
            options.scrollToEnd()
          }
        },
      })
      ui.notify(`第 ${episodeNumber} 集新片段正在后台生成，完成后将自动插入`, 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      options.submittingAction.value = false
    }
  }

  function confirmClipDeletion(id: number, event: MouseEvent) {
    const target = options.clips.value.find((item) => item.id === id)
    if (options.locks.value.structureLocked || options.isClipGenerating(target)) return
    clipToDelete.value = id
    deleteTrigger = event.currentTarget as HTMLButtonElement
    deleteOpen.value = true
  }

  async function deleteClip() {
    if (options.locks.value.structureLocked) return
    const id = clipToDelete.value
    if (id === undefined) return
    const index = options.clips.value.findIndex((item) => item.id === id)
    const target = options.clips.value[index]
    const wasSelected = options.clip.value?.id === id

    if (options.project.value.persisted && target?.backendId) {
      try {
        await deleteClipApi(options.project.value.id, target.backendId)
        const detail = await getProjectDetail(options.project.value.id)
        studio.hydrateProjectDetail(detail)
        if (wasSelected) {
          options.selectedId.value = (options.clips.value[index] ?? options.clips.value[index - 1])?.id
        }
      } catch (error) {
        ui.notify(apiErrorMessage(error), 'error')
      }
    } else if (studio.removeClip(options.project.value.id, options.episodeNumber.value, id) && wasSelected) {
      options.selectedId.value = (options.clips.value[index] ?? options.clips.value[index - 1])?.id
    }
    deleteOpen.value = false
  }

  return {
    deleteOpen,
    clipToDelete,
    clipHistoryOpen,
    clipHistorySelecting,
    clipHistoryDeletingId,
    regenOpen,
    regenScope,
    regenRefreshRefs,
    regenFeedback,
    missingAssetsConfirmOpen,
    addClipOpen,
    addClipFeedback,
    addClipPosition,
    addClipDuration,
    addClipBusy,
    addClipMaxDuration,
    addClipDurationPresets,
    resetEpisodeDialogs,
    handleSelectClipHistory,
    handleDeleteClipHistory,
    moveClipOrder,
    openRegenDialog,
    generateFromScript,
    requestGenerateFromScript,
    confirmGenerateWithMissingAssets,
    goToAssetsFromConfirm,
    rewriteClipForUpdatedScene,
    submitRegenDialog,
    composeEpisode,
    addClip,
    createBlankClipFromDialog,
    submitAiAddClip,
    confirmClipDeletion,
    deleteClip,
  }
}

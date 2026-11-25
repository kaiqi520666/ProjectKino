import { computed, nextTick, ref, watch, type ComputedRef, type Ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useElapsedTicker } from '@/composables/useElapsedTicker'
import { useUiStore } from '@/stores/ui'
import {
  apiErrorMessage,
  confirmScriptApi,
  saveStructuredEpisodeApi,
  startAppendEpisode,
  startRegenerateStory,
  startResumeScript,
  startRewriteEpisode,
} from '../api'
import type { BackendOutlineEpisode, BackendScene } from '../api-types'
import {
  formatElapsedSeconds,
  parseWritingEpisodeNumber,
  resolveEpisodeGenerationStatus,
  type EpisodeGenerationStatus,
} from '../script-job-helpers'
import { useScriptJobStore } from '../script-job-store'
import {
  cloneScenes,
  normalizeScenes,
  renderStructuredScript,
  scenesSeconds,
  validateStructuredScenes,
} from '../script-structure'
import { readEpisode, type StudioEpisode, type StudioProject } from '../studio-project'
import { useStudioStore } from '../studio-store'

export type ScriptRegenMode = 'episode' | 'story' | 'append'

interface UseScriptActionsOptions {
  project: ComputedRef<StudioProject>
  episodeList: Ref<HTMLElement | undefined>
}

export function useScriptActions(options: UseScriptActionsOptions) {
  const studio = useStudioStore()
  const scriptJobs = useScriptJobStore()
  const ui = useUiStore()

  const number = ref(1)
  const draft = ref<StudioEpisode>()
  const structuredDraft = ref<BackendScene[]>()
  const structuredSnapshot = ref('')
  const regenMode = ref<ScriptRegenMode | null>(null)
  const regenFeedback = ref('')
  const submittingJob = ref(false)

  const activeJob = computed(() => scriptJobs.getJob(options.project.value.id))
  const scriptJobRunning = computed(() => activeJob.value?.status === 'running')
  const scriptJobFailed = computed(() => activeJob.value?.status === 'failed')
  const busy = computed(() => scriptJobRunning.value || submittingJob.value)
  const nowTick = useElapsedTicker(scriptJobRunning)

  function clearEditDraft() {
    draft.value = undefined
    structuredDraft.value = undefined
    structuredSnapshot.value = ''
  }

  watch(
    scriptJobRunning,
    (running) => {
      if (running) {
        clearEditDraft()
      }
    },
    { immediate: true },
  )

  const outline = computed(() => options.project.value.scriptResult?.outline)
  const outlineEpisodesByNumber = computed(() => {
    const map = new Map<number, BackendOutlineEpisode>()
    for (const item of outline.value?.episodes ?? []) {
      if (typeof item.number === 'number') {
        map.set(item.number, item)
      }
    }
    return map
  })

  const total = computed(() =>
    Math.max(
      options.project.value.creation.settings.episodeCount,
      outline.value?.episodes?.length ?? 0,
      options.project.value.scriptResult?.episodes.length ?? 0,
    ),
  )
  const completedEpisodeCount = computed(() => options.project.value.scriptResult?.episodes.length ?? 0)
  const plannedEpisodeCount = computed(() => {
    const planned = outline.value?.episodes
    return Array.isArray(planned) && planned.length > 0 ? planned.length : total.value
  })
  const showFullScriptCounter = computed(
    () => activeJob.value?.jobType === 'script_generate' || activeJob.value?.jobType === 'script_regenerate',
  )
  const elapsedLabel = computed(() => {
    if (!activeJob.value) return '00:00'
    return formatElapsedSeconds((nowTick.value - activeJob.value.startedAt) / 1000)
  })
  const writingEpisodeNumber = computed(() => parseWritingEpisodeNumber(activeJob.value, total.value))

  const episode = computed(() => readEpisode(options.project.value, number.value))
  const backendEpisodesByNumber = computed(() => {
    const map = new Map<number, NonNullable<StudioProject['scriptResult']>['episodes'][number]>()
    for (const item of options.project.value.scriptResult?.episodes ?? []) {
      map.set(item.number, item)
    }
    return map
  })
  const backendEpisode = computed(() => backendEpisodesByNumber.value.get(number.value))
  const currentOutlineEpisode = computed(() => outlineEpisodesByNumber.value.get(number.value))
  const episodeWarnings = computed(() => backendEpisode.value?.warnings ?? [])
  const missingEpisodeCount = computed(() => {
    if (!options.project.value.persisted || !outline.value) return 0
    return Math.max(0, plannedEpisodeCount.value - completedEpisodeCount.value)
  })
  const episodeLabel = computed(() => `第 ${number.value} 集`)
  const displayEpisodeTitle = computed(() => {
    if (episode.value.title && episode.value.title !== episodeLabel.value) return episode.value.title
    const plannedTitle = currentOutlineEpisode.value?.title?.trim()
    if (plannedTitle && plannedTitle !== episodeLabel.value) return plannedTitle
    return ''
  })

  const isStructuredEditing = computed(() => !!draft.value && !!structuredDraft.value)
  const structuredError = computed(() => {
    if (!structuredDraft.value) return null
    return validateStructuredScenes(normalizeScenes(structuredDraft.value))
  })
  const estimatedSeconds = computed(() => {
    if (structuredDraft.value) return scenesSeconds(normalizeScenes(structuredDraft.value))
    if (backendEpisode.value) return backendEpisode.value.seconds
    return null
  })
  const previewScript = computed(() => {
    if (structuredDraft.value) {
      return renderStructuredScript(normalizeScenes(structuredDraft.value), outline.value)
    }
    return draft.value?.script ?? episode.value.script
  })
  const dirty = computed(() => {
    if (!draft.value) return false
    if (structuredDraft.value) {
      return (
        draft.value.title !== episode.value.title
        || JSON.stringify(structuredDraft.value) !== structuredSnapshot.value
      )
    }
    return draft.value.title !== episode.value.title || draft.value.script !== episode.value.script
  })
  const wordCount = computed(() => [...previewScript.value].filter((char) => !/\s/u.test(char)).length)

  const hasBackendScript = computed(() => !!options.project.value.scriptResult)
  const showEpisodeStatusIcons = computed(() =>
    Boolean(options.project.value.persisted || hasBackendScript.value || scriptJobRunning.value),
  )
  const canRegenerateStory = computed(() =>
    Boolean(
      options.project.value.persisted
      && (options.project.value.scriptResult || options.project.value.sourceText?.trim()),
    ),
  )
  const canRewriteEpisode = computed(() => {
    const outlineEpisodes = outline.value?.episodes
    if (!Array.isArray(outlineEpisodes)) return false
    return outlineEpisodes.some((item) => item.number === number.value)
  })
  const hasDownstreamAssets = computed(() => !!options.project.value.assets?.length)
  const hasEpisodeStoryboard = computed(() => !!options.project.value.storyboards?.[number.value])
  const hasAnyStoryboard = computed(
    () => !!options.project.value.storyboards && Object.keys(options.project.value.storyboards).length > 0,
  )

  const isCurrentEpisodeRewriting = computed(
    () =>
      scriptJobRunning.value
      && activeJob.value?.jobType === 'episode_rewrite'
      && writingEpisodeNumber.value === number.value,
  )

  const regenOpen = computed({
    get: () => regenMode.value !== null,
    set: (open: boolean) => {
      if (!open && !submittingJob.value) {
        regenMode.value = null
        regenFeedback.value = ''
      }
    },
  })

  const regenTitle = computed(() => {
    if (regenMode.value === 'story') return hasBackendScript.value ? '重生成全剧剧本' : '生成全剧剧本'
    if (regenMode.value === 'append') return `新增第 ${total.value + 1} 集`
    return `重写第 ${number.value} 集`
  })

  const regenDescription = computed(() => {
    if (regenMode.value === 'story') {
      return hasBackendScript.value
        ? '将重新规划全剧分集大纲与人物场景编号，并重写所有集数；生成过程在页内实时推进，不阻挡浏览。'
        : '将根据项目原稿重新规划分集大纲并逐集撰写正文，完成后自动同步到页面。'
    }
    if (regenMode.value === 'append') return `沿用当前全剧大纲与人物场景编号，承接第 ${total.value} 集结尾续写新的一集。`
    return '沿用当前全剧大纲与人物场景编号，仅重写当前这一集剧本。'
  })

  const regenWarning = computed(() => {
    if (regenMode.value === 'story') {
      if (hasDownstreamAssets.value || hasAnyStoryboard.value) {
        return '重生成全剧会重新分配角色、场景与道具编号，将清空本项目已生成的资产与分镜。'
      }
      return ''
    }
    if (regenMode.value === 'append') {
      if (hasDownstreamAssets.value) {
        return '若新的一集引入了新角色、场景或道具，续写完成后建议到资产页重新识别补充。'
      }
      return ''
    }
    if (regenMode.value === 'episode') {
      if (hasEpisodeStoryboard.value) {
        return `重写第 ${number.value} 集后，本集已生成的分镜将被清空，其余集数不受影响。`
      }
      if (hasDownstreamAssets.value) {
        return '角色与场景编号保持不变；重写完成后如出场人物有变动，建议到资产页核对。'
      }
    }
    return ''
  })

  function sidebarEpisodeTitle(index: number): string {
    const saved = options.project.value.episodes[index]
    if (saved?.title?.trim()) return saved.title
    const planned = outlineEpisodesByNumber.value.get(index)?.title?.trim()
    if (planned) return planned
    return readEpisode(options.project.value, index).title
  }

  function episodeStatus(index: number): EpisodeGenerationStatus {
    const ep = backendEpisodesByNumber.value.get(index)
    const localScript = options.project.value.episodes[index]?.script?.trim() ?? ''
    return resolveEpisodeGenerationStatus({
      episodeNumber: index,
      writingEpisodeNumber: writingEpisodeNumber.value,
      hasWrittenScript: Boolean(ep?.script?.trim() || localScript),
      warningCount: ep?.warnings?.length ?? 0,
    })
  }

  function episodeStatusLabel(status: EpisodeGenerationStatus): string {
    switch (status) {
      case 'writing':
        return '正在撰写中'
      case 'warning':
        return '已完成，有质量门提醒'
      case 'completed':
        return '已完成'
      case 'pending':
      default:
        return '等待撰写'
    }
  }

  function canLeave() {
    if (!dirty.value) return true
    ui.notify('请先保存或取消当前编辑', 'info')
    return false
  }

  function startEdit() {
    if (busy.value) return
    if (options.project.value.persisted && !episode.value.script.trim()) return
    draft.value = { ...episode.value }
    if (backendEpisode.value?.scenes.length) {
      const cloned = cloneScenes(backendEpisode.value.scenes)
      structuredDraft.value = cloned
      structuredSnapshot.value = JSON.stringify(cloned)
    } else {
      structuredDraft.value = undefined
      structuredSnapshot.value = ''
    }
  }

  function selectEpisode(value: number) {
    if (value === number.value || !canLeave()) return
    clearEditDraft()
    number.value = value
  }

  async function addEpisode() {
    if (!canLeave() || busy.value) return
    if (hasBackendScript.value) {
      openRegen('append')
      return
    }
    if (options.project.value.persisted) return
    const added = studio.appendEpisode(options.project.value.id)
    if (added === undefined) return
    clearEditDraft()
    number.value = added
    await nextTick()
    const list = options.episodeList.value
    if (list) list.scrollTop = list.scrollHeight
  }

  async function save() {
    if (!draft.value || busy.value) return
    if (structuredDraft.value) {
      if (structuredError.value) {
        ui.notify(structuredError.value, 'info')
        return
      }
      const cleanTitle = draft.value.title.trim()
      const cleanScenes = normalizeScenes(structuredDraft.value)
      if (options.project.value.persisted) {
        try {
          await saveStructuredEpisodeApi(options.project.value.id, draft.value.number, cleanTitle, cleanScenes)
        } catch (error) {
          ui.notify(apiErrorMessage(error), 'error')
          return
        }
      }
      if (studio.saveStructuredEpisode(options.project.value.id, draft.value.number, cleanTitle, cleanScenes)) {
        clearEditDraft()
        ui.notify('本集剧本已保存并同步结构化数据', 'success')
      }
      return
    }
    if (studio.saveEpisode(options.project.value.id, draft.value)) clearEditDraft()
  }

  function openRegen(mode: ScriptRegenMode) {
    if (!canLeave() || busy.value) return
    regenFeedback.value = ''
    regenMode.value = mode
  }

  async function submitRegen() {
    const mode = regenMode.value
    if (!mode || busy.value) return
    if (mode === 'story' ? !canRegenerateStory.value : !options.project.value.scriptResult) return

    const feedback = regenFeedback.value.trim()
    regenMode.value = null
    submittingJob.value = true

    try {
      if (mode === 'episode') {
        const targetNumber = number.value
        const accepted = await startRewriteEpisode(options.project.value.id, targetNumber, feedback)
        clearEditDraft()
        regenFeedback.value = ''
        scriptJobs.trackScriptJob(options.project.value.id, accepted.job, { targetEpisodeNumber: targetNumber })
        ui.notify(`已提交第 ${targetNumber} 集重写任务，正在后台生成`, 'info')
        return
      }

      if (mode === 'append') {
        const nextNumber = total.value + 1
        const accepted = await startAppendEpisode(options.project.value.id, feedback)
        clearEditDraft()
        regenFeedback.value = ''
        scriptJobs.trackScriptJob(options.project.value.id, accepted.job, {
          onCompleted: async (detail) => {
            const latest = detail.episodes[detail.episodes.length - 1]?.number ?? nextNumber
            number.value = latest
            await nextTick()
            const list = options.episodeList.value
            if (list) list.scrollTop = list.scrollHeight
          },
        })
        ui.notify(`已提交第 ${nextNumber} 集续写任务，完成后将自动切换`, 'info')
        return
      }

      const accepted = await startRegenerateStory(options.project.value.id, feedback)
      clearEditDraft()
      regenFeedback.value = ''
      number.value = 1
      scriptJobs.trackScriptJob(options.project.value.id, accepted.job)
      ui.notify('已开始生成全剧剧本，每写完一集将实时呈现', 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      submittingJob.value = false
    }
  }

  async function resumeMissingEpisodes() {
    if (busy.value || missingEpisodeCount.value <= 0) return
    const missing = missingEpisodeCount.value
    submittingJob.value = true
    try {
      const accepted = await startResumeScript(options.project.value.id)
      clearEditDraft()
      scriptJobs.trackScriptJob(options.project.value.id, accepted.job)
      ui.notify(`已开始续写剩余 ${missing} 集剧本，每写完一集将实时呈现`, 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      submittingJob.value = false
    }
  }

  function dismissJobError() {
    scriptJobs.dismiss(options.project.value.id)
  }

  onBeforeRouteLeave((to) => {
    if (!canLeave()) return false
    if (to.params.projectId === options.project.value.id) {
      if (scriptJobRunning.value) {
        ui.notify('剧本正在后台生成中，请等本轮完成后再进入下一步', 'info')
        return false
      }
      studio.confirmScript(options.project.value.id)
      if (options.project.value.persisted) {
        void confirmScriptApi(options.project.value.id).catch(() => {})
      }
    }
  })

  onBeforeRouteUpdate(canLeave)

  return {
    number,
    draft,
    structuredDraft,
    regenMode,
    regenFeedback,
    submittingJob,
    activeJob,
    scriptJobRunning,
    scriptJobFailed,
    busy,
    outline,
    total,
    completedEpisodeCount,
    plannedEpisodeCount,
    showFullScriptCounter,
    elapsedLabel,
    writingEpisodeNumber,
    episode,
    currentOutlineEpisode,
    episodeWarnings,
    missingEpisodeCount,
    episodeLabel,
    displayEpisodeTitle,
    isStructuredEditing,
    structuredError,
    estimatedSeconds,
    dirty,
    wordCount,
    hasBackendScript,
    showEpisodeStatusIcons,
    canRegenerateStory,
    canRewriteEpisode,
    isCurrentEpisodeRewriting,
    regenOpen,
    regenTitle,
    regenDescription,
    regenWarning,
    sidebarEpisodeTitle,
    episodeStatus,
    episodeStatusLabel,
    clearEditDraft,
    startEdit,
    selectEpisode,
    addEpisode,
    save,
    openRegen,
    submitRegen,
    resumeMissingEpisodes,
    dismissJobError,
  }
}

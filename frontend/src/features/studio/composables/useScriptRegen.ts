import { computed, nextTick, ref, type ComputedRef, type Ref } from 'vue'
import { useUiStore } from '@/stores/ui'
import {
  apiErrorMessage,
  startAppendEpisode,
  startRegenerateStory,
  startResumeScript,
  startRewriteEpisode,
} from '../api'
import type { BackendOutline } from '../api-types'
import { useScriptJobStore } from '../script-job-store'
import type { StudioProject } from '../studio-project'
import { useStudioStore } from '../studio-store'

export type ScriptRegenMode = 'episode' | 'story' | 'append'

interface UseScriptRegenOptions {
  project: ComputedRef<StudioProject>
  episodeNumber: Ref<number>
  episodeList: Ref<HTMLElement | undefined>
  outline: ComputedRef<BackendOutline | undefined>
  total: ComputedRef<number>
  missingEpisodeCount: ComputedRef<number>
  hasBackendScript: ComputedRef<boolean>
  scriptJobRunning: ComputedRef<boolean>
  canLeave: () => boolean
  clearEditDraft: () => void
}

export function useScriptRegen(options: UseScriptRegenOptions) {
  const studio = useStudioStore()
  const scriptJobs = useScriptJobStore()
  const ui = useUiStore()

  const regenMode = ref<ScriptRegenMode | null>(null)
  const regenFeedback = ref('')
  const submittingJob = ref(false)

  const busy = computed(() => options.scriptJobRunning.value || submittingJob.value)

  const canRegenerateStory = computed(() =>
    Boolean(
      options.project.value.persisted
      && (options.project.value.scriptResult || options.project.value.sourceText?.trim()),
    ),
  )

  const canRewriteEpisode = computed(() => {
    const outlineEpisodes = options.outline.value?.episodes
    if (!Array.isArray(outlineEpisodes)) return false
    return outlineEpisodes.some((item) => item.number === options.episodeNumber.value)
  })

  const hasDownstreamAssets = computed(() => !!options.project.value.assets?.length)
  const hasEpisodeStoryboard = computed(() => !!options.project.value.storyboards?.[options.episodeNumber.value])
  const hasAnyStoryboard = computed(
    () => !!options.project.value.storyboards && Object.keys(options.project.value.storyboards).length > 0,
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
    if (regenMode.value === 'story') return options.hasBackendScript.value ? '重生成全剧剧本' : '生成全剧剧本'
    if (regenMode.value === 'append') return `新增第 ${options.total.value + 1} 集`
    return `重写第 ${options.episodeNumber.value} 集`
  })

  const regenDescription = computed(() => {
    if (regenMode.value === 'story') {
      return options.hasBackendScript.value
        ? '将重新规划全剧分集大纲与人物场景编号，并重写所有集数；生成过程在页内实时推进，不阻挡浏览。'
        : '将根据项目原稿重新规划分集大纲并逐集撰写正文，完成后自动同步到页面。'
    }
    if (regenMode.value === 'append') {
      return `沿用当前全剧大纲与人物场景编号，承接第 ${options.total.value} 集结尾续写新的一集。`
    }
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
        return `重写第 ${options.episodeNumber.value} 集后，本集已生成的分镜将被清空，其余集数不受影响。`
      }
      if (hasDownstreamAssets.value) {
        return '角色与场景编号保持不变；重写完成后如出场人物有变动，建议到资产页核对。'
      }
    }
    return ''
  })

  function openRegen(mode: ScriptRegenMode) {
    if (!options.canLeave() || busy.value) return
    regenFeedback.value = ''
    regenMode.value = mode
  }

  async function addEpisode() {
    if (!options.canLeave() || busy.value) return
    if (options.hasBackendScript.value) {
      openRegen('append')
      return
    }
    if (options.project.value.persisted) return
    const added = studio.appendEpisode(options.project.value.id)
    if (added === undefined) return
    options.clearEditDraft()
    options.episodeNumber.value = added
    await nextTick()
    const list = options.episodeList.value
    if (list) list.scrollTop = list.scrollHeight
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
        const targetNumber = options.episodeNumber.value
        const accepted = await startRewriteEpisode(options.project.value.id, targetNumber, feedback)
        options.clearEditDraft()
        regenFeedback.value = ''
        scriptJobs.trackScriptJob(options.project.value.id, accepted.job, { targetEpisodeNumber: targetNumber })
        ui.notify(`已提交第 ${targetNumber} 集重写任务，正在后台生成`, 'info')
        return
      }

      if (mode === 'append') {
        const nextNumber = options.total.value + 1
        const accepted = await startAppendEpisode(options.project.value.id, feedback)
        options.clearEditDraft()
        regenFeedback.value = ''
        scriptJobs.trackScriptJob(options.project.value.id, accepted.job, {
          onCompleted: async (detail) => {
            const latest = detail.episodes[detail.episodes.length - 1]?.number ?? nextNumber
            options.episodeNumber.value = latest
            await nextTick()
            const list = options.episodeList.value
            if (list) list.scrollTop = list.scrollHeight
          },
        })
        ui.notify(`已提交第 ${nextNumber} 集续写任务，完成后将自动切换`, 'info')
        return
      }

      const accepted = await startRegenerateStory(options.project.value.id, feedback)
      options.clearEditDraft()
      regenFeedback.value = ''
      options.episodeNumber.value = 1
      scriptJobs.trackScriptJob(options.project.value.id, accepted.job)
      ui.notify('已开始生成全剧剧本，每写完一集将实时呈现', 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      submittingJob.value = false
    }
  }

  async function resumeMissingEpisodes() {
    if (busy.value || options.missingEpisodeCount.value <= 0) return
    const missing = options.missingEpisodeCount.value
    submittingJob.value = true
    try {
      const accepted = await startResumeScript(options.project.value.id)
      options.clearEditDraft()
      scriptJobs.trackScriptJob(options.project.value.id, accepted.job)
      ui.notify(`已开始续写剩余 ${missing} 集剧本，每写完一集将实时呈现`, 'info')
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      submittingJob.value = false
    }
  }

  return {
    regenMode,
    regenFeedback,
    submittingJob,
    busy,
    canRegenerateStory,
    canRewriteEpisode,
    regenOpen,
    regenTitle,
    regenDescription,
    regenWarning,
    openRegen,
    addEpisode,
    submitRegen,
    resumeMissingEpisodes,
  }
}

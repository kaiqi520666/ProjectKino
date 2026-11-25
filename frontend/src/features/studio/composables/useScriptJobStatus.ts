import { computed, type ComputedRef, type Ref } from 'vue'
import { useElapsedTicker } from '@/composables/useElapsedTicker'
import type { BackendOutlineEpisode } from '../api-types'
import {
  formatElapsedSeconds,
  parseWritingEpisodeNumber,
  resolveEpisodeGenerationStatus,
  type EpisodeGenerationStatus,
} from '../script-job-helpers'
import { useScriptJobStore } from '../script-job-store'
import { readEpisode, type StudioProject } from '../studio-project'

interface UseScriptJobStatusOptions {
  project: ComputedRef<StudioProject>
  episodeNumber: Ref<number>
}

export function useScriptJobStatus(options: UseScriptJobStatusOptions) {
  const scriptJobs = useScriptJobStore()

  const activeJob = computed(() => scriptJobs.getJob(options.project.value.id))
  const scriptJobRunning = computed(() => activeJob.value?.status === 'running')
  const scriptJobFailed = computed(() => activeJob.value?.status === 'failed')
  const nowTick = useElapsedTicker(scriptJobRunning)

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

  const backendEpisodesByNumber = computed(() => {
    const map = new Map<number, NonNullable<StudioProject['scriptResult']>['episodes'][number]>()
    for (const item of options.project.value.scriptResult?.episodes ?? []) {
      map.set(item.number, item)
    }
    return map
  })

  const episode = computed(() => readEpisode(options.project.value, options.episodeNumber.value))
  const backendEpisode = computed(() => backendEpisodesByNumber.value.get(options.episodeNumber.value))
  const currentOutlineEpisode = computed(() => outlineEpisodesByNumber.value.get(options.episodeNumber.value))
  const episodeWarnings = computed(() => backendEpisode.value?.warnings ?? [])
  const missingEpisodeCount = computed(() => {
    if (!options.project.value.persisted || !outline.value) return 0
    return Math.max(0, plannedEpisodeCount.value - completedEpisodeCount.value)
  })
  const episodeLabel = computed(() => `第 ${options.episodeNumber.value} 集`)
  const displayEpisodeTitle = computed(() => {
    if (episode.value.title && episode.value.title !== episodeLabel.value) return episode.value.title
    const plannedTitle = currentOutlineEpisode.value?.title?.trim()
    if (plannedTitle && plannedTitle !== episodeLabel.value) return plannedTitle
    return ''
  })

  const hasBackendScript = computed(() => !!options.project.value.scriptResult)
  const showEpisodeStatusIcons = computed(() =>
    Boolean(options.project.value.persisted || hasBackendScript.value || scriptJobRunning.value),
  )
  const isCurrentEpisodeRewriting = computed(
    () =>
      scriptJobRunning.value
      && activeJob.value?.jobType === 'episode_rewrite'
      && writingEpisodeNumber.value === options.episodeNumber.value,
  )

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

  function dismissJobError() {
    scriptJobs.dismiss(options.project.value.id)
  }

  return {
    activeJob,
    scriptJobRunning,
    scriptJobFailed,
    outline,
    total,
    completedEpisodeCount,
    plannedEpisodeCount,
    showFullScriptCounter,
    elapsedLabel,
    writingEpisodeNumber,
    episode,
    backendEpisode,
    currentOutlineEpisode,
    episodeWarnings,
    missingEpisodeCount,
    episodeLabel,
    displayEpisodeTitle,
    hasBackendScript,
    showEpisodeStatusIcons,
    isCurrentEpisodeRewriting,
    sidebarEpisodeTitle,
    episodeStatus,
    episodeStatusLabel,
    dismissJobError,
  }
}

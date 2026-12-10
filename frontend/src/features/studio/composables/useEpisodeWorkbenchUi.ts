import { computed, onBeforeUnmount, onMounted, ref, type ComputedRef, type Ref } from 'vue'
import { useRouter } from 'vue-router'
import { useElapsedTicker } from '@/composables/useElapsedTicker'
import { apiErrorMessage } from '@/lib/api-error'
import { useUiStore } from '@/stores/ui'
import {
  findClipStaleAssetReferences,
  findEpisodeMissingAssetImages,
  type StaleAssetReference,
} from '../storyboard-asset-readiness'
import { formatElapsedSeconds } from '../storyboard-job-helpers'
import type { EpisodeStoryboardJobSnapshot } from '../storyboard-job-store'
import { isEpisodeNumber, type StudioProject } from '../studio-project'
import type { StoryboardClip } from '../studio-storyboard'

export interface UseEpisodeWorkbenchUiOptions {
  project: ComputedRef<StudioProject>
  projectName: ComputedRef<string>
  episodeNumber: ComputedRef<number>
  totalEpisodes: ComputedRef<number>
  clips: ComputedRef<StoryboardClip[]>
  clip: ComputedRef<StoryboardClip | undefined>
  selectedId: Ref<number | undefined>
  neighborEpisodes: ComputedRef<{ prev: number | null; next: number | null }>
  episodeJob: ComputedRef<EpisodeStoryboardJobSnapshot | undefined>
  anyDialogOpen: ComputedRef<boolean>
  isClipGenerating: (clip?: StoryboardClip) => boolean
  flushPromptSave: () => Promise<void>
  stopRefAudio: () => void
  openBatchDialog: (initialIds?: string[]) => void | Promise<void>
}

export function useEpisodeWorkbenchUi(options: UseEpisodeWorkbenchUiOptions) {
  const router = useRouter()
  const ui = useUiStore()

  const pickerOpen = ref(false)
  const selectMode = ref(false)
  const checkedClipIds = ref<string[]>([])
  const checkedSet = computed(() => new Set(checkedClipIds.value))
  const canvasImportOpen = ref(false)
  const canvasImportClip = ref<{ backendId: string; index: number } | null>(null)
  const previewClip = ref<{
    id: number
    src: string
    poster?: string
    title?: string
    downloadName?: string
    sourceId?: string | null
  } | null>(null)
  const previewOpen = computed({
    get: () => previewClip.value !== null,
    set: (value: boolean) => {
      if (!value) previewClip.value = null
    },
  })

  const episodeMissingAssets = computed(() =>
    findEpisodeMissingAssetImages(options.project.value, options.episodeNumber.value),
  )

  const staleAssetsByClipId = computed(() => {
    const map = new Map<number, StaleAssetReference[]>()
    const assets = options.project.value.assets ?? []
    for (const item of options.clips.value) {
      const stale = findClipStaleAssetReferences(item, assets)
      if (stale.length > 0) map.set(item.id, stale)
    }
    return map
  })

  const staleClipIds = computed(() => new Set(staleAssetsByClipId.value.keys()))
  const currentClipStaleAssets = computed(() =>
    options.clip.value ? (staleAssetsByClipId.value.get(options.clip.value.id) ?? []) : [],
  )

  const episodeJobTitle = computed(() => {
    const action = options.episodeJob.value?.action
    if (action === 'compose') return `正在合成第 ${options.episodeNumber.value} 集完整视频`
    if (action === 'clip_regenerate') return '正在重生成片段分镜'
    if (action === 'clip_create') return `正在为第 ${options.episodeNumber.value} 集 AI 生成新片段`
    return `正在拆解第 ${options.episodeNumber.value} 集分镜`
  })

  const nowMs = useElapsedTicker(() => options.episodeJob.value?.status === 'running')
  const elapsedLabel = computed(() =>
    options.episodeJob.value?.status === 'running'
      ? formatElapsedSeconds(Math.floor((nowMs.value - options.episodeJob.value.startedAt) / 1000))
      : '',
  )

  async function openCanvasImport(targetClip?: StoryboardClip | null) {
    if (!options.project.value.persisted) return
    try {
      await options.flushPromptSave()
    } catch (error) {
      ui.notify(`分镜提示词尚未保存成功：${apiErrorMessage(error)}`, 'error')
    }
    canvasImportClip.value = targetClip?.backendId
      ? { backendId: targetClip.backendId, index: targetClip.id }
      : null
    canvasImportOpen.value = true
  }

  async function switchEpisode(targetNumber: number) {
    if (!isEpisodeNumber(targetNumber, options.totalEpisodes.value) || targetNumber === options.episodeNumber.value) return
    options.stopRefAudio()
    try {
      await options.flushPromptSave()
    } catch (error) {
      ui.notify(`分镜提示词保存失败：${apiErrorMessage(error)}`, 'error')
      return
    }
    await router.push({
      name: 'studio-episode',
      params: { projectId: options.project.value.id, episode: targetNumber },
    })
  }

  function handleEpisodeKeydown(event: KeyboardEvent) {
    if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
    if (options.anyDialogOpen.value || pickerOpen.value || previewOpen.value) return
    const activeEl = document.activeElement as HTMLElement | null
    if (
      activeEl
      && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA' || activeEl.isContentEditable)
    ) {
      return
    }
    const target = event.key === 'ArrowLeft' ? options.neighborEpisodes.value.prev : options.neighborEpisodes.value.next
    if (target !== null) {
      event.preventDefault()
      void switchEpisode(target)
    }
  }

  onMounted(() => window.addEventListener('keydown', handleEpisodeKeydown))
  onBeforeUnmount(() => window.removeEventListener('keydown', handleEpisodeKeydown))

  function openClipPreview(item: { id: number; backendId?: string; videoUrl?: string; previewUrl?: string }) {
    if (!item.videoUrl) return
    options.selectedId.value = item.id
    const ep = String(options.episodeNumber.value).padStart(2, '0')
    const seg = String(item.id).padStart(2, '0')
    previewClip.value = {
      id: item.id,
      src: item.videoUrl,
      poster: item.previewUrl,
      title: `${options.projectName.value} · 第${options.episodeNumber.value}集 片段${item.id}`,
      downloadName: `${options.projectName.value}_第${ep}集_片段${seg}`,
      sourceId: item.backendId ?? null,
    }
  }

  function openRefVideoPreview(url: string, previewTitle: string) {
    options.stopRefAudio()
    previewClip.value = {
      id: 0,
      src: url,
      title: previewTitle,
      downloadName: `${options.projectName.value}_${previewTitle}`,
    }
  }

  function toggleSelectMode() {
    selectMode.value = !selectMode.value
    if (!selectMode.value) checkedClipIds.value = []
  }

  function toggleClipCheck(item: StoryboardClip) {
    if (!item.backendId || options.isClipGenerating(item)) return
    const id = item.backendId
    checkedClipIds.value = checkedSet.value.has(id)
      ? checkedClipIds.value.filter((v) => v !== id)
      : [...checkedClipIds.value, id]
  }

  function openBatchFromSelection() {
    if (!checkedClipIds.value.length) return
    void options.openBatchDialog([...checkedClipIds.value])
  }

  function resetUiState() {
    pickerOpen.value = false
    canvasImportOpen.value = false
    canvasImportClip.value = null
    selectMode.value = false
    checkedClipIds.value = []
    previewClip.value = null
  }

  return {
    pickerOpen,
    selectMode,
    checkedClipIds,
    checkedSet,
    canvasImportOpen,
    canvasImportClip,
    previewClip,
    previewOpen,
    episodeMissingAssets,
    staleClipIds,
    currentClipStaleAssets,
    episodeJobTitle,
    elapsedLabel,
    openCanvasImport,
    switchEpisode,
    openClipPreview,
    openRefVideoPreview,
    toggleSelectMode,
    toggleClipCheck,
    openBatchFromSelection,
    resetUiState,
  }
}

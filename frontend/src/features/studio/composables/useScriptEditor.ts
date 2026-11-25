import { computed, ref, watch, type ComputedRef, type Ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import { confirmScriptApi, saveStructuredEpisodeApi } from '../api'
import type { BackendOutline, BackendScene } from '../api-types'
import {
  cloneScenes,
  normalizeScenes,
  renderStructuredScript,
  scenesSeconds,
  validateStructuredScenes,
} from '../script-structure'
import type { StudioEpisode, StudioProject } from '../studio-project'
import { useStudioStore } from '../studio-store'

interface UseScriptEditorOptions {
  project: ComputedRef<StudioProject>
  episodeNumber: Ref<number>
  episode: ComputedRef<StudioEpisode>
  backendEpisode: ComputedRef<NonNullable<StudioProject['scriptResult']>['episodes'][number] | undefined>
  outline: ComputedRef<BackendOutline | undefined>
  scriptJobRunning: ComputedRef<boolean>
  busy: ComputedRef<boolean>
}

export function useScriptEditor(options: UseScriptEditorOptions) {
  const studio = useStudioStore()
  const ui = useUiStore()

  const draft = ref<StudioEpisode>()
  const structuredDraft = ref<BackendScene[]>()
  const structuredSnapshot = ref('')

  function clearEditDraft() {
    draft.value = undefined
    structuredDraft.value = undefined
    structuredSnapshot.value = ''
  }

  watch(
    options.scriptJobRunning,
    (running) => {
      if (running) clearEditDraft()
    },
    { immediate: true },
  )

  const isStructuredEditing = computed(() => !!draft.value && !!structuredDraft.value)
  const structuredError = computed(() => {
    if (!structuredDraft.value) return null
    return validateStructuredScenes(normalizeScenes(structuredDraft.value))
  })
  const estimatedSeconds = computed(() => {
    if (structuredDraft.value) return scenesSeconds(normalizeScenes(structuredDraft.value))
    if (options.backendEpisode.value) return options.backendEpisode.value.seconds
    return null
  })
  const previewScript = computed(() => {
    if (structuredDraft.value) {
      return renderStructuredScript(normalizeScenes(structuredDraft.value), options.outline.value)
    }
    return draft.value?.script ?? options.episode.value.script
  })
  const dirty = computed(() => {
    if (!draft.value) return false
    if (structuredDraft.value) {
      return (
        draft.value.title !== options.episode.value.title
        || JSON.stringify(structuredDraft.value) !== structuredSnapshot.value
      )
    }
    return draft.value.title !== options.episode.value.title || draft.value.script !== options.episode.value.script
  })
  const wordCount = computed(() => [...previewScript.value].filter((char) => !/\s/u.test(char)).length)

  function canLeave() {
    if (!dirty.value) return true
    ui.notify('请先保存或取消当前编辑', 'info')
    return false
  }

  function startEdit() {
    if (options.busy.value) return
    if (options.project.value.persisted && !options.episode.value.script.trim()) return
    draft.value = { ...options.episode.value }
    if (options.backendEpisode.value?.scenes.length) {
      const cloned = cloneScenes(options.backendEpisode.value.scenes)
      structuredDraft.value = cloned
      structuredSnapshot.value = JSON.stringify(cloned)
    } else {
      structuredDraft.value = undefined
      structuredSnapshot.value = ''
    }
  }

  function selectEpisode(value: number) {
    if (value === options.episodeNumber.value || !canLeave()) return
    clearEditDraft()
    options.episodeNumber.value = value
  }

  async function save() {
    if (!draft.value || options.busy.value) return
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

  onBeforeRouteLeave((to) => {
    if (!canLeave()) return false
    if (to.params.projectId === options.project.value.id) {
      if (options.scriptJobRunning.value) {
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
    draft,
    structuredDraft,
    isStructuredEditing,
    structuredError,
    estimatedSeconds,
    dirty,
    wordCount,
    canLeave,
    clearEditDraft,
    startEdit,
    selectEpisode,
    save,
  }
}

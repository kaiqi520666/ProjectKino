import { computed, onMounted, ref, type ComputedRef } from 'vue'
import { formatBatchCollectSummary, isCollectableMediaUrl } from '@/features/assets/user-assets-helpers'
import { useUserAssetsStore } from '@/features/assets/user-assets-store'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import type { StudioProject } from '../studio-project'
import type { StoryboardClip } from '../studio-storyboard'

interface UseEpisodeLibraryActionsOptions {
  project: ComputedRef<StudioProject>
  projectName: ComputedRef<string>
  episodeNumber: ComputedRef<number>
  clips: ComputedRef<StoryboardClip[]>
  checkedSet: ComputedRef<Set<string>>
}

export function useEpisodeLibraryActions(options: UseEpisodeLibraryActionsOptions) {
  const userAssets = useUserAssetsStore()
  const ui = useUiStore()

  const batchCollectingClips = ref(false)

  onMounted(() => {
    if (options.project.value.persisted) {
      void userAssets.ensureLoaded().catch(() => {})
    }
  })

  const checkedCollectableClips = computed(() =>
    options.clips.value.filter(
      (item) =>
        Boolean(item.backendId)
        && options.checkedSet.value.has(item.backendId!)
        && isCollectableMediaUrl(item.videoUrl),
    ),
  )

  function clipVideoTitle(item: StoryboardClip): string {
    return `${options.projectName.value} · 第${options.episodeNumber.value}集 片段${item.id}`
  }

  async function collectSelectedClips() {
    if (!options.project.value.persisted || batchCollectingClips.value || !checkedCollectableClips.value.length) {
      return
    }
    batchCollectingClips.value = true
    try {
      const result = await userAssets.collectBatchMediaAssets(
        checkedCollectableClips.value.map((item) => {
          const videoTitle = clipVideoTitle(item)
          return {
            kind: 'video' as const,
            title: videoTitle,
            mediaUrl: item.videoUrl,
            mediaKey: null,
            mediaName: `${videoTitle}.mp4`,
            sourceType: 'studio' as const,
            sourceId: item.backendId ?? null,
          }
        }),
      )
      const feedback = formatBatchCollectSummary(result)
      ui.notify(feedback.message, feedback.tone)
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
    } finally {
      batchCollectingClips.value = false
    }
  }

  return {
    batchCollectingClips,
    checkedCollectableClips,
    collectSelectedClips,
  }
}

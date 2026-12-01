<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useElapsedTicker } from '@/composables/useElapsedTicker'
import { Clapperboard, Sparkles } from 'lucide-vue-next'
import EmptyState from '@/components/business/EmptyState.vue'
import MediaHistoryDialog from '@/components/business/MediaHistoryDialog.vue'
import UiButton from '@/components/ui/UiButton.vue'
import VideoPreview from '@/components/ui/VideoPreview.vue'
import AssetLibraryDialog from '@/features/assets/AssetLibraryDialog.vue'
import { defaultSegmentDuration } from '../components/drama-creation'
import EpisodeActionDialogs from '../components/EpisodeActionDialogs.vue'
import EpisodeAssetsSidebar from '../components/EpisodeAssetsSidebar.vue'
import EpisodeClipPromptPanel from '../components/EpisodeClipPromptPanel.vue'
import EpisodeClipReferences from '../components/EpisodeClipReferences.vue'
import EpisodeClipStrip from '../components/EpisodeClipStrip.vue'
import EpisodeJobBanners from '../components/EpisodeJobBanners.vue'
import EpisodeToolbar from '../components/EpisodeToolbar.vue'
import StudioBatchVideoDialog from '../components/StudioBatchVideoDialog.vue'
import StudioImportToCanvasDialog from '../components/StudioImportToCanvasDialog.vue'
import { useClipPromptSync } from '../composables/useClipPromptSync'
import { useClipReferences } from '../composables/useClipReferences'
import { useClipStoryboardGrid } from '../composables/useClipStoryboardGrid'
import { storeToRefs } from 'pinia'
import { useModelCatalogStore } from '@/stores/modelCatalog'
import { useEpisodeLibraryActions } from '../composables/useEpisodeLibraryActions'
import { useEpisodeStoryboardActions } from '../composables/useEpisodeStoryboardActions'
import { useEpisodeVideoBatch } from '../composables/useEpisodeVideoBatch'
import {
  findClipStaleAssetReferences,
  findEpisodeMissingAssetImages,
  type StaleAssetReference,
} from '../storyboard-asset-readiness'
import { computeStoryboardLocks, formatElapsedSeconds } from '../storyboard-job-helpers'
import { useStoryboardJobStore } from '../storyboard-job-store'
import {
  buildEpisodeNavItems,
  episodeLabel,
  isEpisodeNumber,
  readEpisode,
  resolveNeighborEpisodes,
  type StudioProject,
} from '../studio-project'
import type { StoryboardClip } from '../studio-storyboard'

const props = defineProps<{ project: StudioProject }>()
const route = useRoute()
const router = useRouter()
const storyboardJobs = useStoryboardJobStore()
const modelCatalog = useModelCatalogStore()
const { imageModels, videoModels } = storeToRefs(modelCatalog)
const { ensureLoaded: ensureModelCatalog } = modelCatalog

const projectRef = computed(() => props.project)
const number = computed(() => Number(route.params.episode))
const totalEpisodes = computed(() => props.project.creation.settings.episodeCount)
const episode = computed(() =>
  isEpisodeNumber(number.value, totalEpisodes.value)
    ? readEpisode(props.project, number.value)
    : null,
)
const projectName = computed(() => props.project.creation.settings.name)
const episodeIndex = computed(() => (episode.value ? `第 ${episode.value.number} 集` : '本集不存在'))
const episodeName = computed(() => episode.value?.title.trim() ?? '')
const title = computed(() => `${projectName.value} · ${episode.value ? episodeLabel(episode.value) : episodeIndex.value}`)
const cap = computed(() => props.project.creation.settings.maxSegmentDuration ?? defaultSegmentDuration)
const storyboard = computed(() => (episode.value ? props.project.storyboards?.[number.value] : undefined))
const clips = computed(() => storyboard.value?.clips ?? [])
const selectedId = ref<number>()
const clip = computed(() => clips.value.find(({ id }) => selectedId.value === id) ?? clips.value[0])
const episodeMissingAssets = computed(() =>
  findEpisodeMissingAssetImages(props.project, number.value),
)
const staleAssetsByClipId = computed(() => {
  const map = new Map<number, StaleAssetReference[]>()
  const assets = props.project.assets ?? []
  for (const item of clips.value) {
    const stale = findClipStaleAssetReferences(item, assets)
    if (stale.length > 0) {
      map.set(item.id, stale)
    }
  }
  return map
})
const staleClipIds = computed(() => new Set(staleAssetsByClipId.value.keys()))
const currentClipStaleAssets = computed(() =>
  clip.value ? (staleAssetsByClipId.value.get(clip.value.id) ?? []) : [],
)
const selectedClipIndex = computed(() =>
  clip.value ? clips.value.findIndex((item) => item.id === clip.value!.id) : -1,
)
const readyCount = computed(() => clips.value.filter(({ videoUrl }) => videoUrl).length)
const missingVideoCount = computed(() => clips.value.filter(({ videoUrl, backendId }) => backendId && !videoUrl).length)

const episodeNavItems = computed(() => buildEpisodeNavItems(props.project))
const neighborEpisodes = computed(() => resolveNeighborEpisodes(number.value, totalEpisodes.value))

const pickerOpen = ref(false)
const selectMode = ref(false)
const checkedClipIds = ref<string[]>([])
const submittingAction = ref(false)
const reorderingClips = ref(false)
const previewClip = ref<{ id: number; src: string; poster?: string; title?: string; sourceId?: string | null } | null>(null)
const previewOpen = computed({
  get: () => previewClip.value !== null,
  set: (value: boolean) => {
    if (!value) previewClip.value = null
  },
})
const refAudioEl = useTemplateRef<HTMLAudioElement>('refAudioEl')
const clipStrip = useTemplateRef<InstanceType<typeof EpisodeClipStrip>>('clipStrip')

const episodeJob = computed(() => storyboardJobs.getEpisodeJob(props.project.id, number.value))
const locks = computed(() =>
  computeStoryboardLocks({
    episodeNumber: number.value,
    job: episodeJob.value,
    clipGenerating: false,
    syncing: submittingAction.value,
    reordering: reorderingClips.value,
  }),
)
const checkedSet = computed(() => new Set(checkedClipIds.value))

let flushPromptSaveFn: () => Promise<void> = async () => {}
let isCurrentClipLockedFn: () => boolean = () => false

const {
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
} = useEpisodeVideoBatch({
  project: projectRef,
  episodeNumber: number,
  clips,
  clip,
  videoModels,
  ensureModelCatalog,
  isEpisodeActionsLocked: () => locks.value.episodeActionsLocked,
  isCurrentClipLocked: () => isCurrentClipLockedFn(),
  flushPromptSave: () => flushPromptSaveFn(),
  onAfterBatchSubmitted: () => {
    selectMode.value = false
    checkedClipIds.value = []
  },
})

const gridGeneratingRef = computed(() => grid.isCurrentClipGridGenerating.value)

const currentClipLocked = computed(() =>
  Boolean(
    submittingAction.value
    || isClipGenerating(clip.value)
    || gridGeneratingRef.value
    || locks.value.isClipLocked(clip.value?.backendId),
  ),
)
isCurrentClipLockedFn = () => currentClipLocked.value

const { flushPromptSave, updatePrompt, commitClipDuration } = useClipPromptSync({
  project: projectRef,
  episodeNumber: number,
  clip,
  currentClipLocked,
  isClipGenerating,
})
flushPromptSaveFn = flushPromptSave

const {
  assetGroups,
  references,
  promptReferences,
  usedReferenceKeys,
  remainingRefCaps,
  playingRefAudioId,
  stopRefAudio,
  toggleRefAudio,
  addReferenceLibraryItems,
  removeReferenceAsset,
  switchReferenceVariant,
} = useClipReferences({
  project: projectRef,
  episodeNumber: number,
  storyboard,
  clip,
  currentVideoModel,
  isLocked: () => currentClipLocked.value,
  flushPromptSave,
  audioElement: refAudioEl,
})

const grid = useClipStoryboardGrid({
  project: projectRef,
  clips,
  clip,
  references,
  selectedRatio,
  imageModels,
  ensureModelCatalog,
  flushPromptSave,
})

const {
  batchCollectingClips,
  checkedCollectableClips,
  collectSelectedClips,
} = useEpisodeLibraryActions({
  project: projectRef,
  projectName,
  episodeNumber: number,
  clips,
  checkedSet,
})

const canCompose = computed(
  () =>
    clips.value.length > 0
    && readyCount.value === clips.value.length
    && !locks.value.episodeActionsLocked
    && !hasActiveVideoJobs.value,
)

const {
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
} = useEpisodeStoryboardActions({
  project: projectRef,
  episodeNumber: number,
  cap,
  clips,
  clip,
  selectedId,
  selectedDuration,
  submittingAction,
  reorderingClips,
  locks,
  hasActiveVideoJobs,
  canCompose,
  isClipGenerating,
  episodeMissingAssets,
  goToAssets: () => {
    void router.push({ name: 'studio-assets', params: { projectId: props.project.id } })
  },
  flushPromptSave,
  scrollToEnd: () => clipStrip.value?.scrollToEnd(),
  focusSelectedOrAdd: () => clipStrip.value?.focusSelectedOrAdd(),
})

const episodeJobTitle = computed(() => {
  const action = episodeJob.value?.action
  if (action === 'compose') return `正在合成第 ${number.value} 集完整视频`
  if (action === 'clip_regenerate') return '正在重生成片段分镜'
  if (action === 'clip_create') return `正在为第 ${number.value} 集 AI 生成新片段`
  return `正在拆解第 ${number.value} 集分镜`
})

const nowMs = useElapsedTicker(() => episodeJob.value?.status === 'running')
const elapsedLabel = computed(() =>
  episodeJob.value?.status === 'running'
    ? formatElapsedSeconds(Math.floor((nowMs.value - episodeJob.value.startedAt) / 1000))
    : '',
)

watch(number, () => {
  selectedId.value = undefined
  pickerOpen.value = false
  batchOpen.value = false
  canvasImportOpen.value = false
  canvasImportClip.value = null
  grid.gridDialogOpen.value = false
  resetEpisodeDialogs()
  selectMode.value = false
  checkedClipIds.value = []
  previewClip.value = null
  stopRefAudio()
})

const canvasImportOpen = ref(false)
const canvasImportClip = ref<{ backendId: string; index: number } | null>(null)

async function openCanvasImport(targetClip?: StoryboardClip | null) {
  if (!props.project.persisted) return
  try {
    await flushPromptSave()
  } catch {
    // Allow opening dialog even if prompt flush fails transiently.
  }
  canvasImportClip.value = targetClip?.backendId
    ? { backendId: targetClip.backendId, index: targetClip.id }
    : null
  canvasImportOpen.value = true
}

async function switchEpisode(targetNumber: number) {
  if (!isEpisodeNumber(targetNumber, totalEpisodes.value) || targetNumber === number.value) return
  stopRefAudio()
  try {
    await flushPromptSave()
  } catch {
    // Allow episode switch even if background flush fails transiently.
  }
  await router.push({
    name: 'studio-episode',
    params: { projectId: props.project.id, episode: targetNumber },
  })
}

const anyDialogOpen = computed(
  () =>
    deleteOpen.value
    || pickerOpen.value
    || batchOpen.value
    || regenOpen.value
    || addClipOpen.value
    || grid.gridDialogOpen.value
    || clipHistoryOpen.value
    || previewOpen.value,
)

function handleEpisodeKeydown(event: KeyboardEvent) {
  if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  if (anyDialogOpen.value) return
  const activeEl = document.activeElement as HTMLElement | null
  if (
    activeEl
    && (activeEl.tagName === 'INPUT'
      || activeEl.tagName === 'TEXTAREA'
      || activeEl.isContentEditable)
  ) {
    return
  }
  const target = event.key === 'ArrowLeft' ? neighborEpisodes.value.prev : neighborEpisodes.value.next
  if (target !== null) {
    event.preventDefault()
    void switchEpisode(target)
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleEpisodeKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleEpisodeKeydown)
})

function openClipPreview(item: { id: number; backendId?: string; videoUrl?: string; previewUrl?: string }) {
  if (!item.videoUrl) return
  selectedId.value = item.id
  previewClip.value = {
    id: item.id,
    src: item.videoUrl,
    poster: item.previewUrl,
    title: `${projectName.value} · 第${number.value}集 片段${item.id}`,
    sourceId: item.backendId ?? null,
  }
}

function openRefVideoPreview(url: string, previewTitle: string) {
  stopRefAudio()
  previewClip.value = { id: 0, src: url, title: previewTitle }
}

function toggleSelectMode() {
  selectMode.value = !selectMode.value
  if (!selectMode.value) checkedClipIds.value = []
}

function toggleClipCheck(item: StoryboardClip) {
  if (!item.backendId || isClipGenerating(item)) return
  const id = item.backendId
  if (checkedSet.value.has(id)) {
    checkedClipIds.value = checkedClipIds.value.filter((v) => v !== id)
  } else {
    checkedClipIds.value = [...checkedClipIds.value, id]
  }
}

function openBatchFromSelection() {
  if (!checkedClipIds.value.length) return
  void openBatchDialog([...checkedClipIds.value])
}
</script>

<template>
  <section class="episode-workbench" aria-labelledby="episode-workbench-title">
    <EpisodeToolbar
      :project-id="project.id"
      :project-name="projectName"
      :persisted="Boolean(project.persisted)"
      :episode="episode"
      :episode-index="episodeIndex"
      :episode-name="episodeName"
      :title="title"
      :has-storyboard="Boolean(storyboard)"
      :clip-count="clips.length"
      :ready-count="readyCount"
      :missing-video-count="missingVideoCount"
      :episode-actions-locked="locks.episodeActionsLocked"
      :is-split-or-regen-running="locks.isEpisodeSplitRunning || locks.isClipRegenRunning"
      :is-compose-running="locks.isComposeRunning"
      :has-active-video-jobs="hasActiveVideoJobs"
      :can-compose="canCompose"
      :episode-nav-items="episodeNavItems"
      :prev-episode-number="neighborEpisodes.prev"
      :next-episode-number="neighborEpisodes.next"
      @switch-episode="switchEpisode"
      @open-batch-dialog="openBatchDialog()"
      @open-regen-dialog="openRegenDialog"
      @open-canvas-import="openCanvasImport()"
      @compose-episode="composeEpisode"
    />

    <EpisodeJobBanners
      :episode-job="episodeJob"
      :episode-job-title="episodeJobTitle"
      :elapsed-label="elapsedLabel"
      :can-compose="canCompose"
      :episode-actions-locked="locks.episodeActionsLocked"
      :batch-summary="batchSummary"
      :batch-submitting="batchSubmitting"
      @retry-compose="composeEpisode"
      @retry-split="requestGenerateFromScript()"
      @dismiss-episode-job="storyboardJobs.dismissEpisodeJob(project.id, number)"
      @retry-failed-batch="retryFailedBatchClips"
      @dismiss-batch-banner="dismissBatchBanner"
    />

    <div v-if="episode" class="episode-layout" :class="{ 'episode-layout--solo': !storyboard }">
      <EpisodeAssetsSidebar
        v-if="storyboard"
        :has-assets="Boolean(storyboard?.assets.length)"
        :groups="assetGroups"
      />

      <div v-if="storyboard" class="episode-editor">
        <EpisodeClipReferences
          v-if="clip"
          :clip-id="clip.id"
          :clip-backend-id="clip.backendId"
          :persisted="Boolean(project.persisted)"
          :locked="currentClipLocked"
          :references="references"
          :is-grid-generating="grid.isCurrentClipGridGenerating.value"
          :grid-progress-label="grid.currentClipGridProgressLabel.value"
          :has-storyboard-grid="grid.hasStoryboardGrid.value"
          :playing-ref-audio-id="playingRefAudioId"
          @open-grid-dialog="grid.openGridDialog(currentClipLocked)"
          @open-picker="pickerOpen = true"
          @open-ref-video-preview="openRefVideoPreview"
          @toggle-ref-audio="toggleRefAudio"
          @remove-reference="removeReferenceAsset"
          @switch-variant="switchReferenceVariant"
        />

        <EpisodeClipPromptPanel
          v-if="clip"
          v-model:video-model-id="selectedVideoModelId"
          v-model:resolution="selectedResolution"
          v-model:ratio="selectedRatio"
          v-model:duration="selectedDuration"
          :episode-number="number"
          :clip="clip"
          :persisted="Boolean(project.persisted)"
          :default-ratio="project.creation.settings.ratio || '16:9'"
          :prompt-references="promptReferences"
          :reference-count="references.length"
          :current-clip-locked="currentClipLocked"
          :episode-actions-locked="locks.episodeActionsLocked"
          :clip-alert="clipJobAlert(clip)"
          :duration-mismatch="durationMismatch"
          :recommended-long-video-model="recommendedLongVideoModel"
          :video-models="videoModels"
          :current-video-model="currentVideoModel"
          :is-clip-generating="isClipGenerating(clip)"
          :is-submitting-clip="submittingClipId === clip.backendId"
          :estimated-video-quote="estimatedVideoQuote"
          :stale-assets="currentClipStaleAssets"
          @update-prompt="updatePrompt"
          @dismiss-clip-alert="dismissClipJobAlert"
          @switch-to-long-video-model="switchToLongVideoModel"
          @commit-duration="commitClipDuration"
          @open-history="clipHistoryOpen = true"
          @import-clip-to-canvas="openCanvasImport(clip)"
          @rewrite-stale-clip="rewriteClipForUpdatedScene(clip)"
          @generate-video="generateClipVideo"
        />
        <EmptyState v-else class="episode-clip-empty" title="暂无片段">
          <template #icon><Clapperboard :size="25" :stroke-width="1.5" /></template>
        </EmptyState>

        <EpisodeClipStrip
          ref="clipStrip"
          :clips="clips"
          :selected-clip-id="clip?.id"
          :selected-clip-index="selectedClipIndex"
          :persisted="Boolean(project.persisted)"
          :select-mode="selectMode"
          :checked-ids="checkedSet"
          :checked-count="checkedClipIds.length"
          :checked-collectable-count="checkedCollectableClips.length"
          :batch-collecting="batchCollectingClips"
          :reordering="reorderingClips"
          :locked="locks.structureLocked"
          :regenerating-clip-id="locks.regeneratingClipId"
          :stale-clip-ids="staleClipIds"
          :is-clip-generating="isClipGenerating"
          :clip-job-progress="clipJobProgress"
          :clip-failed-reason="clipFailedReason"
          @select="selectedId = $event"
          @move="moveClipOrder"
          @toggle-select-mode="toggleSelectMode"
          @toggle-check="toggleClipCheck"
          @open-batch-from-selection="openBatchFromSelection"
          @collect-selection="collectSelectedClips"
          @preview="openClipPreview"
          @delete="confirmClipDeletion"
          @add="addClip"
        />
      </div>

      <div v-else-if="locks.isEpisodeSplitRunning" class="episode-skeleton-panel" aria-live="polite">
        <div class="episode-skeleton-grid" aria-hidden="true">
          <div
            v-for="idx in Math.min(8, Math.max(4, episodeJob?.segmentCount || 4))"
            :key="idx"
            class="episode-skeleton-card"
          >
            <span class="episode-skeleton-line is-short"></span>
            <span class="episode-skeleton-line"></span>
            <span class="episode-skeleton-line is-mid"></span>
          </div>
        </div>
      </div>

      <EmptyState v-else class="episode-empty" title="待拆分镜" :description="`单片段最长 ${cap} 秒`">
        <template #icon><Clapperboard :size="25" :stroke-width="1.5" /></template>
        <UiButton
          variant="primary"
          :loading="submittingAction"
          :disabled="submittingAction || locks.episodeActionsLocked"
          @click="requestGenerateFromScript()"
        >
          <template v-if="!submittingAction" #leading><Sparkles :size="16" aria-hidden="true" /></template>一键生成本集分镜
        </UiButton>
      </EmptyState>
    </div>

    <StudioBatchVideoDialog
      v-model:open="batchOpen"
      :episode-number="number"
      :clips="clips"
      :project-assets="project.assets ?? []"
      :project-ratio="project.creation.settings.ratio || '16:9'"
      :segment-cap="cap"
      :default-model-id="selectedVideoModelId || project.creation.settings.videoModelId"
      :active-clip-ids="activeClipIds"
      :video-models="videoModels"
      :initial-selected-ids="batchInitialIds"
      :submitting="batchSubmitting"
      @submit="submitBatchClipVideos"
    />

    <StudioImportToCanvasDialog
      v-model:open="canvasImportOpen"
      :project-id="project.id"
      :project-name="projectName"
      :episode-number="number"
      :clip="canvasImportClip"
    />

    <AssetLibraryDialog
      v-model:open="pickerOpen"
      title="素材库"
      mode="multiple"
      :allowed-kinds="['image', 'video', 'audio']"
      :project-assets="project.assets ?? []"
      default-source="project"
      :disabled-keys="usedReferenceKeys"
      :max-by-kind="remainingRefCaps"
      require-http-url
      @confirm="addReferenceLibraryItems"
    />

    <audio ref="refAudioEl" hidden @ended="playingRefAudioId = null" />

    <VideoPreview
      v-if="previewClip"
      v-model:open="previewOpen"
      :src="previewClip.src"
      :poster="previewClip.poster"
      :title="previewClip.title || `片段 ${previewClip.id}`"
      :collectable="project.persisted"
      :library-source-id="previewClip.sourceId ?? null"
      autoplay
    />

    <MediaHistoryDialog
      v-model:open="clipHistoryOpen"
      kind="video"
      :title="clip ? `片段 ${clip.id} · 历史视频` : '历史视频'"
      :items="clip?.videoHistory ?? []"
      :current-url="clip?.videoUrl"
      :selecting="clipHistorySelecting"
      :deleting-id="clipHistoryDeletingId"
      :model-names="videoModelNames"
      deletable
      @select="handleSelectClipHistory"
      @delete="handleDeleteClipHistory"
    />

    <EpisodeActionDialogs
      v-model:regen-open="regenOpen"
      v-model:regen-scope="regenScope"
      v-model:regen-refresh-refs="regenRefreshRefs"
      v-model:regen-feedback="regenFeedback"
      v-model:add-clip-open="addClipOpen"
      v-model:add-clip-feedback="addClipFeedback"
      v-model:add-clip-position="addClipPosition"
      v-model:add-clip-duration="addClipDuration"
      v-model:grid-dialog-open="grid.gridDialogOpen.value"
      v-model:grid-model-id="grid.gridModelId.value"
      v-model:grid-tier="grid.gridTier.value"
      v-model:grid-ratio="grid.gridRatio.value"
      v-model:grid-prompt="grid.gridPrompt.value"
      v-model:delete-open="deleteOpen"
      v-model:missing-assets-confirm-open="missingAssetsConfirmOpen"
      :episode-number="number"
      :clip="clip"
      :clip-count="clips.length"
      :ready-count="readyCount"
      :submitting-action="submittingAction"
      :episode-actions-locked="locks.episodeActionsLocked"
      :missing-assets="episodeMissingAssets"
      :add-clip-max-duration="addClipMaxDuration"
      :add-clip-duration-presets="addClipDurationPresets"
      :add-clip-busy="addClipBusy"
      :has-storyboard-grid="grid.hasStoryboardGrid.value"
      :planned-grid-summary="grid.plannedGridSummary.value"
      :image-models="imageModels"
      :current-grid-model="grid.currentGridModel.value"
      :grid-image-references="grid.gridImageReferences.value"
      :grid-total-image-count="grid.gridTotalImageCount.value"
      :grid-prompt-references="grid.gridPromptReferences.value"
      :default-grid-ratio="selectedRatio || project.creation.settings.ratio || '16:9'"
      :planning-grid-prompt="grid.planningGridPrompt.value"
      :is-current-clip-grid-generating="grid.isCurrentClipGridGenerating.value"
      :estimated-grid-quote="grid.estimatedGridQuote.value"
      :clip-to-delete="clipToDelete"
      @submit-regen="submitRegenDialog"
      @create-blank-clip="createBlankClipFromDialog"
      @submit-ai-add-clip="submitAiAddClip"
      @plan-grid-prompt="grid.planGridPrompt()"
      @submit-grid="grid.submitClipStoryboardGrid()"
      @confirm-delete="deleteClip"
      @go-to-assets="goToAssetsFromConfirm"
      @confirm-generate-with-missing-assets="confirmGenerateWithMissingAssets"
    />
  </section>
</template>

<style scoped>
.episode-workbench {
  display: flex;
  flex-direction: column;
  gap: 14px;
  height: 100%;
  min-width: 0;
  min-height: 0;
}

.episode-layout {
  flex: 1;
  display: grid;
  grid-template-columns: clamp(196px, 20%, 268px) minmax(0, 1fr);
  min-height: 0;
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-panel);
  background: var(--color-surface);
}

.episode-layout--solo {
  grid-template-columns: minmax(0, 1fr);
}

.episode-editor {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  height: 100%;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}

.episode-clip-empty {
  grid-row: 1 / 3;
  align-self: center;
}

.episode-empty {
  align-self: center;
}

.episode-skeleton-panel {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 24px;
  min-height: 280px;
}

.episode-skeleton-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 12px;
}

.episode-skeleton-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-panel);
  background: rgb(255 255 255 / 2%);
}

.episode-skeleton-line {
  display: block;
  height: 11px;
  border-radius: 6px;
  background: rgb(255 255 255 / 7%);
  animation: episode-pulse 1.5s ease-in-out infinite;
}

.episode-skeleton-line.is-short {
  width: 42%;
  height: 13px;
}

.episode-skeleton-line.is-mid {
  width: 68%;
}

@keyframes episode-pulse {
  0%, 100% { opacity: 0.45; }
  50% { opacity: 0.9; }
}

@container (max-width: 640px) {
  .episode-layout {
    grid-template: auto 1fr / minmax(0, 1fr);
    min-height: 0;
    overflow: visible;
  }

  .episode-editor {
    height: auto;
    overflow: visible;
  }

  .episode-empty {
    min-height: 280px;
  }
}
</style>

<script setup lang="ts">
import { computed, onMounted, ref, useTemplateRef, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { Boxes, CheckSquare, Plus, RefreshCw, ScanText, Sparkles, Trash2 } from 'lucide-vue-next'
import EmptyState from '@/components/business/EmptyState.vue'
import MediaHistoryDialog from '@/components/business/MediaHistoryDialog.vue'
import UiAlert from '@/components/ui/UiAlert.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiTabs from '@/components/ui/UiTabs.vue'
import { useElapsedTicker } from '@/composables/useElapsedTicker'
import { useModelCatalogStore } from '@/stores/modelCatalog'
import { useUiStore } from '@/stores/ui'
import { useAssetExtractStore } from '../asset-extract-store'
import { assetKindIcons } from '../asset-icons'
import StudioAssetCard from '../components/StudioAssetCard.vue'
import StudioAssetEditor from '../components/StudioAssetEditor.vue'
import StudioAssetStatusBanners from '../components/StudioAssetStatusBanners.vue'
import StudioBatchImageDialog from '../components/StudioBatchImageDialog.vue'
import { useAssetImageBatch } from '../composables/useAssetImageBatch'
import { useAssetSelectionAndLibrary } from '../composables/useAssetSelectionAndLibrary'
import { useStudioAssetCrud } from '../composables/useStudioAssetCrud'
import { formatElapsedSeconds } from '../script-job-helpers'
import {
  assetDisplayName,
  assetKindOptions,
  groupStudioAssets,
  type StudioAsset,
  type StudioAssetDraft,
  type StudioAssetGroup,
  type StudioAssetKind,
} from '../studio-assets'
import type { StudioProject } from '../studio-project'

const props = defineProps<{ project: StudioProject }>()
const assetExtractJobs = useAssetExtractStore()
const ui = useUiStore()
const modelCatalog = useModelCatalogStore()
const { imageModels } = storeToRefs(modelCatalog)
const { ensureLoaded: ensureModelCatalog } = modelCatalog

const projectRef = computed(() => props.project)
const category = ref<StudioAssetKind>('character')
const editor = useTemplateRef<InstanceType<typeof StudioAssetEditor>>('editor')
const submittingExtract = ref(false)
const activeVariantByRoot = ref<Record<string, string>>({})

const activeExtractJob = computed(() => assetExtractJobs.getJob(props.project.id))
const extractRunning = computed(() => activeExtractJob.value?.status === 'running')
const extractFailed = computed(() => activeExtractJob.value?.status === 'failed')
const extractBusy = computed(() => extractRunning.value || submittingExtract.value)
const nowTick = useElapsedTicker(extractRunning)
const extractElapsedLabel = computed(() =>
  activeExtractJob.value ? formatElapsedSeconds((nowTick.value - activeExtractJob.value.startedAt) / 1000) : '00:00',
)

let exitSelectModeFn: () => void = () => {}

const {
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
} = useAssetImageBatch({
  project: projectRef,
  extractBusy,
  onAfterBatchSubmitted: () => exitSelectModeFn(),
  closeEditor: () => editor.value?.close(),
})

const {
  selectMode,
  checkedAssetIds,
  checkedSet,
  batchCollecting,
  checkedCollectableAssets,
  clearSelection,
  exitSelectMode,
  toggleSelectMode,
  toggleCardCheck,
  collectSelectedAssets,
} = useAssetSelectionAndLibrary({
  project: projectRef,
  extractBusy,
  isAssetGenerating,
})
exitSelectModeFn = exitSelectMode

const crud = useStudioAssetCrud({
  project: projectRef,
  category,
  extractBusy,
  submittingExtract,
  activeVariantByRoot,
  isAssetGenerating,
  isSceneViewsGenerating,
  closeEditor: () => editor.value?.close(),
  syncEditorAsset: (synced) => editor.value?.syncAsset(synced),
})

watch(
  extractRunning,
  (running) => {
    if (running) {
      exitSelectMode()
      editor.value?.close()
    }
  },
  { immediate: true },
)

onMounted(() => {
  void ensureModelCatalog()
})

function rootKeyOf(asset: StudioAsset): string {
  return asset.backendId || asset.id
}

function resolveGroupAsset(group: StudioAssetGroup): StudioAsset {
  const chosenId = activeVariantByRoot.value[rootKeyOf(group.root)]
  if (chosenId) {
    const matched = group.items.find((item) => rootKeyOf(item) === chosenId)
    if (matched) return matched
  }
  return group.root
}

function selectGroupVariant(root: StudioAsset, item: StudioAsset) {
  activeVariantByRoot.value = {
    ...activeVariantByRoot.value,
    [rootKeyOf(root)]: rootKeyOf(item),
  }
}

const imageModelNames = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {}
  for (const model of imageModels.value) map[model.id] = model.displayName
  return map
})

const projectName = computed(() => props.project.creation.settings.name)

const groups = computed(() =>
  assetKindOptions.map((item) => {
    const assets = props.project.assets?.filter(({ kind }) => kind === item.value) ?? []
    const cards = groupStudioAssets(assets).map((assetGroup) => ({
      ...assetGroup,
      active: resolveGroupAsset(assetGroup),
    }))
    const images = assets.flatMap((asset) =>
      asset.imageUrl
        ? [{
            src: asset.imageUrl,
            title: assetDisplayName(asset),
            downloadName: `${projectName.value}_${assetDisplayName(asset)}`,
          }]
        : [],
    )
    return { ...item, icon: assetKindIcons[item.value], count: cards.length, assets, cards, images }
  }),
)

function openBatchFromSelection() {
  if (!checkedAssetIds.value.length) return
  openBatchDialog([...checkedAssetIds.value])
}

function addAsset(event: MouseEvent) {
  if (extractBusy.value) return
  const kind = assetKindOptions.find(({ value }) => value === category.value)?.value ?? 'character'
  editor.value?.create(kind, event.currentTarget as HTMLButtonElement)
}

function addVariant(root: StudioAsset, event: MouseEvent) {
  if (extractBusy.value) return
  if (!props.project.persisted || !root.backendId) {
    ui.notify('示例项目暂不支持创建资产变体', 'info')
    return
  }
  editor.value?.createVariant(root, event.currentTarget as HTMLButtonElement)
}

function editAsset(asset: StudioAsset, event: MouseEvent) {
  if (extractBusy.value) return
  editor.value?.edit(asset, event.currentTarget as HTMLButtonElement)
}

function hasVariantAlert(asset: StudioAsset): boolean {
  return !!assetJobAlert(asset)
}

function handleEditorGenerateSceneViews(
  asset: StudioAsset,
  options: { modelId: string; tier: '2k' | '4k'; draft: StudioAssetDraft },
) {
  void generateAssetSceneViews(asset, options)
}
</script>

<template>
  <section class="studio-assets" aria-label="资产生成">
    <p v-if="project.scriptEdited" class="studio-hint">剧本已手动修改，资产仍基于生成时的结构化剧本。</p>

    <StudioAssetStatusBanners
      :extract-running="extractRunning"
      :extract-failed="extractFailed"
      :extract-busy="extractBusy"
      :active-extract-job="activeExtractJob ?? null"
      :extract-elapsed-label="extractElapsedLabel"
      :select-mode="selectMode"
      :checked-count="checkedAssetIds.length"
      :checked-collectable-count="checkedCollectableAssets.length"
      :batch-collecting="batchCollecting"
      :batch-summary="batchSummary"
      :batch-phase="batchPhase"
      :pending-variant-wave-count="pendingVariantWave?.assetIds.length ?? 0"
      :batch-submitting="batchSubmitting"
      @retry-extract="crud.generateFromScript"
      @dismiss-extract-error="assetExtractJobs.dismiss(project.id)"
      @clear-selection="clearSelection"
      @collect-selected="collectSelectedAssets"
      @batch-from-selection="openBatchFromSelection"
      @cancel-pending-wave="cancelPendingVariantWave"
      @retry-failed-batch="retryFailedBatchAssets"
      @dismiss-batch-banner="dismissBatchBanner"
    />

    <div class="studio-assets-catalog" :class="{ 'is-empty': !project.assets?.length && !extractRunning }">
      <div v-if="!project.readOnly" class="studio-assets-toolbar">
        <UiButton
          v-if="project.persisted && crud.hasExistingAssets.value"
          :variant="missingImageCount > 0 ? 'primary' : 'outline'"
          size="sm"
          :disabled="extractBusy"
          @click="openBatchDialog()"
        >
          <template #leading><Sparkles :size="14" aria-hidden="true" /></template>
          {{ missingImageCount > 0 ? `批量生图 (${missingImageCount})` : '批量生图 / 重绘' }}
        </UiButton>
        <UiButton
          v-if="project.persisted && crud.hasExistingAssets.value"
          :variant="selectMode ? 'secondary' : 'outline'"
          size="sm"
          :disabled="extractBusy"
          @click="toggleSelectMode"
        >
          <template #leading><CheckSquare :size="14" aria-hidden="true" /></template>
          {{ selectMode ? '退出多选' : '多选' }}
        </UiButton>
        <UiButton
          :variant="crud.canIncrementalSync.value ? 'primary' : 'outline'"
          size="sm"
          :loading="extractBusy"
          :disabled="extractBusy"
          @click="crud.handleRecognizeClick"
        >
          <template v-if="!extractBusy" #leading>
            <RefreshCw v-if="crud.hasExistingAssets.value && !crud.canIncrementalSync.value" :size="14" aria-hidden="true" />
            <ScanText v-else :size="15" aria-hidden="true" />
          </template>
          {{ crud.canIncrementalSync.value ? `补充新资产 (${crud.missingScriptAssetIds.value.length})` : crud.hasExistingAssets.value ? '重新识别' : '从剧本识别' }}
        </UiButton>
        <UiButton variant="outline" size="sm" :disabled="extractBusy" @click="addAsset">
          <template #leading><Plus :size="15" aria-hidden="true" /></template>增加资产
        </UiButton>
      </div>

      <EmptyState v-if="!project.assets?.length && !extractRunning" class="studio-assets-empty" title="暂无资产">
        <template #icon><Boxes :size="25" :stroke-width="1.5" /></template>
        <UiButton v-if="!project.readOnly" variant="primary" :loading="extractBusy" :disabled="extractBusy" @click="crud.handleRecognizeClick">
          <template v-if="!extractBusy" #leading><ScanText :size="16" aria-hidden="true" /></template>从剧本识别
        </UiButton>
      </EmptyState>
      <UiTabs v-else v-model="category" label="资产分类" :tabs="groups">
        <template v-for="group in groups" :key="group.value" #[group.value]>
          <ul v-if="group.cards.length" class="studio-asset-list">
            <li v-for="card in group.cards" :key="card.root.backendId || card.root.id">
              <StudioAssetCard
                :root="card.root"
                :items="card.items"
                :active="card.active"
                :project-name="projectName"
                :group-icon="group.icon"
                :group-images="group.images"
                :persisted="Boolean(project.persisted)"
                :read-only="Boolean(project.readOnly)"
                :extract-busy="extractBusy"
                :select-mode="selectMode"
                :checked="!!card.active.backendId && checkedSet.has(card.active.backendId)"
                :generating="isAssetGenerating(card.active)"
                :generating-scene-views="isSceneViewsGenerating(card.active)"
                :alert="assetJobAlert(card.active)"
                :is-variant-generating="isAssetGenerating"
                :has-variant-alert="hasVariantAlert"
                @toggle-check="toggleCardCheck"
                @select-variant="selectGroupVariant"
                @add-variant="addVariant"
                @dismiss-alert="dismissAssetJobAlert"
                @open-history="crud.openAssetHistory"
                @edit="editAsset"
                @delete="crud.confirmAssetDeletion"
              />
            </li>
          </ul>
          <div v-else-if="extractRunning" class="studio-asset-skeleton-wrap">
            <ul class="studio-asset-list" aria-hidden="true">
              <li v-for="idx in 3" :key="idx">
                <div class="studio-asset-skeleton-card">
                  <div class="studio-asset-skeleton-main">
                    <div class="studio-asset-skeleton-thumb studio-asset-skeleton-box" />
                    <div class="studio-asset-skeleton-lines">
                      <span class="studio-asset-skeleton-line is-title" />
                      <span class="studio-asset-skeleton-line is-wide" />
                      <span class="studio-asset-skeleton-line is-medium" />
                    </div>
                  </div>
                </div>
              </li>
            </ul>
          </div>
          <EmptyState v-else :title="`暂无${group.label}`">
            <template #icon><component :is="group.icon" :size="25" :stroke-width="1.5" /></template>
          </EmptyState>
        </template>
      </UiTabs>
    </div>

    <StudioAssetEditor
      ref="editor"
      :project-id="project.id"
      :project-name="projectName"
      :image-models="imageModels"
      :project-assets="project.assets ?? []"
      :default-model-id="project.creation.settings.imageModelId"
      :default-tier="project.creation.settings.imageTier"
      :persisted="project.persisted"
      :generating-image="!!submittingAssetId"
      :active-scene-view-asset-ids="activeSceneViewAssetIds"
      @create="crud.createAsset"
      @save="crud.saveAsset"
      @generate-image="generateAssetImage"
      @generate-scene-views="handleEditorGenerateSceneViews"
      @scene-views-updated="crud.handleSceneViewsUpdated"
      @open-history="crud.openAssetHistory"
    />

    <MediaHistoryDialog
      v-model:open="crud.historyOpen.value"
      kind="image"
      :title="crud.historyAsset.value ? `${assetDisplayName(crud.historyAsset.value)} · 历史图片` : '历史图片'"
      :download-prefix="crud.historyAsset.value ? `${projectName}_${assetDisplayName(crud.historyAsset.value)}` : projectName"
      :items="crud.historyAsset.value?.imageHistory ?? []"
      :current-url="crud.historyAsset.value?.imageUrl"
      :selecting="crud.historySelecting.value"
      :deleting-id="crud.historyDeletingId.value"
      :model-names="imageModelNames"
      deletable
      @select="crud.handleSelectAssetHistory"
      @delete="crud.handleDeleteAssetHistory"
    />

    <StudioBatchImageDialog
      v-model:open="batchOpen"
      :assets="project.assets ?? []"
      :active-category="category"
      :active-asset-ids="activeImageAssetIds"
      :image-models="imageModels"
      :default-model-id="project.creation.settings.imageModelId"
      :default-tier="project.creation.settings.imageTier"
      :initial-selected-ids="batchInitialIds"
      :submitting="batchSubmitting"
      @submit="submitBatchImageGeneration"
    />

    <UiDialog v-model:open="crud.deleteOpen.value" title="删除资产">
      <p class="studio-asset-delete-message">
        确定从当前项目删除「{{ crud.assetToDelete.value ? assetDisplayName(crud.assetToDelete.value) : '' }}」吗？
      </p>
      <p v-if="crud.deleteVariantChildCount.value > 0" class="studio-asset-delete-note">
        该主资产下还有 {{ crud.deleteVariantChildCount.value }} 个状态变体，删除后首个变体将自动升级为主资产，不会删除已有变体图片。
      </p>
      <template #footer>
        <UiButton variant="ghost" @click="crud.deleteOpen.value = false">取消</UiButton>
        <UiButton variant="danger" @click="crud.deleteAsset">
          <template #leading><Trash2 :size="15" aria-hidden="true" /></template>确认删除
        </UiButton>
      </template>
    </UiDialog>
    <UiDialog
      v-model:open="crud.refreshOpen.value"
      title="重新识别剧本资产"
      description="当前剧本涉及的角色、场景与道具已全部在列表中。"
    >
      <UiAlert
        tone="info"
        title="重新识别会刷新 AI 生成的设定、静态音色与生图提示词；已上传的图片与手动新增的资产将会保留。"
      />
      <template #footer>
        <UiButton variant="ghost" :disabled="submittingExtract" @click="crud.refreshOpen.value = false">取消</UiButton>
        <UiButton variant="primary" :loading="submittingExtract" :disabled="extractBusy" @click="crud.generateFromScript('full')">
          <template v-if="!submittingExtract" #leading><RefreshCw :size="14" aria-hidden="true" /></template>重新识别
        </UiButton>
      </template>
    </UiDialog>
  </section>
</template>

<style scoped>
.studio-assets { display: flex; flex: 1; flex-direction: column; padding-top: 16px; }
.studio-assets-empty { flex: 1; min-height: 240px; }
.studio-assets-catalog { position: relative; }
.studio-assets-catalog.is-empty { display: flex; flex: 1; flex-direction: column; }
.studio-assets-toolbar { position: absolute; inset: 2px 0 auto auto; display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.studio-assets-catalog.is-empty .studio-assets-toolbar { position: static; }
.studio-hint { margin: 0 0 10px; color: var(--color-muted); font-size: 12px; }
.studio-assets-catalog :deep(.ui-tabs-list) { gap: 20px; padding-right: 450px; }
.studio-assets-catalog :deep(.ui-tab) { white-space: nowrap; }
.studio-asset-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 340px), 1fr)); gap: 12px; margin: 14px 0 0; padding: 0; list-style: none; }
.studio-asset-list > li { min-width: 0; }
.studio-asset-skeleton-wrap { display: grid; gap: 14px; padding-top: 6px; }
.studio-asset-skeleton-card { pointer-events: none; min-height: 112px; padding: 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-panel); background: var(--color-surface); }
.studio-asset-skeleton-main { display: grid; grid-template-columns: 104px minmax(0, 1fr); align-items: start; gap: 12px; }
.studio-asset-skeleton-thumb { width: 100%; aspect-ratio: 4 / 3; border: 1px solid var(--border-subtle); border-radius: 6px; }
.studio-asset-skeleton-box {
  background: linear-gradient(90deg, var(--surface-soft), var(--surface-active), var(--surface-soft));
  background-size: 200% 100%;
  animation: assets-shimmer 1.6s ease-in-out infinite;
}
.studio-asset-skeleton-lines { display: grid; align-content: center; gap: 8px; flex: 1; min-width: 0; }
.studio-asset-skeleton-line {
  display: block;
  height: 10px;
  border-radius: 6px;
  background: linear-gradient(90deg, var(--surface-soft), var(--surface-active), var(--surface-soft));
  background-size: 200% 100%;
  animation: assets-shimmer 1.6s ease-in-out infinite;
}
.studio-asset-skeleton-line.is-title { width: 38%; height: 13px; }
.studio-asset-skeleton-line.is-wide { width: 92%; }
.studio-asset-skeleton-line.is-medium { width: 68%; }
@keyframes assets-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}
.studio-asset-delete-message { margin: 0; overflow-wrap: anywhere; }
.studio-asset-delete-note { margin: 8px 0 0; color: var(--color-muted); font-size: var(--font-size-caption); line-height: 1.5; }
@media (max-width: 380px) {
  .studio-assets-catalog :deep(.ui-tabs-list) { gap: 10px; }
  .studio-asset-skeleton-main { grid-template-columns: 84px minmax(0, 1fr); gap: 8px; }
}
@container (max-width: 760px) {
  .studio-assets-toolbar { position: static; margin-bottom: 8px; }
  .studio-assets-catalog :deep(.ui-tabs-list) { padding-right: 0; }
}
</style>

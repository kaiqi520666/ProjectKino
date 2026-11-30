<script setup lang="ts">
import { ref, useTemplateRef } from 'vue'
import { Loader2, Plus, Search } from 'lucide-vue-next'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSegmented from '@/components/ui/UiSegmented.vue'
import VideoPreview from '@/components/ui/VideoPreview.vue'
import type { StudioAsset } from '@/features/studio/studio-assets'
import type {
  AssetLibraryItem,
  AssetLibraryMode,
  AssetLibrarySource,
  AssetMediaKind,
} from './asset-library-types'
import AssetLibraryCard from './AssetLibraryCard.vue'
import { useAssetLibraryFilter } from './useAssetLibraryFilter'
import { useAssetLibraryMedia } from './useAssetLibraryMedia'
import { useAssetLibrarySelection } from './useAssetLibrarySelection'

const props = withDefaults(
  defineProps<{
    mode?: AssetLibraryMode
    allowedKinds?: readonly AssetMediaKind[]
    projectAssets?: readonly StudioAsset[]
    defaultSource?: AssetLibrarySource
    /** In multiple mode, keys (mediaUrl or id) pre-selected on open */
    initialSelectedKeys?: readonly string[]
    /** Items whose id or mediaUrl is in this set cannot be selected again */
    disabledKeys?: readonly string[]
    /** Per-kind selection caps in multiple mode (e.g. { image: 9, video: 3, audio: 3 }) */
    maxByKind?: Partial<Record<AssetMediaKind, number>>
    /** Overall selection cap in multiple mode */
    maxSelect?: number
    /** Require a valid HTTP(S) mediaUrl to select an item */
    requireHttpUrl?: boolean
    /** Allow deleting personal assets */
    deletable?: boolean
    /** Full-page height mode for /assets view */
    fullPage?: boolean
  }>(),
  {
    mode: 'single',
    allowedKinds: () => ['image', 'video', 'audio'] as const,
    defaultSource: 'personal',
    initialSelectedKeys: () => [],
    disabledKeys: () => [],
    requireHttpUrl: false,
    deletable: true,
    fullPage: false,
  },
)

const emit = defineEmits<{
  select: [item: AssetLibraryItem]
  confirm: [items: AssetLibraryItem[]]
  cancel: []
}>()

const fileInput = useTemplateRef<HTMLInputElement>('fileInput')
const audioPlayer = useTemplateRef<HTMLAudioElement>('audioPlayer')
const selectedItems = ref<AssetLibraryItem[]>([])

const {
  userAssets,
  hasProjectSource,
  source,
  personalKindFilter,
  keyword,
  allowedKindSet,
  uploadableKinds,
  acceptAttr,
  uploadTypeCaption,
  sourceOptions,
  sourceModel,
  projectKindOptions,
  projectKindModel,
  personalKindOptions,
  personalKindModel,
  allPersonalItems,
  allLookupItems,
  visibleItems,
  reset: resetFilters,
} = useAssetLibraryFilter(props)

const {
  playingAudioId,
  previewItem,
  previewOpen,
  deletingId,
  pendingDeleteId,
  stopAudio,
  toggleAudio,
  openPreview,
  requestDelete,
  reset: resetMedia,
} = useAssetLibraryMedia({
  audioPlayer,
  onDeleted: (id) => {
    selectedItems.value = selectedItems.value.filter((item) => item.id !== id)
  },
})

const {
  dragOver,
  selectedSummaryText,
  isItemDisabled,
  disabledTag,
  selectedOrder,
  reset: resetSelection,
  handleCardClick,
  triggerFilePick,
  onFileInputChange,
  onDropFiles,
  confirmSelection,
} = useAssetLibrarySelection({
  props,
  selectedItems,
  fileInput,
  source,
  personalKindFilter,
  allowedKindSet,
  uploadableKinds,
  allPersonalItems,
  allLookupItems,
  stopAudio,
  toggleAudio,
  openPreview,
  onSelect: (item) => emit('select', item),
  onConfirm: (items) => emit('confirm', items),
})

function resetState() {
  resetMedia()
  resetFilters()
  resetSelection()
  void userAssets.ensureLoaded().catch(() => {})
}

defineExpose({ resetState, stopAudio })
</script>

<template>
  <div class="asset-lib" :class="{ 'is-full-page': fullPage }">
    <div class="asset-lib-bar">
      <div class="asset-lib-filters">
        <UiSegmented
          v-if="hasProjectSource"
          v-model="sourceModel"
          :options="sourceOptions"
          aria-label="素材来源"
        />

        <UiSegmented
          v-if="source === 'project'"
          v-model="projectKindModel"
          :options="projectKindOptions"
          variant="pills"
          aria-label="资产分类"
        />

        <UiSegmented
          v-else-if="allowedKinds.length > 1"
          v-model="personalKindModel"
          :options="personalKindOptions"
          variant="pills"
          aria-label="素材类型"
        />
      </div>

      <div class="asset-lib-search-wrap">
        <UiInput
          v-model="keyword"
          size="sm"
          clearable
          placeholder="搜索"
          aria-label="搜索素材"
        >
          <template #leading><Search :size="13" aria-hidden="true" /></template>
        </UiInput>
      </div>
    </div>

    <div class="asset-lib-body">
      <div class="asset-lib-grid">
        <button
          v-if="uploadableKinds.length"
          type="button"
          class="asset-lib-card asset-lib-upload"
          :class="{ 'is-dragover': dragOver, 'is-uploading': userAssets.uploadingCount > 0 }"
          :disabled="userAssets.uploadingCount > 0"
          @click="triggerFilePick"
          @dragover.prevent="dragOver = true"
          @dragleave.prevent="dragOver = false"
          @drop.prevent="onDropFiles"
        >
          <span class="asset-lib-upload-icon">
            <Loader2 v-if="userAssets.uploadingCount > 0" :size="20" class="ui-spin" />
            <Plus v-else :size="20" :stroke-width="2" />
          </span>
          <span class="asset-lib-upload-title">
            {{ userAssets.uploadingCount > 0 ? '上传中…' : '上传素材' }}
          </span>
          <span v-if="uploadTypeCaption" class="asset-lib-upload-sub">{{ uploadTypeCaption }}</span>
          <input
            ref="fileInput"
            type="file"
            multiple
            :accept="acceptAttr"
            hidden
            @change="onFileInputChange"
          />
        </button>

        <AssetLibraryCard
          v-for="item in visibleItems"
          :key="`${item.source}:${item.id}`"
          :item="item"
          :selected-order="selectedOrder(item)"
          :disabled="isItemDisabled(item)"
          :disabled-tag="disabledTag(item)"
          :is-playing-audio="playingAudioId === item.id"
          :deletable="deletable"
          :is-pending-delete="pendingDeleteId === item.id"
          :is-deleting="deletingId === item.id"
          @click="handleCardClick"
          @toggle-audio="toggleAudio"
          @preview="openPreview"
          @request-delete="requestDelete"
        />
      </div>

      <p
        v-if="!visibleItems.length && !userAssets.loading"
        class="asset-lib-empty"
      >
        暂无素材
      </p>
    </div>

    <div v-if="mode === 'multiple'" class="asset-lib-footer">
      <span class="asset-lib-count">{{ selectedSummaryText }}</span>
      <div class="asset-lib-footer-actions">
        <UiButton variant="ghost" size="sm" @click="emit('cancel')">取消</UiButton>
        <UiButton variant="primary" size="sm" @click="confirmSelection">确认</UiButton>
      </div>
    </div>

    <audio ref="audioPlayer" hidden @ended="playingAudioId = null" />

    <ImagePreview
      v-if="previewItem?.kind === 'image' && previewItem.mediaUrl"
      v-model:open="previewOpen"
      :src="previewItem.mediaUrl"
      :title="previewItem.title"
      :collectable="false"
    />
    <VideoPreview
      v-else-if="previewItem?.kind === 'video' && previewItem.mediaUrl"
      v-model:open="previewOpen"
      :src="previewItem.mediaUrl"
      :title="previewItem.title"
      :collectable="false"
      autoplay
    />
  </div>
</template>

<style scoped>
.asset-lib {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-height: 0;
}

.asset-lib.is-full-page {
  flex: 1 1 auto;
}

.asset-lib-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.asset-lib-filters {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}

.asset-lib-search-wrap {
  width: 204px;
}

.asset-lib-body {
  min-height: 220px;
  max-height: 58vh;
  overflow-y: auto;
  padding: 2px;
}

.asset-lib.is-full-page .asset-lib-body {
  max-height: none;
  overflow: visible;
}

.asset-lib-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(172px, 1fr));
  gap: 14px;
}

.asset-lib.is-full-page .asset-lib-grid {
  grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
  gap: 16px;
}

.asset-lib-card {
  position: relative;
  display: flex;
  flex-direction: column;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  background: var(--color-surface);
  transition: border-color 150ms ease, box-shadow 150ms ease;
}

.asset-lib-upload {
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 152px;
  border: 1px dashed var(--border-control);
  background: var(--color-surface);
  color: var(--color-text);
  cursor: pointer;
}

.asset-lib-upload:hover:not(:disabled),
.asset-lib-upload.is-dragover {
  border-color: var(--color-gold);
  background: rgb(212 175 55 / 6%);
}

.asset-lib-upload:disabled {
  cursor: wait;
  opacity: 0.78;
}

.asset-lib-upload-icon {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 8px;
  border: 1px solid rgb(240 184 75 / 24%);
  background: rgb(240 184 75 / 10%);
  color: var(--color-gold-soft);
}

.asset-lib-upload-title {
  font-size: 13px;
  font-weight: 500;
  color: var(--color-text);
}

.asset-lib-upload-sub {
  font-size: 11px;
  color: var(--color-muted);
}

.asset-lib-empty {
  margin: 24px 0 8px;
  text-align: center;
  font-size: 13px;
  color: var(--color-muted);
}

.asset-lib-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border-subtle);
}

.asset-lib-count {
  font-size: 12px;
  color: var(--color-muted);
  font-variant-numeric: tabular-nums;
}

.asset-lib-footer-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

@media (max-width: 640px) {
  .asset-lib-search-wrap {
    width: 100%;
  }
  .asset-lib-grid {
    grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  }
}
</style>

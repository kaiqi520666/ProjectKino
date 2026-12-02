<script setup lang="ts">
import { computed } from 'vue'
import { LayoutGrid, Sparkles } from 'lucide-vue-next'
import RichPromptInput from '@/components/business/RichPromptInput.vue'
import type { PromptReferenceOption } from '@/components/business/prompt-references'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import type { ModelCatalogItemOut } from '../api-types'
import type { GridImageReferenceItem } from '../composables/useClipStoryboardGrid'
import type { ImageTier } from '../model-defaults'
import type { StoryboardClip } from '../studio-storyboard'
import ImageModelPicker from './ImageModelPicker.vue'
import ImageParamsPopover from './ImageParamsPopover.vue'

const props = withDefaults(
  defineProps<{
    clip?: StoryboardClip
    hasStoryboardGrid: boolean
    plannedGridSummary: string
    imageModels: ModelCatalogItemOut[]
    currentGridModel: ModelCatalogItemOut | null
    gridImageReferences?: GridImageReferenceItem[]
    gridTotalImageCount?: number
    gridPromptReferences?: PromptReferenceOption[]
    defaultGridRatio: string
    planningGridPrompt: boolean
    isCurrentClipGridGenerating: boolean
    estimatedGridQuote: string | null
  }>(),
  {
    clip: undefined,
    gridImageReferences: () => [],
    gridPromptReferences: () => [],
  },
)

const open = defineModel<boolean>('open', { required: true })
const modelId = defineModel<string>('modelId', { required: true })
const tier = defineModel<ImageTier>('tier', { required: true })
const ratio = defineModel<string>('ratio', { required: true })
const prompt = defineModel<string>('prompt', { required: true })

const emit = defineEmits<{
  planGridPrompt: []
  submitGrid: []
}>()

const gridPreviewItems = computed(() =>
  props.gridImageReferences.map((item) => ({ src: item.imageUrl, title: item.label })),
)
</script>

<template>
  <UiDialog
    v-model:open="open"
    :title="hasStoryboardGrid ? '重绘分镜宫格图' : '生成分镜宫格图'"
    :description="plannedGridSummary"
    size="wide"
  >
    <div class="episode-grid-dialog-body">
      <div class="episode-grid-controls">
        <ImageModelPicker
          v-model="modelId"
          :models="imageModels"
          :tier="tier"
          :disabled="isCurrentClipGridGenerating"
        />
        <ImageParamsPopover
          v-model:tier="tier"
          v-model:ratio="ratio"
          :model="currentGridModel"
          :default-ratio="defaultGridRatio"
          mode="single"
          align="start"
          :disabled="isCurrentClipGridGenerating"
        />
      </div>
      <div v-if="gridImageReferences.length" class="episode-grid-refs">
        <span class="ui-label">
          参考图（{{
            gridTotalImageCount && gridTotalImageCount > gridImageReferences.length
              ? `${gridImageReferences.length}/${gridTotalImageCount}`
              : gridImageReferences.length
          }}）
        </span>
        <div class="episode-grid-ref-strip">
          <ImagePreview
            v-for="refItem in gridImageReferences"
            :key="refItem.id"
            :src="refItem.imageUrl"
            :title="refItem.label"
            :items="gridPreviewItems"
            :collectable="false"
          >
            <template #trigger>
              <button
                type="button"
                class="episode-grid-ref-card"
                :aria-label="`查看${refItem.label}`"
                :title="refItem.label"
              >
                <img
                  :src="ossImageUrl(refItem.imageUrl, 'thumb')"
                  :alt="refItem.displayName"
                  loading="lazy"
                  decoding="async"
                  @error="fallbackImgToOriginal($event, refItem.imageUrl)"
                />
                <span class="episode-grid-ref-slot">{{ refItem.tokenKey }}</span>
                <span class="episode-grid-ref-name">{{ refItem.displayName }}</span>
              </button>
            </template>
          </ImagePreview>
        </div>
      </div>
      <div class="episode-grid-prompt-box">
        <div class="episode-grid-prompt-header">
          <span class="ui-label">宫格生图提示词</span>
          <UiButton
            variant="outline"
            size="sm"
            :loading="planningGridPrompt"
            :disabled="planningGridPrompt || isCurrentClipGridGenerating"
            @click="emit('planGridPrompt')"
          >
            <template v-if="!planningGridPrompt" #leading><Sparkles :size="14" aria-hidden="true" /></template>
            {{ prompt.trim() ? '重新生成提示词' : 'AI 生成提示词' }}
          </UiButton>
        </div>
        <div class="episode-grid-prompt-editor">
          <RichPromptInput
            :key="clip?.backendId || clip?.id || 'grid'"
            v-model="prompt"
            :references="gridPromptReferences"
            :disabled="planningGridPrompt || isCurrentClipGridGenerating"
            expanded
            :min-height="200"
            placeholder="点击「AI 生成提示词」或输入 @ 引用上方参考图编写宫格描述"
            mention-title="引用参考图"
          />
        </div>
      </div>
      <p v-if="estimatedGridQuote" class="episode-grid-quote">
        <Sparkles :size="13" aria-hidden="true" />
        生图费用 <strong>{{ estimatedGridQuote }}</strong> 积分/张
      </p>
    </div>
    <template #footer>
      <UiButton variant="ghost" @click="open = false">取消</UiButton>
      <div class="episode-cta-split" :class="{ 'is-solo': !estimatedGridQuote }">
        <span v-if="estimatedGridQuote" class="episode-cta-cost">
          <Sparkles :size="13" class="episode-cta-cost-icon" aria-hidden="true" />
          <strong class="episode-cta-cost-num">{{ estimatedGridQuote }}</strong>
          <span class="episode-cta-cost-unit">积分</span>
        </span>
        <UiButton
          class="episode-generate-btn"
          variant="primary"
          size="sm"
          :disabled="!currentGridModel || !prompt.trim() || planningGridPrompt || isCurrentClipGridGenerating"
          @click="emit('submitGrid')"
        >
          <template #leading><LayoutGrid :size="14" aria-hidden="true" /></template>
          {{ hasStoryboardGrid ? '确认重绘' : '开始生成' }}
        </UiButton>
      </div>
    </template>
  </UiDialog>
</template>

<style scoped>
.episode-grid-dialog-body { display: flex; flex-direction: column; gap: 12px; }
.episode-grid-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.episode-grid-prompt-box, .episode-grid-refs { display: flex; flex-direction: column; gap: 6px; }
.episode-grid-ref-strip { display: flex; flex-wrap: nowrap; gap: 8px; overflow-x: auto; padding-bottom: 2px; }
.episode-grid-ref-card {
  position: relative;
  display: flex;
  flex: none;
  flex-direction: column;
  width: 82px;
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--border-control);
  border-radius: 7px;
  background: var(--color-canvas);
  color: var(--color-text);
  text-align: left;
  cursor: pointer;
  transition: border-color 140ms ease;
}
.episode-grid-ref-card:hover { border-color: var(--gold-border-strong); }
.episode-grid-ref-card img { width: 100%; height: 52px; object-fit: cover; display: block; }
.episode-grid-ref-slot {
  position: absolute;
  top: 4px;
  left: 4px;
  padding: 1px 5px;
  border-radius: 4px;
  background: rgb(15 17 23 / 82%);
  color: var(--color-gold-soft);
  font-size: 10px;
  font-weight: 600;
  line-height: 1.3;
}
.episode-grid-ref-name { padding: 4px 6px; font-size: 11px; line-height: 1.3; color: var(--color-text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.episode-grid-prompt-editor { display: flex; flex-direction: column; height: 240px; min-height: 200px; }
.episode-grid-prompt-header { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.episode-grid-quote { display: inline-flex; align-items: center; gap: 6px; margin: 0; color: var(--color-muted); font-size: 12px; }
.episode-grid-quote strong { color: var(--color-gold-soft); font-variant-numeric: tabular-nums; }
.episode-cta-split {
  display: inline-flex;
  align-items: stretch;
  height: var(--control-height-sm);
  border-radius: var(--radius-control-sm);
  overflow: hidden;
  border: 1px solid var(--gold-border-strong);
  box-shadow: 0 2px 10px rgb(240 184 75 / 12%);
}
.episode-cta-split.is-solo { border-color: transparent; box-shadow: none; }
.episode-cta-cost { display: inline-flex; align-items: baseline; gap: 4px; padding: 0 12px; background: var(--color-surface-raised); color: var(--color-gold-soft); user-select: none; }
.episode-cta-cost-icon { align-self: center; color: var(--color-gold); flex-shrink: 0; }
.episode-cta-cost-num { align-self: center; font-size: 16px; font-weight: 700; color: var(--color-gold-bright); font-variant-numeric: tabular-nums; letter-spacing: -0.02em; line-height: 1; }
.episode-cta-cost-unit { align-self: center; font-size: 11px; font-weight: 500; color: rgb(248 204 102 / 82%); line-height: 1; }
.episode-generate-btn.ui-button { min-height: 0; height: 100%; padding: 0 14px; border: 0; border-radius: 0; }
.episode-cta-split.is-solo .episode-generate-btn.ui-button { border-radius: var(--radius-control-sm); }
</style>

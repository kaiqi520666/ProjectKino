<script setup lang="ts">
import { useId } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import type { PromptReferenceOption } from '@/components/business/prompt-references'
import UiAlert from '@/components/ui/UiAlert.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiTextarea from '@/components/ui/UiTextarea.vue'
import type { ModelCatalogItemOut } from '../api-types'
import type { GridImageReferenceItem } from '../composables/useClipStoryboardGrid'
import type { ImageTier } from '../model-defaults'
import type { EpisodeMissingAssets } from '../storyboard-asset-readiness'
import type { StoryboardClip } from '../studio-storyboard'
import EpisodeAddClipDialog from './EpisodeAddClipDialog.vue'
import EpisodeGridDialog from './EpisodeGridDialog.vue'

withDefaults(
  defineProps<{
    episodeNumber: number
    clip?: StoryboardClip
    clipCount: number
    readyCount: number
    submittingAction: boolean
    episodeActionsLocked: boolean
    missingAssets: EpisodeMissingAssets
    addClipMaxDuration: number
    addClipDurationPresets: number[]
    addClipBusy: boolean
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
    clipToDelete?: number
  }>(),
  {
    clip: undefined,
    gridImageReferences: () => [],
    gridPromptReferences: () => [],
    clipToDelete: undefined,
  },
)

const regenOpen = defineModel<boolean>('regenOpen', { required: true })
const regenScope = defineModel<'clip' | 'episode'>('regenScope', { required: true })
const regenRefreshRefs = defineModel<boolean>('regenRefreshRefs', { required: true })
const regenFeedback = defineModel<string>('regenFeedback', { required: true })
const missingAssetsConfirmOpen = defineModel<boolean>('missingAssetsConfirmOpen', { required: true })

const addClipOpen = defineModel<boolean>('addClipOpen', { required: true })
const addClipFeedback = defineModel<string>('addClipFeedback', { required: true })
const addClipPosition = defineModel<'after' | 'end'>('addClipPosition', { required: true })
const addClipDuration = defineModel<number>('addClipDuration', { required: true })

const gridDialogOpen = defineModel<boolean>('gridDialogOpen', { required: true })
const gridModelId = defineModel<string>('gridModelId', { required: true })
const gridTier = defineModel<ImageTier>('gridTier', { required: true })
const gridRatio = defineModel<string>('gridRatio', { required: true })
const gridPrompt = defineModel<string>('gridPrompt', { required: true })

const deleteOpen = defineModel<boolean>('deleteOpen', { required: true })

const emit = defineEmits<{
  submitRegen: []
  goToAssets: []
  confirmGenerateWithMissingAssets: []
  createBlankClip: []
  submitAiAddClip: []
  planGridPrompt: []
  submitGrid: []
  confirmDelete: []
}>()

const regenFormId = useId()
</script>

<template>
  <UiDialog
    v-model:open="regenOpen"
    title="重新生成分镜"
    :description="regenScope === 'clip' && clip ? `仅重写片段 ${clip.id}，保留其已生成的视频与历史记录。` : `重新按最新剧本生成第 ${episodeNumber} 集全部分镜。`"
  >
    <form :id="regenFormId" class="episode-modal-form" @submit.prevent="emit('submitRegen')">
      <div v-if="clip?.backendId" class="episode-scope-switch" role="radiogroup" aria-label="重生成范围">
        <button
          type="button"
          class="episode-scope-option"
          :class="{ 'is-active': regenScope === 'clip' }"
          @click="regenScope = 'clip'"
        >
          <strong>仅当前片段（片段 {{ clip.id }}）</strong>
          <span>保留已有视频，仅重写本段提示词</span>
        </button>
        <button
          type="button"
          class="episode-scope-option"
          :class="{ 'is-active': regenScope === 'episode' }"
          @click="regenScope = 'episode'"
        >
          <strong>整集分镜（第 {{ episodeNumber }} 集）</strong>
          <span>按最新剧本全量重切并覆盖</span>
        </button>
      </div>

      <label v-if="regenScope === 'clip' && clip?.backendId" class="episode-modal-check">
        <input v-model="regenRefreshRefs" type="checkbox" />
        <span>同时重新匹配参考素材（自动选用最新资产/变体；取消勾选则保留当前参考素材仅重写提示词）</span>
      </label>

      <div v-else class="episode-modal-form">
        <UiAlert
          tone="warning"
          :title="
            readyCount > 0
              ? `重生成整集将覆盖全部 ${clipCount} 个片段，并清空当前 ${readyCount} 个已生成的视频关联`
              : `重生成整集将按最新剧本覆盖本集全部 ${clipCount} 个片段及手动编辑内容`
          "
        />
        <UiAlert
          v-if="missingAssets.missingCount > 0"
          tone="warning"
          :title="`本集还有 ${missingAssets.missingCount} 项资产未配图，配图后再重生成可避免图文冲突`"
        />
      </div>

      <UiTextarea
        v-model="regenFeedback"
        label="修改要求 / 导演意见（可选）"
        :rows="4"
        :maxlength="500"
        :placeholder="
          regenScope === 'clip'
            ? '可留空直接重写；或说明修改方向，例如：节奏放慢、多给女主面部特写、光线更压抑、换用手持跟拍'
            : '可留空按剧本重生成；或说明整集分镜方向，例如：开场前两镜更有压迫感、多用近景特写、林晓回家戏换便装'
        "
      />
    </form>
    <template #footer>
      <UiButton variant="ghost" :disabled="submittingAction" @click="regenOpen = false">取消</UiButton>
      <UiButton
        type="submit"
        :form="regenFormId"
        :variant="regenScope === 'episode' ? 'danger' : 'primary'"
        :disabled="submittingAction || episodeActionsLocked"
      >
        <template #leading><Sparkles :size="14" aria-hidden="true" /></template>
        {{ regenScope === 'clip' && clip ? `开始重生成片段 ${clip.id}` : `确认重生成第 ${episodeNumber} 集分镜` }}
      </UiButton>
    </template>
  </UiDialog>

  <EpisodeAddClipDialog
    v-model:open="addClipOpen"
    v-model:feedback="addClipFeedback"
    v-model:position="addClipPosition"
    v-model:duration="addClipDuration"
    :clip="clip"
    :clip-count="clipCount"
    :add-clip-max-duration="addClipMaxDuration"
    :add-clip-duration-presets="addClipDurationPresets"
    :add-clip-busy="addClipBusy"
    :submitting-action="submittingAction"
    :episode-actions-locked="episodeActionsLocked"
    @create-blank-clip="emit('createBlankClip')"
    @submit-ai-add-clip="emit('submitAiAddClip')"
  />

  <EpisodeGridDialog
    v-model:open="gridDialogOpen"
    v-model:model-id="gridModelId"
    v-model:tier="gridTier"
    v-model:ratio="gridRatio"
    v-model:prompt="gridPrompt"
    :clip="clip"
    :has-storyboard-grid="hasStoryboardGrid"
    :planned-grid-summary="plannedGridSummary"
    :image-models="imageModels"
    :current-grid-model="currentGridModel"
    :grid-image-references="gridImageReferences"
    :grid-total-image-count="gridTotalImageCount"
    :grid-prompt-references="gridPromptReferences"
    :default-grid-ratio="defaultGridRatio"
    :planning-grid-prompt="planningGridPrompt"
    :is-current-clip-grid-generating="isCurrentClipGridGenerating"
    :estimated-grid-quote="estimatedGridQuote"
    @plan-grid-prompt="emit('planGridPrompt')"
    @submit-grid="emit('submitGrid')"
  />

  <UiDialog v-model:open="deleteOpen" title="删除片段" :description="`确定删除本集的片段 ${clipToDelete} 吗？`">
    <template #footer>
      <UiButton variant="ghost" @click="deleteOpen = false">取消</UiButton>
      <UiButton variant="danger" @click="emit('confirmDelete')">确认删除</UiButton>
    </template>
  </UiDialog>

  <UiDialog
    v-model:open="missingAssetsConfirmOpen"
    :title="`第 ${episodeNumber} 集尚有 ${missingAssets.missingCount} 项资产未配图`"
    description="缺图角色或场景将只能凭文字生成分镜，可能与后续上传或生成的参考图外观冲突。"
  >
    <div class="episode-missing-list">
      <p v-if="missingAssets.missingScenes.length" class="episode-missing-row is-scene">
        <strong>场景：</strong>{{ missingAssets.missingScenes.map((item) => item.name).join('、') }}
      </p>
      <p v-if="missingAssets.missingCharacters.length" class="episode-missing-row">
        <strong>角色：</strong>{{ missingAssets.missingCharacters.map((item) => item.name).join('、') }}
      </p>
      <p v-if="missingAssets.missingProps.length" class="episode-missing-row">
        <strong>物品：</strong>{{ missingAssets.missingProps.map((item) => item.name).join('、') }}
      </p>
    </div>
    <template #footer>
      <UiButton variant="ghost" :disabled="submittingAction" @click="emit('goToAssets')">去资产页配图</UiButton>
      <UiButton
        variant="primary"
        :loading="submittingAction"
        :disabled="submittingAction || episodeActionsLocked"
        @click="emit('confirmGenerateWithMissingAssets')"
      >
        仍直接生成
      </UiButton>
    </template>
  </UiDialog>
</template>

<style scoped>
.episode-modal-form { display: flex; flex-direction: column; gap: 12px; }
.episode-scope-switch { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.episode-scope-option {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 10px 12px;
  border: 1px solid var(--border-control);
  border-radius: 8px;
  background: var(--color-canvas);
  color: var(--color-text);
  text-align: left;
  cursor: pointer;
  transition: border-color 140ms ease, background-color 140ms ease;
}
.episode-scope-option strong { font-size: 13px; font-weight: 600; }
.episode-scope-option span { font-size: 11px; color: var(--color-muted); }
.episode-scope-option:hover { border-color: var(--gold-border); }
.episode-scope-option.is-active { border-color: var(--color-gold); background: var(--gold-tint); }
.episode-scope-option.is-active strong { color: var(--color-gold-soft); }
.episode-modal-check {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: var(--color-canvas);
  font-size: 12px;
  line-height: 1.5;
  color: var(--color-text);
  cursor: pointer;
  user-select: none;
}
.episode-modal-check input { width: 15px; height: 15px; margin-top: 2px; flex: none; accent-color: var(--color-gold); cursor: pointer; }
.episode-missing-list { display: flex; flex-direction: column; gap: 6px; font-size: 13px; line-height: 1.55; }
.episode-missing-row { margin: 0; color: var(--color-muted); overflow-wrap: anywhere; }
.episode-missing-row strong { color: var(--color-text); }
.episode-missing-row.is-scene strong { color: var(--color-gold-soft); }
</style>

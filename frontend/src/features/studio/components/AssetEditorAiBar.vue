<script setup lang="ts">
import { Plus, Sparkles, X } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import type { ModelCatalogItemOut } from '../api-types'
import ImageModelPicker from './ImageModelPicker.vue'
import ImageParamsPopover from './ImageParamsPopover.vue'

export interface ReferenceImageItem {
  url: string
  label: string
  isParent?: boolean
}

const modelId = defineModel<string>('modelId', { required: true })
const tier = defineModel<'web' | '1k' | '2k' | '4k'>('tier', { required: true })
const ratio = defineModel<string>('ratio', { required: true })

defineProps<{
  persisted: boolean
  imageModels: ModelCatalogItemOut[]
  currentModel: ModelCatalogItemOut | null
  defaultRatio: string
  selectedRefs: ReferenceImageItem[]
  maxRefImages: number
  canUseCurrentImageAsRef: boolean
  estimatedAmount: string
  hasImage: boolean
  generatingImage: boolean
  canGenerateAiImage: boolean
}>()

const emit = defineEmits<{
  addCurrentImageAsRef: []
  openRefPicker: []
  removeReference: [url: string]
  generate: []
}>()
</script>

<template>
  <div class="asset-ai-bar">
    <div v-if="persisted" class="asset-ref-bar">
      <div class="asset-ref-head">
        <span class="asset-ref-title">
          参考图（{{ selectedRefs.length }}/{{ maxRefImages }}）
        </span>
        <div class="asset-ref-actions">
          <button
            v-if="canUseCurrentImageAsRef"
            type="button"
            class="asset-ref-action"
            @click="emit('addCurrentImageAsRef')"
          >
            + 用当前图微调
          </button>
          <button
            type="button"
            class="asset-ref-action"
            :disabled="selectedRefs.length >= maxRefImages"
            @click="emit('openRefPicker')"
          >
            <Plus :size="11" aria-hidden="true" />选参考图
          </button>
        </div>
      </div>
      <div v-if="selectedRefs.length" class="asset-ref-list">
        <div v-for="refItem in selectedRefs" :key="refItem.url" class="asset-ref-chip" :title="refItem.label">
          <img
            :src="ossImageUrl(refItem.url, 'thumb')"
            alt=""
            loading="lazy"
            decoding="async"
            @error="fallbackImgToOriginal($event, refItem.url)"
          />
          <span>{{ refItem.isParent ? '主图' : refItem.label }}</span>
          <button type="button" aria-label="移除参考图" @click="emit('removeReference', refItem.url)">
            <X :size="11" aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>

    <div class="asset-ai-row">
      <div class="asset-ai-controls">
        <ImageModelPicker
          v-model="modelId"
          :models="imageModels"
          :tier="tier"
          :disabled="generatingImage"
        />
        <ImageParamsPopover
          v-model:tier="tier"
          v-model:ratio="ratio"
          :model="currentModel"
          :default-ratio="defaultRatio"
          mode="single"
          :disabled="generatingImage"
        />
      </div>
      <div class="asset-cta-split" :class="{ 'is-solo': !estimatedAmount || generatingImage }">
        <span v-if="estimatedAmount && !generatingImage" class="asset-cta-cost">
          <Sparkles :size="13" class="asset-cta-cost-icon" aria-hidden="true" />
          <strong class="asset-cta-cost-num">{{ estimatedAmount }}</strong>
          <span class="asset-cta-cost-unit">积分</span>
        </span>
        <UiButton
          class="asset-regenerate"
          variant="primary"
          size="sm"
          :loading="generatingImage"
          :disabled="!canGenerateAiImage"
          @click="emit('generate')"
        >
          <template v-if="!generatingImage" #leading><Sparkles :size="14" aria-hidden="true" /></template>
          {{ selectedRefs.length ? '垫图生成' : hasImage ? '重新生成形象' : 'AI 生成形象' }}
        </UiButton>
      </div>
    </div>
  </div>
</template>

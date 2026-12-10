<script setup lang="ts">
import { computed, ref, useTemplateRef, watch } from 'vue'
import { ImageIcon, LayoutGrid, Sparkles, Trash2 } from 'lucide-vue-next'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import UiAlert from '@/components/ui/UiAlert.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiSegmented from '@/components/ui/UiSegmented.vue'
import { apiErrorMessage } from '@/lib/api-error'
import { uploadFileToOss } from '@/lib/oss'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import { useUiStore } from '@/stores/ui'
import { updateAssetSceneViewApi } from '../api'
import type { ModelCatalogItemOut, PersistedAssetOut, SceneViewKey } from '../api-types'
import { resolveDefaultImageModel } from '../model-defaults'
import {
  countAssetSceneViews,
  SCENE_VIEW_KEYS,
  SCENE_VIEW_LABELS,
  type StudioAsset,
  type StudioAssetDraft,
} from '../studio-assets'
import ImageModelPicker from './ImageModelPicker.vue'

const DEFAULT_SCENE_VIEW_MODEL_ID = 'gpt-image-2.6-sunburst'
const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/avif', 'image/bmp']
const SCENE_VIEW_TIER_OPTIONS = [
  { value: '2k', label: '2K' },
  { value: '4k', label: '4K' },
] as const

const props = defineProps<{
  projectId: string
  projectName?: string
  asset: StudioAsset
  draft: StudioAssetDraft
  imageModels: ModelCatalogItemOut[]
  persisted: boolean
  loadingImage: boolean
  generatingImage: boolean
  generatingSceneViews: boolean
}>()

const emit = defineEmits<{
  generate: [options: { modelId: string; tier: '2k' | '4k' }]
  sceneViewsUpdated: [updated: PersistedAssetOut]
}>()

const ui = useUiStore()
const sceneViewModelId = ref(DEFAULT_SCENE_VIEW_MODEL_ID)
const sceneViewTier = ref<'2k' | '4k'>('2k')
const sceneViewFileInput = useTemplateRef<HTMLInputElement>('sceneViewFileInput')
const pendingUploadViewKey = ref<SceneViewKey | null>(null)
const uploadingSceneViewKey = ref<SceneViewKey | null>(null)
const deletingSceneViewKey = ref<SceneViewKey | null>(null)

function isHttpUrl(url?: string | null): url is string {
  return typeof url === 'string' && /^https?:\/\//i.test(url.trim())
}

watch(
  () => props.asset.id,
  () => {
    const svModel = resolveDefaultImageModel(
      props.imageModels,
      props.asset.sceneViews?.modelId || DEFAULT_SCENE_VIEW_MODEL_ID,
    )
    sceneViewModelId.value = svModel?.id ?? DEFAULT_SCENE_VIEW_MODEL_ID
    sceneViewTier.value = props.asset.sceneViews?.tier === '4k' ? '4k' : '2k'
  },
  { immediate: true },
)

const sceneViewCurrentModel = computed(
  () => props.imageModels.find((m) => m.id === sceneViewModelId.value) ?? props.imageModels[0] ?? null,
)

const sceneViewTierOptionsForModel = computed(() => {
  const prices = sceneViewCurrentModel.value?.imagePrices ?? []
  const supported = new Set(prices.map((p) => p.tier))
  return SCENE_VIEW_TIER_OPTIONS.map((opt) => ({
    ...opt,
    disabled: supported.size > 0 && !supported.has(opt.value),
  }))
})

watch(sceneViewCurrentModel, (model) => {
  if (!model?.imagePrices?.length) return
  const supported = new Set(model.imagePrices.map((p) => p.tier))
  if (!supported.has(sceneViewTier.value)) {
    if (supported.has('2k')) sceneViewTier.value = '2k'
    else if (supported.has('4k')) sceneViewTier.value = '4k'
  }
})

const sceneViewEstimatedAmount = computed(() => {
  const price = sceneViewCurrentModel.value?.imagePrices.find((p) => p.tier === sceneViewTier.value)
  if (!price) return ''
  const num = Number(price.creditPrice)
  return Number.isFinite(num) ? String(Number(num.toFixed(2))) : ''
})

const sceneViewCount = computed(() => countAssetSceneViews(props.asset))

const sceneDownloadPrefix = computed(() => {
  const baseName = props.draft.name.trim() || props.asset.name || '场景'
  return props.projectName?.trim() ? `${props.projectName.trim()}_${baseName}` : baseName
})

const sceneViewPreviewItems = computed(() => {
  const items: Array<{ src: string; title: string; downloadName: string }> = []
  const baseName = props.draft.name.trim() || props.asset.name || '场景'
  const prefix = sceneDownloadPrefix.value
  if (props.draft.imageUrl) {
    items.push({
      src: props.draft.imageUrl,
      title: `${baseName} · ${SCENE_VIEW_LABELS.front}`,
      downloadName: `${prefix}_${SCENE_VIEW_LABELS.front}`,
    })
  }
  const views = props.asset.sceneViews?.views
  if (views) {
    for (const key of SCENE_VIEW_KEYS) {
      const url = views[key]?.url
      if (url) {
        items.push({
          src: url,
          title: `${baseName} · ${SCENE_VIEW_LABELS[key]}`,
          downloadName: `${prefix}_${SCENE_VIEW_LABELS[key]}`,
        })
      }
    }
  }
  return items
})

const canGenerateSceneViews = computed(
  () =>
    props.persisted
    && !!props.asset.backendId
    && !!props.draft.imageUrl
    && isHttpUrl(props.draft.imageUrl)
    && !!sceneViewCurrentModel.value
    && !props.loadingImage
    && !props.generatingImage
    && !props.generatingSceneViews,
)

function triggerGenerate() {
  if (!canGenerateSceneViews.value) return
  emit('generate', {
    modelId: sceneViewCurrentModel.value?.id ?? sceneViewModelId.value,
    tier: sceneViewTier.value,
  })
}

function startUploadSceneView(viewKey: SceneViewKey) {
  if (!props.persisted || !props.asset.backendId || uploadingSceneViewKey.value) return
  pendingUploadViewKey.value = viewKey
  sceneViewFileInput.value?.click()
}

async function uploadSceneView(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.[0]
  const viewKey = pendingUploadViewKey.value
  const targetAsset = props.asset
  input.value = ''
  pendingUploadViewKey.value = null
  if (!file || !viewKey || !targetAsset.backendId || !props.projectId) return
  if (!IMAGE_TYPES.includes(file.type)) {
    ui.notify('请选择 JPG、PNG、WebP、GIF、AVIF 或 BMP 图片', 'error')
    return
  }
  uploadingSceneViewKey.value = viewKey
  try {
    const uploaded = await uploadFileToOss(file, 'image')
    const updated = await updateAssetSceneViewApi(props.projectId, targetAsset.backendId, viewKey, {
      url: uploaded.url,
      key: uploaded.key,
    })
    emit('sceneViewsUpdated', updated)
    ui.notify(`已更新「${SCENE_VIEW_LABELS[viewKey]}」`, 'success')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    if (uploadingSceneViewKey.value === viewKey) uploadingSceneViewKey.value = null
  }
}

async function deleteSceneView(viewKey: SceneViewKey) {
  const targetAsset = props.asset
  if (!targetAsset.backendId || !props.projectId || deletingSceneViewKey.value) return
  deletingSceneViewKey.value = viewKey
  try {
    const updated = await updateAssetSceneViewApi(props.projectId, targetAsset.backendId, viewKey, {
      url: null,
    })
    emit('sceneViewsUpdated', updated)
    ui.notify(`已移除「${SCENE_VIEW_LABELS[viewKey]}」`, 'info')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    if (deletingSceneViewKey.value === viewKey) deletingSceneViewKey.value = null
  }
}
</script>

<template>
  <section class="asset-scene-views" aria-label="场景多视角">
    <input
      ref="sceneViewFileInput"
      type="file"
      :accept="IMAGE_TYPES.join(',')"
      hidden
      @change="uploadSceneView"
    />
    <div class="asset-scene-views-head">
      <div class="asset-scene-views-title">
        <span class="ui-label">场景多视角</span>
        <UiBadge v-if="asset.sceneViewsStale" tone="danger">视角过期</UiBadge>
        <UiBadge
          v-else-if="asset.sceneViews?.status === 'failed_crop' && sceneViewCount === 0"
          tone="gold"
        >
          未分屏
        </UiBadge>
        <UiBadge v-else-if="sceneViewCount > 0" tone="success">{{ sceneViewCount }} 视角</UiBadge>
        <UiBadge v-else-if="asset.sceneViewRecommended" tone="gold">推荐多视角</UiBadge>
      </div>
      <div class="asset-scene-views-controls">
        <ImageModelPicker
          v-model="sceneViewModelId"
          :models="imageModels"
          :tier="sceneViewTier"
          :disabled="generatingSceneViews"
        />
        <UiSegmented
          v-model="sceneViewTier"
          :options="sceneViewTierOptionsForModel"
          size="sm"
          aria-label="多视角清晰度"
        />
        <div
          class="asset-cta-split"
          :class="{ 'is-solo': !sceneViewEstimatedAmount || generatingSceneViews }"
        >
          <span
            v-if="sceneViewEstimatedAmount && !generatingSceneViews"
            class="asset-cta-cost"
          >
            <Sparkles :size="13" class="asset-cta-cost-icon" aria-hidden="true" />
            <strong class="asset-cta-cost-num">{{ sceneViewEstimatedAmount }}</strong>
            <span class="asset-cta-cost-unit">积分</span>
          </span>
          <UiButton
            class="asset-regenerate"
            variant="primary"
            size="sm"
            :loading="generatingSceneViews"
            :disabled="!canGenerateSceneViews"
            @click="triggerGenerate"
          >
            <template v-if="!generatingSceneViews" #leading>
              <LayoutGrid :size="14" aria-hidden="true" />
            </template>
            {{ sceneViewCount > 0 ? '重新生成' : '生成多视角' }}
          </UiButton>
        </div>
      </div>
    </div>

    <UiAlert
      v-if="asset.sceneViewsStale"
      tone="warning"
      title="主图已更新，当前多视角已过期，请重新生成。"
    />
    <UiAlert
      v-else-if="asset.sceneViews?.status === 'failed_crop'"
      tone="warning"
      title="本次未检测到 2×2 分屏，请重新生成。"
    >
      <ImagePreview
        v-if="asset.sceneViews.sheetImageUrl"
        :src="asset.sceneViews.sheetImageUrl"
        :title="`${draft.name.trim() || asset.name} · 2×2 原图`"
        :download-name="`${sceneDownloadPrefix}_2x2原图`"
      >
        <template #trigger>
          <button type="button" class="asset-scene-sheet-link">查看本次生成原图</button>
        </template>
      </ImagePreview>
    </UiAlert>

    <div class="asset-scene-views-grid">
      <div class="asset-scene-view-card">
        <div class="asset-scene-view-thumb">
          <ImagePreview
            v-if="draft.imageUrl"
            :src="draft.imageUrl"
            :title="`${draft.name.trim() || asset.name} · ${SCENE_VIEW_LABELS.front}`"
            :download-name="`${sceneDownloadPrefix}_${SCENE_VIEW_LABELS.front}`"
            :items="sceneViewPreviewItems"
          >
            <template #trigger>
              <button type="button" class="asset-scene-view-open" aria-label="预览主视角">
                <img
                  :src="ossImageUrl(draft.imageUrl, 'card')"
                  alt=""
                  loading="lazy"
                  decoding="async"
                  @error="fallbackImgToOriginal($event, draft.imageUrl)"
                />
              </button>
            </template>
          </ImagePreview>
          <ImageIcon v-else :size="20" :stroke-width="1.5" aria-hidden="true" />
        </div>
        <div class="asset-scene-view-foot">
          <span class="asset-scene-view-label">{{ SCENE_VIEW_LABELS.front }}</span>
        </div>
      </div>

      <div
        v-for="viewKey in SCENE_VIEW_KEYS"
        :key="viewKey"
        class="asset-scene-view-card"
      >
        <div class="asset-scene-view-thumb">
          <ImagePreview
            v-if="asset.sceneViews?.views?.[viewKey]?.url"
            :src="asset.sceneViews.views[viewKey]!.url"
            :title="`${draft.name.trim() || asset.name} · ${SCENE_VIEW_LABELS[viewKey]}`"
            :download-name="`${sceneDownloadPrefix}_${SCENE_VIEW_LABELS[viewKey]}`"
            :items="sceneViewPreviewItems"
          >
            <template #trigger>
              <button
                type="button"
                class="asset-scene-view-open"
                :aria-label="`预览${SCENE_VIEW_LABELS[viewKey]}`"
              >
                <img
                  :src="ossImageUrl(asset.sceneViews.views[viewKey]!.url, 'card')"
                  alt=""
                  loading="lazy"
                  decoding="async"
                  @error="fallbackImgToOriginal($event, asset.sceneViews.views[viewKey]!.url)"
                />
              </button>
            </template>
          </ImagePreview>
          <ImageIcon v-else :size="20" :stroke-width="1.5" aria-hidden="true" />
        </div>
        <div class="asset-scene-view-foot">
          <span class="asset-scene-view-label">{{ SCENE_VIEW_LABELS[viewKey] }}</span>
          <div class="asset-scene-view-actions">
            <UiButton
              variant="outline"
              size="sm"
              :loading="uploadingSceneViewKey === viewKey"
              :disabled="generatingSceneViews || !!uploadingSceneViewKey || !!deletingSceneViewKey"
              @click="startUploadSceneView(viewKey)"
            >
              替换
            </UiButton>
            <UiButton
              v-if="asset.sceneViews?.views?.[viewKey]?.url"
              class="asset-scene-view-del"
              variant="secondary"
              size="sm"
              :loading="deletingSceneViewKey === viewKey"
              :disabled="generatingSceneViews || !!uploadingSceneViewKey || !!deletingSceneViewKey"
              :aria-label="`删除${SCENE_VIEW_LABELS[viewKey]}`"
              @click="deleteSceneView(viewKey)"
            >
              <template v-if="deletingSceneViewKey !== viewKey" #leading>
                <Trash2 :size="12" aria-hidden="true" />
              </template>
            </UiButton>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

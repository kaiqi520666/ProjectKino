<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { Save, Sparkles } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import UiTextarea from '@/components/ui/UiTextarea.vue'
import AssetLibraryDialog from '@/features/assets/AssetLibraryDialog.vue'
import type { AssetLibraryItem } from '@/features/assets/asset-library-types'
import { apiErrorMessage } from '@/lib/api-error'
import { uploadFileToOss } from '@/lib/oss'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { suggestVariantPromptApi } from '../api'
import type { ModelCatalogItemOut, PersistedAssetOut } from '../api-types'
import { resolveDefaultImageModel, resolveImageTierForModel, type ImageTier } from '../model-defaults'
import { assetKindOptions, findParentAsset, variantLabelSuggestions } from '../studio-assets'
import type { StudioAsset, StudioAssetDraft, StudioAssetKind } from '../studio-assets'
import AssetEditorAiBar, { type ReferenceImageItem } from './AssetEditorAiBar.vue'
import AssetEditorImagePane from './AssetEditorImagePane.vue'
import AssetSceneViewsPanel from './AssetSceneViewsPanel.vue'
import './studio-asset-editor.css'

const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/avif', 'image/bmp']

const props = withDefaults(
  defineProps<{
    projectId?: string
    projectName?: string
    imageModels?: ModelCatalogItemOut[]
    projectAssets?: StudioAsset[]
    defaultModelId?: string
    defaultTier?: ImageTier
    persisted?: boolean
    generatingImage?: boolean
    activeSceneViewAssetIds?: ReadonlySet<string>
  }>(),
  {
    projectId: '',
    projectName: '',
    imageModels: () => [],
    projectAssets: () => [],
    defaultModelId: undefined,
    defaultTier: undefined,
    persisted: false,
    generatingImage: false,
    activeSceneViewAssetIds: () => new Set<string>(),
  },
)

const emit = defineEmits<{
  create: [kind: StudioAssetKind, draft: StudioAssetDraft]
  save: [id: string, draft: StudioAssetDraft]
  generateImage: [
    asset: StudioAsset,
    options: {
      modelId: string
      tier: 'web' | '1k' | '2k' | '4k'
      ratio: string
      referenceUrls: string[]
      draft: StudioAssetDraft
    },
  ]
  generateSceneViews: [
    asset: StudioAsset,
    options: {
      modelId: string
      tier: '2k' | '4k'
      draft: StudioAssetDraft
    },
  ]
  sceneViewsUpdated: [updated: PersistedAssetOut]
  openHistory: [asset: StudioAsset]
}>()

const auth = useAuthStore()
const ui = useUiStore()
const formId = useId()
const open = ref(false)
const asset = ref<StudioAsset>()
const parentForCreate = ref<StudioAsset>()
const kind = ref<StudioAssetKind>('character')
const draft = ref<StudioAssetDraft>()
const libraryOpen = ref(false)
const pickingTarget = ref<'image' | 'ref'>('image')
const loadingImage = ref(false)
const suggestingVariantPrompt = ref(false)
const imageError = ref('')
const imageNotice = ref('')
const selectedModelId = ref('gpt-image-2')
const selectedTier = ref<'web' | '1k' | '2k' | '4k'>('1k')
const selectedRatio = ref('16:9')
const selectedRefs = ref<ReferenceImageItem[]>([])
let opener: HTMLButtonElement | undefined

const labelSuggestions = computed(() => variantLabelSuggestions[kind.value])
const modelCatalogList = computed<ModelCatalogItemOut[]>(() => props.imageModels)

const isGeneratingSceneViews = computed(
  () => Boolean(asset.value?.backendId && props.activeSceneViewAssetIds.has(asset.value.backendId)),
)

const resolvedParent = computed<StudioAsset | undefined>(() => {
  if (parentForCreate.value) return parentForCreate.value
  if (asset.value) return findParentAsset(props.projectAssets, asset.value)
  return undefined
})

const isVariant = computed(() => Boolean(parentForCreate.value || asset.value?.parentAssetId))

const currentModel = computed(
  () => modelCatalogList.value.find((m) => m.id === selectedModelId.value) ?? modelCatalogList.value[0] ?? null,
)

const maxRefImages = computed(() => {
  const raw = Number(currentModel.value?.capabilities?.maxReferenceImages)
  return Number.isFinite(raw) && raw > 0 ? Math.min(16, Math.round(raw)) : 9
})

const defaultRatio = computed(() => (kind.value === 'prop' ? '1:1' : '16:9'))

const estimatedAmount = computed(() => {
  const price = currentModel.value?.imagePrices.find((p) => p.tier === selectedTier.value)
  if (!price) return ''
  const num = Number(price.creditPrice)
  return Number.isFinite(num) ? String(Number(num.toFixed(2))) : ''
})

const canSuggestVariantPrompt = computed(
  () =>
    props.persisted
    && !!props.projectId
    && isVariant.value
    && !!resolvedParent.value?.backendId
    && !!(draft.value?.variantLabel ?? '').trim()
    && !suggestingVariantPrompt.value,
)

const canGenerateAiImage = computed(
  () =>
    props.persisted
    && !!asset.value?.backendId
    && !!currentModel.value
    && !!draft.value?.prompt.trim()
    && !loadingImage.value
    && !props.generatingImage,
)

const canSubmit = computed(() => {
  if (!draft.value?.name.trim() || loadingImage.value) return false
  if (isVariant.value && !(draft.value.variantLabel ?? '').trim()) return false
  return true
})

const dialogTitle = computed(() => {
  if (asset.value) return isVariant.value ? '编辑变体' : '编辑资产'
  return isVariant.value ? `${parentForCreate.value?.name ?? ''} · 新增变体` : '增加资产'
})

const selectedRefUrls = computed(() => selectedRefs.value.map((r) => r.url))
const selectedRefUrlSet = computed(() => new Set(selectedRefUrls.value))

const canUseCurrentImageAsRef = computed(
  () =>
    !!draft.value?.imageUrl
    && isHttpUrl(draft.value.imageUrl)
    && !selectedRefUrlSet.value.has(draft.value.imageUrl)
    && selectedRefs.value.length < maxRefImages.value,
)

function isHttpUrl(url?: string | null): url is string {
  return typeof url === 'string' && /^https?:\/\//i.test(url.trim())
}

function openPicker(target: 'image' | 'ref') {
  pickingTarget.value = target
  libraryOpen.value = true
}

function handleLibrarySelect(item: AssetLibraryItem) {
  if (!item.mediaUrl) return
  chooseImage(item.mediaUrl, item.mediaKey)
}

function handleLibraryConfirm(items: AssetLibraryItem[]) {
  const parentUrl = resolvedParent.value?.imageUrl
  const next: ReferenceImageItem[] = []
  const seen = new Set<string>()
  for (const item of items) {
    if (!item.mediaUrl || !isHttpUrl(item.mediaUrl) || seen.has(item.mediaUrl)) continue
    seen.add(item.mediaUrl)
    next.push({
      url: item.mediaUrl,
      label: item.title,
      isParent: Boolean(parentUrl && item.mediaUrl === parentUrl),
    })
  }
  selectedRefs.value = next.slice(0, maxRefImages.value)
}

function applyInitialImageDefaults(source?: StudioAsset, hasParentRef = false) {
  const sunburstId = !props.defaultModelId && hasParentRef
    ? modelCatalogList.value.find((m) => m.id === 'gpt-image-2.6-sunburst')?.id
    : undefined
  const preferredId = source?.imageModelId || props.defaultModelId || sunburstId
  const chosenModel = resolveDefaultImageModel(modelCatalogList.value, preferredId)
  selectedModelId.value = chosenModel?.id ?? 'gpt-image-2'
  selectedTier.value = resolveImageTierForModel(chosenModel, source?.imageTier || props.defaultTier)
}

function edit(source: StudioAsset, trigger: HTMLButtonElement) {
  const { name, description, prompt, imageUrl, imageKey, voice, parentAssetId, variantLabel } = source
  asset.value = source
  parentForCreate.value = undefined
  kind.value = source.kind

  const parent = findParentAsset(props.projectAssets, source)
  const initialRefs: ReferenceImageItem[] = []
  if (parent?.imageUrl && isHttpUrl(parent.imageUrl)) {
    initialRefs.push({ url: parent.imageUrl, label: `${parent.name}（主图）`, isParent: true })
  }
  selectedRefs.value = initialRefs

  applyInitialImageDefaults(source, initialRefs.length > 0)
  selectedRatio.value = source.kind === 'prop' ? '1:1' : '16:9'
  openEditor(
    { name, description, prompt, imageUrl, imageKey, voice, parentAssetId, variantLabel: variantLabel ?? '' },
    trigger,
  )
}

function create(initialKind: StudioAssetKind, trigger: HTMLButtonElement) {
  asset.value = undefined
  parentForCreate.value = undefined
  selectedRefs.value = []
  kind.value = initialKind
  applyInitialImageDefaults(undefined, false)
  selectedRatio.value = initialKind === 'prop' ? '1:1' : '16:9'
  openEditor({ name: '', description: '', prompt: '', voice: '', variantLabel: '' }, trigger)
}

function createVariant(parent: StudioAsset, trigger: HTMLButtonElement) {
  asset.value = undefined
  parentForCreate.value = parent
  selectedRefs.value =
    parent.imageUrl && isHttpUrl(parent.imageUrl)
      ? [{ url: parent.imageUrl, label: `${parent.name}（主图）`, isParent: true }]
      : []
  kind.value = parent.kind
  applyInitialImageDefaults(undefined, selectedRefs.value.length > 0)
  selectedRatio.value = parent.kind === 'prop' ? '1:1' : '16:9'
  openEditor(
    {
      name: parent.name,
      description: parent.description,
      prompt: parent.prompt,
      voice: parent.voice ?? '',
      parentAssetId: parent.backendId,
      variantLabel: '',
    },
    trigger,
  )
}

function openEditor(fields: StudioAssetDraft, trigger: HTMLButtonElement) {
  draft.value = fields
  opener = trigger
  libraryOpen.value = false
  loadingImage.value = false
  imageError.value = ''
  imageNotice.value = ''
  open.value = true
}

function selectKind(value: string | undefined) {
  if (value === 'character' || value === 'scene' || value === 'prop') {
    kind.value = value
    if (draft.value && value !== 'character') draft.value.voice = ''
    selectedRatio.value = value === 'prop' ? '1:1' : '16:9'
  }
}

function close() {
  open.value = false
}

watch(open, (isOpen) => {
  if (isOpen) return
  const trigger = opener
  opener = undefined
  asset.value = undefined
  parentForCreate.value = undefined
  draft.value = undefined
  selectedRefs.value = []
  libraryOpen.value = false
  loadingImage.value = false
  imageError.value = ''
  imageNotice.value = ''
  requestAnimationFrame(() => trigger?.focus({ preventScroll: true }))
}, { flush: 'sync' })

function chooseImage(imageUrl: string, imageKey?: string) {
  if (!draft.value) return
  draft.value.imageUrl = imageUrl
  draft.value.imageKey = imageKey
  imageError.value = ''
  libraryOpen.value = false
}

function toggleReference(url: string, label: string, isParent = false) {
  if (!isHttpUrl(url)) return
  if (selectedRefs.value.some((item) => item.url === url)) {
    selectedRefs.value = selectedRefs.value.filter((item) => item.url !== url)
    return
  }
  if (selectedRefs.value.length >= maxRefImages.value) {
    ui.notify(`当前模型最多支持 ${maxRefImages.value} 张参考图`, 'info')
    return
  }
  selectedRefs.value = [...selectedRefs.value, { url, label, isParent }]
}

function removeReference(url: string) {
  selectedRefs.value = selectedRefs.value.filter((item) => item.url !== url)
}

function addCurrentImageAsRef() {
  if (!draft.value?.imageUrl || !canUseCurrentImageAsRef.value) return
  toggleReference(draft.value.imageUrl, '当前图片')
}

function removeImage() {
  if (draft.value) {
    draft.value.imageUrl = undefined
    draft.value.imageKey = undefined
  }
  imageError.value = ''
  imageNotice.value = ''
}

async function handleUploadImage(file: File) {
  const target = draft.value
  if (!target) return
  imageError.value = ''
  imageNotice.value = ''
  if (!IMAGE_TYPES.includes(file.type)) {
    imageError.value = '请选择 JPG、PNG、WebP、GIF、AVIF 或 BMP 图片。'
    return
  }

  loadingImage.value = true
  try {
    if (props.persisted) {
      try {
        const uploaded = await uploadFileToOss(file, 'image')
        if (draft.value === target) {
          chooseImage(uploaded.url, uploaded.key)
          imageNotice.value = '图片已直传至阿里云 OSS。'
        }
        return
      } catch (err) {
        const msg = apiErrorMessage(err)
        if (!msg.includes('OSS')) {
          if (draft.value === target) imageError.value = msg
          return
        }
        if (draft.value === target) {
          imageNotice.value = '阿里云 OSS 尚未配置，已暂存本地预览（生视频需先配置 OSS 后重新上传）。'
        }
      }
    }

    const imageUrl = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.onerror = () => reject(reader.error)
      reader.readAsDataURL(file)
    })
    const image = new Image()
    image.src = imageUrl
    await image.decode()
    if (draft.value === target) chooseImage(imageUrl, undefined)
  } catch {
    if (draft.value === target) imageError.value = '无法读取这张图片，请换一张。'
  } finally {
    if (draft.value === target) loadingImage.value = false
  }
}

async function suggestVariantPromptWithAi() {
  const parent = resolvedParent.value
  const label = (draft.value?.variantLabel ?? '').trim()
  if (!props.projectId || !parent?.backendId || !label || !draft.value || suggestingVariantPrompt.value) return
  suggestingVariantPrompt.value = true
  try {
    const customNote =
      draft.value.description.trim() && draft.value.description.trim() !== parent.description.trim()
        ? draft.value.description.trim()
        : ''
    const result = await suggestVariantPromptApi(props.projectId, parent.backendId, {
      variantLabel: label,
      note: customNote,
    })
    if (draft.value) {
      draft.value.prompt = result.prompt
      if (!customNote && result.description) {
        draft.value.description = result.description
      }
    }
    void auth.refreshBalance()
    ui.notify(`已根据「${label}」生成锁脸/锁景变体提示词`, 'success')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    suggestingVariantPrompt.value = false
  }
}

function triggerAiImage() {
  if (!asset.value || !draft.value || !canGenerateAiImage.value) return
  emit('generateImage', asset.value, {
    modelId: selectedModelId.value,
    tier: selectedTier.value,
    ratio: selectedRatio.value,
    referenceUrls: selectedRefs.value.map((item) => item.url),
    draft: { ...draft.value },
  })
}

function handleGenerateSceneViews(options: { modelId: string; tier: '2k' | '4k' }) {
  if (!asset.value || !draft.value) return
  emit('generateSceneViews', asset.value, {
    ...options,
    draft: { ...draft.value },
  })
}

function syncAsset(updated: StudioAsset) {
  if (!asset.value) return
  if (asset.value.backendId !== updated.backendId && asset.value.id !== updated.id) return
  asset.value = updated
  if (draft.value) {
    draft.value.imageUrl = updated.imageUrl
    draft.value.imageKey = updated.imageKey
  }
}

function submit() {
  if (!draft.value || !canSubmit.value) return
  if (asset.value) emit('save', asset.value.id, draft.value)
  else emit('create', kind.value, draft.value)
}

defineExpose({ create, createVariant, edit, close, syncAsset })
</script>

<template>
  <UiDialog v-model:open="open" :title="dialogTitle" size="landscape">
    <form v-if="draft" :id="formId" class="asset-edit-form" @submit.prevent="submit">
      <div class="asset-edit-fields">
        <UiSelect
          v-if="!asset && !isVariant"
          :model-value="kind"
          label="类型"
          :options="assetKindOptions"
          required
          @update:model-value="selectKind"
        />
        <div v-if="isVariant" class="asset-variant-box">
          <UiInput
            v-model="draft.variantLabel"
            label="状态标签"
            placeholder="例如：晚宴礼服、深夜、碎裂"
            required
          />
          <div class="asset-variant-suggestions">
            <button
              v-for="chip in labelSuggestions"
              :key="chip"
              type="button"
              class="asset-variant-chip"
              :class="{ 'is-active': draft.variantLabel === chip }"
              @click="draft.variantLabel = chip"
            >
              {{ chip }}
            </button>
          </div>
        </div>
        <UiInput v-model="draft.name" label="名称" required />
        <div class="asset-description-field">
          <UiTextarea v-model="draft.description" label="描述" :rows="2" />
        </div>
        <div v-if="kind === 'character'" class="asset-voice-field">
          <UiTextarea v-model="draft.voice" label="音色" :rows="2" />
        </div>
        <div class="asset-prompt-field">
          <div class="asset-prompt-head">
            <span class="ui-label">文生图提示词</span>
            <UiButton
              v-if="isVariant && persisted && resolvedParent?.backendId"
              type="button"
              variant="outline"
              size="sm"
              :loading="suggestingVariantPrompt"
              :disabled="!canSuggestVariantPrompt"
              title="根据状态标签自动改写参考图锁脸/锁景提示词"
              @click="suggestVariantPromptWithAi"
            >
              <template v-if="!suggestingVariantPrompt" #leading><Sparkles :size="13" aria-hidden="true" /></template>
              AI 生成变体提示词
            </UiButton>
          </div>
          <UiTextarea
            v-model="draft.prompt"
            aria-label="文生图提示词"
            :rows="4"
          />
        </div>
        <AssetEditorAiBar
          v-if="asset"
          v-model:model-id="selectedModelId"
          v-model:tier="selectedTier"
          v-model:ratio="selectedRatio"
          :persisted="persisted"
          :image-models="modelCatalogList"
          :current-model="currentModel"
          :default-ratio="defaultRatio"
          :selected-refs="selectedRefs"
          :max-ref-images="maxRefImages"
          :can-use-current-image-as-ref="canUseCurrentImageAsRef"
          :estimated-amount="estimatedAmount"
          :has-image="Boolean(draft.imageUrl)"
          :generating-image="generatingImage"
          :can-generate-ai-image="canGenerateAiImage"
          @add-current-image-as-ref="addCurrentImageAsRef"
          @open-ref-picker="openPicker('ref')"
          @remove-reference="removeReference"
          @generate="triggerAiImage"
        />
      </div>

      <AssetEditorImagePane
        :project-name="projectName"
        :asset="asset"
        :draft="draft"
        :persisted="persisted"
        :loading-image="loadingImage"
        :generating-image="generatingImage"
        :image-error="imageError"
        :image-notice="imageNotice"
        @upload="handleUploadImage"
        @open-library="openPicker('image')"
        @remove-image="removeImage"
        @open-history="emit('openHistory', $event)"
      />

      <AssetSceneViewsPanel
        v-if="asset && kind === 'scene' && persisted"
        :project-id="projectId"
        :project-name="projectName"
        :asset="asset"
        :draft="draft"
        :image-models="modelCatalogList"
        :persisted="persisted"
        :loading-image="loadingImage"
        :generating-image="generatingImage"
        :generating-scene-views="isGeneratingSceneViews"
        @generate="handleGenerateSceneViews"
        @scene-views-updated="emit('sceneViewsUpdated', $event)"
      />
    </form>

    <template #footer>
      <UiButton variant="ghost" size="sm" @click="close">取消</UiButton>
      <UiButton variant="primary" size="sm" type="submit" :form="formId" :disabled="!canSubmit">
        <template #leading><Save :size="14" aria-hidden="true" /></template>保存
      </UiButton>
    </template>
  </UiDialog>

  <AssetLibraryDialog
    v-model:open="libraryOpen"
    :title="pickingTarget === 'ref' ? '选择参考图' : '素材库'"
    :mode="pickingTarget === 'ref' ? 'multiple' : 'single'"
    :allowed-kinds="['image']"
    :project-assets="projectAssets"
    :default-source="pickingTarget === 'ref' ? 'project' : 'personal'"
    :initial-selected-keys="pickingTarget === 'ref' ? selectedRefUrls : []"
    :max-by-kind="pickingTarget === 'ref' ? { image: maxRefImages } : undefined"
    :require-http-url="pickingTarget === 'ref'"
    @select="handleLibrarySelect"
    @confirm="handleLibraryConfirm"
  />
</template>

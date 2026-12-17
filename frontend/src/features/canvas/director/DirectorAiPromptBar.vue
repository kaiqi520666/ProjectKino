<script setup lang="ts">
import axios from 'axios'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ImagePlus, Loader2, Sparkles, X } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSegmented from '@/components/ui/UiSegmented.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import { extractErrorMessage } from '@/lib/format'
import { createIdempotencyKey } from '@/lib/http'
import { uploadFileToOss } from '@/lib/oss'
import { useAuthStore } from '@/stores/auth'
import { useModelCatalogStore } from '@/stores/modelCatalog'
import { useUiStore } from '@/stores/ui'
import { generateDirectorStageApi } from '../api'
import {
  sanitizeDirectorScene,
  type DirectorSceneState,
} from './types'

const MAX_REF_IMAGES = 3

const props = defineProps<{
  canvasId: string
  nodeId: string
  scene: DirectorSceneState
}>()

const emit = defineEmits<{
  applyScene: [payload: { scene: DirectorSceneState; summary: string }]
}>()

const auth = useAuthStore()
const ui = useUiStore()
const modelCatalog = useModelCatalogStore()

const mode = ref<'edit' | 'replace'>('edit')
const promptText = ref('')
const selectedModelId = ref('')
const refImages = ref<string[]>([])
const uploadingRef = ref(false)
const generating = ref(false)
const fileInputRef = ref<HTMLInputElement | null>(null)
let controller: AbortController | null = null

const modeOptions = [
  { value: 'edit', label: '微调当前' },
  { value: 'replace', label: '重新搭景' },
]

const modelOptions = computed(() =>
  modelCatalog.canvasTextModels.map((item) => ({
    value: item.id,
    label: item.displayName,
  })),
)

watch(
  () => modelCatalog.canvasTextModels,
  (models) => {
    if (!models.length) return
    if (selectedModelId.value && models.some((m) => m.id === selectedModelId.value)) return
    const preferred = models.find((m) => m.isDefault) ?? models[0]
    if (preferred) selectedModelId.value = preferred.id
  },
  { immediate: true },
)

onMounted(() => {
  void modelCatalog.ensureLoaded()
})

onBeforeUnmount(() => {
  controller?.abort()
  controller = null
})

function triggerRefUpload() {
  if (uploadingRef.value || generating.value || refImages.value.length >= MAX_REF_IMAGES) return
  fileInputRef.value?.click()
}

async function handleRefFileChange(event: Event) {
  const input = event.target as HTMLInputElement | null
  const files = Array.from(input?.files ?? [])
  if (input) input.value = ''
  if (!files.length) return

  const slots = MAX_REF_IMAGES - refImages.value.length
  const batch = files.slice(0, slots)
  uploadingRef.value = true
  try {
    for (const file of batch) {
      const uploaded = await uploadFileToOss(file, 'image')
      if (!refImages.value.includes(uploaded.url)) {
        refImages.value.push(uploaded.url)
      }
    }
  } catch (err) {
    ui.notify(extractErrorMessage(err, '参考图上传失败'), 'error')
  } finally {
    uploadingRef.value = false
  }
}

function removeRefImage(url: string) {
  refImages.value = refImages.value.filter((item) => item !== url)
}

function cancelGenerate() {
  controller?.abort()
  controller = null
}

async function handleSubmit() {
  const cleaned = promptText.value.trim()
  if (!cleaned || generating.value || uploadingRef.value) return

  controller?.abort()
  const nextController = new AbortController()
  controller = nextController
  generating.value = true

  try {
    const res = await generateDirectorStageApi(
      props.canvasId,
      props.nodeId,
      {
        prompt: cleaned,
        mode: mode.value,
        modelId: selectedModelId.value || null,
        currentScene: props.scene,
        referenceImageUrls: refImages.value,
      },
      {
        idempotencyKey: createIdempotencyKey(),
        signal: nextController.signal,
      },
    )
    const sanitized = sanitizeDirectorScene(res.scene)
    if (!sanitized) {
      ui.notify('AI 返回的场景数据格式无效，请重试', 'error')
      return
    }
    emit('applyScene', { scene: sanitized, summary: res.summary })
    promptText.value = ''
    void auth.refreshBalance()
  } catch (err) {
    if (axios.isCancel(err) || (err instanceof DOMException && err.name === 'AbortError')) {
      return
    }
    ui.notify(extractErrorMessage(err, 'AI 搭景失败'), 'error')
  } finally {
    if (controller === nextController) {
      controller = null
    }
    generating.value = false
  }
}

function handleInputKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    void handleSubmit()
  }
}
</script>

<template>
  <div class="director-ai-bar">
    <div v-if="refImages.length > 0" class="director-ai-refs">
      <div v-for="url in refImages" :key="url" class="director-ai-ref-chip">
        <img :src="url" alt="参考图" class="director-ai-ref-thumb" />
        <button
          type="button"
          class="director-ai-ref-remove"
          aria-label="移除参考图"
          :disabled="generating"
          @click="removeRefImage(url)"
        >
          <X :size="11" />
        </button>
      </div>
    </div>

    <div class="director-ai-row">
      <div class="director-ai-input-wrap">
        <UiInput
          v-model="promptText"
          size="sm"
          clearable
          placeholder="描述场景、角色站位或运镜，例如：双人审讯室过肩对峙，缓慢推镜"
          :disabled="generating"
          maxlength="4000"
          @keydown="handleInputKeydown"
        />
      </div>

      <UiButton
        v-if="generating"
        size="sm"
        variant="ghost"
        @click="cancelGenerate"
      >
        取消
      </UiButton>
      <UiButton
        size="sm"
        variant="primary"
        :disabled="generating || uploadingRef || !promptText.trim()"
        @click="handleSubmit"
      >
        <template #leading>
          <Loader2 v-if="generating" :size="13" class="director-spin" />
          <Sparkles v-else :size="13" />
        </template>
        {{ generating ? '搭景中…' : 'AI 搭景' }}
      </UiButton>
    </div>

    <div class="director-ai-toolbar">
      <div class="director-ai-toolbar-left">
        <UiSegmented
          v-model="mode"
          :options="modeOptions"
          size="sm"
          aria-label="AI 搭景模式"
        />

        <div v-if="modelOptions.length > 0" class="director-ai-model">
          <UiSelect
            v-model="selectedModelId"
            size="sm"
            :options="modelOptions"
            :disabled="generating"
          />
        </div>
      </div>

      <input
        ref="fileInputRef"
        type="file"
        accept="image/*"
        multiple
        hidden
        @change="handleRefFileChange"
      />
      <UiButton
        size="sm"
        variant="ghost"
        :disabled="uploadingRef || generating || refImages.length >= MAX_REF_IMAGES"
        @click="triggerRefUpload"
      >
        <template #leading>
          <Loader2 v-if="uploadingRef" :size="13" class="director-spin" />
          <ImagePlus v-else :size="13" />
        </template>
        {{ refImages.length > 0 ? `参考图 ${refImages.length}/${MAX_REF_IMAGES}` : '参考图' }}
      </UiButton>
    </div>
  </div>
</template>

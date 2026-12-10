<script setup lang="ts">
import { computed, ref, useTemplateRef } from 'vue'
import { Download, FolderOpen, History, ImageIcon, RefreshCw, Trash2, Upload } from 'lucide-vue-next'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import UiAlert from '@/components/ui/UiAlert.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { buildDownloadFilename, downloadMediaUrl } from '@/lib/media-download'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import type { StudioAsset, StudioAssetDraft } from '../studio-assets'

const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/avif', 'image/bmp']

const props = defineProps<{
  projectName?: string
  asset?: StudioAsset
  draft: StudioAssetDraft
  persisted: boolean
  loadingImage: boolean
  generatingImage: boolean
  imageError: string
  imageNotice: string
}>()

const emit = defineEmits<{
  upload: [file: File]
  openLibrary: []
  removeImage: []
  openHistory: [asset: StudioAsset]
}>()

const fileInput = useTemplateRef<HTMLInputElement>('fileInput')
const downloadingImage = ref(false)

const historyCount = computed(() => props.asset?.imageHistory?.length ?? 0)
const canOpenHistory = computed(
  () =>
    props.persisted
    && !!props.asset?.backendId
    && (historyCount.value >= 2 || (!props.draft.imageUrl && historyCount.value >= 1)),
)

const lastJobAlert = computed<{ tone: 'error' | 'warning'; title: string; message: string } | null>(() => {
  if (props.generatingImage || !props.asset) return null
  if (props.asset.lastJobStatus === 'review') {
    return {
      tone: 'warning',
      title: '最近一次重绘待后台核对（积分冻结中）',
      message: props.asset.lastJobError || '系统核对完成后将自动入库或退还冻结积分。',
    }
  }
  if (props.asset.lastJobStatus === 'failed') {
    return {
      tone: 'error',
      title: '最近一次重绘失败',
      message: props.asset.lastJobError || '请检查提示词或稍后重试。',
    }
  }
  return null
})

const downloadBaseName = computed(() => {
  const name = props.draft.name.trim() || props.asset?.name || '资产图片'
  return props.projectName?.trim() ? `${props.projectName.trim()}_${name}` : name
})

async function handleDownloadImage() {
  const imageUrl = props.draft.imageUrl
  if (!imageUrl || downloadingImage.value) return
  downloadingImage.value = true
  try {
    const fileName = buildDownloadFilename([props.projectName, props.draft.name.trim() || props.asset?.name || '资产图片'], {
      fallback: '资产图片',
    })
    await downloadMediaUrl(imageUrl, fileName)
  } finally {
    downloadingImage.value = false
  }
}

function handleFileChange(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) emit('upload', file)
}
</script>

<template>
  <div class="asset-edit-image">
    <span class="ui-label">图片</span>
    <input ref="fileInput" type="file" :accept="IMAGE_TYPES.join(',')" hidden @change="handleFileChange" />
    <div class="asset-edit-preview">
      <ImagePreview
        v-if="draft.imageUrl"
        :src="draft.imageUrl"
        :title="draft.name.trim() || '资产图片'"
        :download-name="downloadBaseName"
        :collectable="persisted"
        :library-source-id="asset?.backendId ?? null"
      >
        <template #trigger>
          <button type="button" class="asset-image-open" aria-label="预览资产图片">
            <img
              :src="ossImageUrl(draft.imageUrl, 'stage')"
              alt=""
              decoding="async"
              @error="fallbackImgToOriginal($event, draft.imageUrl)"
            />
          </button>
        </template>
      </ImagePreview>
      <div v-else class="asset-image-empty">
        <ImageIcon :size="25" :stroke-width="1.5" aria-hidden="true" />
        <span>暂无图片</span>
        <div class="asset-image-actions">
          <UiButton variant="outline" size="sm" :loading="loadingImage" @click="fileInput?.click()">
            <template #leading><Upload :size="14" aria-hidden="true" /></template>本地上传
          </UiButton>
          <UiButton variant="outline" size="sm" :disabled="loadingImage" @click="emit('openLibrary')">
            <template #leading><FolderOpen :size="14" aria-hidden="true" /></template>素材库
          </UiButton>
          <UiButton
            v-if="canOpenHistory && asset"
            variant="outline"
            size="sm"
            :disabled="loadingImage"
            @click="emit('openHistory', asset)"
          >
            <template #leading><History :size="14" aria-hidden="true" /></template>历史 · {{ historyCount }}
          </UiButton>
        </div>
      </div>
    </div>
    <div v-if="draft.imageUrl" class="asset-image-actions asset-image-actions--filled">
      <UiButton
        v-if="canOpenHistory && asset"
        variant="outline"
        size="sm"
        :disabled="loadingImage || generatingImage"
        @click="emit('openHistory', asset)"
      >
        <template #leading><History :size="14" aria-hidden="true" /></template>历史 · {{ historyCount }}
      </UiButton>
      <UiButton variant="outline" size="sm" :disabled="loadingImage" @click="emit('openLibrary')">
        <template #leading><FolderOpen :size="14" aria-hidden="true" /></template>素材库
      </UiButton>
      <UiButton variant="outline" size="sm" :disabled="loadingImage" @click="emit('removeImage')">
        <template #leading><Trash2 :size="14" aria-hidden="true" /></template>删除
      </UiButton>
      <UiButton variant="outline" size="sm" :loading="loadingImage" @click="fileInput?.click()">
        <template #leading><RefreshCw :size="14" aria-hidden="true" /></template>更换
      </UiButton>
      <UiButton variant="outline" size="sm" :loading="downloadingImage" @click="handleDownloadImage">
        <template v-if="!downloadingImage" #leading><Download :size="14" aria-hidden="true" /></template>下载
      </UiButton>
    </div>
    <UiAlert v-if="lastJobAlert" :tone="lastJobAlert.tone" :title="lastJobAlert.title">
      {{ lastJobAlert.message }}
    </UiAlert>
    <p v-if="imageError" class="ui-field-message is-error" role="alert">{{ imageError }}</p>
    <p v-else-if="imageNotice" class="asset-image-notice">{{ imageNotice }}</p>
  </div>
</template>

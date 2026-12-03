<script setup lang="ts">
import { computed, ref, useTemplateRef } from 'vue'
import { FolderOpen, RotateCcw, Upload } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import AssetLibraryDialog from '@/features/assets/AssetLibraryDialog.vue'
import type { AssetLibraryItem } from '@/features/assets/asset-library-types'
import type { StudioAsset } from '@/features/studio/studio-assets'
import { apiErrorMessage } from '@/lib/api-error'
import { uploadFileToOss } from '@/lib/oss'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import { useUiStore } from '@/stores/ui'
import { resolveProjectCoverUrl } from '../project-progress'

const props = withDefaults(defineProps<{
  autoCoverUrl?: string | null
  styleCoverUrl?: string | null
  visualStyle?: string | null
  projectAssets?: readonly StudioAsset[]
  disabled?: boolean
}>(), {
  autoCoverUrl: null,
  styleCoverUrl: null,
  visualStyle: null,
  projectAssets: () => [],
  disabled: false,
})

const coverUrl = defineModel<string | null>('coverUrl', { default: null })
const coverKey = defineModel<string | null>('coverKey', { default: null })
const uploading = defineModel<boolean>('uploading', { default: false })

const ui = useUiStore()
const libraryOpen = ref(false)
const fileInput = useTemplateRef<HTMLInputElement>('fileInput')

const resolvedCover = computed(() =>
  resolveProjectCoverUrl({
    coverUrl: coverUrl.value,
    autoCoverUrl: props.autoCoverUrl,
    styleCoverUrl: props.styleCoverUrl,
    visualStyle: props.visualStyle,
  }),
)

const statusText = computed(() => {
  if (resolvedCover.value.isCustom) return '自定义封面'
  if (resolvedCover.value.isAuto) return '自动封面'
  return '默认画风封面'
})

const hasProjectImageAssets = computed(() =>
  props.projectAssets.some((item) => Boolean(item.imageUrl?.trim())),
)

function handleSelectFromLibrary(item: AssetLibraryItem) {
  if (!item.mediaUrl) return
  coverUrl.value = item.mediaUrl
  coverKey.value = item.mediaKey ?? null
}

async function handleUploadFile(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!file.type.startsWith('image/')) {
    ui.notify('请选择图片文件', 'error')
    return
  }
  uploading.value = true
  try {
    const uploaded = await uploadFileToOss(file, 'image')
    coverUrl.value = uploaded.url
    coverKey.value = uploaded.key
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    uploading.value = false
  }
}

function restoreAutoCover() {
  coverUrl.value = null
  coverKey.value = null
}
</script>

<template>
  <div class="project-cover-field">
    <div class="project-cover-header">
      <span class="ui-label">项目封面</span>
      <span class="project-cover-status" :class="{ 'is-custom': resolvedCover.isCustom }">
        {{ statusText }}
      </span>
    </div>

    <div class="project-cover-body">
      <div class="project-cover-preview">
        <img
          v-if="resolvedCover.url"
          :src="ossImageUrl(resolvedCover.url, 'card')"
          alt=""
          decoding="async"
          @error="fallbackImgToOriginal($event, resolvedCover.url)"
        />
      </div>

      <input
        ref="fileInput"
        type="file"
        accept="image/png,image/jpeg,image/webp,image/gif"
        hidden
        @change="handleUploadFile"
      />

      <div class="project-cover-actions">
        <UiButton
          variant="outline"
          size="sm"
          :loading="uploading"
          :disabled="uploading || disabled"
          @click="fileInput?.click()"
        >
          <template v-if="!uploading" #leading><Upload :size="13" aria-hidden="true" /></template>
          上传封面
        </UiButton>
        <UiButton
          variant="outline"
          size="sm"
          :disabled="uploading || disabled"
          @click="libraryOpen = true"
        >
          <template #leading><FolderOpen :size="13" aria-hidden="true" /></template>
          从素材库选择
        </UiButton>
        <UiButton
          v-if="coverUrl"
          variant="ghost"
          size="sm"
          :disabled="uploading || disabled"
          @click="restoreAutoCover"
        >
          <template #leading><RotateCcw :size="13" aria-hidden="true" /></template>
          恢复自动封面
        </UiButton>
      </div>
    </div>

    <AssetLibraryDialog
      v-model:open="libraryOpen"
      title="选择封面图片"
      mode="single"
      :allowed-kinds="['image']"
      :project-assets="projectAssets"
      :default-source="hasProjectImageAssets ? 'project' : 'personal'"
      require-http-url
      @select="handleSelectFromLibrary"
    />
  </div>
</template>

<style scoped>
.project-cover-field {
  display: grid;
  gap: 8px;
}

.project-cover-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.project-cover-status {
  color: var(--color-muted);
  font-size: 12px;
}

.project-cover-status.is-custom {
  color: var(--color-gold-soft);
}

.project-cover-body {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 10px;
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--surface-ghost);
}

.project-cover-preview {
  width: 168px;
  flex-shrink: 0;
  overflow: hidden;
  aspect-ratio: 16 / 9;
  border: 1px solid var(--border-subtle);
  border-radius: 7px;
  background: var(--color-elevated);
}

.project-cover-preview img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.project-cover-actions {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

@media (max-width: 520px) {
  .project-cover-body {
    flex-direction: column;
    align-items: stretch;
  }

  .project-cover-preview {
    width: 100%;
  }
}
</style>

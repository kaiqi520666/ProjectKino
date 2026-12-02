<script setup lang="ts">
import { computed, ref, useTemplateRef, watch } from 'vue'
import { Image as ImageIcon, Upload } from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import UiTextarea from '@/components/ui/UiTextarea.vue'
import { extractErrorMessage } from '@/features/admin/format'
import {
  createAdminArtStyle,
  updateAdminArtStyle,
  uploadArtStyleImageToOss,
  type AdminArtStyleItem,
} from '@/features/art-styles/api'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import { useUiStore } from '@/stores/ui'

const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  target: AdminArtStyleItem | null
  defaultSortOrder: number
  defaultIsDefault: boolean
}>()

const emit = defineEmits<{
  saved: []
}>()

const ui = useUiStore()
const saving = ref(false)
const uploading = ref(false)
const uploadMetaText = ref('')
const fileInput = useTemplateRef<HTMLInputElement>('fileInput')

const form = ref({
  code: '',
  label: '',
  prompt: '',
  imageKey: '',
  imageUrl: '',
  sortOrder: '100',
  isEnabled: true,
  isDefault: false,
})

const isEditing = computed(() => props.target !== null)

watch(
  () => [open.value, props.target] as const,
  ([isOpen, row]) => {
    if (!isOpen) return
    uploadMetaText.value = ''
    if (row) {
      form.value = {
        code: row.code,
        label: row.label,
        prompt: row.prompt,
        imageKey: row.imageKey,
        imageUrl: row.imageUrl,
        sortOrder: String(row.sortOrder),
        isEnabled: row.isEnabled,
        isDefault: row.isDefault,
      }
    } else {
      form.value = {
        code: '',
        label: '',
        prompt: '',
        imageKey: '',
        imageUrl: '',
        sortOrder: String(props.defaultSortOrder),
        isEnabled: true,
        isDefault: props.defaultIsDefault,
      }
    }
  },
)

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(2)} MB`
}

function triggerFilePick() {
  fileInput.value?.click()
}

async function handleFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const raw = input.files?.[0]
  input.value = ''
  if (!raw) return
  if (!raw.type.startsWith('image/')) {
    ui.notify('请选择图片文件', 'error')
    return
  }
  if (raw.size > 20 * 1024 * 1024) {
    ui.notify('原图体积不能超过 20 MB', 'error')
    return
  }

  uploading.value = true
  try {
    const uploaded = await uploadArtStyleImageToOss(raw, form.value.code)
    form.value.imageKey = uploaded.key
    form.value.imageUrl = uploaded.url
    uploadMetaText.value = `WebP · ${formatBytes(uploaded.size)}`
    ui.notify('封面已压缩并上传至 OSS', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '上传封面失败'), 'error')
  } finally {
    uploading.value = false
  }
}

async function submitEditor() {
  const code = form.value.code.trim().toLowerCase()
  const label = form.value.label.trim()
  const prompt = form.value.prompt.trim()
  const sortOrder = Math.max(0, Math.round(Number(form.value.sortOrder) || 0))

  if (!isEditing.value && !/^[a-z0-9]+(?:-[a-z0-9]+)*$/u.test(code)) {
    ui.notify('标识仅支持小写字母、数字和连字符（如 ink-painting）', 'error')
    return
  }
  if (!label) {
    ui.notify('请输入画风名称', 'error')
    return
  }
  if (!prompt) {
    ui.notify('请输入画风提示词', 'error')
    return
  }
  if (!form.value.imageKey || !form.value.imageUrl) {
    ui.notify('请先上传画风封面图', 'error')
    return
  }

  saving.value = true
  try {
    if (!props.target) {
      await createAdminArtStyle({
        code,
        label,
        prompt,
        imageKey: form.value.imageKey,
        imageUrl: form.value.imageUrl,
        sortOrder,
        isEnabled: form.value.isDefault ? true : form.value.isEnabled,
        isDefault: form.value.isDefault,
      })
      ui.notify('画风已新增', 'success')
    } else {
      await updateAdminArtStyle(props.target.id, {
        label,
        prompt,
        imageKey: form.value.imageKey,
        imageUrl: form.value.imageUrl,
        sortOrder,
        isEnabled: form.value.isDefault ? true : form.value.isEnabled,
        isDefault: form.value.isDefault ? true : undefined,
      })
      ui.notify('画风已更新', 'success')
    }
    open.value = false
    emit('saved')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存画风失败'), 'error')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UiDialog v-model:open="open" :title="isEditing ? '编辑画风' : '新增画风'" size="wide">
    <form class="art-admin-form" @submit.prevent="submitEditor">
      <div class="art-admin-cover-row">
        <div class="art-admin-cover-box">
          <img
            v-if="form.imageUrl"
            :src="ossImageUrl(form.imageUrl, 'card')"
            :alt="form.label || '画风封面'"
            decoding="async"
            @error="fallbackImgToOriginal($event, form.imageUrl)"
          />
          <div v-else class="art-admin-cover-empty">
            <ImageIcon :size="20" aria-hidden="true" />
            <span>16:9 封面预览</span>
          </div>
        </div>
        <div class="art-admin-cover-ctrl">
          <input
            ref="fileInput"
            type="file"
            accept="image/*"
            class="sr-only"
            @change="handleFileChange"
          />
          <UiButton
            type="button"
            variant="outline"
            size="sm"
            :loading="uploading"
            @click="triggerFilePick"
          >
            <template v-if="!uploading" #leading><Upload :size="13" aria-hidden="true" /></template>
            {{ form.imageUrl ? '替换封面' : '上传封面' }}
          </UiButton>
          <UiBadge v-if="uploadMetaText" tone="gold">{{ uploadMetaText }}</UiBadge>
        </div>
      </div>

      <div class="art-admin-grid">
        <UiInput v-model="form.label" label="画风名称" placeholder="例如 国风水墨画" required />
        <UiInput v-model="form.code" label="唯一标识（code）" placeholder="例如 ink-painting" :disabled="isEditing" required />
        <UiInput v-model="form.sortOrder" type="number" label="排序权重（越小越靠前）" placeholder="100" />
      </div>

      <UiTextarea
        v-model="form.prompt"
        label="画风提示词"
        placeholder="描述纯视觉媒介、笔法、光影与色彩质感"
        :rows="4"
        required
      />

      <div class="art-admin-switches">
        <UiSwitch v-model="form.isEnabled" label="启用画风" :disabled="form.isDefault" />
        <UiSwitch v-model="form.isDefault" label="设为默认画风" />
      </div>

      <div class="art-admin-foot">
        <UiButton type="button" variant="outline" size="sm" :disabled="saving" @click="open = false">
          取消
        </UiButton>
        <UiButton type="submit" variant="primary" size="sm" :loading="saving" :disabled="uploading">
          {{ isEditing ? '保存修改' : '确认新增' }}
        </UiButton>
      </div>
    </form>
  </UiDialog>
</template>

<style scoped>
.art-admin-form { display: flex; flex-direction: column; gap: 16px; }
.art-admin-cover-row { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
.art-admin-cover-box { width: 220px; aspect-ratio: 16 / 9; overflow: hidden; border: 1px solid var(--border-control); border-radius: var(--radius-control-sm); background: var(--color-canvas); flex-shrink: 0; }
.art-admin-cover-box img { display: block; width: 100%; height: 100%; object-fit: cover; }
.art-admin-cover-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; width: 100%; height: 100%; color: var(--color-muted); font-size: 12px; }
.art-admin-cover-ctrl { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.art-admin-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.art-admin-switches { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; padding: 10px 14px; border: 1px solid var(--border-subtle); border-radius: var(--radius-control-sm); background: var(--color-canvas); }
.art-admin-foot { display: flex; justify-content: flex-end; gap: 8px; }
@media (max-width: 720px) {
  .art-admin-grid, .art-admin-switches { grid-template-columns: minmax(0, 1fr); }
}
</style>

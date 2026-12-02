<script setup lang="ts">
import { computed, ref, useTemplateRef, watch } from 'vue'
import { Image as ImageIcon, Upload } from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import {
  createAdminBanner,
  updateAdminBanner,
  uploadBannerImageToOss,
  type AdminPromoBannerItem,
} from '@/features/banners/api'
import { extractErrorMessage } from '@/features/admin/format'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import { useUiStore } from '@/stores/ui'

const open = defineModel<boolean>('open', { required: true })

const props = defineProps<{
  editing: AdminPromoBannerItem | null
  defaultSortOrder: number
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
  title: '',
  imageKey: '',
  imageUrl: '',
  linkUrl: '',
  sortOrder: '100',
  isEnabled: true,
})

const isEditing = computed(() => props.editing !== null)

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(2)} MB`
}

function resetForm() {
  uploadMetaText.value = ''
  const row = props.editing
  if (row) {
    form.value = {
      title: row.title,
      imageKey: row.imageKey,
      imageUrl: row.imageUrl,
      linkUrl: row.linkUrl,
      sortOrder: String(row.sortOrder),
      isEnabled: row.isEnabled,
    }
    return
  }
  form.value = {
    title: '',
    imageKey: '',
    imageUrl: '',
    linkUrl: '',
    sortOrder: String(props.defaultSortOrder),
    isEnabled: true,
  }
}

watch(
  () => open.value,
  (isOpen) => {
    if (isOpen) resetForm()
  },
)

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
    const uploaded = await uploadBannerImageToOss(raw)
    form.value.imageKey = uploaded.key
    form.value.imageUrl = uploaded.url
    uploadMetaText.value = `WebP · ${formatBytes(uploaded.size)}`
    ui.notify('轮播图已压缩并上传至 OSS', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '上传轮播图失败'), 'error')
  } finally {
    uploading.value = false
  }
}

async function submitEditor() {
  const title = form.value.title.trim()
  const linkUrl = form.value.linkUrl.trim()
  const sortOrder = Math.max(0, Math.round(Number(form.value.sortOrder) || 0))

  if (!title) {
    ui.notify('请输入轮播图名称', 'error')
    return
  }
  if (!form.value.imageKey || !form.value.imageUrl) {
    ui.notify('请先上传轮播图图片', 'error')
    return
  }
  if (linkUrl && !linkUrl.startsWith('/') && !/^https?:\/\//i.test(linkUrl)) {
    ui.notify('跳转链接须为站内路径（以 / 开头）或 http/https 链接', 'error')
    return
  }

  saving.value = true
  try {
    if (!props.editing) {
      await createAdminBanner({
        title,
        imageKey: form.value.imageKey,
        imageUrl: form.value.imageUrl,
        linkUrl,
        sortOrder,
        isEnabled: form.value.isEnabled,
      })
      ui.notify('轮播图已新增', 'success')
    } else {
      await updateAdminBanner(props.editing.id, {
        title,
        imageKey: form.value.imageKey,
        imageUrl: form.value.imageUrl,
        linkUrl,
        sortOrder,
        isEnabled: form.value.isEnabled,
      })
      ui.notify('轮播图已更新', 'success')
    }
    open.value = false
    emit('saved')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存轮播图失败'), 'error')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UiDialog v-model:open="open" :title="isEditing ? '编辑轮播图' : '新增轮播图'" size="wide">
    <form class="banner-admin-form" @submit.prevent="submitEditor">
      <div class="banner-admin-cover-box">
        <img
          v-if="form.imageUrl"
          :src="ossImageUrl(form.imageUrl, 'stage')"
          :alt="form.title || '轮播图预览'"
          decoding="async"
          @error="fallbackImgToOriginal($event, form.imageUrl)"
        />
        <div v-else class="banner-admin-cover-empty">
          <ImageIcon :size="22" aria-hidden="true" />
          <span>建议宽屏横幅（21:9，文字居中留白）</span>
        </div>
      </div>

      <div class="banner-admin-upload-row">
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
          {{ form.imageUrl ? '替换图片' : '上传图片' }}
        </UiButton>
        <UiBadge v-if="uploadMetaText" tone="gold">{{ uploadMetaText }}</UiBadge>
      </div>

      <div class="banner-admin-grid">
        <UiInput
          v-model="form.title"
          label="名称（仅后台识别与无障碍标识，不叠加展示）"
          placeholder="例如 短剧工坊首图"
          required
        />
        <UiInput
          v-model="form.sortOrder"
          type="number"
          label="排序权重（越小越靠前）"
          placeholder="100"
        />
      </div>

      <UiInput
        v-model="form.linkUrl"
        label="点击跳转链接（可选）"
        placeholder="站内路径如 /canvas、/assets 或外链 https://..."
      />

      <div class="banner-admin-switch-box">
        <UiSwitch v-model="form.isEnabled" label="启用展示" />
      </div>

      <div class="banner-admin-foot">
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
.banner-admin-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.banner-admin-cover-box {
  width: 100%;
  aspect-ratio: 21 / 7;
  overflow: hidden;
  border: 1px solid var(--border-control);
  border-radius: var(--radius-control-sm);
  background: var(--color-canvas);
}

.banner-admin-cover-box img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.banner-admin-cover-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  height: 100%;
  color: var(--color-muted);
  font-size: 12px;
}

.banner-admin-upload-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.banner-admin-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 180px;
  gap: 12px;
}

.banner-admin-switch-box {
  padding: 10px 14px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-control-sm);
  background: var(--color-canvas);
}

.banner-admin-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

@media (max-width: 640px) {
  .banner-admin-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

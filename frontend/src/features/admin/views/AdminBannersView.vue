<script setup lang="ts">
import { computed, onMounted, ref, useTemplateRef } from 'vue'
import {
  ExternalLink,
  GalleryHorizontal,
  Image as ImageIcon,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Upload,
} from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSegmented, { type UiSegmentedOption } from '@/components/ui/UiSegmented.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import WorkspacePageHeader from '@/components/workspace/WorkspacePageHeader.vue'
import {
  createAdminBanner,
  deleteAdminBanner,
  listAdminBanners,
  updateAdminBanner,
  uploadBannerImageToOss,
  type AdminPromoBannerItem,
} from '@/features/banners/api'
import { useBannersStore } from '@/features/banners/banners-store'
import { extractErrorMessage, formatDateTime } from '@/features/admin/format'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import { useUiStore } from '@/stores/ui'

type StatusFilter = 'all' | 'enabled' | 'disabled'

const ui = useUiStore()
const bannersStore = useBannersStore()

const loading = ref(false)
const items = ref<AdminPromoBannerItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const keyword = ref('')
const statusFilter = ref<StatusFilter>('all')

const editorOpen = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const uploading = ref(false)
const togglingId = ref<number | null>(null)
const deletingId = ref<number | null>(null)
const uploadMetaText = ref('')
const fileInput = useTemplateRef<HTMLInputElement>('fileInput')

const previewOpen = ref(false)
const previewItem = ref<AdminPromoBannerItem | null>(null)

const form = ref({
  title: '',
  imageKey: '',
  imageUrl: '',
  linkUrl: '',
  sortOrder: '100',
  isEnabled: true,
})

const isEditing = computed(() => editingId.value !== null)

const statusOptions: readonly UiSegmentedOption[] = [
  { value: 'all', label: '全部' },
  { value: 'enabled', label: '启用中' },
  { value: 'disabled', label: '已停用' },
]

const statusFilterModel = computed({
  get: () => statusFilter.value,
  set: (val: string) => {
    const next = val as StatusFilter
    if (statusFilter.value === next) return
    statusFilter.value = next
    void loadBanners(true)
  },
})

const columns: DataTableColumn[] = [
  { key: 'preview', label: '预览', width: '132px' },
  { key: 'title', label: '名称', width: '200px' },
  { key: 'linkUrl', label: '跳转链接' },
  { key: 'sortOrder', label: '排序', align: 'right', width: '76px' },
  { key: 'status', label: '状态', width: '88px' },
  { key: 'updatedAt', label: '更新时间', width: '154px' },
  { key: 'actions', label: '操作', align: 'right', width: '190px' },
]

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(2)} MB`
}

async function loadBanners(resetPage = false) {
  if (resetPage) page.value = 1
  loading.value = true
  try {
    const res = await listAdminBanners({
      keyword: keyword.value.trim() || undefined,
      status: statusFilter.value,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    })
    items.value = res.items
    total.value = res.total
  } catch (err) {
    ui.notify(extractErrorMessage(err, '加载轮播图列表失败'), 'error')
  } finally {
    loading.value = false
  }
}

function openCreateDialog() {
  editingId.value = null
  uploadMetaText.value = ''
  const maxSort = items.value.reduce((acc, item) => Math.max(acc, item.sortOrder), 0)
  form.value = {
    title: '',
    imageKey: '',
    imageUrl: '',
    linkUrl: '',
    sortOrder: String(maxSort > 0 ? maxSort + 10 : 10),
    isEnabled: true,
  }
  editorOpen.value = true
}

function openEditDialog(row: AdminPromoBannerItem) {
  editingId.value = row.id
  uploadMetaText.value = ''
  form.value = {
    title: row.title,
    imageKey: row.imageKey,
    imageUrl: row.imageUrl,
    linkUrl: row.linkUrl,
    sortOrder: String(row.sortOrder),
    isEnabled: row.isEnabled,
  }
  editorOpen.value = true
}

function openPreview(row: AdminPromoBannerItem) {
  previewItem.value = row
  previewOpen.value = true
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
    if (editingId.value === null) {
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
      await updateAdminBanner(editingId.value, {
        title,
        imageKey: form.value.imageKey,
        imageUrl: form.value.imageUrl,
        linkUrl,
        sortOrder,
        isEnabled: form.value.isEnabled,
      })
      ui.notify('轮播图已更新', 'success')
    }
    editorOpen.value = false
    await Promise.all([loadBanners(false), bannersStore.refresh()])
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存轮播图失败'), 'error')
  } finally {
    saving.value = false
  }
}

async function toggleEnabled(row: AdminPromoBannerItem) {
  if (togglingId.value !== null) return
  togglingId.value = row.id
  try {
    await updateAdminBanner(row.id, { isEnabled: !row.isEnabled })
    ui.notify(row.isEnabled ? `已停用「${row.title}」` : `已启用「${row.title}」`, 'success')
    await Promise.all([loadBanners(false), bannersStore.refresh()])
  } catch (err) {
    ui.notify(extractErrorMessage(err, '切换状态失败'), 'error')
  } finally {
    togglingId.value = null
  }
}

async function handleDelete(row: AdminPromoBannerItem) {
  if (deletingId.value !== null) return
  if (!window.confirm(`确认删除轮播图「${row.title}」？此操作不可撤销，并会同步删除 OSS 图片。`)) {
    return
  }
  deletingId.value = row.id
  try {
    await deleteAdminBanner(row.id)
    ui.notify('轮播图已删除', 'success')
    await Promise.all([loadBanners(false), bannersStore.refresh()])
  } catch (err) {
    ui.notify(extractErrorMessage(err, '删除轮播图失败'), 'error')
  } finally {
    deletingId.value = null
  }
}

onMounted(() => {
  void loadBanners(true)
})
</script>

<template>
  <section class="admin-section">
    <WorkspacePageHeader title="轮播图">
      <template #icon><GalleryHorizontal :size="19" :stroke-width="1.7" /></template>
      <template #actions>
        <UiButton variant="outline" size="sm" :disabled="loading" @click="loadBanners(false)">
          <template #leading><RefreshCw :size="13" :class="{ 'ui-spin': loading }" aria-hidden="true" /></template>
          刷新
        </UiButton>
        <UiButton variant="primary" size="sm" @click="openCreateDialog">
          <template #leading><Plus :size="14" aria-hidden="true" /></template>
          新增轮播图
        </UiButton>
      </template>
    </WorkspacePageHeader>

    <div class="banner-admin-toolbar">
      <UiSegmented v-model="statusFilterModel" :options="statusOptions" variant="pills" aria-label="按状态筛选" />
      <div class="banner-admin-search">
        <UiInput
          v-model="keyword"
          size="sm"
          clearable
          placeholder="搜索名称或跳转链接"
          @keyup.enter="loadBanners(true)"
          @clear="loadBanners(true)"
        >
          <template #leading><Search :size="13" aria-hidden="true" /></template>
        </UiInput>
      </div>
    </div>

    <UiDataTable
      v-model:page="page"
      v-model:page-size="pageSize"
      :columns="columns"
      :rows="items"
      row-key="id"
      :loading="loading"
      empty-text="暂无轮播图配置"
      paginated
      :total="total"
      :page-size-options="[20, 50, 100]"
      @change="loadBanners(false)"
    >
      <template #cell-preview="{ row }">
        <button
          type="button"
          class="banner-admin-thumb"
          :title="`预览 ${row.title}`"
          @click="openPreview(row)"
        >
          <img
            :src="ossImageUrl(row.imageUrl, 'thumb')"
            :alt="row.title"
            loading="lazy"
            decoding="async"
            @error="fallbackImgToOriginal($event, row.imageUrl)"
          />
        </button>
      </template>

      <template #cell-title="{ row }">
        <strong>{{ row.title }}</strong>
      </template>

      <template #cell-linkUrl="{ row }">
        <a
          v-if="row.linkUrl && /^https?:\/\//i.test(row.linkUrl)"
          :href="row.linkUrl"
          target="_blank"
          rel="noopener noreferrer"
          class="banner-admin-link admin-mono"
        >
          <span>{{ row.linkUrl }}</span>
          <ExternalLink :size="11" aria-hidden="true" />
        </a>
        <code v-else-if="row.linkUrl" class="admin-mono admin-muted">{{ row.linkUrl }}</code>
        <span v-else class="admin-muted">-</span>
      </template>

      <template #cell-sortOrder="{ row }">
        <span class="admin-mono">{{ row.sortOrder }}</span>
      </template>

      <template #cell-status="{ row }">
        <UiBadge :tone="row.isEnabled ? 'success' : 'neutral'">
          {{ row.isEnabled ? '启用中' : '已停用' }}
        </UiBadge>
      </template>

      <template #cell-updatedAt="{ row }">
        <span class="admin-mono admin-muted">{{ formatDateTime(row.updatedAt) }}</span>
      </template>

      <template #cell-actions="{ row }">
        <div class="banner-admin-actions">
          <UiButton variant="ghost" size="xs" @click="openEditDialog(row)">
            <template #leading><Pencil :size="12" aria-hidden="true" /></template>
            编辑
          </UiButton>
          <UiButton
            variant="outline"
            size="xs"
            :disabled="togglingId === row.id"
            @click="toggleEnabled(row)"
          >
            {{ row.isEnabled ? '停用' : '启用' }}
          </UiButton>
          <UiButton
            variant="danger"
            size="xs"
            :disabled="deletingId === row.id"
            @click="handleDelete(row)"
          >
            <template #leading><Trash2 :size="12" aria-hidden="true" /></template>
            删除
          </UiButton>
        </div>
      </template>
    </UiDataTable>

    <!-- 新增 / 编辑弹窗 -->
    <UiDialog v-model:open="editorOpen" :title="isEditing ? '编辑轮播图' : '新增轮播图'" size="wide">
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
          <UiButton type="button" variant="outline" size="sm" :disabled="saving" @click="editorOpen = false">
            取消
          </UiButton>
          <UiButton type="submit" variant="primary" size="sm" :loading="saving" :disabled="uploading">
            {{ isEditing ? '保存修改' : '确认新增' }}
          </UiButton>
        </div>
      </form>
    </UiDialog>

    <!-- 大图预览弹窗 -->
    <UiDialog v-model:open="previewOpen" :title="previewItem?.title || '轮播图预览'" size="landscape">
      <div v-if="previewItem" class="banner-admin-preview">
        <img :src="previewItem.imageUrl" :alt="previewItem.title" />
      </div>
    </UiDialog>
  </section>
</template>

<style scoped>
.banner-admin-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 12px;
}

.banner-admin-search {
  width: 224px;
}

.banner-admin-thumb {
  display: block;
  width: 104px;
  height: 36px;
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--border-control);
  border-radius: var(--radius-control-xs);
  background: var(--color-canvas);
  cursor: pointer;
}

.banner-admin-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.banner-admin-thumb:hover {
  border-color: var(--color-gold);
}

.banner-admin-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--color-gold-soft);
  text-decoration: none;
}

.banner-admin-link:hover {
  text-decoration: underline;
}

.banner-admin-actions {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}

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

.banner-admin-preview img {
  display: block;
  width: 100%;
  border-radius: var(--radius-control-sm);
  border: 1px solid var(--border-subtle);
}

.admin-muted {
  color: var(--color-muted);
}

@media (max-width: 640px) {
  .banner-admin-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

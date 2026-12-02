<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  ExternalLink,
  GalleryHorizontal,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
} from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSegmented, { type UiSegmentedOption } from '@/components/ui/UiSegmented.vue'
import WorkspacePageHeader from '@/components/workspace/WorkspacePageHeader.vue'
import AdminBannerFormDialog from '@/features/admin/components/AdminBannerFormDialog.vue'
import {
  deleteAdminBanner,
  listAdminBanners,
  updateAdminBanner,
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
const editingItem = ref<AdminPromoBannerItem | null>(null)
const defaultSortOrder = ref(10)
const togglingId = ref<number | null>(null)
const deletingId = ref<number | null>(null)

const previewOpen = ref(false)
const previewItem = ref<AdminPromoBannerItem | null>(null)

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
  editingItem.value = null
  const maxSort = items.value.reduce((acc, item) => Math.max(acc, item.sortOrder), 0)
  defaultSortOrder.value = maxSort > 0 ? maxSort + 10 : 10
  editorOpen.value = true
}

function openEditDialog(row: AdminPromoBannerItem) {
  editingItem.value = row
  editorOpen.value = true
}

function openPreview(row: AdminPromoBannerItem) {
  previewItem.value = row
  previewOpen.value = true
}

async function handleBannerSaved() {
  await Promise.all([loadBanners(false), bannersStore.refresh()])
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

const deleteTarget = ref<AdminPromoBannerItem | null>(null)
const deleteDialogOpen = computed({
  get: () => deleteTarget.value !== null,
  set: (open: boolean) => {
    if (!open && deletingId.value === null) deleteTarget.value = null
  },
})

function handleDelete(row: AdminPromoBannerItem) {
  if (deletingId.value !== null) return
  deleteTarget.value = row
}

async function confirmDelete() {
  const row = deleteTarget.value
  if (!row || deletingId.value !== null) return
  deletingId.value = row.id
  try {
    await deleteAdminBanner(row.id)
    deleteTarget.value = null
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

    <AdminBannerFormDialog
      v-model:open="editorOpen"
      :editing="editingItem"
      :default-sort-order="defaultSortOrder"
      @saved="handleBannerSaved"
    />

    <UiDialog v-model:open="previewOpen" :title="previewItem?.title || '轮播图预览'" size="landscape">
      <div v-if="previewItem" class="banner-admin-preview">
        <img :src="previewItem.imageUrl" :alt="previewItem.title" />
      </div>
    </UiDialog>

    <UiDialog
      v-model:open="deleteDialogOpen"
      title="删除轮播图"
      :description="deleteTarget ? `确认删除轮播图「${deleteTarget.title}」？此操作不可撤销，并会同步删除 OSS 图片。` : ''"
    >
      <div class="banner-admin-foot">
        <UiButton type="button" variant="outline" size="sm" :disabled="deletingId !== null" @click="deleteDialogOpen = false">
          取消
        </UiButton>
        <UiButton type="button" variant="danger" size="sm" :loading="deletingId !== null" @click="confirmDelete">
          确认删除
        </UiButton>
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
</style>

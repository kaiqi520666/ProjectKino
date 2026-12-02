<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Palette, Pencil, Plus, RefreshCw, Search, Star, Trash2 } from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSegmented, { type UiSegmentedOption } from '@/components/ui/UiSegmented.vue'
import WorkspacePageHeader from '@/components/workspace/WorkspacePageHeader.vue'
import AdminArtStyleFormDialog from '@/features/admin/components/AdminArtStyleFormDialog.vue'
import { extractErrorMessage } from '@/features/admin/format'
import {
  deleteAdminArtStyle,
  listAdminArtStyles,
  updateAdminArtStyle,
  type AdminArtStyleItem,
} from '@/features/art-styles/api'
import { useArtStylesStore } from '@/features/art-styles/art-styles-store'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import { useUiStore } from '@/stores/ui'

type StatusFilter = 'all' | 'enabled' | 'disabled'

const ui = useUiStore()
const artStylesStore = useArtStylesStore()

const loading = ref(false)
const items = ref<AdminArtStyleItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const keyword = ref('')
const statusFilter = ref<StatusFilter>('all')

const editorOpen = ref(false)
const editingItem = ref<AdminArtStyleItem | null>(null)
const togglingId = ref<number | null>(null)
const deletingId = ref<number | null>(null)

const previewOpen = ref(false)
const previewItem = ref<AdminArtStyleItem | null>(null)

const defaultSortOrder = computed(() => {
  const maxSort = items.value.reduce((acc, item) => Math.max(acc, item.sortOrder), 0)
  return maxSort > 0 ? maxSort + 10 : 10
})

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
    void loadStyles(true)
  },
})

const columns: DataTableColumn[] = [
  { key: 'preview', label: '封面', width: '76px' },
  { key: 'label', label: '画风名称', width: '148px' },
  { key: 'code', label: '标识', width: '132px' },
  { key: 'prompt', label: '提示词' },
  { key: 'sortOrder', label: '排序', align: 'right', width: '58px' },
  { key: 'projectCount', label: '项目', align: 'right', width: '58px' },
  { key: 'status', label: '状态', width: '76px' },
  { key: 'actions', label: '操作', align: 'right', width: '234px', stickyRight: true },
]

async function loadStyles(resetPage = false) {
  if (resetPage) page.value = 1
  loading.value = true
  try {
    const res = await listAdminArtStyles({
      keyword: keyword.value.trim() || undefined,
      status: statusFilter.value,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    })
    items.value = res.items
    total.value = res.total
  } catch (err) {
    ui.notify(extractErrorMessage(err, '加载画风列表失败'), 'error')
  } finally {
    loading.value = false
  }
}

function openCreateDialog() {
  editingItem.value = null
  editorOpen.value = true
}

function openEditDialog(row: AdminArtStyleItem) {
  editingItem.value = row
  editorOpen.value = true
}

function openPreview(row: AdminArtStyleItem) {
  previewItem.value = row
  previewOpen.value = true
}

async function handleEditorSaved() {
  await Promise.all([loadStyles(false), artStylesStore.refresh()])
}

async function setAsDefault(row: AdminArtStyleItem) {
  if (row.isDefault || togglingId.value !== null) return
  togglingId.value = row.id
  try {
    await updateAdminArtStyle(row.id, { isDefault: true, isEnabled: true })
    ui.notify(`已将「${row.label}」设为默认画风`, 'success')
    await Promise.all([loadStyles(false), artStylesStore.refresh()])
  } catch (err) {
    ui.notify(extractErrorMessage(err, '设置默认画风失败'), 'error')
  } finally {
    togglingId.value = null
  }
}

async function toggleEnabled(row: AdminArtStyleItem) {
  if (togglingId.value !== null) return
  togglingId.value = row.id
  try {
    await updateAdminArtStyle(row.id, { isEnabled: !row.isEnabled })
    ui.notify(row.isEnabled ? `已停用「${row.label}」` : `已启用「${row.label}」`, 'success')
    await Promise.all([loadStyles(false), artStylesStore.refresh()])
  } catch (err) {
    ui.notify(extractErrorMessage(err, '切换状态失败'), 'error')
  } finally {
    togglingId.value = null
  }
}

const deleteTarget = ref<AdminArtStyleItem | null>(null)
const deleteDialogOpen = computed({
  get: () => deleteTarget.value !== null,
  set: (open: boolean) => {
    if (!open && deletingId.value === null) deleteTarget.value = null
  },
})

function handleDelete(row: AdminArtStyleItem) {
  if (deletingId.value !== null) return
  deleteTarget.value = row
}

async function confirmDelete() {
  const row = deleteTarget.value
  if (!row || deletingId.value !== null) return
  deletingId.value = row.id
  try {
    await deleteAdminArtStyle(row.id)
    deleteTarget.value = null
    ui.notify('画风已删除', 'success')
    await Promise.all([loadStyles(false), artStylesStore.refresh()])
  } catch (err) {
    ui.notify(extractErrorMessage(err, '删除画风失败'), 'error')
  } finally {
    deletingId.value = null
  }
}

onMounted(() => {
  void loadStyles(true)
})
</script>

<template>
  <section class="admin-section">
    <WorkspacePageHeader title="画风管理">
      <template #icon><Palette :size="19" :stroke-width="1.7" /></template>
      <template #actions>
        <UiButton variant="outline" size="sm" :disabled="loading" @click="loadStyles(false)">
          <template #leading><RefreshCw :size="13" :class="{ 'ui-spin': loading }" aria-hidden="true" /></template>
          刷新
        </UiButton>
        <UiButton variant="primary" size="sm" @click="openCreateDialog">
          <template #leading><Plus :size="14" aria-hidden="true" /></template>
          新增画风
        </UiButton>
      </template>
    </WorkspacePageHeader>

    <div class="art-admin-toolbar">
      <UiSegmented v-model="statusFilterModel" :options="statusOptions" variant="pills" aria-label="按状态筛选" />
      <div class="art-admin-search">
        <UiInput
          v-model="keyword"
          size="sm"
          clearable
          placeholder="搜索名称、标识或提示词"
          @keyup.enter="loadStyles(true)"
          @clear="loadStyles(true)"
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
      empty-text="暂无画风配置"
      compact
      paginated
      :total="total"
      :page-size-options="[20, 50, 100]"
      @change="loadStyles(false)"
    >
      <template #cell-preview="{ row }">
        <button
          type="button"
          class="art-admin-thumb"
          :title="`预览 ${row.label}`"
          @click="openPreview(row)"
        >
          <img
            :src="ossImageUrl(row.imageUrl, 'thumb')"
            :alt="row.label"
            loading="lazy"
            decoding="async"
            @error="fallbackImgToOriginal($event, row.imageUrl)"
          />
        </button>
      </template>

      <template #cell-label="{ row }">
        <div class="admin-inline-meta">
          <strong>{{ row.label }}</strong>
          <UiBadge v-if="row.isDefault" tone="gold">默认</UiBadge>
        </div>
      </template>

      <template #cell-code="{ row }">
        <code class="admin-mono admin-muted art-admin-code" :title="row.code">{{ row.code }}</code>
      </template>

      <template #cell-prompt="{ row }">
        <span class="art-admin-prompt" :title="row.prompt">{{ row.prompt }}</span>
      </template>

      <template #cell-sortOrder="{ row }">
        <span class="admin-mono">{{ row.sortOrder }}</span>
      </template>

      <template #cell-projectCount="{ row }">
        <span class="admin-mono admin-muted">{{ row.projectCount }}</span>
      </template>

      <template #cell-status="{ row }">
        <UiBadge :tone="row.isEnabled ? 'success' : 'neutral'">
          {{ row.isEnabled ? '启用中' : '已停用' }}
        </UiBadge>
      </template>

      <template #cell-actions="{ row }">
        <div class="art-admin-actions">
          <UiButton variant="ghost" size="xs" @click="openEditDialog(row)">
            <template #leading><Pencil :size="12" aria-hidden="true" /></template>
            编辑
          </UiButton>
          <UiButton
            v-if="!row.isDefault"
            variant="ghost"
            size="xs"
            :disabled="togglingId === row.id"
            @click="setAsDefault(row)"
          >
            <template #leading><Star :size="12" aria-hidden="true" /></template>
            设默认
          </UiButton>
          <UiButton
            v-if="!row.isDefault"
            variant="outline"
            size="xs"
            :disabled="togglingId === row.id"
            @click="toggleEnabled(row)"
          >
            {{ row.isEnabled ? '停用' : '启用' }}
          </UiButton>
          <UiButton
            v-if="!row.isDefault"
            variant="danger"
            size="xs"
            :disabled="deletingId === row.id || row.projectCount > 0"
            :title="row.projectCount > 0 ? '已有项目引用，不可删除' : '删除画风'"
            @click="handleDelete(row)"
          >
            <template #leading><Trash2 :size="12" aria-hidden="true" /></template>
            删除
          </UiButton>
        </div>
      </template>
    </UiDataTable>

    <AdminArtStyleFormDialog
      v-model:open="editorOpen"
      :target="editingItem"
      :default-sort-order="defaultSortOrder"
      :default-is-default="items.length === 0"
      @saved="handleEditorSaved"
    />

    <UiDialog v-model:open="previewOpen" :title="previewItem ? `${previewItem.label} (${previewItem.code})` : '画风预览'" size="wide">
      <div v-if="previewItem" class="art-admin-preview">
        <img :src="previewItem.imageUrl" :alt="previewItem.label" />
        <p class="art-admin-preview-prompt">{{ previewItem.prompt }}</p>
      </div>
    </UiDialog>

    <UiDialog
      v-model:open="deleteDialogOpen"
      title="删除画风"
      :description="deleteTarget ? `确认删除画风「${deleteTarget.label}」？此操作不可撤销，并会同步删除 OSS 封面文件。` : ''"
    >
      <div class="art-admin-foot">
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
.art-admin-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px 12px; }
.art-admin-search { width: 224px; }
.art-admin-thumb { display: block; width: 56px; aspect-ratio: 16 / 9; padding: 0; overflow: hidden; border: 1px solid var(--border-control); border-radius: var(--radius-control-xs); background: var(--color-canvas); cursor: pointer; }
.art-admin-thumb img { display: block; width: 100%; height: 100%; object-fit: cover; }
.art-admin-thumb:hover { border-color: var(--color-gold); }
.art-admin-code { display: block; max-width: 112px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.art-admin-prompt { display: block; max-width: 190px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--color-muted); }
.art-admin-actions { display: inline-flex; align-items: center; justify-content: flex-end; gap: 4px; flex-wrap: nowrap; white-space: nowrap; }
@media (min-width: 1500px) { .art-admin-prompt { max-width: 340px; } }
.art-admin-foot { display: flex; justify-content: flex-end; gap: 8px; }
.art-admin-preview { display: flex; flex-direction: column; gap: 12px; }
.art-admin-preview img { width: 100%; aspect-ratio: 16 / 9; object-fit: cover; border-radius: var(--radius-control-sm); border: 1px solid var(--border-subtle); }
.art-admin-preview-prompt { margin: 0; color: var(--color-muted); font-size: 13px; line-height: 1.7; }
.admin-muted { color: var(--color-muted); }
</style>

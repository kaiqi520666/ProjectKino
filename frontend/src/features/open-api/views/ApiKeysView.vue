<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  Check,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  KeyRound,
  Pencil,
  Plus,
  Trash2,
} from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiIconButton from '@/components/ui/UiIconButton.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiTabs from '@/components/ui/UiTabs.vue'
import WorkspacePageHeader from '@/components/workspace/WorkspacePageHeader.vue'
import { extractErrorMessage, formatDateTime } from '@/lib/format'
import { useUiStore } from '@/stores/ui'
import {
  createApiKey,
  deleteApiKey,
  listApiKeys,
  updateApiKey,
  type ApiKeyItem,
} from '../api'
import ApiKeyTasksPanel from '../components/ApiKeyTasksPanel.vue'

const ui = useUiStore()

const activeTab = ref<'keys' | 'tasks'>('keys')
const keysLoading = ref(false)
const keys = ref<ApiKeyItem[]>([])
const maxKeys = ref(10)
const taskTotal = ref<number | undefined>(undefined)
const revealedIds = ref<Set<string>>(new Set())
const copiedId = ref('')
let copyTimer: ReturnType<typeof setTimeout> | null = null

const createOpen = ref(false)
const createName = ref('')
const createSubmitting = ref(false)
const createdKey = ref<ApiKeyItem | null>(null)

const renameOpen = ref(false)
const renameTarget = ref<ApiKeyItem | null>(null)
const renameName = ref('')
const renameSubmitting = ref(false)

const deleteOpen = ref(false)
const deleteTarget = ref<ApiKeyItem | null>(null)
const deleteSubmitting = ref(false)

const togglingId = ref<string | null>(null)

const tabs = computed(() => [
  { value: 'keys', label: '密钥管理', count: keys.value.length },
  { value: 'tasks', label: '调用记录', count: taskTotal.value },
])

const keyColumns: DataTableColumn[] = [
  { key: 'name', label: '名称', width: '160px' },
  { key: 'apiKey', label: '密钥', width: '340px' },
  { key: 'status', label: '状态', width: '96px' },
  { key: 'requestCount', label: '调用次数', width: '96px', align: 'right' },
  { key: 'lastUsedAt', label: '最近使用', width: '176px' },
  { key: 'createdAt', label: '创建时间', width: '164px' },
  { key: 'actions', label: '操作', width: '210px', align: 'right' },
]

const atKeyLimit = computed(() => keys.value.length >= maxKeys.value)

function isRevealed(id: string): boolean {
  return revealedIds.value.has(id)
}

function toggleReveal(id: string) {
  const next = new Set(revealedIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  revealedIds.value = next
}

async function copyText(key: string, value: string, message: string) {
  try {
    await navigator.clipboard.writeText(value)
    copiedId.value = key
    if (copyTimer) clearTimeout(copyTimer)
    copyTimer = setTimeout(() => {
      copiedId.value = ''
    }, 1800)
    ui.notify(message, 'success')
  } catch {
    ui.notify('复制失败，请检查剪贴板权限', 'error')
  }
}

async function loadKeys() {
  keysLoading.value = true
  try {
    const res = await listApiKeys()
    keys.value = res.items
    maxKeys.value = res.maxKeys
  } catch (err) {
    ui.notify(extractErrorMessage(err, '加载密钥列表失败'), 'error')
  } finally {
    keysLoading.value = false
  }
}

function openCreateDialog() {
  createName.value = ''
  createdKey.value = null
  createOpen.value = true
}

async function submitCreate() {
  const name = createName.value.trim()
  if (!name || createSubmitting.value) return
  createSubmitting.value = true
  try {
    const item = await createApiKey(name)
    createdKey.value = item
    ui.notify(`已创建密钥「${item.name}」`, 'success')
    await loadKeys()
  } catch (err) {
    ui.notify(extractErrorMessage(err, '创建密钥失败'), 'error')
  } finally {
    createSubmitting.value = false
  }
}

function openRenameDialog(item: ApiKeyItem) {
  renameTarget.value = item
  renameName.value = item.name
  renameOpen.value = true
}

async function submitRename() {
  const target = renameTarget.value
  const name = renameName.value.trim()
  if (!target || !name || renameSubmitting.value) return
  renameSubmitting.value = true
  try {
    await updateApiKey(target.id, { name })
    renameOpen.value = false
    ui.notify('密钥名称已更新', 'success')
    await loadKeys()
  } catch (err) {
    ui.notify(extractErrorMessage(err, '更新名称失败'), 'error')
  } finally {
    renameSubmitting.value = false
  }
}

async function toggleKeyStatus(item: ApiKeyItem) {
  if (togglingId.value) return
  const nextStatus = item.status === 'active' ? 'disabled' : 'active'
  togglingId.value = item.id
  try {
    await updateApiKey(item.id, { status: nextStatus })
    ui.notify(nextStatus === 'active' ? `已启用「${item.name}」` : `已停用「${item.name}」`, 'success')
    await loadKeys()
  } catch (err) {
    ui.notify(extractErrorMessage(err, '切换密钥状态失败'), 'error')
  } finally {
    togglingId.value = null
  }
}

function openDeleteDialog(item: ApiKeyItem) {
  deleteTarget.value = item
  deleteOpen.value = true
}

async function confirmDelete() {
  const target = deleteTarget.value
  if (!target || deleteSubmitting.value) return
  deleteSubmitting.value = true
  try {
    await deleteApiKey(target.id)
    deleteOpen.value = false
    deleteTarget.value = null
    ui.notify(`已删除密钥「${target.name}」`, 'success')
    await loadKeys()
  } catch (err) {
    ui.notify(extractErrorMessage(err, '删除密钥失败'), 'error')
  } finally {
    deleteSubmitting.value = false
  }
}

onMounted(() => {
  void loadKeys()
})

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})
</script>

<template>
  <section class="api-keys-page" aria-labelledby="api-keys-title">
    <WorkspacePageHeader
      title="密钥"
      title-id="api-keys-title"
      :badge="`${keys.length} / ${maxKeys}`"
    >
      <template #icon><KeyRound :size="19" :stroke-width="1.7" /></template>
      <template #actions>
        <UiButton href="/api-docs" target="_blank" variant="outline" size="sm">
          <template #leading><ExternalLink :size="14" /></template>
          对接文档
        </UiButton>
        <UiButton
          variant="primary"
          size="sm"
          :disabled="atKeyLimit"
          @click="openCreateDialog"
        >
          <template #leading><Plus :size="15" /></template>
          创建密钥
        </UiButton>
      </template>
    </WorkspacePageHeader>

    <div class="api-keys-body">
      <UiTabs v-model="activeTab" label="密钥与调用记录" :tabs="tabs">
        <template #keys>
          <div class="api-keys-panel">
            <UiDataTable
              :columns="keyColumns"
              :rows="keys"
              row-key="id"
              :loading="keysLoading"
              empty-text="暂无 API 密钥"
            >
              <template #cell-name="{ row }">
                <span class="api-key-name">{{ row.name }}</span>
              </template>

              <template #cell-apiKey="{ row }">
                <div class="api-key-secret-cell">
                  <code class="api-key-code">
                    {{ isRevealed(row.id) ? row.apiKey : row.keyPreview }}
                  </code>
                  <UiIconButton
                    :label="isRevealed(row.id) ? '隐藏密钥' : '显示完整密钥'"
                    @click="toggleReveal(row.id)"
                  >
                    <EyeOff v-if="isRevealed(row.id)" :size="14" />
                    <Eye v-else :size="14" />
                  </UiIconButton>
                  <UiIconButton
                    label="复制密钥"
                    @click="copyText(`key-${row.id}`, row.apiKey, '已复制 API 密钥')"
                  >
                    <Check v-if="copiedId === `key-${row.id}`" :size="14" />
                    <Copy v-else :size="14" />
                  </UiIconButton>
                </div>
              </template>

              <template #cell-status="{ row }">
                <UiBadge :tone="row.status === 'active' ? 'success' : 'neutral'">
                  {{ row.status === 'active' ? '启用中' : '已停用' }}
                </UiBadge>
              </template>

              <template #cell-requestCount="{ row }">
                <span class="api-num">{{ row.requestCount }}</span>
              </template>

              <template #cell-lastUsedAt="{ row }">
                <div v-if="row.lastUsedAt" class="api-time-cell">
                  <span>{{ formatDateTime(row.lastUsedAt) }}</span>
                  <small v-if="row.lastUsedIp">{{ row.lastUsedIp }}</small>
                </div>
                <span v-else class="api-muted">尚未使用</span>
              </template>

              <template #cell-createdAt="{ row }">
                <span class="api-muted">{{ formatDateTime(row.createdAt) }}</span>
              </template>

              <template #cell-actions="{ row }">
                <div class="api-row-actions">
                  <UiButton
                    variant="ghost"
                    size="xs"
                    :loading="togglingId === row.id"
                    @click="toggleKeyStatus(row)"
                  >
                    {{ row.status === 'active' ? '停用' : '启用' }}
                  </UiButton>
                  <UiButton variant="ghost" size="xs" @click="openRenameDialog(row)">
                    <template #leading><Pencil :size="12" /></template>
                    重命名
                  </UiButton>
                  <UiButton variant="danger" size="xs" @click="openDeleteDialog(row)">
                    <template #leading><Trash2 :size="12" /></template>
                    删除
                  </UiButton>
                </div>
              </template>
            </UiDataTable>
          </div>
        </template>

        <template #tasks>
          <ApiKeyTasksPanel
            :keys="keys"
            :active="activeTab === 'tasks'"
            :copied-id="copiedId"
            @copy="copyText"
            @total-change="taskTotal = $event"
          />
        </template>
      </UiTabs>
    </div>

    <UiDialog
      v-model:open="createOpen"
      :title="createdKey ? '密钥已创建' : '创建 API 密钥'"
    >
      <form v-if="!createdKey" class="api-dialog-form" @submit.prevent="submitCreate">
        <UiInput
          v-model="createName"
          label="密钥名称"
          placeholder="例如：生产服务、本地脚本"
          maxlength="80"
          required
          autofocus
        />
        <div class="api-dialog-footer">
          <UiButton variant="ghost" @click="createOpen = false">取消</UiButton>
          <UiButton
            type="submit"
            variant="primary"
            :loading="createSubmitting"
            :disabled="!createName.trim()"
          >
            创建
          </UiButton>
        </div>
      </form>

      <div v-else class="api-created-box">
        <div class="api-created-secret">
          <code>{{ createdKey.apiKey }}</code>
          <UiButton
            variant="primary"
            size="xs"
            @click="copyText('created-key', createdKey.apiKey, '已复制新密钥')"
          >
            <template #leading>
              <Check v-if="copiedId === 'created-key'" :size="13" />
              <Copy v-else :size="13" />
            </template>
            {{ copiedId === 'created-key' ? '已复制' : '复制' }}
          </UiButton>
        </div>
        <div class="api-dialog-footer">
          <UiButton href="/api-docs" target="_blank" variant="outline" size="sm">
            <template #leading><ExternalLink :size="14" /></template>
            查看对接文档
          </UiButton>
          <UiButton variant="secondary" size="sm" @click="createOpen = false">完成</UiButton>
        </div>
      </div>
    </UiDialog>

    <UiDialog v-model:open="renameOpen" title="重命名密钥">
      <form class="api-dialog-form" @submit.prevent="submitRename">
        <UiInput
          v-model="renameName"
          label="密钥名称"
          placeholder="请输入新名称"
          maxlength="80"
          required
          autofocus
        />
        <div class="api-dialog-footer">
          <UiButton variant="ghost" @click="renameOpen = false">取消</UiButton>
          <UiButton
            type="submit"
            variant="primary"
            :loading="renameSubmitting"
            :disabled="!renameName.trim()"
          >
            保存
          </UiButton>
        </div>
      </form>
    </UiDialog>

    <UiDialog v-model:open="deleteOpen" title="删除 API 密钥">
      <p class="api-delete-warning">
        确认删除密钥「<strong>{{ deleteTarget?.name }}</strong>」？删除后该密钥将立即失效，历史调用记录与账单仍保留密钥名称。
      </p>
      <div class="api-dialog-footer">
        <UiButton variant="ghost" @click="deleteOpen = false">取消</UiButton>
        <UiButton variant="danger" :loading="deleteSubmitting" @click="confirmDelete">
          确认删除
        </UiButton>
      </div>
    </UiDialog>
  </section>
</template>

<style scoped>
.api-keys-page { width: 100%; padding: 20px 24px 40px; }
.api-keys-body { margin-top: 18px; }
.api-keys-panel { margin-top: 14px; }
.api-key-name { font-weight: 500; color: #f3f3f6; }
.api-key-secret-cell { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; }
.api-key-code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; color: var(--color-gold-soft); word-break: break-all; }
.api-num { font-variant-numeric: tabular-nums; }
.api-muted { color: var(--color-muted); font-size: 12.5px; }
.api-time-cell { display: flex; flex-direction: column; gap: 3px; }
.api-time-cell small { color: var(--color-muted); font-size: 11.5px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.api-row-actions { display: inline-flex; align-items: center; justify-content: flex-end; gap: 6px; }
.api-dialog-form { display: flex; flex-direction: column; gap: 16px; }
.api-dialog-footer { display: flex; align-items: center; justify-content: flex-end; gap: 10px; margin-top: 8px; }
.api-created-box { display: flex; flex-direction: column; gap: 16px; }
.api-created-secret { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 12px 14px; border-radius: 10px; border: 1px solid var(--gold-border); background: var(--gold-tint-subtle); }
.api-created-secret code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px; color: var(--color-gold-soft); word-break: break-all; }
.api-delete-warning { margin: 0 0 14px; font-size: 13.5px; line-height: 1.6; color: #d4d6df; }
@media (max-width: 640px) {
  .api-keys-page { padding: 18px 16px 32px; }
}
</style>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  Ban,
  Check,
  Copy,
  ExternalLink,
  Link2,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Ticket,
} from 'lucide-vue-next'
import UiBadge, { type UiBadgeTone } from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSegmented from '@/components/ui/UiSegmented.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import WorkspacePageHeader from '@/components/workspace/WorkspacePageHeader.vue'
import {
  disableAdminRedeemBatch,
  listAdminRedeemCodes,
  updateAdminRedeemCodeStatus,
  updateAdminRedeemPurchaseUrl,
  type AdminRedeemCodeItem,
  type AdminRedeemCodeStatus,
  type AdminRedeemStats,
} from '@/features/admin/api'
import AdminRedeemCreateDialog from '@/features/admin/components/AdminRedeemCreateDialog.vue'
import AdminRedeemUsesDialog from '@/features/admin/components/AdminRedeemUsesDialog.vue'
import { extractErrorMessage, formatCredits, formatDateTime } from '@/features/admin/format'
import { useUiStore } from '@/stores/ui'

const ui = useUiStore()

const loading = ref(false)
const items = ref<AdminRedeemCodeItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const stats = ref<AdminRedeemStats>({
  totalCodes: 0,
  activeCodes: 0,
  usedCountTotal: 0,
  redeemedCreditsTotal: '0',
})
const DEFAULT_CREDIT_TIERS = [100, 200, 300, 500, 1000, 2000, 3000, 5000] as const

const batches = ref<string[]>([])
const creditTiers = ref<number[]>([...DEFAULT_CREDIT_TIERS])

const statusFilter = ref<'' | AdminRedeemCodeStatus>('')
const creditsFilter = ref<number | null>(null)
const batchFilter = ref('')
const keyword = ref('')

const purchaseUrl = ref('')
const savedPurchaseUrl = ref('')
const savingUrl = ref(false)

const copiedCodeId = ref<string | null>(null)
const togglingId = ref<string | null>(null)
const batchDisabling = ref(false)

const createOpen = ref(false)
const usesOpen = ref(false)
const activeCodeItem = ref<AdminRedeemCodeItem | null>(null)

const statusTabs: ReadonlyArray<{ value: '' | AdminRedeemCodeStatus; label: string }> = [
  { value: '', label: '全部' },
  { value: 'active', label: '可用' },
  { value: 'exhausted', label: '已兑完' },
  { value: 'expired', label: '已过期' },
  { value: 'disabled', label: '已作废' },
]

const statusFilterModel = computed({
  get: () => statusFilter.value,
  set: (val: string) => selectStatus(val as '' | AdminRedeemCodeStatus),
})

const STATUS_LABELS: Record<AdminRedeemCodeStatus, string> = {
  active: '可用',
  exhausted: '已兑完',
  expired: '已过期',
  disabled: '已作废',
}

function redeemStatusLabel(status: AdminRedeemCodeStatus): string {
  return STATUS_LABELS[status] || status
}

function redeemStatusTone(status: AdminRedeemCodeStatus): UiBadgeTone {
  if (status === 'active') return 'success'
  if (status === 'expired') return 'gold'
  if (status === 'disabled') return 'danger'
  return 'neutral'
}

const creditsSelectOptions = computed(() => [
  { value: 'all', label: '全部面额' },
  ...creditTiers.value.map((tier) => ({ value: String(tier), label: `${tier} 积分` })),
])

const creditsSelectModel = computed({
  get: () => (creditsFilter.value === null ? 'all' : String(creditsFilter.value)),
  set: (val: string) => {
    creditsFilter.value = val === 'all' ? null : Number(val)
    void loadCodes(true)
  },
})

const batchSelectOptions = computed(() => [
  { value: 'all', label: '全部批次' },
  ...batches.value.map((b) => ({ value: b, label: b })),
])

const batchSelectModel = computed({
  get: () => batchFilter.value || 'all',
  set: (val: string) => {
    batchFilter.value = val === 'all' ? '' : val
    void loadCodes(true)
  },
})

const canSavePurchaseUrl = computed(
  () => purchaseUrl.value.trim() !== savedPurchaseUrl.value && !savingUrl.value,
)

const columns: DataTableColumn[] = [
  { key: 'code', label: '兑换码', width: '295px' },
  { key: 'batchName', label: '批次' },
  { key: 'credits', label: '面额', align: 'right', width: '100px' },
  { key: 'usage', label: '进度', align: 'right', width: '88px' },
  { key: 'status', label: '状态', width: '88px' },
  { key: 'expiresAt', label: '过期时间', width: '154px' },
  { key: 'createdAt', label: '创建时间', width: '154px' },
  { key: 'actions', label: '操作', align: 'right', width: '132px' },
]

async function loadCodes(resetPage = false) {
  if (resetPage) page.value = 1
  loading.value = true
  try {
    const res = await listAdminRedeemCodes({
      status: statusFilter.value || undefined,
      credits: creditsFilter.value ?? undefined,
      batch_name: batchFilter.value || undefined,
      keyword: keyword.value.trim() || undefined,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    })
    items.value = res.items
    total.value = res.total
    stats.value = res.stats
    batches.value = res.batches
    if (res.creditTiers?.length) {
      creditTiers.value = res.creditTiers
    }
    const serverPurchaseUrl = res.purchaseUrl || ''
    const purchaseUrlDirty = purchaseUrl.value.trim() !== savedPurchaseUrl.value
    savedPurchaseUrl.value = serverPurchaseUrl
    if (!purchaseUrlDirty) {
      purchaseUrl.value = serverPurchaseUrl
    }
  } catch (err) {
    ui.notify(extractErrorMessage(err, '加载兑换码列表失败'), 'error')
  } finally {
    loading.value = false
  }
}

async function savePurchaseUrl() {
  const cleaned = purchaseUrl.value.trim()
  if (cleaned && !cleaned.startsWith('http://') && !cleaned.startsWith('https://')) {
    ui.notify('购买链接必须以 http:// 或 https:// 开头', 'error')
    return
  }
  savingUrl.value = true
  try {
    const res = await updateAdminRedeemPurchaseUrl(cleaned)
    purchaseUrl.value = res.purchaseUrl
    savedPurchaseUrl.value = res.purchaseUrl
    ui.notify(res.purchaseUrl ? '购买链接已保存' : '已关闭购买链接入口', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存购买链接失败'), 'error')
  } finally {
    savingUrl.value = false
  }
}

async function copySingleCode(item: AdminRedeemCodeItem) {
  try {
    await navigator.clipboard.writeText(item.code)
    copiedCodeId.value = item.id
    setTimeout(() => {
      if (copiedCodeId.value === item.id) copiedCodeId.value = null
    }, 1500)
  } catch {
    ui.notify('复制失败', 'error')
  }
}

async function toggleCodeStatus(item: AdminRedeemCodeItem) {
  const nextStatus = item.rawStatus === 'disabled' ? 'active' : 'disabled'
  togglingId.value = item.id
  try {
    await updateAdminRedeemCodeStatus(item.id, nextStatus)
    ui.notify(nextStatus === 'disabled' ? '已作废' : '已重新启用', 'success')
    await loadCodes(false)
  } catch (err) {
    ui.notify(extractErrorMessage(err, '更新状态失败'), 'error')
  } finally {
    togglingId.value = null
  }
}

const batchDisableTarget = ref<string | null>(null)
const batchDisableDialogOpen = computed({
  get: () => batchDisableTarget.value !== null,
  set: (open: boolean) => {
    if (!open && !batchDisabling.value) batchDisableTarget.value = null
  },
})

function handleBatchDisable() {
  const target = batchFilter.value.trim()
  if (!target || batchDisabling.value) return
  batchDisableTarget.value = target
}

async function confirmBatchDisable() {
  const target = batchDisableTarget.value
  if (!target || batchDisabling.value) return
  batchDisabling.value = true
  try {
    const res = await disableAdminRedeemBatch(target)
    batchDisableTarget.value = null
    ui.notify(`已作废 ${res.disabledCount} 个未兑换卡密`, 'success')
    await loadCodes(false)
  } catch (err) {
    ui.notify(extractErrorMessage(err, '批量作废失败'), 'error')
  } finally {
    batchDisabling.value = false
  }
}

function openUsesDialog(item: AdminRedeemCodeItem) {
  activeCodeItem.value = item
  usesOpen.value = true
}

function selectStatus(val: '' | AdminRedeemCodeStatus) {
  if (statusFilter.value === val) return
  statusFilter.value = val
  void loadCodes(true)
}

onMounted(() => {
  void loadCodes(true)
})
</script>

<template>
  <section class="admin-section">
    <WorkspacePageHeader title="兑换码">
      <template #icon><Ticket :size="19" :stroke-width="1.7" /></template>
      <template #actions>
        <UiButton variant="outline" size="sm" :disabled="loading" @click="loadCodes(false)">
          <template #leading><RefreshCw :size="13" :class="{ 'ui-spin': loading }" aria-hidden="true" /></template>
          刷新
        </UiButton>
        <UiButton variant="primary" size="sm" @click="createOpen = true">
          <template #leading><Plus :size="14" aria-hidden="true" /></template>
          生成兑换码
        </UiButton>
      </template>
    </WorkspacePageHeader>

    <div class="admin-kpi-grid">
      <div class="admin-kpi-card">
        <span>总兑换码</span>
        <strong>{{ stats.totalCodes }}</strong>
      </div>
      <div class="admin-kpi-card">
        <span>当前可用</span>
        <strong class="is-gold">{{ stats.activeCodes }}</strong>
      </div>
      <div class="admin-kpi-card">
        <span>已核销次数</span>
        <strong>{{ stats.usedCountTotal }}</strong>
      </div>
      <div class="admin-kpi-card">
        <span>已发放积分</span>
        <strong class="is-gold">{{ formatCredits(stats.redeemedCreditsTotal) }}</strong>
      </div>
    </div>

    <form class="redeem-url-bar" @submit.prevent="savePurchaseUrl">
      <span class="redeem-url-label">
        <Link2 :size="14" aria-hidden="true" />
        购买兑换码链接
      </span>
      <div class="redeem-url-input-wrap">
        <UiInput
          v-model="purchaseUrl"
          type="url"
          size="sm"
          clearable
          placeholder="输入外部购买链接（如发卡网地址 https://...），留空则隐藏前台入口"
        />
      </div>
      <UiButton
        v-if="savedPurchaseUrl"
        variant="ghost"
        size="sm"
        :href="savedPurchaseUrl"
        target="_blank"
      >
        打开
        <template #trailing><ExternalLink :size="12" aria-hidden="true" /></template>
      </UiButton>
      <UiButton type="submit" variant="primary" size="sm" :disabled="!canSavePurchaseUrl" :loading="savingUrl">
        <template #leading><Save :size="13" aria-hidden="true" /></template>
        保存
      </UiButton>
    </form>

    <div class="redeem-toolbar">
      <UiSegmented v-model="statusFilterModel" :options="statusTabs" variant="pills" aria-label="按状态筛选" />

      <div class="redeem-toolbar-right">
        <div class="redeem-tier-select">
          <UiSelect v-model="creditsSelectModel" size="sm" :options="creditsSelectOptions" placeholder="全部面额" />
        </div>

        <div v-if="batches.length" class="redeem-batch-select">
          <UiSelect v-model="batchSelectModel" size="sm" :options="batchSelectOptions" placeholder="全部批次" />
        </div>

        <div class="redeem-search-wrap">
          <UiInput
            v-model="keyword"
            size="sm"
            clearable
            placeholder="搜索兑换码或批次"
            @keyup.enter="loadCodes(true)"
            @clear="loadCodes(true)"
          >
            <template #leading><Search :size="13" aria-hidden="true" /></template>
          </UiInput>
        </div>

        <UiButton
          v-if="batchFilter"
          variant="outline"
          size="sm"
          :loading="batchDisabling"
          @click="handleBatchDisable"
        >
          <template #leading><Ban :size="13" aria-hidden="true" /></template>
          作废本批次
        </UiButton>
      </div>
    </div>

    <UiDataTable
      v-model:page="page"
      v-model:page-size="pageSize"
      :columns="columns"
      :rows="items"
      row-key="id"
      :loading="loading"
      empty-text="暂无兑换码"
      paginated
      :total="total"
      :page-size-options="[20, 50, 100]"
      @change="loadCodes(false)"
    >
      <template #cell-code="{ row }">
        <button
          type="button"
          class="redeem-code-copy"
          :title="'点击复制 ' + row.code"
          @click="copySingleCode(row)"
        >
          <code class="admin-mono">{{ row.code }}</code>
          <Check v-if="copiedCodeId === row.id" :size="12" class="is-copied" aria-hidden="true" />
          <Copy v-else :size="12" aria-hidden="true" />
        </button>
      </template>

      <template #cell-batchName="{ row }">
        <span>{{ row.batchName || '-' }}</span>
      </template>

      <template #cell-credits="{ row }">
        <strong class="admin-mono is-gold">+{{ formatCredits(row.credits) }}</strong>
      </template>

      <template #cell-usage="{ row }">
        <span class="admin-mono">{{ row.usedCount }} / {{ row.maxUses }}</span>
      </template>

      <template #cell-status="{ row }">
        <UiBadge :tone="redeemStatusTone(row.status as AdminRedeemCodeStatus)">
          {{ redeemStatusLabel(row.status as AdminRedeemCodeStatus) }}
        </UiBadge>
      </template>

      <template #cell-expiresAt="{ row }">
        <span class="admin-mono admin-muted">{{ row.expiresAt ? formatDateTime(row.expiresAt) : '永久' }}</span>
      </template>

      <template #cell-createdAt="{ row }">
        <span class="admin-mono admin-muted">{{ formatDateTime(row.createdAt) }}</span>
      </template>

      <template #cell-actions="{ row }">
        <div class="redeem-row-actions">
          <UiButton
            v-if="row.usedCount > 0"
            variant="ghost"
            size="xs"
            @click="openUsesDialog(row)"
          >
            记录
          </UiButton>
          <UiButton
            v-if="row.status !== 'exhausted'"
            :variant="row.rawStatus === 'disabled' ? 'outline' : 'danger'"
            size="xs"
            :disabled="togglingId === row.id"
            @click="toggleCodeStatus(row)"
          >
            <template v-if="row.rawStatus === 'disabled'" #leading><RotateCcw :size="12" aria-hidden="true" /></template>
            {{ row.rawStatus === 'disabled' ? '启用' : '作废' }}
          </UiButton>
        </div>
      </template>
    </UiDataTable>

    <AdminRedeemCreateDialog
      v-model:open="createOpen"
      :credit-tiers="creditTiers"
      @created="loadCodes(true)"
    />

    <AdminRedeemUsesDialog
      v-model:open="usesOpen"
      :item="activeCodeItem"
    />

    <UiDialog
      v-model:open="batchDisableDialogOpen"
      title="批量作废兑换码"
      :description="batchDisableTarget ? `确认作废批次「${batchDisableTarget}」下所有未兑换的兑换码？此操作不可恢复。` : ''"
    >
      <div class="redeem-dialog-foot">
        <UiButton type="button" variant="outline" size="sm" :disabled="batchDisabling" @click="batchDisableDialogOpen = false">
          取消
        </UiButton>
        <UiButton type="button" variant="danger" size="sm" :loading="batchDisabling" @click="confirmBatchDisable">
          确认作废
        </UiButton>
      </div>
    </UiDialog>
  </section>
</template>

<style scoped>
.is-gold { color: var(--color-gold-soft); }
.admin-muted { color: var(--color-muted); }
.redeem-url-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--color-surface);
  flex-wrap: wrap;
}
.redeem-url-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 500;
  color: var(--color-text);
  white-space: nowrap;
}
.redeem-url-input-wrap { flex: 1 1 280px; min-width: 220px; }
.redeem-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.redeem-toolbar-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.redeem-tier-select { min-width: 120px; }
.redeem-batch-select { min-width: 146px; }
.redeem-search-wrap { width: 204px; }
.redeem-code-copy {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 3px 7px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--color-text);
  cursor: pointer;
  transition: background-color 0.14s ease, border-color 0.14s ease;
}
.redeem-code-copy:hover { background: var(--surface-soft); border-color: var(--border-subtle); }
.redeem-code-copy .is-copied { color: var(--color-success); }
.redeem-row-actions { display: inline-flex; align-items: center; gap: 6px; }
.redeem-dialog-foot { display: flex; align-items: center; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
</style>

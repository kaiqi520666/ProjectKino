<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  ArrowDownLeft,
  ArrowLeftRight,
  Download,
  FileText,
  Film,
  Image as ImageIcon,
  LayoutGrid,
  ReceiptText,
  RefreshCw,
  RotateCcw,
  Search,
  Wallet,
} from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDateRangePicker from '@/components/ui/UiDateRangePicker.vue'
import { createDateRangePreset, type DateRangeValue } from '@/components/ui/date-range'
import UiInput from '@/components/ui/UiInput.vue'
import UiSegmented, { type UiSegmentedOption } from '@/components/ui/UiSegmented.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import type {
  CreditBillCategory,
  CreditBillItem,
  CreditBillStatus,
  CreditLedgerOperation,
  EnrichedCreditLedgerItem,
} from '../credits-api'
import { useAccountCreditsRecords, type CreditViewMode } from '../useAccountCreditsRecords'
import { useAccountCreditsSummary } from '../useAccountCreditsSummary'
import AccountCreditsOverview from './AccountCreditsOverview.vue'
import AccountCreditsTables from './AccountCreditsTables.vue'
import CreditDetailDialog, { type CreditDetailPayload } from './CreditDetailDialog.vue'
import RedeemCodeDialog from './RedeemCodeDialog.vue'

const dateRange = ref<DateRangeValue>(createDateRangePreset('today'))

const {
  summaryLoading,
  summary,
  frozenExpanded,
  activeBalance,
  activeFrozen,
  activeMultiplier,
  redeemPurchaseUrl,
  isNegativeBalance,
  hasFrozenCredits,
  breakdownSegments,
  hasPeriodSpend,
  periodLabel,
  loadSummary,
} = useAccountCreditsSummary(dateRange)

const {
  viewMode,
  keyword,
  billCategory,
  billStatus,
  ledgerOperation,
  exporting,
  billsState,
  ledgersState,
  hasActiveFilters,
  recordsLoading,
  loadBills,
  loadLedgers,
  loadActiveRecords,
  selectViewMode,
  selectCategory,
  clearFilterFields,
  exportCsv,
} = useAccountCreditsRecords(dateRange)

const detailOpen = ref(false)
const activeDetail = ref<CreditDetailPayload | null>(null)
const redeemOpen = ref(false)

const isRefreshing = computed(() => summaryLoading.value || recordsLoading.value)

async function refreshAll(resetPage = false) {
  await Promise.all([loadSummary(), loadActiveRecords(resetPage)])
}

function handleDateRangeChange() {
  void refreshAll(true)
}

function resetFilters() {
  clearFilterFields()
  void refreshAll(true)
}

const viewModeOptions = computed<UiSegmentedOption[]>(() => [
  { value: 'bills', label: '消费账单', icon: ReceiptText, count: viewMode.value === 'bills' ? billsState.total : undefined },
  { value: 'ledgers', label: '资金流水', icon: ArrowLeftRight, count: viewMode.value === 'ledgers' ? ledgersState.total : undefined },
])

const viewModeModel = computed({
  get: () => viewMode.value,
  set: (val: string) => selectViewMode(val as CreditViewMode),
})

const categoryOptions: readonly UiSegmentedOption[] = [
  { value: '', label: '全部', icon: LayoutGrid },
  { value: 'video', label: '视频', icon: Film },
  { value: 'image', label: '图片', icon: ImageIcon },
  { value: 'text', label: '文本', icon: FileText },
  { value: 'income', label: '入账', icon: ArrowDownLeft },
]

const billCategoryModel = computed({
  get: () => billCategory.value,
  set: (val: string) => selectCategory(val as '' | CreditBillCategory),
})

const billStatusOptions = [
  { value: 'all', label: '全部状态' },
  { value: 'charged', label: '已扣费' },
  { value: 'frozen', label: '冻结中' },
  { value: 'refunded', label: '已退还' },
  { value: 'credited', label: '已入账' },
]

const ledgerOperationOptions = [
  { value: 'all', label: '全部操作' },
  { value: 'llm_consume', label: '文本扣费' },
  { value: 'freeze', label: '任务预扣' },
  { value: 'settle', label: '消费结算' },
  { value: 'release', label: '失败退还' },
  { value: 'redeem', label: '兑换码' },
  { value: 'grant', label: '积分赠送' },
  { value: 'adjust', label: '账户调账' },
]

const billStatusSelect = computed({
  get: () => billStatus.value || 'all',
  set: (val: string) => {
    billStatus.value = val === 'all' ? '' : (val as CreditBillStatus)
    void loadBills(true)
  },
})

const ledgerOpSelect = computed({
  get: () => ledgerOperation.value || 'all',
  set: (val: string) => {
    ledgerOperation.value = val === 'all' ? '' : (val as CreditLedgerOperation)
    void loadLedgers(true)
  },
})

function openBillDetail(item: CreditBillItem) {
  activeDetail.value = { kind: 'bill', item }
  detailOpen.value = true
}

function openLedgerDetail(item: EnrichedCreditLedgerItem) {
  activeDetail.value = { kind: 'ledger', item }
  detailOpen.value = true
}

onMounted(() => {
  void refreshAll(true)
})
</script>

<template>
  <article class="credits-panel">
    <header class="credits-panel-head">
      <div class="credits-panel-title">
        <h2><Wallet :size="16" aria-hidden="true" />积分与账单</h2>
      </div>
      <div class="credits-panel-head-actions">
        <UiButton variant="outline" size="sm" :loading="exporting" :disabled="exporting || isRefreshing" @click="exportCsv">
          <template v-if="!exporting" #leading><Download :size="13" aria-hidden="true" /></template>
          导出 CSV
        </UiButton>
        <UiButton variant="outline" size="sm" :disabled="isRefreshing" @click="refreshAll(false)">
          <template #leading><RefreshCw :size="13" :class="{ 'ui-spin': isRefreshing }" aria-hidden="true" /></template>
          刷新
        </UiButton>
      </div>
    </header>

    <AccountCreditsOverview
      v-model:frozen-expanded="frozenExpanded"
      :summary="summary"
      :active-balance="activeBalance"
      :active-frozen="activeFrozen"
      :active-multiplier="activeMultiplier"
      :redeem-purchase-url="redeemPurchaseUrl"
      :is-negative-balance="isNegativeBalance"
      :has-frozen-credits="hasFrozenCredits"
      :period-label="periodLabel"
      :has-period-spend="hasPeriodSpend"
      :breakdown-segments="breakdownSegments"
      @open-redeem="redeemOpen = true"
    />

    <div class="credits-toolbar">
      <UiSegmented v-model="viewModeModel" :options="viewModeOptions" aria-label="账务视角切换" />

      <div class="credits-filter-row">
        <UiDateRangePicker
          v-model="dateRange"
          size="sm"
          placeholder="全部时间"
          @change="handleDateRangeChange"
        />

        <template v-if="viewMode === 'bills'">
          <UiSegmented v-model="billCategoryModel" :options="categoryOptions" aria-label="按消费类别筛选" />
          <div class="credits-select-wrap">
            <UiSelect v-model="billStatusSelect" size="sm" :options="billStatusOptions" placeholder="状态" />
          </div>
        </template>

        <div v-else class="credits-select-wrap">
          <UiSelect v-model="ledgerOpSelect" size="sm" :options="ledgerOperationOptions" placeholder="操作类型" />
        </div>

        <div class="credits-search-wrap">
          <UiInput
            v-model="keyword"
            size="sm"
            clearable
            placeholder="搜项目、模型或说明"
            aria-label="搜索账单或流水"
          >
            <template #leading><Search :size="13" aria-hidden="true" /></template>
          </UiInput>
        </div>

        <UiButton v-if="hasActiveFilters" variant="ghost" size="sm" @click="resetFilters">
          <template #leading><RotateCcw :size="12" aria-hidden="true" /></template>
          重置
        </UiButton>
      </div>
    </div>

    <AccountCreditsTables
      v-model:bills-page="billsState.page"
      v-model:bills-page-size="billsState.pageSize"
      v-model:ledgers-page="ledgersState.page"
      v-model:ledgers-page-size="ledgersState.pageSize"
      :view-mode="viewMode"
      :bills="billsState.items"
      :bills-loading="billsState.loading"
      :bills-total="billsState.total"
      :ledgers="ledgersState.items"
      :ledgers-loading="ledgersState.loading"
      :ledgers-total="ledgersState.total"
      @bills-change="loadBills()"
      @ledgers-change="loadLedgers()"
      @open-bill-detail="openBillDetail"
      @open-ledger-detail="openLedgerDetail"
    />

    <CreditDetailDialog v-model:open="detailOpen" :detail="activeDetail" />
    <RedeemCodeDialog v-model:open="redeemOpen" :purchase-url="redeemPurchaseUrl" @redeemed="refreshAll(true)" />
  </article>
</template>

<style scoped>
.credits-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 18px 20px;
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--color-surface);
}

.credits-panel-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.credits-panel-title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 10px;
}

.credits-panel-title h2 {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text);
}

.credits-panel-head-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.credits-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 12px;
  padding-top: 4px;
  border-top: 1px solid var(--border-subtle);
}

.credits-filter-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.credits-select-wrap {
  min-width: 116px;
}

.credits-search-wrap {
  width: 196px;
}

.ui-spin {
  animation: credits-spin 1s linear infinite;
}

@keyframes credits-spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

@media (max-width: 640px) {
  .credits-panel {
    padding: 14px;
  }
  .credits-search-wrap {
    width: 100%;
  }
}
</style>

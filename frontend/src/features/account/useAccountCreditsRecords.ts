import { computed, onBeforeUnmount, reactive, ref, watch, type Ref } from 'vue'
import {
  createDateRangePreset,
  isDateRangeEqual,
  toUtcIsoBounds,
  type DateRangeValue,
} from '@/components/ui/date-range'
import { extractErrorMessage } from '@/lib/format'
import { useUiStore } from '@/stores/ui'
import {
  fetchCreditBills,
  fetchEnrichedCreditLedgers,
  type CreditBillCategory,
  type CreditBillItem,
  type CreditBillStatus,
  type CreditLedgerOperation,
  type EnrichedCreditLedgerItem,
} from './credits-api'
import { buildBillsCsv, buildLedgersCsv } from './credits-helpers'

export type CreditViewMode = 'bills' | 'ledgers'

export function useAccountCreditsRecords(dateRange: Ref<DateRangeValue>) {
  const ui = useUiStore()

  const viewMode = ref<CreditViewMode>('bills')
  const keyword = ref('')
  const billCategory = ref<'' | CreditBillCategory>('')
  const billStatus = ref<'' | CreditBillStatus>('')
  const ledgerOperation = ref<'' | CreditLedgerOperation>('')
  const exporting = ref(false)

  const billsState = reactive({
    loading: false,
    items: [] as CreditBillItem[],
    total: 0,
    page: 1,
    pageSize: 15,
  })

  const ledgersState = reactive({
    loading: false,
    items: [] as EnrichedCreditLedgerItem[],
    total: 0,
    page: 1,
    pageSize: 15,
  })

  let searchTimer: ReturnType<typeof setTimeout> | null = null

  const hasActiveFilters = computed(() =>
    Boolean(
      !isDateRangeEqual(dateRange.value, createDateRangePreset('today'))
      || keyword.value.trim()
      || (viewMode.value === 'bills' ? (billCategory.value || billStatus.value) : ledgerOperation.value),
    ),
  )

  const recordsLoading = computed(() =>
    viewMode.value === 'bills' ? billsState.loading : ledgersState.loading,
  )

  function currentDateBounds() {
    const bounds = toUtcIsoBounds(dateRange.value)
    return { startAt: bounds.createdFrom, endAt: bounds.createdTo }
  }

  async function loadBills(resetPage = false) {
    if (resetPage) billsState.page = 1
    billsState.loading = true
    try {
      const bounds = currentDateBounds()
      const res = await fetchCreditBills({
        category: billCategory.value || undefined,
        status: billStatus.value || undefined,
        startAt: bounds.startAt,
        endAt: bounds.endAt,
        keyword: keyword.value,
        limit: billsState.pageSize,
        offset: (billsState.page - 1) * billsState.pageSize,
      })
      billsState.items = res.items
      billsState.total = res.total
    } catch (error) {
      ui.notify(extractErrorMessage(error, '加载消费账单失败'), 'error')
    } finally {
      billsState.loading = false
    }
  }

  async function loadLedgers(resetPage = false) {
    if (resetPage) ledgersState.page = 1
    ledgersState.loading = true
    try {
      const bounds = currentDateBounds()
      const res = await fetchEnrichedCreditLedgers({
        operation: ledgerOperation.value || undefined,
        startAt: bounds.startAt,
        endAt: bounds.endAt,
        keyword: keyword.value,
        limit: ledgersState.pageSize,
        offset: (ledgersState.page - 1) * ledgersState.pageSize,
      })
      ledgersState.items = res.items
      ledgersState.total = res.total
    } catch (error) {
      ui.notify(extractErrorMessage(error, '加载资金流水失败'), 'error')
    } finally {
      ledgersState.loading = false
    }
  }

  async function loadActiveRecords(resetPage = false) {
    if (viewMode.value === 'bills') await loadBills(resetPage)
    else await loadLedgers(resetPage)
  }

  function selectViewMode(next: CreditViewMode) {
    if (viewMode.value === next) return
    viewMode.value = next
    void loadActiveRecords(true)
  }

  function selectCategory(cat: '' | CreditBillCategory) {
    if (billCategory.value === cat) return
    billCategory.value = cat
    void loadBills(true)
  }

  function clearFilterFields() {
    dateRange.value = createDateRangePreset('today')
    keyword.value = ''
    billCategory.value = ''
    billStatus.value = ''
    ledgerOperation.value = ''
  }

  async function exportCsv() {
    if (exporting.value) return
    exporting.value = true
    try {
      const bounds = currentDateBounds()
      const stamp = new Date().toISOString().slice(0, 10)
      let csv = ''
      let filename = ''
      if (viewMode.value === 'bills') {
        const res = await fetchCreditBills({
          category: billCategory.value || undefined,
          status: billStatus.value || undefined,
          startAt: bounds.startAt,
          endAt: bounds.endAt,
          keyword: keyword.value,
          limit: 100,
          offset: 0,
        })
        if (!res.items.length) {
          ui.notify('当前筛选条件下没有可导出的消费账单', 'info')
          return
        }
        csv = buildBillsCsv(res.items)
        filename = `credit-bills-${stamp}.csv`
        if (res.total > res.items.length) {
          ui.notify(`已导出最近 ${res.items.length} 条消费账单（共 ${res.total} 条，建议缩小时间范围分批导出）`, 'info')
        }
      } else {
        const res = await fetchEnrichedCreditLedgers({
          operation: ledgerOperation.value || undefined,
          startAt: bounds.startAt,
          endAt: bounds.endAt,
          keyword: keyword.value,
          limit: 100,
          offset: 0,
        })
        if (!res.items.length) {
          ui.notify('当前筛选条件下没有可导出的资金流水', 'info')
          return
        }
        csv = buildLedgersCsv(res.items)
        filename = `credit-ledgers-${stamp}.csv`
        if (res.total > res.items.length) {
          ui.notify(`已导出最近 ${res.items.length} 条资金流水（共 ${res.total} 条，建议缩小时间范围分批导出）`, 'info')
        }
      }
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      URL.revokeObjectURL(url)
    } catch (error) {
      ui.notify(extractErrorMessage(error, '导出 CSV 失败'), 'error')
    } finally {
      exporting.value = false
    }
  }

  watch(keyword, () => {
    if (searchTimer) clearTimeout(searchTimer)
    searchTimer = setTimeout(() => {
      void loadActiveRecords(true)
    }, 320)
  })

  onBeforeUnmount(() => {
    if (searchTimer) clearTimeout(searchTimer)
  })

  return {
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
  }
}

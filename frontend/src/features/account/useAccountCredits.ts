import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  createDateRangePreset,
  isDateRangeEqual,
  toUtcIsoBounds,
  type DateRangeValue,
} from '@/components/ui/date-range'
import { extractErrorMessage } from '@/lib/format'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import {
  fetchCreditBills,
  fetchCreditSummary,
  fetchEnrichedCreditLedgers,
  type CreditBillCategory,
  type CreditBillItem,
  type CreditBillStatus,
  type CreditLedgerOperation,
  type CreditSummary,
  type EnrichedCreditLedgerItem,
} from './credits-api'
import {
  buildBillsCsv,
  buildLedgersCsv,
  computeBreakdownSegments,
} from './credits-helpers'

export type CreditViewMode = 'bills' | 'ledgers'

export function useAccountCredits() {
  const auth = useAuthStore()
  const ui = useUiStore()

  const viewMode = ref<CreditViewMode>('bills')
  const dateRange = ref<DateRangeValue>(createDateRangePreset('today'))
  const keyword = ref('')
  const billCategory = ref<'' | CreditBillCategory>('')
  const billStatus = ref<'' | CreditBillStatus>('')
  const ledgerOperation = ref<'' | CreditLedgerOperation>('')

  const summaryLoading = ref(false)
  const summary = ref<CreditSummary | null>(null)
  const frozenExpanded = ref(false)

  const billsLoading = ref(false)
  const bills = ref<CreditBillItem[]>([])
  const billsTotal = ref(0)
  const billsPage = ref(1)
  const billsPageSize = ref(15)

  const ledgersLoading = ref(false)
  const ledgers = ref<EnrichedCreditLedgerItem[]>([])
  const ledgersTotal = ref(0)
  const ledgersPage = ref(1)
  const ledgersPageSize = ref(15)

  const exporting = ref(false)

  let searchTimer: ReturnType<typeof setTimeout> | null = null

  const activeBalance = computed(() => summary.value?.balance ?? auth.user?.balance ?? '0')
  const activeFrozen = computed(() => summary.value?.frozen ?? auth.user?.frozen ?? '0')
  const activeMultiplier = computed(() => Number(summary.value?.usageMultiplier ?? auth.user?.usageMultiplier ?? 1))
  const redeemPurchaseUrl = computed(() => summary.value?.redeemPurchaseUrl || auth.redeemPurchaseUrl || '')
  const isNegativeBalance = computed(() => Number(activeBalance.value) < 0)
  const hasFrozenCredits = computed(
    () => Number(activeFrozen.value) > 0 || (summary.value?.activeFrozenItems.length ?? 0) > 0,
  )

  const breakdownSegments = computed(() => computeBreakdownSegments(summary.value?.breakdown))
  const hasPeriodSpend = computed(() => Number(summary.value?.totalSpent ?? 0) > 0)

  const periodLabel = computed(() => {
    const { start, end } = dateRange.value
    if (!start && !end) return '全部时间'
    if (isDateRangeEqual(dateRange.value, createDateRangePreset('today'))) return '今天'
    if (start && end) return start === end ? start : `${start} 至 ${end}`
    if (start) return `${start} 起`
    return `至 ${end}`
  })

  const hasActiveFilters = computed(() =>
    Boolean(
      !isDateRangeEqual(dateRange.value, createDateRangePreset('today'))
      || keyword.value.trim()
      || (viewMode.value === 'bills' ? (billCategory.value || billStatus.value) : ledgerOperation.value),
    ),
  )

  const isRefreshing = computed(
    () => summaryLoading.value || (viewMode.value === 'bills' ? billsLoading.value : ledgersLoading.value),
  )

  function currentDateBounds() {
    const bounds = toUtcIsoBounds(dateRange.value)
    return { startAt: bounds.createdFrom, endAt: bounds.createdTo }
  }

  async function loadSummary() {
    summaryLoading.value = true
    try {
      const bounds = currentDateBounds()
      const [res] = await Promise.all([
        fetchCreditSummary(bounds),
        auth.refreshBalance().catch(() => {}),
      ])
      summary.value = res
      if (res.activeFrozenItems.length === 0) {
        frozenExpanded.value = false
      }
    } catch (error) {
      ui.notify(extractErrorMessage(error, '加载积分概览失败'), 'error')
    } finally {
      summaryLoading.value = false
    }
  }

  async function loadBills(resetPage = false) {
    if (resetPage) billsPage.value = 1
    billsLoading.value = true
    try {
      const bounds = currentDateBounds()
      const res = await fetchCreditBills({
        category: billCategory.value || undefined,
        status: billStatus.value || undefined,
        startAt: bounds.startAt,
        endAt: bounds.endAt,
        keyword: keyword.value,
        limit: billsPageSize.value,
        offset: (billsPage.value - 1) * billsPageSize.value,
      })
      bills.value = res.items
      billsTotal.value = res.total
    } catch (error) {
      ui.notify(extractErrorMessage(error, '加载消费账单失败'), 'error')
    } finally {
      billsLoading.value = false
    }
  }

  async function loadLedgers(resetPage = false) {
    if (resetPage) ledgersPage.value = 1
    ledgersLoading.value = true
    try {
      const bounds = currentDateBounds()
      const res = await fetchEnrichedCreditLedgers({
        operation: ledgerOperation.value || undefined,
        startAt: bounds.startAt,
        endAt: bounds.endAt,
        keyword: keyword.value,
        limit: ledgersPageSize.value,
        offset: (ledgersPage.value - 1) * ledgersPageSize.value,
      })
      ledgers.value = res.items
      ledgersTotal.value = res.total
    } catch (error) {
      ui.notify(extractErrorMessage(error, '加载资金流水失败'), 'error')
    } finally {
      ledgersLoading.value = false
    }
  }

  async function refreshAll(resetPage = false) {
    await Promise.all([
      loadSummary(),
      viewMode.value === 'bills' ? loadBills(resetPage) : loadLedgers(resetPage),
    ])
  }

  function selectViewMode(next: CreditViewMode) {
    if (viewMode.value === next) return
    viewMode.value = next
    if (next === 'bills') void loadBills(true)
    else void loadLedgers(true)
  }

  function selectCategory(cat: '' | CreditBillCategory) {
    if (billCategory.value === cat) return
    billCategory.value = cat
    void loadBills(true)
  }

  function handleDateRangeChange() {
    void refreshAll(true)
  }

  function resetFilters() {
    dateRange.value = createDateRangePreset('today')
    keyword.value = ''
    billCategory.value = ''
    billStatus.value = ''
    ledgerOperation.value = ''
    void refreshAll(true)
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
      if (viewMode.value === 'bills') void loadBills(true)
      else void loadLedgers(true)
    }, 320)
  })

  onBeforeUnmount(() => {
    if (searchTimer) clearTimeout(searchTimer)
  })

  onMounted(() => {
    void refreshAll(true)
  })

  return {
    viewMode,
    dateRange,
    keyword,
    billCategory,
    billStatus,
    ledgerOperation,
    summary,
    frozenExpanded,
    billsLoading,
    bills,
    billsTotal,
    billsPage,
    billsPageSize,
    ledgersLoading,
    ledgers,
    ledgersTotal,
    ledgersPage,
    ledgersPageSize,
    exporting,
    activeBalance,
    activeFrozen,
    activeMultiplier,
    redeemPurchaseUrl,
    isNegativeBalance,
    hasFrozenCredits,
    breakdownSegments,
    hasPeriodSpend,
    periodLabel,
    hasActiveFilters,
    isRefreshing,
    loadBills,
    loadLedgers,
    refreshAll,
    selectViewMode,
    selectCategory,
    handleDateRangeChange,
    resetFilters,
    exportCsv,
  }
}

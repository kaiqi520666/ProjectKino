import { computed, ref, type Ref } from 'vue'
import {
  createDateRangePreset,
  isDateRangeEqual,
  toUtcIsoBounds,
  type DateRangeValue,
} from '@/components/ui/date-range'
import { extractErrorMessage } from '@/lib/format'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { fetchCreditSummary, type CreditSummary } from './credits-api'
import { computeBreakdownSegments } from './credits-helpers'

export function useAccountCreditsSummary(dateRange: Ref<DateRangeValue>) {
  const auth = useAuthStore()
  const ui = useUiStore()

  const summaryLoading = ref(false)
  const summary = ref<CreditSummary | null>(null)
  const frozenExpanded = ref(false)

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

  async function loadSummary() {
    summaryLoading.value = true
    try {
      const bounds = toUtcIsoBounds(dateRange.value)
      const [res] = await Promise.all([
        fetchCreditSummary({ startAt: bounds.createdFrom, endAt: bounds.createdTo }),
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

  return {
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
  }
}

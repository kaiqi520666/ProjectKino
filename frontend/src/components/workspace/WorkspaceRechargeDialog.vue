<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ExternalLink, RefreshCw, Ticket } from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import { LEDGER_OP_LABELS } from '@/domain/labels'
import RedeemCodeDialog from '@/features/account/components/RedeemCodeDialog.vue'
import { fetchCreditBills, type CreditBillItem } from '@/features/account/credits-api'
import { formatCreditReason } from '@/features/account/credits-helpers'
import {
  extractErrorMessage,
  formatCredits,
  formatDateTime,
  formatSignedCredits,
} from '@/lib/format'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'

const open = defineModel<boolean>('open', { default: false })
const emit = defineEmits<{ 'open-bills': [] }>()

const auth = useAuthStore()
const ui = useUiStore()

const rechargeLoading = ref(false)
const rechargeRecords = ref<CreditBillItem[]>([])
const rechargeTotal = ref(0)
const rechargePage = ref(1)
const rechargePageSize = ref(15)
const redeemDialogOpen = ref(false)

const rechargeColumns: DataTableColumn[] = [
  { key: 'createdAt', label: '时间', width: '164px' },
  { key: 'operation', label: '类型', width: '96px' },
  { key: 'amount', label: '到账积分', align: 'right', width: '110px' },
  { key: 'balanceAfter', label: '入账后余额', align: 'right', width: '120px' },
  { key: 'reason', label: '说明' },
]

const formattedMultiplier = computed(() => {
  const val = Number(auth.user?.usageMultiplier ?? 1)
  return Number.isFinite(val) ? `${val.toFixed(2)}×` : '1.00×'
})

async function loadRechargeRecords(resetPage = false) {
  if (resetPage) rechargePage.value = 1
  rechargeLoading.value = true
  try {
    await auth.refreshBalance()
    const res = await fetchCreditBills({
      category: 'income',
      status: 'credited',
      limit: rechargePageSize.value,
      offset: (rechargePage.value - 1) * rechargePageSize.value,
    })
    rechargeRecords.value = res.items
    rechargeTotal.value = res.total
  } catch (err) {
    ui.notify(extractErrorMessage(err, '加载充值记录失败'), 'error')
  } finally {
    rechargeLoading.value = false
  }
}

function goToCreditBills() {
  open.value = false
  emit('open-bills')
}

watch(open, (visible) => {
  if (visible) {
    void loadRechargeRecords(true)
  }
})
</script>

<template>
  <UiDialog v-model:open="open" size="landscape" title="积分充值">
    <div class="ws-live-panel">
      <div class="ws-balance-cards">
        <div class="ws-balance-card">
          <span>可用积分余额</span>
          <strong :class="{ 'is-neg': Number(auth.user?.balance || 0) < 0 }">{{ formatCredits(auth.user?.balance) }}</strong>
        </div>
        <div class="ws-balance-card">
          <span>任务冻结中</span>
          <strong>{{ formatCredits(auth.user?.frozen) }}</strong>
        </div>
        <div class="ws-balance-card">
          <span>账户费率倍率</span>
          <strong>{{ formattedMultiplier }}</strong>
        </div>
      </div>
      <div class="ws-live-bar">
        <div class="ws-live-bar-actions">
          <UiButton variant="primary" size="sm" @click="redeemDialogOpen = true">
            <template #leading><Ticket :size="13" aria-hidden="true" /></template>
            兑换积分
          </UiButton>
          <UiButton
            v-if="auth.redeemPurchaseUrl"
            variant="outline"
            size="sm"
            :href="auth.redeemPurchaseUrl"
            target="_blank"
          >
            购买兑换码
            <template #trailing><ExternalLink :size="12" aria-hidden="true" /></template>
          </UiButton>
        </div>
        <div class="ws-live-bar-actions">
          <UiButton variant="secondary" size="sm" @click="goToCreditBills">
            消费账单
          </UiButton>
          <UiButton variant="secondary" size="sm" :disabled="rechargeLoading" @click="loadRechargeRecords()">
            <template #leading><RefreshCw :size="13" :class="{ 'ui-spin': rechargeLoading }" aria-hidden="true" /></template>
            刷新
          </UiButton>
        </div>
      </div>
      <UiDataTable
        v-model:page="rechargePage"
        v-model:page-size="rechargePageSize"
        :columns="rechargeColumns"
        :rows="rechargeRecords"
        row-key="id"
        :loading="rechargeLoading"
        empty-text="暂无充值与入账记录"
        paginated
        :total="rechargeTotal"
        :page-size-options="[15, 30, 50]"
        @change="loadRechargeRecords()"
      >
        <template #cell-createdAt="{ row }">
          <span class="ws-mono">{{ formatDateTime(row.createdAt) }}</span>
        </template>
        <template #cell-operation="{ row }">
          <UiBadge tone="gold">{{ LEDGER_OP_LABELS[row.operation] || row.operation }}</UiBadge>
        </template>
        <template #cell-amount="{ row }">
          <span class="ws-mono is-pos">{{ formatSignedCredits(row.amount) }}</span>
        </template>
        <template #cell-balanceAfter="{ row }">
          <span class="ws-mono">{{ formatCredits(row.balanceAfter) }}</span>
        </template>
        <template #cell-reason="{ row }">
          <span>{{ formatCreditReason(row.reason) || row.title || '-' }}</span>
        </template>
      </UiDataTable>
    </div>
  </UiDialog>

  <RedeemCodeDialog
    v-model:open="redeemDialogOpen"
    :purchase-url="auth.redeemPurchaseUrl"
    @redeemed="loadRechargeRecords(true)"
  />
</template>

<style scoped>
.ws-live-panel { display: flex; flex-direction: column; gap: 14px; }
.ws-live-bar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.ws-live-bar-actions { display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ws-balance-cards { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.ws-balance-card { padding: 12px 16px; border-radius: 10px; border: 1px solid var(--border-subtle); background: var(--surface-ghost); display: flex; flex-direction: column; gap: 6px; }
.ws-balance-card span { font-size: 12px; color: var(--color-muted); }
.ws-balance-card strong { font-size: 22px; font-weight: 600; font-variant-numeric: tabular-nums; color: var(--color-text); }
.ws-balance-card strong.is-neg { color: var(--color-error); }
.ws-mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.is-pos { color: var(--color-success); font-weight: 600; }
.is-neg { color: var(--color-error); font-weight: 600; }
@media (max-width: 640px) { .ws-balance-cards { grid-template-columns: minmax(0, 1fr); } }
</style>

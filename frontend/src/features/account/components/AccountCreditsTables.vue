<script setup lang="ts">
import {
  ArrowDownLeft,
  Clapperboard,
  Eye,
  FileText,
  Film,
  Image as ImageIcon,
  LayoutDashboard,
} from 'lucide-vue-next'
import UiBadge, { type UiBadgeTone } from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import {
  formatCredits,
  formatDateTime,
  formatSignedCredits,
} from '@/lib/format'
import type {
  CreditBillCategory,
  CreditBillItem,
  CreditBillStatus,
  EnrichedCreditLedgerItem,
} from '../credits-api'
import {
  BILL_CATEGORY_LABELS,
  BILL_STATUS_LABELS,
  formatCreditReason,
  formatLedgerChangeDisplay,
  formatRateSpecTags,
  LEDGER_OP_LABELS_ACCOUNT,
} from '../credits-helpers'
import type { CreditViewMode } from '../useAccountCreditsRecords'

defineProps<{
  viewMode: CreditViewMode
  bills: CreditBillItem[]
  billsLoading: boolean
  billsTotal: number
  ledgers: EnrichedCreditLedgerItem[]
  ledgersLoading: boolean
  ledgersTotal: number
}>()

const billsPage = defineModel<number>('billsPage', { required: true })
const billsPageSize = defineModel<number>('billsPageSize', { required: true })
const ledgersPage = defineModel<number>('ledgersPage', { required: true })
const ledgersPageSize = defineModel<number>('ledgersPageSize', { required: true })

defineEmits<{
  'bills-change': []
  'ledgers-change': []
  'open-bill-detail': [item: CreditBillItem]
  'open-ledger-detail': [item: EnrichedCreditLedgerItem]
}>()

const billColumns: DataTableColumn[] = [
  { key: 'createdAt', label: '时间', width: '154px' },
  { key: 'title', label: '消费项目', width: '188px' },
  { key: 'source', label: '来源', width: '136px' },
  { key: 'model', label: '模型 / 规格' },
  { key: 'amount', label: '积分', align: 'right', width: '164px' },
  { key: 'action', label: '操作', align: 'right', width: '76px' },
]

const ledgerColumns: DataTableColumn[] = [
  { key: 'createdAt', label: '时间', width: '154px' },
  { key: 'operation', label: '操作类型', width: '96px' },
  { key: 'source', label: '来源', width: '136px' },
  { key: 'reason', label: '说明 / 规格' },
  { key: 'balanceRange', label: '余额变动', align: 'right', width: '168px' },
  { key: 'change', label: '资金变动', align: 'right', width: '116px' },
  { key: 'action', label: '操作', align: 'right', width: '76px' },
]

function billStatusTone(status: CreditBillStatus): UiBadgeTone {
  if (status === 'charged') return 'danger'
  if (status === 'frozen') return 'gold'
  if (status === 'refunded') return 'info'
  return 'success'
}

function ledgerOpTone(op: string): UiBadgeTone {
  if (op === 'llm_consume') return 'danger'
  if (op === 'freeze') return 'gold'
  if (op === 'settle') return 'info'
  if (op === 'grant' || op === 'release' || op === 'redeem') return 'success'
  if (op === 'adjust') return 'purple'
  return 'neutral'
}

function categoryIcon(category: CreditBillCategory) {
  if (category === 'video') return Film
  if (category === 'image') return ImageIcon
  if (category === 'text') return FileText
  return ArrowDownLeft
}
</script>

<template>
  <UiDataTable
    v-if="viewMode === 'bills'"
    v-model:page="billsPage"
    v-model:page-size="billsPageSize"
    :columns="billColumns"
    :rows="bills"
    row-key="id"
    :loading="billsLoading"
    empty-text="当前条件下暂无消费账单"
    paginated
    :total="billsTotal"
    :page-size-options="[15, 30, 50]"
    @change="$emit('bills-change')"
  >
    <template #cell-createdAt="{ row }">
      <span class="credits-mono credits-muted credits-nowrap">{{ formatDateTime(row.createdAt) }}</span>
    </template>

    <template #cell-title="{ row }">
      <div class="credits-bill-title-cell">
        <span class="credits-cat-icon" :class="`is-${row.category}`" aria-hidden="true">
          <component :is="categoryIcon(row.category)" :size="13" />
        </span>
        <button
          type="button"
          class="credits-row-link credits-ellipsis"
          :title="formatCreditReason(row.reason) || row.title"
          @click="$emit('open-bill-detail', row)"
        >
          {{ row.title }}
        </button>
      </div>
    </template>

    <template #cell-source="{ row }">
      <UiBadge
        v-if="row.projectId"
        variant="chip"
        truncate
        :to="{ name: 'studio-storyboard', params: { projectId: row.projectId } }"
        :title="row.projectName || '短剧项目'"
      >
        <template #leading><Clapperboard :size="11" aria-hidden="true" /></template>
        {{ row.projectName || '短剧项目' }}
      </UiBadge>
      <UiBadge
        v-else-if="row.canvasId"
        variant="chip"
        truncate
        :to="{ name: 'canvas-editor', params: { canvasId: row.canvasId } }"
        :title="row.canvasName || '画布'"
      >
        <template #leading><LayoutDashboard :size="11" aria-hidden="true" /></template>
        {{ row.canvasName || '画布' }}
      </UiBadge>
      <span v-else class="credits-muted">-</span>
    </template>

    <template #cell-model="{ row }">
      <div class="credits-inline-cell">
        <span
          v-if="row.modelName || row.modelId"
          class="credits-model-name"
          :title="row.modelName || row.modelId || ''"
        >
          {{ row.modelName || row.modelId }}
        </span>
        <span v-else class="credits-muted credits-nowrap">{{ BILL_CATEGORY_LABELS[row.category] }}</span>
        <UiBadge
          v-for="tag in formatRateSpecTags(row.rateSnapshot, row.tokenUsage)"
          :key="tag"
          variant="chip"
        >
          {{ tag }}
        </UiBadge>
      </div>
    </template>

    <template #cell-amount="{ row }">
      <div class="credits-amount-cell credits-mono">
        <template v-if="row.status === 'refunded'">
          <span class="credits-amount-strike">-{{ formatCredits(row.originalAmount) }}</span>
          <strong class="is-refunded">0 积分</strong>
        </template>
        <template v-else-if="row.status === 'frozen'">
          <strong class="is-frozen">{{ formatCredits(row.originalAmount) }} 积分</strong>
        </template>
        <template v-else>
          <strong :class="Number(row.amount) > 0 ? 'is-pos' : Number(row.amount) < 0 ? 'is-neg' : ''">
            {{ formatSignedCredits(row.amount) }} 积分
          </strong>
        </template>
        <UiBadge :tone="billStatusTone(row.status)">
          {{ BILL_STATUS_LABELS[row.status] }}
        </UiBadge>
      </div>
    </template>

    <template #cell-action="{ row }">
      <UiButton variant="ghost" size="xs" @click="$emit('open-bill-detail', row)">
        <template #leading><Eye :size="12" aria-hidden="true" /></template>
        详情
      </UiButton>
    </template>
  </UiDataTable>

  <UiDataTable
    v-else
    v-model:page="ledgersPage"
    v-model:page-size="ledgersPageSize"
    :columns="ledgerColumns"
    :rows="ledgers"
    row-key="id"
    :loading="ledgersLoading"
    empty-text="当前条件下暂无资金流水"
    paginated
    :total="ledgersTotal"
    :page-size-options="[15, 30, 50]"
    @change="$emit('ledgers-change')"
  >
    <template #cell-createdAt="{ row }">
      <span class="credits-mono credits-muted credits-nowrap">{{ formatDateTime(row.createdAt) }}</span>
    </template>

    <template #cell-operation="{ row }">
      <UiBadge :tone="ledgerOpTone(row.operation)">
        {{ LEDGER_OP_LABELS_ACCOUNT[row.operation] || row.operation }}
      </UiBadge>
    </template>

    <template #cell-source="{ row }">
      <UiBadge
        v-if="row.projectId"
        variant="chip"
        truncate
        :to="{ name: 'studio-storyboard', params: { projectId: row.projectId } }"
        :title="row.projectName || '短剧项目'"
      >
        <template #leading><Clapperboard :size="11" aria-hidden="true" /></template>
        {{ row.projectName || '短剧项目' }}
      </UiBadge>
      <UiBadge
        v-else-if="row.canvasId"
        variant="chip"
        truncate
        :to="{ name: 'canvas-editor', params: { canvasId: row.canvasId } }"
        :title="row.canvasName || '画布'"
      >
        <template #leading><LayoutDashboard :size="11" aria-hidden="true" /></template>
        {{ row.canvasName || '画布' }}
      </UiBadge>
      <span v-else class="credits-muted">-</span>
    </template>

    <template #cell-reason="{ row }">
      <div class="credits-inline-cell">
        <span class="credits-reason-text" :title="formatCreditReason(row.reason) || ''">
          {{ formatCreditReason(row.reason) || '-' }}
        </span>
        <UiBadge v-if="row.modelName" variant="chip">{{ row.modelName }}</UiBadge>
        <UiBadge
          v-for="tag in formatRateSpecTags(row.rateSnapshot, row.tokenUsage)"
          :key="tag"
          variant="chip"
        >
          {{ tag }}
        </UiBadge>
      </div>
    </template>

    <template #cell-balanceRange="{ row }">
      <span class="credits-mono credits-muted credits-nowrap">
        <template v-if="Number(row.balanceChange) === 0 && Number(row.frozenChange) !== 0">
          冻结 {{ formatCredits(row.frozenBefore) }} → {{ formatCredits(row.frozenAfter) }}
        </template>
        <template v-else>
          {{ formatCredits(row.balanceBefore) }} → {{ formatCredits(row.balanceAfter) }}
        </template>
      </span>
    </template>

    <template #cell-change="{ row }">
      <div
        class="credits-amount-cell credits-mono"
        :title="formatLedgerChangeDisplay(row).secondary || ''"
      >
        <strong :class="`is-${formatLedgerChangeDisplay(row).tone}`">
          {{ formatLedgerChangeDisplay(row).primary }}
        </strong>
      </div>
    </template>

    <template #cell-action="{ row }">
      <UiButton variant="ghost" size="xs" @click="$emit('open-ledger-detail', row)">
        <template #leading><Eye :size="12" aria-hidden="true" /></template>
        详情
      </UiButton>
    </template>
  </UiDataTable>
</template>

<style scoped>
.credits-mono {
  font-variant-numeric: tabular-nums;
}

.credits-muted {
  color: var(--color-muted);
}

.credits-bill-title-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.credits-cat-icon {
  flex: none;
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--surface-soft);
  color: var(--color-muted);
}

.credits-cat-icon.is-video {
  border-color: var(--gold-border);
  background: var(--gold-tint);
  color: var(--color-gold);
}

.credits-cat-icon.is-image {
  border-color: var(--purple-border);
  background: var(--purple-tint);
  color: var(--color-accent-purple);
}

.credits-cat-icon.is-text {
  border-color: var(--info-border);
  background: var(--info-tint);
  color: var(--color-info);
}

.credits-cat-icon.is-income {
  border-color: var(--success-border);
  background: var(--success-tint);
  color: var(--color-success);
}

.credits-inline-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}

.credits-model-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--color-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 220px;
}

.credits-reason-text {
  font-size: 13px;
  color: var(--color-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 240px;
}

.credits-nowrap {
  white-space: nowrap;
}

.credits-ellipsis {
  display: block;
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.credits-row-link {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-text);
  font-size: 13px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
}

.credits-row-link:hover {
  color: var(--color-gold-soft);
}

.credits-amount-cell {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  white-space: nowrap;
}

.credits-amount-cell strong.is-pos {
  color: var(--color-success);
}

.credits-amount-cell strong.is-neg {
  color: var(--color-error);
}

.credits-amount-cell strong.is-frozen {
  color: var(--color-gold-soft);
}

.credits-amount-cell strong.is-refunded,
.credits-amount-cell strong.is-neutral {
  color: var(--color-muted);
}

.credits-amount-strike {
  font-size: 11px;
  color: var(--color-muted);
  text-decoration: line-through;
}
</style>

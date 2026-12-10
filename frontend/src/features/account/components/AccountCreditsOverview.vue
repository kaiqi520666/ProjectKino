<script setup lang="ts">
import {
  ChevronDown,
  ChevronUp,
  Clapperboard,
  Clock,
  Coins,
  ExternalLink,
  Film,
  Image as ImageIcon,
  LayoutDashboard,
  Lock,
  Ticket,
} from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { JOB_STATUS_LABELS, JOB_TYPE_LABELS } from '@/domain/labels'
import { formatCredits, formatDateTime } from '@/lib/format'
import type { CreditSummary } from '../credits-api'
import { formatRateSpec, type computeBreakdownSegments } from '../credits-helpers'

defineProps<{
  summary: CreditSummary | null
  activeBalance: string | number
  activeFrozen: string | number
  activeMultiplier: number
  redeemPurchaseUrl: string
  isNegativeBalance: boolean
  hasFrozenCredits: boolean
  frozenExpanded: boolean
  periodLabel: string
  hasPeriodSpend: boolean
  breakdownSegments: ReturnType<typeof computeBreakdownSegments>
}>()

defineEmits<{
  'update:frozenExpanded': [value: boolean]
  'open-redeem': []
}>()
</script>

<template>
  <!-- 第 1 层：双卡资产与消耗概览 -->
  <div class="credits-overview-grid">
    <!-- 左侧：账户资产卡片 -->
    <section class="credits-asset-card" aria-label="账户积分余额">
      <div class="credits-asset-top">
        <span class="credits-eyebrow"><Coins :size="13" aria-hidden="true" />可用积分余额</span>
        <span
          class="credits-multiplier-pill"
          :class="{ 'is-discount': activeMultiplier < 1 }"
          title="当前账号生效的计费费率倍率"
        >
          {{ activeMultiplier < 1 ? `专属 ${(activeMultiplier * 10).toFixed(1).replace(/\.0$/, '')} 折` : `费率 ${activeMultiplier.toFixed(2)}×` }}
        </span>
      </div>
      <div class="credits-balance-row">
        <div class="credits-balance-hero" :class="{ 'is-neg': isNegativeBalance }">
          <strong>{{ formatCredits(activeBalance) }}</strong>
          <span>积分</span>
        </div>
        <div class="credits-balance-actions">
          <UiButton variant="primary" size="sm" @click="$emit('open-redeem')">
            <template #leading><Ticket :size="13" aria-hidden="true" /></template>
            兑换积分
          </UiButton>
          <UiButton
            v-if="redeemPurchaseUrl"
            variant="outline"
            size="sm"
            :href="redeemPurchaseUrl"
            target="_blank"
          >
            购买兑换码
            <template #trailing><ExternalLink :size="12" aria-hidden="true" /></template>
          </UiButton>
        </div>
      </div>
      <p v-if="isNegativeBalance" class="credits-neg-warn">
        余额已为负数（文本按实际 Token 事后扣费），请补充积分后再继续生成。
      </p>
      <div class="credits-asset-footer">
        <div class="credits-frozen-summary">
          <Lock :size="13" aria-hidden="true" />
          <span>任务冻结中</span>
          <strong :class="{ 'is-active': Number(activeFrozen) > 0 }">{{ formatCredits(activeFrozen) }}</strong>
        </div>
        <UiButton
          v-if="hasFrozenCredits"
          variant="outline"
          size="sm"
          :aria-expanded="frozenExpanded"
          @click="$emit('update:frozenExpanded', !frozenExpanded)"
        >
          {{ frozenExpanded ? '收起冻结明细' : `查看冻结明细 (${summary?.activeFrozenItems.length ?? 0})` }}
          <template #trailing>
            <ChevronUp v-if="frozenExpanded" :size="13" aria-hidden="true" />
            <ChevronDown v-else :size="13" aria-hidden="true" />
          </template>
        </UiButton>
      </div>
    </section>

    <!-- 右侧：周期消耗与分类占比 -->
    <section class="credits-spend-card" aria-label="周期消费分布">
      <div class="credits-spend-top">
        <span class="credits-eyebrow">消费概览</span>
        <span class="credits-period-tag">{{ periodLabel }}</span>
      </div>

      <div class="credits-spend-kpis">
        <div class="credits-kpi">
          <span>实际消耗</span>
          <strong class="is-spend">{{ formatCredits(summary?.totalSpent ?? 0) }}</strong>
        </div>
        <div class="credits-kpi">
          <span>累计入账</span>
          <strong class="is-income">+{{ formatCredits(summary?.totalGranted ?? 0) }}</strong>
        </div>
        <div class="credits-kpi">
          <span>失败退还</span>
          <strong>{{ formatCredits(summary?.totalRefunded ?? 0) }}</strong>
        </div>
        <div class="credits-kpi">
          <span>账单笔数</span>
          <strong>{{ summary?.billCount ?? 0 }}</strong>
        </div>
      </div>

      <div class="credits-breakdown">
        <div class="credits-breakdown-bar" role="img" aria-label="按类别消费占比">
          <template v-if="hasPeriodSpend">
            <span
              v-for="seg in breakdownSegments"
              :key="seg.key"
              v-show="seg.percent > 0"
              class="credits-breakdown-fill"
              :class="`is-${seg.key}`"
              :style="{ width: `${Math.max(seg.percent, 2)}%` }"
              :title="`${seg.label}：${formatCredits(seg.amount)} 积分 (${seg.percent}%)`"
            ></span>
          </template>
          <span v-else class="credits-breakdown-empty"></span>
        </div>
        <ul class="credits-breakdown-legend">
          <li v-for="seg in breakdownSegments" :key="seg.key">
            <span class="credits-legend-dot" :class="`is-${seg.key}`" aria-hidden="true"></span>
            <span class="credits-legend-label">{{ seg.label }}</span>
            <strong class="credits-legend-val">{{ formatCredits(seg.amount) }}</strong>
            <small v-if="hasPeriodSpend">{{ seg.percent }}%</small>
          </li>
        </ul>
      </div>
    </section>
  </div>

  <!-- 展开式：当前冻结中任务明细 -->
  <section
    v-if="frozenExpanded && summary?.activeFrozenItems.length"
    class="credits-frozen-panel"
    aria-label="当前冻结中任务明细"
  >
    <header class="credits-frozen-panel-head">
      <span><Clock :size="13" aria-hidden="true" />以下任务正在后台执行或待核对，完成后自动结算，失败将全额退还至可用余额：</span>
    </header>
    <ul class="credits-frozen-list">
      <li v-for="item in summary.activeFrozenItems" :key="item.reservationId">
        <span class="credits-cat-icon" :class="`is-${item.businessType}`" aria-hidden="true">
          <Film v-if="item.businessType === 'video'" :size="13" />
          <ImageIcon v-else :size="13" />
        </span>
        <div class="credits-frozen-info">
          <div class="credits-frozen-title-row">
            <strong>{{ (item.jobType && JOB_TYPE_LABELS[item.jobType]) || (item.businessType === 'video' ? '视频生成' : '图片生成') }}</strong>
            <UiBadge v-if="item.jobStatus" :tone="item.jobStatus === 'review' ? 'gold' : 'neutral'">
              {{ JOB_STATUS_LABELS[item.jobStatus] || item.jobStatus }}
            </UiBadge>
            <UiBadge
              v-if="item.projectId"
              variant="chip"
              truncate
              :to="{ name: 'studio-storyboard', params: { projectId: item.projectId } }"
            >
              <template #leading><Clapperboard :size="11" aria-hidden="true" /></template>
              {{ item.projectName || '短剧项目' }}
            </UiBadge>
            <UiBadge
              v-else-if="item.canvasId"
              variant="chip"
              truncate
              :to="{ name: 'canvas-editor', params: { canvasId: item.canvasId } }"
            >
              <template #leading><LayoutDashboard :size="11" aria-hidden="true" /></template>
              {{ item.canvasName || '画布' }}
            </UiBadge>
          </div>
          <div class="credits-frozen-sub">
            <span>{{ item.modelName || item.modelId }}</span>
            <span v-if="formatRateSpec(item.rateSnapshot)">· {{ formatRateSpec(item.rateSnapshot) }}</span>
            <span>· {{ formatDateTime(item.createdAt) }}</span>
          </div>
        </div>
        <span class="credits-frozen-amount">冻结 {{ formatCredits(item.amount) }}</span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.credits-overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 0.95fr) minmax(0, 1.35fr);
  gap: 14px;
}

.credits-asset-card,
.credits-spend-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 15px 16px;
  border: 1px solid var(--border-subtle);
  border-radius: 9px;
  background: var(--color-canvas);
}

.credits-asset-card {
  background: linear-gradient(145deg, var(--gold-tint-subtle), var(--color-canvas) 64%);
  border-color: var(--gold-border-subtle);
}

.credits-asset-top,
.credits-spend-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.credits-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--color-muted);
}

.credits-multiplier-pill,
.credits-period-tag {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: var(--control-height-sm);
  padding: 0 12px;
  border-radius: var(--radius-control-sm);
  border: 1px solid var(--border-control);
  background: var(--surface-soft);
  font-size: 13px;
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
  color: var(--color-muted);
  font-variant-numeric: tabular-nums;
}

.credits-multiplier-pill.is-discount {
  border-color: var(--gold-border);
  background: var(--gold-tint);
  color: var(--color-gold-soft);
  font-weight: 500;
}

.credits-balance-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.credits-balance-hero {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.credits-balance-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.credits-balance-hero strong {
  font-size: 30px;
  font-weight: 700;
  letter-spacing: -0.02em;
  line-height: 1.1;
  color: var(--color-gold-soft);
  font-variant-numeric: tabular-nums;
}

.credits-balance-hero span {
  font-size: 12px;
  color: var(--color-muted);
}

.credits-balance-hero.is-neg strong {
  color: var(--color-error);
}

.credits-neg-warn {
  margin: -4px 0 0;
  font-size: 12px;
  color: var(--color-error);
}

.credits-asset-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--border-subtle);
}

.credits-frozen-summary {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--color-muted);
}

.credits-frozen-summary strong {
  color: var(--color-text);
  font-variant-numeric: tabular-nums;
}

.credits-frozen-summary strong.is-active {
  color: var(--color-gold-soft);
}

.credits-spend-kpis {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.credits-kpi {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.credits-kpi span {
  font-size: 11px;
  color: var(--color-muted);
}

.credits-kpi strong {
  font-size: 16px;
  font-weight: 600;
  color: var(--color-text);
  font-variant-numeric: tabular-nums;
}

.credits-kpi strong.is-spend {
  color: var(--color-error);
}

.credits-kpi strong.is-income {
  color: var(--color-success);
}

.credits-breakdown {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: auto;
}

.credits-breakdown-bar {
  display: flex;
  height: 7px;
  gap: 2px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--surface-hover);
}

.credits-breakdown-fill {
  height: 100%;
  transition: width 0.25s ease;
}

.credits-breakdown-fill.is-video {
  background: var(--color-gold);
}

.credits-breakdown-fill.is-image {
  background: #60a5fa;
}

.credits-breakdown-fill.is-text {
  background: #a78bfa;
}

.credits-breakdown-empty {
  width: 100%;
  height: 100%;
  background: var(--surface-soft);
}

.credits-breakdown-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 12px;
}

.credits-breakdown-legend li {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.credits-legend-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.credits-legend-dot.is-video { background: var(--color-gold); }
.credits-legend-dot.is-image { background: #60a5fa; }
.credits-legend-dot.is-text { background: #a78bfa; }

.credits-legend-label {
  color: var(--color-muted);
}

.credits-legend-val {
  color: var(--color-text);
  font-variant-numeric: tabular-nums;
}

.credits-breakdown-legend small {
  color: var(--color-muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.credits-frozen-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--gold-border-subtle);
  border-radius: 9px;
  background: var(--gold-tint-subtle);
}

.credits-frozen-panel-head {
  font-size: 12px;
  color: var(--color-gold-soft);
}

.credits-frozen-panel-head span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.credits-frozen-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.credits-frozen-list li {
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid var(--border-subtle);
  border-radius: 7px;
  background: var(--color-canvas);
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

.credits-frozen-info {
  min-width: 0;
}

.credits-frozen-title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12px;
}

.credits-frozen-sub {
  margin-top: 2px;
  font-size: 11px;
  color: var(--color-muted);
  font-variant-numeric: tabular-nums;
}

.credits-frozen-amount {
  font-size: 12px;
  font-weight: 600;
  color: var(--color-gold-soft);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

@media (max-width: 960px) {
  .credits-overview-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 640px) {
  .credits-spend-kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>

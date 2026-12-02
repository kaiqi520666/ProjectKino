<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, Clapperboard, Copy, ExternalLink, LayoutDashboard } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import { JOB_STATUS_LABELS, JOB_TYPE_LABELS, LEDGER_OP_LABELS } from '@/domain/labels'
import { formatCompactCount, formatCredits, formatDateTime, formatSignedCredits } from '@/lib/format'
import type { CreditBillItem, EnrichedCreditLedgerItem } from '../credits-api'
import {
  BILL_CATEGORY_LABELS,
  BILL_STATUS_LABELS,
  formatCreditReason,
} from '../credits-helpers'

export type CreditDetailPayload =
  | { kind: 'bill'; item: CreditBillItem }
  | { kind: 'ledger'; item: EnrichedCreditLedgerItem }

const props = defineProps<{
  detail: CreditDetailPayload | null
}>()

const open = defineModel<boolean>('open', { required: true })
const copiedJobId = ref(false)

const title = computed(() => {
  if (!props.detail) return '账单详情'
  return props.detail.kind === 'bill' ? '消费账单凭证' : '资金流水详情'
})

const currentItem = computed(() => props.detail?.item ?? null)

const sourceRoute = computed(() => {
  const item = currentItem.value
  if (!item) return null
  if (item.projectId) {
    return {
      label: item.projectName || '查看关联短剧项目',
      kind: 'project' as const,
      to: { name: 'studio-storyboard', params: { projectId: item.projectId } },
    }
  }
  if (item.canvasId) {
    return {
      label: item.canvasName || '查看关联画布',
      kind: 'canvas' as const,
      to: { name: 'canvas-editor', params: { canvasId: item.canvasId } },
    }
  }
  return null
})

const tokenBreakdown = computed(() => {
  const usage = currentItem.value?.tokenUsage
  if (!usage || typeof usage !== 'object') return null
  const input = Number(usage.inputTokens ?? usage.input_tokens ?? usage.prompt_tokens ?? 0)
  const cacheHit = Number(usage.cacheReadTokens ?? usage.cache_hit_tokens ?? usage.cache_read_tokens ?? 0)
  const output = Number(usage.outputTokens ?? usage.output_tokens ?? usage.completion_tokens ?? 0)
  const freshInput = Math.max(0, input - cacheHit)
  const multiplier = usage.usageMultiplier ?? usage.usage_multiplier
  return {
    input,
    freshInput,
    cacheHit,
    output,
    multiplier: multiplier !== undefined && multiplier !== null ? `${Number(multiplier).toFixed(2)}×` : null,
  }
})

const mediaRateBreakdown = computed(() => {
  const snap = currentItem.value?.rateSnapshot
  if (!snap || typeof snap !== 'object') return null
  const tier = typeof snap.tier === 'string' && snap.tier ? snap.tier.toUpperCase() : null
  const ruleKey = typeof snap.ruleKey === 'string' && snap.ruleKey && snap.ruleKey !== 'default' ? snap.ruleKey : null
  const duration = snap.durationSeconds !== undefined && snap.durationSeconds !== null ? Number(snap.durationSeconds) : null
  const unit = snap.unit === 'second' ? '秒' : snap.unit ? '次' : null
  const basePrice = snap.basePrice !== undefined && snap.basePrice !== null ? formatCredits(String(snap.basePrice)) : null
  const multiplier = snap.usageMultiplier !== undefined && snap.usageMultiplier !== null
    ? `${Number(snap.usageMultiplier).toFixed(2)}×`
    : null
  if (!tier && !ruleKey && !duration && !basePrice) return null
  return { tier, ruleKey, duration, unit, basePrice, multiplier }
})

async function copyJobId(jobId: string) {
  try {
    await navigator.clipboard.writeText(jobId)
    copiedJobId.value = true
    setTimeout(() => {
      copiedJobId.value = false
    }, 1800)
  } catch {
    // Ignore clipboard rejection in restricted contexts.
  }
}
</script>

<template>
  <UiDialog v-model:open="open" :title="title" size="wide">
    <div v-if="detail && currentItem" class="credit-detail">
      <!-- 顶部金额与状态摘要 -->
      <div class="credit-detail-hero">
        <div class="credit-detail-hero-main">
          <span
            v-if="detail.kind === 'bill'"
            class="credit-detail-badge"
            :class="`is-${detail.item.status}`"
          >
            {{ BILL_STATUS_LABELS[detail.item.status] }}
          </span>
          <span v-else class="credit-detail-badge is-ledger">
            {{ LEDGER_OP_LABELS[detail.item.operation] || detail.item.operation }}
          </span>
          <h3>{{ detail.kind === 'bill' ? detail.item.title : (formatCreditReason(detail.item.reason) || '积分流水') }}</h3>
          <p class="credit-detail-time">{{ formatDateTime(currentItem.createdAt) }}</p>
        </div>
        <div class="credit-detail-amount-box">
          <template v-if="detail.kind === 'bill'">
            <span
              v-if="detail.item.status === 'refunded'"
              class="credit-detail-amount-strike"
            >
              -{{ formatCredits(detail.item.originalAmount) }}
            </span>
            <strong
              class="credit-detail-amount"
              :class="`is-${detail.item.status}`"
            >
              {{ detail.item.status === 'refunded' ? '0' : formatSignedCredits(detail.item.amount) }}
            </strong>
            <span class="credit-detail-amount-sub">
              {{ detail.item.status === 'frozen' ? '任务冻结中' : detail.item.status === 'refunded' ? '失败已全额退还' : '积分变动' }}
            </span>
          </template>
          <template v-else>
            <strong
              class="credit-detail-amount"
              :class="Number(detail.item.balanceChange) > 0 ? 'is-credited' : Number(detail.item.balanceChange) < 0 ? 'is-charged' : ''"
            >
              {{ detail.item.operation === 'settle' ? `冻结 ${formatSignedCredits(detail.item.frozenChange)}` : formatSignedCredits(detail.item.balanceChange) }}
            </strong>
            <span class="credit-detail-amount-sub">
              可用余额 {{ formatCredits(detail.item.balanceBefore) }} → {{ formatCredits(detail.item.balanceAfter) }}
            </span>
          </template>
        </div>
      </div>

      <!-- 基础溯源信息 -->
      <dl class="credit-detail-grid">
        <div v-if="detail.kind === 'bill'">
          <dt>消费分类</dt>
          <dd>{{ BILL_CATEGORY_LABELS[detail.item.category] }}</dd>
        </div>
        <div v-if="currentItem.modelName || currentItem.modelId">
          <dt>使用模型</dt>
          <dd>
            <strong>{{ currentItem.modelName || currentItem.modelId }}</strong>
          </dd>
        </div>
        <div v-if="currentItem.jobType">
          <dt>关联任务</dt>
          <dd>
            {{ JOB_TYPE_LABELS[currentItem.jobType] || currentItem.jobType }}
            <span v-if="currentItem.jobStatus" class="credit-detail-inline-tag">
              {{ JOB_STATUS_LABELS[currentItem.jobStatus] || currentItem.jobStatus }}
            </span>
          </dd>
        </div>
        <div v-if="sourceRoute">
          <dt>创作来源</dt>
          <dd>
            <RouterLink :to="sourceRoute.to" class="credit-detail-link" @click="open = false">
              <Clapperboard v-if="sourceRoute.kind === 'project'" :size="13" aria-hidden="true" />
              <LayoutDashboard v-else :size="13" aria-hidden="true" />
              <span>{{ sourceRoute.label }}</span>
              <ExternalLink :size="12" aria-hidden="true" />
            </RouterLink>
          </dd>
        </div>
        <div v-if="currentItem.jobId" class="is-full">
          <dt>任务单号</dt>
          <dd class="credit-detail-copy-row">
            <code>{{ currentItem.jobId }}</code>
            <button type="button" class="credit-detail-copy-btn" @click="copyJobId(currentItem.jobId)">
              <Check v-if="copiedJobId" :size="12" aria-hidden="true" />
              <Copy v-else :size="12" aria-hidden="true" />
              {{ copiedJobId ? '已复制' : '复制' }}
            </button>
          </dd>
        </div>
        <div class="is-full">
          <dt>账务说明</dt>
          <dd>{{ formatCreditReason(currentItem.reason) || '-' }}</dd>
        </div>
      </dl>

      <!-- LLM Token 拆解 -->
      <section v-if="tokenBreakdown" class="credit-detail-section">
        <h4>Token 计费拆解</h4>
        <div class="credit-detail-metrics">
          <div class="credit-detail-metric">
            <span>总输入 Token</span>
            <strong>{{ formatCompactCount(tokenBreakdown.input) }}</strong>
            <small>新输入 {{ formatCompactCount(tokenBreakdown.freshInput) }} · 缓存命中 {{ formatCompactCount(tokenBreakdown.cacheHit) }}</small>
          </div>
          <div class="credit-detail-metric">
            <span>输出 Token</span>
            <strong>{{ formatCompactCount(tokenBreakdown.output) }}</strong>
          </div>
          <div v-if="tokenBreakdown.multiplier" class="credit-detail-metric">
            <span>计费倍率</span>
            <strong>{{ tokenBreakdown.multiplier }}</strong>
          </div>
        </div>
      </section>

      <!-- 媒体单价快照 -->
      <section v-if="mediaRateBreakdown" class="credit-detail-section">
        <h4>计费规格快照</h4>
        <div class="credit-detail-metrics">
          <div v-if="mediaRateBreakdown.tier || mediaRateBreakdown.ruleKey" class="credit-detail-metric">
            <span>规格档位</span>
            <strong>{{ mediaRateBreakdown.tier || mediaRateBreakdown.ruleKey }}</strong>
          </div>
          <div v-if="mediaRateBreakdown.duration" class="credit-detail-metric">
            <span>视频时长</span>
            <strong>{{ mediaRateBreakdown.duration }} 秒</strong>
          </div>
          <div v-if="mediaRateBreakdown.basePrice" class="credit-detail-metric">
            <span>基准单价</span>
            <strong>{{ mediaRateBreakdown.basePrice }} 积分 / {{ mediaRateBreakdown.unit || '次' }}</strong>
          </div>
          <div v-if="mediaRateBreakdown.multiplier" class="credit-detail-metric">
            <span>计费倍率</span>
            <strong>{{ mediaRateBreakdown.multiplier }}</strong>
          </div>
        </div>
      </section>

      <!-- 资金轨迹 -->
      <section v-if="detail.kind === 'bill' && detail.item.timeline.length" class="credit-detail-section">
        <h4>资金变动轨迹</h4>
        <ol class="credit-detail-timeline">
          <li v-for="(ev, idx) in detail.item.timeline" :key="`${ev.operation}-${ev.createdAt}-${idx}`">
            <span class="credit-timeline-dot" :class="`is-${ev.operation}`" aria-hidden="true"></span>
            <div class="credit-timeline-body">
              <div class="credit-timeline-head">
                <strong>{{ LEDGER_OP_LABELS[ev.operation] || ev.operation }}</strong>
                <span class="credit-timeline-time">{{ formatDateTime(ev.createdAt) }}</span>
              </div>
              <p>{{ formatCreditReason(ev.reason) }}</p>
              <div class="credit-timeline-deltas">
                <span>可用 {{ formatSignedCredits(ev.balanceChange) }}</span>
                <span v-if="Number(ev.frozenChange) !== 0">冻结 {{ formatSignedCredits(ev.frozenChange) }}</span>
              </div>
            </div>
          </li>
        </ol>
      </section>

      <section v-else-if="detail.kind === 'ledger'" class="credit-detail-section">
        <h4>余额变动快照</h4>
        <div class="credit-detail-metrics">
          <div class="credit-detail-metric">
            <span>可用余额</span>
            <strong>{{ formatCredits(detail.item.balanceBefore) }} → {{ formatCredits(detail.item.balanceAfter) }}</strong>
            <small>变动 {{ formatSignedCredits(detail.item.balanceChange) }}</small>
          </div>
          <div class="credit-detail-metric">
            <span>冻结额度</span>
            <strong>{{ formatCredits(detail.item.frozenBefore) }} → {{ formatCredits(detail.item.frozenAfter) }}</strong>
            <small>变动 {{ formatSignedCredits(detail.item.frozenChange) }}</small>
          </div>
        </div>
      </section>
    </div>

    <template #footer>
      <UiButton variant="outline" size="sm" @click="open = false">关闭</UiButton>
    </template>
  </UiDialog>
</template>

<style scoped src="./credit-detail-dialog.css"></style>

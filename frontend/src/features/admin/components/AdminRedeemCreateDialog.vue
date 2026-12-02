<script setup lang="ts">
import { ref, watch } from 'vue'
import { Check, Copy, Download, Plus } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import {
  createAdminRedeemBatch,
  type AdminRedeemBatchCreateResult,
} from '@/features/admin/api'
import { extractErrorMessage, formatCredits } from '@/features/admin/format'
import { escapeCsvCell } from '@/lib/csv'
import { useUiStore } from '@/stores/ui'

const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  creditTiers: number[]
}>()

const emit = defineEmits<{
  created: []
}>()

const ui = useUiStore()
const creating = ref(false)
const generatedResult = ref<AdminRedeemBatchCreateResult | null>(null)
const copiedBatch = ref(false)
const createForm = ref({
  credits: 100,
  count: '20',
  batchName: '',
  maxUses: '1',
  expiresAtLocal: '',
})

watch(
  () => props.creditTiers,
  (tiers) => {
    if (tiers.length && !tiers.includes(createForm.value.credits)) {
      createForm.value.credits = tiers[0] ?? 100
    }
  },
  { immediate: true },
)

watch(open, (isOpen) => {
  if (isOpen) {
    generatedResult.value = null
    copiedBatch.value = false
  }
})

async function submitCreateBatch() {
  const creditsNum = createForm.value.credits
  if (!props.creditTiers.includes(creditsNum)) {
    ui.notify('请选择有效的面额档位', 'error')
    return
  }
  const countNum = Math.round(Number(createForm.value.count))
  if (!Number.isFinite(countNum) || countNum < 1 || countNum > 500) {
    ui.notify('生成数量需在 1–500 之间', 'error')
    return
  }
  const maxUsesNum = Math.max(1, Math.round(Number(createForm.value.maxUses) || 1))
  let expiresIso: string | null = null
  if (createForm.value.expiresAtLocal.trim()) {
    const dt = new Date(createForm.value.expiresAtLocal)
    if (Number.isNaN(dt.getTime())) {
      ui.notify('过期时间格式无效', 'error')
      return
    }
    expiresIso = dt.toISOString()
  }

  creating.value = true
  try {
    const res = await createAdminRedeemBatch({
      credits: String(creditsNum),
      count: countNum,
      batchName: createForm.value.batchName.trim(),
      maxUses: maxUsesNum,
      expiresAt: expiresIso,
    })
    generatedResult.value = res
    ui.notify(`已生成 ${res.count} 个兑换码`, 'success')
    emit('created')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '生成兑换码失败'), 'error')
  } finally {
    creating.value = false
  }
}

async function copyAllGenerated() {
  if (!generatedResult.value) return
  try {
    await navigator.clipboard.writeText(generatedResult.value.codes.join('\n'))
    copiedBatch.value = true
    ui.notify(`已复制 ${generatedResult.value.codes.length} 个兑换码`, 'success')
    setTimeout(() => {
      copiedBatch.value = false
    }, 1800)
  } catch {
    ui.notify('复制失败', 'error')
  }
}

function downloadGenerated(format: 'txt' | 'csv') {
  if (!generatedResult.value) return
  const { codes, credits, batchName } = generatedResult.value
  const stamp = new Date().toISOString().slice(0, 10)
  let content = ''
  let mime = 'text/plain;charset=utf-8;'
  if (format === 'txt') {
    content = codes.join('\n')
  } else {
    mime = 'text/csv;charset=utf-8;'
    const header = ['兑换码', '面额积分', '批次'].map(escapeCsvCell).join(',')
    const rows = codes.map((c) =>
      [c, formatCredits(credits), batchName || ''].map(escapeCsvCell).join(','),
    )
    content = `\uFEFF${header}\n${rows.join('\n')}`
  }
  const blob = new Blob([content], { type: mime })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `redeem-${formatCredits(credits)}积分-${stamp}.${format}`
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(url)
}
</script>

<template>
  <UiDialog v-model:open="open" :title="generatedResult ? '生成结果' : '批量生成兑换码'" size="wide">
    <form v-if="!generatedResult" class="redeem-create-form" @submit.prevent="submitCreateBatch">
      <div class="redeem-tier-field">
        <span class="ui-label">面额积分</span>
        <div class="redeem-tier-grid" role="radiogroup" aria-label="面额积分">
          <button
            v-for="tier in creditTiers"
            :key="tier"
            type="button"
            role="radio"
            :aria-checked="createForm.credits === tier"
            class="redeem-tier-option"
            :class="{ 'is-selected': createForm.credits === tier }"
            @click="createForm.credits = tier"
          >
            <strong class="admin-mono">{{ tier }}</strong>
            <span>积分</span>
          </button>
        </div>
      </div>

      <div class="redeem-create-grid">
        <UiInput
          v-model="createForm.count"
          type="number"
          label="生成数量（1–500）"
          placeholder="20"
          required
        />
        <UiInput
          v-model="createForm.batchName"
          label="批次备注（可选）"
          placeholder="例如 链动小铺-500积分"
        />
        <UiInput
          v-model="createForm.maxUses"
          type="number"
          label="单码可用次数"
          placeholder="1"
          required
        />
        <UiInput
          id="redeem-expires-input"
          v-model="createForm.expiresAtLocal"
          type="datetime-local"
          label="过期时间（可选）"
        />
      </div>

      <div class="redeem-dialog-foot">
        <UiButton type="button" variant="outline" size="sm" :disabled="creating" @click="open = false">
          取消
        </UiButton>
        <UiButton type="submit" variant="primary" size="sm" :loading="creating">
          <template #leading><Plus :size="14" aria-hidden="true" /></template>
          立即生成
        </UiButton>
      </div>
    </form>

    <div v-else class="redeem-result-box">
      <div class="redeem-result-meta">
        <span>数量：<strong>{{ generatedResult.count }}</strong></span>
        <span>面额：<strong class="is-gold">+{{ formatCredits(generatedResult.credits) }} 积分</strong></span>
        <span v-if="generatedResult.batchName">批次：<strong>{{ generatedResult.batchName }}</strong></span>
      </div>

      <textarea
        class="redeem-result-textarea admin-mono"
        readonly
        :rows="Math.min(14, Math.max(6, generatedResult.codes.length))"
        :value="generatedResult.codes.join('\n')"
      ></textarea>

      <div class="redeem-dialog-foot is-split">
        <div class="redeem-export-group">
          <UiButton variant="primary" size="sm" @click="copyAllGenerated">
            <template #leading>
              <Check v-if="copiedBatch" :size="13" aria-hidden="true" />
              <Copy v-else :size="13" aria-hidden="true" />
            </template>
            {{ copiedBatch ? '已复制' : '复制全部' }}
          </UiButton>
          <UiButton variant="outline" size="sm" @click="downloadGenerated('txt')">
            <template #leading><Download :size="13" aria-hidden="true" /></template>
            导出 TXT
          </UiButton>
          <UiButton variant="outline" size="sm" @click="downloadGenerated('csv')">
            <template #leading><Download :size="13" aria-hidden="true" /></template>
            导出 CSV
          </UiButton>
        </div>
        <div class="redeem-export-group">
          <UiButton variant="ghost" size="sm" @click="generatedResult = null">
            继续生成
          </UiButton>
          <UiButton variant="outline" size="sm" @click="open = false">
            完成
          </UiButton>
        </div>
      </div>
    </div>
  </UiDialog>
</template>

<style scoped>
.is-gold { color: var(--color-gold-soft); }
.redeem-create-form { display: flex; flex-direction: column; gap: 18px; }
.redeem-tier-field { display: flex; flex-direction: column; gap: 8px; }
.redeem-tier-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.redeem-tier-option {
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 4px;
  height: var(--control-height-md);
  padding: 0 10px;
  border: 1px solid var(--border-control);
  border-radius: var(--radius-control-sm);
  background: var(--color-canvas);
  color: var(--color-text);
  cursor: pointer;
  transition: border-color 0.14s ease, background-color 0.14s ease, color 0.14s ease;
}
.redeem-tier-option strong { font-size: 14px; font-weight: 600; }
.redeem-tier-option span { font-size: 12px; color: var(--color-muted); }
.redeem-tier-option:hover { border-color: var(--gold-border); background: var(--gold-tint-subtle); }
.redeem-tier-option.is-selected { border-color: var(--color-gold-soft); background: var(--gold-tint-strong); color: var(--color-gold-soft); }
.redeem-tier-option.is-selected span { color: var(--color-gold-soft); }
.redeem-create-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.redeem-result-box { display: flex; flex-direction: column; gap: 14px; }
.redeem-result-meta { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; font-size: 13px; color: var(--color-muted); }
.redeem-result-meta strong { color: var(--color-text); }
.redeem-result-textarea {
  width: 100%;
  padding: 12px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: var(--color-canvas);
  color: var(--color-text);
  font-size: 13px;
  line-height: 1.65;
  resize: vertical;
  outline: none;
}
.redeem-dialog-foot { display: flex; align-items: center; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
.redeem-dialog-foot.is-split { justify-content: space-between; }
.redeem-export-group { display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; }
@media (max-width: 640px) {
  .redeem-tier-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .redeem-create-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>

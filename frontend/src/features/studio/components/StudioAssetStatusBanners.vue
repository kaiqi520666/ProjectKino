<script setup lang="ts">
import {
  AlertCircle,
  Bookmark,
  CheckCircle2,
  Clock,
  Loader2,
  RefreshCw,
  Sparkles,
  X,
} from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import type { AssetBatchPhase, ImageBatchMeta } from '../composables/useAssetImageBatch'
import type { BatchSummaryView } from '../composables/useBatchJobTracker'

export interface AssetExtractBannerJob {
  mode: 'full' | 'incremental'
  stepLabel: string
  progress: number
  errorMessage?: string | null
}

defineProps<{
  extractRunning: boolean
  extractFailed: boolean
  extractBusy: boolean
  activeExtractJob: AssetExtractBannerJob | null
  extractElapsedLabel: string
  selectMode: boolean
  checkedCount: number
  checkedCollectableCount: number
  batchCollecting: boolean
  batchSummary: BatchSummaryView<ImageBatchMeta> | null
  batchPhase: AssetBatchPhase
  pendingVariantWaveCount: number
  batchSubmitting: boolean
}>()

defineEmits<{
  'retry-extract': [mode: 'full' | 'incremental']
  'dismiss-extract-error': []
  'clear-selection': []
  'collect-selected': []
  'batch-from-selection': []
  'cancel-pending-wave': []
  'retry-failed-batch': []
  'dismiss-batch-banner': []
}>()
</script>

<template>
  <div v-if="extractRunning && activeExtractJob" class="assets-extract-bar" role="status" aria-live="polite">
    <div class="assets-extract-bar-main">
      <div class="assets-extract-bar-left">
        <Loader2 class="is-spin assets-extract-spinner" :size="15" aria-hidden="true" />
        <strong class="assets-extract-title">
          {{ activeExtractJob.mode === 'incremental' ? '正在增量识别新增资产' : '正在识别项目资产' }}
        </strong>
        <span class="assets-extract-sep" aria-hidden="true">·</span>
        <span class="assets-extract-step">{{ activeExtractJob.stepLabel }}</span>
      </div>
      <div class="assets-extract-bar-right">
        <span class="assets-extract-pct">{{ activeExtractJob.progress }}%</span>
        <span class="assets-extract-timer">
          <Clock :size="13" aria-hidden="true" />
          {{ extractElapsedLabel }}
        </span>
      </div>
    </div>
    <div class="assets-extract-track" aria-hidden="true">
      <div class="assets-extract-fill" :style="{ width: `${Math.max(5, Math.min(100, activeExtractJob.progress))}%` }" />
    </div>
  </div>

  <div v-else-if="extractFailed && activeExtractJob" class="assets-extract-error" role="alert">
    <div class="assets-extract-error-body">
      <AlertCircle class="assets-extract-error-icon" :size="16" aria-hidden="true" />
      <div class="assets-extract-error-text">
        <strong>资产识别未能完成</strong>
        <span>{{ activeExtractJob.errorMessage || '后台识别中断，请重新发起。' }}</span>
      </div>
    </div>
    <div class="assets-extract-error-actions">
      <UiButton variant="outline" size="sm" :disabled="extractBusy" @click="$emit('retry-extract', activeExtractJob.mode)">
        <template #leading><RefreshCw :size="14" aria-hidden="true" /></template>重新识别
      </UiButton>
      <button
        type="button"
        class="studio-batch-close"
        aria-label="关闭失败提示"
        @click="$emit('dismiss-extract-error')"
      >
        <X :size="14" aria-hidden="true" />
      </button>
    </div>
  </div>

  <div v-if="selectMode" class="studio-select-bar">
    <span class="studio-select-bar-text">
      已勾选 <strong>{{ checkedCount }}</strong> 项资产（可在不同分类间连续勾选）
    </span>
    <div class="studio-select-bar-actions">
      <UiButton variant="ghost" size="sm" :disabled="!checkedCount || batchCollecting" @click="$emit('clear-selection')">
        清空勾选
      </UiButton>
      <UiButton
        variant="outline"
        size="sm"
        :loading="batchCollecting"
        :disabled="!checkedCollectableCount || batchCollecting"
        @click="$emit('collect-selected')"
      >
        <template v-if="!batchCollecting" #leading><Bookmark :size="14" aria-hidden="true" /></template>
        加入素材库 ({{ checkedCollectableCount }})
      </UiButton>
      <UiButton variant="primary" size="sm" :disabled="!checkedCount || batchCollecting" @click="$emit('batch-from-selection')">
        <template #leading><Sparkles :size="14" aria-hidden="true" /></template>
        生成 / 重绘已选 ({{ checkedCount }})
      </UiButton>
    </div>
  </div>

  <div v-if="batchSummary?.visible" class="studio-batch-banner" :class="{ 'is-done': batchSummary.finished }">
    <div class="studio-batch-banner-head">
      <span class="studio-batch-banner-title">
        <Loader2 v-if="!batchSummary.finished" class="is-spin" :size="15" aria-hidden="true" />
        <CheckCircle2 v-else-if="batchSummary.failed === 0" :size="15" aria-hidden="true" />
        <AlertCircle v-else :size="15" aria-hidden="true" />
        <template v-if="!batchSummary.finished">
          <template v-if="batchPhase === 'phase1-roots'">
            第 1/2 阶段 · 主图生成中：已完成 {{ batchSummary.succeeded }} / {{ batchSummary.total }}
            <template v-if="pendingVariantWaveCount > 0">（完成后自动垫图生 {{ pendingVariantWaveCount }} 张变体）</template>
          </template>
          <template v-else-if="batchPhase === 'phase2-variants'">
            第 2/2 阶段 · 变体垫图生成中：已完成 {{ batchSummary.succeeded }} / {{ batchSummary.total }}
          </template>
          <template v-else>
            后台批量生图中：已完成 {{ batchSummary.succeeded }} / {{ batchSummary.total }}
          </template>
          <template v-if="batchSummary.running"> · 进行中 {{ batchSummary.running }}</template>
          <template v-if="batchSummary.failed"> · 失败 {{ batchSummary.failed }}</template>
        </template>
        <template v-else>
          批量生图已完成：成功 {{ batchSummary.succeeded }} 张<template v-if="batchSummary.failed"> · 失败 {{ batchSummary.failed }} 张（已退还积分）</template>
        </template>
      </span>
      <div class="studio-batch-banner-actions">
        <UiButton
          v-if="!batchSummary.finished && pendingVariantWaveCount > 0"
          variant="ghost"
          size="sm"
          @click="$emit('cancel-pending-wave')"
        >
          取消后续变体 ({{ pendingVariantWaveCount }})
        </UiButton>
        <UiButton
          v-if="batchSummary.finished && batchSummary.failedIds.length"
          variant="outline"
          size="sm"
          :loading="batchSubmitting"
          @click="$emit('retry-failed-batch')"
        >
          <template #leading><RefreshCw :size="13" aria-hidden="true" /></template>
          重试失败项 ({{ batchSummary.failedIds.length }})
        </UiButton>
        <button
          v-if="batchSummary.finished"
          type="button"
          class="studio-batch-close"
          aria-label="关闭批量进度提示"
          @click="$emit('dismiss-batch-banner')"
        >
          <X :size="14" aria-hidden="true" />
        </button>
      </div>
    </div>
    <div class="studio-batch-track" role="progressbar" :aria-valuenow="batchSummary.percent" aria-valuemin="0" aria-valuemax="100">
      <div class="studio-batch-fill" :style="{ width: `${Math.max(6, batchSummary.percent)}%` }"></div>
    </div>
  </div>
</template>

<style scoped>
.assets-extract-bar {
  position: relative;
  overflow: hidden;
  margin-bottom: 12px;
  border: 1px solid var(--gold-border-subtle);
  border-radius: 8px;
  background: linear-gradient(90deg, var(--gold-tint), var(--surface-ghost) 55%, var(--surface-ghost));
}
.assets-extract-bar-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
  padding: 10px 14px;
}
.assets-extract-bar-left { display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1 1 260px; }
.assets-extract-spinner { flex-shrink: 0; color: var(--color-gold-soft); }
.assets-extract-title { flex-shrink: 0; color: var(--color-gold-soft); font-size: 13px; font-weight: 600; }
.assets-extract-sep { flex-shrink: 0; color: var(--color-muted); }
.assets-extract-step { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--color-text); font-size: 13px; }
.assets-extract-bar-right { display: flex; flex-shrink: 0; align-items: center; gap: 10px; font-size: 12px; font-variant-numeric: tabular-nums; }
.assets-extract-pct { color: var(--color-text); font-weight: 600; }
.assets-extract-timer { display: inline-flex; align-items: center; gap: 4px; color: var(--color-muted); }
.assets-extract-track { height: 2px; background: var(--surface-hover); }
.assets-extract-fill { height: 100%; background: linear-gradient(90deg, var(--color-gold), #ffe09a); transition: width .35s ease; }
.assets-extract-error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 14px;
  margin-bottom: 12px;
  padding: 10px 14px;
  border: 1px solid var(--error-border);
  border-radius: 8px;
  background: var(--error-tint);
}
.assets-extract-error-body { display: flex; align-items: flex-start; gap: 10px; min-width: 0; flex: 1 1 260px; }
.assets-extract-error-icon { flex-shrink: 0; margin-top: 2px; color: var(--color-error); }
.assets-extract-error-text { display: grid; gap: 2px; min-width: 0; }
.assets-extract-error-text strong { color: var(--color-error); font-size: 13px; font-weight: 600; }
.assets-extract-error-text span { color: var(--color-text); font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }
.assets-extract-error-actions { display: flex; flex-shrink: 0; align-items: center; gap: 8px; }
.studio-select-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
  padding: 8px 12px;
  border: 1px solid var(--gold-border);
  border-radius: 8px;
  background: var(--gold-tint);
}
.studio-select-bar-text { font-size: 13px; color: var(--color-text); }
.studio-select-bar-text strong { color: var(--color-gold-soft); }
.studio-select-bar-actions { display: flex; align-items: center; gap: 8px; }
.studio-batch-banner {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 12px;
  padding: 10px 12px;
  border: 1px solid var(--gold-border-subtle);
  border-radius: 8px;
  background: var(--color-surface);
}
.studio-batch-banner.is-done {
  border-color: var(--border-subtle);
}
.studio-batch-banner-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.studio-batch-banner-title {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  color: var(--color-gold-soft);
}
.studio-batch-banner.is-done .studio-batch-banner-title { color: var(--color-text); }
.studio-batch-banner-actions { display: flex; align-items: center; gap: 8px; }
.studio-batch-close {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 6px;
  color: var(--color-muted);
  cursor: pointer;
}
.studio-batch-close:hover { background: var(--surface-hover); color: var(--color-text); }
.studio-batch-track {
  height: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--surface-active);
}
.studio-batch-fill {
  height: 100%;
  border-radius: inherit;
  background: var(--color-gold);
  transition: width .35s ease;
}
.is-spin { animation: spin 1s linear infinite; }
@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
</style>

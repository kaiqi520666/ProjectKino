<script setup lang="ts">
import { watch } from 'vue'
import { storeToRefs } from 'pinia'
import { RefreshCw } from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import { formatCredits } from '@/lib/format'
import { useModelCatalogStore } from '@/stores/modelCatalog'
import { useUiStore } from '@/stores/ui'

const open = defineModel<boolean>('open', { default: false })
const ui = useUiStore()
const modelCatalogStore = useModelCatalogStore()
const {
  catalog,
  loading: catalogLoading,
  error: catalogError,
} = storeToRefs(modelCatalogStore)
const { refresh: refreshCatalog } = modelCatalogStore

const textPriceColumns: DataTableColumn[] = [
  { key: 'displayName', label: '模型', width: '260px' },
  { key: 'input', label: '输入（积分/百万 Token）', align: 'right' },
  { key: 'cached', label: '缓存命中（积分/百万 Token）', align: 'right' },
  { key: 'output', label: '输出（积分/百万 Token）', align: 'right' },
]

const imagePriceColumns: DataTableColumn[] = [
  { key: 'displayName', label: '模型', width: '260px' },
  { key: 'prices', label: '各分辨率档位单价（积分/张）' },
]

const videoPriceColumns: DataTableColumn[] = [
  { key: 'category', label: '系列', width: '132px' },
  { key: 'displayName', label: '模型', width: '250px' },
  { key: 'spec', label: '分辨率 / 时长', width: '180px' },
  { key: 'prices', label: '计费方式与价格' },
]

async function loadPrices() {
  const data = await refreshCatalog()
  if (!data && catalogError.value) {
    ui.notify(catalogError.value, 'error')
  }
}

watch(open, (visible) => {
  if (visible) void loadPrices()
})
</script>

<template>
  <UiDialog v-model:open="open" size="landscape" title="模型价格表">
    <div class="ws-live-panel">
      <div class="ws-live-bar ws-live-bar--end">
        <UiButton variant="secondary" size="sm" :disabled="catalogLoading" @click="loadPrices">
          <template #leading><RefreshCw :size="13" :class="{ 'ui-spin': catalogLoading }" aria-hidden="true" /></template>
          刷新价格
        </UiButton>
      </div>
      <div v-if="catalogLoading && !catalog" class="ws-live-empty">正在加载最新模型价格...</div>
      <div v-else-if="catalog" class="ws-price-sections">
        <div class="ws-price-group">
          <h4>文本模型（按真实 Token 后扣）</h4>
          <UiDataTable
            :columns="textPriceColumns"
            :rows="catalog.text"
            row-key="id"
            :loading="catalogLoading"
            empty-text="暂无可用文本模型"
          >
            <template #cell-displayName="{ row }">
              <div class="ws-model-cell">
                <strong>{{ row.displayName }}</strong>
                <UiBadge v-if="row.isDefault" tone="gold">默认</UiBadge>
              </div>
            </template>
            <template #cell-input="{ row }">
              <span class="ws-mono">{{ formatCredits(row.textPrice?.inputPricePerMillion) }}</span>
            </template>
            <template #cell-cached="{ row }">
              <span class="ws-mono">{{ formatCredits(row.textPrice?.cachedInputPricePerMillion) }}</span>
            </template>
            <template #cell-output="{ row }">
              <span class="ws-mono">{{ formatCredits(row.textPrice?.outputPricePerMillion) }}</span>
            </template>
          </UiDataTable>
        </div>

        <div class="ws-price-group">
          <h4>生图模型（预冻结，失败自动退还）</h4>
          <UiDataTable
            :columns="imagePriceColumns"
            :rows="catalog.image"
            row-key="id"
            :loading="catalogLoading"
            empty-text="暂无可用生图模型"
          >
            <template #cell-displayName="{ row }">
              <div class="ws-model-cell">
                <strong>{{ row.displayName }}</strong>
                <UiBadge v-if="row.isDefault" tone="gold">默认</UiBadge>
              </div>
            </template>
            <template #cell-prices="{ row }">
              <div class="ws-chip-row">
                <UiBadge v-for="p in row.imagePrices" :key="p.tier" variant="chip">
                  {{ p.tier.toUpperCase() }}: {{ formatCredits(p.creditPrice) }}
                </UiBadge>
              </div>
            </template>
          </UiDataTable>
        </div>

        <div class="ws-price-group">
          <h4>生视频模型（预冻结，失败自动退还）</h4>
          <UiDataTable
            :columns="videoPriceColumns"
            :rows="catalog.video"
            row-key="id"
            :loading="catalogLoading"
            empty-text="暂无可用生视频模型"
          >
            <template #cell-category="{ row }">
              <UiBadge v-if="row.category" tone="neutral">{{ row.category }}</UiBadge>
              <span v-else class="ws-muted">-</span>
            </template>
            <template #cell-displayName="{ row }">
              <div class="ws-model-cell">
                <strong>{{ row.displayName }}</strong>
                <UiBadge v-if="row.isDefault" tone="gold">默认</UiBadge>
              </div>
            </template>
            <template #cell-spec="{ row }">
              <span class="ws-mono">
                {{ Array.isArray(row.capabilities?.resolutions) ? row.capabilities.resolutions.join('/') : '720p' }}
                · {{ row.capabilities?.minDuration ?? 4 }}–{{ row.capabilities?.maxDuration ?? 15 }}s
              </span>
            </template>
            <template #cell-prices="{ row }">
              <div class="ws-video-price-list">
                <span v-for="p in row.videoPrices" :key="p.ruleKey" class="ws-video-price-item">
                  <UiBadge :tone="p.unit === 'second' ? 'info' : 'gold'">
                    {{ p.unit === 'second' ? '按秒' : '按条' }}
                  </UiBadge>
                  <span class="ws-mono">{{ formatCredits(p.creditPrice) }} 积分 / {{ p.unit === 'second' ? '秒' : '条' }}</span>
                </span>
              </div>
            </template>
          </UiDataTable>
        </div>
      </div>
    </div>
  </UiDialog>
</template>

<style scoped>
.ws-live-panel { display: flex; flex-direction: column; gap: 14px; }
.ws-live-bar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.ws-live-bar--end { justify-content: flex-end; }
.ws-live-empty { padding: 32px 16px; text-align: center; color: var(--color-muted); font-size: 13px; }
.ws-price-sections { display: flex; flex-direction: column; gap: 16px; }
.ws-price-group h4 { margin: 0 0 8px; font-size: 13px; color: var(--color-gold-soft); font-weight: 600; }
.ws-model-cell { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.ws-chip-row { display: inline-flex; align-items: center; gap: 6px; flex-wrap: nowrap; }
.ws-video-price-list { display: inline-flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.ws-video-price-item { display: inline-flex; align-items: center; gap: 8px; white-space: nowrap; }
.ws-mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.ws-muted { color: var(--color-muted); }
</style>

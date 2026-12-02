<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, Copy, RefreshCw } from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiSegmented, { type UiSegmentedOption } from '@/components/ui/UiSegmented.vue'
import type { PublicApiModelItem } from '../api'
import { formatCreditNumber, readNumberCap, readStringArray } from '../docs-markdown'

const props = defineProps<{
  imageModels: PublicApiModelItem[]
  videoModels: PublicApiModelItem[]
  loading: boolean
  loadError: string
  copiedKey: string
}>()

const emit = defineEmits<{
  refresh: []
  copy: [key: string, text: string, successLabel: string]
}>()

const selectedVideoCategory = ref('all')

const videoCategoryOptions = computed<UiSegmentedOption[]>(() => {
  const counts = new Map<string, number>()
  for (const model of props.videoModels) {
    const key = model.category.trim() || '其他'
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  if (counts.size <= 1) return []
  return [
    { value: 'all', label: '全部', count: props.videoModels.length },
    ...Array.from(counts.entries()).map(([label, count]) => ({ value: label, label, count })),
  ]
})

watch(videoCategoryOptions, (options) => {
  if (selectedVideoCategory.value !== 'all' && !options.some((opt) => opt.value === selectedVideoCategory.value)) {
    selectedVideoCategory.value = 'all'
  }
})

const filteredVideoModels = computed<PublicApiModelItem[]>(() => {
  if (selectedVideoCategory.value === 'all') return props.videoModels
  return props.videoModels.filter(
    (model) => (model.category.trim() || '其他') === selectedVideoCategory.value,
  )
})

const imageModelColumns: DataTableColumn[] = [
  { key: 'model', label: '模型', width: '236px' },
  { key: 'ratios', label: '支持比例' },
  { key: 'maxRefs', label: '参考图', width: '88px', align: 'center' },
  { key: 'price', label: '档位单价（积分/张）', width: '312px' },
]

const videoModelColumns: DataTableColumn[] = [
  { key: 'model', label: '模型', width: '256px' },
  { key: 'category', label: '系列', width: '146px' },
  { key: 'spec', label: '分辨率 / 时长', width: '140px' },
  { key: 'refs', label: '参考上限', width: '164px' },
  { key: 'price', label: '标准单价', width: '176px', align: 'right' },
]

function modelRatiosList(model: PublicApiModelItem): string[] {
  const list = readStringArray(model.capabilities, 'ratios')
  return list.length ? list : ['16:9']
}

function modelResolutionsText(model: PublicApiModelItem): string {
  return readStringArray(model.capabilities, 'resolutions').join('/') || '720p'
}

function modelDurationText(model: PublicApiModelItem): string {
  const minDur = readNumberCap(model.capabilities, 'minDuration', 4)
  const maxDur = readNumberCap(model.capabilities, 'maxDuration', 15)
  return `${minDur}–${maxDur}s`
}

function modelVideoRefCaps(model: PublicApiModelItem): { img: number; vid: number; aud: number } {
  return {
    img: readNumberCap(model.capabilities, 'maxReferenceImages', 0),
    vid: readNumberCap(model.capabilities, 'maxReferenceVideos', 0),
    aud: readNumberCap(model.capabilities, 'maxReferenceAudios', 0),
  }
}
</script>

<template>
  <section id="models" class="api-docs-section">
    <div class="api-docs-section-head">
      <h2>6. 实时可用模型与标准积分单价</h2>
      <UiButton variant="ghost" size="xs" :disabled="loading" @click="emit('refresh')">
        <template #leading><RefreshCw :size="13" :class="{ 'ui-spin': loading }" /></template>
        刷新
      </UiButton>
    </div>

    <p v-if="loadError" class="api-docs-error" role="alert">{{ loadError }}</p>

    <div class="api-docs-table-bar">
      <h3>图片模型（{{ imageModels.length }}）</h3>
    </div>
    <div class="api-docs-model-table">
      <UiDataTable
        :columns="imageModelColumns"
        :rows="imageModels"
        row-key="id"
        :loading="loading"
        empty-text="暂无启用中的图片模型"
        compact
      >
        <template #cell-model="{ row }">
          <div class="api-model-primary">
            <div class="api-model-name-row">
              <strong>{{ row.displayName }}</strong>
            </div>
            <button
              type="button"
              class="api-docs-copy-id"
              :title="`复制模型 ID：${row.id}`"
              @click="emit('copy', `model-${row.id}`, row.id, `已复制 ${row.id}`)"
            >
              <code>{{ row.id }}</code>
              <Check v-if="copiedKey === `model-${row.id}`" :size="12" />
              <Copy v-else :size="12" />
            </button>
          </div>
        </template>
        <template #cell-ratios="{ row }">
          <div class="api-ratio-grid">
            <span
              v-for="ratio in modelRatiosList(row)"
              :key="ratio"
              class="api-ratio-tag"
            >{{ ratio }}</span>
          </div>
        </template>
        <template #cell-maxRefs="{ row }">
          <span class="api-mono-num">{{ readNumberCap(row.capabilities, 'maxReferenceImages', 9) }} 张</span>
        </template>
        <template #cell-price="{ row }">
          <div v-if="row.imagePrices.length" class="api-price-chips">
            <UiBadge
              v-for="p in row.imagePrices"
              :key="p.tier"
              variant="chip"
              class="api-price-chip"
            >
              <span class="api-price-chip-tier">{{ p.tier.toUpperCase() }}</span>
              <strong class="api-price-chip-val">{{ formatCreditNumber(p.creditPrice) }}</strong>
            </UiBadge>
          </div>
          <span v-else class="api-docs-muted">-</span>
        </template>
      </UiDataTable>
    </div>

    <div class="api-docs-table-bar api-docs-table-bar--sub">
      <h3>视频模型（{{ filteredVideoModels.length }}）</h3>
      <UiSegmented
        v-if="videoCategoryOptions.length > 0"
        v-model="selectedVideoCategory"
        :options="videoCategoryOptions"
        size="xs"
        variant="box"
        aria-label="按系列筛选视频模型"
      />
    </div>
    <div class="api-docs-model-table">
      <UiDataTable
        :columns="videoModelColumns"
        :rows="filteredVideoModels"
        row-key="id"
        :loading="loading"
        empty-text="暂无启用中的视频模型"
        compact
      >
        <template #cell-model="{ row }">
          <div class="api-model-primary">
            <div class="api-model-name-row">
              <strong>{{ row.displayName }}</strong>
            </div>
            <button
              type="button"
              class="api-docs-copy-id"
              :title="`复制模型 ID：${row.id}`"
              @click="emit('copy', `model-${row.id}`, row.id, `已复制 ${row.id}`)"
            >
              <code>{{ row.id }}</code>
              <Check v-if="copiedKey === `model-${row.id}`" :size="12" />
              <Copy v-else :size="12" />
            </button>
          </div>
        </template>
        <template #cell-category="{ row }">
          <UiBadge v-if="row.category" tone="neutral">{{ row.category }}</UiBadge>
          <span v-else class="api-docs-muted">-</span>
        </template>
        <template #cell-spec="{ row }">
          <div class="api-video-spec">
            <span class="api-spec-res">{{ modelResolutionsText(row) }}</span>
            <span class="api-spec-sep" aria-hidden="true">·</span>
            <span class="api-mono-num">{{ modelDurationText(row) }}</span>
          </div>
        </template>
        <template #cell-refs="{ row }">
          <div class="api-ref-caps">
            <span
              class="api-ref-cap"
              :class="{ 'is-zero': modelVideoRefCaps(row).img === 0 }"
            >图 {{ modelVideoRefCaps(row).img }}</span>
            <span
              class="api-ref-cap"
              :class="{ 'is-zero': modelVideoRefCaps(row).vid === 0 }"
            >视 {{ modelVideoRefCaps(row).vid }}</span>
            <span
              class="api-ref-cap"
              :class="{ 'is-zero': modelVideoRefCaps(row).aud === 0 }"
            >音 {{ modelVideoRefCaps(row).aud }}</span>
          </div>
        </template>
        <template #cell-price="{ row }">
          <div v-if="row.videoPrices.length" class="api-video-price-list">
            <span v-for="p in row.videoPrices" :key="p.ruleKey" class="api-video-price-item">
              <UiBadge :tone="p.unit === 'second' ? 'info' : 'gold'">
                {{ p.unit === 'second' ? '按秒' : '按条' }}
              </UiBadge>
              <span class="api-video-price-val">
                <strong>{{ formatCreditNumber(p.creditPrice) }}</strong>
                <span class="api-video-price-unit">积分/{{ p.unit === 'second' ? '秒' : '条' }}</span>
              </span>
            </span>
          </div>
          <span v-else class="api-docs-muted">-</span>
        </template>
      </UiDataTable>
    </div>
  </section>
</template>

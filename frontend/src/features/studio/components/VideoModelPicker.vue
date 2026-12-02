<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, ChevronDown, Clock3, Film, Layers, Maximize2, Search, Sparkles, X } from 'lucide-vue-next'
import {
  DialogClose,
  DialogContent,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
  DialogTrigger,
} from 'reka-ui'
import type { ModelCatalogItemOut } from '../api-types'
import './video-model-picker.css'

const props = withDefaults(
  defineProps<{
    models: readonly ModelCatalogItemOut[]
    clipDuration?: number
    minMaxDuration?: number
    projectRatio?: string
    referenceCount?: number
    promptLength?: number
    disabled?: boolean
    placeholder?: string
    block?: boolean
  }>(),
  {
    disabled: false,
    placeholder: '选择视频模型',
    block: false,
  },
)

const modelValue = defineModel<string>({ default: '' })

const open = ref(false)
const activeCategory = ref('all')
const activeBilling = ref<'all' | 'call' | 'second'>('all')
const keyword = ref('')

const categories = computed(() => {
  const counts = new Map<string, number>()
  for (const m of props.models) {
    const cat = (m.category || '').trim()
    if (cat) counts.set(cat, (counts.get(cat) ?? 0) + 1)
  }
  return [...counts.entries()].map(([name, count]) => ({ name, count }))
})

const selectedModel = computed(
  () => props.models.find((m) => m.id === modelValue.value) ?? props.models[0] ?? null,
)

const filteredModels = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  return props.models.filter((m) => {
    if (activeCategory.value !== 'all' && (m.category || '').trim() !== activeCategory.value) {
      return false
    }
    if (activeBilling.value !== 'all') {
      const vp = primaryPrice(m)
      if (!vp || vp.unit !== activeBilling.value) return false
    }
    if (q) {
      const hay = `${m.displayName} ${m.id} ${m.category || ''} ${modelDescription(m)}`.toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

watch(open, (isOpen) => {
  if (!isOpen) return
  keyword.value = ''
  if (activeCategory.value !== 'all' && !categories.value.some((c) => c.name === activeCategory.value)) {
    activeCategory.value = 'all'
  }
})

function primaryPrice(m: ModelCatalogItemOut) {
  return m.videoPrices.find((p) => p.ruleKey === 'default') ?? m.videoPrices[0] ?? null
}

function formatNum(val: string | number): string {
  const num = Number(val)
  if (!Number.isFinite(num)) return String(val)
  return Number(num.toFixed(2)).toString()
}

function modelDescription(m: ModelCatalogItemOut): string {
  const desc = m.capabilities?.description
  return typeof desc === 'string' ? desc.trim() : ''
}

function modelResolutionsText(m: ModelCatalogItemOut): string {
  const raw = m.capabilities?.resolutions
  return Array.isArray(raw) && raw.length ? raw.map(String).join(' / ') : '720p'
}

function modelDurationText(m: ModelCatalogItemOut): string {
  const minD = Number(m.capabilities?.minDuration || 4)
  const maxD = Number(m.capabilities?.maxDuration || 15)
  return `${minD}–${maxD}s`
}

function modelRatiosText(m: ModelCatalogItemOut): string {
  const raw = m.capabilities?.ratios
  if (!Array.isArray(raw) || raw.length === 0 || raw.length >= 6) return '全比例'
  return `仅 ${raw.map(String).join('/')}`
}

function modelMediaText(m: ModelCatalogItemOut): string {
  const caps = m.capabilities || {}
  const img = Number(caps.maxReferenceImages ?? 9)
  const vid = Number(caps.maxReferenceVideos ?? 3)
  const aud = Number(caps.maxReferenceAudios ?? 3)
  const parts: string[] = [`图≤${img}`]
  if (vid > 0) parts.push(`视≤${vid}`)
  if (aud > 0) parts.push(`音≤${aud}`)
  if (vid === 0) parts.push('无视频参考')
  return parts.join(' · ')
}

function estimatedClipCost(m: ModelCatalogItemOut): string {
  if (props.clipDuration === undefined) return ''
  const vp = primaryPrice(m)
  if (!vp || vp.unit !== 'second') return ''
  const unit = Number(vp.creditPrice)
  if (!Number.isFinite(unit)) return ''
  return `本段约 ${formatNum(unit * props.clipDuration)} 积分`
}

function hardBlockReason(m: ModelCatalogItemOut): string {
  const caps = m.capabilities || {}
  if (props.minMaxDuration !== undefined) {
    const maxD = Number(caps.maxDuration || 15)
    if (maxD < props.minMaxDuration) {
      return `最长支持 ${maxD}s，不满足 ${props.minMaxDuration}s 片段要求`
    }
  }
  if (props.referenceCount !== undefined) {
    const maxImg = Number(caps.maxReferenceImages ?? 9)
    if (props.referenceCount > maxImg) {
      return `参考图 ${props.referenceCount} 张，超出上限 ${maxImg} 张`
    }
  }
  if (props.promptLength !== undefined) {
    const maxPrompt = Number(caps.maxPromptChars ?? 5000)
    if (props.promptLength > maxPrompt) {
      return `提示词 ${props.promptLength} 字，超出上限 ${maxPrompt} 字`
    }
  }
  return ''
}

function autoAdaptHint(m: ModelCatalogItemOut): string {
  const caps = m.capabilities || {}
  const hints: string[] = []
  if (props.clipDuration !== undefined) {
    const minD = Number(caps.minDuration || 4)
    const maxD = Number(caps.maxDuration || 15)
    if (props.clipDuration < minD || props.clipDuration > maxD) {
      hints.push(`切换后时长自动适配至 ${minD}–${maxD}s`)
    }
  }
  if (props.projectRatio) {
    const ratios = Array.isArray(caps.ratios) ? caps.ratios.map(String) : []
    if (ratios.length > 0 && !ratios.includes(props.projectRatio)) {
      hints.push(`切换后比例自动适配至 ${ratios[0]}`)
    }
  }
  return hints.join('；')
}

function selectModel(m: ModelCatalogItemOut) {
  if (hardBlockReason(m)) return
  modelValue.value = m.id
  open.value = false
}
</script>

<template>
  <DialogRoot v-model:open="open">
    <DialogTrigger as-child :disabled="disabled">
      <button
        type="button"
        class="vmp-trigger"
        :class="{ 'is-block': block }"
        :disabled="disabled"
        :aria-label="placeholder"
      >
        <Film :size="15" class="vmp-trigger-icon" aria-hidden="true" />
        <span class="vmp-trigger-name">{{ selectedModel?.displayName || placeholder }}</span>
        <ChevronDown :size="14" class="vmp-trigger-chevron" aria-hidden="true" />
      </button>
    </DialogTrigger>

    <DialogPortal>
      <DialogOverlay class="vmp-overlay" />
      <DialogContent class="vmp-modal" :aria-describedby="undefined">
        <header class="vmp-modal-header">
          <div class="vmp-modal-title-group">
            <span class="vmp-modal-icon" aria-hidden="true"><Sparkles :size="18" /></span>
            <div>
              <DialogTitle class="vmp-modal-title">选择视频模型</DialogTitle>
              <div class="vmp-modal-sub">
                <span>共 {{ models.length }} 款可用</span>
                <template v-if="clipDuration !== undefined">
                  <span>·</span>
                  <span>当前片段 {{ clipDuration }}s</span>
                </template>
                <template v-if="projectRatio">
                  <span>·</span>
                  <span>画幅 {{ projectRatio }}</span>
                </template>
              </div>
            </div>
          </div>

          <div class="vmp-modal-header-right">
            <div class="vmp-search">
              <Search :size="14" class="vmp-search-icon" aria-hidden="true" />
              <input
                v-model="keyword"
                type="search"
                class="vmp-search-input"
                placeholder="搜索模型名称或特点..."
              />
            </div>
            <DialogClose class="ui-icon-button" aria-label="关闭模型选择"><X :size="18" /></DialogClose>
          </div>
        </header>

        <div class="vmp-filter-bar">
          <div class="vmp-tabs" role="tablist" aria-label="模型系列">
            <button
              type="button"
              class="vmp-tab"
              :class="{ 'is-active': activeCategory === 'all' }"
              @click="activeCategory = 'all'"
            >
              <span>全部系列</span>
              <span class="vmp-tab-count">{{ models.length }}</span>
            </button>
            <button
              v-for="cat in categories"
              :key="cat.name"
              type="button"
              class="vmp-tab"
              :class="{ 'is-active': activeCategory === cat.name }"
              @click="activeCategory = cat.name"
            >
              <span>{{ cat.name }}</span>
              <span class="vmp-tab-count">{{ cat.count }}</span>
            </button>
          </div>

          <div class="vmp-billing-switch" role="group" aria-label="计费方式">
            <button
              v-for="opt in ([
                { value: 'all', label: '全部计费' },
                { value: 'call', label: '按条计费' },
                { value: 'second', label: '按秒计费' },
              ] as const)"
              :key="opt.value"
              type="button"
              class="vmp-billing-btn"
              :class="{ 'is-active': activeBilling === opt.value }"
              @click="activeBilling = opt.value"
            >
              {{ opt.label }}
            </button>
          </div>
        </div>

        <div class="vmp-body">
          <div v-if="filteredModels.length === 0" class="vmp-empty">当前筛选条件下暂无可用模型</div>
          <div v-else class="vmp-grid">
            <button
              v-for="m in filteredModels"
              :key="m.id"
              type="button"
              class="vmp-card"
              :class="{
                'is-selected': m.id === modelValue,
                'is-disabled': !!hardBlockReason(m),
              }"
              :disabled="!!hardBlockReason(m)"
              @click="selectModel(m)"
            >
              <div class="vmp-card-head">
                <div class="vmp-card-identity">
                  <strong class="vmp-card-name">{{ m.displayName }}</strong>
                  <div class="vmp-card-badges">
                    <span v-if="m.category" class="vmp-cat-tag">{{ m.category }}</span>
                    <span v-if="m.isDefault" class="vmp-default-tag">15s 默认</span>
                    <span v-if="m.isDefaultLong" class="vmp-default-tag">30s 默认</span>
                    <span v-if="m.id === modelValue" class="vmp-selected-tag">
                      <Check :size="11" :stroke-width="2.6" />
                      <span>已选</span>
                    </span>
                  </div>
                </div>

                <div v-if="primaryPrice(m)" class="vmp-card-pricing">
                  <div class="vmp-price-main">
                    <span class="vmp-price-num">{{ formatNum(primaryPrice(m)!.creditPrice) }}</span>
                    <span class="vmp-price-unit">积分 / {{ primaryPrice(m)!.unit === 'call' ? '条' : '秒' }}</span>
                  </div>
                  <div class="vmp-price-meta">
                    <span
                      class="vmp-unit-pill"
                      :class="primaryPrice(m)!.unit === 'call' ? 'is-call' : 'is-second'"
                    >
                      {{ primaryPrice(m)!.unit === 'call' ? '按条一口价' : '按秒计费' }}
                    </span>
                    <span v-if="estimatedClipCost(m)" class="vmp-est-cost">{{ estimatedClipCost(m) }}</span>
                  </div>
                </div>
              </div>

              <p v-if="modelDescription(m)" class="vmp-card-desc">{{ modelDescription(m) }}</p>

              <div class="vmp-card-specs">
                <span class="vmp-spec-pill">
                  <Maximize2 :size="11" aria-hidden="true" />
                  <span>{{ modelResolutionsText(m) }}</span>
                </span>
                <span class="vmp-spec-pill">
                  <Clock3 :size="11" aria-hidden="true" />
                  <span>{{ modelDurationText(m) }}</span>
                </span>
                <span class="vmp-spec-pill">{{ modelRatiosText(m) }}</span>
                <span class="vmp-spec-pill">
                  <Layers :size="11" aria-hidden="true" />
                  <span>{{ modelMediaText(m) }}</span>
                </span>
              </div>

              <div v-if="hardBlockReason(m)" class="vmp-card-warn">
                {{ hardBlockReason(m) }}
              </div>
              <div v-else-if="autoAdaptHint(m)" class="vmp-card-hint">
                {{ autoAdaptHint(m) }}
              </div>
            </button>
          </div>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.vmp-trigger {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  max-width: 100%;
  padding: 0 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border-control);
  background: var(--surface-subtle);
  color: var(--color-text);
  font-size: 13px;
  transition: border-color 0.15s, background 0.15s;
}

.vmp-trigger:hover:not(:disabled),
.vmp-trigger[data-state="open"] {
  border-color: var(--gold-border-strong);
  background: var(--gold-tint-subtle);
}

.vmp-trigger:disabled {
  opacity: 0.45;
}

.vmp-trigger-icon {
  color: var(--color-gold-soft);
  flex-shrink: 0;
}

.vmp-trigger-name {
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.vmp-trigger-chevron {
  color: var(--color-muted);
  flex-shrink: 0;
}

.vmp-trigger.is-block {
  display: flex;
  width: 100%;
  height: var(--control-height-md);
  min-height: var(--control-height-md);
  padding: 0 12px;
  border-radius: var(--radius-control);
  background: var(--color-surface);
}

.vmp-trigger.is-block .vmp-trigger-name {
  flex: 1;
  min-width: 0;
  text-align: left;
}

.vmp-trigger.is-block .vmp-trigger-chevron {
  margin-left: auto;
}
</style>

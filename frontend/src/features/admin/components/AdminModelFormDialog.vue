<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Plus, Trash2 } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import {
  createAdminModel,
  updateAdminModel,
  type AdminModelItem,
  type AdminProvider,
} from '@/features/admin/api'
import { extractErrorMessage, formatCredits } from '@/lib/format'
import { useUiStore } from '@/stores/ui'
import {
  ALL_IMAGE_RATIOS,
  ALL_RATIOS,
  ALL_RESOLUTIONS,
  ALL_TIERS,
  buildAdminModelPayload,
  computeEffectiveSalePrice,
  createImagePriceRow,
  createInitialAdminModelFormState,
  DEFAULT_OPTIONS,
  ENABLED_OPTIONS,
  hydrateAdminModelForm,
  IMAGE_CATEGORY_PRESETS,
  IMAGE_PROTOCOL_OPTIONS,
  IMAGE_QUALITY_OPTIONS,
  IMAGE_SERIES_OPTIONS,
  MEDIA_TYPE_CREATE_OPTIONS,
  TEXT_CATEGORY_PRESETS,
  TEXT_REASONING_OPTIONS,
  TEXT_SCOPE_OPTIONS,
  TIER_OPTIONS,
  VIDEO_CATEGORY_PRESETS,
} from './admin-model-form'

const props = withDefaults(
  defineProps<{
    providers: AdminProvider[]
    target: AdminModelItem | null
    defaultMediaType?: 'text' | 'image' | 'video'
  }>(),
  {
    defaultMediaType: 'video',
  },
)

const open = defineModel<boolean>('open', { default: false })

const emit = defineEmits<{
  saved: []
}>()

const ui = useUiStore()
const submitting = ref(false)
const form = reactive(createInitialAdminModelFormState())

const isCreate = computed(() => props.target === null)
const providerSelectOptions = computed(() =>
  props.providers.map((p) => ({ value: p.key, label: `${p.displayName} (${p.key})` })),
)
const currentCategoryPresets = computed(() => {
  if (form.mediaType === 'image') return IMAGE_CATEGORY_PRESETS
  if (form.mediaType === 'text') return TEXT_CATEGORY_PRESETS
  return VIDEO_CATEGORY_PRESETS
})
const videoEffectiveSalePrice = computed(() =>
  computeEffectiveSalePrice(form.videoCreditPrice, form.videoPriceAdjustment),
)

watch(
  () => [open.value, props.target, props.defaultMediaType] as const,
  ([isOpen]) => {
    if (isOpen) hydrateAdminModelForm(form, props.target, props.defaultMediaType)
  },
)

watch(
  () => form.maxDuration,
  (val) => {
    if ((Number.parseInt(val, 10) || 15) < 30 && form.isDefaultLong === 'true') {
      form.isDefaultLong = 'false'
    }
  },
)

function toggleMultiItem(key: 'resolutions' | 'ratios' | 'imageRatios', value: string) {
  const list = form[key]
  if (list.includes(value)) {
    if (list.length <= 1) return
    form[key] = list.filter((item) => item !== value)
  } else {
    form[key] = [...list, value]
  }
}

function addImagePriceRow() {
  const used = new Set(form.imagePrices.map((x) => x.tier))
  const next = ALL_TIERS.find((t) => !used.has(t))
  if (!next) {
    ui.notify('所有分辨率档位均已添加', 'info')
    return
  }
  form.imagePrices.push(createImagePriceRow({ tier: next, creditPrice: '0', priceAdjustment: '0' }))
}

function removeImagePriceRow(index: number) {
  form.imagePrices.splice(index, 1)
}

async function submit() {
  if (!form.displayName.trim() || !form.upstreamModelId.trim()) {
    ui.notify('模型名称和上游模型名不能为空', 'error')
    return
  }
  const sortNum = Number.parseInt(form.sort, 10)
  if (!Number.isFinite(sortNum)) {
    ui.notify('排序必须为整数', 'error')
    return
  }

  const { capabilities, defaults, configuration, priceFields } = buildAdminModelPayload(form, props.target)

  submitting.value = true
  try {
    if (isCreate.value) {
      await createAdminModel({
        id: form.id.trim() || form.upstreamModelId.trim(),
        providerKey: form.providerKey,
        mediaType: form.mediaType,
        category: form.category.trim(),
        displayName: form.displayName.trim(),
        upstreamModelId: form.upstreamModelId.trim(),
        enabled: form.enabled === 'true',
        isDefault: form.isDefault === 'true',
        isDefaultLong: form.mediaType === 'video' && form.isDefaultLong === 'true',
        sort: sortNum,
        capabilities,
        defaults,
        configuration,
        ...priceFields,
      })
      ui.notify(`已新增模型 ${form.displayName.trim()}`, 'success')
    } else if (props.target) {
      await updateAdminModel(props.target.id, {
        category: form.category.trim(),
        displayName: form.displayName.trim(),
        upstreamModelId: form.upstreamModelId.trim(),
        enabled: form.enabled === 'true',
        isDefault: form.isDefault === 'true',
        isDefaultLong: form.mediaType === 'video' ? form.isDefaultLong === 'true' : false,
        sort: sortNum,
        capabilities,
        defaults,
        configuration,
        ...priceFields,
      })
      ui.notify(`已保存 ${form.displayName.trim()}`, 'success')
    }
    open.value = false
    emit('saved')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '保存模型失败'), 'error')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <UiDialog
    v-model:open="open"
    size="wide"
    :title="isCreate ? '新建模型' : `配置模型 · ${target?.id}`"
  >
    <div class="admin-form-stack">
      <div v-if="isCreate" class="admin-form-grid-3">
        <UiInput v-model="form.id" class="admin-mono" label="模型 ID" type="text" placeholder="如 cc-sd2.5-flash-720" required />
        <UiSelect v-model="form.providerKey" label="供应商" :options="providerSelectOptions" />
        <UiSelect v-model="form.mediaType" label="类型" :options="MEDIA_TYPE_CREATE_OPTIONS" />
      </div>

      <div class="admin-settings-grid">
        <UiInput v-model="form.displayName" label="前端名称" type="text" placeholder="如 Seedance 2.5 Flash 720p" required />
        <UiInput v-model="form.upstreamModelId" class="admin-mono" label="上游模型名" type="text" placeholder="如 cc-sd2.5-flash-720" required />
      </div>

      <UiInput
        v-if="form.mediaType === 'video' || form.mediaType === 'image'"
        v-model="form.description"
        label="模型简介"
        type="text"
        placeholder="选填，一句话介绍特点，显示在前端模型卡片中"
      />

      <div class="ui-field">
        <UiInput v-model="form.category" label="系列分类" type="text" placeholder="自定义或点下方快捷填入" />
        <div class="admin-chip-group">
          <button
            v-for="preset in currentCategoryPresets"
            :key="preset"
            type="button"
            class="admin-chip"
            :class="{ 'is-active': form.category === preset }"
            @click="form.category = preset"
          >
            {{ preset }}
          </button>
        </div>
      </div>

      <template v-if="form.mediaType === 'video'">
        <div class="admin-form-grid-3">
          <div class="ui-field">
            <label class="ui-label">计费方式</label>
            <div class="admin-chip-group">
              <button type="button" class="admin-chip" :class="{ 'is-active': form.videoUnit === 'call' }" @click="form.videoUnit = 'call'">按条</button>
              <button type="button" class="admin-chip" :class="{ 'is-active': form.videoUnit === 'second' }" @click="form.videoUnit = 'second'">按秒</button>
            </div>
          </div>
          <UiInput
            v-model="form.videoCreditPrice"
            class="admin-mono"
            :label="`成本积分 / ${form.videoUnit === 'call' ? '条' : '秒'}`"
            type="number"
            step="0.1"
            min="0"
          />
          <UiInput
            v-model="form.videoPriceAdjustment"
            class="admin-mono"
            :label="`调价积分 / ${form.videoUnit === 'call' ? '条' : '秒'}`"
            type="number"
            step="0.1"
            placeholder="正数加、负数减"
          />
        </div>
        <div class="admin-price-preview admin-mono">
          最终售价：<strong>{{ formatCredits(videoEffectiveSalePrice) }}</strong> 积分 / {{ form.videoUnit === 'call' ? '条' : '秒' }}
        </div>

        <div class="ui-field">
          <label class="ui-label">支持分辨率（多选）</label>
          <div class="admin-chip-group">
            <button
              v-for="res in ALL_RESOLUTIONS"
              :key="res"
              type="button"
              class="admin-chip"
              :class="{ 'is-active': form.resolutions.includes(res) }"
              @click="toggleMultiItem('resolutions', res)"
            >
              {{ res }}
            </button>
          </div>
        </div>

        <div class="ui-field">
          <label class="ui-label">支持比例（多选）</label>
          <div class="admin-chip-group">
            <button
              v-for="ratio in ALL_RATIOS"
              :key="ratio"
              type="button"
              class="admin-chip"
              :class="{ 'is-active': form.ratios.includes(ratio) }"
              @click="toggleMultiItem('ratios', ratio)"
            >
              {{ ratio }}
            </button>
          </div>
        </div>

        <div class="admin-form-grid-3">
          <UiInput v-model="form.minDuration" class="admin-mono" label="最短时长（秒）" type="number" min="1" max="60" />
          <UiInput v-model="form.maxDuration" class="admin-mono" label="最长时长（秒）" type="number" min="1" max="120" />
          <UiInput v-model="form.maxPromptChars" class="admin-mono" label="提示词上限（字）" type="number" min="100" max="50000" />
        </div>

        <div class="admin-form-grid-3">
          <UiInput v-model="form.maxReferenceImages" class="admin-mono" label="参考图上限" type="number" min="0" max="50" />
          <UiInput v-model="form.maxReferenceVideos" class="admin-mono" label="参考视频上限" type="number" min="0" max="20" />
          <UiInput v-model="form.maxReferenceAudios" class="admin-mono" label="参考音频上限" type="number" min="0" max="20" />
        </div>
      </template>

      <template v-else-if="form.mediaType === 'text'">
        <div class="admin-form-grid-3">
          <UiInput v-model="form.textInputPrice" class="admin-mono" label="普通输入 / M" type="number" step="0.0001" min="0" />
          <UiInput v-model="form.textCachedPrice" class="admin-mono" label="缓存输入 / M" type="number" step="0.0001" min="0" />
          <UiInput v-model="form.textOutputPrice" class="admin-mono" label="输出 / M" type="number" step="0.0001" min="0" />
        </div>
        <div class="admin-settings-grid">
          <UiSelect v-model="form.textScope" label="生效范围" :options="[...TEXT_SCOPE_OPTIONS]" />
          <UiSelect v-model="form.textReasoningEffort" label="深度思考档位（百炼等模型）" :options="[...TEXT_REASONING_OPTIONS]" />
        </div>
      </template>

      <template v-else-if="form.mediaType === 'image'">
        <div class="admin-settings-grid">
          <div class="ui-field">
            <label class="ui-label">参数协议</label>
            <div class="admin-chip-group">
              <button
                v-for="opt in IMAGE_PROTOCOL_OPTIONS"
                :key="opt.value"
                type="button"
                class="admin-chip"
                :class="{ 'is-active': form.imageProtocol === opt.value }"
                @click="form.imageProtocol = opt.value"
              >
                {{ opt.label }}
              </button>
            </div>
          </div>
          <UiInput v-model="form.maxReferenceImages" class="admin-mono" label="最多参考图数" type="number" min="0" max="20" />
        </div>

        <div v-if="form.imageProtocol === 'gpt_image'" class="admin-settings-grid">
          <div class="ui-field">
            <label class="ui-label">变体通道（series）</label>
            <div class="admin-chip-group">
              <button
                v-for="opt in IMAGE_SERIES_OPTIONS"
                :key="opt.value"
                type="button"
                class="admin-chip"
                :class="{ 'is-active': form.imageSeries === opt.value }"
                @click="form.imageSeries = opt.value"
              >
                {{ opt.label }}
              </button>
            </div>
          </div>
          <div class="ui-field">
            <label class="ui-label">非 Web 档画质（quality）</label>
            <div class="admin-chip-group">
              <button
                v-for="q in IMAGE_QUALITY_OPTIONS"
                :key="q.value"
                type="button"
                class="admin-chip"
                :class="{ 'is-active': form.imageQuality === q.value }"
                @click="form.imageQuality = q.value"
              >
                {{ q.label }}
              </button>
            </div>
          </div>
        </div>

        <div class="ui-field">
          <label class="ui-label">支持比例（多选）</label>
          <div class="admin-chip-group">
            <button
              v-for="ratio in ALL_IMAGE_RATIOS"
              :key="ratio"
              type="button"
              class="admin-chip"
              :class="{ 'is-active': form.imageRatios.includes(ratio) }"
              @click="toggleMultiItem('imageRatios', ratio)"
            >
              {{ ratio === 'auto' ? '自动' : ratio }}
            </button>
          </div>
        </div>

        <div class="admin-card-head" style="margin: 4px 0 0;">
          <span class="ui-label">图片档位定价 · 积分 / 张（成本 / 调价积分 / 售价）</span>
          <UiButton variant="secondary" size="sm" @click="addImagePriceRow">
            <template #leading><Plus :size="13" /></template>
            新增档位
          </UiButton>
        </div>
        <div v-for="(row, idx) in form.imagePrices" :key="row.uid" class="admin-price-row admin-price-row--image">
          <UiSelect v-model="row.tier" :options="TIER_OPTIONS" />
          <UiInput
            v-model="row.creditPrice"
            class="admin-mono"
            type="number"
            step="0.01"
            min="0"
            placeholder="成本积分"
            aria-label="档位成本（积分/张）"
          />
          <UiInput
            v-model="row.priceAdjustment"
            class="admin-mono"
            type="number"
            step="0.1"
            placeholder="调价积分"
            aria-label="档位调价积分"
          />
          <span class="admin-mono admin-cell-primary" style="white-space: nowrap;">
            售 {{ formatCredits(computeEffectiveSalePrice(row.creditPrice, row.priceAdjustment)) }}
          </span>
          <button type="button" class="ui-icon-button" aria-label="删除档位" @click="removeImagePriceRow(idx)">
            <Trash2 :size="15" />
          </button>
        </div>
      </template>

      <div class="admin-form-grid-3">
        <UiSelect v-model="form.enabled" label="后台开关" :options="ENABLED_OPTIONS" />
        <UiSelect
          v-model="form.isDefault"
          :label="form.mediaType === 'video' ? '15s 默认' : '是否默认'"
          :options="DEFAULT_OPTIONS"
        />
        <UiSelect
          v-if="form.mediaType === 'video'"
          v-model="form.isDefaultLong"
          label="30s 默认"
          :options="DEFAULT_OPTIONS"
          :disabled="(Number.parseInt(form.maxDuration, 10) || 15) < 30"
        />
        <UiInput v-model="form.sort" class="admin-mono" label="排序" type="number" step="1" />
      </div>
    </div>

    <template #footer>
      <UiButton variant="secondary" @click="open = false">取消</UiButton>
      <UiButton variant="primary" :loading="submitting" @click="submit">
        {{ submitting ? '保存中...' : '保存' }}
      </UiButton>
    </template>
  </UiDialog>
</template>

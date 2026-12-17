<script setup lang="ts">
import axios from 'axios'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Handle, Position } from '@xyflow/vue'
import {
  ArrowUp,
  Box,
  Camera,
  CircleDashed,
  CircleDot,
  Clapperboard,
  Image as ImageIcon,
  Loader2,
  Maximize2,
  RefreshCw,
  X,
} from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiSegmented from '@/components/ui/UiSegmented.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import { extractErrorMessage } from '@/lib/format'
import { createIdempotencyKey } from '@/lib/http'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import { useAuthStore } from '@/stores/auth'
import { useModelCatalogStore } from '@/stores/modelCatalog'
import { useUiStore } from '@/stores/ui'
import { generateDirectorStageApi } from '../api'
import {
  canvasRatio,
  computeCanvasMediaBox,
  type CanvasNodeData,
} from '../canvas-model'
import { DIRECTOR_MOTION_MAP } from './presets'
import {
  createDefaultDirectorScene,
  sanitizeDirectorScene,
  type DirectorSceneState,
} from './types'

const props = defineProps<{
  id: string
  canvasId: string
  data: CanvasNodeData
  selected: boolean
  panelsVisible: boolean
  upstreamPanoramaUrl?: string
  connecting: boolean
  outputConnected: boolean
  capturingCover?: boolean
  exportingShot?: boolean
}>()

const emit = defineEmits<{
  open: [nodeId: string]
  edit: [patch: Partial<CanvasNodeData>]
  remove: []
  refreshCover: [nodeId: string]
  exportShot: [nodeId: string]
  applyAiScene: [payload: { nodeId: string; scene: DirectorSceneState; summary: string }]
}>()

const auth = useAuthStore()
const ui = useUiStore()
const modelCatalog = useModelCatalogStore()

const titleInput = ref<HTMLInputElement>()
const editingTitle = ref(false)
const titleDraft = ref('')
const confirmingDelete = ref(false)

const aiMode = ref<'edit' | 'replace'>('edit')
const aiPrompt = ref('')
const expandedPromptOpen = ref(false)
const expandedPromptDraft = ref('')
const selectedModelId = ref('')
const aiGenerating = ref(false)
let aiController: AbortController | null = null

const aiModeOptions = [
  { value: 'edit', label: '微调当前' },
  { value: 'replace', label: '重新搭景' },
]

const modelOptions = computed(() =>
  modelCatalog.canvasTextModels.map((item) => ({
    value: item.id,
    label: item.displayName,
  })),
)

const scene = computed(() => props.data.directorScene ?? createDefaultDirectorScene())
const activeCamera = computed(
  () => scene.value.cameras.find((cam) => cam.id === scene.value.activeCameraId) ?? scene.value.cameras[0],
)
const coverUrl = computed(() => props.data.media?.url || scene.value.previewUrl || '')
const hasUpstreamPanorama = computed(() => Boolean(props.upstreamPanoramaUrl))
const hasPanorama = computed(() => Boolean(props.upstreamPanoramaUrl || scene.value.environment.panoramaUrl))
const motionLabel = computed(() => {
  const preset = activeCamera.value?.motion.preset ?? 'static'
  const def = DIRECTOR_MOTION_MAP[preset]
  return preset === 'static' ? def.label : `${def.label} ${Math.round(activeCamera.value?.motion.durationSeconds ?? 5)}s`
})
const title = computed(() => props.data.title?.trim() || '3D 导演台')

const mediaBox = computed(() => computeCanvasMediaBox(canvasRatio(scene.value.aspectRatio)))
const nodeWidth = computed(() => mediaBox.value.width + 18)
const previewHeightStyle = computed(() => ({ height: `${mediaBox.value.height}px` }))

const busyLabel = computed(() => {
  if (aiGenerating.value) return 'AI 搭景中…'
  if (props.capturingCover) return '刷新构图封面…'
  if (props.exportingShot) return '导出构图截图…'
  return ''
})

watch(() => props.selected, (val) => {
  if (!val) editingTitle.value = false
})

watch(
  () => modelCatalog.canvasTextModels,
  (models) => {
    if (!models.length) return
    if (selectedModelId.value && models.some((m) => m.id === selectedModelId.value)) return
    const preferred = models.find((m) => m.isDefault) ?? models[0]
    if (preferred) selectedModelId.value = preferred.id
  },
  { immediate: true },
)

onMounted(() => {
  void modelCatalog.ensureLoaded()
})

onBeforeUnmount(() => {
  aiController?.abort()
  aiController = null
})

async function startRename() {
  titleDraft.value = title.value
  editingTitle.value = true
  await nextTick()
  titleInput.value?.select()
}

function commitTitle() {
  if (!editingTitle.value) return
  const next = titleDraft.value.trim()
  if (next && next !== props.data.title) {
    emit('edit', { title: next })
  }
  editingTitle.value = false
}

function onRenameKey(event: KeyboardEvent) {
  if (event.isComposing) return
  if (event.key === 'Enter') commitTitle()
  if (event.key === 'Escape') editingTitle.value = false
}

function cancelAiStage() {
  aiController?.abort()
  aiController = null
}

async function submitQuickAiStage() {
  const cleaned = aiPrompt.value.trim()
  if (!cleaned || aiGenerating.value) return

  aiController?.abort()
  const nextController = new AbortController()
  aiController = nextController
  aiGenerating.value = true

  try {
    const res = await generateDirectorStageApi(
      props.canvasId,
      props.id,
      {
        prompt: cleaned,
        mode: aiMode.value,
        modelId: selectedModelId.value || null,
        currentScene: scene.value,
      },
      {
        idempotencyKey: createIdempotencyKey(),
        signal: nextController.signal,
      },
    )
    const sanitized = sanitizeDirectorScene(res.scene)
    if (!sanitized) {
      ui.notify('AI 返回的场景数据格式无效，请重试', 'error')
      return
    }
    emit('applyAiScene', {
      nodeId: props.id,
      scene: sanitized,
      summary: res.summary,
    })
    aiPrompt.value = ''
    void auth.refreshBalance()
  } catch (err) {
    if (axios.isCancel(err) || (err instanceof DOMException && err.name === 'AbortError')) {
      return
    }
    ui.notify(extractErrorMessage(err, 'AI 搭景失败'), 'error')
  } finally {
    if (aiController === nextController) {
      aiController = null
    }
    aiGenerating.value = false
  }
}

function handleQuickPromptKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    void submitQuickAiStage()
  }
}

function openExpandedPrompt() {
  expandedPromptDraft.value = aiPrompt.value
  expandedPromptOpen.value = true
}

function applyExpandedPrompt() {
  aiPrompt.value = expandedPromptDraft.value
  expandedPromptOpen.value = false
}
</script>

<template>
  <article
    class="canvas-node"
    :class="{ 'is-selected': selected, 'is-connecting': connecting }"
    :style="{ width: nodeWidth + 'px' }"
    :aria-label="title"
  >
    <!-- 选中态顶部工具栏（对齐 CanvasMediaToolbar） -->
    <div v-if="panelsVisible" class="canvas-node-top">
      <div
        class="director-top-toolbar nodrag nopan"
        role="group"
        aria-label="3D 导演台操作"
        @pointerdown.stop
        @mousedown.stop
        @keydown.stop
        @click.stop
      >
        <button type="button" class="is-highlight" @click="emit('open', id)">
          <Clapperboard :size="15" />进入导演台
        </button>
        <button
          type="button"
          :disabled="exportingShot || aiGenerating"
          @click="emit('exportShot', id)"
        >
          <Loader2 v-if="exportingShot" :size="15" class="ui-spin" />
          <Camera v-else :size="15" />
          导出截图
        </button>
        <button
          type="button"
          :disabled="capturingCover || aiGenerating"
          title="用当前主机位刷新节点封面"
          @click="emit('refreshCover', id)"
        >
          <RefreshCw :size="15" :class="{ 'ui-spin': capturingCover }" />刷新封面
        </button>
      </div>
    </div>

    <!-- 外置节点标题栏（完全对齐 CanvasWorkNode） -->
    <header class="canvas-node-header">
      <Box :size="15" aria-hidden="true" />
      <input
        v-if="editingTitle"
        ref="titleInput"
        v-model="titleDraft"
        class="nodrag nopan"
        aria-label="节点名称"
        maxlength="60"
        @blur="commitTitle"
        @keydown.stop="onRenameKey"
      />
      <h2
        v-else
        :title="title"
        tabindex="0"
        @dblclick.stop="startRename"
        @keydown.enter.stop.prevent="startRename"
        @keydown.space.stop.prevent="startRename"
      >
        {{ title }}
      </h2>
      <button
        type="button"
        class="canvas-node-close nodrag nopan"
        title="删除节点"
        aria-label="删除节点"
        @click.stop="confirmingDelete = true"
      >
        <X :size="15" />
      </button>
    </header>

    <!-- 主媒体卡片（宽高跟随比例，环状连接端口对齐 CanvasWorkNode） -->
    <div class="canvas-node-card">
      <Handle
        type="target"
        :position="Position.Left"
        :class="{ 'is-linked': hasUpstreamPanorama }"
        title="连接图片节点作为 360° 全景背景"
        aria-label="全景背景输入"
      >
        <CircleDot v-if="hasUpstreamPanorama" :size="17" />
        <CircleDashed v-else :size="17" />
      </Handle>
      <Handle
        type="source"
        :position="Position.Right"
        :class="{ 'is-linked': outputConnected }"
        title="连给生图/生视频节点，直接输出当前机位构图与运镜参考"
        aria-label="构图参考输出"
      >
        <CircleDot v-if="outputConnected" :size="17" />
        <CircleDashed v-else :size="17" />
      </Handle>

      <div
        class="director-stage-frame"
        :style="previewHeightStyle"
        @dblclick.stop="emit('open', id)"
      >
        <img
          v-if="coverUrl"
          :key="coverUrl"
          class="director-stage-img"
          :src="ossImageUrl(coverUrl, 'card')"
          :alt="title"
          loading="lazy"
          decoding="async"
          draggable="false"
          @error="fallbackImgToOriginal($event, coverUrl)"
        />
        <div v-else class="director-stage-empty">
          <Box :size="26" aria-hidden="true" />
          <span class="canvas-empty-ratio">3D · {{ scene.aspectRatio }}</span>
        </div>

        <span v-if="coverUrl" class="director-corner-badge is-top-left">
          3D · {{ scene.aspectRatio }}
        </span>

        <div class="director-stage-chips">
          <span class="director-stage-chip">{{ scene.characters.length }} 角色</span>
          <span class="director-stage-chip">{{ motionLabel }}</span>
          <span v-if="hasPanorama" class="director-stage-chip is-accent">
            <ImageIcon :size="11" aria-hidden="true" />
            全景
          </span>
        </div>

        <div v-if="!busyLabel" class="director-hover-action">
          <button
            type="button"
            class="director-hover-pill nodrag nopan"
            @click.stop="emit('open', id)"
          >
            <Clapperboard :size="14" />进入导演台
          </button>
        </div>

        <div v-if="busyLabel" class="canvas-node-progress" role="status">
          <Loader2 :size="18" class="ui-spin" aria-hidden="true" />
          <span>{{ busyLabel }}</span>
        </div>
      </div>
    </div>

    <!-- 选中态底部快捷 AI 搭景浮板（对齐 CanvasGenerationPanel） -->
    <div v-if="panelsVisible" class="canvas-node-panels">
      <section
        class="director-quick-panel nodrag nopan nowheel"
        aria-label="AI 快捷搭景"
        @pointerdown.stop
        @mousedown.stop
        @keydown.stop
        @click.stop
        @contextmenu.prevent
      >
        <textarea
          v-model="aiPrompt"
          class="director-quick-textarea"
          rows="4"
          maxlength="4000"
          :disabled="aiGenerating"
          placeholder="输入场景、角色站位或运镜，AI 自动搭景并刷新封面（Enter 提交，Shift+Enter 换行）"
          @keydown="handleQuickPromptKeydown"
        />
        <div class="director-quick-controls">
          <UiSegmented
            v-model="aiMode"
            :options="aiModeOptions"
            size="sm"
            aria-label="AI 搭景模式"
          />
          <div v-if="modelOptions.length > 0" class="director-quick-model">
            <UiSelect
              v-model="selectedModelId"
              size="sm"
              :options="modelOptions"
              :disabled="aiGenerating"
            />
          </div>
          <div class="director-quick-actions">
            <UiButton
              v-if="aiGenerating"
              size="sm"
              variant="ghost"
              @click="cancelAiStage"
            >
              取消
            </UiButton>
            <button
              type="button"
              class="director-quick-expand"
              title="展开提示词"
              aria-label="展开提示词"
              :disabled="aiGenerating"
              @click="openExpandedPrompt"
            >
              <Maximize2 :size="15" />
            </button>
            <button
              type="button"
              class="director-quick-submit"
              :title="aiGenerating ? 'AI 搭景中…' : 'AI 搭景'"
              :aria-label="aiGenerating ? 'AI 搭景中…' : 'AI 搭景'"
              :disabled="aiGenerating || !aiPrompt.trim()"
              @click="submitQuickAiStage"
            >
              <Loader2 v-if="aiGenerating" :size="16" class="ui-spin" />
              <ArrowUp v-else :size="17" />
            </button>
          </div>
        </div>
      </section>
    </div>

    <UiDialog v-model:open="expandedPromptOpen" title="AI 搭景提示词" size="editor">
      <textarea
        v-model="expandedPromptDraft"
        class="director-expanded-textarea"
        rows="10"
        maxlength="4000"
        placeholder="输入场景、角色站位、道具布局或运镜要求…"
      />
      <template #footer>
        <UiButton variant="ghost" @click="expandedPromptOpen = false">取消</UiButton>
        <UiButton variant="primary" @click="applyExpandedPrompt">应用</UiButton>
      </template>
    </UiDialog>

    <UiDialog
      v-model:open="confirmingDelete"
      title="删除节点"
      :description="'删除「' + title + '」及其连线？'"
    >
      <template #footer>
        <UiButton variant="ghost" @click="confirmingDelete = false">取消</UiButton>
        <UiButton variant="primary" @click="confirmingDelete = false; emit('remove')">删除</UiButton>
      </template>
    </UiDialog>
  </article>
</template>

<style scoped>
.canvas-node { position: relative; transition: width .18s ease; }
.canvas-node-header { display: flex; align-items: center; gap: 7px; height: 28px; padding: 0 3px 0 5px; margin-bottom: 3px; }
.canvas-node-header > svg { flex: none; color: var(--color-muted); }
.canvas-node-header h2 { flex: 1; min-width: 0; margin: 0; overflow: hidden; font-size: var(--font-size-body); font-weight: 500; text-overflow: ellipsis; white-space: nowrap; }
.canvas-node-header input { flex: 1; min-width: 0; padding: 2px 4px; background: var(--color-elevated); border-radius: 4px; font-size: var(--font-size-body); cursor: text; }
.canvas-node-close { display: grid; place-items: center; width: 24px; height: 24px; flex: none; border-radius: 4px; color: var(--color-muted); opacity: 0; pointer-events: none; cursor: pointer; }
.canvas-node:is(:hover, :focus-within) .canvas-node-close { opacity: 1; pointer-events: auto; }
.canvas-node-close:is(:hover, :focus-visible) { background: var(--gold-tint); color: var(--color-gold-soft); }

.canvas-node-card { position: relative; padding: 8px; border: 1px solid var(--border-control); border-radius: 8px; background: var(--color-surface); box-shadow: var(--shadow-sm); }
.canvas-node.is-selected .canvas-node-card { border-color: var(--color-gold); box-shadow: 0 0 0 1px var(--gold-tint); }

.canvas-node :deep(.vue-flow__handle) { display: grid; place-items: center; width: 24px; height: 24px; border: 0; border-radius: 50%; background: transparent; color: var(--color-muted); opacity: 0; }
.canvas-node :deep(.vue-flow__handle-left) { left: -13px; }
.canvas-node :deep(.vue-flow__handle-right) { right: -13px; }
.canvas-node :deep(.vue-flow__handle svg) { pointer-events: none; }
.canvas-node:is(:hover, :focus-within, .is-connecting) :deep(.vue-flow__handle),
.canvas-node :deep(.vue-flow__handle.is-linked) { opacity: 1; }
.canvas-node :deep(.vue-flow__handle:hover),
.canvas-node.is-selected :deep(.vue-flow__handle.is-linked) { color: var(--color-gold-soft); }

.canvas-node-top,
.canvas-node-panels { position: absolute; z-index: 1; left: 50%; transform: translateX(-50%); }
.canvas-node-top { bottom: calc(100% + 9px); }
.canvas-node-panels { top: calc(100% + 12px); width: min(660px, calc(100vw - 28px)); }

.director-top-toolbar {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  justify-content: center;
  width: max-content;
  max-width: calc(100vw - 24px);
  gap: 3px;
  padding: 5px;
  border: 1px solid var(--border-control);
  border-radius: 8px;
  background: var(--color-surface);
  box-shadow: var(--shadow-md);
  cursor: default;
}

.director-top-toolbar button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-width: var(--control-height-sm);
  height: var(--control-height-sm);
  padding: 0 9px;
  border-radius: var(--radius-control-xs);
  color: var(--color-text);
  font-size: 13px;
  white-space: nowrap;
  cursor: pointer;
}

.director-top-toolbar button svg {
  width: 15px;
  height: 15px;
  flex: none;
  color: var(--color-muted);
}

.director-top-toolbar button.is-highlight {
  color: var(--color-gold-soft);
}

.director-top-toolbar button.is-highlight svg {
  color: var(--color-gold);
}

.director-top-toolbar button:hover:not(:disabled) {
  background: var(--gold-tint);
  color: var(--color-gold-soft);
}

.director-top-toolbar button:hover:not(:disabled) svg {
  color: inherit;
}

.director-top-toolbar button:disabled {
  opacity: 0.45;
  cursor: default;
}

.director-stage-frame {
  position: relative;
  width: 100%;
  border-radius: 5px;
  overflow: hidden;
  background: var(--color-surface-deep, #0f131b);
  transition: height .18s ease;
}

.director-stage-img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.director-stage-empty {
  width: 100%;
  height: 100%;
  display: grid;
  align-content: center;
  justify-items: center;
  gap: 8px;
  color: var(--color-muted);
}

.canvas-empty-ratio {
  padding: 2px 8px;
  border: 1px solid var(--border-subtle);
  border-radius: 999px;
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
  color: var(--color-muted);
}

.director-corner-badge {
  position: absolute;
  left: 8px;
  top: 8px;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  color: #f1f5f9;
  background: rgba(12, 14, 20, 0.72);
  border: 1px solid rgba(255, 255, 255, 0.12);
  pointer-events: none;
}

.director-stage-chips {
  position: absolute;
  left: 8px;
  bottom: 8px;
  right: 8px;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  pointer-events: none;
}

.director-stage-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11px;
  line-height: 1.4;
  color: #e2e8f0;
  background: rgba(12, 14, 20, 0.74);
  border: 1px solid rgba(255, 255, 255, 0.12);
}

.director-stage-chip.is-accent {
  color: #fde68a;
  border-color: rgba(230, 180, 80, 0.45);
}

.director-hover-action {
  position: absolute;
  top: 8px;
  right: 8px;
  opacity: 0;
  transition: opacity 0.14s ease;
  pointer-events: none;
}

.director-stage-frame:hover .director-hover-action {
  opacity: 1;
}

.director-hover-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.2);
  background: rgba(16, 18, 24, 0.84);
  backdrop-filter: blur(8px);
  color: #f8fafc;
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  pointer-events: auto;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.35);
  transition: border-color 0.14s ease, color 0.14s ease;
}

.director-hover-pill:hover {
  border-color: var(--color-gold);
  color: var(--color-gold-soft);
}

.canvas-node-progress {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 12px;
  background: color-mix(in srgb, var(--color-surface) 84%, transparent);
  backdrop-filter: blur(3px);
  color: var(--color-gold-soft);
  font-size: var(--font-size-caption);
  text-align: center;
}

.director-quick-panel {
  width: 100%;
  padding: 12px 14px 10px;
  border: 1px solid var(--border-control);
  border-radius: 8px;
  background: var(--color-surface);
  box-shadow: var(--shadow-md);
  cursor: default;
}

.director-quick-panel:focus-within {
  border-color: var(--color-gold);
}

.director-quick-textarea {
  display: block;
  width: 100%;
  min-height: 94px;
  max-height: 194px;
  resize: none;
  border: none;
  outline: none;
  background: transparent;
  color: var(--color-text);
  font-size: 14px;
  line-height: 1.6;
  padding: 2px 0 10px;
}

.director-quick-textarea::placeholder {
  color: var(--color-muted);
}

.director-quick-textarea:disabled {
  opacity: 0.6;
}

.director-quick-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  padding-top: 8px;
  border-top: 1px solid var(--border-subtle);
}

.director-quick-model {
  min-width: 170px;
  flex-shrink: 0;
}

.director-quick-actions {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.director-quick-expand {
  display: grid;
  place-items: center;
  width: var(--control-height-sm);
  height: var(--control-height-sm);
  border-radius: var(--radius-control-sm);
  color: var(--color-muted);
  cursor: pointer;
}

.director-quick-expand:hover:not(:disabled) {
  color: var(--color-gold-soft);
  background: var(--gold-tint);
}

.director-quick-expand:disabled {
  opacity: 0.42;
  cursor: default;
}

.director-quick-submit {
  display: grid;
  place-items: center;
  width: var(--control-height-sm);
  height: var(--control-height-sm);
  border-radius: 50%;
  background: var(--color-gold);
  color: var(--color-canvas);
  cursor: pointer;
}

.director-quick-submit:disabled {
  opacity: 0.42;
  cursor: default;
}

.director-expanded-textarea {
  width: 100%;
  min-height: 240px;
  padding: 10px 12px;
  border: 1px solid var(--border-control);
  border-radius: 8px;
  background: var(--color-elevated);
  color: var(--color-text);
  font-size: 14px;
  line-height: 1.6;
  resize: vertical;
  outline: none;
}

.director-expanded-textarea:focus {
  border-color: var(--color-gold);
}

@media (hover: none) {
  .canvas-node.is-selected .canvas-node-close { opacity: 1; pointer-events: auto; }
  .canvas-node.is-selected :deep(.vue-flow__handle) { opacity: 1; }
}
</style>

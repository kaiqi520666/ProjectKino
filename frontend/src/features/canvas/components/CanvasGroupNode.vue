<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import {
  NodeResizer,
  type OnResizeEnd,
  type OnResizeStart,
  type ShouldResize,
} from '@xyflow/vue'
import { GROUP_MIN_HEIGHT, GROUP_MIN_WIDTH } from '../canvas-group'
import {
  canvasGroupColorMeta,
  isCanvasGroupColor,
  type CanvasNodeData,
} from '../canvas-model'

const props = defineProps<{
  id: string
  data: CanvasNodeData
  selected: boolean
  dropTarget?: boolean
  editingTrigger?: number
  minWidth?: number
  minHeight?: number
  shouldResize?: ShouldResize
  onEdit: (changes: Partial<CanvasNodeData>) => void
  onResizeStart?: (event: OnResizeStart) => void
  onResizeEnd?: (event: OnResizeEnd) => void
}>()

const editing = ref(false)
const titleDraft = ref('')
const titleInput = ref<HTMLInputElement>()

const colorMeta = computed(() => {
  const key = isCanvasGroupColor(props.data.color) ? props.data.color : 'gold'
  return canvasGroupColorMeta[key]
})

const displayTitle = computed(() => props.data.title?.trim() || '分组')

async function startEditing() {
  titleDraft.value = displayTitle.value
  editing.value = true
  await nextTick()
  titleInput.value?.select()
}

function commitTitle() {
  if (!editing.value) return
  const next = titleDraft.value.trim().slice(0, 120)
  if (next && next !== props.data.title) {
    props.onEdit({ title: next })
  }
  editing.value = false
}

function handleEnter(event: KeyboardEvent) {
  if (event.isComposing) return
  event.preventDefault()
  commitTitle()
}

watch(
  () => props.editingTrigger,
  (val, prev) => {
    if (val !== undefined && val !== prev && val > 0) {
      void startEditing()
    }
  },
)
</script>

<template>
  <div
    class="canvas-group-node"
    :class="{ 'is-selected': selected, 'is-drop-target': dropTarget }"
    :style="{
      '--group-dot': colorMeta.dot,
      '--group-border': colorMeta.border,
      '--group-bg': colorMeta.bg,
    }"
  >
    <NodeResizer
      :node-id="id"
      :is-visible="selected"
      :min-width="minWidth ?? GROUP_MIN_WIDTH"
      :min-height="minHeight ?? GROUP_MIN_HEIGHT"
      :should-resize="shouldResize"
      handle-class-name="canvas-group-resize-handle"
      line-class-name="canvas-group-resize-line"
      @resize-start="onResizeStart?.($event)"
      @resize-end="onResizeEnd?.($event)"
    />

    <div class="canvas-group-header" :class="{ 'is-editing': editing }">
      <span class="canvas-group-dot" aria-hidden="true" />
      <input
        v-if="editing"
        ref="titleInput"
        v-model="titleDraft"
        type="text"
        maxlength="120"
        class="canvas-group-title-input nodrag nopan"
        aria-label="分组名称"
        @pointerdown.stop
        @mousedown.stop
        @click.stop
        @dblclick.stop
        @keydown.stop
        @keydown.enter="handleEnter"
        @keydown.esc.stop.prevent="editing = false"
        @blur="commitTitle"
      />
      <span
        v-else
        class="canvas-group-title"
        title="双击重命名，按住可拖动分组"
        @dblclick.stop="startEditing"
      >
        {{ displayTitle }}
      </span>
    </div>
  </div>
</template>

<style scoped>
.canvas-group-node {
  position: relative;
  width: 100%;
  height: 100%;
  border: 1px solid var(--group-border);
  border-radius: 12px;
  background: var(--group-bg);
  transition: border-color 0.15s ease, box-shadow 0.15s ease, background-color 0.15s ease;
}

:global(:root[data-theme="light"]) .canvas-group-node {
  background: color-mix(in srgb, var(--group-dot) 8%, #ffffff);
  border-color: color-mix(in srgb, var(--group-dot) 45%, transparent);
}

.canvas-group-node:hover {
  border-color: color-mix(in srgb, var(--group-dot) 48%, transparent);
}

.canvas-group-node.is-selected {
  border-color: color-mix(in srgb, var(--group-dot) 82%, transparent);
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--group-dot) 30%, transparent);
}

.canvas-group-node.is-drop-target {
  border-style: dashed;
  border-color: var(--group-dot);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--group-dot) 32%, transparent);
}

.canvas-group-header {
  position: absolute;
  left: 2px;
  bottom: calc(100% + 7px);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: calc(100% - 4px);
  padding: 3px 9px 3px 7px;
  border: 1px solid var(--border-subtle);
  border-radius: 7px;
  background: color-mix(in srgb, var(--color-surface) 88%, transparent);
  backdrop-filter: blur(6px);
  cursor: grab;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.canvas-group-node.is-selected .canvas-group-header {
  border-color: color-mix(in srgb, var(--group-dot) 45%, transparent);
}

.canvas-group-header.is-editing {
  padding: 2px 4px;
  cursor: default;
}

.canvas-group-dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 999px;
  background: var(--group-dot);
}

.canvas-group-title {
  min-width: 0;
  color: var(--color-text);
  font: 500 12px/1.35 var(--font-sans, inherit);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  user-select: none;
}

.canvas-group-title-input {
  min-width: 112px;
  max-width: 240px;
  height: 22px;
  padding: 0 6px;
  border: 1px solid var(--group-dot);
  border-radius: 5px;
  background: var(--color-surface-raised);
  color: var(--color-text);
  font: 500 12px/20px var(--font-sans, inherit);
  outline: none;
}

:deep(.canvas-group-resize-line) {
  border-color: transparent;
  background: transparent;
}

:deep(.canvas-group-resize-line.left),
:deep(.canvas-group-resize-line.right) {
  width: 8px;
  border-width: 0;
}

:deep(.canvas-group-resize-line.top),
:deep(.canvas-group-resize-line.bottom) {
  height: 8px;
  border-width: 0;
}

:deep(.canvas-group-resize-handle) {
  width: 9px;
  height: 9px;
  border-radius: 999px;
  border: 1.5px solid var(--group-dot);
  background: var(--color-surface-raised);
  box-shadow: 0 0 0 2px var(--color-canvas);
  transition: transform 0.12s ease, background-color 0.12s ease;
}

:deep(.canvas-group-resize-handle:hover) {
  transform: scale(1.22);
  background: var(--group-dot);
}
</style>

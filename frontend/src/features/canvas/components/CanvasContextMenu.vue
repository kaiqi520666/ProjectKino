<script setup lang="ts">
import { ref } from 'vue'
import { Copy, FolderOpen, Group, Minimize2, Pencil, Trash2, Ungroup, Unlink, X } from 'lucide-vue-next'
import type { Edge, XYPosition } from '@xyflow/vue'
import {
  canvasGroupColorMeta,
  canvasGroupColors,
  canvasNodeLabels,
  isGroupNode,
  type CanvasGroupColor,
  type CanvasNode,
  type CanvasNodeKind,
} from '../canvas-model'
import { canvasNodeIcons } from '../canvas-node-icons'

export interface CanvasMenuState {
  x: number
  y: number
  position: XYPosition
  node?: CanvasNode
  edge?: Edge
  from?: string
  reverse?: boolean
}

defineProps<{
  menu: CanvasMenuState
  menuKinds: readonly CanvasNodeKind[]
  selectedIds: ReadonlySet<string>
  selectedGroupsCount: number
}>()

const emit = defineEmits<{
  close: []
  setGroupColor: [groupId: string, color: CanvasGroupColor]
  renameGroup: [groupId: string]
  fitGroup: [groupId: string]
  ungroupSelection: [explicitGroupIds: ReadonlySet<string>]
  groupSelection: []
  detachNodeFromGroup: [nodeId: string]
  openLibrary: [nodeId: string]
  duplicateNode: [node: CanvasNode]
  deleteItem: [node?: CanvasNode, edge?: Edge]
  addNode: [kind: CanvasNodeKind]
  createGroup: []
}>()

const rootElement = ref<HTMLElement>()

function menuKey(event: KeyboardEvent) {
  if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
  const buttons = [...(rootElement.value?.querySelectorAll<HTMLButtonElement>('button[role="menuitem"]') ?? [])]
  if (!buttons.length) return
  event.preventDefault()
  const index = buttons.findIndex((button) => button === document.activeElement)
  const step = event.key === 'ArrowDown' ? 1 : -1
  const next =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? buttons.length - 1
        : (index + step + buttons.length) % buttons.length
  buttons[next]?.focus()
}

defineExpose({
  root: rootElement,
})
</script>

<template>
  <div
    ref="rootElement"
    class="canvas-node-menu"
    :style="{ left: `${menu.x}px`, top: `${menu.y}px` }"
    role="menu"
    aria-label="画布右键菜单"
    @keydown="menuKey"
    @contextmenu.prevent
  >
    <div class="canvas-node-menu-label">
      {{ menu.node ? (isGroupNode(menu.node.type) ? '分组操作' : '节点操作') : menu.edge ? '连线操作' : '添加节点' }}
      <button type="button" title="关闭" aria-label="关闭菜单" @click="emit('close')"><X :size="14" /></button>
    </div>
    <template v-if="menu.node && isGroupNode(menu.node.type)">
      <div class="canvas-menu-colors" role="group" aria-label="分组配色">
        <button
          v-for="colorKey in canvasGroupColors"
          :key="colorKey"
          type="button"
          class="canvas-color-swatch"
          :class="{ 'is-active': (menu.node.data.color ?? 'gold') === colorKey }"
          :style="{ '--swatch': canvasGroupColorMeta[colorKey].dot }"
          :title="canvasGroupColorMeta[colorKey].label"
          :aria-label="canvasGroupColorMeta[colorKey].label"
          @click="emit('setGroupColor', menu.node.id, colorKey)"
        />
      </div>
      <button type="button" role="menuitem" class="canvas-node-option" @click="emit('renameGroup', menu.node.id)">
        <Pencil :size="16" />重命名分组
      </button>
      <button type="button" role="menuitem" class="canvas-node-option" @click="emit('fitGroup', menu.node.id)">
        <Minimize2 :size="16" />贴合内容
      </button>
      <button type="button" role="menuitem" class="canvas-node-option" @click="emit('ungroupSelection', new Set([menu.node.id]))">
        <Ungroup :size="16" />解组（保留节点）
      </button>
      <button type="button" role="menuitem" class="canvas-node-option" @click="emit('duplicateNode', menu.node)">
        <Copy :size="16" />复制整组
      </button>
      <button type="button" role="menuitem" class="canvas-node-option is-danger" @click="emit('deleteItem', menu.node)">
        <Trash2 :size="16" />删除分组及节点
      </button>
    </template>
    <template v-else-if="menu.node">
      <button
        v-if="selectedIds.size >= 2 && selectedIds.has(menu.node.id)"
        type="button"
        role="menuitem"
        class="canvas-node-option"
        @click="emit('groupSelection')"
      >
        <Group :size="16" />{{ selectedGroupsCount ? '合并分组' : '编组所选节点' }}
      </button>
      <button
        v-if="menu.node.parentId"
        type="button"
        role="menuitem"
        class="canvas-node-option"
        @click="emit('detachNodeFromGroup', menu.node.id)"
      >
        <Ungroup :size="16" />移出分组
      </button>
      <button
        v-if="menu.node.type && ['image', 'video', 'audio'].includes(menu.node.type)"
        type="button"
        role="menuitem"
        class="canvas-node-option"
        @click="emit('openLibrary', menu.node.id); emit('close')"
      >
        <FolderOpen :size="16" />从素材库选择
      </button>
      <button type="button" role="menuitem" class="canvas-node-option" @click="emit('duplicateNode', menu.node)">
        <Copy :size="16" />复制节点
      </button>
      <button type="button" role="menuitem" class="canvas-node-option" @click="emit('deleteItem', menu.node)">
        <Trash2 :size="16" />删除节点
      </button>
    </template>
    <button v-else-if="menu.edge" type="button" role="menuitem" class="canvas-node-option" @click="emit('deleteItem', undefined, menu.edge)">
      <Unlink :size="16" />删除连线
    </button>
    <template v-else>
      <button
        v-for="kind in menuKinds"
        :key="kind"
        type="button"
        role="menuitem"
        class="canvas-node-option"
        @click="emit('addNode', kind)"
      >
        <component :is="canvasNodeIcons[kind]" :size="16" aria-hidden="true" />{{ canvasNodeLabels[kind] }}
      </button>
      <template v-if="!menu.from">
        <div class="canvas-menu-divider" aria-hidden="true" />
        <button type="button" role="menuitem" class="canvas-node-option" @click="emit('createGroup')">
          <Group :size="16" aria-hidden="true" />新建分组
        </button>
      </template>
    </template>
  </div>
</template>

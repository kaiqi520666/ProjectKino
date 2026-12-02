<script setup lang="ts">
import { Copy, Group, Minimize2, Pencil, Trash2, Ungroup } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import {
  canvasGroupColorMeta,
  canvasGroupColors,
  type CanvasGroupColor,
  type CanvasNode,
} from '../canvas-model'

defineProps<{
  activeSingleGroup?: CanvasNode
  selectedNodesCount: number
  selectedGroupsCount: number
  selectedIds: ReadonlySet<string>
}>()

const emit = defineEmits<{
  setGroupColor: [groupId: string, color: CanvasGroupColor]
  renameGroup: [groupId: string]
  fitGroup: [groupId: string]
  groupSelection: []
  ungroupSelection: [explicitGroupIds?: ReadonlySet<string>]
  duplicateTargets: [targetIds: ReadonlySet<string>]
  deleteNodes: [ids: ReadonlySet<string>]
}>()
</script>

<template>
  <div class="canvas-selection-bar" role="toolbar" aria-label="选区操作">
    <template v-if="activeSingleGroup">
      <div class="canvas-group-colors" role="group" aria-label="分组配色">
        <button
          v-for="colorKey in canvasGroupColors"
          :key="colorKey"
          type="button"
          class="canvas-color-swatch"
          :class="{ 'is-active': (activeSingleGroup.data.color ?? 'gold') === colorKey }"
          :style="{ '--swatch': canvasGroupColorMeta[colorKey].dot }"
          :title="canvasGroupColorMeta[colorKey].label"
          :aria-label="canvasGroupColorMeta[colorKey].label"
          @click="emit('setGroupColor', activeSingleGroup.id, colorKey)"
        />
      </div>
      <span class="canvas-bar-sep" aria-hidden="true" />
      <UiButton variant="ghost" size="xs" @click="emit('renameGroup', activeSingleGroup.id)">
        <template #leading><Pencil :size="13" aria-hidden="true" /></template>重命名
      </UiButton>
      <UiButton variant="ghost" size="xs" @click="emit('fitGroup', activeSingleGroup.id)">
        <template #leading><Minimize2 :size="13" aria-hidden="true" /></template>贴合内容
      </UiButton>
      <UiButton variant="ghost" size="xs" @click="emit('ungroupSelection', new Set([activeSingleGroup.id]))">
        <template #leading><Ungroup :size="13" aria-hidden="true" /></template>解组
      </UiButton>
      <UiButton variant="ghost" size="xs" @click="emit('duplicateTargets', new Set([activeSingleGroup.id]))">
        <template #leading><Copy :size="13" aria-hidden="true" /></template>复制整组
      </UiButton>
      <UiButton variant="ghost" size="xs" class="is-danger-action" @click="emit('deleteNodes', new Set([activeSingleGroup.id]))">
        <template #leading><Trash2 :size="13" aria-hidden="true" /></template>删除
      </UiButton>
    </template>

    <template v-else-if="selectedGroupsCount >= 1">
      <span class="canvas-selection-count">已选 {{ selectedNodesCount }} 项</span>
      <span class="canvas-bar-sep" aria-hidden="true" />
      <UiButton variant="ghost" size="xs" @click="emit('groupSelection')">
        <template #leading><Group :size="13" aria-hidden="true" /></template>合并分组
      </UiButton>
      <UiButton variant="ghost" size="xs" @click="emit('ungroupSelection')">
        <template #leading><Ungroup :size="13" aria-hidden="true" /></template>解组
      </UiButton>
      <UiButton variant="ghost" size="xs" class="is-danger-action" @click="emit('deleteNodes', selectedIds)">
        <template #leading><Trash2 :size="13" aria-hidden="true" /></template>删除
      </UiButton>
    </template>

    <template v-else>
      <span class="canvas-selection-count">已选 {{ selectedNodesCount }} 个节点</span>
      <span class="canvas-bar-sep" aria-hidden="true" />
      <UiButton variant="secondary" size="xs" @click="emit('groupSelection')">
        <template #leading><Group :size="13" aria-hidden="true" /></template>编组
      </UiButton>
      <UiButton variant="ghost" size="xs" @click="emit('duplicateTargets', selectedIds)">
        <template #leading><Copy :size="13" aria-hidden="true" /></template>复制
      </UiButton>
      <UiButton variant="ghost" size="xs" class="is-danger-action" @click="emit('deleteNodes', selectedIds)">
        <template #leading><Trash2 :size="13" aria-hidden="true" /></template>删除
      </UiButton>
    </template>
  </div>
</template>

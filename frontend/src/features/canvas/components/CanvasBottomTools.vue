<script setup lang="ts">
import { FolderOpen, Grid2X2, Hand, Magnet, Map as MapIcon, Maximize, Minus, MousePointer2, Plus, Waypoints } from 'lucide-vue-next'
import UiIconButton from '@/components/ui/UiIconButton.vue'

const interactionMode = defineModel<'select' | 'pan'>('interactionMode', { required: true })
const minimap = defineModel<boolean>('minimap', { required: true })
const grid = defineModel<boolean>('grid', { required: true })
const snap = defineModel<boolean>('snap', { required: true })
const wires = defineModel<boolean>('wires', { required: true })

defineProps<{
  zoom: number
  minZoom: number
  maxZoom: number
}>()

const emit = defineEmits<{
  openLibrary: []
  zoomOut: []
  resetZoom: []
  zoomIn: []
  fitCanvas: []
}>()
</script>

<template>
  <div class="canvas-tools" role="group" aria-label="画布工具">
    <div class="canvas-tool-group" role="group" aria-label="交互模式">
      <UiIconButton label="框选模式 (V)" :active="interactionMode === 'select'" @click="interactionMode = 'select'">
        <MousePointer2 :size="16" />
      </UiIconButton>
      <UiIconButton label="抓手平移 (H / Space)" :active="interactionMode === 'pan'" @click="interactionMode = 'pan'">
        <Hand :size="16" />
      </UiIconButton>
    </div>
    <span class="canvas-tool-divider" aria-hidden="true" />
    <div class="canvas-tool-group">
      <UiIconButton label="素材库" @click="emit('openLibrary')"><FolderOpen :size="17" /></UiIconButton>
      <UiIconButton label="小地图" :active="minimap" @click="minimap = !minimap"><MapIcon :size="17" /></UiIconButton>
      <UiIconButton label="网格" :active="grid" @click="grid = !grid"><Grid2X2 :size="17" /></UiIconButton>
      <UiIconButton label="网格吸附" :active="snap" @click="snap = !snap"><Magnet :size="17" /></UiIconButton>
      <UiIconButton label="显示连线" :active="wires" @click="wires = !wires"><Waypoints :size="17" /></UiIconButton>
    </div>
    <div class="canvas-tool-group canvas-zoom-controls" role="group" aria-label="画布缩放">
      <UiIconButton label="缩小" :disabled="zoom <= minZoom" @click="emit('zoomOut')">
        <Minus :size="16" aria-hidden="true" />
      </UiIconButton>
      <button type="button" class="canvas-reset-zoom" title="重置为 100%" @click="emit('resetZoom')">
        {{ Math.round(zoom * 100) }}%
      </button>
      <UiIconButton label="放大" :disabled="zoom >= maxZoom" @click="emit('zoomIn')">
        <Plus :size="16" aria-hidden="true" />
      </UiIconButton>
      <UiIconButton label="适应画布" @click="emit('fitCanvas')">
        <Maximize :size="16" aria-hidden="true" />
      </UiIconButton>
    </div>
  </div>
</template>

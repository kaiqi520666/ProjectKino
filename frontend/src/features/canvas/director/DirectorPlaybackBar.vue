<script setup lang="ts">
import { Camera, Film, Maximize2, Move, Pause, Play, RotateCw, Send, X } from 'lucide-vue-next'
import type { TransformControlsMode } from 'three/examples/jsm/controls/TransformControls.js'
import UiButton from '@/components/ui/UiButton.vue'
import UiIconButton from '@/components/ui/UiIconButton.vue'
import UiSegmented from '@/components/ui/UiSegmented.vue'

defineProps<{
  transformMode: TransformControlsMode
  playing: boolean
  progress: number
  durationSeconds: number
  motionLabel: string
  capturingShot: boolean
  sendingShot: boolean
  exportingVideo: boolean
  exportVideoProgress: number
}>()

const emit = defineEmits<{
  'update:transformMode': [mode: TransformControlsMode]
  togglePlay: []
  scrub: [progress01: number]
  captureShot: []
  sendCurrentShot: []
  exportVideo: []
  cancelExportVideo: []
}>()

const gizmoOptions = [
  { value: 'translate', label: '移动 V', icon: Move },
  { value: 'rotate', label: '旋转 R', icon: RotateCw },
  { value: 'scale', label: '缩放 F', icon: Maximize2 },
]
</script>

<template>
  <footer class="director-bottom-bar">
    <div class="director-bottom-left">
      <UiSegmented
        :model-value="transformMode"
        :options="gizmoOptions"
        size="xs"
        aria-label="变换工具"
        @update:model-value="emit('update:transformMode', $event as TransformControlsMode)"
      />
    </div>

    <div class="director-playback-center">
      <UiIconButton
        :label="playing ? '暂停运镜预览' : '播放运镜预览'"
        size="sm"
        @click="emit('togglePlay')"
      >
        <Pause v-if="playing" :size="15" />
        <Play v-else :size="15" />
      </UiIconButton>
      <span class="director-motion-pill">{{ motionLabel }}</span>
      <input
        type="range"
        class="director-scrubber"
        min="0"
        max="1"
        step="0.005"
        :value="progress"
        aria-label="运镜时间轴"
        @input="emit('scrub', Number(($event.target as HTMLInputElement).value))"
      />
      <span class="director-time-readout">
        {{ (progress * durationSeconds).toFixed(1) }}s / {{ durationSeconds.toFixed(1) }}s
      </span>
    </div>

    <div class="director-bottom-actions">
      <UiButton
        size="sm"
        variant="secondary"
        :loading="capturingShot"
        :disabled="exportingVideo"
        @click="emit('captureShot')"
      >
        <template #leading><Camera :size="14" /></template>
        截图
      </UiButton>
      <UiButton
        size="sm"
        variant="secondary"
        :loading="sendingShot"
        :disabled="exportingVideo"
        @click="emit('sendCurrentShot')"
      >
        <template #leading><Send :size="14" /></template>
        发送截图到画布
      </UiButton>
      <template v-if="exportingVideo">
        <UiButton size="sm" variant="primary" loading>
          导出视频 {{ exportVideoProgress }}%
        </UiButton>
        <UiIconButton label="取消导出" size="sm" @click="emit('cancelExportVideo')">
          <X :size="14" />
        </UiIconButton>
      </template>
      <UiButton
        v-else
        size="sm"
        variant="primary"
        @click="emit('exportVideo')"
      >
        <template #leading><Film :size="14" /></template>
        导出视频到画布
      </UiButton>
    </div>
  </footer>
</template>

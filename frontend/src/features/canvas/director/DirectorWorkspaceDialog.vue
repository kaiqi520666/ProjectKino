<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  Box,
  Camera,
  Eye,
  Layers,
  Plus,
  RotateCcw,
  Undo2,
  UserPlus,
  Video,
  X,
} from 'lucide-vue-next'
import type { TransformControlsMode } from 'three/examples/jsm/controls/TransformControls.js'
import UiButton from '@/components/ui/UiButton.vue'
import UiIconButton from '@/components/ui/UiIconButton.vue'
import UiSegmented from '@/components/ui/UiSegmented.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import { extractErrorMessage } from '@/lib/format'
import { createClientId } from '@/lib/http'
import { uploadFileToOss } from '@/lib/oss'
import { useUiStore } from '@/stores/ui'
import type { CanvasMedia } from '../canvas-model'
import DirectorAiPromptBar from './DirectorAiPromptBar.vue'
import DirectorInspectorPanel from './DirectorInspectorPanel.vue'
import DirectorPlaybackBar from './DirectorPlaybackBar.vue'
import { exportDirectorAnimationVideo, exportDirectorScreenshot } from './media-exporter'
import { DIRECTOR_MOTION_MAP, DIRECTOR_POSE_MAP } from './presets'
import {
  DirectorStageEngine,
  type DirectorSelection,
  type DirectorViewMode,
} from './stage-engine'
import {
  cloneDirectorScene,
  createDefaultDirectorScene,
  createDirectorCamera,
  createDirectorCharacter,
  createDirectorProp,
  DIRECTOR_ASPECT_RATIOS,
  MAX_DIRECTOR_CAMERAS,
  MAX_DIRECTOR_CHARACTERS,
  MAX_DIRECTOR_PROPS,
  MAX_DIRECTOR_SHOTS,
  type DirectorAspectRatio,
  type DirectorCamera,
  type DirectorCharacter,
  type DirectorEnvironment,
  type DirectorExportMeta,
  type DirectorJointName,
  type DirectorProp,
  type DirectorSceneState,
  type DirectorShotItem,
  type Vec3,
} from './types'
import './director-workspace.css'

const props = defineProps<{
  canvasId: string
  nodeId: string
  nodeTitle: string
  scene?: DirectorSceneState
  upstreamPanoramaUrl?: string
}>()

const emit = defineEmits<{
  close: []
  saveScene: [scene: DirectorSceneState]
  exportMedia: [payload: { kind: 'image' | 'video'; media: CanvasMedia; meta: DirectorExportMeta }]
}>()

const ui = useUiStore()
const viewportRef = ref<HTMLElement | null>(null)
const pipCanvasRef = ref<HTMLCanvasElement | null>(null)

const draft = ref<DirectorSceneState>(
  cloneDirectorScene(props.scene ?? createDefaultDirectorScene()),
)
const undoStack = ref<DirectorSceneState[]>([])
const selection = ref<DirectorSelection>({ kind: 'scene' })
const viewMode = ref<DirectorViewMode>('director')
const transformMode = ref<TransformControlsMode>('translate')

const playing = ref(false)
const playbackProgress = ref(0)
let playbackRaf = 0
let playbackLastTs = 0

const uploadingPanorama = ref(false)
const capturingShot = ref(false)
const sendingShot = ref(false)
const exportingShotId = ref('')
const exportingVideo = ref(false)
const exportVideoProgress = ref(0)
let videoExportController: AbortController | null = null
let engine: DirectorStageEngine | null = null

const activeCamera = computed(
  () =>
    draft.value.cameras.find((cam) => cam.id === draft.value.activeCameraId)
    ?? draft.value.cameras[0]!,
)

const viewModeOptions = [
  { value: 'director', label: '导演视角', icon: Eye },
  { value: 'camera', label: '机位视角', icon: Video },
]

const aspectOptions = DIRECTOR_ASPECT_RATIOS.map((ratio) => ({ value: ratio, label: ratio }))

const activeMotionLabel = computed(() => {
  const preset = activeCamera.value.motion.preset
  return DIRECTOR_MOTION_MAP[preset].label
})

function pushUndo() {
  undoStack.value.push(cloneDirectorScene(draft.value))
  if (undoStack.value.length > 30) {
    undoStack.value.shift()
  }
}

function commitScene(next: DirectorSceneState, recordUndo = true) {
  if (recordUndo) pushUndo()
  draft.value = next
  emit('saveScene', cloneDirectorScene(next))
}

function undo() {
  const prev = undoStack.value.pop()
  if (!prev) return
  draft.value = prev
  if (
    selection.value.kind === 'character'
    && !prev.characters.some((item) => item.id === selection.value.id)
  ) {
    selection.value = { kind: 'scene' }
  } else if (
    selection.value.kind === 'prop'
    && !prev.props.some((item) => item.id === selection.value.id)
  ) {
    selection.value = { kind: 'scene' }
  } else if (
    selection.value.kind === 'camera'
    && !prev.cameras.some((item) => item.id === selection.value.id)
  ) {
    selection.value = { kind: 'camera', id: prev.activeCameraId }
  }
  emit('saveScene', cloneDirectorScene(prev))
}

function addCharacter() {
  if (draft.value.characters.length >= MAX_DIRECTOR_CHARACTERS) {
    ui.notify(`最多添加 ${MAX_DIRECTOR_CHARACTERS} 个角色`, 'info')
    return
  }
  const next = cloneDirectorScene(draft.value)
  const created = createDirectorCharacter(next.characters.length)
  next.characters.push(created)
  commitScene(next)
  selection.value = { kind: 'character', id: created.id }
}

function addCamera() {
  if (draft.value.cameras.length >= MAX_DIRECTOR_CAMERAS) {
    ui.notify(`最多添加 ${MAX_DIRECTOR_CAMERAS} 个机位`, 'info')
    return
  }
  const next = cloneDirectorScene(draft.value)
  const created = createDirectorCamera(next.cameras.length)
  next.cameras.push(created)
  next.activeCameraId = created.id
  commitScene(next)
  selection.value = { kind: 'camera', id: created.id }
}

function addProp() {
  if (draft.value.props.length >= MAX_DIRECTOR_PROPS) {
    ui.notify(`最多添加 ${MAX_DIRECTOR_PROPS} 个道具`, 'info')
    return
  }
  const next = cloneDirectorScene(draft.value)
  const created = createDirectorProp(next.props.length, 'box')
  next.props.push(created)
  commitScene(next)
  selection.value = { kind: 'prop', id: created.id }
}

function updateEnvironment(patch: Partial<DirectorEnvironment>) {
  const next = cloneDirectorScene(draft.value)
  next.environment = { ...next.environment, ...patch }
  commitScene(next, false)
}

function updateAspectRatio(ratio: DirectorAspectRatio) {
  const next = cloneDirectorScene(draft.value)
  next.aspectRatio = ratio
  commitScene(next)
}

function handleApplyAiScene(payload: { scene: DirectorSceneState; summary: string }) {
  stopPlayback()
  playbackProgress.value = 0
  const next = cloneDirectorScene(payload.scene)
  commitScene(next, true)
  selection.value = { kind: 'camera', id: next.activeCameraId }
  ui.notify(payload.summary || '已完成 AI 搭景', 'success')
}

function updateCharacter(id: string, patch: Partial<DirectorCharacter>) {
  const next = cloneDirectorScene(draft.value)
  const idx = next.characters.findIndex((item) => item.id === id)
  if (idx < 0) return
  next.characters[idx] = { ...next.characters[idx]!, ...patch }
  commitScene(next, false)
}

function updateCharacterJoint(
  id: string,
  joint: DirectorJointName,
  axis: 'x' | 'y' | 'z',
  value: number,
) {
  const next = cloneDirectorScene(draft.value)
  const char = next.characters.find((item) => item.id === id)
  if (!char) return
  const baseJoint =
    char.poseOverrides?.[joint]
    ?? DIRECTOR_POSE_MAP[char.posePreset]?.joints[joint]
    ?? { x: 0, y: 0, z: 0 }
  char.poseOverrides = {
    ...char.poseOverrides,
    [joint]: { ...baseJoint, [axis]: value },
  }
  commitScene(next, false)
}

function resetCharacterPose(id: string) {
  const next = cloneDirectorScene(draft.value)
  const char = next.characters.find((item) => item.id === id)
  if (!char) return
  delete char.poseOverrides
  commitScene(next)
}

function deleteCharacter(id: string) {
  const next = cloneDirectorScene(draft.value)
  next.characters = next.characters.filter((item) => item.id !== id)
  for (const cam of next.cameras) {
    if (cam.followCharacterId === id) cam.followCharacterId = null
  }
  commitScene(next)
  if (selection.value.kind === 'character' && selection.value.id === id) {
    selection.value = { kind: 'scene' }
  }
}

function updateProp(id: string, patch: Partial<DirectorProp>) {
  const next = cloneDirectorScene(draft.value)
  const idx = next.props.findIndex((item) => item.id === id)
  if (idx < 0) return
  next.props[idx] = { ...next.props[idx]!, ...patch }
  commitScene(next, false)
}

function deleteProp(id: string) {
  const next = cloneDirectorScene(draft.value)
  next.props = next.props.filter((item) => item.id !== id)
  commitScene(next)
  if (selection.value.kind === 'prop' && selection.value.id === id) {
    selection.value = { kind: 'scene' }
  }
}

function updateCamera(id: string, patch: Partial<DirectorCamera>) {
  const next = cloneDirectorScene(draft.value)
  const idx = next.cameras.findIndex((item) => item.id === id)
  if (idx < 0) return
  next.cameras[idx] = { ...next.cameras[idx]!, ...patch }
  commitScene(next, false)
}

function setActiveCamera(id: string) {
  if (!draft.value.cameras.some((cam) => cam.id === id)) return
  const next = cloneDirectorScene(draft.value)
  next.activeCameraId = id
  commitScene(next, false)
  selection.value = { kind: 'camera', id }
  playbackProgress.value = 0
}

function deleteCamera(id: string) {
  if (draft.value.cameras.length <= 1) return
  const next = cloneDirectorScene(draft.value)
  next.cameras = next.cameras.filter((item) => item.id !== id)
  if (next.activeCameraId === id) {
    next.activeCameraId = next.cameras[0]!.id
  }
  commitScene(next)
  if (selection.value.kind === 'camera' && selection.value.id === id) {
    selection.value = { kind: 'camera', id: next.activeCameraId }
  }
}

function handleObjectTransformed(payload: {
  kind: 'character' | 'prop' | 'camera'
  id: string
  position: Vec3
  rotation: Vec3
  scale: Vec3
}) {
  const round = (v: number) => Math.round(v * 1000) / 1000
  const pos: Vec3 = { x: round(payload.position.x), y: round(payload.position.y), z: round(payload.position.z) }
  const rot: Vec3 = { x: round(payload.rotation.x), y: round(payload.rotation.y), z: round(payload.rotation.z) }
  const scl: Vec3 = {
    x: Math.max(0.1, round(payload.scale.x)),
    y: Math.max(0.1, round(payload.scale.y)),
    z: Math.max(0.1, round(payload.scale.z)),
  }

  if (payload.kind === 'character') {
    const char = draft.value.characters.find((item) => item.id === payload.id)
    if (!char) return
    char.position = pos
    char.rotation = rot
    char.scale = Math.min(3, Math.max(0.3, scl.x))
  } else if (payload.kind === 'prop') {
    const prop = draft.value.props.find((item) => item.id === payload.id)
    if (!prop) return
    prop.position = pos
    prop.rotation = rot
    prop.scale = scl
  } else if (payload.kind === 'camera') {
    const cam = draft.value.cameras.find((item) => item.id === payload.id)
    if (!cam) return
    cam.position = pos
  }
}

function handleTransformEnd() {
  emit('saveScene', cloneDirectorScene(draft.value))
}

async function handleUploadPanorama(file: File) {
  uploadingPanorama.value = true
  try {
    const uploaded = await uploadFileToOss(file, 'image')
    const next = cloneDirectorScene(draft.value)
    next.environment.panoramaUrl = uploaded.url
    commitScene(next)
    ui.notify('全景图已加载', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '全景图上传失败'), 'error')
  } finally {
    uploadingPanorama.value = false
  }
}

function clearPanorama() {
  const next = cloneDirectorScene(draft.value)
  delete next.environment.panoramaUrl
  commitScene(next)
}

function buildMeta(exportKind: 'shot' | 'animation'): DirectorExportMeta {
  const cam = activeCamera.value
  return {
    sourceNodeId: props.nodeId,
    exportKind,
    cameraName: cam.name,
    aspectRatio: draft.value.aspectRatio,
    fov: Math.round(cam.fov),
    ...(exportKind === 'animation'
      ? {
          motionPreset: cam.motion.preset,
          durationSeconds: cam.motion.durationSeconds,
        }
      : {}),
    characterNames: draft.value.characters.map((item) => item.name),
  }
}

async function captureAndStoreShot(): Promise<DirectorShotItem | null> {
  const cam = activeCamera.value
  const file = await exportDirectorScreenshot({
    scene: draft.value,
    cameraId: cam.id,
    progress01: playbackProgress.value,
    upstreamPanoramaUrl: props.upstreamPanoramaUrl,
  })
  const uploaded = await uploadFileToOss(file, 'image')
  const count = draft.value.shots.filter((item) => item.cameraId === cam.id).length + 1
  const shot: DirectorShotItem = {
    id: `shot-${createClientId().slice(0, 8)}`,
    cameraId: cam.id,
    name: `${cam.name}-截图${String(count).padStart(2, '0')}`,
    previewUrl: uploaded.url,
    previewKey: uploaded.key,
    aspectRatio: draft.value.aspectRatio,
    createdAt: new Date().toISOString(),
  }
  const next = cloneDirectorScene(draft.value)
  next.shots = [shot, ...next.shots].slice(0, MAX_DIRECTOR_SHOTS)
  next.previewUrl = uploaded.url
  next.previewKey = uploaded.key
  commitScene(next, false)
  return shot
}

async function handleCaptureShot() {
  if (capturingShot.value) return
  capturingShot.value = true
  try {
    await captureAndStoreShot()
    ui.notify('已拍摄并保存截图', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '截图失败'), 'error')
  } finally {
    capturingShot.value = false
  }
}

async function handleSendCurrentShot() {
  if (sendingShot.value) return
  sendingShot.value = true
  try {
    const shot = await captureAndStoreShot()
    if (!shot) return
    emit('exportMedia', {
      kind: 'image',
      media: {
        url: shot.previewUrl,
        key: shot.previewKey,
        name: `${shot.name}.png`,
        createdAt: shot.createdAt,
      },
      meta: buildMeta('shot'),
    })
    ui.notify('构图截图已发送到画布', 'success')
  } catch (err) {
    ui.notify(extractErrorMessage(err, '发送截图失败'), 'error')
  } finally {
    sendingShot.value = false
  }
}

function handleSendExistingShot(shot: DirectorShotItem) {
  exportingShotId.value = shot.id
  try {
    emit('exportMedia', {
      kind: 'image',
      media: {
        url: shot.previewUrl,
        key: shot.previewKey,
        name: `${shot.name}.png`,
        createdAt: shot.createdAt,
      },
      meta: buildMeta('shot'),
    })
    ui.notify(`「${shot.name}」已发送到画布`, 'success')
  } finally {
    exportingShotId.value = ''
  }
}

function handleDeleteShot(shotId: string) {
  const next = cloneDirectorScene(draft.value)
  next.shots = next.shots.filter((item) => item.id !== shotId)
  commitScene(next, false)
}

async function handleExportVideo() {
  if (exportingVideo.value) return
  stopPlayback()
  exportingVideo.value = true
  exportVideoProgress.value = 0
  videoExportController = new AbortController()
  try {
    const file = await exportDirectorAnimationVideo({
      scene: draft.value,
      cameraId: activeCamera.value.id,
      upstreamPanoramaUrl: props.upstreamPanoramaUrl,
      fps: 30,
      shortSide: 720,
      signal: videoExportController.signal,
      onProgress: (pct) => {
        exportVideoProgress.value = Math.min(85, Math.round(pct * 0.85))
      },
    })
    exportVideoProgress.value = 90
    const uploaded = await uploadFileToOss(file, 'video', { signal: videoExportController.signal })
    exportVideoProgress.value = 100

    // 同时顺带更新节点卡片构图预览（若尚未有预览图）
    if (!draft.value.previewUrl) {
      void captureAndStoreShot().catch(() => {})
    }

    emit('exportMedia', {
      kind: 'video',
      media: {
        url: uploaded.url,
        key: uploaded.key,
        name: file.name,
        createdAt: new Date().toISOString(),
      },
      meta: buildMeta('animation'),
    })
    ui.notify('运镜预演视频已导出到画布', 'success')
  } catch (err) {
    if (!(err instanceof DOMException && err.name === 'AbortError')) {
      ui.notify(extractErrorMessage(err, '视频导出失败'), 'error')
    }
  } finally {
    exportingVideo.value = false
    exportVideoProgress.value = 0
    videoExportController = null
  }
}

function cancelExportVideo() {
  videoExportController?.abort()
}

function stopPlayback() {
  playing.value = false
  window.cancelAnimationFrame(playbackRaf)
}

function togglePlay() {
  if (playing.value) {
    stopPlayback()
    return
  }
  if (playbackProgress.value >= 1) playbackProgress.value = 0
  playing.value = true
  playbackLastTs = performance.now()
  const tick = (now: number) => {
    if (!playing.value) return
    const dt = (now - playbackLastTs) / 1000
    playbackLastTs = now
    const duration = Math.max(1, activeCamera.value.motion.durationSeconds)
    const nextProgress = playbackProgress.value + dt / duration
    if (nextProgress >= 1) {
      playbackProgress.value = 1
      engine?.setPlaybackProgress(1)
      playing.value = false
      return
    }
    playbackProgress.value = nextProgress
    engine?.setPlaybackProgress(nextProgress)
    playbackRaf = window.requestAnimationFrame(tick)
  }
  playbackRaf = window.requestAnimationFrame(tick)
}

function handleScrub(progress01: number) {
  stopPlayback()
  playbackProgress.value = progress01
  engine?.setPlaybackProgress(progress01)
}

function isEditableTarget(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && Boolean(target.closest('input, textarea, select, [contenteditable]'))
}

function handleKeyDown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (document.querySelector('[role="listbox"]')) return
    emit('close')
    return
  }
  if (isEditableTarget(event.target)) return

  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
    event.preventDefault()
    undo()
    return
  }
  const key = event.key.toLowerCase()
  if (['w', 'a', 's', 'd', 'q', 'e'].includes(key)) {
    engine?.setPressedKey(key, true)
    return
  }
  if (key === 'v') transformMode.value = 'translate'
  else if (key === 'r') transformMode.value = 'rotate'
  else if (key === 'f') transformMode.value = 'scale'
  else if (key === 'h') engine?.resetDirectorView('default')
  else if (key === 't') engine?.resetDirectorView('top')
  else if (key === 'y') engine?.resetDirectorView('front')
  else if (event.key === 'Delete' || event.key === 'Backspace') {
    if (selection.value.kind === 'character' && selection.value.id) {
      deleteCharacter(selection.value.id)
    } else if (selection.value.kind === 'prop' && selection.value.id) {
      deleteProp(selection.value.id)
    } else if (selection.value.kind === 'camera' && selection.value.id && draft.value.cameras.length > 1) {
      deleteCamera(selection.value.id)
    }
  }
}

function handleKeyUp(event: KeyboardEvent) {
  const key = event.key.toLowerCase()
  if (['w', 'a', 's', 'd', 'q', 'e'].includes(key)) {
    engine?.setPressedKey(key, false)
  }
}

watch(
  [draft, () => props.upstreamPanoramaUrl],
  () => {
    engine?.syncScene(draft.value, props.upstreamPanoramaUrl)
  },
  { deep: true },
)

watch(selection, (val) => {
  engine?.setSelection(val)
})

watch(viewMode, (val) => {
  engine?.setViewMode(val)
})

watch(transformMode, (val) => {
  engine?.setTransformMode(val)
})

onMounted(async () => {
  await nextTick()
  if (!viewportRef.value) return
  engine = new DirectorStageEngine(
    viewportRef.value,
    {
      onSelect: (sel) => {
        selection.value = sel
      },
      onObjectTransformed: handleObjectTransformed,
      onTransformEnd: handleTransformEnd,
    },
    pipCanvasRef.value,
  )
  engine.syncScene(draft.value, props.upstreamPanoramaUrl)
  engine.setSelection(selection.value)
  engine.setViewMode(viewMode.value)
  engine.setTransformMode(transformMode.value)

  window.addEventListener('keydown', handleKeyDown)
  window.addEventListener('keyup', handleKeyUp)
})

onBeforeUnmount(() => {
  stopPlayback()
  videoExportController?.abort()
  window.removeEventListener('keydown', handleKeyDown)
  window.removeEventListener('keyup', handleKeyUp)
  engine?.dispose()
  engine = null
})
</script>

<template>
  <Teleport to="body">
    <div class="director-modal-backdrop" role="dialog" aria-modal="true" :aria-label="nodeTitle">
      <div class="director-workspace">
        <!-- 顶栏 -->
        <header class="director-topbar">
          <div class="director-topbar-left">
            <Box :size="16" class="director-brand-icon" aria-hidden="true" />
            <span class="director-topbar-title">{{ nodeTitle }}</span>
          </div>

          <div class="director-topbar-center">
            <UiSegmented
              v-model="viewMode"
              :options="viewModeOptions"
              size="sm"
              aria-label="切换视角模式"
            />
            <div class="director-aspect-select">
              <UiSelect
                size="sm"
                :options="aspectOptions"
                :model-value="draft.aspectRatio"
                @update:model-value="updateAspectRatio($event as DirectorAspectRatio)"
              />
            </div>
            <UiButton size="sm" variant="ghost" @click="engine?.resetDirectorView('default')">
              <template #leading><RotateCcw :size="13" /></template>
              重置视角
            </UiButton>
            <UiIconButton
              label="撤销 (Ctrl+Z)"
              size="sm"
              :disabled="undoStack.length === 0"
              @click="undo"
            >
              <Undo2 :size="15" />
            </UiIconButton>
          </div>

          <div class="director-topbar-right">
            <UiButton size="sm" variant="secondary" @click="emit('close')">
              <template #leading><X :size="14" /></template>
              关闭
            </UiButton>
          </div>
        </header>

        <!-- 三栏主体 -->
        <div class="director-main">
          <!-- 左栏：场景层级树 -->
          <aside class="director-sidebar">
            <div class="director-add-actions">
              <UiButton size="sm" variant="secondary" class="director-full-btn" @click="addCharacter">
                <template #leading><UserPlus :size="13" /></template>
                添加角色
              </UiButton>
              <UiButton size="sm" variant="secondary" class="director-full-btn" @click="addCamera">
                <template #leading><Camera :size="13" /></template>
                添加机位
              </UiButton>
              <UiButton size="sm" variant="secondary" class="director-full-btn" @click="addProp">
                <template #leading><Plus :size="13" /></template>
                添加道具
              </UiButton>
            </div>

            <div class="director-tree">
              <button
                type="button"
                class="director-tree-item"
                :class="{ 'is-active': selection.kind === 'scene' }"
                @click="selection = { kind: 'scene' }"
              >
                <Layers :size="14" />
                <span>3D 场景与全景</span>
              </button>

              <div class="director-tree-group-label">机位 ({{ draft.cameras.length }})</div>
              <button
                v-for="cam in draft.cameras"
                :key="cam.id"
                type="button"
                class="director-tree-item"
                :class="{ 'is-active': selection.kind === 'camera' && selection.id === cam.id }"
                @click="setActiveCamera(cam.id)"
              >
                <Camera :size="14" />
                <span>{{ cam.name }}</span>
                <span v-if="draft.activeCameraId === cam.id" class="director-tree-tag">主</span>
              </button>

              <div class="director-tree-group-label">角色 ({{ draft.characters.length }})</div>
              <button
                v-for="char in draft.characters"
                :key="char.id"
                type="button"
                class="director-tree-item"
                :class="{ 'is-active': selection.kind === 'character' && selection.id === char.id }"
                @click="selection = { kind: 'character', id: char.id }"
              >
                <span class="director-color-dot" :style="{ backgroundColor: char.color }" />
                <span>{{ char.name }}</span>
              </button>

              <template v-if="draft.props.length > 0">
                <div class="director-tree-group-label">道具 ({{ draft.props.length }})</div>
                <button
                  v-for="prop in draft.props"
                  :key="prop.id"
                  type="button"
                  class="director-tree-item"
                  :class="{ 'is-active': selection.kind === 'prop' && selection.id === prop.id }"
                  @click="selection = { kind: 'prop', id: prop.id }"
                >
                  <Box :size="13" />
                  <span>{{ prop.name }}</span>
                </button>
              </template>
            </div>
          </aside>

          <!-- 中央 3D 视口 -->
          <section class="director-stage-wrap">
            <div class="director-stage-canvas-host">
              <div ref="viewportRef" class="director-stage-viewport" />

              <!-- 导演视角下显示主机位实时画中画预览 -->
              <div
                v-show="viewMode === 'director'"
                class="director-pip-card"
                title="点击切换到机位视角"
                @click="viewMode = 'camera'"
              >
                <canvas ref="pipCanvasRef" class="director-pip-canvas" />
                <div class="director-pip-badge">
                  {{ activeCamera.name }} · FOV {{ Math.round(activeCamera.fov) }}°
                </div>
              </div>
            </div>

            <DirectorAiPromptBar
              :canvas-id="canvasId"
              :node-id="nodeId"
              :scene="draft"
              @apply-scene="handleApplyAiScene"
            />
          </section>

          <!-- 右栏：上下文属性检查器 -->
          <DirectorInspectorPanel
            :scene="draft"
            :selection="selection"
            :upstream-panorama-url="upstreamPanoramaUrl"
            :uploading-panorama="uploadingPanorama"
            :exporting-shot-id="exportingShotId"
            @update-environment="updateEnvironment"
            @upload-panorama="handleUploadPanorama"
            @clear-panorama="clearPanorama"
            @update-character="updateCharacter"
            @update-character-joint="updateCharacterJoint"
            @reset-character-pose="resetCharacterPose"
            @delete-character="deleteCharacter"
            @update-prop="updateProp"
            @delete-prop="deleteProp"
            @update-camera="updateCamera"
            @set-active-camera="setActiveCamera"
            @delete-camera="deleteCamera"
            @capture-shot="handleCaptureShot"
            @send-shot-to-canvas="handleSendExistingShot"
            @delete-shot="handleDeleteShot"
          />
        </div>

        <!-- 底部控制与导出条 -->
        <DirectorPlaybackBar
          :transform-mode="transformMode"
          :playing="playing"
          :progress="playbackProgress"
          :duration-seconds="activeCamera.motion.durationSeconds"
          :motion-label="activeMotionLabel"
          :capturing-shot="capturingShot"
          :sending-shot="sendingShot"
          :exporting-video="exportingVideo"
          :export-video-progress="exportVideoProgress"
          @update:transform-mode="transformMode = $event"
          @toggle-play="togglePlay"
          @scrub="handleScrub"
          @capture-shot="handleCaptureShot"
          @send-current-shot="handleSendCurrentShot"
          @export-video="handleExportVideo"
          @cancel-export-video="cancelExportVideo"
        />
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Camera, RotateCcw, Send, Trash2, Upload } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiIconButton from '@/components/ui/UiIconButton.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSegmented from '@/components/ui/UiSegmented.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import {
  DIRECTOR_JOINT_GROUPS,
  DIRECTOR_MOTION_PRESETS,
  DIRECTOR_POSE_MAP,
  DIRECTOR_POSE_PRESETS,
} from './presets'
import type { DirectorSelection } from './stage-engine'
import type {
  DirectorCamera,
  DirectorCharacter,
  DirectorEnvironment,
  DirectorJointName,
  DirectorMotionPreset,
  DirectorPosePreset,
  DirectorProp,
  DirectorPropShape,
  DirectorSceneState,
  DirectorShotItem,
  Vec3,
} from './types'

const props = defineProps<{
  scene: DirectorSceneState
  selection: DirectorSelection
  upstreamPanoramaUrl?: string
  uploadingPanorama: boolean
  exportingShotId: string
}>()

const emit = defineEmits<{
  updateEnvironment: [patch: Partial<DirectorEnvironment>]
  uploadPanorama: [file: File]
  clearPanorama: []
  updateCharacter: [id: string, patch: Partial<DirectorCharacter>]
  updateCharacterJoint: [id: string, joint: DirectorJointName, axis: 'x' | 'y' | 'z', value: number]
  resetCharacterPose: [id: string]
  deleteCharacter: [id: string]
  updateProp: [id: string, patch: Partial<DirectorProp>]
  deleteProp: [id: string]
  updateCamera: [id: string, patch: Partial<DirectorCamera>]
  setActiveCamera: [id: string]
  deleteCamera: [id: string]
  captureShot: []
  sendShotToCanvas: [shot: DirectorShotItem]
  deleteShot: [shotId: string]
}>()

const charTab = ref<'props' | 'pose'>('props')
const camTab = ref<'props' | 'motion' | 'shots'>('props')
const panoFileInput = ref<HTMLInputElement | null>(null)

const selectedCharacter = computed(() =>
  props.selection.kind === 'character'
    ? props.scene.characters.find((item) => item.id === props.selection.id)
    : undefined,
)
const selectedProp = computed(() =>
  props.selection.kind === 'prop'
    ? props.scene.props.find((item) => item.id === props.selection.id)
    : undefined,
)
const selectedCamera = computed(() =>
  props.selection.kind === 'camera'
    ? props.scene.cameras.find((item) => item.id === props.selection.id)
    : undefined,
)

const charTabOptions = [
  { value: 'props', label: '属性' },
  { value: 'pose', label: '姿势' },
]
const camTabOptions = [
  { value: 'props', label: '属性' },
  { value: 'motion', label: '运镜' },
  { value: 'shots', label: '截图' },
]
const shapeOptions: { value: DirectorPropShape; label: string }[] = [
  { value: 'box', label: '方体' },
  { value: 'cylinder', label: '圆柱' },
  { value: 'sphere', label: '球体' },
  { value: 'plane', label: '背景板' },
]
const easingOptions = [
  { value: 'smooth', label: '缓入缓出' },
  { value: 'linear', label: '匀速' },
]
const directionOptions = [
  { value: '1', label: '正向' },
  { value: '-1', label: '反向' },
]

const followOptions = computed(() => [
  { value: '__none__', label: '手动注视点' },
  ...props.scene.characters.map((char) => ({ value: char.id, label: `注视 ${char.name}` })),
])

const cameraShots = computed(() => {
  if (!selectedCamera.value) return props.scene.shots
  return props.scene.shots.filter((shot) => shot.cameraId === selectedCamera.value!.id)
})

function deg(rad: number): number {
  return Math.round((rad * 180) / Math.PI)
}

function rad(degVal: number): number {
  return Math.round(((degVal * Math.PI) / 180) * 1000) / 1000
}

function readJointAxis(char: DirectorCharacter, joint: DirectorJointName, axis: 'x' | 'y' | 'z'): number {
  const override = char.poseOverrides?.[joint]?.[axis]
  if (typeof override === 'number') return override
  const preset = DIRECTOR_POSE_MAP[char.posePreset]?.joints[joint]?.[axis]
  return typeof preset === 'number' ? preset : 0
}

function patchVec(vec: Vec3, axis: 'x' | 'y' | 'z', raw: string | number): Vec3 {
  const num = Number(raw)
  return { ...vec, [axis]: Number.isFinite(num) ? num : vec[axis] }
}

function handlePanoramaInput(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) emit('uploadPanorama', file)
}
</script>

<template>
  <aside class="director-inspector">
    <!-- 场景检查器 -->
    <template v-if="selection.kind === 'scene'">
      <header class="director-panel-head">
        <h3>3D 场景</h3>
      </header>
      <div class="director-panel-body">
        <div class="director-section">
          <div class="director-section-title">全景背景（360°）</div>
          <div v-if="upstreamPanoramaUrl" class="director-pano-status">
            已连接画布上游图片节点
          </div>
          <div v-else class="director-pano-actions">
            <input
              ref="panoFileInput"
              type="file"
              accept="image/*"
              hidden
              @change="handlePanoramaInput"
            />
            <UiButton
              size="sm"
              variant="secondary"
              :loading="uploadingPanorama"
              @click="panoFileInput?.click()"
            >
              <template #leading><Upload :size="13" /></template>
              {{ scene.environment.panoramaUrl ? '更换全景图' : '上传全景图' }}
            </UiButton>
            <UiButton
              v-if="scene.environment.panoramaUrl"
              size="sm"
              variant="ghost"
              @click="emit('clearPanorama')"
            >
              移除
            </UiButton>
          </div>
          <label class="director-range-row">
            <span>全景水平旋转</span>
            <span>{{ Math.round(scene.environment.panoramaRotationY) }}°</span>
            <input
              type="range"
              min="-180"
              max="180"
              step="1"
              :value="scene.environment.panoramaRotationY"
              @input="emit('updateEnvironment', { panoramaRotationY: Number(($event.target as HTMLInputElement).value) })"
            />
          </label>
          <label class="director-range-row">
            <span>全景球半径</span>
            <span>{{ Math.round(scene.environment.panoramaRadius) }}m</span>
            <input
              type="range"
              min="12"
              max="60"
              step="1"
              :value="scene.environment.panoramaRadius"
              @input="emit('updateEnvironment', { panoramaRadius: Number(($event.target as HTMLInputElement).value) })"
            />
          </label>
        </div>

        <div class="director-section">
          <div class="director-section-title">环境与光照</div>
          <label class="director-color-row">
            <span>天空颜色</span>
            <span class="director-color-wrap">
              <code>{{ scene.environment.skyColor }}</code>
              <input
                type="color"
                :value="scene.environment.skyColor"
                @input="emit('updateEnvironment', { skyColor: ($event.target as HTMLInputElement).value })"
              />
            </span>
          </label>
          <label class="director-range-row">
            <span>地面透明度</span>
            <span>{{ Math.round(scene.environment.groundOpacity * 100) }}%</span>
            <input
              type="range"
              min="0"
              max="1"
              step="0.05"
              :value="scene.environment.groundOpacity"
              @input="emit('updateEnvironment', { groundOpacity: Number(($event.target as HTMLInputElement).value) })"
            />
          </label>
          <label class="director-range-row">
            <span>主光方位角</span>
            <span>{{ Math.round(scene.environment.lightAzimuth) }}°</span>
            <input
              type="range"
              min="-180"
              max="180"
              step="1"
              :value="scene.environment.lightAzimuth"
              @input="emit('updateEnvironment', { lightAzimuth: Number(($event.target as HTMLInputElement).value) })"
            />
          </label>
          <label class="director-range-row">
            <span>主光高度角</span>
            <span>{{ Math.round(scene.environment.lightElevation) }}°</span>
            <input
              type="range"
              min="10"
              max="88"
              step="1"
              :value="scene.environment.lightElevation"
              @input="emit('updateEnvironment', { lightElevation: Number(($event.target as HTMLInputElement).value) })"
            />
          </label>
        </div>

        <div class="director-section">
          <div class="director-section-title">辅助与导出</div>
          <UiSwitch
            label="显示地面网格"
            :model-value="scene.environment.showGrid"
            @update:model-value="emit('updateEnvironment', { showGrid: $event })"
          />
          <UiSwitch
            label="网格吸附"
            :model-value="scene.environment.snapToGrid"
            @update:model-value="emit('updateEnvironment', { snapToGrid: $event })"
          />
          <UiSwitch
            label="显示角色标签"
            :model-value="scene.environment.showCharacterLabels"
            @update:model-value="emit('updateEnvironment', { showCharacterLabels: $event })"
          />
          <UiSwitch
            label="导出时隐藏网格与标签"
            :model-value="scene.environment.hideHelpersOnExport"
            @update:model-value="emit('updateEnvironment', { hideHelpersOnExport: $event })"
          />
        </div>
      </div>
    </template>

    <!-- 角色检查器 -->
    <template v-else-if="selectedCharacter">
      <header class="director-panel-head">
        <h3>{{ selectedCharacter.name }}</h3>
        <UiIconButton
          label="删除角色"
          size="xs"
          @click="emit('deleteCharacter', selectedCharacter.id)"
        >
          <Trash2 :size="14" />
        </UiIconButton>
      </header>
      <div class="director-panel-tabs">
        <UiSegmented v-model="charTab" :options="charTabOptions" size="xs" aria-label="角色属性页签" />
      </div>

      <div v-if="charTab === 'props'" class="director-panel-body">
        <div class="director-section">
          <UiInput
            label="名称"
            size="sm"
            :model-value="selectedCharacter.name"
            @update:model-value="emit('updateCharacter', selectedCharacter.id, { name: String($event) })"
          />
          <label class="director-color-row">
            <span>人偶标识色</span>
            <span class="director-color-wrap">
              <code>{{ selectedCharacter.color }}</code>
              <input
                type="color"
                :value="selectedCharacter.color"
                @input="emit('updateCharacter', selectedCharacter.id, { color: ($event.target as HTMLInputElement).value })"
              />
            </span>
          </label>
        </div>

        <div class="director-section">
          <div class="director-section-title">位置（米）</div>
          <div class="director-vec3-grid">
            <UiInput
              label="X"
              type="number"
              step="0.1"
              size="sm"
              :model-value="Number(selectedCharacter.position.x.toFixed(2))"
              @update:model-value="emit('updateCharacter', selectedCharacter.id, { position: patchVec(selectedCharacter.position, 'x', $event) })"
            />
            <UiInput
              label="Y"
              type="number"
              step="0.1"
              size="sm"
              :model-value="Number(selectedCharacter.position.y.toFixed(2))"
              @update:model-value="emit('updateCharacter', selectedCharacter.id, { position: patchVec(selectedCharacter.position, 'y', $event) })"
            />
            <UiInput
              label="Z"
              type="number"
              step="0.1"
              size="sm"
              :model-value="Number(selectedCharacter.position.z.toFixed(2))"
              @update:model-value="emit('updateCharacter', selectedCharacter.id, { position: patchVec(selectedCharacter.position, 'z', $event) })"
            />
          </div>
          <label class="director-range-row">
            <span>水平朝向</span>
            <span>{{ deg(selectedCharacter.rotation.y) }}°</span>
            <input
              type="range"
              min="-180"
              max="180"
              step="1"
              :value="deg(selectedCharacter.rotation.y)"
              @input="emit('updateCharacter', selectedCharacter.id, { rotation: { ...selectedCharacter.rotation, y: rad(Number(($event.target as HTMLInputElement).value)) } })"
            />
          </label>
          <label class="director-range-row">
            <span>统一缩放</span>
            <span>{{ selectedCharacter.scale.toFixed(2) }}×</span>
            <input
              type="range"
              min="0.5"
              max="1.8"
              step="0.02"
              :value="selectedCharacter.scale"
              @input="emit('updateCharacter', selectedCharacter.id, { scale: Number(($event.target as HTMLInputElement).value) })"
            />
          </label>
        </div>
      </div>

      <div v-else class="director-panel-body">
        <div class="director-section">
          <div class="director-section-head">
            <span class="director-section-title">姿势预设</span>
            <button
              type="button"
              class="director-link-btn"
              @click="emit('resetCharacterPose', selectedCharacter.id)"
            >
              <RotateCcw :size="12" />
              重置微调
            </button>
          </div>
          <div class="director-preset-grid">
            <button
              v-for="preset in DIRECTOR_POSE_PRESETS"
              :key="preset.id"
              type="button"
              class="director-preset-btn"
              :class="{ 'is-active': selectedCharacter.posePreset === preset.id }"
              @click="emit('updateCharacter', selectedCharacter.id, { posePreset: preset.id as DirectorPosePreset, poseOverrides: undefined })"
            >
              {{ preset.label }}
            </button>
          </div>
        </div>

        <div v-for="group in DIRECTOR_JOINT_GROUPS" :key="group.group" class="director-section">
          <div class="director-section-title">{{ group.group }}</div>
          <label v-for="slider in group.sliders" :key="`${slider.joint}-${slider.axis}`" class="director-range-row">
            <span>{{ slider.label }} · {{ slider.axisLabel }}</span>
            <span>{{ deg(readJointAxis(selectedCharacter, slider.joint, slider.axis)) }}°</span>
            <input
              type="range"
              :min="slider.min"
              :max="slider.max"
              step="0.03"
              :value="readJointAxis(selectedCharacter, slider.joint, slider.axis)"
              @input="emit('updateCharacterJoint', selectedCharacter.id, slider.joint, slider.axis, Number(($event.target as HTMLInputElement).value))"
            />
          </label>
        </div>
      </div>
    </template>

    <!-- 道具检查器 -->
    <template v-else-if="selectedProp">
      <header class="director-panel-head">
        <h3>{{ selectedProp.name }}</h3>
        <UiIconButton label="删除道具" size="xs" @click="emit('deleteProp', selectedProp.id)">
          <Trash2 :size="14" />
        </UiIconButton>
      </header>
      <div class="director-panel-body">
        <div class="director-section">
          <UiInput
            label="名称"
            size="sm"
            :model-value="selectedProp.name"
            @update:model-value="emit('updateProp', selectedProp.id, { name: String($event) })"
          />
          <UiSelect
            label="几何形状"
            size="sm"
            :options="shapeOptions"
            :model-value="selectedProp.shape"
            @update:model-value="emit('updateProp', selectedProp.id, { shape: $event as DirectorPropShape })"
          />
          <label class="director-color-row">
            <span>颜色</span>
            <span class="director-color-wrap">
              <code>{{ selectedProp.color }}</code>
              <input
                type="color"
                :value="selectedProp.color"
                @input="emit('updateProp', selectedProp.id, { color: ($event.target as HTMLInputElement).value })"
              />
            </span>
          </label>
        </div>
        <div class="director-section">
          <div class="director-section-title">位置</div>
          <div class="director-vec3-grid">
            <UiInput
              label="X"
              type="number"
              step="0.1"
              size="sm"
              :model-value="Number(selectedProp.position.x.toFixed(2))"
              @update:model-value="emit('updateProp', selectedProp.id, { position: patchVec(selectedProp.position, 'x', $event) })"
            />
            <UiInput
              label="Y"
              type="number"
              step="0.1"
              size="sm"
              :model-value="Number(selectedProp.position.y.toFixed(2))"
              @update:model-value="emit('updateProp', selectedProp.id, { position: patchVec(selectedProp.position, 'y', $event) })"
            />
            <UiInput
              label="Z"
              type="number"
              step="0.1"
              size="sm"
              :model-value="Number(selectedProp.position.z.toFixed(2))"
              @update:model-value="emit('updateProp', selectedProp.id, { position: patchVec(selectedProp.position, 'z', $event) })"
            />
          </div>
          <div class="director-section-title">缩放</div>
          <div class="director-vec3-grid">
            <UiInput
              label="X"
              type="number"
              step="0.1"
              size="sm"
              :model-value="Number(selectedProp.scale.x.toFixed(2))"
              @update:model-value="emit('updateProp', selectedProp.id, { scale: patchVec(selectedProp.scale, 'x', $event) })"
            />
            <UiInput
              label="Y"
              type="number"
              step="0.1"
              size="sm"
              :model-value="Number(selectedProp.scale.y.toFixed(2))"
              @update:model-value="emit('updateProp', selectedProp.id, { scale: patchVec(selectedProp.scale, 'y', $event) })"
            />
            <UiInput
              label="Z"
              type="number"
              step="0.1"
              size="sm"
              :model-value="Number(selectedProp.scale.z.toFixed(2))"
              @update:model-value="emit('updateProp', selectedProp.id, { scale: patchVec(selectedProp.scale, 'z', $event) })"
            />
          </div>
        </div>
      </div>
    </template>

    <!-- 机位检查器 -->
    <template v-else-if="selectedCamera">
      <header class="director-panel-head">
        <h3>{{ selectedCamera.name }}</h3>
        <div class="director-panel-head-actions">
          <UiButton
            v-if="scene.activeCameraId !== selectedCamera.id"
            size="sm"
            variant="secondary"
            @click="emit('setActiveCamera', selectedCamera.id)"
          >
            设为主机位
          </UiButton>
          <UiIconButton
            v-if="scene.cameras.length > 1"
            label="删除机位"
            size="xs"
            @click="emit('deleteCamera', selectedCamera.id)"
          >
            <Trash2 :size="14" />
          </UiIconButton>
        </div>
      </header>
      <div class="director-panel-tabs">
        <UiSegmented v-model="camTab" :options="camTabOptions" size="xs" aria-label="机位属性页签" />
      </div>

      <div v-if="camTab === 'props'" class="director-panel-body">
        <div class="director-section">
          <UiInput
            label="机位名称"
            size="sm"
            :model-value="selectedCamera.name"
            @update:model-value="emit('updateCamera', selectedCamera.id, { name: String($event) })"
          />
          <label class="director-range-row">
            <span>视野角度 (FOV)</span>
            <span>{{ Math.round(selectedCamera.fov) }}°</span>
            <input
              type="range"
              min="18"
              max="90"
              step="1"
              :value="selectedCamera.fov"
              @input="emit('updateCamera', selectedCamera.id, { fov: Number(($event.target as HTMLInputElement).value) })"
            />
          </label>
          <UiSelect
            label="注视目标"
            size="sm"
            :options="followOptions"
            :model-value="selectedCamera.followCharacterId || '__none__'"
            @update:model-value="emit('updateCamera', selectedCamera.id, { followCharacterId: $event === '__none__' ? null : String($event) })"
          />
        </div>

        <div class="director-section">
          <div class="director-section-title">机位坐标</div>
          <div class="director-vec3-grid">
            <UiInput
              label="X"
              type="number"
              step="0.2"
              size="sm"
              :model-value="Number(selectedCamera.position.x.toFixed(2))"
              @update:model-value="emit('updateCamera', selectedCamera.id, { position: patchVec(selectedCamera.position, 'x', $event) })"
            />
            <UiInput
              label="Y"
              type="number"
              step="0.2"
              size="sm"
              :model-value="Number(selectedCamera.position.y.toFixed(2))"
              @update:model-value="emit('updateCamera', selectedCamera.id, { position: patchVec(selectedCamera.position, 'y', $event) })"
            />
            <UiInput
              label="Z"
              type="number"
              step="0.2"
              size="sm"
              :model-value="Number(selectedCamera.position.z.toFixed(2))"
              @update:model-value="emit('updateCamera', selectedCamera.id, { position: patchVec(selectedCamera.position, 'z', $event) })"
            />
          </div>

          <template v-if="!selectedCamera.followCharacterId">
            <div class="director-section-title">注视坐标</div>
            <div class="director-vec3-grid">
              <UiInput
                label="X"
                type="number"
                step="0.2"
                size="sm"
                :model-value="Number(selectedCamera.lookAt.x.toFixed(2))"
                @update:model-value="emit('updateCamera', selectedCamera.id, { lookAt: patchVec(selectedCamera.lookAt, 'x', $event) })"
              />
              <UiInput
                label="Y"
                type="number"
                step="0.2"
                size="sm"
                :model-value="Number(selectedCamera.lookAt.y.toFixed(2))"
                @update:model-value="emit('updateCamera', selectedCamera.id, { lookAt: patchVec(selectedCamera.lookAt, 'y', $event) })"
              />
              <UiInput
                label="Z"
                type="number"
                step="0.2"
                size="sm"
                :model-value="Number(selectedCamera.lookAt.z.toFixed(2))"
                @update:model-value="emit('updateCamera', selectedCamera.id, { lookAt: patchVec(selectedCamera.lookAt, 'z', $event) })"
              />
            </div>
          </template>
        </div>

        <div class="director-section">
          <UiButton variant="secondary" size="sm" class="director-full-btn" @click="emit('captureShot')">
            <template #leading><Camera :size="14" /></template>
            拍摄当前机位截图
          </UiButton>
        </div>
      </div>

      <div v-else-if="camTab === 'motion'" class="director-panel-body">
        <div class="director-section">
          <div class="director-section-title">预设运镜</div>
          <div class="director-preset-grid is-2col">
            <button
              v-for="motion in DIRECTOR_MOTION_PRESETS"
              :key="motion.id"
              type="button"
              class="director-preset-btn"
              :class="{ 'is-active': selectedCamera.motion.preset === motion.id }"
              @click="emit('updateCamera', selectedCamera.id, { motion: { ...selectedCamera.motion, preset: motion.id as DirectorMotionPreset } })"
            >
              {{ motion.label }}
            </button>
          </div>
        </div>

        <div class="director-section">
          <label class="director-range-row">
            <span>运镜时长</span>
            <span>{{ selectedCamera.motion.durationSeconds }}s</span>
            <input
              type="range"
              min="3"
              max="15"
              step="1"
              :value="selectedCamera.motion.durationSeconds"
              @input="emit('updateCamera', selectedCamera.id, { motion: { ...selectedCamera.motion, durationSeconds: Number(($event.target as HTMLInputElement).value) } })"
            />
          </label>
          <label class="director-range-row">
            <span>运动幅度</span>
            <span>{{ selectedCamera.motion.intensity.toFixed(1) }}×</span>
            <input
              type="range"
              min="0.2"
              max="2"
              step="0.1"
              :value="selectedCamera.motion.intensity"
              @input="emit('updateCamera', selectedCamera.id, { motion: { ...selectedCamera.motion, intensity: Number(($event.target as HTMLInputElement).value) } })"
            />
          </label>
          <UiSelect
            label="方向"
            size="sm"
            :options="directionOptions"
            :model-value="String(selectedCamera.motion.direction)"
            @update:model-value="emit('updateCamera', selectedCamera.id, { motion: { ...selectedCamera.motion, direction: $event === '-1' ? -1 : 1 } })"
          />
          <UiSelect
            label="缓动曲线"
            size="sm"
            :options="easingOptions"
            :model-value="selectedCamera.motion.easing"
            @update:model-value="emit('updateCamera', selectedCamera.id, { motion: { ...selectedCamera.motion, easing: $event === 'linear' ? 'linear' : 'smooth' } })"
          />
        </div>
      </div>

      <div v-else class="director-panel-body">
        <div class="director-section">
          <div v-if="cameraShots.length === 0" class="director-shots-empty">
            暂无截图，点击下方「截图」拍摄当前视角
          </div>
          <div v-else class="director-shot-list">
            <div v-for="shot in cameraShots" :key="shot.id" class="director-shot-card">
              <img :src="shot.previewUrl" :alt="shot.name" class="director-shot-thumb" />
              <div class="director-shot-meta">
                <span>{{ shot.name }}</span>
                <div class="director-shot-actions">
                  <UiButton
                    size="sm"
                    variant="secondary"
                    :loading="exportingShotId === shot.id"
                    @click="emit('sendShotToCanvas', shot)"
                  >
                    <template #leading><Send :size="12" /></template>
                    发到画布
                  </UiButton>
                  <UiIconButton label="删除截图" size="xs" @click="emit('deleteShot', shot.id)">
                    <Trash2 :size="12" />
                  </UiIconButton>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </template>
  </aside>
</template>

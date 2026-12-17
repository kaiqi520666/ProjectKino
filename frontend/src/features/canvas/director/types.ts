import { createClientId } from '../../../lib/http.ts'

export const DIRECTOR_ASPECT_RATIOS = ['16:9', '9:16', '21:9', '4:3', '3:4', '1:1'] as const
export type DirectorAspectRatio = typeof DIRECTOR_ASPECT_RATIOS[number]

export const DIRECTOR_POSE_PRESET_IDS = [
  'standing',
  't_pose',
  'walking',
  'running',
  'sitting',
  'crouching',
  'kneel_one',
  'kneel_both',
  'hands_on_hips',
  'leaning',
  'bowing',
  'thinking',
  'fighting',
  'kicking',
  'throwing',
  'pushing',
  'waving',
  'reaching',
  'arms_crossed',
  'looking_phone',
] as const
export type DirectorPosePreset = typeof DIRECTOR_POSE_PRESET_IDS[number]

export const DIRECTOR_JOINT_NAMES = [
  'hips',
  'spine',
  'neck',
  'head',
  'leftShoulder',
  'leftElbow',
  'leftWrist',
  'rightShoulder',
  'rightElbow',
  'rightWrist',
  'leftHip',
  'leftKnee',
  'leftAnkle',
  'rightHip',
  'rightKnee',
  'rightAnkle',
] as const
export type DirectorJointName = typeof DIRECTOR_JOINT_NAMES[number]

export const DIRECTOR_MOTION_PRESET_IDS = [
  'static',
  'dolly_in',
  'dolly_out',
  'orbit',
  'arc',
  'pedestal',
  'truck',
  'spiral_up',
] as const
export type DirectorMotionPreset = typeof DIRECTOR_MOTION_PRESET_IDS[number]

export const DIRECTOR_PROP_SHAPES = ['box', 'cylinder', 'sphere', 'plane'] as const
export type DirectorPropShape = typeof DIRECTOR_PROP_SHAPES[number]

export interface Vec3 {
  x: number
  y: number
  z: number
}

export type DirectorPoseMap = Partial<Record<DirectorJointName, Vec3>>

export interface DirectorCharacter {
  id: string
  name: string
  color: string
  position: Vec3
  rotation: Vec3
  scale: number
  posePreset: DirectorPosePreset
  poseOverrides?: DirectorPoseMap
  hiddenParts?: DirectorJointName[]
}

export interface DirectorProp {
  id: string
  name: string
  shape: DirectorPropShape
  position: Vec3
  rotation: Vec3
  scale: Vec3
  color: string
}

export interface DirectorCameraMotion {
  preset: DirectorMotionPreset
  durationSeconds: number
  intensity: number
  direction: 1 | -1
  easing: 'linear' | 'smooth'
}

export interface DirectorCamera {
  id: string
  name: string
  position: Vec3
  lookAt: Vec3
  followCharacterId?: string | null
  fov: number
  motion: DirectorCameraMotion
}

export interface DirectorEnvironment {
  skyColor: string
  groundOpacity: number
  groundHeight: number
  showGrid: boolean
  snapToGrid: boolean
  showCharacterLabels: boolean
  hideHelpersOnExport: boolean
  panoramaUrl?: string
  panoramaRotationY: number
  panoramaRadius: number
  lightAzimuth: number
  lightElevation: number
}

export interface DirectorShotItem {
  id: string
  cameraId: string
  name: string
  previewUrl: string
  previewKey?: string
  aspectRatio: DirectorAspectRatio
  createdAt: string
}

export interface DirectorSceneState {
  schemaVersion: 1
  aspectRatio: DirectorAspectRatio
  activeCameraId: string
  environment: DirectorEnvironment
  characters: DirectorCharacter[]
  props: DirectorProp[]
  cameras: DirectorCamera[]
  shots: DirectorShotItem[]
  previewUrl?: string
  previewKey?: string
}

export interface DirectorExportMeta {
  sourceNodeId: string
  exportKind: 'shot' | 'animation'
  cameraName: string
  aspectRatio: DirectorAspectRatio
  fov: number
  motionPreset?: DirectorMotionPreset
  durationSeconds?: number
  characterNames: string[]
}

export const MAX_DIRECTOR_CHARACTERS = 16
export const MAX_DIRECTOR_PROPS = 64
export const MAX_DIRECTOR_CAMERAS = 8
export const MAX_DIRECTOR_SHOTS = 12

const CHARACTER_COLORS = ['#5b8def', '#e07b67', '#4bc492', '#b983ff', '#e6b450', '#58c4dd'] as const

const ASPECT_SET = new Set<string>(DIRECTOR_ASPECT_RATIOS)
const POSE_SET = new Set<string>(DIRECTOR_POSE_PRESET_IDS)
const JOINT_SET = new Set<string>(DIRECTOR_JOINT_NAMES)
const MOTION_SET = new Set<string>(DIRECTOR_MOTION_PRESET_IDS)
const SHAPE_SET = new Set<string>(DIRECTOR_PROP_SHAPES)

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function clampNumber(value: unknown, fallback: number, min: number, max: number): number {
  const num = typeof value === 'number' ? value : typeof value === 'string' ? Number(value) : Number.NaN
  if (!Number.isFinite(num)) return fallback
  return Math.min(max, Math.max(min, Math.round(num * 1000) / 1000))
}

function sanitizeVec3(value: unknown, fallback: Vec3, min = -100, max = 100): Vec3 {
  if (!isRecord(value)) return { ...fallback }
  return {
    x: clampNumber(value.x, fallback.x, min, max),
    y: clampNumber(value.y, fallback.y, min, max),
    z: clampNumber(value.z, fallback.z, min, max),
  }
}

function sanitizeHexColor(value: unknown, fallback: string): string {
  if (typeof value !== 'string') return fallback
  const trimmed = value.trim()
  return /^#[0-9a-fA-F]{6}$/.test(trimmed) ? trimmed.toLowerCase() : fallback
}

function isPersistedDirectorUrl(value: unknown): value is string {
  if (typeof value !== 'string') return false
  const trimmed = value.trim()
  if (!trimmed || trimmed.length > 4000) return false
  const lower = trimmed.toLowerCase()
  if (lower.startsWith('blob:') || lower.startsWith('data:')) return false
  return lower.startsWith('https://') || lower.startsWith('http://') || trimmed.startsWith('/')
}

function createId(prefix: string): string {
  return `${prefix}-${createClientId().slice(0, 8)}`
}

export function createDirectorCharacter(index = 0): DirectorCharacter {
  const letter = index < 26 ? String.fromCharCode(65 + index) : String(index + 1)
  const offsetX = index === 0 ? 0 : (index % 2 === 1 ? -1.2 : 1.2) * Math.ceil(index / 2)
  return {
    id: createId('char'),
    name: `角色${letter}`,
    color: CHARACTER_COLORS[index % CHARACTER_COLORS.length] ?? '#5b8def',
    position: { x: Math.round(offsetX * 100) / 100, y: 0, z: 0 },
    rotation: { x: 0, y: 0, z: 0 },
    scale: 1,
    posePreset: 'standing',
  }
}

export function createDirectorCamera(index = 0): DirectorCamera {
  return {
    id: createId('cam'),
    name: `机位${index + 1}`,
    position: { x: index === 0 ? 0 : 2.5 * (index % 2 === 1 ? 1 : -1), y: 1.55, z: index === 0 ? 4.2 : 3.6 },
    lookAt: { x: 0, y: 1.15, z: 0 },
    followCharacterId: null,
    fov: 50,
    motion: {
      preset: 'static',
      durationSeconds: 5,
      intensity: 1,
      direction: 1,
      easing: 'smooth',
    },
  }
}

export function createDirectorProp(index = 0, shape: DirectorPropShape = 'box'): DirectorProp {
  const shapeLabels: Record<DirectorPropShape, string> = {
    box: '方体',
    cylinder: '圆柱',
    sphere: '球体',
    plane: '背景板',
  }
  return {
    id: createId('prop'),
    name: `${shapeLabels[shape]}${index + 1}`,
    shape,
    position: { x: 1.8, y: shape === 'plane' ? 1.5 : 0.5, z: -1.2 },
    rotation: { x: 0, y: 0, z: 0 },
    scale: shape === 'plane' ? { x: 4, y: 3, z: 0.1 } : { x: 1, y: 1, z: 1 },
    color: '#6b7280',
  }
}

export function createDefaultDirectorEnvironment(): DirectorEnvironment {
  return {
    skyColor: '#141821',
    groundOpacity: 0.45,
    groundHeight: 0,
    showGrid: true,
    snapToGrid: false,
    showCharacterLabels: true,
    hideHelpersOnExport: true,
    panoramaRotationY: 0,
    panoramaRadius: 30,
    lightAzimuth: 42,
    lightElevation: 55,
  }
}

export function createDefaultDirectorScene(): DirectorSceneState {
  const charA = createDirectorCharacter(0)
  const cam1 = createDirectorCamera(0)
  return {
    schemaVersion: 1,
    aspectRatio: '16:9',
    activeCameraId: cam1.id,
    environment: createDefaultDirectorEnvironment(),
    characters: [charA],
    props: [],
    cameras: [cam1],
    shots: [],
  }
}

export function cloneDirectorScene(scene: DirectorSceneState): DirectorSceneState {
  return JSON.parse(JSON.stringify(scene)) as DirectorSceneState
}

export function sanitizeDirectorScene(raw: unknown): DirectorSceneState | undefined {
  if (!isRecord(raw)) return undefined

  const aspectRatio: DirectorAspectRatio = typeof raw.aspectRatio === 'string' && ASPECT_SET.has(raw.aspectRatio)
    ? (raw.aspectRatio as DirectorAspectRatio)
    : '16:9'

  const defaultEnv = createDefaultDirectorEnvironment()
  const rawEnv = isRecord(raw.environment) ? raw.environment : {}
  const environment: DirectorEnvironment = {
    skyColor: sanitizeHexColor(rawEnv.skyColor, defaultEnv.skyColor),
    groundOpacity: clampNumber(rawEnv.groundOpacity, defaultEnv.groundOpacity, 0, 1),
    groundHeight: clampNumber(rawEnv.groundHeight, defaultEnv.groundHeight, -10, 10),
    showGrid: typeof rawEnv.showGrid === 'boolean' ? rawEnv.showGrid : defaultEnv.showGrid,
    snapToGrid: typeof rawEnv.snapToGrid === 'boolean' ? rawEnv.snapToGrid : defaultEnv.snapToGrid,
    showCharacterLabels:
      typeof rawEnv.showCharacterLabels === 'boolean' ? rawEnv.showCharacterLabels : defaultEnv.showCharacterLabels,
    hideHelpersOnExport:
      typeof rawEnv.hideHelpersOnExport === 'boolean' ? rawEnv.hideHelpersOnExport : defaultEnv.hideHelpersOnExport,
    ...(isPersistedDirectorUrl(rawEnv.panoramaUrl) ? { panoramaUrl: rawEnv.panoramaUrl.trim() } : {}),
    panoramaRotationY: clampNumber(rawEnv.panoramaRotationY, defaultEnv.panoramaRotationY, -180, 180),
    panoramaRadius: clampNumber(rawEnv.panoramaRadius, defaultEnv.panoramaRadius, 10, 60),
    lightAzimuth: clampNumber(rawEnv.lightAzimuth, defaultEnv.lightAzimuth, -180, 180),
    lightElevation: clampNumber(rawEnv.lightElevation, defaultEnv.lightElevation, 5, 89),
  }

  const seenCharIds = new Set<string>()
  const characters: DirectorCharacter[] = []
  if (Array.isArray(raw.characters)) {
    for (const item of raw.characters) {
      if (characters.length >= MAX_DIRECTOR_CHARACTERS || !isRecord(item)) continue
      const id = typeof item.id === 'string' && item.id.trim() ? item.id.trim().slice(0, 48) : createId('char')
      if (seenCharIds.has(id)) continue
      seenCharIds.add(id)

      const poseOverrides: DirectorPoseMap = {}
      if (isRecord(item.poseOverrides)) {
        for (const [joint, rot] of Object.entries(item.poseOverrides)) {
          if (!JOINT_SET.has(joint)) continue
          poseOverrides[joint as DirectorJointName] = sanitizeVec3(rot, { x: 0, y: 0, z: 0 }, -Math.PI, Math.PI)
        }
      }

      const hiddenParts = Array.isArray(item.hiddenParts)
        ? item.hiddenParts.filter((part): part is DirectorJointName => typeof part === 'string' && JOINT_SET.has(part))
        : []

      characters.push({
        id,
        name: typeof item.name === 'string' && item.name.trim()
          ? item.name.trim().slice(0, 32)
          : `角色${characters.length + 1}`,
        color: sanitizeHexColor(item.color, CHARACTER_COLORS[characters.length % CHARACTER_COLORS.length] ?? '#5b8def'),
        position: sanitizeVec3(item.position, { x: 0, y: 0, z: 0 }, -50, 50),
        rotation: sanitizeVec3(item.rotation, { x: 0, y: 0, z: 0 }, -Math.PI * 2, Math.PI * 2),
        scale: clampNumber(item.scale, 1, 0.3, 3),
        posePreset: typeof item.posePreset === 'string' && POSE_SET.has(item.posePreset)
          ? (item.posePreset as DirectorPosePreset)
          : 'standing',
        ...(Object.keys(poseOverrides).length ? { poseOverrides } : {}),
        ...(hiddenParts.length ? { hiddenParts } : {}),
      })
    }
  }

  const seenPropIds = new Set<string>()
  const props: DirectorProp[] = []
  if (Array.isArray(raw.props)) {
    for (const item of raw.props) {
      if (props.length >= MAX_DIRECTOR_PROPS || !isRecord(item)) continue
      const id = typeof item.id === 'string' && item.id.trim() ? item.id.trim().slice(0, 48) : createId('prop')
      if (seenPropIds.has(id)) continue
      seenPropIds.add(id)
      props.push({
        id,
        name: typeof item.name === 'string' && item.name.trim()
          ? item.name.trim().slice(0, 32)
          : `道具${props.length + 1}`,
        shape: typeof item.shape === 'string' && SHAPE_SET.has(item.shape)
          ? (item.shape as DirectorPropShape)
          : 'box',
        position: sanitizeVec3(item.position, { x: 0, y: 0.5, z: 0 }, -50, 50),
        rotation: sanitizeVec3(item.rotation, { x: 0, y: 0, z: 0 }, -Math.PI * 2, Math.PI * 2),
        scale: sanitizeVec3(item.scale, { x: 1, y: 1, z: 1 }, 0.05, 40),
        color: sanitizeHexColor(item.color, '#6b7280'),
      })
    }
  }

  const seenCamIds = new Set<string>()
  const cameras: DirectorCamera[] = []
  if (Array.isArray(raw.cameras)) {
    for (const item of raw.cameras) {
      if (cameras.length >= MAX_DIRECTOR_CAMERAS || !isRecord(item)) continue
      const id = typeof item.id === 'string' && item.id.trim() ? item.id.trim().slice(0, 48) : createId('cam')
      if (seenCamIds.has(id)) continue
      seenCamIds.add(id)
      const rawMotion = isRecord(item.motion) ? item.motion : {}
      const followId = typeof item.followCharacterId === 'string' && seenCharIds.has(item.followCharacterId)
        ? item.followCharacterId
        : null
      cameras.push({
        id,
        name: typeof item.name === 'string' && item.name.trim()
          ? item.name.trim().slice(0, 32)
          : `机位${cameras.length + 1}`,
        position: sanitizeVec3(item.position, { x: 0, y: 1.55, z: 4.2 }, -80, 80),
        lookAt: sanitizeVec3(item.lookAt, { x: 0, y: 1.15, z: 0 }, -80, 80),
        followCharacterId: followId,
        fov: clampNumber(item.fov, 50, 18, 90),
        motion: {
          preset: typeof rawMotion.preset === 'string' && MOTION_SET.has(rawMotion.preset)
            ? (rawMotion.preset as DirectorMotionPreset)
            : 'static',
          durationSeconds: Math.round(clampNumber(rawMotion.durationSeconds, 5, 3, 15)),
          intensity: clampNumber(rawMotion.intensity, 1, 0.2, 2),
          direction: rawMotion.direction === -1 ? -1 : 1,
          easing: rawMotion.easing === 'linear' ? 'linear' : 'smooth',
        },
      })
    }
  }
  if (cameras.length === 0) {
    cameras.push(createDirectorCamera(0))
  }

  const activeCameraId = typeof raw.activeCameraId === 'string' && cameras.some((cam) => cam.id === raw.activeCameraId)
    ? raw.activeCameraId
    : cameras[0]!.id

  const shots: DirectorShotItem[] = []
  if (Array.isArray(raw.shots)) {
    for (const item of raw.shots) {
      if (shots.length >= MAX_DIRECTOR_SHOTS || !isRecord(item)) continue
      if (!isPersistedDirectorUrl(item.previewUrl)) continue
      shots.push({
        id: typeof item.id === 'string' && item.id.trim() ? item.id.trim().slice(0, 48) : createId('shot'),
        cameraId: typeof item.cameraId === 'string' ? item.cameraId.slice(0, 48) : activeCameraId,
        name: typeof item.name === 'string' && item.name.trim() ? item.name.trim().slice(0, 64) : '导演台截图',
        previewUrl: item.previewUrl.trim(),
        ...(typeof item.previewKey === 'string' && item.previewKey.trim()
          ? { previewKey: item.previewKey.trim().slice(0, 512) }
          : {}),
        aspectRatio: typeof item.aspectRatio === 'string' && ASPECT_SET.has(item.aspectRatio)
          ? (item.aspectRatio as DirectorAspectRatio)
          : aspectRatio,
        createdAt: typeof item.createdAt === 'string' && item.createdAt.trim()
          ? item.createdAt.trim().slice(0, 64)
          : new Date().toISOString(),
      })
    }
  }

  return {
    schemaVersion: 1,
    aspectRatio,
    activeCameraId,
    environment,
    characters,
    props,
    cameras,
    shots,
    ...(isPersistedDirectorUrl(raw.previewUrl) ? { previewUrl: raw.previewUrl.trim() } : {}),
    ...(typeof raw.previewKey === 'string' && raw.previewKey.trim()
      ? { previewKey: raw.previewKey.trim().slice(0, 512) }
      : {}),
  }
}

export function sanitizeDirectorMeta(raw: unknown): DirectorExportMeta | undefined {
  if (!isRecord(raw)) return undefined
  const sourceNodeId = typeof raw.sourceNodeId === 'string' ? raw.sourceNodeId.trim().slice(0, 64) : ''
  if (!sourceNodeId) return undefined
  const exportKind = raw.exportKind === 'animation' ? 'animation' : raw.exportKind === 'shot' ? 'shot' : undefined
  if (!exportKind) return undefined
  const aspectRatio: DirectorAspectRatio = typeof raw.aspectRatio === 'string' && ASPECT_SET.has(raw.aspectRatio)
    ? (raw.aspectRatio as DirectorAspectRatio)
    : '16:9'
  const motionPreset = typeof raw.motionPreset === 'string' && MOTION_SET.has(raw.motionPreset)
    ? (raw.motionPreset as DirectorMotionPreset)
    : undefined
  const characterNames = Array.isArray(raw.characterNames)
    ? raw.characterNames
        .filter((item): item is string => typeof item === 'string' && Boolean(item.trim()))
        .map((item) => item.trim().slice(0, 32))
        .slice(0, 16)
    : []
  return {
    sourceNodeId,
    exportKind,
    cameraName: typeof raw.cameraName === 'string' && raw.cameraName.trim()
      ? raw.cameraName.trim().slice(0, 32)
      : '机位1',
    aspectRatio,
    fov: clampNumber(raw.fov, 50, 18, 90),
    ...(motionPreset ? { motionPreset } : {}),
    ...(raw.durationSeconds !== undefined
      ? { durationSeconds: Math.round(clampNumber(raw.durationSeconds, 5, 3, 15)) }
      : {}),
    characterNames,
  }
}

export function buildDirectorNodeMeta(
  nodeId: string,
  scene: DirectorSceneState,
  exportKind: 'shot' | 'animation' = 'shot',
): DirectorExportMeta {
  const cam = scene.cameras.find((item) => item.id === scene.activeCameraId) ?? scene.cameras[0]
  return {
    sourceNodeId: nodeId,
    exportKind,
    cameraName: cam?.name || '机位1',
    aspectRatio: scene.aspectRatio,
    fov: cam?.fov ?? 50,
    motionPreset: cam?.motion.preset,
    durationSeconds: cam ? Math.round(cam.motion.durationSeconds) : 5,
    characterNames: scene.characters.map((item) => item.name),
  }
}

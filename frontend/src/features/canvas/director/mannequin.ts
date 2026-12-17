import {
  BoxGeometry,
  CanvasTexture,
  Color,
  CylinderGeometry,
  Euler,
  Group,
  Mesh,
  MeshStandardMaterial,
  Object3D,
  Quaternion,
  SkinnedMesh,
  SphereGeometry,
  Sprite,
  SpriteMaterial,
  SRGBColorSpace,
  Vector3,
} from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import * as SkeletonUtils from 'three/examples/jsm/utils/SkeletonUtils.js'
import { DIRECTOR_POSE_MAP } from './presets.ts'
import type { DirectorCharacter, DirectorJointName } from './types.ts'

export const DIRECTOR_MANNEQUIN_GLB_URL = '/models/director-mannequin.glb'

const MIXAMO_BONE_SUFFIXES: Record<DirectorJointName, string> = {
  hips: 'hips',
  spine: 'spine1',
  neck: 'neck',
  head: 'head',
  leftShoulder: 'leftarm',
  leftElbow: 'leftforearm',
  leftWrist: 'lefthand',
  rightShoulder: 'rightarm',
  rightElbow: 'rightforearm',
  rightWrist: 'righthand',
  leftHip: 'leftupleg',
  leftKnee: 'leftleg',
  leftAnkle: 'leftfoot',
  rightHip: 'rightupleg',
  rightKnee: 'rightleg',
  rightAnkle: 'rightfoot',
}

function normalizeBoneName(name: string): string {
  return name.toLowerCase().replace(/^mixamorig[:_]?/, '').replace(/[^a-z0-9]/g, '')
}

const AXIS_Z = new Vector3(0, 0, 1)
const Q_HANG_LEFT = new Quaternion().setFromAxisAngle(AXIS_Z, -1.36)
const Q_HANG_RIGHT = new Quaternion().setFromAxisAngle(AXIS_Z, 1.36)

let cachedTemplate: Object3D | null = null
let templatePromise: Promise<Object3D | null> | null = null

export function getCachedMannequinTemplate(): Object3D | null {
  return cachedTemplate
}

export function preloadDirectorMannequinTemplate(): Promise<Object3D | null> {
  if (cachedTemplate) return Promise.resolve(cachedTemplate)
  if (!templatePromise) {
    templatePromise = new Promise<Object3D | null>((resolve) => {
      const loader = new GLTFLoader()
      loader.load(
        DIRECTOR_MANNEQUIN_GLB_URL,
        (gltf) => {
          cachedTemplate = gltf.scene
          resolve(cachedTemplate)
        },
        undefined,
        () => {
          resolve(null)
        },
      )
    })
  }
  return templatePromise
}

export interface MannequinHandle {
  root: Group
  isGlb: boolean
  joints: Partial<Record<DirectorJointName, Object3D>>
  lowerSpine?: Object3D
  surfaceMaterial: MeshStandardMaterial
  jointMaterial: MeshStandardMaterial
  labelSprite: Sprite
  labelTexture: CanvasTexture
  labelText: string
  ownsGeometries: boolean
}

function drawLabelTexture(name: string, color: string): CanvasTexture {
  const canvas = document.createElement('canvas')
  canvas.width = 256
  canvas.height = 64
  const ctx = canvas.getContext('2d')
  if (ctx) {
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    ctx.fillStyle = 'rgba(12, 15, 22, 0.84)'
    ctx.beginPath()
    ctx.roundRect(24, 10, 208, 44, 22)
    ctx.fill()
    ctx.strokeStyle = color
    ctx.lineWidth = 3
    ctx.stroke()
    ctx.fillStyle = '#f8fafc'
    ctx.font = '600 24px system-ui, -apple-system, sans-serif'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText(name.slice(0, 10), 128, 33)
  }
  const texture = new CanvasTexture(canvas)
  texture.colorSpace = SRGBColorSpace
  texture.needsUpdate = true
  return texture
}

function makeLabelSprite(character: DirectorCharacter): { sprite: Sprite; texture: CanvasTexture } {
  const texture = drawLabelTexture(character.name, character.color)
  const mat = new SpriteMaterial({ map: texture, transparent: true, depthTest: false })
  const sprite = new Sprite(mat)
  sprite.position.set(0, 1.92, 0)
  sprite.scale.set(0.42, 0.105, 1)
  sprite.userData = { isHelperLabel: true }
  return { sprite, texture }
}

function computeJointColor(hex: string): Color {
  return new Color(hex).multiplyScalar(0.32)
}

function buildGlbMannequin(character: DirectorCharacter, template: Object3D): MannequinHandle {
  const root = new Group()
  root.name = `character:${character.id}`
  root.userData = { entityKind: 'character', entityId: character.id }

  const surfaceMaterial = new MeshStandardMaterial({
    color: new Color(character.color),
    roughness: 0.5,
    metalness: 0.12,
  })
  const jointMaterial = new MeshStandardMaterial({
    color: computeJointColor(character.color),
    roughness: 0.42,
    metalness: 0.32,
  })

  const cloned = SkeletonUtils.clone(template)
  cloned.traverse((obj: Object3D) => {
    if (obj instanceof SkinnedMesh || obj instanceof Mesh) {
      obj.castShadow = true
      obj.receiveShadow = true
      obj.frustumCulled = false
      const matName = Array.isArray(obj.material)
        ? obj.material.map((m) => m.name).join(' ')
        : (obj.material?.name ?? '')
      const isJointMesh = /joint/i.test(obj.name) || /joint/i.test(matName)
      obj.material = isJointMesh ? jointMaterial : surfaceMaterial
    }
  })
  root.add(cloned)

  const boneByNormalized = new Map<string, Object3D>()
  cloned.traverse((obj: Object3D) => {
    if (obj.name) {
      const key = normalizeBoneName(obj.name)
      if (key && !boneByNormalized.has(key)) {
        boneByNormalized.set(key, obj)
      }
    }
  })

  const joints: Partial<Record<DirectorJointName, Object3D>> = {}
  for (const [jointKey, suffix] of Object.entries(MIXAMO_BONE_SUFFIXES) as [DirectorJointName, string][]) {
    const bone = boneByNormalized.get(suffix)
    if (bone) joints[jointKey] = bone
  }
  const lowerSpine = boneByNormalized.get('spine')

  const { sprite: labelSprite, texture: labelTexture } = makeLabelSprite(character)
  root.add(labelSprite)

  const handle: MannequinHandle = {
    root,
    isGlb: true,
    joints,
    lowerSpine,
    surfaceMaterial,
    jointMaterial,
    labelSprite,
    labelTexture,
    labelText: character.name,
    ownsGeometries: false,
  }
  syncDirectorMannequin(handle, character, true)
  return handle
}

function addFallbackPart(
  parent: Object3D,
  geometry: BoxGeometry | CylinderGeometry | SphereGeometry,
  material: MeshStandardMaterial,
  pos: [number, number, number],
): Mesh {
  const mesh = new Mesh(geometry, material)
  mesh.position.set(pos[0], pos[1], pos[2])
  mesh.castShadow = true
  mesh.receiveShadow = true
  parent.add(mesh)
  return mesh
}

/** 仅在 GLB 模型尚未加载完成前的瞬时占位回退 */
function buildFallbackMannequin(character: DirectorCharacter): MannequinHandle {
  const root = new Group()
  root.name = `character:${character.id}`
  root.userData = { entityKind: 'character', entityId: character.id }

  const surfaceMaterial = new MeshStandardMaterial({
    color: new Color(character.color),
    roughness: 0.5,
    metalness: 0.12,
  })
  const jointMaterial = new MeshStandardMaterial({
    color: computeJointColor(character.color),
    roughness: 0.42,
    metalness: 0.32,
  })

  const makeJoint = (name: DirectorJointName, x: number, y: number, z: number): Group => {
    const g = new Group()
    g.name = name
    g.position.set(x, y, z)
    return g
  }

  const hips = makeJoint('hips', 0, 0.96, 0)
  addFallbackPart(hips, new CylinderGeometry(0.12, 0.11, 0.14, 12), surfaceMaterial, [0, 0, 0])
  root.add(hips)

  const spine = makeJoint('spine', 0, 0.1, 0)
  addFallbackPart(spine, new CylinderGeometry(0.16, 0.11, 0.36, 12), surfaceMaterial, [0, 0.2, 0])
  hips.add(spine)

  const neck = makeJoint('neck', 0, 0.41, 0)
  addFallbackPart(neck, new CylinderGeometry(0.045, 0.05, 0.09, 10), jointMaterial, [0, 0.04, 0])
  spine.add(neck)

  const head = makeJoint('head', 0, 0.09, 0)
  addFallbackPart(head, new SphereGeometry(0.105, 14, 12), surfaceMaterial, [0, 0.11, 0])
  neck.add(head)

  const leftShoulder = makeJoint('leftShoulder', 0.2, 0.36, 0)
  addFallbackPart(leftShoulder, new CylinderGeometry(0.045, 0.038, 0.26, 10), surfaceMaterial, [0, -0.14, 0])
  spine.add(leftShoulder)
  const leftElbow = makeJoint('leftElbow', 0, -0.28, 0)
  addFallbackPart(leftElbow, new CylinderGeometry(0.038, 0.03, 0.25, 10), surfaceMaterial, [0, -0.13, 0])
  leftShoulder.add(leftElbow)
  const leftWrist = makeJoint('leftWrist', 0, -0.26, 0)
  leftElbow.add(leftWrist)

  const rightShoulder = makeJoint('rightShoulder', -0.2, 0.36, 0)
  addFallbackPart(rightShoulder, new CylinderGeometry(0.045, 0.038, 0.26, 10), surfaceMaterial, [0, -0.14, 0])
  spine.add(rightShoulder)
  const rightElbow = makeJoint('rightElbow', 0, -0.28, 0)
  addFallbackPart(rightElbow, new CylinderGeometry(0.038, 0.03, 0.25, 10), surfaceMaterial, [0, -0.13, 0])
  rightShoulder.add(rightElbow)
  const rightWrist = makeJoint('rightWrist', 0, -0.26, 0)
  rightElbow.add(rightWrist)

  const leftHip = makeJoint('leftHip', 0.095, -0.04, 0)
  addFallbackPart(leftHip, new CylinderGeometry(0.068, 0.052, 0.4, 10), surfaceMaterial, [0, -0.21, 0])
  hips.add(leftHip)
  const leftKnee = makeJoint('leftKnee', 0, -0.43, 0)
  addFallbackPart(leftKnee, new CylinderGeometry(0.05, 0.038, 0.4, 10), surfaceMaterial, [0, -0.21, 0])
  leftHip.add(leftKnee)
  const leftAnkle = makeJoint('leftAnkle', 0, -0.43, 0)
  leftKnee.add(leftAnkle)

  const rightHip = makeJoint('rightHip', -0.095, -0.04, 0)
  addFallbackPart(rightHip, new CylinderGeometry(0.068, 0.052, 0.4, 10), surfaceMaterial, [0, -0.21, 0])
  hips.add(rightHip)
  const rightKnee = makeJoint('rightKnee', 0, -0.43, 0)
  addFallbackPart(rightKnee, new CylinderGeometry(0.05, 0.038, 0.4, 10), surfaceMaterial, [0, -0.21, 0])
  rightHip.add(rightKnee)
  const rightAnkle = makeJoint('rightAnkle', 0, -0.43, 0)
  rightKnee.add(rightAnkle)

  const { sprite: labelSprite, texture: labelTexture } = makeLabelSprite(character)
  root.add(labelSprite)

  const handle: MannequinHandle = {
    root,
    isGlb: false,
    joints: {
      hips,
      spine,
      neck,
      head,
      leftShoulder,
      leftElbow,
      leftWrist,
      rightShoulder,
      rightElbow,
      rightWrist,
      leftHip,
      leftKnee,
      leftAnkle,
      rightHip,
      rightKnee,
      rightAnkle,
    },
    surfaceMaterial,
    jointMaterial,
    labelSprite,
    labelTexture,
    labelText: character.name,
    ownsGeometries: true,
  }
  syncDirectorMannequin(handle, character, true)
  return handle
}

export function createDirectorMannequin(
  character: DirectorCharacter,
  template?: Object3D | null,
): MannequinHandle {
  const resolved = template ?? cachedTemplate
  if (resolved) {
    return buildGlbMannequin(character, resolved)
  }
  return buildFallbackMannequin(character)
}

function applyGlbJointPose(handle: MannequinHandle, character: DirectorCharacter): void {
  const presetJoints = DIRECTOR_POSE_MAP[character.posePreset]?.joints ?? {}
  const overrides = character.poseOverrides ?? {}
  const read = (name: DirectorJointName) => overrides[name] ?? presetJoints[name] ?? { x: 0, y: 0, z: 0 }

  // 骨盆与脊柱（将脊柱弯折平顺分摊到 Spine 与 Spine1，更自然）
  const hipsRot = read('hips')
  handle.joints.hips?.rotation.set(hipsRot.x, hipsRot.y, hipsRot.z)

  const spineRot = read('spine')
  handle.lowerSpine?.rotation.set(spineRot.x * 0.4, spineRot.y * 0.4, spineRot.z * 0.4)
  handle.joints.spine?.rotation.set(spineRot.x * 0.6, spineRot.y * 0.6, spineRot.z * 0.6)

  const neckRot = read('neck')
  handle.joints.neck?.rotation.set(neckRot.x, neckRot.y, neckRot.z)

  const headRot = read('head')
  handle.joints.head?.rotation.set(headRot.x, headRot.y, headRot.z)

  // 左右肩：先从 T-pose 垂臂（Q_HANG_*），再在躯干空间左乘姿势旋转
  const lSh = read('leftShoulder')
  if (handle.joints.leftShoulder) {
    const qDelta = new Quaternion().setFromEuler(new Euler(lSh.x, lSh.y, lSh.z, 'XYZ'))
    handle.joints.leftShoulder.quaternion.copy(qDelta).multiply(Q_HANG_LEFT)
  }
  const rSh = read('rightShoulder')
  if (handle.joints.rightShoulder) {
    const qDelta = new Quaternion().setFromEuler(new Euler(rSh.x, rSh.y, rSh.z, 'XYZ'))
    handle.joints.rightShoulder.quaternion.copy(qDelta).multiply(Q_HANG_RIGHT)
  }

  // 左右肘：在 Mixamo 前臂本地空间中，绕 Y 轴向前屈肘（左负右正），绕 Z 轴向胸前内收
  const lEl = read('leftElbow')
  handle.joints.leftElbow?.rotation.set(0, lEl.x, lEl.z)

  const rEl = read('rightElbow')
  handle.joints.rightElbow?.rotation.set(0, -rEl.x, rEl.z)

  const lWr = read('leftWrist')
  handle.joints.leftWrist?.rotation.set(lWr.x, lWr.y, lWr.z)

  const rWr = read('rightWrist')
  handle.joints.rightWrist?.rotation.set(rWr.x, rWr.y, rWr.z)

  // 左右腿：Xbot 腿部朝向 -Y，坐标轴与预设完全一致
  for (const name of ['leftHip', 'leftKnee', 'leftAnkle', 'rightHip', 'rightKnee', 'rightAnkle'] as const) {
    const rot = read(name)
    handle.joints[name]?.rotation.set(rot.x, rot.y, rot.z)
  }
}

export function syncDirectorMannequin(
  handle: MannequinHandle,
  character: DirectorCharacter,
  showLabel: boolean,
): void {
  handle.root.position.set(character.position.x, character.position.y, character.position.z)
  handle.root.rotation.set(character.rotation.x, character.rotation.y, character.rotation.z)
  handle.root.scale.setScalar(character.scale)

  const nextColor = character.color.toLowerCase()
  const colorChanged = `#${handle.surfaceMaterial.color.getHexString()}` !== nextColor
  if (colorChanged) {
    handle.surfaceMaterial.color.set(nextColor)
    handle.jointMaterial.color.copy(computeJointColor(nextColor))
  }

  if (handle.labelText !== character.name || colorChanged) {
    handle.labelTexture.dispose()
    const nextTex = drawLabelTexture(character.name, character.color)
    handle.labelTexture = nextTex
    const mat = handle.labelSprite.material as SpriteMaterial
    mat.map = nextTex
    mat.needsUpdate = true
    handle.labelText = character.name
  }
  handle.labelSprite.visible = showLabel

  if (handle.isGlb) {
    applyGlbJointPose(handle, character)
    return
  }

  const presetJoints = DIRECTOR_POSE_MAP[character.posePreset]?.joints ?? {}
  const overrides = character.poseOverrides ?? {}
  const hiddenSet = new Set(character.hiddenParts ?? [])
  for (const [name, jointObj] of Object.entries(handle.joints) as [DirectorJointName, Object3D | undefined][]) {
    if (!jointObj) continue
    const rot = overrides[name] ?? presetJoints[name]
    if (rot) jointObj.rotation.set(rot.x, rot.y, rot.z)
    else jointObj.rotation.set(0, 0, 0)
    jointObj.visible = !hiddenSet.has(name)
  }
}

export function disposeDirectorMannequin(handle: MannequinHandle): void {
  if (handle.ownsGeometries) {
    handle.root.traverse((obj: Object3D) => {
      if (obj instanceof Mesh) {
        obj.geometry.dispose()
      }
    })
  }
  handle.surfaceMaterial.dispose()
  handle.jointMaterial.dispose()
  handle.labelTexture.dispose()
  ;(handle.labelSprite.material as SpriteMaterial).dispose()
}

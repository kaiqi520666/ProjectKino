import type {
  DirectorAspectRatio,
  DirectorExportMeta,
  DirectorJointName,
  DirectorMotionPreset,
  DirectorPoseMap,
  DirectorPosePreset,
} from './types.ts'

export interface DirectorPosePresetDef {
  id: DirectorPosePreset
  label: string
  joints: DirectorPoseMap
}

export interface DirectorMotionPresetDef {
  id: DirectorMotionPreset
  label: string
  promptPhrase: string
}

export interface DirectorJointSliderDef {
  joint: DirectorJointName
  label: string
  axis: 'x' | 'y' | 'z'
  axisLabel: string
  min: number
  max: number
}

export interface DirectorJointGroupDef {
  group: string
  sliders: DirectorJointSliderDef[]
}

const r = (deg: number) => Math.round((deg * Math.PI) / 180 * 1000) / 1000

export const DIRECTOR_POSE_PRESETS: readonly DirectorPosePresetDef[] = [
  { id: 'standing', label: '站立', joints: {} },
  {
    id: 't_pose',
    label: 'T型',
    joints: {
      leftShoulder: { x: 0, y: 0, z: r(88) },
      rightShoulder: { x: 0, y: 0, z: r(-88) },
    },
  },
  {
    id: 'walking',
    label: '行走',
    joints: {
      spine: { x: r(5), y: r(-6), z: 0 },
      leftHip: { x: r(-26), y: 0, z: 0 },
      leftKnee: { x: r(18), y: 0, z: 0 },
      rightHip: { x: r(22), y: 0, z: 0 },
      rightKnee: { x: r(24), y: 0, z: 0 },
      leftShoulder: { x: r(22), y: 0, z: r(6) },
      leftElbow: { x: r(-20), y: 0, z: 0 },
      rightShoulder: { x: r(-24), y: 0, z: r(-6) },
      rightElbow: { x: r(-28), y: 0, z: 0 },
    },
  },
  {
    id: 'running',
    label: '跑步',
    joints: {
      hips: { x: r(12), y: 0, z: 0 },
      spine: { x: r(12), y: r(-10), z: 0 },
      leftHip: { x: r(-55), y: 0, z: 0 },
      leftKnee: { x: r(52), y: 0, z: 0 },
      rightHip: { x: r(40), y: 0, z: 0 },
      rightKnee: { x: r(68), y: 0, z: 0 },
      leftShoulder: { x: r(48), y: 0, z: r(10) },
      leftElbow: { x: r(-80), y: 0, z: 0 },
      rightShoulder: { x: r(-58), y: 0, z: r(-10) },
      rightElbow: { x: r(-85), y: 0, z: 0 },
    },
  },
  {
    id: 'sitting',
    label: '坐姿',
    joints: {
      spine: { x: r(4), y: 0, z: 0 },
      leftHip: { x: r(-88), y: r(6), z: 0 },
      leftKnee: { x: r(88), y: 0, z: 0 },
      rightHip: { x: r(-88), y: r(-6), z: 0 },
      rightKnee: { x: r(88), y: 0, z: 0 },
      leftShoulder: { x: r(-28), y: 0, z: r(8) },
      leftElbow: { x: r(-42), y: 0, z: 0 },
      rightShoulder: { x: r(-28), y: 0, z: r(-8) },
      rightElbow: { x: r(-42), y: 0, z: 0 },
    },
  },
  {
    id: 'crouching',
    label: '蹲下',
    joints: {
      spine: { x: r(26), y: 0, z: 0 },
      leftHip: { x: r(-110), y: r(10), z: 0 },
      leftKnee: { x: r(122), y: 0, z: 0 },
      rightHip: { x: r(-110), y: r(-10), z: 0 },
      rightKnee: { x: r(122), y: 0, z: 0 },
      leftShoulder: { x: r(-35), y: 0, z: r(10) },
      leftElbow: { x: r(-45), y: 0, z: 0 },
      rightShoulder: { x: r(-35), y: 0, z: r(-10) },
      rightElbow: { x: r(-45), y: 0, z: 0 },
    },
  },
  {
    id: 'kneel_one',
    label: '单膝跪',
    joints: {
      spine: { x: r(10), y: 0, z: 0 },
      leftHip: { x: r(-86), y: 0, z: 0 },
      leftKnee: { x: r(90), y: 0, z: 0 },
      rightHip: { x: r(8), y: 0, z: 0 },
      rightKnee: { x: r(96), y: 0, z: 0 },
      leftShoulder: { x: r(-26), y: 0, z: r(8) },
      leftElbow: { x: r(-38), y: 0, z: 0 },
      rightShoulder: { x: r(8), y: 0, z: r(-8) },
    },
  },
  {
    id: 'kneel_both',
    label: '双膝跪',
    joints: {
      spine: { x: r(6), y: 0, z: 0 },
      leftHip: { x: r(-8), y: 0, z: 0 },
      leftKnee: { x: r(115), y: 0, z: 0 },
      rightHip: { x: r(-8), y: 0, z: 0 },
      rightKnee: { x: r(115), y: 0, z: 0 },
      leftShoulder: { x: r(-12), y: 0, z: r(8) },
      rightShoulder: { x: r(-12), y: 0, z: r(-8) },
    },
  },
  {
    id: 'hands_on_hips',
    label: '叉腰',
    joints: {
      leftShoulder: { x: r(8), y: r(12), z: r(44) },
      leftElbow: { x: r(-18), y: 0, z: r(-84) },
      rightShoulder: { x: r(8), y: r(-12), z: r(-44) },
      rightElbow: { x: r(-18), y: 0, z: r(84) },
      leftHip: { x: 0, y: 0, z: r(5) },
      rightHip: { x: 0, y: 0, z: r(-5) },
    },
  },
  {
    id: 'leaning',
    label: '倚靠',
    joints: {
      hips: { x: r(-8), y: r(12), z: r(-6) },
      spine: { x: r(-6), y: r(-8), z: r(4) },
      head: { x: r(8), y: r(-6), z: r(5) },
      leftShoulder: { x: r(-12), y: 0, z: r(14) },
      leftElbow: { x: r(-70), y: 0, z: r(-26) },
      rightShoulder: { x: r(10), y: 0, z: r(-18) },
      rightElbow: { x: r(-42), y: 0, z: 0 },
      rightHip: { x: r(-18), y: 0, z: r(8) },
      rightKnee: { x: r(24), y: 0, z: 0 },
    },
  },
  {
    id: 'bowing',
    label: '鞠躬',
    joints: {
      spine: { x: r(52), y: 0, z: 0 },
      neck: { x: r(14), y: 0, z: 0 },
      leftShoulder: { x: r(-18), y: 0, z: r(4) },
      rightShoulder: { x: r(-18), y: 0, z: r(-4) },
    },
  },
  {
    id: 'thinking',
    label: '思考',
    joints: {
      head: { x: r(10), y: r(-8), z: r(-6) },
      rightShoulder: { x: r(-68), y: r(-18), z: r(-12) },
      rightElbow: { x: r(-108), y: 0, z: r(20) },
      leftShoulder: { x: r(-34), y: r(28), z: r(14) },
      leftElbow: { x: r(-72), y: 0, z: r(-38) },
    },
  },
  {
    id: 'fighting',
    label: '格斗',
    joints: {
      hips: { x: r(8), y: r(-28), z: 0 },
      spine: { x: r(12), y: r(16), z: 0 },
      head: { x: r(-6), y: r(12), z: 0 },
      leftShoulder: { x: r(-76), y: r(18), z: r(18) },
      leftElbow: { x: r(-96), y: 0, z: 0 },
      rightShoulder: { x: r(-58), y: r(-16), z: r(-22) },
      rightElbow: { x: r(-104), y: 0, z: 0 },
      leftHip: { x: r(-28), y: r(12), z: r(10) },
      leftKnee: { x: r(32), y: 0, z: 0 },
      rightHip: { x: r(20), y: r(-10), z: r(-10) },
      rightKnee: { x: r(26), y: 0, z: 0 },
    },
  },
  {
    id: 'kicking',
    label: '踢球',
    joints: {
      spine: { x: r(-12), y: r(18), z: r(-8) },
      rightHip: { x: r(-82), y: 0, z: r(-8) },
      rightKnee: { x: r(18), y: 0, z: 0 },
      leftHip: { x: r(12), y: 0, z: r(4) },
      leftKnee: { x: r(14), y: 0, z: 0 },
      leftShoulder: { x: r(-22), y: 0, z: r(44) },
      rightShoulder: { x: r(26), y: 0, z: r(-38) },
    },
  },
  {
    id: 'throwing',
    label: '投掷',
    joints: {
      spine: { x: r(-8), y: r(-32), z: 0 },
      head: { x: 0, y: r(28), z: 0 },
      rightShoulder: { x: r(-132), y: r(-20), z: r(-38) },
      rightElbow: { x: r(-68), y: 0, z: 0 },
      leftShoulder: { x: r(-72), y: r(24), z: r(26) },
      leftElbow: { x: r(-22), y: 0, z: 0 },
      leftHip: { x: r(-22), y: 0, z: r(6) },
      rightHip: { x: r(20), y: 0, z: r(-6) },
    },
  },
  {
    id: 'pushing',
    label: '推进',
    joints: {
      hips: { x: r(18), y: 0, z: 0 },
      spine: { x: r(20), y: 0, z: 0 },
      leftShoulder: { x: r(-88), y: 0, z: r(8) },
      leftElbow: { x: r(-22), y: 0, z: 0 },
      rightShoulder: { x: r(-88), y: 0, z: r(-8) },
      rightElbow: { x: r(-22), y: 0, z: 0 },
      leftHip: { x: r(-32), y: 0, z: 0 },
      leftKnee: { x: r(34), y: 0, z: 0 },
      rightHip: { x: r(28), y: 0, z: 0 },
      rightKnee: { x: r(16), y: 0, z: 0 },
    },
  },
  {
    id: 'waving',
    label: '招手',
    joints: {
      head: { x: r(-4), y: r(-6), z: r(6) },
      rightShoulder: { x: r(-136), y: 0, z: r(-34) },
      rightElbow: { x: r(-46), y: 0, z: r(20) },
      leftShoulder: { x: r(4), y: 0, z: r(8) },
    },
  },
  {
    id: 'reaching',
    label: '伸手',
    joints: {
      spine: { x: r(12), y: r(-14), z: 0 },
      rightShoulder: { x: r(-94), y: r(-8), z: r(-8) },
      rightElbow: { x: r(-10), y: 0, z: 0 },
      leftShoulder: { x: r(14), y: 0, z: r(12) },
    },
  },
  {
    id: 'arms_crossed',
    label: '抱臂',
    joints: {
      leftShoulder: { x: r(-54), y: r(34), z: r(14) },
      leftElbow: { x: r(-84), y: 0, z: r(-48) },
      rightShoulder: { x: r(-50), y: r(-34), z: r(-14) },
      rightElbow: { x: r(-88), y: 0, z: r(48) },
    },
  },
  {
    id: 'looking_phone',
    label: '看手机',
    joints: {
      neck: { x: r(24), y: 0, z: 0 },
      head: { x: r(18), y: 0, z: 0 },
      leftShoulder: { x: r(-44), y: r(18), z: r(10) },
      leftElbow: { x: r(-88), y: 0, z: r(-18) },
      rightShoulder: { x: r(-44), y: r(-18), z: r(-10) },
      rightElbow: { x: r(-88), y: 0, z: r(18) },
    },
  },
]

export const DIRECTOR_POSE_MAP: Record<DirectorPosePreset, DirectorPosePresetDef> = Object.fromEntries(
  DIRECTOR_POSE_PRESETS.map((item) => [item.id, item]),
) as Record<DirectorPosePreset, DirectorPosePresetDef>

export const DIRECTOR_MOTION_PRESETS: readonly DirectorMotionPresetDef[] = [
  { id: 'static', label: '固定镜头', promptPhrase: '固定机位' },
  { id: 'dolly_in', label: '推近', promptPhrase: '缓慢推近镜头' },
  { id: 'dolly_out', label: '拉远', promptPhrase: '缓慢拉远镜头' },
  { id: 'orbit', label: '环绕', promptPhrase: '环绕运镜' },
  { id: 'arc', label: '半弧', promptPhrase: '半弧绕拍运镜' },
  { id: 'pedestal', label: '升降', promptPhrase: '升降运镜' },
  { id: 'truck', label: '横移', promptPhrase: '横向平移跟拍' },
  { id: 'spiral_up', label: '螺旋上升', promptPhrase: '螺旋上升运镜' },
]

export const DIRECTOR_MOTION_MAP: Record<DirectorMotionPreset, DirectorMotionPresetDef> = Object.fromEntries(
  DIRECTOR_MOTION_PRESETS.map((item) => [item.id, item]),
) as Record<DirectorMotionPreset, DirectorMotionPresetDef>

export const DIRECTOR_JOINT_GROUPS: readonly DirectorJointGroupDef[] = [
  {
    group: '躯干与头部',
    sliders: [
      { joint: 'spine', label: '躯干', axis: 'x', axisLabel: '前倾', min: -1.1, max: 1.4 },
      { joint: 'spine', label: '躯干', axis: 'y', axisLabel: '扭转', min: -1.2, max: 1.2 },
      { joint: 'head', label: '头部', axis: 'x', axisLabel: '点头', min: -0.9, max: 0.9 },
      { joint: 'head', label: '头部', axis: 'y', axisLabel: '转头', min: -1.3, max: 1.3 },
    ],
  },
  {
    group: '手臂',
    sliders: [
      { joint: 'leftShoulder', label: '左肩', axis: 'x', axisLabel: '前举', min: -2.8, max: 1.2 },
      { joint: 'leftShoulder', label: '左肩', axis: 'z', axisLabel: '外展', min: -0.3, max: 2.2 },
      { joint: 'leftElbow', label: '左肘', axis: 'x', axisLabel: '弯曲', min: -2.4, max: 0.1 },
      { joint: 'rightShoulder', label: '右肩', axis: 'x', axisLabel: '前举', min: -2.8, max: 1.2 },
      { joint: 'rightShoulder', label: '右肩', axis: 'z', axisLabel: '外展', min: -2.2, max: 0.3 },
      { joint: 'rightElbow', label: '右肘', axis: 'x', axisLabel: '弯曲', min: -2.4, max: 0.1 },
    ],
  },
  {
    group: '腿部',
    sliders: [
      { joint: 'leftHip', label: '左髋', axis: 'x', axisLabel: '前抬', min: -2.1, max: 1.0 },
      { joint: 'leftKnee', label: '左膝', axis: 'x', axisLabel: '弯曲', min: 0, max: 2.3 },
      { joint: 'rightHip', label: '右髋', axis: 'x', axisLabel: '前抬', min: -2.1, max: 1.0 },
      { joint: 'rightKnee', label: '右膝', axis: 'x', axisLabel: '弯曲', min: 0, max: 2.3 },
    ],
  },
]

export function getAspectNumeric(aspect: DirectorAspectRatio): number {
  const [w, h] = aspect.split(':').map(Number)
  if (!w || !h) return 16 / 9
  return w / h
}

/** 计算短边 720px、偶数对齐（满足 H.264 编码要求）的导出尺寸 */
export function computeDirectorExportSize(
  aspect: DirectorAspectRatio,
  shortSide = 720,
): { width: number; height: number } {
  const ratio = getAspectNumeric(aspect)
  let width: number
  let height: number
  if (ratio >= 1) {
    height = shortSide
    width = Math.round(shortSide * ratio)
  } else {
    width = shortSide
    height = Math.round(shortSide / ratio)
  }
  const even = (n: number) => Math.max(64, Math.round(n / 2) * 2)
  return { width: even(width), height: even(height) }
}

export function buildDirectorPromptSnippet(
  meta: DirectorExportMeta,
  refTag: string,
  options?: { includeMotion?: boolean },
): string {
  const motion = meta.motionPreset ? DIRECTOR_MOTION_MAP[meta.motionPreset] : DIRECTOR_MOTION_MAP.static
  const durText = meta.durationSeconds ? `${meta.durationSeconds}秒` : ''
  if (meta.exportKind === 'animation') {
    return `运镜与镜头调度参考${refTag}（${motion.promptPhrase}${durText ? `，${durText}` : ''}，FOV ${Math.round(meta.fov)}°），人物外观与场景质感请以参考图为准。`
  }
  if (options?.includeMotion && meta.motionPreset && meta.motionPreset !== 'static') {
    return `画面构图、机位视角与人物站位参考${refTag}（${motion.promptPhrase}${durText ? `，${durText}` : ''}，FOV ${Math.round(meta.fov)}°），人物外观与场景质感请以参考图为准。`
  }
  return `画面构图、机位视角与人物站位参考${refTag}（FOV ${Math.round(meta.fov)}°），人物外观与场景质感请以参考图为准。`
}

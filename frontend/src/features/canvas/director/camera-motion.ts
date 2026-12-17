import type { DirectorCamera, DirectorCharacter, Vec3 } from './types.ts'

export interface SampledCameraPose {
  position: Vec3
  lookAt: Vec3
  fov: number
}

function easeProgress(t: number, easing: 'linear' | 'smooth'): number {
  const clamped = Math.min(1, Math.max(0, t))
  if (easing === 'linear') return clamped
  return clamped * clamped * (3 - 2 * clamped)
}

export function resolveCameraLookAt(
  camera: DirectorCamera,
  characters: readonly DirectorCharacter[],
): Vec3 {
  if (camera.followCharacterId) {
    const target = characters.find((item) => item.id === camera.followCharacterId)
    if (target) {
      return {
        x: target.position.x,
        y: target.position.y + 1.25 * target.scale,
        z: target.position.z,
      }
    }
  }
  return { ...camera.lookAt }
}

/**
 * 在归一化进度 progress01 ∈ [0, 1] 下计算相机世界坐标与注视点。
 * 供实时预览播放器与离线 MP4 导出器共用，保证所见即所得。
 */
export function sampleCameraPose(
  camera: DirectorCamera,
  characters: readonly DirectorCharacter[],
  progress01: number,
): SampledCameraPose {
  const lookAt = resolveCameraLookAt(camera, characters)
  const basePos = camera.position
  const { preset, intensity, direction, easing } = camera.motion

  if (preset === 'static') {
    return { position: { ...basePos }, lookAt, fov: camera.fov }
  }

  const u = easeProgress(progress01, easing)
  const dx = basePos.x - lookAt.x
  const dy = basePos.y - lookAt.y
  const dz = basePos.z - lookAt.z
  const dist = Math.max(0.4, Math.hypot(dx, dy, dz))
  const horizDist = Math.max(0.25, Math.hypot(dx, dz))
  const baseAngle = Math.atan2(dx, dz)

  // 水平右向量（沿 XZ 平面垂直于相机朝向）
  const rightX = dz / horizDist
  const rightZ = -dx / horizDist

  let pos: Vec3 = { ...basePos }
  let target: Vec3 = { ...lookAt }

  switch (preset) {
    case 'dolly_in': {
      const travel = Math.min(dist - 0.65, dist * 0.45 * intensity)
      const scale = (dist - travel * u) / dist
      pos = {
        x: lookAt.x + dx * scale,
        y: lookAt.y + dy * scale,
        z: lookAt.z + dz * scale,
      }
      break
    }
    case 'dolly_out': {
      const travel = Math.max(0.8, dist * 0.55 * intensity)
      const scale = (dist + travel * u) / dist
      pos = {
        x: lookAt.x + dx * scale,
        y: lookAt.y + dy * scale,
        z: lookAt.z + dz * scale,
      }
      break
    }
    case 'orbit': {
      const angle = baseAngle + direction * Math.PI * 2 * Math.min(1.5, 0.75 * intensity) * u
      pos = {
        x: lookAt.x + Math.sin(angle) * horizDist,
        y: basePos.y,
        z: lookAt.z + Math.cos(angle) * horizDist,
      }
      break
    }
    case 'arc': {
      const sweep = direction * (Math.PI * 0.65) * intensity
      const angle = baseAngle - sweep * 0.5 + sweep * u
      pos = {
        x: lookAt.x + Math.sin(angle) * horizDist,
        y: basePos.y,
        z: lookAt.z + Math.cos(angle) * horizDist,
      }
      break
    }
    case 'pedestal': {
      const lift = direction * 1.4 * intensity
      const offsetY = lift * (u - 0.5)
      pos = { x: basePos.x, y: Math.max(0.25, basePos.y + offsetY), z: basePos.z }
      target = { x: lookAt.x, y: Math.max(0.2, lookAt.y + offsetY * 0.35), z: lookAt.z }
      break
    }
    case 'truck': {
      const shift = direction * 2.4 * intensity * (u - 0.5)
      pos = { x: basePos.x + rightX * shift, y: basePos.y, z: basePos.z + rightZ * shift }
      target = { x: lookAt.x + rightX * shift * 0.45, y: lookAt.y, z: lookAt.z + rightZ * shift * 0.45 }
      break
    }
    case 'spiral_up': {
      const angle = baseAngle + direction * Math.PI * 1.35 * intensity * u
      const radius = horizDist * (1 + 0.15 * intensity * u)
      const rise = 1.6 * intensity * u
      pos = {
        x: lookAt.x + Math.sin(angle) * radius,
        y: Math.max(0.3, basePos.y + rise),
        z: lookAt.z + Math.cos(angle) * radius,
      }
      break
    }
  }

  return { position: pos, lookAt: target, fov: camera.fov }
}

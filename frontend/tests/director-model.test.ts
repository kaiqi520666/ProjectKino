import assert from 'node:assert/strict'
import test from 'node:test'
import {
  filterModelsByScope,
  type ModelCatalogItemOut,
} from '../src/domain/model-catalog.ts'
import {
  canConnectCanvasKinds,
  createCanvasNode,
  hydrateCanvasGraph,
  serializeCanvasGraph,
} from '../src/features/canvas/canvas-model.ts'
import { sampleCameraPose } from '../src/features/canvas/director/camera-motion.ts'
import {
  buildDirectorPromptSnippet,
  computeDirectorExportSize,
  DIRECTOR_MOTION_PRESETS,
  DIRECTOR_POSE_PRESETS,
} from '../src/features/canvas/director/presets.ts'
import {
  createDefaultDirectorScene,
  createDirectorCamera,
  createDirectorCharacter,
  MAX_DIRECTOR_CHARACTERS,
  sanitizeDirectorMeta,
  sanitizeDirectorScene,
} from '../src/features/canvas/director/types.ts'

test('director scene defaults and sanitization enforce bounds and block blob/data URLs', () => {
  const def = createDefaultDirectorScene()
  assert.equal(def.schemaVersion, 1)
  assert.equal(def.characters.length, 1)
  assert.equal(def.cameras.length, 1)
  assert.equal(def.activeCameraId, def.cameras[0]?.id)

  const dirty = sanitizeDirectorScene({
    aspectRatio: '9:16',
    previewUrl: 'data:image/png;base64,bad',
    environment: {
      skyColor: 'invalid-color',
      panoramaUrl: 'blob:http://localhost/temp',
      panoramaRadius: 999,
      groundOpacity: 2.5,
      hideHelpersOnExport: true,
    },
    characters: Array.from({ length: MAX_DIRECTOR_CHARACTERS + 5 }, (_, i) => ({
      id: `c-${i}`,
      name: `角色${i}`,
      color: '#123456',
      position: { x: 200, y: 0, z: -200 },
      rotation: { x: 0, y: 0, z: 0 },
      scale: 99,
      posePreset: i === 0 ? 'fighting' : 'unknown_pose',
    })),
    cameras: [
      {
        id: 'cam-a',
        name: '主机位',
        position: { x: 0, y: 2, z: 5 },
        lookAt: { x: 0, y: 1, z: 0 },
        fov: 120,
        motion: { preset: 'orbit', durationSeconds: 99, intensity: 9, direction: -1, easing: 'linear' },
      },
    ],
    shots: [
      { id: 's-bad', cameraId: 'cam-a', name: '临时', previewUrl: 'blob:http://localhost/s' },
      {
        id: 's-ok',
        cameraId: 'cam-a',
        name: '机位1-截图01',
        previewUrl: 'https://image.nodepass.net/framedrama/1/images/s1.png',
        aspectRatio: '9:16',
      },
    ],
  })

  assert.ok(dirty)
  assert.equal(dirty.aspectRatio, '9:16')
  assert.equal(dirty.previewUrl, undefined)
  assert.equal(dirty.environment.skyColor, '#141821')
  assert.equal(dirty.environment.panoramaUrl, undefined)
  assert.equal(dirty.environment.panoramaRadius, 60)
  assert.equal(dirty.environment.groundOpacity, 1)
  assert.equal(dirty.characters.length, MAX_DIRECTOR_CHARACTERS)
  assert.equal(dirty.characters[0]?.position.x, 50)
  assert.equal(dirty.characters[0]?.scale, 3)
  assert.equal(dirty.characters[0]?.posePreset, 'fighting')
  assert.equal(dirty.characters[1]?.posePreset, 'standing')
  assert.equal(dirty.cameras[0]?.fov, 90)
  assert.equal(dirty.cameras[0]?.motion.durationSeconds, 15)
  assert.equal(dirty.cameras[0]?.motion.intensity, 2)
  assert.equal(dirty.shots.length, 1)
  assert.equal(dirty.shots[0]?.id, 's-ok')
})

test('director presets, export sizing, and camera motion trajectories work across all presets', () => {
  assert.equal(DIRECTOR_POSE_PRESETS.length, 20)
  assert.equal(DIRECTOR_MOTION_PRESETS.length, 8)

  const landscape = computeDirectorExportSize('16:9', 720)
  assert.equal(landscape.width, 1280)
  assert.equal(landscape.height, 720)
  const portrait = computeDirectorExportSize('9:16', 720)
  assert.equal(portrait.width, 720)
  assert.equal(portrait.height, 1280)
  assert.equal(portrait.width % 2, 0)
  assert.equal(portrait.height % 2, 0)

  const char = createDirectorCharacter(0)
  char.position = { x: 1, y: 0, z: -1 }
  const cam = createDirectorCamera(0)
  cam.followCharacterId = char.id

  for (const preset of DIRECTOR_MOTION_PRESETS) {
    cam.motion.preset = preset.id
    const start = sampleCameraPose(cam, [char], 0)
    const mid = sampleCameraPose(cam, [char], 0.5)
    const end = sampleCameraPose(cam, [char], 1)
    assert.ok(Number.isFinite(start.position.x) && Number.isFinite(mid.position.z) && Number.isFinite(end.position.y))
    if (preset.id === 'dolly_in') {
      const d0 = Math.hypot(start.position.x - start.lookAt.x, start.position.z - start.lookAt.z)
      const d1 = Math.hypot(end.position.x - end.lookAt.x, end.position.z - end.lookAt.z)
      assert.ok(d1 < d0, 'dolly_in should move camera closer to target')
    } else if (preset.id === 'dolly_out') {
      const d0 = Math.hypot(start.position.x - start.lookAt.x, start.position.z - start.lookAt.z)
      const d1 = Math.hypot(end.position.x - end.lookAt.x, end.position.z - end.lookAt.z)
      assert.ok(d1 > d0, 'dolly_out should move camera farther from target')
    } else if (preset.id === 'spiral_up') {
      assert.ok(end.position.y > start.position.y, 'spiral_up should elevate camera')
    }
  }
})

test('canvas connection rules and graph serialization support director node and export meta', () => {
  assert.equal(canConnectCanvasKinds('image', 'director'), true)
  assert.equal(canConnectCanvasKinds('image-generation', 'director'), true)
  assert.equal(canConnectCanvasKinds('video', 'director'), false)
  assert.equal(canConnectCanvasKinds('text', 'director'), false)
  assert.equal(canConnectCanvasKinds('director', 'director'), false)
  assert.equal(canConnectCanvasKinds('director', 'image-generation'), true)
  assert.equal(canConnectCanvasKinds('director', 'video-generation'), true)
  assert.equal(canConnectCanvasKinds('director', 'text'), true)
  assert.equal(canConnectCanvasKinds('director', 'image'), false)

  const directorNode = createCanvasNode('dir-1', 'director', 100, 200)
  const exportedVideo = createCanvasNode('vid-1', 'video', 480, 200, {
    title: '机位1 运镜导出',
    media: { url: 'https://image.nodepass.net/framedrama/1/videos/previs.mp4', name: 'previs.mp4' },
    directorMeta: {
      sourceNodeId: 'dir-1',
      exportKind: 'animation',
      cameraName: '机位1',
      aspectRatio: '16:9',
      fov: 50,
      motionPreset: 'orbit',
      durationSeconds: 5,
      characterNames: ['角色A'],
    },
  })

  const serialized = serializeCanvasGraph(
    [directorNode, exportedVideo],
    [{ id: 'e-exp', source: 'dir-1', target: 'vid-1' }],
  )
  assert.equal(serialized.nodes.length, 2)
  assert.equal(serialized.nodes[0]?.type, 'director')
  assert.ok(serialized.nodes[0]?.data.directorScene)
  assert.equal(serialized.nodes[1]?.data.directorMeta?.motionPreset, 'orbit')
  assert.equal(serialized.edges.length, 1)

  const hydrated = hydrateCanvasGraph(serialized)
  assert.equal(hydrated.nodes[0]?.type, 'director')
  assert.equal(hydrated.nodes[1]?.data.directorMeta?.durationSeconds, 5)

  const cleanMeta = sanitizeDirectorMeta(hydrated.nodes[1]?.data.directorMeta)
  assert.ok(cleanMeta)
  const snippet = buildDirectorPromptSnippet(cleanMeta, '@[视频1]')
  assert.match(snippet, /@\[视频1\]/)
  assert.match(snippet, /环绕运镜/)
})

test('filterModelsByScope separates canvas and studio text models cleanly', () => {
  const models: Pick<ModelCatalogItemOut, 'id' | 'capabilities'>[] = [
    { id: 'or-ds-baidu', capabilities: { scopes: ['studio'] } },
    { id: 'qwen-3.8-omni-flash', capabilities: { scopes: ['canvas'] } },
  ]
  assert.deepEqual(
    filterModelsByScope(models, 'canvas').map((m) => m.id),
    ['qwen-3.8-omni-flash'],
  )
  assert.deepEqual(
    filterModelsByScope(models, 'studio').map((m) => m.id),
    ['or-ds-baidu'],
  )
})

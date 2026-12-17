import { ArrayBufferTarget, Muxer } from 'mp4-muxer'
import {
  AmbientLight,
  BackSide,
  BoxGeometry,
  Color,
  CylinderGeometry,
  DirectionalLight,
  GridHelper,
  HemisphereLight,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  PCFSoftShadowMap,
  PerspectiveCamera,
  PlaneGeometry,
  Scene,
  SphereGeometry,
  SRGBColorSpace,
  Texture,
  TextureLoader,
  WebGLRenderer,
} from 'three'
import { sampleCameraPose } from './camera-motion.ts'
import {
  createDirectorMannequin,
  disposeDirectorMannequin,
  preloadDirectorMannequinTemplate,
  type MannequinHandle,
} from './mannequin.ts'
import { computeDirectorExportSize } from './presets.ts'
import type { DirectorCamera, DirectorProp, DirectorSceneState } from './types.ts'

interface OffscreenStage {
  canvas: HTMLCanvasElement
  renderer: WebGLRenderer
  scene: Scene
  camera: PerspectiveCamera
  dispose: () => void
}

function createPropGeometry(shape: DirectorProp['shape']) {
  switch (shape) {
    case 'cylinder':
      return new CylinderGeometry(0.5, 0.5, 1, 20)
    case 'sphere':
      return new SphereGeometry(0.5, 20, 16)
    case 'plane':
    case 'box':
    default:
      return new BoxGeometry(1, 1, 1)
  }
}

async function loadTextureSafe(url: string): Promise<Texture | null> {
  if (!url) return null
  const loader = new TextureLoader()
  loader.setCrossOrigin('anonymous')
  return new Promise<Texture | null>((resolve) => {
    loader.load(
      url,
      (tex) => {
        tex.colorSpace = SRGBColorSpace
        resolve(tex)
      },
      undefined,
      () => resolve(null),
    )
  })
}

async function buildOffscreenStage(
  sceneState: DirectorSceneState,
  width: number,
  height: number,
  upstreamPanoramaUrl?: string,
): Promise<OffscreenStage> {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height

  const renderer = new WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true })
  renderer.setPixelRatio(1)
  renderer.setSize(width, height, false)
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = PCFSoftShadowMap
  renderer.outputColorSpace = SRGBColorSpace

  const scene = new Scene()
  const env = sceneState.environment
  scene.background = new Color(env.skyColor)

  const camera = new PerspectiveCamera(50, width / height, 0.1, 250)

  scene.add(new AmbientLight('#dbeafe', 0.45))
  scene.add(new HemisphereLight('#e2e8f0', '#1e293b', 0.52))
  const dirLight = new DirectionalLight('#ffffff', 1.45)
  dirLight.castShadow = true
  dirLight.shadow.mapSize.set(1024, 1024)
  const az = (env.lightAzimuth * Math.PI) / 180
  const el = (env.lightElevation * Math.PI) / 180
  dirLight.position.set(
    Math.cos(el) * Math.sin(az) * 14,
    Math.sin(el) * 14,
    Math.cos(el) * Math.cos(az) * 14,
  )
  scene.add(dirLight)
  const rimLight = new DirectionalLight('#93c5fd', 0.65)
  rimLight.position.set(-6, 5, -7)
  scene.add(rimLight)

  const groundMat = new MeshStandardMaterial({
    color: new Color('#1f2633'),
    roughness: 0.9,
    metalness: 0.05,
    transparent: true,
    opacity: env.groundOpacity,
  })
  const groundMesh = new Mesh(new PlaneGeometry(60, 60), groundMat)
  groundMesh.rotation.x = -Math.PI / 2
  groundMesh.position.y = env.groundHeight
  groundMesh.receiveShadow = true
  groundMesh.visible = env.groundOpacity > 0.01
  scene.add(groundMesh)

  const showHelpers = !env.hideHelpersOnExport
  let gridHelper: GridHelper | null = null
  if (showHelpers && env.showGrid) {
    gridHelper = new GridHelper(40, 40, '#475569', '#2b3344')
    gridHelper.position.y = env.groundHeight + 0.002
    scene.add(gridHelper)
  }

  const panoUrl = (upstreamPanoramaUrl ?? '').trim() || env.panoramaUrl || ''
  const panoTex = await loadTextureSafe(panoUrl)
  let panoMesh: Mesh | null = null
  let panoMat: MeshBasicMaterial | null = null
  if (panoTex) {
    panoMat = new MeshBasicMaterial({ side: BackSide, map: panoTex, depthWrite: false })
    panoMesh = new Mesh(new SphereGeometry(env.panoramaRadius, 40, 28), panoMat)
    panoMesh.rotation.y = (env.panoramaRotationY * Math.PI) / 180
    scene.add(panoMesh)
  }

  const glbTemplate = await preloadDirectorMannequinTemplate()
  const mannequins: MannequinHandle[] = []
  for (const char of sceneState.characters) {
    const handle = createDirectorMannequin(char, glbTemplate)
    handle.labelSprite.visible = showHelpers && env.showCharacterLabels
    scene.add(handle.root)
    mannequins.push(handle)
  }

  const propMeshes: { mesh: Mesh; mat: MeshStandardMaterial }[] = []
  for (const prop of sceneState.props) {
    const mat = new MeshStandardMaterial({
      color: new Color(prop.color),
      roughness: 0.72,
      metalness: 0.08,
    })
    const mesh = new Mesh(createPropGeometry(prop.shape), mat)
    mesh.position.set(prop.position.x, prop.position.y, prop.position.z)
    mesh.rotation.set(prop.rotation.x, prop.rotation.y, prop.rotation.z)
    mesh.scale.set(prop.scale.x, prop.scale.y, prop.scale.z)
    mesh.castShadow = true
    mesh.receiveShadow = true
    scene.add(mesh)
    propMeshes.push({ mesh, mat })
  }

  return {
    canvas,
    renderer,
    scene,
    camera,
    dispose() {
      for (const h of mannequins) disposeDirectorMannequin(h)
      for (const p of propMeshes) {
        p.mesh.geometry.dispose()
        p.mat.dispose()
      }
      groundMesh.geometry.dispose()
      groundMat.dispose()
      gridHelper?.dispose()
      panoMesh?.geometry.dispose()
      panoMat?.dispose()
      panoTex?.dispose()
      renderer.dispose()
      renderer.forceContextLoss()
    },
  }
}

function resolveCamera(sceneState: DirectorSceneState, cameraId?: string): DirectorCamera {
  const target = sceneState.cameras.find((cam) => cam.id === (cameraId ?? sceneState.activeCameraId))
    ?? sceneState.cameras[0]
  if (!target) throw new Error('场景中缺少可用机位')
  return target
}

function canvasToImageFile(
  canvas: HTMLCanvasElement,
  filename: string,
  mimeType: 'image/png' | 'image/jpeg' = 'image/png',
  quality?: number,
): Promise<File> {
  return new Promise<File>((resolve, reject) => {
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          reject(new Error('导出构图截图失败'))
          return
        }
        resolve(new File([blob], filename, { type: mimeType }))
      },
      mimeType,
      quality,
    )
  })
}

export async function exportDirectorScreenshot(options: {
  scene: DirectorSceneState
  cameraId?: string
  progress01?: number
  upstreamPanoramaUrl?: string
  shortSide?: number
  format?: 'image/png' | 'image/jpeg'
  quality?: number
}): Promise<File> {
  const {
    scene,
    cameraId,
    progress01 = 0,
    upstreamPanoramaUrl,
    shortSide = 720,
    format = 'image/png',
    quality,
  } = options
  const cam = resolveCamera(scene, cameraId)
  const { width, height } = computeDirectorExportSize(scene.aspectRatio, shortSide)
  const stage = await buildOffscreenStage(scene, width, height, upstreamPanoramaUrl)
  try {
    const pose = sampleCameraPose(cam, scene.characters, progress01)
    stage.camera.fov = pose.fov
    stage.camera.position.set(pose.position.x, pose.position.y, pose.position.z)
    stage.camera.lookAt(pose.lookAt.x, pose.lookAt.y, pose.lookAt.z)
    stage.camera.updateProjectionMatrix()
    stage.renderer.render(stage.scene, stage.camera)
    const ext = format === 'image/jpeg' ? 'jpg' : 'png'
    return await canvasToImageFile(stage.canvas, `${cam.name}-构图.${ext}`, format, quality)
  } finally {
    stage.dispose()
  }
}

async function encodeWithWebCodecs(
  stage: OffscreenStage,
  scene: DirectorSceneState,
  cam: DirectorCamera,
  width: number,
  height: number,
  fps: number,
  signal: AbortSignal,
  onProgress?: (percent: number) => void,
): Promise<File> {
  const duration = Math.max(3, Math.min(15, cam.motion.durationSeconds))
  const totalFrames = Math.max(1, Math.round(duration * fps))

  const target = new ArrayBufferTarget()
  const muxer = new Muxer({
    target,
    video: { codec: 'avc', width, height, frameRate: fps },
    fastStart: 'in-memory',
  })

  let encoderError: Error | null = null
  const encoder = new VideoEncoder({
    output: (chunk, meta) => {
      muxer.addVideoChunk(chunk, meta)
    },
    error: (err) => {
      encoderError = err instanceof Error ? err : new Error(String(err))
    },
  })

  const codecCandidates = ['avc1.420028', 'avc1.4d0028', 'avc1.42001f']
  let chosenCodec = codecCandidates[0]!
  for (const codec of codecCandidates) {
    const support = await VideoEncoder.isConfigSupported({
      codec,
      width,
      height,
      bitrate: 4_500_000,
      framerate: fps,
    })
    if (support.supported) {
      chosenCodec = codec
      break
    }
  }

  encoder.configure({
    codec: chosenCodec,
    width,
    height,
    bitrate: 4_500_000,
    framerate: fps,
  })

  try {
    const frameDurationUs = Math.round(1_000_000 / fps)
    for (let i = 0; i < totalFrames; i += 1) {
      if (signal.aborted) throw new DOMException('已取消视频导出', 'AbortError')
      if (encoderError) throw encoderError

      const progress01 = totalFrames > 1 ? i / (totalFrames - 1) : 0
      const pose = sampleCameraPose(cam, scene.characters, progress01)
      stage.camera.fov = pose.fov
      stage.camera.position.set(pose.position.x, pose.position.y, pose.position.z)
      stage.camera.lookAt(pose.lookAt.x, pose.lookAt.y, pose.lookAt.z)
      stage.camera.updateProjectionMatrix()
      stage.renderer.render(stage.scene, stage.camera)

      const frame = new VideoFrame(stage.canvas, {
        timestamp: i * frameDurationUs,
        duration: frameDurationUs,
      })
      encoder.encode(frame, { keyFrame: i % fps === 0 })
      frame.close()

      // 防止编码队列堆积并让出主线程刷新进度条
      if (encoder.encodeQueueSize > 8 || i % 6 === 0) {
        onProgress?.(Math.min(95, Math.round(((i + 1) / totalFrames) * 95)))
        await new Promise<void>((resolve) => window.setTimeout(resolve, 0))
      }
    }

    await encoder.flush()
    if (encoderError) throw encoderError
    muxer.finalize()
    onProgress?.(100)

    const buffer = target.buffer
    if (!buffer.byteLength) throw new Error('未能编码生成视频内容')
    return new File([buffer], `${cam.name}-运镜预演.mp4`, { type: 'video/mp4' })
  } finally {
    if (encoder.state !== 'closed') {
      encoder.close()
    }
  }
}

async function encodeWithMediaRecorder(
  stage: OffscreenStage,
  scene: DirectorSceneState,
  cam: DirectorCamera,
  fps: number,
  signal: AbortSignal,
  onProgress?: (percent: number) => void,
): Promise<File> {
  if (typeof MediaRecorder === 'undefined') {
    throw new Error('当前浏览器不支持视频导出，请升级至最新版 Chrome / Edge')
  }
  const mimeType =
    ['video/mp4;codecs=avc1.420028', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm'].find((item) =>
      MediaRecorder.isTypeSupported(item),
    ) ?? ''
  if (!mimeType) {
    throw new Error('当前浏览器不支持 MP4 / WebM 录制导出')
  }

  const duration = Math.max(3, Math.min(15, cam.motion.durationSeconds))
  const stream = stage.canvas.captureStream(fps)
  const recorder = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 4_500_000 })
  const chunks: Blob[] = []
  let timer = 0

  try {
    await new Promise<void>((resolve, reject) => {
      let failed: unknown
      const finish = (err?: unknown) => {
        failed ??= err
        window.clearTimeout(timer)
        if (recorder.state !== 'inactive') recorder.stop()
        else if (err) reject(err)
      }
      const onAbort = () => finish(new DOMException('已取消视频导出', 'AbortError'))
      signal.addEventListener('abort', onAbort, { once: true })

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunks.push(ev.data)
      }
      recorder.onerror = () => finish(new Error('浏览器录制视频失败'))
      recorder.onstop = () => {
        signal.removeEventListener('abort', onAbort)
        if (failed) reject(failed)
        else resolve()
      }

      recorder.start(500)
      const started = performance.now()
      const step = () => {
        if (signal.aborted) {
          finish(new DOMException('已取消视频导出', 'AbortError'))
          return
        }
        const elapsed = (performance.now() - started) / 1000
        const t = Math.min(1, elapsed / duration)
        const pose = sampleCameraPose(cam, scene.characters, t)
        stage.camera.fov = pose.fov
        stage.camera.position.set(pose.position.x, pose.position.y, pose.position.z)
        stage.camera.lookAt(pose.lookAt.x, pose.lookAt.y, pose.lookAt.z)
        stage.camera.updateProjectionMatrix()
        stage.renderer.render(stage.scene, stage.camera)
        onProgress?.(Math.min(99, Math.round(t * 99)))
        if (t >= 1) {
          finish()
        } else {
          timer = window.setTimeout(step, Math.max(8, Math.round(1000 / fps)))
        }
      }
      step()
    })

    const isMp4 = mimeType.includes('mp4')
    const file = new File(chunks, `${cam.name}-运镜预演.${isMp4 ? 'mp4' : 'webm'}`, {
      type: isMp4 ? 'video/mp4' : 'video/webm',
    })
    if (!file.size) throw new Error('导出视频为空')
    onProgress?.(100)
    return file
  } finally {
    window.clearTimeout(timer)
    if (recorder.state !== 'inactive') recorder.stop()
    for (const track of stream.getTracks()) track.stop()
  }
}

export async function exportDirectorAnimationVideo(options: {
  scene: DirectorSceneState
  cameraId?: string
  upstreamPanoramaUrl?: string
  fps?: number
  shortSide?: number
  signal?: AbortSignal
  onProgress?: (percent: number) => void
}): Promise<File> {
  const {
    scene,
    cameraId,
    upstreamPanoramaUrl,
    fps = 30,
    shortSide = 720,
    signal = new AbortController().signal,
    onProgress,
  } = options

  const cam = resolveCamera(scene, cameraId)
  const { width, height } = computeDirectorExportSize(scene.aspectRatio, shortSide)
  const stage = await buildOffscreenStage(scene, width, height, upstreamPanoramaUrl)
  try {
    if (typeof VideoEncoder !== 'undefined' && typeof VideoFrame !== 'undefined') {
      try {
        return await encodeWithWebCodecs(stage, scene, cam, width, height, fps, signal, onProgress)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') throw err
        // 浏览器硬件编码器不可用时降级为 MediaRecorder
      }
    }
    return await encodeWithMediaRecorder(stage, scene, cam, fps, signal, onProgress)
  } finally {
    stage.dispose()
  }
}

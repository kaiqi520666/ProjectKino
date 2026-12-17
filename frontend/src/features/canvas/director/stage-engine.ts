import {
  AmbientLight,
  BackSide,
  BoxGeometry,
  Color,
  ConeGeometry,
  CylinderGeometry,
  DirectionalLight,
  GridHelper,
  Group,
  HemisphereLight,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  Object3D,
  PCFSoftShadowMap,
  PerspectiveCamera,
  PlaneGeometry,
  Raycaster,
  Scene,
  SphereGeometry,
  SRGBColorSpace,
  Texture,
  TextureLoader,
  Vector2,
  Vector3,
  WebGLRenderer,
} from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { TransformControls, type TransformControlsMode } from 'three/examples/jsm/controls/TransformControls.js'
import { resolveCameraLookAt, sampleCameraPose } from './camera-motion.ts'
import {
  createDirectorMannequin,
  disposeDirectorMannequin,
  getCachedMannequinTemplate,
  preloadDirectorMannequinTemplate,
  syncDirectorMannequin,
  type MannequinHandle,
} from './mannequin.ts'
import { getAspectNumeric } from './presets.ts'
import type {
  DirectorCamera,
  DirectorProp,
  DirectorSceneState,
  Vec3,
} from './types.ts'

export type DirectorSelectionKind = 'scene' | 'character' | 'prop' | 'camera'

export interface DirectorSelection {
  kind: DirectorSelectionKind
  id?: string
}

export type DirectorViewMode = 'director' | 'camera'

export interface DirectorStageCallbacks {
  onSelect: (selection: DirectorSelection) => void
  onObjectTransformed: (payload: {
    kind: 'character' | 'prop' | 'camera'
    id: string
    position: Vec3
    rotation: Vec3
    scale: Vec3
  }) => void
  onTransformEnd: () => void
}

interface PropHandle {
  mesh: Mesh
  shape: DirectorProp['shape']
  material: MeshStandardMaterial
}

interface CameraRigHandle {
  root: Group
  bodyMaterial: MeshStandardMaterial
  coneMaterial: MeshBasicMaterial
}

function createPropGeometry(shape: DirectorProp['shape']) {
  switch (shape) {
    case 'cylinder':
      return new CylinderGeometry(0.5, 0.5, 1, 20)
    case 'sphere':
      return new SphereGeometry(0.5, 20, 16)
    case 'plane':
      return new BoxGeometry(1, 1, 1)
    case 'box':
    default:
      return new BoxGeometry(1, 1, 1)
  }
}

function createCameraRig(camera: DirectorCamera): CameraRigHandle {
  const root = new Group()
  root.name = `camera:${camera.id}`
  root.userData = { entityKind: 'camera', entityId: camera.id }

  const bodyMaterial = new MeshStandardMaterial({
    color: new Color('#f59e0b'),
    roughness: 0.4,
    metalness: 0.35,
  })
  const body = new Mesh(new BoxGeometry(0.28, 0.2, 0.36), bodyMaterial)
  body.castShadow = true
  root.add(body)

  const lens = new Mesh(new CylinderGeometry(0.07, 0.09, 0.16, 12), bodyMaterial)
  lens.rotation.x = Math.PI / 2
  lens.position.z = 0.22
  root.add(lens)

  const coneMaterial = new MeshBasicMaterial({
    color: new Color('#fbbf24'),
    wireframe: true,
    transparent: true,
    opacity: 0.45,
  })
  const frustum = new Mesh(new ConeGeometry(0.45, 0.9, 4, 1, true), coneMaterial)
  frustum.rotation.x = -Math.PI / 2
  frustum.rotation.y = Math.PI / 4
  frustum.position.z = 0.65
  root.add(frustum)

  return { root, bodyMaterial, coneMaterial }
}

function disposeObjectTree(obj: Object3D): void {
  obj.traverse((child) => {
    if (child instanceof Mesh) {
      child.geometry.dispose()
      if (Array.isArray(child.material)) {
        for (const mat of child.material) mat.dispose()
      } else {
        child.material.dispose()
      }
    }
  })
}

export class DirectorStageEngine {
  private readonly container: HTMLElement
  private readonly callbacks: DirectorStageCallbacks
  private readonly renderer: WebGLRenderer
  private readonly pipCanvas: HTMLCanvasElement | null
  private readonly pipRenderer: WebGLRenderer | null
  private readonly scene: Scene
  private readonly directorCamera: PerspectiveCamera
  private readonly shotCamera: PerspectiveCamera
  private readonly orbit: OrbitControls
  private readonly transform: TransformControls
  private readonly transformHelper: Object3D
  private readonly raycaster = new Raycaster()
  private readonly pointerDownPos = new Vector2()

  private readonly ambientLight: AmbientLight
  private readonly hemiLight: HemisphereLight
  private readonly dirLight: DirectionalLight
  private readonly groundMesh: Mesh
  private readonly groundMat: MeshStandardMaterial
  private readonly gridHelper: GridHelper
  private readonly panoramaMesh: Mesh
  private readonly panoramaMat: MeshBasicMaterial
  private readonly textureLoader = new TextureLoader()
  private panoramaTexture: Texture | null = null
  private loadedPanoramaUrl = ''

  private readonly mannequins = new Map<string, MannequinHandle>()
  private readonly props = new Map<string, PropHandle>()
  private readonly cameraRigs = new Map<string, CameraRigHandle>()

  private currentScene: DirectorSceneState | null = null
  private selection: DirectorSelection = { kind: 'scene' }
  private viewMode: DirectorViewMode = 'director'
  private playbackProgress = 0
  private upstreamPanoramaUrl = ''
  private resizeObserver: ResizeObserver | null = null
  private rafId = 0
  private pressedKeys = new Set<string>()
  private lastTick = 0
  private disposed = false

  constructor(
    container: HTMLElement,
    callbacks: DirectorStageCallbacks,
    pipCanvas?: HTMLCanvasElement | null,
  ) {
    this.container = container
    this.callbacks = callbacks
    this.pipCanvas = pipCanvas ?? null

    this.scene = new Scene()
    this.scene.background = new Color('#141821')

    const width = Math.max(320, container.clientWidth)
    const height = Math.max(240, container.clientHeight)

    this.renderer = new WebGLRenderer({ antialias: true, preserveDrawingBuffer: false })
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    this.renderer.setSize(width, height)
    this.renderer.shadowMap.enabled = true
    this.renderer.shadowMap.type = PCFSoftShadowMap
    this.renderer.outputColorSpace = SRGBColorSpace
    container.appendChild(this.renderer.domElement)

    if (this.pipCanvas) {
      this.pipRenderer = new WebGLRenderer({ canvas: this.pipCanvas, antialias: true })
      this.pipRenderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
      this.pipRenderer.outputColorSpace = SRGBColorSpace
      this.pipRenderer.setSize(224, 126, false)
    } else {
      this.pipRenderer = null
    }

    this.directorCamera = new PerspectiveCamera(48, width / height, 0.1, 250)
    this.directorCamera.position.set(4.5, 3.2, 6.2)

    this.shotCamera = new PerspectiveCamera(50, 16 / 9, 0.1, 250)

    this.orbit = new OrbitControls(this.directorCamera, this.renderer.domElement)
    this.orbit.enableDamping = true
    this.orbit.dampingFactor = 0.08
    this.orbit.target.set(0, 1.0, 0)
    this.orbit.maxDistance = 55
    this.orbit.minDistance = 0.8

    this.transform = new TransformControls(this.directorCamera, this.renderer.domElement)
    this.transform.setSize(0.85)
    this.transformHelper = this.transform.getHelper()
    this.scene.add(this.transformHelper)

    this.transform.addEventListener('dragging-changed', (event) => {
      this.orbit.enabled = !event.value && this.viewMode === 'director'
      if (!event.value) {
        this.callbacks.onTransformEnd()
      }
    })

    this.transform.addEventListener('objectChange', () => {
      const target = this.transform.object
      if (!target) return
      const kind = target.userData.entityKind as 'character' | 'prop' | 'camera' | undefined
      const id = target.userData.entityId as string | undefined
      if (!kind || !id) return
      if (kind === 'character' && target.position.y < 0) {
        target.position.y = 0
      }
      this.callbacks.onObjectTransformed({
        kind,
        id,
        position: { x: target.position.x, y: target.position.y, z: target.position.z },
        rotation: { x: target.rotation.x, y: target.rotation.y, z: target.rotation.z },
        scale: { x: target.scale.x, y: target.scale.y, z: target.scale.z },
      })
    })

    // 灯光系统（主光 + 半球环境光 + 冷色轮廓背光，突出 UE5 人偶装甲棱面）
    this.ambientLight = new AmbientLight('#dbeafe', 0.45)
    this.scene.add(this.ambientLight)
    this.hemiLight = new HemisphereLight('#e2e8f0', '#1e293b', 0.52)
    this.scene.add(this.hemiLight)
    this.dirLight = new DirectionalLight('#ffffff', 1.45)
    this.dirLight.castShadow = true
    this.dirLight.shadow.mapSize.set(1024, 1024)
    this.dirLight.shadow.camera.near = 0.5
    this.dirLight.shadow.camera.far = 45
    const s = 10
    this.dirLight.shadow.camera.left = -s
    this.dirLight.shadow.camera.right = s
    this.dirLight.shadow.camera.top = s
    this.dirLight.shadow.camera.bottom = -s
    this.scene.add(this.dirLight)
    const rimLight = new DirectionalLight('#93c5fd', 0.65)
    rimLight.position.set(-6, 5, -7)
    this.scene.add(rimLight)

    // 地面 + 网格
    this.groundMat = new MeshStandardMaterial({
      color: new Color('#1f2633'),
      roughness: 0.9,
      metalness: 0.05,
      transparent: true,
      opacity: 0.45,
    })
    this.groundMesh = new Mesh(new PlaneGeometry(60, 60), this.groundMat)
    this.groundMesh.rotation.x = -Math.PI / 2
    this.groundMesh.receiveShadow = true
    this.scene.add(this.groundMesh)

    this.gridHelper = new GridHelper(40, 40, '#475569', '#2b3344')
    this.gridHelper.position.y = 0.002
    this.scene.add(this.gridHelper)

    // 360° 全景球
    this.panoramaMat = new MeshBasicMaterial({
      side: BackSide,
      color: new Color('#ffffff'),
      depthWrite: false,
    })
    this.panoramaMesh = new Mesh(new SphereGeometry(30, 40, 28), this.panoramaMat)
    this.panoramaMesh.visible = false
    this.scene.add(this.panoramaMesh)
    this.textureLoader.setCrossOrigin('anonymous')

    this.renderer.domElement.addEventListener('pointerdown', this.handlePointerDown)
    this.renderer.domElement.addEventListener('pointerup', this.handlePointerUp)

    this.resizeObserver = new ResizeObserver(() => this.resize())
    this.resizeObserver.observe(container)

    void preloadDirectorMannequinTemplate().then((template) => {
      if (this.disposed || !template || !this.currentScene) return
      this.upgradeMannequinsToGlb(template)
    })

    this.lastTick = performance.now()
    this.loop()
  }

  private upgradeMannequinsToGlb(template: Object3D): void {
    if (!this.currentScene) return
    let upgraded = false
    for (const char of this.currentScene.characters) {
      const existing = this.mannequins.get(char.id)
      if (!existing || existing.isGlb) continue
      if (this.transform.object === existing.root) this.transform.detach()
      this.scene.remove(existing.root)
      disposeDirectorMannequin(existing)
      const next = createDirectorMannequin(char, template)
      syncDirectorMannequin(next, char, this.currentScene.environment.showCharacterLabels)
      this.scene.add(next.root)
      this.mannequins.set(char.id, next)
      upgraded = true
    }
    if (upgraded) {
      this.attachTransformTarget()
    }
  }

  setViewMode(mode: DirectorViewMode): void {
    this.viewMode = mode
    this.orbit.enabled = mode === 'director'
    this.transformHelper.visible = mode === 'director' && Boolean(this.transform.object)
    this.transform.enabled = mode === 'director'
    this.updateCameraRigVisibility()
    this.resize()
  }

  setTransformMode(mode: TransformControlsMode): void {
    this.transform.setMode(mode)
  }

  setSelection(selection: DirectorSelection): void {
    this.selection = selection
    this.attachTransformTarget()
  }

  setPlaybackProgress(progress01: number): void {
    this.playbackProgress = Math.min(1, Math.max(0, progress01))
    this.applyActiveShotCamera()
  }

  setPressedKey(key: string, pressed: boolean): void {
    const k = key.toLowerCase()
    if (pressed) this.pressedKeys.add(k)
    else this.pressedKeys.delete(k)
  }

  resetDirectorView(preset: 'default' | 'top' | 'front' = 'default'): void {
    if (preset === 'top') {
      this.directorCamera.position.set(0, 11, 0.01)
      this.orbit.target.set(0, 0, 0)
    } else if (preset === 'front') {
      this.directorCamera.position.set(0, 1.7, 6.5)
      this.orbit.target.set(0, 1.1, 0)
    } else {
      this.directorCamera.position.set(4.5, 3.2, 6.2)
      this.orbit.target.set(0, 1.0, 0)
    }
    this.orbit.update()
  }

  syncScene(sceneState: DirectorSceneState, upstreamPanoramaUrl?: string): void {
    this.currentScene = sceneState
    this.upstreamPanoramaUrl = (upstreamPanoramaUrl ?? '').trim()

    // 环境与灯光
    const env = sceneState.environment
    this.scene.background = new Color(env.skyColor)
    this.groundMat.opacity = env.groundOpacity
    this.groundMesh.visible = env.groundOpacity > 0.01
    this.groundMesh.position.y = env.groundHeight
    this.gridHelper.visible = env.showGrid
    this.gridHelper.position.y = env.groundHeight + 0.002

    this.transform.setTranslationSnap(env.snapToGrid ? 0.25 : null)
    this.transform.setRotationSnap(env.snapToGrid ? Math.PI / 12 : null)

    const az = (env.lightAzimuth * Math.PI) / 180
    const el = (env.lightElevation * Math.PI) / 180
    const lightDist = 14
    this.dirLight.position.set(
      Math.cos(el) * Math.sin(az) * lightDist,
      Math.sin(el) * lightDist,
      Math.cos(el) * Math.cos(az) * lightDist,
    )

    // 全景球
    const panoUrl = this.upstreamPanoramaUrl || env.panoramaUrl || ''
    this.panoramaMesh.rotation.y = (env.panoramaRotationY * Math.PI) / 180
    const panoScale = env.panoramaRadius / 30
    this.panoramaMesh.scale.setScalar(panoScale)
    if (panoUrl !== this.loadedPanoramaUrl) {
      this.loadPanoramaTexture(panoUrl)
    }

    // 同步角色人偶
    const activeCharIds = new Set(sceneState.characters.map((item) => item.id))
    for (const [id, handle] of this.mannequins) {
      if (!activeCharIds.has(id)) {
        if (this.transform.object === handle.root) this.transform.detach()
        this.scene.remove(handle.root)
        disposeDirectorMannequin(handle)
        this.mannequins.delete(id)
      }
    }
    const glbTemplate = getCachedMannequinTemplate()
    for (const char of sceneState.characters) {
      let handle = this.mannequins.get(char.id)
      if (!handle) {
        handle = createDirectorMannequin(char, glbTemplate)
        this.scene.add(handle.root)
        this.mannequins.set(char.id, handle)
      }
      syncDirectorMannequin(handle, char, env.showCharacterLabels)
    }

    // 同步道具
    const activePropIds = new Set(sceneState.props.map((item) => item.id))
    for (const [id, handle] of this.props) {
      if (!activePropIds.has(id)) {
        if (this.transform.object === handle.mesh) this.transform.detach()
        this.scene.remove(handle.mesh)
        handle.mesh.geometry.dispose()
        handle.material.dispose()
        this.props.delete(id)
      }
    }
    for (const prop of sceneState.props) {
      let handle = this.props.get(prop.id)
      if (handle && handle.shape !== prop.shape) {
        if (this.transform.object === handle.mesh) this.transform.detach()
        this.scene.remove(handle.mesh)
        handle.mesh.geometry.dispose()
        handle.material.dispose()
        this.props.delete(prop.id)
        handle = undefined
      }
      if (!handle) {
        const material = new MeshStandardMaterial({
          color: new Color(prop.color),
          roughness: 0.72,
          metalness: 0.08,
        })
        const mesh = new Mesh(createPropGeometry(prop.shape), material)
        mesh.castShadow = true
        mesh.receiveShadow = true
        mesh.name = `prop:${prop.id}`
        mesh.userData = { entityKind: 'prop', entityId: prop.id }
        this.scene.add(mesh)
        handle = { mesh, shape: prop.shape, material }
        this.props.set(prop.id, handle)
      }
      handle.mesh.position.set(prop.position.x, prop.position.y, prop.position.z)
      handle.mesh.rotation.set(prop.rotation.x, prop.rotation.y, prop.rotation.z)
      handle.mesh.scale.set(prop.scale.x, prop.scale.y, prop.scale.z)
      handle.material.color.set(prop.color)
    }

    // 同步机位可视化 Rig
    const activeCamIds = new Set(sceneState.cameras.map((item) => item.id))
    for (const [id, handle] of this.cameraRigs) {
      if (!activeCamIds.has(id)) {
        if (this.transform.object === handle.root) this.transform.detach()
        this.scene.remove(handle.root)
        disposeObjectTree(handle.root)
        this.cameraRigs.delete(id)
      }
    }
    for (const cam of sceneState.cameras) {
      let handle = this.cameraRigs.get(cam.id)
      if (!handle) {
        handle = createCameraRig(cam)
        this.scene.add(handle.root)
        this.cameraRigs.set(cam.id, handle)
      }
      const isActive = cam.id === sceneState.activeCameraId
      handle.bodyMaterial.color.set(isActive ? '#f59e0b' : '#94a3b8')
      handle.coneMaterial.color.set(isActive ? '#fbbf24' : '#64748b')
      handle.root.position.set(cam.position.x, cam.position.y, cam.position.z)
      const target = resolveCameraLookAt(cam, sceneState.characters)
      handle.root.lookAt(target.x, target.y, target.z)
    }

    this.updateCameraRigVisibility()
    this.applyActiveShotCamera()
    this.attachTransformTarget()
    this.resize()
  }

  private loadPanoramaTexture(url: string): void {
    this.loadedPanoramaUrl = url
    if (this.panoramaTexture) {
      this.panoramaTexture.dispose()
      this.panoramaTexture = null
    }
    this.panoramaMat.map = null
    this.panoramaMat.needsUpdate = true
    this.panoramaMesh.visible = false
    if (!url) return

    this.textureLoader.load(
      url,
      (tex) => {
        if (this.disposed || this.loadedPanoramaUrl !== url) {
          tex.dispose()
          return
        }
        tex.colorSpace = SRGBColorSpace
        this.panoramaTexture = tex
        this.panoramaMat.map = tex
        this.panoramaMat.needsUpdate = true
        this.panoramaMesh.visible = true
      },
      undefined,
      () => {
        if (this.loadedPanoramaUrl === url) {
          this.panoramaMesh.visible = false
        }
      },
    )
  }

  private updateCameraRigVisibility(): void {
    const showRigs = this.viewMode === 'director'
    for (const handle of this.cameraRigs.values()) {
      handle.root.visible = showRigs
    }
  }

  private applyActiveShotCamera(): void {
    if (!this.currentScene) return
    const activeCam =
      this.currentScene.cameras.find((cam) => cam.id === this.currentScene!.activeCameraId)
      ?? this.currentScene.cameras[0]
    if (!activeCam) return

    const sampled = sampleCameraPose(activeCam, this.currentScene.characters, this.playbackProgress)
    this.shotCamera.fov = sampled.fov
    this.shotCamera.aspect = getAspectNumeric(this.currentScene.aspectRatio)
    this.shotCamera.position.set(sampled.position.x, sampled.position.y, sampled.position.z)
    this.shotCamera.lookAt(sampled.lookAt.x, sampled.lookAt.y, sampled.lookAt.z)
    this.shotCamera.updateProjectionMatrix()

    const rig = this.cameraRigs.get(activeCam.id)
    if (rig && this.transform.object !== rig.root) {
      rig.root.position.set(sampled.position.x, sampled.position.y, sampled.position.z)
      rig.root.lookAt(sampled.lookAt.x, sampled.lookAt.y, sampled.lookAt.z)
    }
  }

  private attachTransformTarget(): void {
    let target: Object3D | undefined
    if (this.selection.kind === 'character' && this.selection.id) {
      target = this.mannequins.get(this.selection.id)?.root
    } else if (this.selection.kind === 'prop' && this.selection.id) {
      target = this.props.get(this.selection.id)?.mesh
    } else if (this.selection.kind === 'camera' && this.selection.id) {
      target = this.cameraRigs.get(this.selection.id)?.root
    }

    if (target) {
      this.transform.attach(target)
      this.transformHelper.visible = this.viewMode === 'director'
    } else {
      this.transform.detach()
      this.transformHelper.visible = false
    }
  }

  private handlePointerDown = (event: PointerEvent): void => {
    this.pointerDownPos.set(event.clientX, event.clientY)
  }

  private handlePointerUp = (event: PointerEvent): void => {
    if (event.button !== 0 || this.viewMode !== 'director' || this.transform.dragging) return
    if (Math.hypot(event.clientX - this.pointerDownPos.x, event.clientY - this.pointerDownPos.y) > 5) return

    const rect = this.renderer.domElement.getBoundingClientRect()
    const ndc = new Vector2(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1,
    )
    this.raycaster.setFromCamera(ndc, this.directorCamera)

    const pickables: Object3D[] = [
      ...Array.from(this.mannequins.values(), (m) => m.root),
      ...Array.from(this.props.values(), (p) => p.mesh),
      ...Array.from(this.cameraRigs.values(), (c) => c.root),
    ]
    const hits = this.raycaster.intersectObjects(pickables, true)
    for (const hit of hits) {
      let cursor: Object3D | null = hit.object
      while (cursor) {
        const kind = cursor.userData.entityKind as DirectorSelectionKind | undefined
        const id = cursor.userData.entityId as string | undefined
        if (kind && id && (kind === 'character' || kind === 'prop' || kind === 'camera')) {
          this.callbacks.onSelect({ kind, id })
          return
        }
        cursor = cursor.parent
      }
    }
    this.callbacks.onSelect({ kind: 'scene' })
  }

  private resize(): void {
    const width = Math.max(320, this.container.clientWidth)
    const height = Math.max(240, this.container.clientHeight)
    this.renderer.setSize(width, height)
    this.directorCamera.aspect = width / height
    this.directorCamera.updateProjectionMatrix()

    if (this.pipRenderer && this.currentScene) {
      const aspect = getAspectNumeric(this.currentScene.aspectRatio)
      const pipW = aspect >= 1 ? 224 : Math.round(140 * aspect)
      const pipH = aspect >= 1 ? Math.round(224 / aspect) : 140
      this.pipRenderer.setSize(pipW, pipH, false)
    }
  }

  private applyKeyboardPan(dt: number): void {
    if (this.viewMode !== 'director' || this.pressedKeys.size === 0) return
    const speed = 4.2 * dt
    const forward = new Vector3()
    this.directorCamera.getWorldDirection(forward)
    forward.y = 0
    if (forward.lengthSq() > 1e-6) forward.normalize()
    const right = new Vector3().crossVectors(forward, new Vector3(0, 1, 0)).normalize()
    const delta = new Vector3()
    if (this.pressedKeys.has('w')) delta.addScaledVector(forward, speed)
    if (this.pressedKeys.has('s')) delta.addScaledVector(forward, -speed)
    if (this.pressedKeys.has('d')) delta.addScaledVector(right, speed)
    if (this.pressedKeys.has('a')) delta.addScaledVector(right, -speed)
    if (this.pressedKeys.has('e')) delta.y += speed
    if (this.pressedKeys.has('q')) delta.y -= speed
    if (delta.lengthSq() > 0) {
      this.directorCamera.position.add(delta)
      this.orbit.target.add(delta)
    }
  }

  private loop = (): void => {
    if (this.disposed) return
    this.rafId = window.requestAnimationFrame(this.loop)
    const now = performance.now()
    const dt = Math.min(0.1, (now - this.lastTick) / 1000)
    this.lastTick = now

    this.applyKeyboardPan(dt)
    if (this.viewMode === 'director') {
      this.orbit.update()
      this.renderer.render(this.scene, this.directorCamera)
      if (this.pipRenderer && this.currentScene) {
        this.renderShotIntoRenderer(this.pipRenderer)
      }
    } else {
      // 机位视角直接用 shotCamera 渲染，并隐藏辅助 Rig
      const width = this.renderer.domElement.clientWidth || 1
      const height = this.renderer.domElement.clientHeight || 1
      const aspect = this.currentScene ? getAspectNumeric(this.currentScene.aspectRatio) : width / height
      this.shotCamera.aspect = aspect
      this.shotCamera.updateProjectionMatrix()
      this.renderLetterboxedShot(width, height, aspect)
    }
  }

  private renderLetterboxedShot(viewW: number, viewH: number, aspect: number): void {
    let targetW = viewW
    let targetH = Math.round(viewW / aspect)
    if (targetH > viewH) {
      targetH = viewH
      targetW = Math.round(viewH * aspect)
    }
    const offsetX = Math.floor((viewW - targetW) / 2)
    const offsetY = Math.floor((viewH - targetH) / 2)

    this.renderer.setScissorTest(true)
    this.renderer.setScissor(0, 0, viewW, viewH)
    this.renderer.setViewport(0, 0, viewW, viewH)
    this.renderer.setClearColor('#0a0c12', 1)
    this.renderer.clear()

    this.renderer.setScissor(offsetX, offsetY, targetW, targetH)
    this.renderer.setViewport(offsetX, offsetY, targetW, targetH)
    this.renderer.render(this.scene, this.shotCamera)
    this.renderer.setScissorTest(false)
    this.renderer.setViewport(0, 0, viewW, viewH)
  }

  private renderShotIntoRenderer(targetRenderer: WebGLRenderer): void {
    const prevTransformVis = this.transformHelper.visible
    const prevLabelVis = new Map<string, boolean>()
    this.transformHelper.visible = false
    for (const rig of this.cameraRigs.values()) rig.root.visible = false
    for (const [id, handle] of this.mannequins) {
      prevLabelVis.set(id, handle.labelSprite.visible)
      handle.labelSprite.visible = false
    }
    targetRenderer.render(this.scene, this.shotCamera)
    for (const [id, handle] of this.mannequins) {
      handle.labelSprite.visible = prevLabelVis.get(id) ?? true
    }
    for (const rig of this.cameraRigs.values()) rig.root.visible = this.viewMode === 'director'
    this.transformHelper.visible = prevTransformVis
  }

  dispose(): void {
    if (this.disposed) return
    this.disposed = true
    window.cancelAnimationFrame(this.rafId)
    this.resizeObserver?.disconnect()
    this.resizeObserver = null
    this.renderer.domElement.removeEventListener('pointerdown', this.handlePointerDown)
    this.renderer.domElement.removeEventListener('pointerup', this.handlePointerUp)
    this.transform.detach()
    this.transform.dispose()
    this.orbit.dispose()

    for (const handle of this.mannequins.values()) {
      disposeDirectorMannequin(handle)
    }
    this.mannequins.clear()

    for (const handle of this.props.values()) {
      handle.mesh.geometry.dispose()
      handle.material.dispose()
    }
    this.props.clear()

    for (const handle of this.cameraRigs.values()) {
      disposeObjectTree(handle.root)
    }
    this.cameraRigs.clear()

    this.groundMesh.geometry.dispose()
    this.groundMat.dispose()
    this.gridHelper.dispose()
    this.panoramaMesh.geometry.dispose()
    this.panoramaMat.dispose()
    this.panoramaTexture?.dispose()

    this.renderer.dispose()
    this.renderer.forceContextLoss()
    this.renderer.domElement.remove()
    if (this.pipRenderer) {
      this.pipRenderer.dispose()
      this.pipRenderer.forceContextLoss()
    }
  }
}

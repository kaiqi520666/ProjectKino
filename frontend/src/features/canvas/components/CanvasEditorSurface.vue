<script setup lang="ts">
import { computed, defineAsyncComponent, h, onBeforeUnmount, onMounted, reactive, ref, type FunctionalComponent } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { ArrowLeft, Check, CloudAlert, Loader2 } from 'lucide-vue-next'
import { Background, ConnectionLineType, MiniMap, SelectionMode, setupVueFlow, SimpleBezierEdge, VueFlow, type Connection, type Edge, type NodeProps, type Viewport } from '@xyflow/vue'
import '@xyflow/vue/dist/style.css'
import ThemeSwitcher from '@/components/common/ThemeSwitcher.vue'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import VideoPreview from '@/components/ui/VideoPreview.vue'
import AssetLibraryDialog from '@/features/assets/AssetLibraryDialog.vue'
import type { AssetLibraryItem, AssetMediaKind } from '@/features/assets/asset-library-types'
import { apiErrorMessage } from '@/lib/api-error'
import { createClientId } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { useModelCatalogStore } from '@/stores/modelCatalog'
import { useThemeStore } from '@/stores/theme'
import { useUiStore } from '@/stores/ui'
import { GROUP_MIN_HEIGHT, GROUP_MIN_WIDTH } from '../canvas-group'
import {
  canvasNodeLabels,
  canvasWorkNodeKinds,
  canConnectCanvasNodes,
  isGroupNode,
  isPersistedMediaUrl,
  outputKind,
  type CanvasDocument,
  type CanvasGenerationSettings,
  type CanvasMedia,
  type CanvasNode,
} from '../canvas-model'
import { useCanvasStore, type CanvasJobWatchHooks } from '../canvas-store'
import { useCanvasContextMenu } from '../composables/useCanvasContextMenu'
import { useCanvasGroupOperations } from '../composables/useCanvasGroupOperations'
import { useCanvasSurfaceKeyboard } from '../composables/useCanvasSurfaceKeyboard'
import CanvasBottomTools from './CanvasBottomTools.vue'
import CanvasContextMenu from './CanvasContextMenu.vue'
import CanvasGroupNode from './CanvasGroupNode.vue'
import CanvasSelectionToolbar from './CanvasSelectionToolbar.vue'
import CanvasWorkNode from './CanvasWorkNode.vue'
import CanvasDirectorNode from '../director/CanvasDirectorNode.vue'
import { captureDirectorNodeCover } from '../director/cover-capture'
import { buildDirectorNodeMeta, createDefaultDirectorScene, type DirectorExportMeta, type DirectorSceneState } from '../director/types'
import './canvas-editor-surface.css'

const DirectorWorkspaceDialog = defineAsyncComponent(
  () => import('../director/DirectorWorkspaceDialog.vue'),
)

const props = defineProps<{ canvas: CanvasDocument }>()
const store = useCanvasStore()
const auth = useAuthStore()
const ui = useUiStore()
const theme = useThemeStore()
const modelCatalog = useModelCatalogStore()
const flow = setupVueFlow<CanvasNode>()
const stage = ref<HTMLElement>()
const menuRef = ref<InstanceType<typeof CanvasContextMenu>>()
const initialViewport = props.canvas.viewport
const fitOnOpen = !initialViewport && props.canvas.nodes.length > 0
const fitOptions = { padding: { top: '64px', right: '28px', bottom: '214px', left: '28px' }, maxZoom: 1 } as const
const SELECT_PAN_BUTTONS = [1]
const HAND_PAN_BUTTONS = [0, 1]
const SNAP_GRID: [number, number] = [24, 24]
const PRO_OPTIONS = { hideAttribution: true }
const DEFAULT_EDGE_OPTIONS = { type: 'reference', interactionWidth: 20 }
const DELETE_KEY_CODES = ['Backspace', 'Delete']
const minZoom = 0.2
const maxZoom = 8
const zoom = ref(initialViewport?.zoom ?? 1)
const previewOpen = ref(false)
const previewMedia = ref<{ kind: 'image' | 'video'; media: CanvasMedia; title: string; downloadName: string }>()
const grid = ref(true)
const minimap = ref(false)
const snap = ref(false)
const wires = ref(true)
const draggedNode = ref<string>()
const interactionMode = ref<'select' | 'pan'>('select')
const spacePanning = ref(false)
const selecting = ref(false)
const connecting = ref(false)
const libraryOpen = ref(false)
const libraryTarget = ref<string>()
const libraryAllowedKinds = ref<AssetMediaKind[]>(['image', 'video', 'audio', 'text'])

const selectedNodes = computed(() => props.canvas.nodes.filter((node) => node.selected))
const selectedGroups = computed(() => selectedNodes.value.filter((node) => isGroupNode(node.type)))
const selectedIds = computed(() => new Set(selectedNodes.value.map((node) => node.id)))
const hasFocusedEdgeNode = computed(() => selectedIds.value.size > 0 || Boolean(draggedNode.value))
const panActive = computed(() => interactionMode.value === 'pan' || spacePanning.value)
const panOnDragButtons = computed(() => (panActive.value ? HAND_PAN_BUTTONS : SELECT_PAN_BUTTONS))
const activeSingleGroup = computed(() =>
  selectedGroups.value.length === 1 && selectedNodes.value.length === 1 ? selectedGroups.value[0] : undefined,
)
const connectedOutputs = computed(() => new Set(props.canvas.edges.map((edge) => edge.source)))
let cachedReferences: Map<string, CanvasNode[]> | null = null
const references = computed(() => {
  if (draggedNode.value && cachedReferences) return cachedReferences
  const sources = new Map(props.canvas.nodes.map((node) => [node.id, { ...node, data: reactive(node.data) }]))
  const result = new Map<string, CanvasNode[]>()
  for (const edge of props.canvas.edges) {
    const source = sources.get(edge.source)
    if (source && !isGroupNode(source.type)) {
      const items = result.get(edge.target) ?? []
      items.push(source)
      result.set(edge.target, items)
    }
  }
  for (const [target, items] of result) {
    const order = sources.get(target)?.data.referenceOrder
    if (!order?.length) continue
    const ranks = new Map(order.map((id, index) => [id, index]))
    items.sort((a, b) => (ranks.get(a.id) ?? order.length) - (ranks.get(b.id) ?? order.length))
  }
  cachedReferences = result
  return result
})
const currentSaveStatus = computed(() => store.saveStatus[props.canvas.id] ?? 'saved')

function markEdited() {
  props.canvas.updatedAt = new Date().toISOString()
  store.scheduleSave(props.canvas)
}

function canConnect(connection: Pick<Connection, 'source' | 'target'>) {
  const source = props.canvas.nodes.find((node) => node.id === connection.source)
  const target = props.canvas.nodes.find((node) => node.id === connection.target)
  return !!source && !!target && canConnectCanvasNodes(source, target)
}

function connect(connection: Connection) {
  if (!canConnect(connection) || props.canvas.edges.some((edge) => edge.source === connection.source && edge.target === connection.target)) return
  props.canvas.edges = [...props.canvas.edges, { ...connection, id: createClientId() }]
  markEdited()
}

const contextMenuCtrl = useCanvasContextMenu({
  getCanvas: () => props.canvas,
  stage,
  getMenuRoot: () => menuRef.value?.root,
  snap,
  connecting,
  screenToFlowPosition: (point) => flow.screenToFlowPosition(point),
  addCanvasNode: (canvas, type, x, y) => store.addNode(canvas, type, x, y),
  connect,
})

const selectionBarVisible = computed(
  () =>
    !draggedNode.value
    && !selecting.value
    && !connecting.value
    && !contextMenuCtrl.menu.value
    && (selectedNodes.value.length >= 2 || selectedGroups.value.length >= 1),
)

const groupOps = useCanvasGroupOperations({
  getCanvas: () => props.canvas,
  selectedIds,
  selectedGroups,
  draggedNode,
  menu: contextMenuCtrl.menu,
  getInternalNode: (id) => flow.getInternalNode(id),
  deleteElements: (params) => flow.deleteElements(params),
  updateNode: (canvas, id, patch) => store.updateNode(canvas, id, patch),
  markEdited,
})

function setNodes(nodes?: CanvasNode[]) {
  if (nodes) store.replaceNodes(props.canvas, nodes)
}

function setEdges(edges?: Edge[]) {
  if (edges) props.canvas.edges = edges
}

function edgeIsActive(edge: Pick<Edge, 'source' | 'target'>) {
  return (
    selectedIds.value.has(edge.source)
    || selectedIds.value.has(edge.target)
    || draggedNode.value === edge.source
    || draggedNode.value === edge.target
  )
}

function unlink(target: string, source: string) {
  props.canvas.edges = props.canvas.edges.filter((edge) => edge.target !== target || edge.source !== source)
  markEdited()
}

function appendAudio(id: string, file: File) {
  const base = props.canvas.nodes.find((node) => node.id === id)
  if (!base) return
  const node = store.addNode(props.canvas, 'audio', base.position.x + 324, base.position.y)
  void uploadNodeMedia(node.id, file)
}

async function collect(node: CanvasNode, title: string) {
  try {
    await store.collectAsset(props.canvas.id, node, title)
    ui.notify('已添加到素材库', 'success')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  }
}

async function uploadNodeMedia(nodeId: string, file: File) {
  try {
    await store.replaceMedia(props.canvas, nodeId, file)
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  }
}

function openLibrary(id?: string) {
  libraryTarget.value = id
  const nodeKind = id ? outputKind(props.canvas.nodes.find((node) => node.id === id)?.type) : undefined
  libraryAllowedKinds.value = nodeKind ? [nodeKind] : ['image', 'video', 'audio', 'text']
  libraryOpen.value = true
}

function useLibraryItem(item: AssetLibraryItem) {
  const media: CanvasMedia | undefined = item.mediaUrl
    ? { url: item.mediaUrl, key: item.mediaKey, name: item.mediaName || item.title }
    : undefined
  const data = { title: item.title, media, text: item.text }
  const target = libraryTarget.value
  if (target) {
    store.updateNode(props.canvas, target, data)
  } else {
    const bounds = stage.value?.getBoundingClientRect()
    if (!bounds) return
    const where = flow.screenToFlowPosition({ x: bounds.left + bounds.width / 2 - 140, y: bounds.top + bounds.height / 2 - 75 })
    store.addNode(props.canvas, item.kind, where.x, where.y, data)
  }
  libraryOpen.value = false
}

function dropFiles(event: DragEvent) {
  if (!event.dataTransfer?.files.length) return
  const position = flow.screenToFlowPosition({ x: event.clientX, y: event.clientY })
  Array.from(event.dataTransfer.files).forEach((file, i) => {
    const kind = file.type.split('/')[0]
    if (kind === 'image' || kind === 'video' || kind === 'audio') {
      const node = store.addNode(props.canvas, kind, position.x + i * 26, position.y + i * 26)
      void uploadNodeMedia(node.id, file)
    }
  })
}

function saveViewport(viewport: Viewport) {
  props.canvas.viewport = viewport
  store.scheduleSave(props.canvas, 1200)
}

async function fitCanvas() {
  if (props.canvas.nodes.length) await flow.fitView({ ...fitOptions, duration: 180 })
  else await flow.setViewport({ x: 0, y: 0, zoom: 1 }, { duration: 180 })
}

async function setCover(media: CanvasMedia) {
  try {
    await store.setCover(props.canvas, media)
    ui.notify('已设为画布封面', 'success')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  }
}

async function retrySave() {
  try {
    await store.flushSave(props.canvas)
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  }
}

function showPreview(
  kind: 'image' | 'video',
  media: CanvasMedia,
  meta: { title: string; downloadName: string },
) {
  previewMedia.value = { kind, media, title: meta.title, downloadName: meta.downloadName }
  previewOpen.value = true
}

function createJobHooks(): CanvasJobWatchHooks {
  return {
    onSuccess(job) {
      if (job.jobType === 'canvas_text') ui.notify('画布文本已生成', 'success')
      else if (job.jobType === 'canvas_image') ui.notify('画布图片已生成', 'success')
      else if (job.jobType === 'canvas_video') ui.notify('画布视频已生成', 'success')
    },
    onReview(message) {
      ui.notify(message, 'info')
    },
    onError(message) {
      ui.notify(message, 'error')
    },
    onSettled() {
      void auth.refreshBalance()
    },
  }
}

async function handleGenerate(nodeId: string, effectiveSettings: CanvasGenerationSettings) {
  const node = props.canvas.nodes.find((item) => item.id === nodeId)
  if (!node) return
  const nodeRefs = references.value.get(nodeId) ?? []
  if (node.type === 'image-generation' || node.type === 'video-generation' || node.type === 'text') {
    for (const refNode of nodeRefs) {
      if (refNode.type === 'director' && !isPersistedMediaUrl(refNode.data.media?.url)) {
        const covered = await refreshDirectorNodeCover(refNode.id, { silent: true })
        if (!covered && node.type !== 'text') {
          const refTitle = refNode.data.title?.trim() || '3D 导演台'
          ui.notify(`上游「${refTitle}」封面渲染失败，请先打开导演台保存构图`, 'error')
          return
        }
      }
    }
  }
  const latestRefs = references.value.get(nodeId) ?? []
  if (node.type === 'image-generation' || node.type === 'video-generation') {
    const kindLabels: Record<'image' | 'video' | 'audio', string> = { image: '图片', video: '视频', audio: '音频' }
    for (const refNode of latestRefs) {
      const refKind = outputKind(refNode.type)
      if ((refKind === 'image' || refKind === 'video' || refKind === 'audio') && !isPersistedMediaUrl(refNode.data.media?.url)) {
        const refTitle = refNode.data.title?.trim() || canvasNodeLabels[refNode.type ?? 'image']
        ui.notify(`上游「${refTitle}」尚未生成或上传${kindLabels[refKind]}，请先完成生成或断开连线`, 'error')
        return
      }
    }
  }
  store.updateNode(props.canvas, nodeId, { settings: { ...node.data.settings, ...effectiveSettings } })
  try {
    await store.generateNode(props.canvas, nodeId, latestRefs, createJobHooks())
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
    void auth.refreshBalance()
  }
}

const activeDirectorNodeId = ref<string | null>(null)
const directorCoverLoading = ref<Record<string, boolean>>({})
const directorShotExporting = ref<Record<string, boolean>>({})
const directorCoverDirty = new Set<string>()
const activeDirectorNode = computed(() =>
  activeDirectorNodeId.value
    ? props.canvas.nodes.find((item) => item.id === activeDirectorNodeId.value && item.type === 'director')
    : undefined,
)

function resolveDirectorPanoramaUrl(nodeId: string): string | undefined {
  const refs = references.value.get(nodeId) ?? []
  for (const refNode of refs) {
    if (refNode.type !== 'director' && outputKind(refNode.type) === 'image' && isPersistedMediaUrl(refNode.data.media?.url)) {
      return refNode.data.media!.url
    }
  }
  return undefined
}

function handleSaveDirectorScene(nodeId: string, scene: DirectorSceneState) {
  const existing = props.canvas.nodes.find((item) => item.id === nodeId)
  const title = existing?.data.title?.trim() || '3D 导演台'
  const prevPreview = existing?.data.directorScene?.previewUrl
  const patch: Partial<CanvasNode['data']> = {
    directorScene: scene,
    directorMeta: buildDirectorNodeMeta(nodeId, scene, 'shot'),
  }
  if (scene.previewUrl && isPersistedMediaUrl(scene.previewUrl)) {
    patch.media = {
      url: scene.previewUrl,
      ...(scene.previewKey ? { key: scene.previewKey } : {}),
      name: `${title}-构图.png`,
      createdAt: existing?.data.media?.url === scene.previewUrl ? existing.data.media.createdAt : new Date().toISOString(),
    }
  }
  if (!scene.previewUrl || scene.previewUrl === prevPreview) {
    directorCoverDirty.add(nodeId)
  } else {
    directorCoverDirty.delete(nodeId)
  }
  store.updateNode(props.canvas, nodeId, patch)
}

async function refreshDirectorNodeCover(nodeId: string, options?: { silent?: boolean }): Promise<boolean> {
  if (directorCoverLoading.value[nodeId]) return false
  const node = props.canvas.nodes.find((item) => item.id === nodeId && item.type === 'director')
  if (!node) return false
  const scene = node.data.directorScene ?? createDefaultDirectorScene()
  const title = node.data.title?.trim() || '3D 导演台'
  directorCoverLoading.value = { ...directorCoverLoading.value, [nodeId]: true }
  try {
    const cover = await captureDirectorNodeCover({
      scene,
      title,
      upstreamPanoramaUrl: resolveDirectorPanoramaUrl(nodeId),
    })
    const latestNode = props.canvas.nodes.find((item) => item.id === nodeId && item.type === 'director')
    if (!latestNode) return false
    const latestScene = latestNode.data.directorScene ?? scene
    const nextScene: DirectorSceneState = {
      ...latestScene,
      previewUrl: cover.url,
      previewKey: cover.key,
    }
    directorCoverDirty.delete(nodeId)
    store.updateNode(props.canvas, nodeId, {
      directorScene: nextScene,
      media: cover.media,
      directorMeta: buildDirectorNodeMeta(nodeId, nextScene, 'shot'),
    })
    return true
  } catch (error) {
    if (!options?.silent) {
      ui.notify(apiErrorMessage(error), 'error')
    }
    return false
  } finally {
    const nextMap = { ...directorCoverLoading.value }
    delete nextMap[nodeId]
    directorCoverLoading.value = nextMap
  }
}

async function handleQuickDirectorAiScene(payload: {
  nodeId: string
  scene: DirectorSceneState
  summary: string
}) {
  handleSaveDirectorScene(payload.nodeId, payload.scene)
  ui.notify(payload.summary || '已完成 AI 搭景', 'success')
  await refreshDirectorNodeCover(payload.nodeId, { silent: true })
}

async function handleQuickExportDirectorShot(nodeId: string) {
  if (directorShotExporting.value[nodeId]) return
  const node = props.canvas.nodes.find((item) => item.id === nodeId && item.type === 'director')
  if (!node) return
  const scene = node.data.directorScene ?? createDefaultDirectorScene()
  const title = node.data.title?.trim() || '3D 导演台'
  directorShotExporting.value = { ...directorShotExporting.value, [nodeId]: true }
  try {
    const cover = await captureDirectorNodeCover({
      scene,
      title,
      upstreamPanoramaUrl: resolveDirectorPanoramaUrl(nodeId),
      shortSide: 720,
    })
    const meta = buildDirectorNodeMeta(nodeId, scene, 'shot')
    const nextScene: DirectorSceneState = {
      ...scene,
      previewUrl: cover.url,
      previewKey: cover.key,
    }
    directorCoverDirty.delete(nodeId)
    store.updateNode(props.canvas, nodeId, {
      directorScene: nextScene,
      media: cover.media,
      directorMeta: meta,
    })
    store.addDirectorExportNode(props.canvas, nodeId, 'image', cover.media, meta)
    ui.notify('已导出构图截图到画布', 'success')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    const nextMap = { ...directorShotExporting.value }
    delete nextMap[nodeId]
    directorShotExporting.value = nextMap
  }
}

function handleCloseDirectorDialog() {
  const nodeId = activeDirectorNodeId.value
  activeDirectorNodeId.value = null
  if (!nodeId) return
  const node = props.canvas.nodes.find((item) => item.id === nodeId && item.type === 'director')
  if (!node) return
  if (directorCoverDirty.has(nodeId) || !isPersistedMediaUrl(node.data.media?.url)) {
    void refreshDirectorNodeCover(nodeId, { silent: true })
  }
}

function handleExportDirectorMedia(
  nodeId: string,
  payload: { kind: 'image' | 'video'; media: CanvasMedia; meta: DirectorExportMeta },
) {
  store.addDirectorExportNode(props.canvas, nodeId, payload.kind, payload.media, payload.meta)
}

useCanvasSurfaceKeyboard({
  interactionMode,
  spacePanning,
  isBlocked: () =>
    previewOpen.value
    || libraryOpen.value
    || Boolean(contextMenuCtrl.menu.value)
    || Boolean(activeDirectorNodeId.value),
  isDirty: () => store.isCanvasDirty(props.canvas.id),
  onGroup: groupOps.groupSelection,
  onUngroup: () => groupOps.ungroupSelection(),
})

const CanvasGraphNode: FunctionalComponent<NodeProps<CanvasNode>> = ({ id, type, data, selected }) => {
  const findNode = () => props.canvas.nodes.find((item) => item.id === id)
  return h(CanvasWorkNode, {
    kind: type ?? 'text',
    data: reactive(data),
    canvasName: props.canvas.name,
    selected,
    panelsVisible: selected && selectedIds.value.size === 1 && !draggedNode.value && !selecting.value && !connecting.value,
    generationState: store.generatingNodes[id],
    uploading: store.uploadingNodes[id] ?? false,
    connecting: connecting.value,
    outputConnected: connectedOutputs.value.has(id),
    references: references.value.get(id) ?? [],
    onEdit: (value) => store.updateNode(props.canvas, id, value),
    onReplace: (file) => void uploadNodeMedia(id, file),
    onGenerate: (settings) => void handleGenerate(id, settings),
    onCover: (media) => void setCover(media),
    onPreview: showPreview,
    onCollect: (title) => {
      const current = findNode()
      if (current) void collect(current, title)
    },
    onBrowse: () => openLibrary(id),
    onRemove: () => groupOps.deleteItem(findNode()),
    onUnlink: (source) => unlink(id, source),
    onClipAudio: (file) => appendAudio(id, file),
  })
}
CanvasGraphNode.props = ['id', 'type', 'data', 'selected']
CanvasGraphNode.inheritAttrs = false
const nodeTypes = Object.fromEntries(
  canvasWorkNodeKinds.filter((kind) => kind !== 'director').map((kind) => [kind, CanvasGraphNode]),
)

onBeforeRouteLeave(async () => {
  if (!store.isCanvasDirty(props.canvas.id)) return true
  try {
    await store.flushSave(props.canvas)
    return true
  } catch (error) {
    ui.notify(`画布保存失败，请重试后再离开：${apiErrorMessage(error)}`, 'error')
    return false
  }
})

onMounted(() => {
  void modelCatalog.ensureLoaded()
  store.resumeActiveJobs(props.canvas, createJobHooks())
})

onBeforeUnmount(() => {
  props.canvas.nodes = props.canvas.nodes.map((node) => (node.selected ? { ...node, selected: false } : node))
  props.canvas.edges = props.canvas.edges.map((edge) => (edge.selected ? { ...edge, selected: false } : edge))
  if (store.isCanvasDirty(props.canvas.id)) void store.flushSave(props.canvas).catch(() => {})
})
</script>

<template>
  <main class="canvas-editor">
    <header class="canvas-editor-bar">
      <RouterLink :to="{ name: 'canvas' }" class="ui-icon-button canvas-editor-back" title="返回画布列表" aria-label="返回画布列表">
        <ArrowLeft :size="17" aria-hidden="true" />
      </RouterLink>
      <h1 :title="canvas.name">{{ canvas.name }}</h1>
      <button
        v-if="currentSaveStatus === 'error'"
        type="button"
        class="canvas-save-badge is-error"
        title="点击重试保存"
        @click="retrySave"
      >
        <CloudAlert :size="13" aria-hidden="true" />
        <span>重试保存</span>
      </button>
      <span v-else class="canvas-save-badge" :class="`is-${currentSaveStatus}`">
        <Loader2 v-if="currentSaveStatus === 'saving'" :size="12" class="ui-spin" aria-hidden="true" />
        <Check v-else :size="12" aria-hidden="true" />
        <span>{{ currentSaveStatus === 'saving' ? '保存中' : '已保存' }}</span>
      </span>
      <span class="canvas-editor-bar-divider" aria-hidden="true" />
      <ThemeSwitcher />
    </header>

    <div
      ref="stage"
      class="canvas-editor-stage"
      tabindex="0"
      aria-label="画布"
      @keydown="contextMenuCtrl.stageKey"
      @pointerdown.capture="contextMenuCtrl.stagePointerDown"
      @pointermove.capture="contextMenuCtrl.stagePointerMove"
      @pointerup.capture="contextMenuCtrl.cancelTouchMenu"
      @pointercancel.capture="contextMenuCtrl.cancelTouchMenu"
      @dragover.prevent
      @drop.prevent="dropFiles"
    >
      <VueFlow
        :nodes="canvas.nodes"
        :node-types="nodeTypes"
        :edges="canvas.edges"
        :fit-view="fitOnOpen"
        :fit-view-options="fitOptions"
        :default-viewport="initialViewport"
        :min-zoom="minZoom"
        :max-zoom="maxZoom"
        :snap-to-grid="snap"
        :snap-grid="SNAP_GRID"
        :pro-options="PRO_OPTIONS"
        :is-valid-connection="canConnect"
        :default-edge-options="DEFAULT_EDGE_OPTIONS"
        :connection-line-type="ConnectionLineType.SimpleBezier"
        :selection-on-drag="!panActive"
        :selection-mode="SelectionMode.Partial"
        :pan-on-drag="panOnDragButtons"
        :select-nodes-on-drag="false"
        :zoom-on-double-click="false"
        :edges-reconnectable="false"
        :delete-key-code="DELETE_KEY_CODES"
        :color-mode="theme.resolvedTheme"
        :class="{ 'canvas-hide-edges': !wires, 'has-edge-focus': hasFocusedEdgeNode, 'is-pan-mode': panActive }"
        @update:nodes="setNodes"
        @update:edges="setEdges"
        @connect="connect"
        @node-drag-start="draggedNode = $event.node.id"
        @node-drag="groupOps.handleNodeDrag"
        @node-drag-stop="groupOps.handleNodeDragStop"
        @selection-start="selecting = true"
        @selection-end="selecting = false"
        @edges-delete="markEdited"
        @viewport-change="zoom = $event.zoom"
        @viewport-change-end="saveViewport"
        @pane-context-menu="contextMenuCtrl.contextMenu($event)"
        @node-context-menu="contextMenuCtrl.contextMenu($event.event, { node: $event.node })"
        @edge-context-menu="contextMenuCtrl.contextMenu($event.event, { edge: $event.edge })"
        @connect-start="connecting = true"
        @connect-end="contextMenuCtrl.connectionEnded($event.event, $event.connectionState)"
      >
        <Background v-if="grid" variant="dots" :gap="24" :size="1" :pattern-color="theme.isLight ? '#cbd2dc' : '#37373d'" />
        <MiniMap v-if="minimap" pannable zoomable :style="{ bottom: 'var(--canvas-minimap-bottom, 54px)', width: '152px', height: '100px' }" :node-color="theme.isLight ? '#c98816' : '#b48b47'" :mask-color="theme.isLight ? '#e2e8f0aa' : '#0e0f12bb'" />
        <template #node-group="{ id, data, selected }">
          <CanvasGroupNode
            :id="id"
            :data="reactive(data ?? {})"
            :selected="selected"
            :drop-target="groupOps.dropTargetGroupId.value === id"
            :editing-trigger="groupOps.groupRenameTrigger[id] ?? 0"
            :min-width="groupOps.resizingGroupBounds.value.get(id)?.minWidth ?? GROUP_MIN_WIDTH"
            :min-height="groupOps.resizingGroupBounds.value.get(id)?.minHeight ?? GROUP_MIN_HEIGHT"
            :should-resize="groupOps.canResizeGroup(id)"
            @edit="store.updateNode(props.canvas, id, $event)"
            @resize-start="groupOps.handleGroupResizeStart(id)"
            @resize-end="groupOps.handleGroupResizeEnd(id)"
          />
        </template>
        <template #node-director="{ id, data, selected }">
          <CanvasDirectorNode
            :id="id"
            :canvas-id="canvas.id"
            :data="reactive(data ?? {})"
            :selected="selected"
            :panels-visible="selected && selectedIds.size === 1 && !draggedNode && !selecting && !connecting"
            :upstream-panorama-url="resolveDirectorPanoramaUrl(id)"
            :connecting="connecting"
            :output-connected="connectedOutputs.has(id)"
            :capturing-cover="Boolean(directorCoverLoading[id])"
            :exporting-shot="Boolean(directorShotExporting[id])"
            @open="activeDirectorNodeId = $event"
            @edit="store.updateNode(props.canvas, id, $event)"
            @remove="groupOps.deleteItem(props.canvas.nodes.find((item) => item.id === id))"
            @refresh-cover="void refreshDirectorNodeCover($event)"
            @export-shot="void handleQuickExportDirectorShot($event)"
            @apply-ai-scene="void handleQuickDirectorAiScene($event)"
          />
        </template>
        <template #edge-reference="edge">
          <g :class="{ 'canvas-edge-active': edgeIsActive(edge) }"><SimpleBezierEdge v-bind="edge" /></g>
        </template>
      </VueFlow>

      <CanvasSelectionToolbar
        v-if="selectionBarVisible"
        :active-single-group="activeSingleGroup"
        :selected-nodes-count="selectedNodes.length"
        :selected-groups-count="selectedGroups.length"
        :selected-ids="selectedIds"
        @set-group-color="groupOps.setGroupColor"
        @rename-group="groupOps.triggerGroupRename"
        @fit-group="groupOps.fitGroupBounds"
        @group-selection="groupOps.groupSelection"
        @ungroup-selection="groupOps.ungroupSelection"
        @duplicate-targets="groupOps.duplicateTargets"
        @delete-nodes="groupOps.deleteNodesByIds"
      />

      <CanvasContextMenu
        v-if="contextMenuCtrl.menu.value"
        ref="menuRef"
        :menu="contextMenuCtrl.menu.value"
        :menu-kinds="contextMenuCtrl.menuKinds.value"
        :selected-ids="selectedIds"
        :selected-groups-count="selectedGroups.length"
        @close="contextMenuCtrl.menu.value = undefined"
        @set-group-color="groupOps.setGroupColor"
        @rename-group="groupOps.triggerGroupRename"
        @fit-group="groupOps.fitGroupBounds"
        @ungroup-selection="groupOps.ungroupSelection"
        @group-selection="groupOps.groupSelection"
        @detach-node-from-group="groupOps.detachNodeFromGroup"
        @open-library="openLibrary"
        @duplicate-node="groupOps.duplicateNode"
        @delete-item="groupOps.deleteItem"
        @add-node="contextMenuCtrl.addNode"
        @create-group="groupOps.createGroupAtMenu"
      />

      <CanvasBottomTools
        v-model:interaction-mode="interactionMode"
        v-model:minimap="minimap"
        v-model:grid="grid"
        v-model:snap="snap"
        v-model:wires="wires"
        :zoom="zoom"
        :min-zoom="minZoom"
        :max-zoom="maxZoom"
        @open-library="openLibrary()"
        @zoom-out="flow.zoomOut({ duration: 140 })"
        @reset-zoom="flow.zoomTo(1, { duration: 140 })"
        @zoom-in="flow.zoomIn({ duration: 140 })"
        @fit-canvas="fitCanvas"
      />
    </div>

    <AssetLibraryDialog
      v-model:open="libraryOpen"
      title="素材库"
      mode="single"
      :allowed-kinds="libraryAllowedKinds"
      @select="useLibraryItem"
    />

    <ImagePreview
      v-if="previewMedia?.kind === 'image'"
      v-model:open="previewOpen"
      :src="previewMedia.media.url"
      :title="previewMedia.title"
      :download-name="previewMedia.downloadName"
      library-source-type="canvas"
    />
    <VideoPreview
      v-else-if="previewMedia"
      v-model:open="previewOpen"
      :src="previewMedia.media.url"
      :title="previewMedia.title"
      :download-name="previewMedia.downloadName"
      library-source-type="canvas"
    />

    <DirectorWorkspaceDialog
      v-if="activeDirectorNode"
      :key="activeDirectorNode.id"
      :canvas-id="canvas.id"
      :node-id="activeDirectorNode.id"
      :node-title="activeDirectorNode.data.title?.trim() || '3D 导演台'"
      :scene="activeDirectorNode.data.directorScene"
      :upstream-panorama-url="resolveDirectorPanoramaUrl(activeDirectorNode.id)"
      @close="handleCloseDirectorDialog"
      @save-scene="handleSaveDirectorScene(activeDirectorNode.id, $event)"
      @export-media="handleExportDirectorMedia(activeDirectorNode.id, $event)"
    />
  </main>
</template>

import type { Edge, Node, Viewport } from '@xyflow/vue'
import type { JobOut } from '@/lib/jobs'
import {
  createDefaultDirectorScene,
  sanitizeDirectorMeta,
  sanitizeDirectorScene,
  type DirectorExportMeta,
  type DirectorSceneState,
} from './director/types.ts'

export const canvasWorkNodeKinds = [
  'text',
  'image',
  'video',
  'audio',
  'image-generation',
  'video-generation',
  'director',
] as const
export type CanvasWorkNodeKind = typeof canvasWorkNodeKinds[number]
export const canvasNodeKinds = [...canvasWorkNodeKinds, 'group'] as const
export type CanvasNodeKind = typeof canvasNodeKinds[number]
export type MediaKind = 'image' | 'video' | 'audio'
export type CanvasImageTier = 'web' | '1k' | '2k' | '4k'
export const canvasGroupColors = ['gold', 'indigo', 'emerald', 'violet', 'rose'] as const
export type CanvasGroupColor = typeof canvasGroupColors[number]

export const canvasGroupColorMeta: Record<
  CanvasGroupColor,
  { label: string; dot: string; border: string; bg: string }
> = {
  gold: { label: '暗金', dot: '#e6b450', border: 'rgb(230 180 80 / 32%)', bg: 'rgb(230 180 80 / 3.5%)' },
  indigo: { label: '靛蓝', dot: '#6e9eff', border: 'rgb(110 158 255 / 32%)', bg: 'rgb(110 158 255 / 3.5%)' },
  emerald: { label: '翡翠绿', dot: '#4bc492', border: 'rgb(75 196 146 / 32%)', bg: 'rgb(75 196 146 / 3.5%)' },
  violet: { label: '暮紫', dot: '#a985f5', border: 'rgb(169 133 245 / 32%)', bg: 'rgb(169 133 245 / 3.5%)' },
  rose: { label: '暖红', dot: '#eb7a8f', border: 'rgb(235 122 143 / 32%)', bg: 'rgb(235 122 143 / 3.5%)' },
}

export const canvasNodeLabels: Record<CanvasNodeKind, string> = {
  text: '文本',
  image: '图片素材',
  video: '视频素材',
  audio: '音频素材',
  'image-generation': '图片生成',
  'video-generation': '视频生成',
  director: '3D 导演台',
  group: '分组',
}

export interface CanvasMedia {
  url: string
  key?: string
  name: string
  jobId?: string
  modelId?: string
  createdAt?: string
  example?: boolean
}

export interface CanvasGenerationSettings {
  modelId?: string
  model?: string
  ratio?: string
  tier?: CanvasImageTier
  resolution?: string
  durationSeconds?: number
  duration?: string
}

export interface CanvasNodeSourceMeta {
  projectId?: string
  episodeNumber?: number
  kind: 'style' | 'asset' | 'grid' | 'clip_ref' | 'clip'
  assetId?: string
  clipId?: string
  refKey?: string
  importedAt?: string
}

export type CanvasNodeData = {
  title?: string
  text?: string
  prompt?: string
  draft?: string
  media?: CanvasMedia
  history?: CanvasMedia[]
  settings?: CanvasGenerationSettings
  referenceOrder?: string[]
  color?: CanvasGroupColor
  sourceMeta?: CanvasNodeSourceMeta
  directorScene?: DirectorSceneState
  directorMeta?: DirectorExportMeta
  lastJobId?: string
  lastError?: string
}
export type CanvasNode = Node<CanvasNodeData, CanvasNodeKind>

export interface CanvasAsset {
  id: string
  title: string
  kind: MediaKind | 'text'
  media?: CanvasMedia
  text?: string
  sourceType?: 'canvas' | 'studio' | 'upload'
  sourceId?: string | null
  createdAt?: string
}

export interface CanvasDocument {
  id: string
  name: string
  description: string
  cover?: string
  coverKey?: string | null
  sourceProjectId?: string | null
  sourceEpisodeNumber?: number | null
  sourceProjectName?: string | null
  updatedAt: string
  createdAt?: string
  version: number
  nodeCount: number
  loaded: boolean
  nodes: CanvasNode[]
  edges: Edge[]
  viewport?: Viewport
  activeJobs?: JobOut[]
}

export interface PersistedCanvasMedia {
  url: string
  key?: string
  name: string
  jobId?: string
  modelId?: string
  createdAt?: string
}

export interface PersistedCanvasSettings {
  modelId?: string
  ratio?: string
  tier?: CanvasImageTier
  resolution?: string
  durationSeconds?: number
}

export interface PersistedCanvasNodeData {
  title?: string
  text?: string
  draft?: string
  prompt?: string
  media?: PersistedCanvasMedia
  history?: PersistedCanvasMedia[]
  settings?: PersistedCanvasSettings
  referenceOrder?: string[]
  color?: CanvasGroupColor
  sourceMeta?: CanvasNodeSourceMeta
  directorScene?: DirectorSceneState
  directorMeta?: DirectorExportMeta
  lastJobId?: string
  lastError?: string
}

export interface PersistedCanvasNode {
  id: string
  type: CanvasNodeKind
  position: { x: number; y: number }
  parentId?: string
  width?: number
  height?: number
  data: PersistedCanvasNodeData
}

export interface PersistedCanvasEdge {
  id: string
  source: string
  target: string
}

export interface PersistedCanvasGraph {
  nodes: PersistedCanvasNode[]
  edges: PersistedCanvasEdge[]
}

export const MAX_CANVAS_NODE_HISTORY = 20

export function isGroupNode(kind?: CanvasNodeKind): boolean {
  return kind === 'group'
}

export function isCanvasGroupColor(value: unknown): value is CanvasGroupColor {
  return typeof value === 'string' && (canvasGroupColors as readonly string[]).includes(value)
}

export function isGenerationNode(kind?: CanvasNodeKind) {
  return kind === 'image-generation' || kind === 'video-generation'
}

export function parseCanvasRatio(value?: string | null): number | null {
  if (!value || value === 'auto') return null
  const [width, height] = value.split(':').map(Number)
  if (!width || !height || !Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    return null
  }
  return width / height
}

export function canvasRatio(value = '16:9') {
  return parseCanvasRatio(value) ?? 16 / 9
}

export function computeCanvasMediaBox(ratioValue: number): { width: number; height: number } {
  const r = Number.isFinite(ratioValue) && ratioValue > 0
    ? Math.min(3, Math.max(0.35, ratioValue))
    : 16 / 9
  const baseArea = 256 * 256
  let width = Math.sqrt(baseArea * r)
  let height = Math.sqrt(baseArea / r)
  const maxWidth = 440
  const maxHeight = 340
  const minWidth = 150
  const minHeight = 140

  if (width > maxWidth) {
    height = (height * maxWidth) / width
    width = maxWidth
  }
  if (height > maxHeight) {
    width = (width * maxHeight) / height
    height = maxHeight
  }
  if (width < minWidth) {
    width = minWidth
    height = Math.min(maxHeight, width / r)
  }
  if (height < minHeight) {
    height = minHeight
    width = Math.min(maxWidth, height * r)
  }
  return { width: Math.round(width), height: Math.round(height) }
}

export function outputKind(kind?: CanvasNodeKind): CanvasAsset['kind'] {
  if (kind === 'video-generation') return 'video'
  if (kind === 'image-generation' || kind === 'director') return 'image'
  if (kind === 'group') return 'text'
  return kind ?? 'text'
}

export function canConnectCanvasKinds(source?: CanvasNodeKind, target?: CanvasNodeKind) {
  if (isGroupNode(source) || isGroupNode(target)) return false
  if (target === 'director') return source !== 'director' && outputKind(source) === 'image'
  if (target === 'text') return true
  const output = outputKind(source)
  if (output === 'video') return target === 'video-generation'
  if (target === 'image-generation') return output === 'text' || output === 'image'
  return target === 'video-generation'
}

export function canConnectCanvasNodes(source: CanvasNode, target: CanvasNode) {
  return source.id !== target.id && canConnectCanvasKinds(source.type, target.type)
}

export function createCanvasNode(
  id: string,
  type: CanvasNodeKind,
  x: number,
  y: number,
  data: CanvasNodeData = {},
): CanvasNode {
  if (type === 'group') {
    return {
      id,
      type,
      position: { x, y },
      width: 380,
      height: 260,
      connectable: false,
      zIndex: -1,
      data: { color: 'gold', ...data },
    }
  }
  if (type === 'director') {
    return {
      id,
      type,
      position: { x, y },
      data: {
        title: '3D 导演台',
        directorScene: createDefaultDirectorScene(),
        ...data,
      },
    }
  }
  return { id, type, position: { x, y }, data }
}

function normalizePositiveDimension(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
    return Math.min(10000, Math.round(value * 100) / 100)
  }
  if (typeof value === 'string') {
    const parsed = Number.parseFloat(value)
    if (Number.isFinite(parsed) && parsed > 0) {
      return Math.min(10000, Math.round(parsed * 100) / 100)
    }
  }
  return undefined
}

export function readCanvasNodeSize(node: Pick<CanvasNode, 'width' | 'height' | 'style' | 'measured'>): {
  width?: number
  height?: number
} {
  const styleObj = typeof node.style === 'object' && node.style !== null ? node.style : undefined
  const width =
    normalizePositiveDimension(node.width)
    ?? normalizePositiveDimension(node.measured?.width)
    ?? normalizePositiveDimension(styleObj?.width)
  const height =
    normalizePositiveDimension(node.height)
    ?? normalizePositiveDimension(node.measured?.height)
    ?? normalizePositiveDimension(styleObj?.height)
  return { width, height }
}

/**
 * 判断节点数组是否已满足单层分组拓扑顺序且节点类型与父节点引用有效。
 */
export function isCanvasNodesTopologicallyOrdered(nodes: readonly CanvasNode[]): boolean {
  const groupIds = new Set<string>()
  let seenWorkNode = false

  for (const node of nodes) {
    if (!node.id || !isCanvasNodeKind(node.type)) return false
    if (node.type === 'group') {
      if (seenWorkNode || node.parentId) return false
      groupIds.add(node.id)
    } else {
      seenWorkNode = true
      if (node.parentId && !groupIds.has(node.parentId)) return false
    }
  }

  return true
}

/**
 * 保证单层分组拓扑顺序：所有 group 节点永远排在非 group 节点之前，并清理失效/自引用/多层 parentId。
 */
export function sortCanvasNodesTopologically(nodes: readonly CanvasNode[]): CanvasNode[] {
  const groupIds = new Set(nodes.filter((node) => node.type === 'group' && node.id).map((node) => node.id))
  const groups: CanvasNode[] = []
  const workNodes: CanvasNode[] = []

  for (const node of nodes) {
    if (!node.id || !isCanvasNodeKind(node.type)) continue
    if (node.type === 'group') {
      const { width, height } = readCanvasNodeSize(node)
      const safeW = width ?? 380
      const safeH = height ?? 260
      groups.push({
        ...node,
        parentId: undefined,
        width: safeW,
        height: safeH,
        connectable: false,
        zIndex: node.zIndex ?? -1,
      })
    } else {
      const nextParent = node.parentId && groupIds.has(node.parentId) ? node.parentId : undefined
      workNodes.push(
        nextParent === node.parentId
          ? node
          : { ...node, parentId: nextParent },
      )
    }
  }

  return [...groups, ...workNodes]
}

export function isPersistedMediaUrl(url?: string | null): boolean {
  if (typeof url !== 'string') return false
  const cleaned = url.trim()
  if (!cleaned) return false
  const lower = cleaned.toLowerCase()
  if (lower.startsWith('blob:') || lower.startsWith('data:')) return false
  return lower.startsWith('https://') || lower.startsWith('http://') || cleaned.startsWith('/')
}

export function sanitizeCanvasMedia(media?: CanvasMedia | null): PersistedCanvasMedia | undefined {
  if (!media || !isPersistedMediaUrl(media.url)) return undefined
  const out: PersistedCanvasMedia = {
    url: media.url.trim(),
    name: (media.name ?? '').slice(0, 255),
  }
  if (media.key) out.key = media.key.slice(0, 512)
  if (media.jobId) out.jobId = media.jobId.slice(0, 64)
  if (media.modelId) out.modelId = media.modelId.slice(0, 48)
  if (media.createdAt) out.createdAt = media.createdAt.slice(0, 64)
  return out
}

function sanitizeCanvasSettings(settings?: CanvasGenerationSettings | null): PersistedCanvasSettings | undefined {
  if (!settings) return undefined
  const out: PersistedCanvasSettings = {}
  if (settings.modelId) out.modelId = settings.modelId.slice(0, 48)
  if (settings.ratio) out.ratio = settings.ratio.slice(0, 16)
  if (settings.tier && ['web', '1k', '2k', '4k'].includes(settings.tier)) {
    out.tier = settings.tier
  }
  if (settings.resolution) out.resolution = settings.resolution.slice(0, 16)
  if (
    typeof settings.durationSeconds === 'number'
    && Number.isFinite(settings.durationSeconds)
    && settings.durationSeconds >= 1
    && settings.durationSeconds <= 60
  ) {
    out.durationSeconds = Math.round(settings.durationSeconds)
  }
  return Object.keys(out).length ? out : undefined
}

function sanitizeSourceMeta(raw?: CanvasNodeSourceMeta | null): CanvasNodeSourceMeta | undefined {
  if (!raw || typeof raw !== 'object') return undefined
  if (!['style', 'asset', 'grid', 'clip_ref', 'clip'].includes(raw.kind)) return undefined
  const out: CanvasNodeSourceMeta = { kind: raw.kind }
  if (typeof raw.projectId === 'string' && raw.projectId) out.projectId = raw.projectId.slice(0, 64)
  if (typeof raw.episodeNumber === 'number' && Number.isInteger(raw.episodeNumber) && raw.episodeNumber >= 1) {
    out.episodeNumber = raw.episodeNumber
  }
  if (typeof raw.assetId === 'string' && raw.assetId) out.assetId = raw.assetId.slice(0, 64)
  if (typeof raw.clipId === 'string' && raw.clipId) out.clipId = raw.clipId.slice(0, 64)
  if (typeof raw.refKey === 'string' && raw.refKey) out.refKey = raw.refKey.slice(0, 128)
  if (typeof raw.importedAt === 'string' && raw.importedAt) out.importedAt = raw.importedAt.slice(0, 64)
  return out
}

function isCanvasNodeKind(value: unknown): value is CanvasNodeKind {
  return typeof value === 'string' && (canvasNodeKinds as readonly string[]).includes(value)
}

export function serializeCanvasGraph(nodes: readonly CanvasNode[], edges: readonly Edge[]): PersistedCanvasGraph {
  const orderedNodes = sortCanvasNodesTopologically(nodes)
  const validNodeIds = new Set<string>()
  const groupNodeIds = new Set<string>()
  const serializedNodes: PersistedCanvasNode[] = []

  for (const node of orderedNodes) {
    if (!node.id || !isCanvasNodeKind(node.type)) continue
    validNodeIds.add(node.id)
    if (node.type === 'group') groupNodeIds.add(node.id)
    const raw = node.data ?? {}
    const data: PersistedCanvasNodeData = {}
    if (raw.title) data.title = raw.title.slice(0, 120)
    if (raw.text !== undefined) data.text = raw.text
    if (raw.draft !== undefined) data.draft = raw.draft
    if (raw.prompt !== undefined) data.prompt = raw.prompt

    const media = sanitizeCanvasMedia(raw.media)
    if (media) data.media = media

    if (Array.isArray(raw.history) && raw.history.length) {
      const cleaned = raw.history
        .map((item) => sanitizeCanvasMedia(item))
        .filter((item): item is PersistedCanvasMedia => Boolean(item))
        .slice(-MAX_CANVAS_NODE_HISTORY)
      if (cleaned.length) data.history = cleaned
    }

    const settings = sanitizeCanvasSettings(raw.settings)
    if (settings) data.settings = settings

    if (Array.isArray(raw.referenceOrder) && raw.referenceOrder.length) {
      data.referenceOrder = raw.referenceOrder.filter((id) => typeof id === 'string' && id.length > 0).slice(0, 64)
    }
    if (node.type === 'group' && isCanvasGroupColor(raw.color)) {
      data.color = raw.color
    }
    const sourceMeta = sanitizeSourceMeta(raw.sourceMeta)
    if (sourceMeta) data.sourceMeta = sourceMeta
    if (node.type === 'director') {
      const directorScene = sanitizeDirectorScene(raw.directorScene)
      if (directorScene) data.directorScene = directorScene
    }
    const directorMeta = sanitizeDirectorMeta(raw.directorMeta)
    if (directorMeta) data.directorMeta = directorMeta
    if (raw.lastJobId) data.lastJobId = raw.lastJobId.slice(0, 64)
    if (raw.lastError) data.lastError = raw.lastError.slice(0, 1000)

    const x = Number.isFinite(node.position?.x) ? Math.round(node.position.x * 100) / 100 : 0
    const y = Number.isFinite(node.position?.y) ? Math.round(node.position.y * 100) / 100 : 0
    const entry: PersistedCanvasNode = {
      id: node.id,
      type: node.type,
      position: { x, y },
      data,
    }
    if (node.type === 'group') {
      const { width, height } = readCanvasNodeSize(node)
      entry.width = width ?? 380
      entry.height = height ?? 260
    } else if (node.parentId && groupNodeIds.has(node.parentId)) {
      entry.parentId = node.parentId
    }
    serializedNodes.push(entry)
  }

  const seenEdges = new Set<string>()
  const serializedEdges: PersistedCanvasEdge[] = []
  for (const edge of edges) {
    if (
      !edge.id
      || !validNodeIds.has(edge.source)
      || !validNodeIds.has(edge.target)
      || groupNodeIds.has(edge.source)
      || groupNodeIds.has(edge.target)
    ) {
      continue
    }
    const dedupeKey = `${edge.source}->${edge.target}`
    if (seenEdges.has(dedupeKey)) continue
    seenEdges.add(dedupeKey)
    serializedEdges.push({
      id: edge.id,
      source: edge.source,
      target: edge.target,
    })
  }

  return {
    nodes: serializedNodes,
    edges: serializedEdges,
  }
}

export function hydrateCanvasGraph(graph: PersistedCanvasGraph | null | undefined): {
  nodes: CanvasNode[]
  edges: Edge[]
} {
  if (!graph) return { nodes: [], edges: [] }
  const rawNodes: CanvasNode[] = (graph.nodes ?? []).map((item) => {
    const directorScene = item.type === 'director'
      ? (sanitizeDirectorScene(item.data?.directorScene) ?? createDefaultDirectorScene())
      : undefined
    const hydratedMedia = item.data?.media
      ? { ...item.data.media }
      : (directorScene?.previewUrl
          ? {
              url: directorScene.previewUrl,
              ...(directorScene.previewKey ? { key: directorScene.previewKey } : {}),
              name: `${item.data?.title?.trim() || '3D 导演台'}-构图.jpg`,
            }
          : undefined)
    const base = createCanvasNode(item.id, item.type, item.position?.x ?? 0, item.position?.y ?? 0, {
      ...item.data,
      media: hydratedMedia,
      history: item.data?.history ? item.data.history.map((h) => ({ ...h })) : undefined,
      settings: item.data?.settings ? { ...item.data.settings } : undefined,
      referenceOrder: item.data?.referenceOrder ? [...item.data.referenceOrder] : undefined,
      color: item.type === 'group' && isCanvasGroupColor(item.data?.color) ? item.data.color : undefined,
      sourceMeta: sanitizeSourceMeta(item.data?.sourceMeta),
      ...(directorScene ? { directorScene } : {}),
      directorMeta: sanitizeDirectorMeta(item.data?.directorMeta),
    })
    if (item.type === 'group') {
      const width = normalizePositiveDimension(item.width) ?? 380
      const height = normalizePositiveDimension(item.height) ?? 260
      return {
        ...base,
        width,
        height,
        connectable: false,
        zIndex: -1,
      }
    }
    return item.parentId ? { ...base, parentId: item.parentId } : base
  })
  const nodes = sortCanvasNodesTopologically(rawNodes)
  const groupIds = new Set(nodes.filter((n) => n.type === 'group').map((n) => n.id))
  const edges: Edge[] = (graph.edges ?? [])
    .filter((edge) => !groupIds.has(edge.source) && !groupIds.has(edge.target))
    .map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
    }))
  return { nodes, edges }
}

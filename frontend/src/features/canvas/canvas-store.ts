import type { Edge } from '@xyflow/vue'
import axios from 'axios'
import { defineStore } from 'pinia'
import { reactive } from 'vue'
import { useUserAssetsStore } from '@/features/assets/user-assets-store'
import { apiErrorMessage } from '@/lib/api-error'
import { createClientId, createIdempotencyKey } from '@/lib/http'
import { isJobWatchAbortedError, JobFailureError, watchJob, type JobOut } from '@/lib/jobs'
import { uploadFileToOss } from '@/lib/oss'
import { useModelCatalogStore } from '@/stores/modelCatalog'
import {
  archiveCanvasApi,
  createCanvasApi,
  generateCanvasNodeApi,
  getCanvasDetailApi,
  listCanvasesApi,
  updateCanvasApi,
  type CanvasDetailOut,
  type CanvasGenerateBody,
  type CanvasGenerateReference,
  type CanvasSummaryOut,
} from './api'
import { mergeCanvasOnConflict, type CanvasSyncedGraphIds } from './canvas-merge'
import {
  canvasNodeLabels,
  createCanvasNode,
  hydrateCanvasGraph,
  isCanvasNodesTopologicallyOrdered,
  isGroupNode,
  isPersistedMediaUrl,
  MAX_CANVAS_NODE_HISTORY,
  outputKind,
  serializeCanvasGraph,
  sortCanvasNodesTopologically,
  type CanvasDocument,
  type CanvasMedia,
  type CanvasNode,
  type CanvasNodeData,
  type CanvasNodeKind,
  type MediaKind,
} from './canvas-model'
import type { DirectorExportMeta } from './director/types'

export type CanvasSaveStatus = 'idle' | 'saving' | 'saved' | 'error'

export interface CanvasNodeGenerationState {
  jobId: string
  jobType: string
  status: JobOut['status']
  progress: number
  stepLabel: string
}

export interface CanvasJobWatchHooks {
  onSuccess?: (job: JobOut) => void
  onReview?: (message: string) => void
  onError?: (message: string) => void
  onSettled?: () => void
}

const saveTimers = new Map<string, ReturnType<typeof setTimeout>>()
const pendingSaves = new Map<string, Promise<void>>()
const watchedJobControllers = new Map<string, AbortController>()
const pendingGenerateKeys = new Map<string, string>()
const dirtyCanvasIds = new Set<string>()
const lastSyncedGraphIds = new Map<string, CanvasSyncedGraphIds>()

function snapshotGraphIds(nodes: readonly CanvasNode[], edges: readonly Edge[]): CanvasSyncedGraphIds {
  return {
    nodes: new Set(nodes.map((node) => node.id)),
    edges: new Set(edges.map((edge) => edge.id)),
  }
}

function buildGenerateReferences(nodes: readonly CanvasNode[]): CanvasGenerateReference[] {
  return nodes.map((refNode) => {
    const kind = outputKind(refNode.type)
    const rawUrl = refNode.data.media?.url
    return {
      nodeId: refNode.id,
      kind,
      title: refNode.data.title || canvasNodeLabels[refNode.type ?? 'text'],
      text: refNode.data.text ?? null,
      mediaUrl: isPersistedMediaUrl(rawUrl) ? rawUrl! : null,
    }
  })
}

function defaultStepLabel(status: JobOut['status'], stepLabel?: string | null): string {
  if (stepLabel && stepLabel.trim()) return stepLabel.trim()
  if (status === 'queued') return '排队中...'
  if (status === 'polling') return '等待生成结果...'
  return '正在生成...'
}

function mapSummaryToDocument(summary: CanvasSummaryOut, existing?: CanvasDocument): CanvasDocument {
  if (existing && existing.loaded) {
    return {
      ...existing,
      name: summary.name,
      description: summary.description,
      cover: summary.coverUrl ?? existing.cover,
      sourceProjectId: summary.sourceProjectId ?? existing.sourceProjectId ?? null,
      sourceEpisodeNumber: summary.sourceEpisodeNumber ?? existing.sourceEpisodeNumber ?? null,
      sourceProjectName: summary.sourceProjectName ?? existing.sourceProjectName ?? null,
      updatedAt: summary.updatedAt,
      createdAt: summary.createdAt,
      version: Math.max(existing.version, summary.version),
      nodeCount: existing.nodes.length,
    }
  }
  return {
    id: summary.id,
    name: summary.name,
    description: summary.description,
    cover: summary.coverUrl ?? undefined,
    coverKey: null,
    sourceProjectId: summary.sourceProjectId ?? null,
    sourceEpisodeNumber: summary.sourceEpisodeNumber ?? null,
    sourceProjectName: summary.sourceProjectName ?? null,
    updatedAt: summary.updatedAt,
    createdAt: summary.createdAt,
    version: summary.version,
    nodeCount: summary.nodeCount,
    loaded: false,
    nodes: [],
    edges: [],
  }
}

function mapDetailToDocument(detail: CanvasDetailOut): CanvasDocument {
  const { nodes, edges } = hydrateCanvasGraph(detail.graphData)
  return {
    id: detail.id,
    name: detail.name,
    description: detail.description,
    cover: detail.coverUrl ?? undefined,
    coverKey: detail.coverKey ?? null,
    sourceProjectId: detail.sourceProjectId ?? null,
    sourceEpisodeNumber: detail.sourceEpisodeNumber ?? null,
    sourceProjectName: detail.sourceProjectName ?? null,
    updatedAt: detail.updatedAt,
    createdAt: detail.createdAt,
    version: detail.version,
    nodeCount: detail.nodeCount,
    loaded: true,
    nodes,
    edges,
    viewport: detail.viewport ?? undefined,
    activeJobs: detail.activeJobs ?? [],
  }
}

function isVersionConflict(error: unknown): boolean {
  if (!axios.isAxiosError(error)) return false
  return error.response?.status === 409
}

export const useCanvasStore = defineStore('canvases', {
  state: () => ({
    canvases: [] as CanvasDocument[],
    canvasesLoading: false,
    canvasesLoaded: false,
    saveStatus: {} as Record<string, CanvasSaveStatus>,
    uploadingNodes: {} as Record<string, boolean>,
    generatingNodes: {} as Record<string, CanvasNodeGenerationState>,
  }),
  actions: {
    getCanvas(id: string): CanvasDocument | undefined {
      return this.canvases.find((item) => item.id === id)
    },

    applyImportedSummary(summary: CanvasSummaryOut) {
      const idx = this.canvases.findIndex((c) => c.id === summary.id)
      const mapped = mapSummaryToDocument(summary)
      if (idx >= 0) {
        this.canvases[idx] = mapped
      } else {
        this.canvases.unshift(mapped)
      }
      this.saveStatus[summary.id] = 'saved'
    },

    async fetchCanvases() {
      this.canvasesLoading = true
      try {
        const summaries = await listCanvasesApi()
        const existingMap = new Map(this.canvases.map((c) => [c.id, c]))
        this.canvases = summaries.map((summary) =>
          mapSummaryToDocument(summary, existingMap.get(summary.id)),
        )
        this.canvasesLoaded = true
      } finally {
        this.canvasesLoading = false
      }
    },

    isCanvasDirty(id: string): boolean {
      return (
        dirtyCanvasIds.has(id)
        || saveTimers.has(id)
        || pendingSaves.has(id)
        || this.saveStatus[id] === 'error'
      )
    },

    async fetchCanvasDetail(id: string): Promise<CanvasDocument> {
      const inflightSave = pendingSaves.get(id)
      if (inflightSave) {
        await inflightSave.catch(() => {})
      }
      const detail = await getCanvasDetailApi(id)
      const doc = mapDetailToDocument(detail)
      const idx = this.canvases.findIndex((c) => c.id === id)
      if (idx >= 0) {
        this.canvases[idx] = doc
      } else {
        this.canvases.unshift(doc)
      }
      dirtyCanvasIds.delete(id)
      lastSyncedGraphIds.set(id, snapshotGraphIds(doc.nodes, doc.edges))
      this.saveStatus[id] = 'saved'
      return this.canvases.find((c) => c.id === id) ?? doc
    },

    async createCanvas(name: string, description = ''): Promise<CanvasDocument> {
      const detail = await createCanvasApi({ name: name.trim(), description: description.trim() })
      const doc = mapDetailToDocument(detail)
      this.canvases.unshift(doc)
      dirtyCanvasIds.delete(doc.id)
      lastSyncedGraphIds.set(doc.id, snapshotGraphIds(doc.nodes, doc.edges))
      this.saveStatus[doc.id] = 'saved'
      return this.canvases[0] ?? doc
    },

    async renameCanvas(canvas: CanvasDocument, name: string) {
      const trimmed = name.trim()
      if (!trimmed || trimmed === canvas.name) return
      canvas.name = trimmed
      await this.flushSave(canvas)
    },

    async updateCanvasMeta(
      canvas: CanvasDocument,
      patch: {
        name: string
        description: string
        cover?: string | null
        coverKey?: string | null
      },
    ) {
      const trimmedName = patch.name.trim()
      if (!trimmedName) return
      const trimmedDesc = patch.description.trim()
      const coverUrl = patch.cover && isPersistedMediaUrl(patch.cover) ? patch.cover : null
      const coverKey = coverUrl ? (patch.coverKey ?? null) : null

      const submit = async (expectedVersion: number) =>
        updateCanvasApi(canvas.id, {
          expectedVersion,
          name: trimmedName,
          description: trimmedDesc,
          coverUrl,
          coverKey,
        })

      let updated: CanvasDetailOut
      try {
        updated = await submit(canvas.version)
      } catch (error) {
        if (!isVersionConflict(error)) throw error
        const latest = await getCanvasDetailApi(canvas.id)
        updated = await submit(latest.version)
      }

      canvas.name = updated.name
      canvas.description = updated.description
      canvas.cover = updated.coverUrl ?? undefined
      canvas.coverKey = updated.coverKey ?? null
      canvas.version = updated.version
      canvas.updatedAt = updated.updatedAt
    },

    async deleteCanvas(id: string) {
      this.cancelScheduledSave(id)
      await archiveCanvasApi(id)
      dirtyCanvasIds.delete(id)
      lastSyncedGraphIds.delete(id)
      this.canvases = this.canvases.filter((item) => item.id !== id)
      delete this.saveStatus[id]
    },

    cancelScheduledSave(id: string) {
      const timer = saveTimers.get(id)
      if (timer !== undefined) {
        clearTimeout(timer)
        saveTimers.delete(id)
      }
    },

    scheduleSave(canvas: CanvasDocument, delayMs = 800) {
      dirtyCanvasIds.add(canvas.id)
      this.cancelScheduledSave(canvas.id)
      const timer = setTimeout(() => {
        saveTimers.delete(canvas.id)
        void this.flushSave(canvas)
      }, delayMs)
      saveTimers.set(canvas.id, timer)
    },

    async flushSave(canvas: CanvasDocument): Promise<void> {
      this.cancelScheduledSave(canvas.id)
      const existing = pendingSaves.get(canvas.id)
      if (existing) {
        await existing
      }

      const run = async (attempt = 0): Promise<void> => {
        this.saveStatus[canvas.id] = 'saving'
        const graphData = serializeCanvasGraph(canvas.nodes, canvas.edges)
        const coverUrl = isPersistedMediaUrl(canvas.cover) ? canvas.cover : null
        try {
          const updated = await updateCanvasApi(canvas.id, {
            expectedVersion: canvas.version,
            name: canvas.name,
            description: canvas.description,
            coverKey: canvas.coverKey ?? null,
            coverUrl,
            viewport: canvas.viewport ?? null,
            graphData,
          })
          canvas.version = updated.version
          canvas.nodeCount = updated.nodeCount
          canvas.updatedAt = updated.updatedAt
          const live = this.getCanvas(canvas.id)
          if (live && live !== canvas) {
            live.version = Math.max(live.version, updated.version)
            live.nodeCount = updated.nodeCount
            live.updatedAt = updated.updatedAt
          }
          dirtyCanvasIds.delete(canvas.id)
          lastSyncedGraphIds.set(canvas.id, snapshotGraphIds(canvas.nodes, canvas.edges))
          this.saveStatus[canvas.id] = 'saved'
        } catch (error) {
          if (isVersionConflict(error) && attempt === 0) {
            const latest = await getCanvasDetailApi(canvas.id)
            // Three-way merge: preserve local edits/deletions while keeping worker updates and server-added nodes/edges.
            const merged = mergeCanvasOnConflict({
              localNodes: canvas.nodes,
              localEdges: canvas.edges,
              serverGraph: latest.graphData,
              baseIds: lastSyncedGraphIds.get(canvas.id) ?? null,
            })
            for (const [nodeId, patch] of merged.changedNodeFields) {
              const localNode = canvas.nodes.find((item) => item.id === nodeId)
              if (localNode) {
                Object.assign(reactive(localNode.data), patch)
              }
            }
            if (merged.nodes.length !== canvas.nodes.length) {
              canvas.nodes = merged.nodes
              canvas.nodeCount = merged.nodes.length
            }
            if (merged.edges.length !== canvas.edges.length) {
              canvas.edges = merged.edges
            }
            lastSyncedGraphIds.set(canvas.id, {
              nodes: new Set(latest.graphData.nodes.map((node) => node.id)),
              edges: new Set(latest.graphData.edges.map((edge) => edge.id)),
            })
            canvas.version = latest.version
            await run(1)
            return
          }
          this.saveStatus[canvas.id] = 'error'
          throw error
        }
      }

      const promise = run().finally(() => {
        if (pendingSaves.get(canvas.id) === promise) {
          pendingSaves.delete(canvas.id)
        }
      })
      pendingSaves.set(canvas.id, promise)
      await promise
    },

    addNode(canvas: CanvasDocument, type: CanvasNodeKind, x: number, y: number, data?: CanvasNodeData) {
      const node = { ...createCanvasNode(createClientId(), type, x, y, data), selected: true }
      const nextNodes = sortCanvasNodesTopologically([
        ...canvas.nodes.map((item) => (item.selected ? { ...item, selected: false } : item)),
        node,
      ])
      canvas.nodes = nextNodes
      canvas.edges = canvas.edges.map((item) => (item.selected ? { ...item, selected: false } : item))
      canvas.nodeCount = canvas.nodes.length
      canvas.updatedAt = new Date().toISOString()
      this.scheduleSave(canvas)
      return node
    },

    addDirectorExportNode(
      canvas: CanvasDocument,
      sourceDirectorNodeId: string,
      kind: 'image' | 'video',
      media: CanvasMedia,
      directorMeta: DirectorExportMeta,
    ) {
      const source = canvas.nodes.find((item) => item.id === sourceDirectorNodeId)
      const baseX = (source?.position?.x ?? 120) + 370
      let y = source?.position?.y ?? 120
      const occupied = [...canvas.nodes].sort((a, b) => (a.position?.y ?? 0) - (b.position?.y ?? 0))
      for (const other of occupied) {
        const ox = other.position?.x ?? 0
        const oy = other.position?.y ?? 0
        if (Math.abs(ox - baseX) < 300 && Math.abs(oy - y) < 250) {
          y = oy + 260
        }
      }
      const title =
        kind === 'video'
          ? `${directorMeta.cameraName} 运镜导出`
          : media.name.replace(/\.[^.]+$/, '') || `${directorMeta.cameraName} 构图`
      const created = this.addNode(canvas, kind, baseX, y, {
        title,
        media,
        history: [media],
        directorMeta,
      })
      if (source) {
        canvas.edges = [
          ...canvas.edges,
          {
            id: `edge-${createClientId()}`,
            source: source.id,
            target: created.id,
            type: 'reference',
          },
        ]
        this.scheduleSave(canvas)
      }
      return created
    },

    updateNode(canvas: CanvasDocument, id: string, changes: Partial<CanvasNodeData>) {
      const node = canvas.nodes.find((item) => item.id === id)
      if (!node) return
      // Vue Flow keeps node objects raw. Update the reactive data without replacing the node.
      Object.assign(reactive(node.data), changes)
      canvas.updatedAt = new Date().toISOString()
      this.scheduleSave(canvas)
    },

    async replaceMedia(canvas: CanvasDocument, id: string, file: File) {
      const node = canvas.nodes.find((item) => item.id === id)
      if (!node) return
      const kind = outputKind(node.type)
      const uploadKind: MediaKind = kind === 'video' || kind === 'audio' ? kind : 'image'
      this.uploadingNodes[id] = true
      try {
        const uploaded = await uploadFileToOss(file, uploadKind)
        const media: CanvasMedia = {
          url: uploaded.url,
          key: uploaded.key,
          name: file.name,
          createdAt: new Date().toISOString(),
        }
        const current = canvas.nodes.find((item) => item.id === id)
        if (!current) return
        this.updateNode(
          canvas,
          id,
          current.type?.endsWith('-generation')
            ? { media, history: [...(current.data.history ?? []), media] }
            : { media },
        )
        await this.flushSave(canvas)
      } finally {
        delete this.uploadingNodes[id]
      }
    },

    async setCover(canvas: CanvasDocument, media: CanvasMedia) {
      if (!isPersistedMediaUrl(media.url)) return
      canvas.cover = media.url
      canvas.coverKey = media.key ?? null
      canvas.updatedAt = new Date().toISOString()
      await this.flushSave(canvas)
    },

    replaceNodes(canvas: CanvasDocument, nodes: CanvasNode[]) {
      const keptIds = new Set(nodes.map((node) => node.id))
      const removedGroupIds = new Set(
        canvas.nodes
          .filter((node) => isGroupNode(node.type) && !keptIds.has(node.id))
          .map((node) => node.id),
      )
      const hasOrphanedChildren = removedGroupIds.size > 0
        && nodes.some((node) => Boolean(node.parentId && removedGroupIds.has(node.parentId)))
      const cascadeNodes = hasOrphanedChildren
        ? nodes.filter((node) => !(node.parentId && removedGroupIds.has(node.parentId)))
        : nodes
      const finalNodes = isCanvasNodesTopologicallyOrdered(cascadeNodes)
        ? cascadeNodes
        : sortCanvasNodesTopologically(cascadeNodes)
      const finalIds = new Set(finalNodes.map((node) => node.id))
      const removedCount = canvas.nodes.filter((node) => !finalIds.has(node.id)).length
      canvas.nodes = finalNodes
      if (canvas.nodeCount !== finalNodes.length) {
        canvas.nodeCount = finalNodes.length
      }
      if (!removedCount) return

      canvas.edges = canvas.edges.filter((edge) => finalIds.has(edge.source) && finalIds.has(edge.target))
      canvas.updatedAt = new Date().toISOString()
      this.scheduleSave(canvas)
    },

    async collectAsset(canvasId: string, node: CanvasNode, title: string) {
      if (isGroupNode(node.type)) return
      const userAssets = useUserAssetsStore()
      if (!userAssets.loaded) {
        await userAssets.ensureLoaded().catch(() => {})
      }
      const { media, text } = node.data
      const kind = outputKind(node.type)
      if (kind === 'text') {
        const trimmed = text?.trim()
        if (!trimmed) return
        if (userAssets.items.some((a) => a.kind === 'text' && a.title === title && a.textContent === trimmed)) return
        await userAssets.createAsset({
          kind: 'text',
          title,
          textContent: trimmed,
          sourceType: 'canvas',
          sourceId: canvasId,
        })
        return
      }
      if (!media || !isPersistedMediaUrl(media.url)) return
      if (
        userAssets.isSaved(kind, media.url, media.key ?? null)
        || userAssets.items.some((a) => a.title === title && a.mediaUrl === media.url)
      ) {
        return
      }
      await userAssets.createAsset({
        kind,
        title,
        mediaKey: media.key ?? null,
        mediaUrl: media.url,
        mediaName: media.name,
        sourceType: 'canvas',
        sourceId: canvasId,
      })
    },

    async generateNode(
      canvas: CanvasDocument,
      nodeId: string,
      references: readonly CanvasNode[],
      hooks?: CanvasJobWatchHooks,
    ): Promise<JobOut | null> {
      const node = canvas.nodes.find((item) => item.id === nodeId)
      if (!node) return null

      let kind: CanvasGenerateBody['kind']
      if (node.type === 'text') kind = 'text'
      else if (node.type === 'image-generation') kind = 'image'
      else if (node.type === 'video-generation') kind = 'video'
      else return null

      if (this.generatingNodes[nodeId]) return null

      const submittingJobId = `__submitting__:${createIdempotencyKey()}`
      const expectedJobType =
        kind === 'text' ? 'canvas_text' : kind === 'image' ? 'canvas_image' : 'canvas_video'
      this.generatingNodes[nodeId] = {
        jobId: submittingJobId,
        jobType: expectedJobType,
        status: 'queued',
        progress: 0,
        stepLabel: '正在提交...',
      }

      const actionKey = `${canvas.id}:${nodeId}`
      const idempotencyKey = pendingGenerateKeys.get(actionKey) ?? createIdempotencyKey()
      pendingGenerateKeys.set(actionKey, idempotencyKey)

      try {
        // Persist latest node / prompt / settings before dispatching worker writeback.
        await this.flushSave(canvas)

        const current = (this.getCanvas(canvas.id) ?? canvas).nodes.find((item) => item.id === nodeId)
        if (!current) {
          pendingGenerateKeys.delete(actionKey)
          return null
        }

        const settings = current.data.settings
        const baseText = current.data.text ?? ''
        const body: CanvasGenerateBody = {
          kind,
          prompt: current.data.prompt ?? '',
          currentText: kind === 'text' ? baseText : null,
          modelId: settings?.modelId ?? null,
          ratio: kind !== 'text' ? (settings?.ratio ?? '16:9') : null,
          tier: kind === 'image' ? (settings?.tier ?? '1k') : null,
          resolution: kind === 'video' ? (settings?.resolution ?? '720p') : null,
          durationSeconds: kind === 'video' ? (settings?.durationSeconds ?? null) : null,
          references: buildGenerateReferences(references),
        }

        const accepted = await generateCanvasNodeApi(canvas.id, nodeId, body, idempotencyKey)
        pendingGenerateKeys.delete(actionKey)
        const currentData = reactive(current.data)
        currentData.lastJobId = accepted.job.id
        currentData.lastError = undefined
        if (canvas.activeJobs) {
          canvas.activeJobs = [
            ...canvas.activeJobs.filter((item) => item.id !== accepted.job.id),
            accepted.job,
          ]
        } else {
          canvas.activeJobs = [accepted.job]
        }
        hooks?.onSettled?.()
        void this.watchCanvasJob(canvas, nodeId, accepted.job, { ...hooks, baseText })
        return accepted.job
      } catch (error) {
        if (axios.isAxiosError(error) && error.response && error.response.status < 500) {
          pendingGenerateKeys.delete(actionKey)
        }
        throw error
      } finally {
        if (this.generatingNodes[nodeId]?.jobId === submittingJobId) {
          delete this.generatingNodes[nodeId]
        }
      }
    },

    resumeActiveJobs(canvas: CanvasDocument, hooks?: CanvasJobWatchHooks) {
      const activeJobs = canvas.activeJobs ?? []
      for (const job of activeJobs) {
        if (!job.targetId || watchedJobControllers.has(job.id)) continue
        const node = canvas.nodes.find((item) => item.id === job.targetId)
        if (!node) continue
        void this.watchCanvasJob(canvas, job.targetId, job, {
          ...hooks,
          baseText: node.data.text ?? '',
        })
      }
    },

    async watchCanvasJob(
      canvas: CanvasDocument,
      nodeId: string,
      initialJob: JobOut,
      options?: CanvasJobWatchHooks & { baseText?: string },
    ): Promise<void> {
      if (watchedJobControllers.has(initialJob.id)) return
      const controller = new AbortController()
      watchedJobControllers.set(initialJob.id, controller)

      this.generatingNodes[nodeId] = {
        jobId: initialJob.id,
        jobType: initialJob.jobType,
        status: initialJob.status,
        progress: initialJob.progress,
        stepLabel: defaultStepLabel(initialJob.status, initialJob.stepLabel),
      }

      let wasAborted = false
      try {
        const finalJob = await watchJob(
          initialJob.id,
          (snapshot) => {
            if (this.generatingNodes[nodeId]?.jobId === initialJob.id) {
              this.generatingNodes[nodeId] = {
                jobId: snapshot.id,
                jobType: snapshot.jobType,
                status: snapshot.status,
                progress: snapshot.progress,
                stepLabel: defaultStepLabel(snapshot.status, snapshot.stepLabel),
              }
            }
          },
          { signal: controller.signal },
        )

        const doc = this.getCanvas(canvas.id) ?? canvas
        const target = doc.nodes.find((item) => item.id === nodeId)
        if (target) {
          const targetData = reactive(target.data)
          const res = finalJob.resultPayload ?? {}
          if (finalJob.jobType === 'canvas_text') {
            const generatedText = typeof res.text === 'string' ? res.text : ''
            if (generatedText) {
              const currentText = targetData.text ?? ''
              const expectedBase = options?.baseText ?? ''
              if (currentText === expectedBase) {
                targetData.text = generatedText
                targetData.draft = undefined
              } else {
                targetData.draft = generatedText
              }
            }
          } else if (finalJob.jobType === 'canvas_image' || finalJob.jobType === 'canvas_video') {
            const url =
              typeof res.imageUrl === 'string'
                ? res.imageUrl
                : typeof res.videoUrl === 'string'
                  ? res.videoUrl
                  : ''
            const key =
              typeof res.imageKey === 'string'
                ? res.imageKey
                : typeof res.videoKey === 'string'
                  ? res.videoKey
                  : undefined
            const modelId = typeof res.modelId === 'string' ? res.modelId : undefined
            const rawMediaName = typeof res.mediaName === 'string' ? res.mediaName.trim() : ''
            if (url) {
              const ext = finalJob.jobType === 'canvas_video' ? 'mp4' : 'png'
              const catalog = useModelCatalogStore()
              const catalogModel = modelId
                ? [...catalog.imageModels, ...catalog.videoModels].find((item) => item.id === modelId)
                : undefined
              const displayName = rawMediaName
                || (catalogModel?.displayName ? `${catalogModel.displayName}.${ext}` : `generated.${ext}`)
              const media: CanvasMedia = {
                url,
                key,
                name: displayName,
                jobId: finalJob.id,
                modelId,
                createdAt: finalJob.finishedAt || new Date().toISOString(),
              }
              targetData.media = media
              const prevHistory = targetData.history ?? []
              if (!prevHistory.some((item) => item.jobId === finalJob.id)) {
                targetData.history = [...prevHistory, media].slice(-MAX_CANVAS_NODE_HISTORY)
              }
            }
          }
          targetData.lastJobId = finalJob.id
          targetData.lastError = undefined
        }

        // Worker bumped canvases.version inside FOR UPDATE; advance locally to avoid unnecessary 409.
        doc.version += 1
        doc.updatedAt = finalJob.finishedAt || new Date().toISOString()
        if (doc.activeJobs) {
          doc.activeJobs = doc.activeJobs.filter((item) => item.id !== finalJob.id)
        }
        options?.onSuccess?.(finalJob)
      } catch (error) {
        if (controller.signal.aborted || isJobWatchAbortedError(error)) {
          wasAborted = true
          return
        }
        const message = apiErrorMessage(error)
        const doc = this.getCanvas(canvas.id) ?? canvas
        const target = doc.nodes.find((item) => item.id === nodeId)
        if (target) {
          const targetData = reactive(target.data)
          targetData.lastJobId = initialJob.id
          targetData.lastError = message
        }
        if (doc.activeJobs) {
          doc.activeJobs = doc.activeJobs.filter((item) => item.id !== initialJob.id)
        }
        if (error instanceof JobFailureError) {
          doc.version += 1
        }
        if (error instanceof JobFailureError && error.status === 'review') {
          ;(options?.onReview ?? options?.onError)?.(message)
        } else {
          options?.onError?.(message)
        }
      } finally {
        if (watchedJobControllers.get(initialJob.id) === controller) {
          watchedJobControllers.delete(initialJob.id)
        }
        if (this.generatingNodes[nodeId]?.jobId === initialJob.id) {
          delete this.generatingNodes[nodeId]
        }
        if (!wasAborted) {
          options?.onSettled?.()
        }
      }
    },

    clearAll() {
      for (const timer of saveTimers.values()) clearTimeout(timer)
      saveTimers.clear()
      pendingSaves.clear()
      dirtyCanvasIds.clear()
      lastSyncedGraphIds.clear()
      for (const controller of watchedJobControllers.values()) controller.abort()
      watchedJobControllers.clear()
      pendingGenerateKeys.clear()
      this.canvases = []
      this.canvasesLoading = false
      this.canvasesLoaded = false
      this.saveStatus = {}
      this.uploadingNodes = {}
      this.generatingNodes = {}
    },
  },
})

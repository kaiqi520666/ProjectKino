import type { Edge } from '@xyflow/vue'
import {
  hydrateCanvasGraph,
  MAX_CANVAS_NODE_HISTORY,
  sortCanvasNodesTopologically,
  type CanvasMedia,
  type CanvasNode,
  type PersistedCanvasGraph,
} from './canvas-model.ts'

export interface CanvasSyncedGraphIds {
  nodes: ReadonlySet<string>
  edges: ReadonlySet<string>
}

export function mergeCanvasMediaHistory(
  localHistory: readonly CanvasMedia[] | undefined,
  serverHistory: readonly CanvasMedia[] | undefined,
  maxItems = MAX_CANVAS_NODE_HISTORY,
): CanvasMedia[] {
  const merged: CanvasMedia[] = []
  const seen = new Set<string>()
  const pushUnique = (item: CanvasMedia) => {
    const dedupeKey = item.jobId ? `job:${item.jobId}` : `url:${item.url}`
    if (seen.has(dedupeKey)) return
    seen.add(dedupeKey)
    merged.push({ ...item })
  }
  for (const item of localHistory ?? []) pushUnique(item)
  for (const item of serverHistory ?? []) pushUnique(item)
  return merged.slice(-maxItems)
}

/**
 * Three-way conflict merge between local canvas state and latest server graph:
 * - Preserves local edits and explicit local deletions (nodes/edges present in `baseIds`
 *   but absent from local).
 * - Merges worker-produced media/history/draft/text/lastJobId on shared nodes.
 * - Retains server-added nodes and edges (absent from both local and `baseIds`,
 *   such as concurrent Studio imports or edits in another tab).
 */
export function mergeCanvasOnConflict(params: {
  localNodes: readonly CanvasNode[]
  localEdges: readonly Edge[]
  serverGraph: PersistedCanvasGraph
  baseIds?: CanvasSyncedGraphIds | null
}): { nodes: CanvasNode[]; edges: Edge[]; changedNodeFields: Map<string, Partial<CanvasNode['data']>> } {
  const { localNodes, localEdges, serverGraph, baseIds } = params
  const hydratedServer = hydrateCanvasGraph(serverGraph)
  const serverNodeMap = new Map(hydratedServer.nodes.map((node) => [node.id, node]))
  const localNodeIds = new Set(localNodes.map((node) => node.id))
  const changedNodeFields = new Map<string, Partial<CanvasNode['data']>>()

  for (const localNode of localNodes) {
    const srv = serverNodeMap.get(localNode.id)
    if (!srv) continue
    const patch: Partial<CanvasNode['data']> = {}
    const mergedHistory = mergeCanvasMediaHistory(localNode.data.history, srv.data.history)
    if (mergedHistory.length > (localNode.data.history?.length ?? 0)) {
      patch.history = mergedHistory
      if (srv.data.media) {
        patch.media = { ...srv.data.media }
      }
    } else if (srv.data.media && !localNode.data.media) {
      patch.media = { ...srv.data.media }
    } else if (
      srv.data.media?.jobId
      && srv.data.media.jobId !== localNode.data.media?.jobId
      && !(localNode.data.history ?? []).some((item) => item.jobId === srv.data.media?.jobId)
    ) {
      patch.history = mergedHistory
      patch.media = { ...srv.data.media }
    }
    if (srv.data.draft && !localNode.data.draft) {
      patch.draft = srv.data.draft
    }
    if (srv.data.text && !localNode.data.text) {
      patch.text = srv.data.text
    }
    if (srv.data.lastJobId && !localNode.data.lastJobId) {
      patch.lastJobId = srv.data.lastJobId
    }
    if (srv.data.directorScene && !localNode.data.directorScene) {
      patch.directorScene = srv.data.directorScene
    }
    if (srv.data.directorMeta && !localNode.data.directorMeta) {
      patch.directorMeta = srv.data.directorMeta
    }
    if (Object.keys(patch).length > 0) {
      changedNodeFields.set(localNode.id, patch)
    }
  }

  const baseNodeIds = baseIds?.nodes ?? new Set<string>()
  const addedServerNodes = hydratedServer.nodes.filter(
    (srvNode) => !localNodeIds.has(srvNode.id) && !baseNodeIds.has(srvNode.id),
  )

  const mergedNodes = addedServerNodes.length
    ? sortCanvasNodesTopologically([...localNodes, ...addedServerNodes])
    : [...localNodes]
  const validNodeIds = new Set(mergedNodes.map((node) => node.id))

  const localEdgeIds = new Set(localEdges.map((edge) => edge.id))
  const localEdgePairs = new Set(localEdges.map((edge) => `${edge.source}->${edge.target}`))
  const baseEdgeIds = baseIds?.edges ?? new Set<string>()
  const addedServerEdges = hydratedServer.edges.filter((edge) => {
    if (localEdgeIds.has(edge.id) || baseEdgeIds.has(edge.id)) return false
    if (localEdgePairs.has(`${edge.source}->${edge.target}`)) return false
    return validNodeIds.has(edge.source) && validNodeIds.has(edge.target)
  })

  const mergedEdges = addedServerEdges.length ? [...localEdges, ...addedServerEdges] : [...localEdges]
  return { nodes: mergedNodes, edges: mergedEdges, changedNodeFields }
}

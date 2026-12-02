import { reactive, ref, type ComputedRef, type Ref } from 'vue'
import type { Edge, NodeDragEvent, ShouldResize, XYPosition } from '@xyflow/vue'
import {
  attachNodeToGroup,
  collectCascadeDeleteIds,
  computeGroupResizeBounds,
  createEmptyGroupNode,
  DEFAULT_WORK_NODE_HEIGHT,
  DEFAULT_WORK_NODE_WIDTH,
  detachNodesFromGroup,
  duplicateCanvasNodes,
  expandGroupToFitChild,
  findDropTargetGroupId,
  fitGroupToChildren,
  GROUP_DEFAULT_HEIGHT,
  GROUP_DEFAULT_WIDTH,
  groupSelectedNodes,
  isGroupResizeAllowed,
  ungroupSelectedNodes,
  type CanvasNodeRect,
  type GroupResizeBounds,
} from '../canvas-group'
import {
  isGroupNode,
  sortCanvasNodesTopologically,
  type CanvasDocument,
  type CanvasGroupColor,
  type CanvasNode,
} from '../canvas-model'
import type { CanvasMenuState } from '../components/CanvasContextMenu.vue'

export interface UseCanvasGroupOpsOptions {
  getCanvas: () => CanvasDocument
  selectedIds: ComputedRef<Set<string>>
  selectedGroups: ComputedRef<CanvasNode[]>
  draggedNode: Ref<string | undefined>
  menu: Ref<CanvasMenuState | undefined>
  getInternalNode: (id: string) => {
    internals: { positionAbsolute: XYPosition }
    measured?: { width?: number; height?: number }
  } | undefined
  deleteElements: (params: { nodes: CanvasNode[]; edges: Edge[] }) => Promise<unknown>
  updateNode: (canvas: CanvasDocument, id: string, patch: { color?: CanvasGroupColor }) => void
  markEdited: () => void
}

export function useCanvasGroupOperations(options: UseCanvasGroupOpsOptions) {
  const dropTargetGroupId = ref<string>()
  const groupRenameTrigger = reactive<Record<string, number>>({})
  const resizingGroupBounds = ref<Map<string, GroupResizeBounds>>(new Map())

  function getNodeRect(node: CanvasNode): CanvasNodeRect {
    const internal = options.getInternalNode(node.id)
    const x = internal?.internals.positionAbsolute.x ?? node.position.x
    const y = internal?.internals.positionAbsolute.y ?? node.position.y
    const measuredW = internal?.measured?.width
    const measuredH = internal?.measured?.height
    const fallbackW = isGroupNode(node.type) ? (node.width ?? GROUP_DEFAULT_WIDTH) : DEFAULT_WORK_NODE_WIDTH
    const fallbackH = isGroupNode(node.type) ? (node.height ?? GROUP_DEFAULT_HEIGHT) : DEFAULT_WORK_NODE_HEIGHT
    return {
      x,
      y,
      width: typeof measuredW === 'number' && measuredW > 0 ? measuredW : fallbackW,
      height: typeof measuredH === 'number' && measuredH > 0 ? measuredH : fallbackH,
    }
  }

  function getNodeAbsPos(node: CanvasNode): XYPosition {
    const internal = options.getInternalNode(node.id)
    if (internal) return { x: internal.internals.positionAbsolute.x, y: internal.internals.positionAbsolute.y }
    const canvas = options.getCanvas()
    if (node.parentId) {
      const parent = canvas.nodes.find((item) => item.id === node.parentId)
      if (parent) return { x: parent.position.x + node.position.x, y: parent.position.y + node.position.y }
    }
    return { x: node.position.x, y: node.position.y }
  }

  function createGroupAtMenu() {
    const placement = options.menu.value
    if (!placement) return
    options.menu.value = undefined
    const canvas = options.getCanvas()
    const group = { ...createEmptyGroupNode(placement.position.x, placement.position.y, canvas.nodes), selected: true }
    canvas.nodes = sortCanvasNodesTopologically([
      ...canvas.nodes.map((node) => (node.selected ? { ...node, selected: false } : node)),
      group,
    ])
    canvas.nodeCount = canvas.nodes.length
    options.markEdited()
    groupRenameTrigger[group.id] = (groupRenameTrigger[group.id] ?? 0) + 1
  }

  function groupSelection() {
    options.menu.value = undefined
    const canvas = options.getCanvas()
    const result = groupSelectedNodes(canvas.nodes, options.selectedIds.value, getNodeRect)
    if (!result) return
    canvas.nodes = result.nodes
    canvas.nodeCount = result.nodes.length
    options.markEdited()
  }

  function ungroupSelection(explicitGroupIds?: ReadonlySet<string>) {
    options.menu.value = undefined
    const targetIds = explicitGroupIds ?? new Set(options.selectedGroups.value.map((node) => node.id))
    if (!targetIds.size) return
    const canvas = options.getCanvas()
    const result = ungroupSelectedNodes(canvas.nodes, targetIds, getNodeAbsPos)
    canvas.nodes = result.nodes
    canvas.nodeCount = result.nodes.length
    options.markEdited()
  }

  function detachNodeFromGroup(nodeId: string) {
    options.menu.value = undefined
    const canvas = options.getCanvas()
    canvas.nodes = detachNodesFromGroup(canvas.nodes, new Set([nodeId]), getNodeAbsPos)
    options.markEdited()
  }

  function fitGroupBounds(groupId: string) {
    options.menu.value = undefined
    const canvas = options.getCanvas()
    canvas.nodes = fitGroupToChildren(canvas.nodes, groupId, getNodeRect)
    options.markEdited()
  }

  function setGroupColor(groupId: string, color: CanvasGroupColor) {
    options.updateNode(options.getCanvas(), groupId, { color })
  }

  function triggerGroupRename(groupId: string) {
    options.menu.value = undefined
    groupRenameTrigger[groupId] = (groupRenameTrigger[groupId] ?? 0) + 1
  }

  function duplicateTargets(targetIds: ReadonlySet<string>) {
    options.menu.value = undefined
    if (!targetIds.size) return
    const canvas = options.getCanvas()
    const result = duplicateCanvasNodes(canvas.nodes, canvas.edges, targetIds, getNodeAbsPos)
    canvas.nodes = result.nodes
    canvas.edges = result.edges
    canvas.nodeCount = result.nodes.length
    options.markEdited()
  }

  function duplicateNode(node: CanvasNode) {
    duplicateTargets(new Set([node.id]))
  }

  function deleteNodesByIds(ids: ReadonlySet<string>) {
    options.menu.value = undefined
    if (!ids.size) return
    const canvas = options.getCanvas()
    const expanded = collectCascadeDeleteIds(canvas.nodes, ids)
    const nodesToDelete = canvas.nodes.filter((node) => expanded.has(node.id))
    void options.deleteElements({ nodes: nodesToDelete, edges: [] })
  }

  function deleteItem(node?: CanvasNode, edge?: Edge) {
    options.menu.value = undefined
    if (node) {
      deleteNodesByIds(new Set([node.id]))
      return
    }
    void options.deleteElements({ nodes: [], edges: edge ? [edge] : [] })
  }

  function handleNodeDrag({ node }: NodeDragEvent) {
    const canvas = options.getCanvas()
    const live = canvas.nodes.find((item) => item.id === node.id)
    if (!live) return
    const syncedNodes =
      live.position.x === node.position.x && live.position.y === node.position.y
        ? canvas.nodes
        : canvas.nodes.map((item) => (item.id === live.id ? { ...item, position: { ...node.position } } : item))
    if (live.parentId) {
      dropTargetGroupId.value = undefined
      const rect = getNodeRect(live)
      const expanded = expandGroupToFitChild(syncedNodes, live.id, { width: rect.width, height: rect.height })
      if (expanded !== syncedNodes) canvas.nodes = expanded
      return
    }
    dropTargetGroupId.value = !isGroupNode(live.type) ? findDropTargetGroupId(syncedNodes, live.id, getNodeRect) : undefined
  }

  function handleNodeDragStop({ node }: NodeDragEvent) {
    options.draggedNode.value = undefined
    const targetGroupId = dropTargetGroupId.value
    dropTargetGroupId.value = undefined
    const canvas = options.getCanvas()
    if (targetGroupId) {
      const live = canvas.nodes.find((item) => item.id === node.id)
      if (live && !live.parentId && !isGroupNode(live.type)) {
        canvas.nodes = attachNodeToGroup(canvas.nodes, live.id, targetGroupId, getNodeRect)
      }
    }
    options.markEdited()
  }

  function handleGroupResizeStart(groupId: string) {
    const bounds = computeGroupResizeBounds(options.getCanvas().nodes, groupId, getNodeRect)
    if (bounds) resizingGroupBounds.value.set(groupId, bounds)
  }

  function canResizeGroup(groupId: string): ShouldResize {
    return (_event, params) => {
      const bounds =
        resizingGroupBounds.value.get(groupId)
        ?? computeGroupResizeBounds(options.getCanvas().nodes, groupId, getNodeRect)
      return isGroupResizeAllowed(bounds, {
        x: params.x,
        y: params.y,
        width: params.width,
        height: params.height,
      })
    }
  }

  function handleGroupResizeEnd(groupId: string) {
    resizingGroupBounds.value.delete(groupId)
    options.markEdited()
  }

  return {
    dropTargetGroupId,
    groupRenameTrigger,
    resizingGroupBounds,
    createGroupAtMenu,
    groupSelection,
    ungroupSelection,
    detachNodeFromGroup,
    fitGroupBounds,
    setGroupColor,
    triggerGroupRename,
    duplicateTargets,
    duplicateNode,
    deleteNodesByIds,
    deleteItem,
    handleNodeDrag,
    handleNodeDragStop,
    handleGroupResizeStart,
    canResizeGroup,
    handleGroupResizeEnd,
  }
}

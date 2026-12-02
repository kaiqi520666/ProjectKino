import type { Edge, XYPosition } from '@xyflow/vue'
import { createClientId } from '../../lib/http.ts'
import {
  createCanvasNode,
  isGroupNode,
  readCanvasNodeSize,
  sortCanvasNodesTopologically,
  type CanvasGroupColor,
  type CanvasNode,
} from './canvas-model.ts'

export { sortCanvasNodesTopologically }

export const GROUP_PADDING_X = 24
export const GROUP_PADDING_TOP = 24
export const GROUP_PADDING_BOTTOM = 24
export const GROUP_MIN_WIDTH = 220
export const GROUP_MIN_HEIGHT = 150
export const GROUP_DEFAULT_WIDTH = 380
export const GROUP_DEFAULT_HEIGHT = 260
export const DEFAULT_WORK_NODE_WIDTH = 280
export const DEFAULT_WORK_NODE_HEIGHT = 180

export interface CanvasNodeRect {
  x: number
  y: number
  width: number
  height: number
}

export interface GroupResizeBounds {
  minWidth: number
  minHeight: number
  maxLeft: number
  maxTop: number
  minRight: number
  minBottom: number
  hasChildren: boolean
}

export type CanvasRectLookup = (node: CanvasNode) => CanvasNodeRect
export type CanvasAbsPosLookup = (node: CanvasNode) => XYPosition

export function nextGroupTitle(nodes: readonly CanvasNode[]): string {
  const usedNumbers = new Set<number>()
  for (const node of nodes) {
    if (!isGroupNode(node.type)) continue
    const match = /^分组\s*(\d+)$/.exec((node.data?.title ?? '').trim())
    if (match) {
      usedNumbers.add(Number(match[1]))
    }
  }
  let index = 1
  while (usedNumbers.has(index)) {
    index += 1
  }
  return `分组 ${index}`
}

export function createEmptyGroupNode(
  x: number,
  y: number,
  existingNodes: readonly CanvasNode[],
  color: CanvasGroupColor = 'gold',
  createId: () => string = () => createClientId(),
): CanvasNode {
  return {
    ...createCanvasNode(createId(), 'group', x, y, {
      title: nextGroupTitle(existingNodes),
      color,
    }),
    width: GROUP_DEFAULT_WIDTH,
    height: GROUP_DEFAULT_HEIGHT,
  }
}

export function groupSelectedNodes(
  nodes: readonly CanvasNode[],
  selectedIds: ReadonlySet<string>,
  rectLookup: CanvasRectLookup,
  createId: () => string = () => createClientId(),
): { nodes: CanvasNode[]; groupId: string } | null {
  const selectedNodes = nodes.filter((node) => selectedIds.has(node.id))
  if (!selectedNodes.length) return null

  const selectedGroups = selectedNodes.filter((node) => isGroupNode(node.type))
  const selectedGroupIds = new Set(selectedGroups.map((node) => node.id))
  const memberWorkNodes = nodes.filter(
    (node) =>
      !isGroupNode(node.type)
      && (selectedIds.has(node.id) || Boolean(node.parentId && selectedGroupIds.has(node.parentId))),
  )
  const memberWorkIds = new Set(memberWorkNodes.map((node) => node.id))

  if (selectedGroups.length === 0 && memberWorkNodes.length < 2) {
    return null
  }
  if (selectedGroups.length === 1 && memberWorkNodes.length === 0) {
    return null
  }

  const rectSourceNodes = memberWorkNodes.length ? memberWorkNodes : selectedGroups
  const rects = rectSourceNodes.map((node) => ({ node, rect: rectLookup(node) }))
  const minX = Math.min(...rects.map((item) => item.rect.x))
  const minY = Math.min(...rects.map((item) => item.rect.y))
  const maxX = Math.max(...rects.map((item) => item.rect.x + item.rect.width))
  const maxY = Math.max(...rects.map((item) => item.rect.y + item.rect.height))

  const groupX = minX - GROUP_PADDING_X
  const groupY = minY - GROUP_PADDING_TOP
  const width = Math.max(GROUP_MIN_WIDTH, maxX - minX + GROUP_PADDING_X * 2)
  const height = Math.max(GROUP_MIN_HEIGHT, maxY - minY + GROUP_PADDING_TOP + GROUP_PADDING_BOTTOM)

  const anchorGroup = selectedGroups[0]
  const targetGroupId = anchorGroup?.id ?? createId()
  const absorbedGroupIds = new Set(selectedGroups.slice(1).map((node) => node.id))

  const rectById = new Map(rects.map((item) => [item.node.id, item.rect]))
  const updatedGroup: CanvasNode = anchorGroup
    ? {
        ...anchorGroup,
        position: { x: groupX, y: groupY },
        width,
        height,
        selected: true,
        connectable: false,
        zIndex: anchorGroup.zIndex ?? -1,
      }
    : {
        ...createCanvasNode(targetGroupId, 'group', groupX, groupY, {
          title: nextGroupTitle(nodes),
          color: 'gold',
        }),
        width,
        height,
        selected: true,
      }

  const nextNodes: CanvasNode[] = []
  if (!anchorGroup) {
    nextNodes.push(updatedGroup)
  }

  for (const node of nodes) {
    if (node.id === targetGroupId) {
      nextNodes.push(updatedGroup)
      continue
    }
    if (absorbedGroupIds.has(node.id)) {
      continue
    }
    if (memberWorkIds.has(node.id)) {
      const rect = rectById.get(node.id)!
      nextNodes.push({
        ...node,
        parentId: targetGroupId,
        position: { x: rect.x - groupX, y: rect.y - groupY },
        selected: false,
      })
      continue
    }
    nextNodes.push(node.selected ? { ...node, selected: false } : node)
  }

  return {
    nodes: sortCanvasNodesTopologically(nextNodes),
    groupId: targetGroupId,
  }
}

export function ungroupSelectedNodes(
  nodes: readonly CanvasNode[],
  groupIds: ReadonlySet<string>,
  absPosLookup: CanvasAbsPosLookup,
): { nodes: CanvasNode[]; releasedIds: string[] } {
  const actualGroupIds = new Set(
    nodes.filter((node) => isGroupNode(node.type) && groupIds.has(node.id)).map((node) => node.id),
  )
  if (!actualGroupIds.size) {
    return { nodes: [...nodes], releasedIds: [] }
  }

  const releasedIds: string[] = []
  const nextNodes: CanvasNode[] = []

  for (const node of nodes) {
    if (actualGroupIds.has(node.id)) continue
    if (node.parentId && actualGroupIds.has(node.parentId)) {
      const abs = absPosLookup(node)
      releasedIds.push(node.id)
      nextNodes.push({
        ...node,
        parentId: undefined,
        position: { x: abs.x, y: abs.y },
        selected: true,
      })
    } else {
      nextNodes.push(node.selected ? { ...node, selected: false } : node)
    }
  }

  return {
    nodes: sortCanvasNodesTopologically(nextNodes),
    releasedIds,
  }
}

export function detachNodesFromGroup(
  nodes: readonly CanvasNode[],
  nodeIds: ReadonlySet<string>,
  absPosLookup: CanvasAbsPosLookup,
): CanvasNode[] {
  let changed = false
  const nextNodes = nodes.map((node) => {
    if (!isGroupNode(node.type) && node.parentId && nodeIds.has(node.id)) {
      changed = true
      const abs = absPosLookup(node)
      return {
        ...node,
        parentId: undefined,
        position: { x: abs.x, y: abs.y },
      }
    }
    return node
  })
  return changed ? sortCanvasNodesTopologically(nextNodes) : [...nodes]
}

export function expandGroupToFitChild(
  nodes: CanvasNode[],
  childId: string,
  childSize: { width: number; height: number },
  knownGroupSize?: { width: number; height: number },
): CanvasNode[] {
  const child = nodes.find((node) => node.id === childId)
  if (!child?.parentId) return nodes
  const group = nodes.find((node) => node.id === child.parentId && isGroupNode(node.type))
  if (!group) return nodes

  const parsedGroupSize = readCanvasNodeSize(group)
  const currentW = parsedGroupSize.width ?? knownGroupSize?.width ?? GROUP_DEFAULT_WIDTH
  const currentH = parsedGroupSize.height ?? knownGroupSize?.height ?? GROUP_DEFAULT_HEIGHT

  const shiftX = Math.max(0, Math.round((GROUP_PADDING_X - child.position.x) * 100) / 100)
  const shiftY = Math.max(0, Math.round((GROUP_PADDING_TOP - child.position.y) * 100) / 100)
  const requiredRight = child.position.x + shiftX + childSize.width + GROUP_PADDING_X
  const requiredBottom = child.position.y + shiftY + childSize.height + GROUP_PADDING_BOTTOM

  const nextWidth = Math.max(GROUP_MIN_WIDTH, currentW + shiftX, Math.ceil(requiredRight))
  const nextHeight = Math.max(GROUP_MIN_HEIGHT, currentH + shiftY, Math.ceil(requiredBottom))

  if (shiftX === 0 && shiftY === 0 && nextWidth === currentW && nextHeight === currentH) {
    return nodes
  }

  return nodes.map((node) => {
    if (node.id === group.id) {
      return {
        ...node,
        position: {
          x: node.position.x - shiftX,
          y: node.position.y - shiftY,
        },
        width: nextWidth,
        height: nextHeight,
      }
    }
    if (node.parentId === group.id && (shiftX > 0 || shiftY > 0)) {
      return {
        ...node,
        position: {
          x: node.position.x + shiftX,
          y: node.position.y + shiftY,
        },
      }
    }
    return node
  })
}

export function attachNodeToGroup(
  nodes: readonly CanvasNode[],
  nodeId: string,
  groupId: string,
  rectLookup: CanvasRectLookup,
): CanvasNode[] {
  const target = nodes.find((node) => node.id === nodeId && !isGroupNode(node.type))
  const group = nodes.find((node) => node.id === groupId && isGroupNode(node.type))
  if (!target || !group || target.parentId === groupId) return [...nodes]

  const targetRect = rectLookup(target)
  const groupRect = rectLookup(group)
  const updated = nodes.map((node) =>
    node.id === nodeId
      ? {
          ...node,
          parentId: groupId,
          position: {
            x: targetRect.x - groupRect.x,
            y: targetRect.y - groupRect.y,
          },
        }
      : node,
  )
  return sortCanvasNodesTopologically(
    expandGroupToFitChild(updated, nodeId, { width: targetRect.width, height: targetRect.height }),
  )
}

export function fitGroupToChildren(
  nodes: readonly CanvasNode[],
  groupId: string,
  rectLookup: CanvasRectLookup,
): CanvasNode[] {
  const group = nodes.find((node) => node.id === groupId && isGroupNode(node.type))
  const children = nodes.filter((node) => node.parentId === groupId)
  if (!group || !children.length) return [...nodes]

  const rects = children.map((child) => ({ child, rect: rectLookup(child) }))
  const minX = Math.min(...rects.map((item) => item.rect.x))
  const minY = Math.min(...rects.map((item) => item.rect.y))
  const maxX = Math.max(...rects.map((item) => item.rect.x + item.rect.width))
  const maxY = Math.max(...rects.map((item) => item.rect.y + item.rect.height))

  const groupX = minX - GROUP_PADDING_X
  const groupY = minY - GROUP_PADDING_TOP
  const width = Math.max(GROUP_MIN_WIDTH, Math.ceil(maxX - minX + GROUP_PADDING_X * 2))
  const height = Math.max(GROUP_MIN_HEIGHT, Math.ceil(maxY - minY + GROUP_PADDING_TOP + GROUP_PADDING_BOTTOM))
  const rectById = new Map(rects.map((item) => [item.child.id, item.rect]))

  return nodes.map((node) => {
    if (node.id === groupId) {
      return {
        ...node,
        position: { x: groupX, y: groupY },
        width,
        height,
      }
    }
    const rect = rectById.get(node.id)
    if (rect) {
      return {
        ...node,
        position: { x: rect.x - groupX, y: rect.y - groupY },
      }
    }
    return node
  })
}

export function computeGroupResizeBounds(
  nodes: readonly CanvasNode[],
  groupId: string,
  rectLookup: CanvasRectLookup,
): GroupResizeBounds | null {
  const group = nodes.find((node) => node.id === groupId && isGroupNode(node.type))
  if (!group) return null

  const children = nodes.filter((node) => node.parentId === groupId)
  if (!children.length) {
    return {
      minWidth: GROUP_MIN_WIDTH,
      minHeight: GROUP_MIN_HEIGHT,
      maxLeft: Number.POSITIVE_INFINITY,
      maxTop: Number.POSITIVE_INFINITY,
      minRight: Number.NEGATIVE_INFINITY,
      minBottom: Number.NEGATIVE_INFINITY,
      hasChildren: false,
    }
  }

  const groupRect = rectLookup(group)
  const childRects = children.map(rectLookup)
  const childMinX = Math.min(...childRects.map((rect) => rect.x))
  const childMinY = Math.min(...childRects.map((rect) => rect.y))
  const childMaxX = Math.max(...childRects.map((rect) => rect.x + rect.width))
  const childMaxY = Math.max(...childRects.map((rect) => rect.y + rect.height))

  const reqLeft = childMinX - GROUP_PADDING_X
  const reqTop = childMinY - GROUP_PADDING_TOP
  const reqRight = childMaxX + GROUP_PADDING_X
  const reqBottom = childMaxY + GROUP_PADDING_BOTTOM

  // 若旧分组当前已经比标准边距略窄，仍允许向右/下或向左/上继续拉大，不被锁死。
  const maxLeft = Math.max(groupRect.x, reqLeft)
  const maxTop = Math.max(groupRect.y, reqTop)
  const minRight = Math.min(groupRect.x + groupRect.width, reqRight)
  const minBottom = Math.min(groupRect.y + groupRect.height, reqBottom)

  return {
    minWidth: Math.max(GROUP_MIN_WIDTH, Math.ceil(minRight - maxLeft)),
    minHeight: Math.max(GROUP_MIN_HEIGHT, Math.ceil(minBottom - maxTop)),
    maxLeft,
    maxTop,
    minRight,
    minBottom,
    hasChildren: true,
  }
}

export function isGroupResizeAllowed(
  bounds: GroupResizeBounds | null,
  nextRect: CanvasNodeRect,
): boolean {
  if (!bounds || !bounds.hasChildren) return true
  const eps = 0.5
  return (
    nextRect.x <= bounds.maxLeft + eps
    && nextRect.y <= bounds.maxTop + eps
    && nextRect.x + nextRect.width >= bounds.minRight - eps
    && nextRect.y + nextRect.height >= bounds.minBottom - eps
  )
}

export function findDropTargetGroupId(
  nodes: readonly CanvasNode[],
  draggedNodeId: string,
  rectLookup: CanvasRectLookup,
): string | undefined {
  const dragged = nodes.find((node) => node.id === draggedNodeId)
  if (!dragged || isGroupNode(dragged.type) || dragged.parentId) return undefined

  const draggedRect = rectLookup(dragged)
  const centerX = draggedRect.x + draggedRect.width / 2
  const centerY = draggedRect.y + draggedRect.height / 2

  let matchedGroupId: string | undefined
  for (const node of nodes) {
    if (!isGroupNode(node.type) || node.id === draggedNodeId) continue
    const groupRect = rectLookup(node)
    if (
      centerX >= groupRect.x
      && centerX <= groupRect.x + groupRect.width
      && centerY >= groupRect.y
      && centerY <= groupRect.y + groupRect.height
    ) {
      matchedGroupId = node.id
    }
  }
  return matchedGroupId
}

export function collectCascadeDeleteIds(
  nodes: readonly CanvasNode[],
  targetIds: ReadonlySet<string>,
): Set<string> {
  const deleted = new Set(targetIds)
  for (const node of nodes) {
    if (node.parentId && deleted.has(node.parentId)) {
      deleted.add(node.id)
    }
  }
  return deleted
}

export function duplicateCanvasNodes(
  nodes: readonly CanvasNode[],
  edges: readonly Edge[],
  targetIds: ReadonlySet<string>,
  absPosLookup: CanvasAbsPosLookup,
  createId: () => string = () => createClientId(),
): { nodes: CanvasNode[]; edges: Edge[]; newSelectedIds: string[] } {
  const selectedGroups = new Set(
    nodes.filter((node) => isGroupNode(node.type) && targetIds.has(node.id)).map((node) => node.id),
  )
  const copiedSources = nodes.filter(
    (node) => targetIds.has(node.id) || Boolean(node.parentId && selectedGroups.has(node.parentId)),
  )
  if (!copiedSources.length) {
    return { nodes: [...nodes], edges: [...edges], newSelectedIds: [] }
  }

  const idMap = new Map(copiedSources.map((node) => [node.id, createId()]))
  const newSelectedIds: string[] = []
  const clonedNodes: CanvasNode[] = []

  for (const source of copiedSources) {
    const newId = idMap.get(source.id)!
    const copiedParent = source.parentId && idMap.has(source.parentId) ? idMap.get(source.parentId) : undefined
    const isRootSelection = !copiedParent
    const basePos = copiedParent ? source.position : absPosLookup(source)
    const position = isRootSelection
      ? { x: basePos.x + 36, y: basePos.y + 36 }
      : { x: basePos.x, y: basePos.y }

    const dataCopy = {
      ...source.data,
      ...(source.data.media ? { media: { ...source.data.media } } : {}),
      ...(source.data.history ? { history: source.data.history.map((item) => ({ ...item })) } : {}),
      ...(source.data.settings ? { settings: { ...source.data.settings } } : {}),
      ...(source.data.referenceOrder ? { referenceOrder: [...source.data.referenceOrder] } : {}),
      ...(isGroupNode(source.type) && source.data.title ? { title: `${source.data.title} 副本` } : {}),
      lastJobId: undefined,
      lastError: undefined,
    }

    const cloned: CanvasNode = {
      ...source,
      id: newId,
      parentId: copiedParent,
      position,
      data: dataCopy,
      selected: isRootSelection,
      dragging: false,
    }
    if (isRootSelection) {
      newSelectedIds.push(newId)
    }
    clonedNodes.push(cloned)
  }

  const copiedSourceIds = new Set(copiedSources.map((node) => node.id))
  const clonedEdges: Edge[] = edges
    .filter((edge) => copiedSourceIds.has(edge.source) && copiedSourceIds.has(edge.target))
    .map((edge) => ({
      ...edge,
      id: createId(),
      source: idMap.get(edge.source)!,
      target: idMap.get(edge.target)!,
      selected: false,
    }))

  const deselectedExisting = nodes.map((node) => (node.selected ? { ...node, selected: false } : node))
  return {
    nodes: sortCanvasNodesTopologically([...deselectedExisting, ...clonedNodes]),
    edges: [...edges, ...clonedEdges],
    newSelectedIds,
  }
}

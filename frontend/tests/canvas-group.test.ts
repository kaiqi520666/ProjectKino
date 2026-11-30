import assert from 'node:assert/strict'
import test from 'node:test'
import type { Edge } from '@xyflow/vue'
import {
  attachNodeToGroup,
  collectCascadeDeleteIds,
  computeGroupResizeBounds,
  createEmptyGroupNode,
  detachNodesFromGroup,
  duplicateCanvasNodes,
  expandGroupToFitChild,
  findDropTargetGroupId,
  fitGroupToChildren,
  GROUP_MIN_HEIGHT,
  GROUP_MIN_WIDTH,
  GROUP_PADDING_BOTTOM,
  GROUP_PADDING_TOP,
  GROUP_PADDING_X,
  groupSelectedNodes,
  isGroupResizeAllowed,
  nextGroupTitle,
  ungroupSelectedNodes,
} from '../src/features/canvas/canvas-group.ts'
import { createCanvasNode, type CanvasNode } from '../src/features/canvas/canvas-model.ts'

function seqIds(prefix = 'id') {
  let n = 0
  return () => `${prefix}-${++n}`
}

function makeAbsLookup(nodes: readonly CanvasNode[]) {
  const byId = new Map(nodes.map((node) => [node.id, node]))
  return (node: CanvasNode) => {
    const parent = node.parentId ? byId.get(node.parentId) : undefined
    return parent
      ? { x: parent.position.x + node.position.x, y: parent.position.y + node.position.y }
      : { x: node.position.x, y: node.position.y }
  }
}

function makeRectLookup(nodes: readonly CanvasNode[]) {
  const abs = makeAbsLookup(nodes)
  return (node: CanvasNode) => {
    const pos = abs(node)
    return {
      x: pos.x,
      y: pos.y,
      width: node.type === 'group' ? (node.width ?? 380) : 200,
      height: node.type === 'group' ? (node.height ?? 260) : 120,
    }
  }
}

test('nextGroupTitle and createEmptyGroupNode increment titles sequentially', () => {
  const g1 = createEmptyGroupNode(0, 0, [], 'indigo', seqIds())
  assert.equal(g1.type, 'group')
  assert.equal(g1.data.title, '分组 1')
  assert.equal(g1.data.color, 'indigo')

  const g2 = createEmptyGroupNode(100, 100, [g1], 'gold', seqIds())
  assert.equal(g2.data.title, '分组 2')
  assert.equal(nextGroupTitle([g2]), '分组 1')
})

test('groupSelectedNodes creates single-level group with top padding and relative child coords', () => {
  const n1 = createCanvasNode('n1', 'text', 100, 100, { text: 'A' })
  const n2 = createCanvasNode('n2', 'image', 400, 220)
  const nodes = [n1, n2]
  const res = groupSelectedNodes(nodes, new Set(['n1', 'n2']), makeRectLookup(nodes), seqIds())
  assert.ok(res)
  assert.equal(res.nodes[0]?.type, 'group')
  assert.equal(res.nodes[0]?.id, res.groupId)
  assert.equal(res.nodes[0]?.position.x, 100 - GROUP_PADDING_X)
  assert.equal(res.nodes[0]?.position.y, 100 - GROUP_PADDING_TOP)
  assert.equal(res.nodes[0]?.width, 500 + GROUP_PADDING_X * 2)
  assert.equal(res.nodes[0]?.height, 240 + GROUP_PADDING_TOP + GROUP_PADDING_BOTTOM)

  const c1 = res.nodes.find((item) => item.id === 'n1')!
  const c2 = res.nodes.find((item) => item.id === 'n2')!
  assert.equal(c1.parentId, res.groupId)
  assert.deepEqual(c1.position, { x: GROUP_PADDING_X, y: GROUP_PADDING_TOP })
  assert.equal(c2.parentId, res.groupId)
  assert.deepEqual(c2.position, { x: 300 + GROUP_PADDING_X, y: 120 + GROUP_PADDING_TOP })
})

test('expandGroupToFitChild dynamically grows group in all 4 directions without moving sibling abs positions', () => {
  const n1 = createCanvasNode('n1', 'text', 100, 100)
  const n2 = createCanvasNode('n2', 'text', 400, 100)
  const grouped = groupSelectedNodes([n1, n2], new Set(['n1', 'n2']), makeRectLookup([n1, n2]), seqIds())!
  const initialGroup = grouped.nodes.find((item) => item.id === grouped.groupId)!
  const initialSiblingAbs = makeAbsLookup(grouped.nodes)(grouped.nodes.find((item) => item.id === 'n2')!)

  // 1) 拖出右侧与底部：仅扩大组框宽高，原点不动
  const movedRightBottom = grouped.nodes.map((item) =>
    item.id === 'n1' ? { ...item, position: { x: 520, y: 260 } } : item,
  )
  const expandedRB = expandGroupToFitChild(movedRightBottom, 'n1', { width: 200, height: 120 })
  const groupRB = expandedRB.find((item) => item.id === grouped.groupId)!
  assert.equal(groupRB.position.x, initialGroup.position.x)
  assert.equal(groupRB.position.y, initialGroup.position.y)
  assert.equal(groupRB.width, 520 + 200 + GROUP_PADDING_X)
  assert.equal(groupRB.height, 260 + 120 + GROUP_PADDING_BOTTOM)

  // 2) 拖出左侧与顶部：组框向左/上扩张，同时补偿 n2 相对坐标，保证 n2 在屏幕绝对坐标纹丝不动
  const movedLeftTop = expandedRB.map((item) =>
    item.id === 'n1' ? { ...item, position: { x: -30, y: -20 } } : item,
  )
  const expandedLT = expandGroupToFitChild(movedLeftTop, 'n1', { width: 200, height: 120 })
  const absAfter = makeAbsLookup(expandedLT)
  const siblingAbsAfter = absAfter(expandedLT.find((item) => item.id === 'n2')!)
  assert.deepEqual(siblingAbsAfter, initialSiblingAbs)

  const n1After = expandedLT.find((item) => item.id === 'n1')!
  assert.equal(n1After.position.x, GROUP_PADDING_X)
  assert.equal(n1After.position.y, GROUP_PADDING_TOP)

  // 3) 往回拖进内部时绝不自动缩小，且保持原数组引用避免多余重绘
  const groupBefore = expandedLT.find((item) => item.id === grouped.groupId)!
  const movedBackInside = expandedLT.map((item) =>
    item.id === 'n1' ? { ...item, position: { x: 120, y: 120 } } : item,
  )
  const afterInside = expandGroupToFitChild(movedBackInside, 'n1', { width: 200, height: 120 })
  assert.equal(afterInside, movedBackInside)
  const groupAfter = afterInside.find((item) => item.id === grouped.groupId)!
  assert.equal(groupAfter.width, groupBefore.width)
  assert.equal(groupAfter.height, groupBefore.height)

  // 4) 手动点「贴合内容」才收紧外框
  const fitted = fitGroupToChildren(afterInside, grouped.groupId, makeRectLookup(afterInside))
  const groupFitted = fitted.find((item) => item.id === grouped.groupId)!
  assert.ok((groupFitted.width ?? 0) < (groupBefore.width ?? 0))
})

test('detachNodesFromGroup keeps empty group, attachNodeToGroup absorbs dropped node, ungroup frees children', () => {
  const g1 = createEmptyGroupNode(50, 50, [], 'emerald', seqIds())
  const freeNode = createCanvasNode('n1', 'text', 120, 140)
  const dropTarget = findDropTargetGroupId([g1, freeNode], 'n1', makeRectLookup([g1, freeNode]))
  assert.equal(dropTarget, g1.id)

  const attached = attachNodeToGroup([g1, freeNode], 'n1', g1.id, makeRectLookup([g1, freeNode]))
  const attachedChild = attached.find((item) => item.id === 'n1')!
  assert.equal(attachedChild.parentId, g1.id)
  assert.deepEqual(attachedChild.position, { x: 70, y: 90 })

  // 移出后保留空组框
  const detached = detachNodesFromGroup(attached, new Set(['n1']), makeAbsLookup(attached))
  assert.equal(detached.filter((item) => item.type === 'group').length, 1)
  const freed = detached.find((item) => item.id === 'n1')!
  assert.equal(freed.parentId, undefined)
  assert.deepEqual(freed.position, { x: 120, y: 140 })

  // 解组移除组框并释放子节点
  const reAttached = attachNodeToGroup(detached, 'n1', g1.id, makeRectLookup(detached))
  const ungrouped = ungroupSelectedNodes(reAttached, new Set([g1.id]), makeAbsLookup(reAttached))
  assert.equal(ungrouped.nodes.filter((item) => item.type === 'group').length, 0)
  assert.deepEqual(ungrouped.releasedIds, ['n1'])
  assert.deepEqual(ungrouped.nodes[0]?.position, { x: 120, y: 140 })
})

test('duplicateCanvasNodes clones group, children, and internal edges with remapped IDs, and collectCascadeDeleteIds cascades', () => {
  const n1 = createCanvasNode('n1', 'text', 100, 100)
  const n2 = createCanvasNode('n2', 'image-generation', 360, 100)
  const grouped = groupSelectedNodes([n1, n2], new Set(['n1', 'n2']), makeRectLookup([n1, n2]), seqIds())!
  const edges: Edge[] = [{ id: 'e1', source: 'n1', target: 'n2' }]

  const duplicated = duplicateCanvasNodes(
    grouped.nodes,
    edges,
    new Set([grouped.groupId]),
    makeAbsLookup(grouped.nodes),
    seqIds('dup'),
  )
  const allGroups = duplicated.nodes.filter((node) => node.type === 'group')
  assert.equal(allGroups.length, 2)
  assert.equal(duplicated.nodes.length, 6)
  assert.equal(duplicated.edges.length, 2)

  const clonedGroup = allGroups.find((group) => group.id !== grouped.groupId)!
  assert.equal(clonedGroup.data.title, '分组 1 副本')
  const clonedChildren = duplicated.nodes.filter((node) => node.parentId === clonedGroup.id)
  assert.equal(clonedChildren.length, 2)
  const clonedEdge = duplicated.edges[1]!
  assert.ok(clonedChildren.some((node) => node.id === clonedEdge.source))
  assert.ok(clonedChildren.some((node) => node.id === clonedEdge.target))

  // 删除原分组时级联包含所有组内节点
  const cascade = collectCascadeDeleteIds(grouped.nodes, new Set([grouped.groupId]))
  assert.deepEqual([...cascade].sort(), [grouped.groupId, 'n1', 'n2'].sort())
})

test('computeGroupResizeBounds and isGroupResizeAllowed block shrinking past children while keeping empty groups free', () => {
  const empty = createEmptyGroupNode(40, 60, [], 'gold', seqIds('empty'))
  const emptyBounds = computeGroupResizeBounds([empty], empty.id, makeRectLookup([empty]))
  assert.ok(emptyBounds)
  assert.equal(emptyBounds.hasChildren, false)
  assert.equal(emptyBounds.minWidth, GROUP_MIN_WIDTH)
  assert.equal(emptyBounds.minHeight, GROUP_MIN_HEIGHT)
  assert.equal(isGroupResizeAllowed(emptyBounds, { x: 40, y: 60, width: GROUP_MIN_WIDTH, height: GROUP_MIN_HEIGHT }), true)

  const n1 = createCanvasNode('n1', 'text', 100, 100)
  const n2 = createCanvasNode('n2', 'text', 360, 140)
  const grouped = groupSelectedNodes([n1, n2], new Set(['n1', 'n2']), makeRectLookup([n1, n2]), seqIds('grp'))!
  const group = grouped.nodes.find((item) => item.id === grouped.groupId)!
  const bounds = computeGroupResizeBounds(grouped.nodes, group.id, makeRectLookup(grouped.nodes))!
  assert.ok(bounds.hasChildren)

  const gx = group.position.x
  const gy = group.position.y
  const gw = group.width!
  const gh = group.height!

  // 往外拉大 4 个方向均允许
  assert.equal(isGroupResizeAllowed(bounds, { x: gx - 40, y: gy - 30, width: gw + 40, height: gh + 30 }), true)
  assert.equal(isGroupResizeAllowed(bounds, { x: gx, y: gy, width: gw + 60, height: gh + 50 }), true)

  // 往内缩小超过任意一条子节点的边均被拦截
  assert.equal(isGroupResizeAllowed(bounds, { x: gx + 10, y: gy, width: gw - 10, height: gh }), false)
  assert.equal(isGroupResizeAllowed(bounds, { x: gx, y: gy + 10, width: gw, height: gh - 10 }), false)
  assert.equal(isGroupResizeAllowed(bounds, { x: gx, y: gy, width: gw - 10, height: gh }), false)
  assert.equal(isGroupResizeAllowed(bounds, { x: gx, y: gy, width: gw, height: gh - 10 }), false)

  // 若历史分组原本比标准边距窄，依然允许往外扩而不被锁死
  const tightGroup = { ...group, position: { x: 100, y: 100 }, width: 420, height: 150 }
  const tightNodes = grouped.nodes.map((node) => (node.id === group.id ? tightGroup : node))
  const tightBounds = computeGroupResizeBounds(tightNodes, group.id, makeRectLookup(tightNodes))!
  assert.equal(isGroupResizeAllowed(tightBounds, { x: 95, y: 95, width: 440, height: 170 }), true)
})

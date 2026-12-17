import assert from 'node:assert/strict'
import test from 'node:test'
import {
  canConnectCanvasKinds,
  computeCanvasMediaBox,
  createCanvasNode,
  hydrateCanvasGraph,
  isCanvasNodesTopologicallyOrdered,
  isPersistedMediaUrl,
  MAX_CANVAS_NODE_HISTORY,
  parseCanvasRatio,
  serializeCanvasGraph,
} from '../src/features/canvas/canvas-model.ts'

test('isPersistedMediaUrl allows https/http/relative URLs and blocks blob/data URLs', () => {
  assert.equal(isPersistedMediaUrl('https://image.nodepass.net/framedrama/1/a.png'), true)
  assert.equal(isPersistedMediaUrl('http://127.0.0.1:8000/a.png'), true)
  assert.equal(isPersistedMediaUrl('/images/workspace/banner-story.jpg'), true)
  assert.equal(isPersistedMediaUrl('blob:http://127.0.0.1:5173/abc'), false)
  assert.equal(isPersistedMediaUrl('data:image/png;base64,AAAA'), false)
  assert.equal(isPersistedMediaUrl(''), false)
})

test('serializeCanvasGraph strips Vue Flow runtime props, blob URLs, dangling edges, and caps history', () => {
  const history = Array.from({ length: 25 }, (_, i) => ({
    url: `https://example.com/${i}.png`,
    name: `${i}.png`,
  }))
  const n1 = {
    ...createCanvasNode('n1', 'image-generation', 12.345, 98.765, {
      title: '主视觉',
      prompt: '雨夜 {{ref:n2}}',
      media: { url: 'blob:http://localhost/tmp', name: 'tmp.png' },
      history,
      settings: { modelId: 'gpt-image-2', tier: '2k', ratio: '16:9' },
    }),
    selected: true,
    dragging: true,
  }
  const n2 = createCanvasNode('n2', 'text', 0, 0, { text: '凌晨档案室' })

  const serialized = serializeCanvasGraph(
    [n1, n2],
    [
      { id: 'e1', source: 'n2', target: 'n1' },
      { id: 'e-dup', source: 'n2', target: 'n1' },
      { id: 'e-dangling', source: 'missing', target: 'n1' },
    ],
  )

  assert.equal(serialized.nodes.length, 2)
  assert.equal('selected' in serialized.nodes[0]!, false)
  assert.equal('dragging' in serialized.nodes[0]!, false)
  assert.deepEqual(serialized.nodes[0]!.position, { x: 12.35, y: 98.77 })
  assert.equal(serialized.nodes[0]!.data.media, undefined)
  assert.equal(serialized.nodes[0]!.data.history?.length, MAX_CANVAS_NODE_HISTORY)
  assert.equal(serialized.nodes[0]!.data.history?.[0]?.name, '5.png')
  assert.equal(serialized.edges.length, 1)
  assert.equal(serialized.edges[0]?.id, 'e1')

  const hydrated = hydrateCanvasGraph(serialized)
  assert.equal(hydrated.nodes.length, 2)
  assert.equal(hydrated.nodes[1]?.data.text, '凌晨档案室')
  assert.equal(hydrated.edges.length, 1)
})

test('canConnectCanvasKinds enforces valid media/generation connection rules', () => {
  assert.equal(canConnectCanvasKinds('text', 'image-generation'), true)
  assert.equal(canConnectCanvasKinds('image', 'image-generation'), true)
  assert.equal(canConnectCanvasKinds('video', 'image-generation'), false)
  assert.equal(canConnectCanvasKinds('video', 'video-generation'), true)
  assert.equal(canConnectCanvasKinds('video', 'text'), true)
  assert.equal(canConnectCanvasKinds('video-generation', 'text'), true)
  assert.equal(canConnectCanvasKinds('audio', 'text'), true)
  assert.equal(canConnectCanvasKinds('image', 'video-generation'), true)
  assert.equal(canConnectCanvasKinds('group', 'image-generation'), false)
  assert.equal(canConnectCanvasKinds('text', 'group'), false)
})

test('serializeCanvasGraph and hydrateCanvasGraph preserve group parentId, dimensions, color, and topological order', () => {
  const child = {
    ...createCanvasNode('child-1', 'text', 24, 44, {
      text: '组内文本',
      sourceMeta: {
        projectId: 'proj-1',
        episodeNumber: 2,
        kind: 'asset',
        assetId: 'asset-1',
        importedAt: '2026-11-30T12:00:00Z',
      },
    }),
    parentId: 'group-1',
  }
  const orphan = {
    ...createCanvasNode('orphan-1', 'text', 10, 20, { text: '孤儿' }),
    parentId: 'missing-group',
  }
  const group = createCanvasNode('group-1', 'group', 120, 80, { title: '分镜一', color: 'violet' })

  // 故意把子节点排在 group 前面传入，验证序列化/反序列化强制拓扑排序 + 过滤指向 group 的非法连线
  const serialized = serializeCanvasGraph(
    [child, orphan, group],
    [
      { id: 'e-bad', source: 'child-1', target: 'group-1' },
    ],
  )
  assert.equal(serialized.nodes[0]?.id, 'group-1')
  assert.equal(serialized.nodes[0]?.width, 380)
  assert.equal(serialized.nodes[0]?.height, 260)
  assert.equal(serialized.nodes[0]?.data.color, 'violet')
  assert.equal(serialized.nodes[1]?.parentId, 'group-1')
  assert.deepEqual(serialized.nodes[1]?.data.sourceMeta, {
    projectId: 'proj-1',
    episodeNumber: 2,
    kind: 'asset',
    assetId: 'asset-1',
    importedAt: '2026-11-30T12:00:00Z',
  })
  assert.equal(serialized.nodes[2]?.parentId, undefined)
  assert.equal(serialized.edges.length, 0)

  const hydrated = hydrateCanvasGraph(serialized)
  assert.equal(hydrated.nodes[0]?.id, 'group-1')
  assert.equal(hydrated.nodes[0]?.zIndex, -1)
  assert.equal(hydrated.nodes[0]?.connectable, false)
  assert.equal(hydrated.nodes[1]?.parentId, 'group-1')
  assert.equal(hydrated.nodes[1]?.data.sourceMeta?.assetId, 'asset-1')
})

test('isCanvasNodesTopologicallyOrdered validates single-level group ordering and parent refs without cloning', () => {
  const g1 = createCanvasNode('g1', 'group', 0, 0)
  const w1 = createCanvasNode('w1', 'text', 10, 10)
  const child = { ...createCanvasNode('w2', 'image', 20, 20), parentId: 'g1' }
  const badChild = { ...createCanvasNode('w3', 'text', 30, 30), parentId: 'missing' }
  const nestedGroup = { ...createCanvasNode('g2', 'group', 50, 50), parentId: 'g1' }

  assert.equal(isCanvasNodesTopologicallyOrdered([]), true)
  assert.equal(isCanvasNodesTopologicallyOrdered([w1]), true)
  assert.equal(isCanvasNodesTopologicallyOrdered([g1, child, w1]), true)
  assert.equal(isCanvasNodesTopologicallyOrdered([w1, g1]), false)
  assert.equal(isCanvasNodesTopologicallyOrdered([nestedGroup, w1]), false)
  assert.equal(isCanvasNodesTopologicallyOrdered([g1, badChild]), false)
})

test('parseCanvasRatio and computeCanvasMediaBox preserve aspect ratio across landscape, square, and portrait', () => {
  assert.equal(parseCanvasRatio('16:9'), 16 / 9)
  assert.equal(parseCanvasRatio('9:16'), 9 / 16)
  assert.equal(parseCanvasRatio('auto'), null)

  const landscape = computeCanvasMediaBox(16 / 9)
  assert.ok(landscape.width > landscape.height)
  assert.ok(Math.abs(landscape.width / landscape.height - 16 / 9) < 0.03)

  const portrait = computeCanvasMediaBox(9 / 16)
  assert.ok(portrait.height > portrait.width)
  assert.ok(Math.abs(portrait.width / portrait.height - 9 / 16) < 0.03)

  const square = computeCanvasMediaBox(1)
  assert.equal(square.width, square.height)

  const ultrawide = computeCanvasMediaBox(21 / 9)
  assert.ok(ultrawide.width > landscape.width)
  assert.ok(Math.abs(ultrawide.width / ultrawide.height - 21 / 9) < 0.04)
})

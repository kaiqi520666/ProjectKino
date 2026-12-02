import test from 'node:test'
import assert from 'node:assert/strict'
import type { Edge } from '@xyflow/vue'

import { mergeCanvasMediaHistory, mergeCanvasOnConflict } from '../src/features/canvas/canvas-merge.ts'
import { createCanvasNode, MAX_CANVAS_NODE_HISTORY, type CanvasMedia, type PersistedCanvasGraph } from '../src/features/canvas/canvas-model.ts'

test('mergeCanvasMediaHistory deduplicates by jobId/url and caps to maxItems', () => {
  const local: CanvasMedia[] = Array.from({ length: MAX_CANVAS_NODE_HISTORY }, (_, i) => ({
    url: `https://cdn.example.com/local-${i}.png`,
    name: `local-${i}.png`,
    jobId: `job-${i}`,
  }))
  const server: CanvasMedia[] = [
    ...local.slice(1),
    {
      url: 'https://cdn.example.com/server-new.png',
      name: 'server-new.png',
      jobId: 'job-new',
    },
  ]

  const merged = mergeCanvasMediaHistory(local, server)
  assert.equal(merged.length, MAX_CANVAS_NODE_HISTORY)
  assert.equal(merged[merged.length - 1]?.jobId, 'job-new')
  assert.equal(new Set(merged.map((item) => item.jobId)).size, MAX_CANVAS_NODE_HISTORY)
})

test('mergeCanvasOnConflict preserves server-added nodes/edges, honors local deletions, and merges worker updates', () => {
  const keptLocal = createCanvasNode('n1', 'image-generation', 10, 20, {
    title: '本地修改标题',
    history: [{ url: 'https://cdn.example.com/old.png', name: 'old.png', jobId: 'job-old' }],
    media: { url: 'https://cdn.example.com/old.png', name: 'old.png', jobId: 'job-old' },
  })
  const addedLocal = createCanvasNode('n-local', 'text', 300, 20, { title: '本地新增' })
  const localEdges: Edge[] = []

  const serverGraph: PersistedCanvasGraph = {
    nodes: [
      {
        id: 'n1',
        type: 'image-generation',
        position: { x: 10, y: 20 },
        data: {
          title: '旧标题',
          media: { url: 'https://cdn.example.com/new.png', name: 'new.png', jobId: 'job-worker' },
          history: [
            { url: 'https://cdn.example.com/old.png', name: 'old.png', jobId: 'job-old' },
            { url: 'https://cdn.example.com/new.png', name: 'new.png', jobId: 'job-worker' },
          ],
          lastJobId: 'job-worker',
        },
      },
      {
        id: 'n-deleted-locally',
        type: 'text',
        position: { x: 100, y: 100 },
        data: { title: '已被本地删除' },
      },
      {
        id: 'n-server-import',
        type: 'image',
        position: { x: 500, y: 100 },
        data: { title: '并发导入节点' },
      },
    ],
    edges: [
      { id: 'e-deleted', source: 'n-deleted-locally', target: 'n1' },
      { id: 'e-server', source: 'n-server-import', target: 'n1' },
    ],
  }

  const merged = mergeCanvasOnConflict({
    localNodes: [keptLocal, addedLocal],
    localEdges,
    serverGraph,
    baseIds: {
      nodes: new Set(['n1', 'n-deleted-locally']),
      edges: new Set(['e-deleted']),
    },
  })

  const nodeIds = merged.nodes.map((n) => n.id).sort()
  assert.deepEqual(nodeIds, ['n-local', 'n-server-import', 'n1'])
  assert.equal(merged.edges.length, 1)
  assert.equal(merged.edges[0]?.id, 'e-server')

  const n1Patch = merged.changedNodeFields.get('n1')
  assert.ok(n1Patch)
  assert.equal(n1Patch.media?.jobId, 'job-worker')
  assert.equal(n1Patch.history?.length, 2)
  assert.equal(n1Patch.lastJobId, 'job-worker')
  // Local title edit is untouched
  assert.equal(keptLocal.data.title, '本地修改标题')
})

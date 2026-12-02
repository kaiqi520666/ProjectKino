import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import {
  createActionIdempotencyTracker,
  createClientId,
  createIdempotencyKey,
  idempotencyConfig,
} from '../src/lib/http.ts'

test('createClientId and createIdempotencyKey generate unique keys and idempotencyConfig sets header', () => {
  const c1 = createClientId()
  const c2 = createClientId()
  assert.ok(c1.length >= 8)
  assert.notEqual(c1, c2)

  const k1 = createIdempotencyKey()
  const k2 = createIdempotencyKey()
  assert.ok(k1.length >= 8)
  assert.notEqual(k1, k2)

  const custom = idempotencyConfig('fixed-idem-key')
  assert.equal((custom.headers as Record<string, string>)['Idempotency-Key'], 'fixed-idem-key')

  const auto = idempotencyConfig()
  const autoKey = (auto.headers as Record<string, string>)['Idempotency-Key']
  assert.equal(typeof autoKey, 'string')
  assert.ok(autoKey.length >= 8)
})

test('createActionIdempotencyTracker reuses key across retries until released or cleared', () => {
  const tracker = createActionIdempotencyTracker()
  const first = tracker.acquire('asset:1')
  const retry = tracker.acquire('asset:1')
  assert.equal(first, retry)

  tracker.release('asset:1')
  const next = tracker.acquire('asset:1')
  assert.notEqual(next, first)

  const other = tracker.acquire('asset:2')
  tracker.clear()
  assert.notEqual(tracker.acquire('asset:2'), other)
})

test('studio and canvas generation APIs wire idempotencyConfig on idempotent endpoints', () => {
  const studioApi = readFileSync(resolve('src/features/studio/api.ts'), 'utf8')
  const canvasApi = readFileSync(resolve('src/features/canvas/api.ts'), 'utf8')

  for (const endpoint of [
    "'/projects/generate'",
    '/generate-image`',
    '/batch-generate-image`',
    '/storyboard/generate`',
    '/generate-video`',
    '/clips/batch-generate-video`',
    '/compose`',
    '/generate-storyboard-grid`',
  ]) {
    const idx = studioApi.indexOf(endpoint)
    assert.ok(idx > 0, `expected ${endpoint} in studio/api.ts`)
    const snippet = studioApi.slice(idx, idx + 220)
    assert.match(snippet, /idempotencyConfig\(/)
  }

  const canvasIdx = canvasApi.indexOf('/generate`')
  assert.ok(canvasIdx > 0)
  assert.match(canvasApi.slice(canvasIdx, canvasIdx + 160), /idempotencyConfig\(/)
})

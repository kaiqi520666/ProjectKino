import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { createIdempotencyKey, idempotencyConfig } from '../src/lib/http.ts'

test('createIdempotencyKey generates unique keys and idempotencyConfig sets header', () => {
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

test('studio and canvas generation APIs wire idempotencyConfig on idempotent endpoints', () => {
  const studioApi = readFileSync(resolve('src/features/studio/api.ts'), 'utf8')
  const canvasApi = readFileSync(resolve('src/features/canvas/api.ts'), 'utf8')

  for (const endpoint of [
    "'/projects/generate'",
    '/generate-image`',
    '/generate-video`',
    '/generate-storyboard-grid`',
  ]) {
    const idx = studioApi.indexOf(endpoint)
    assert.ok(idx > 0, `expected ${endpoint} in studio/api.ts`)
    const snippet = studioApi.slice(idx, idx + 160)
    assert.match(snippet, /idempotencyConfig\(/)
  }

  const canvasIdx = canvasApi.indexOf('/generate`')
  assert.ok(canvasIdx > 0)
  assert.match(canvasApi.slice(canvasIdx, canvasIdx + 160), /idempotencyConfig\(/)
})

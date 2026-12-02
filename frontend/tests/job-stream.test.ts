import test from 'node:test'
import assert from 'node:assert/strict'

import {
  consumeSseBuffer,
  finalizeJob,
  JobFailureError,
  TERMINAL_JOB_STATUSES,
  watchJobStream,
  type JobOut,
} from '../src/lib/job-stream.ts'

function makeJob(overrides: Partial<JobOut> = {}): JobOut {
  return {
    id: 'job-1',
    jobType: 'asset_image',
    status: 'queued',
    stepIndex: 0,
    stepTotal: 4,
    stepLabel: '排队中',
    progress: 0,
    createdAt: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

test('TERMINAL_JOB_STATUSES only contains real backend terminal statuses', () => {
  assert.deepEqual([...TERMINAL_JOB_STATUSES].sort(), ['failed', 'review', 'succeeded'])
})

test('finalizeJob distinguishes review fallback message from generic failure', () => {
  assert.throws(
    () => finalizeJob(makeJob({ status: 'review', errorMessage: null })),
    (error: unknown) => {
      assert.ok(error instanceof JobFailureError)
      assert.equal(error.status, 'review')
      assert.match(error.message, /核对/)
      return true
    },
  )
})

test('consumeSseBuffer ignores malformed or schema-invalid JSON payloads', () => {
  const payload = [
    ': heartbeat\n\n',
    'data: {"notAJob":true}\n\n',
    'data: {"id":"job-1","status":"invalid_status"}\n\n',
    `data: ${JSON.stringify(makeJob({ id: 'job-2', status: 'running', progress: 50 }))}\n\n`,
  ].join('')
  const { events, rest } = consumeSseBuffer(payload)
  assert.equal(rest, '')
  assert.equal(events.length, 1)
  assert.equal(events[0]?.id, 'job-2')
  assert.equal(events[0]?.progress, 50)
})

test('watchJobStream falls back to polling when SSE connect hangs past first-byte timeout', async () => {
  let fetchJobCalls = 0
  let aborted = false
  const result = await watchJobStream({
    sseFirstByteTimeoutMs: 30,
    sseIdleTimeoutMs: 100,
    pollIntervalMs: 10,
    fetchEvents: (signal) =>
      new Promise<Response>((_resolve, reject) => {
        signal?.addEventListener('abort', () => {
          aborted = true
          reject(new DOMException('aborted', 'AbortError'))
        })
      }),
    fetchJob: async () => {
      fetchJobCalls += 1
      return makeJob({ status: 'succeeded', progress: 100 })
    },
  })
  assert.equal(aborted, true)
  assert.equal(fetchJobCalls, 1)
  assert.equal(result.status, 'succeeded')
})

test('watchJobStream falls back to polling when SSE stream only emits heartbeats past idle timeout', async () => {
  let fetchJobCalls = 0
  let timer: ReturnType<typeof setInterval> | null = null
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      const encoder = new TextEncoder()
      timer = setInterval(() => {
        try {
          controller.enqueue(encoder.encode(': keepalive\n\n'))
        } catch {
          if (timer) clearInterval(timer)
        }
      }, 15)
    },
    cancel() {
      if (timer) clearInterval(timer)
    },
  })

  const result = await watchJobStream({
    sseFirstByteTimeoutMs: 100,
    sseIdleTimeoutMs: 50,
    pollIntervalMs: 10,
    fetchEvents: async () => new Response(stream, { status: 200 }),
    fetchJob: async () => {
      fetchJobCalls += 1
      return makeJob({ status: 'succeeded', progress: 100 })
    },
  })
  if (timer) clearInterval(timer)
  assert.equal(fetchJobCalls, 1)
  assert.equal(result.status, 'succeeded')
})

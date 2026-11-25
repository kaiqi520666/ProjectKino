import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  buildOssUploadFormData,
  uploadFileWithOssPolicy,
  type OssUploadPolicyOut,
} from '../src/lib/oss-upload.ts'

test('buildOssUploadFormData appends all policy fields before file', () => {
  const policy: OssUploadPolicyOut = {
    host: 'https://bucket.oss-cn-hangzhou.aliyuncs.com',
    key: 'framedrama/system/test.webp',
    url: 'https://cdn.example.com/framedrama/system/test.webp',
    fields: {
      key: 'framedrama/system/test.webp',
      policy: 'base64-policy',
      OSSAccessKeyId: 'ak-id',
      signature: 'sig',
    },
    expiresAt: '2026-11-25T12:00:00Z',
  }
  const file = new File(['hello'], 'demo.webp', { type: 'image/webp' })
  const form = buildOssUploadFormData(policy, file)
  const keys = Array.from(form.keys())

  assert.deepEqual(keys, ['key', 'policy', 'OSSAccessKeyId', 'signature', 'file'])
  assert.equal(form.get('key'), 'framedrama/system/test.webp')
})

test('uploadFileWithOssPolicy requests policy with file metadata and posts form to host', async () => {
  const file = new File([new Uint8Array([1, 2, 3, 4])], 'sample.png', { type: 'image/png' })
  let postedHost = ''
  let postedTimeout = 0
  let requestedMeta: { fileName: string; mimeType: string; size: number } | null = null

  const result = await uploadFileWithOssPolicy({
    file,
    compress: false,
    timeoutMs: 45_000,
    requestPolicy: async (meta) => {
      requestedMeta = meta
      return {
        host: 'https://oss.example.com',
        key: 'framedrama/u1/sample.png',
        url: 'https://cdn.example.com/framedrama/u1/sample.png',
        fields: { key: 'framedrama/u1/sample.png' },
        expiresAt: '2026-11-25T12:00:00Z',
      }
    },
    postForm: async (host, form, timeoutMs) => {
      postedHost = host
      postedTimeout = timeoutMs
      assert.ok(form.get('file') instanceof File)
    },
  })

  assert.deepEqual(requestedMeta, { fileName: 'sample.png', mimeType: 'image/png', size: 4 })
  assert.equal(postedHost, 'https://oss.example.com')
  assert.equal(postedTimeout, 45_000)
  assert.deepEqual(result, {
    key: 'framedrama/u1/sample.png',
    url: 'https://cdn.example.com/framedrama/u1/sample.png',
    size: 4,
    mimeType: 'image/png',
  })
})

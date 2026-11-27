import assert from 'node:assert/strict'
import test from 'node:test'

import {
  needsOssSignedDownload,
  resolveMediaDownload,
} from '../src/lib/media-download-core.ts'

test('needsOssSignedDownload matches Aliyun OSS URLs and ignores local or foreign URLs', () => {
  assert.equal(
    needsOssSignedDownload('https://image.nodepass.net/framedrama/10/episodes/e1/v.mp4'),
    true,
  )
  assert.equal(
    needsOssSignedDownload('https://image.nodepass.net/framedrama/10/images/a.webp?x-oss-process=image/resize,w_640'),
    true,
  )
  assert.equal(
    needsOssSignedDownload('https://bucket.oss-cn-hongkong.aliyuncs.com/framedrama/10/a.png'),
    true,
  )
  assert.equal(
    needsOssSignedDownload(
      'https://image.nodepass.net/framedrama/10/v.mp4?Signature=abc&response-content-disposition=attachment',
    ),
    false,
  )
  assert.equal(needsOssSignedDownload('blob:https://framedrama.nodepass.net/123'), false)
  assert.equal(needsOssSignedDownload('data:image/png;base64,AAAA'), false)
  assert.equal(needsOssSignedDownload('/static/sample.png'), false)
  assert.equal(needsOssSignedDownload('http://localhost:8000/framedrama/10/a.mp4'), false)
  assert.equal(needsOssSignedDownload('https://example.com/video.mp4'), false)
})

test('resolveMediaDownload signs OSS URLs for in-place native attachment downloads', async () => {
  let calledWith: { url: string; fileName?: string } | null = null
  const result = await resolveMediaDownload(
    'https://image.nodepass.net/framedrama/10/episodes/e1/v.mp4',
    '雪山攀登-第1集.mp4',
    async (body) => {
      calledWith = body
      return {
        url: 'https://image.nodepass.net/framedrama/10/episodes/e1/v.mp4?Signature=sig&response-content-disposition=attachment',
        fileName: '雪山攀登-第1集.mp4',
        signed: true,
      }
    },
  )

  assert.deepEqual(calledWith, {
    url: 'https://image.nodepass.net/framedrama/10/episodes/e1/v.mp4',
    fileName: '雪山攀登-第1集.mp4',
  })
  assert.equal(result.nativeAttachment, true)
  assert.equal(result.openInNewTab, false)
  assert.equal(result.fileName, '雪山攀登-第1集.mp4')
  assert.match(result.href, /Signature=sig/)
})

test('resolveMediaDownload falls back gracefully on signing failure and handles local or external URLs', async () => {
  const fallback = await resolveMediaDownload(
    'https://image.nodepass.net/framedrama/10/images/a.png',
    '角色图.png',
    async () => {
      throw new Error('network error')
    },
  )
  assert.equal(fallback.href, 'https://image.nodepass.net/framedrama/10/images/a.png')
  assert.equal(fallback.openInNewTab, true)
  assert.equal(fallback.nativeAttachment, false)

  let called = false
  const local = await resolveMediaDownload(
    'data:image/png;base64,AAAA',
    'local.png',
    async () => {
      called = true
      throw new Error('should not call')
    },
  )
  assert.equal(called, false)
  assert.equal(local.href, 'data:image/png;base64,AAAA')
  assert.equal(local.openInNewTab, false)
  assert.equal(local.nativeAttachment, false)

  const external = await resolveMediaDownload(
    'https://cdn.example.com/clip.mp4',
    'clip.mp4',
    async () => {
      called = true
      throw new Error('should not call')
    },
  )
  assert.equal(called, false)
  assert.equal(external.href, 'https://cdn.example.com/clip.mp4')
  assert.equal(external.openInNewTab, true)
  assert.equal(external.nativeAttachment, false)
})

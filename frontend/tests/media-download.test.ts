import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildCanvasDownloadBaseName,
  buildDownloadFilename,
  formatDownloadTimestamp,
  needsOssSignedDownload,
  resolveMediaDownload,
  sanitizeDownloadSegment,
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

test('sanitizeDownloadSegment and buildDownloadFilename produce clean timestamped stems without hardcoded extensions', () => {
  const fixedDate = new Date(2026, 11, 10, 19, 25, 30)
  assert.equal(formatDownloadTimestamp(fixedDate), '1210-192530')
  assert.equal(sanitizeDownloadSegment('白底精修3 · 9:16至尊.png'), '白底精修3_9-16至尊')

  assert.equal(
    buildDownloadFilename(['灯灭之前', '第01集', '片段03'], { timestamp: fixedDate }),
    '灯灭之前_第01集_片段03_1210-192530',
  )
  assert.equal(
    buildDownloadFilename(['林晚.jpg', '林晚'], { timestamp: fixedDate }),
    '林晚_1210-192530',
  )
  assert.equal(
    buildDownloadFilename(['白底精修3', 'v2'], { timestamp: fixedDate, extension: 'md' }),
    '白底精修3_v2_1210-192530.md',
  )
  assert.equal(
    buildDownloadFilename(['', '   '], { fallback: 'image', timestamp: fixedDate }),
    'image_1210-192530',
  )
})

test('buildCanvasDownloadBaseName prioritizes custom node title, uploaded filename, then canvas + prompt snippet', () => {
  assert.equal(
    buildCanvasDownloadBaseName({
      canvasName: '定制白酒系列',
      nodeTitle: '白底精修3 · 9:16至尊',
      prompt: '黑金礼盒产品精修',
      mediaName: 'Nano Banana 3.jpg',
      isGenerated: true,
    }),
    '白底精修3_9-16至尊',
  )

  assert.equal(
    buildCanvasDownloadBaseName({
      canvasName: '定制白酒系列',
      nodeTitle: '图片生成',
      prompt: '@[图片1] 黑金礼盒正面特写，棚拍白底',
      mediaName: 'Nano Banana 3.jpg',
      isGenerated: true,
    }),
    '定制白酒系列_黑金礼盒正面特写，棚拍白底',
  )

  assert.equal(
    buildCanvasDownloadBaseName({
      canvasName: '定制白酒系列',
      nodeTitle: '图片',
      mediaName: '楚商至尊包装.png',
      isGenerated: false,
    }),
    '定制白酒系列_楚商至尊包装',
  )

  assert.equal(
    buildCanvasDownloadBaseName({
      canvasName: '定制白酒系列',
      nodeTitle: '视频生成',
      prompt: '',
      mediaName: 'Seedance 2.5 极速 720p.mp4',
      isGenerated: true,
      kindLabel: '视频生成',
    }),
    '定制白酒系列_视频生成',
  )
})

test('resolveMediaDownload infers local extension for data URLs when stem omits extension', async () => {
  const local = await resolveMediaDownload(
    'data:image/jpeg;base64,AAAA',
    '灯灭之前_林晚_1210-192530',
    async () => {
      throw new Error('should not call')
    },
  )
  assert.equal(local.fileName, '灯灭之前_林晚_1210-192530.jpg')
})

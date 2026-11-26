import assert from 'node:assert/strict'
import test from 'node:test'
import { isOssMediaUrl, ossImageUrl, ossVideoSnapshotUrl } from '../src/lib/oss-media.ts'

const IMG_URL = 'https://image.nodepass.net/framedrama/3/images/sample.png'
const VID_URL = 'https://image.nodepass.net/framedrama/3/videos/sample.mp4'
const ALIYUN_URL = 'https://youjia-bucket.oss-cn-hongkong.aliyuncs.com/framedrama/1/a.jpg'

test('ossImageUrl appends WebP resize process for OSS images across presets', () => {
  assert.equal(
    ossImageUrl(IMG_URL, 'thumb'),
    `${IMG_URL}?x-oss-process=image/resize,w_320,m_lfit/format,webp/quality,q_78`,
  )
  assert.equal(
    ossImageUrl(IMG_URL, 'card'),
    `${IMG_URL}?x-oss-process=image/resize,w_640,m_lfit/format,webp/quality,q_80`,
  )
  assert.equal(
    ossImageUrl(IMG_URL, 'stage'),
    `${IMG_URL}?x-oss-process=image/resize,w_1280,m_lfit/format,webp/quality,q_85`,
  )
  assert.equal(ossImageUrl(IMG_URL, 'original'), IMG_URL)
  assert.equal(
    ossImageUrl(ALIYUN_URL, 'card'),
    `${ALIYUN_URL}?x-oss-process=image/resize,w_640,m_lfit/format,webp/quality,q_80`,
  )
})

test('ossImageUrl leaves local, blob, data, svg, gif, signed, and non-OSS URLs untouched', () => {
  assert.equal(ossImageUrl('', 'card'), '')
  assert.equal(ossImageUrl(null, 'card'), '')
  assert.equal(ossImageUrl('/images/home/hero.webp', 'card'), '/images/home/hero.webp')
  assert.equal(ossImageUrl('blob:https://framedrama.nodepass.net/abc', 'card'), 'blob:https://framedrama.nodepass.net/abc')
  assert.equal(ossImageUrl('data:image/png;base64,AAA', 'card'), 'data:image/png;base64,AAA')
  assert.equal(ossImageUrl('https://image.nodepass.net/framedrama/icon.svg', 'card'), 'https://image.nodepass.net/framedrama/icon.svg')
  assert.equal(ossImageUrl('https://image.nodepass.net/framedrama/anim.gif', 'card'), 'https://image.nodepass.net/framedrama/anim.gif')
  assert.equal(ossImageUrl('https://cdn.other.example/photo.png', 'card'), 'https://cdn.other.example/photo.png')
  assert.equal(ossImageUrl(`${IMG_URL}?Signature=abc&OSSAccessKeyId=123`, 'card'), `${IMG_URL}?Signature=abc&OSSAccessKeyId=123`)
  assert.equal(ossImageUrl(`${IMG_URL}?x-oss-process=image/format,webp`, 'card'), `${IMG_URL}?x-oss-process=image/format,webp`)
})

test('ossVideoSnapshotUrl generates fast JPG snapshot URLs and strips hash fragments', () => {
  assert.equal(
    ossVideoSnapshotUrl(`${VID_URL}#t=0.05`, 'thumb'),
    `${VID_URL}?x-oss-process=video/snapshot,t_100,f_jpg,w_320,h_0,m_fast`,
  )
  assert.equal(
    ossVideoSnapshotUrl(VID_URL, 'card'),
    `${VID_URL}?x-oss-process=video/snapshot,t_100,f_jpg,w_640,h_0,m_fast`,
  )
  assert.equal(
    ossVideoSnapshotUrl(VID_URL, 'poster'),
    `${VID_URL}?x-oss-process=video/snapshot,t_100,f_jpg,w_960,h_0,m_fast`,
  )
  assert.equal(ossVideoSnapshotUrl('blob:https://framedrama.nodepass.net/vid', 'card'), '')
  assert.equal(ossVideoSnapshotUrl('https://external.example/video.mp4', 'card'), '')
  assert.equal(ossVideoSnapshotUrl(`${VID_URL}?Expires=12345&Signature=xyz`, 'card'), '')
})

test('isOssMediaUrl identifies processable OSS URLs accurately', () => {
  assert.equal(isOssMediaUrl(IMG_URL), true)
  assert.equal(isOssMediaUrl(ALIYUN_URL), true)
  assert.equal(isOssMediaUrl('https://custom-cdn.example/framedrama/9/pic.png'), true)
  assert.equal(isOssMediaUrl('http://localhost:8000/framedrama/9/pic.png'), false)
  assert.equal(isOssMediaUrl('/images/home/cover.webp'), false)
})

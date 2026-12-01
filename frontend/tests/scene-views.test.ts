import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  resolveReferenceMediaUrl,
  resolveReferenceViewLabel,
  selectGridImageReferences,
} from '../src/features/studio/scene-view-helpers.ts'
import {
  findClipStaleAssetReferences,
  shouldRefreshRefsOnStaleRewrite,
} from '../src/features/studio/storyboard-asset-readiness.ts'
import {
  countAssetSceneViews,
  resolveAssetSceneViewUrl,
  type StudioAsset,
} from '../src/features/studio/studio-assets.ts'
import type { StoryboardClip } from '../src/features/studio/studio-storyboard.ts'

function makeSceneAsset(overrides: Partial<StudioAsset> = {}): StudioAsset {
  return {
    id: 'S01',
    backendId: 'uuid-s01',
    kind: 'scene',
    name: '独立团团部',
    description: '窑洞内景',
    prompt: '民国窑洞团部',
    imageUrl: 'https://cdn.example.com/s01-front.png',
    sceneViews: {
      sourceImageUrl: 'https://cdn.example.com/s01-front.png',
      status: 'ready',
      views: {
        reverse: { url: 'https://cdn.example.com/s01-reverse.png', width: 980, height: 555 },
        left: { url: 'https://cdn.example.com/s01-left.png', width: 980, height: 555 },
        high: { url: 'https://cdn.example.com/s01-high.png', width: 980, height: 555 },
      },
    },
    ...overrides,
  }
}

test('countAssetSceneViews and resolveAssetSceneViewUrl handle front and cropped views', () => {
  const scene = makeSceneAsset()
  assert.equal(countAssetSceneViews(scene), 4)
  assert.equal(resolveAssetSceneViewUrl(scene, undefined), 'https://cdn.example.com/s01-front.png')
  assert.equal(resolveAssetSceneViewUrl(scene, 'front'), 'https://cdn.example.com/s01-front.png')
  assert.equal(resolveAssetSceneViewUrl(scene, 'reverse'), 'https://cdn.example.com/s01-reverse.png')
  assert.equal(resolveAssetSceneViewUrl(scene, 'left'), 'https://cdn.example.com/s01-left.png')
  assert.equal(resolveAssetSceneViewUrl(scene, 'high'), 'https://cdn.example.com/s01-high.png')

  const noExtra = makeSceneAsset({ sceneViews: { status: 'failed_crop', views: {} } })
  assert.equal(countAssetSceneViews(noExtra), 0)
})

test('resolveReferenceMediaUrl and resolveReferenceViewLabel resolve scene sub-views without overriding with front', () => {
  const scene = makeSceneAsset()
  assert.equal(
    resolveReferenceMediaUrl(
      { viewKey: 'reverse', mediaUrl: 'https://cdn.example.com/old-reverse.png' },
      scene,
    ),
    'https://cdn.example.com/s01-reverse.png',
  )
  assert.equal(
    resolveReferenceMediaUrl({ viewKey: 'front' }, scene),
    'https://cdn.example.com/s01-front.png',
  )
  assert.equal(
    resolveReferenceMediaUrl({ viewKey: 'reverse', mediaUrl: 'https://cdn.example.com/fallback.png' }, undefined),
    'https://cdn.example.com/fallback.png',
  )
  assert.equal(resolveReferenceViewLabel('reverse'), '反打视角')
  assert.equal(resolveReferenceViewLabel('left'), '侧面视角')
  assert.equal(resolveReferenceViewLabel('high'), '俯拍全景')
  assert.equal(resolveReferenceViewLabel('front', '主视角'), '主视角')
})

test('selectGridImageReferences prioritizes characters, scene fronts, primary reverse, props, then other views', () => {
  const refs = [
    { id: 'C01', kind: 'character', displayName: '李云龙', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/c1.png' },
    { id: 'C02', kind: 'character', displayName: '赵刚', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/c2.png' },
    { id: 'C03', kind: 'character', displayName: '坂田', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/c3.png' },
    { id: 'S01', kind: 'scene', viewKey: 'front', displayName: '独立团团部 · 主视角', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/s1-front.png' },
    { id: 'S01', kind: 'scene', viewKey: 'reverse', displayName: '独立团团部 · 反打视角', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/s1-rev.png' },
    { id: 'S01', kind: 'scene', viewKey: 'left', displayName: '独立团团部 · 侧面视角', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/s1-left.png' },
    { id: 'S01', kind: 'scene', viewKey: 'high', displayName: '独立团团部 · 俯拍全景', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/s1-high.png' },
    { id: 'S02', kind: 'scene', viewKey: 'front', displayName: '敌军指挥所 · 主视角', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/s2-front.png' },
    { id: 'S02', kind: 'scene', viewKey: 'reverse', displayName: '敌军指挥所 · 反打视角', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/s2-rev.png' },
    { id: 'S02', kind: 'scene', viewKey: 'left', displayName: '敌军指挥所 · 侧面视角', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/s2-left.png' },
    { id: 'P01', kind: 'prop', displayName: '作战地图', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/p1.png' },
    { id: 'P02', kind: 'prop', displayName: '望远镜', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/p2.png' },
    { id: 'grid:1', kind: 'storyboard_grid', displayName: '九宫格', mediaKind: 'image' as const, imageUrl: 'https://cdn.example.com/grid.png' },
    { id: 'aud:1', kind: 'audio', displayName: '炮声', mediaKind: 'audio' as const, imageUrl: undefined },
  ]

  const result = selectGridImageReferences(refs, 9)
  assert.equal(result.totalCount, 12)
  assert.equal(result.items.length, 9)

  // Priority picks: C01, C02, C03 (3) + S01:front, S02:front (2) + S01:reverse (1) + P01, P02 (2) + S01:left (1) = 9
  // Original relative order is preserved and slots are re-indexed 1..9.
  assert.deepEqual(
    result.items.map((item) => item.id),
    ['C01', 'C02', 'C03', 'S01:front', 'S01:reverse', 'S01:left', 'S02:front', 'P01', 'P02'],
  )
  assert.equal(result.items[0]?.tokenKey, '图片1')
  assert.equal(result.items[8]?.tokenKey, '图片9')
})

test('findClipStaleAssetReferences and shouldRefreshRefsOnStaleRewrite handle scene sub-view viewKey cleanly', () => {
  const scene = makeSceneAsset()
  const freshClip: StoryboardClip = {
    id: 1,
    durationSeconds: 30,
    prompt: 'test',
    assetIds: ['S01'],
    references: [
      {
        index: 1,
        assetId: 'S01',
        name: '独立团团部 · 主视角',
        kind: 'scene',
        viewKey: 'front',
        viewLabel: '主视角',
        syncedImageUrl: 'https://cdn.example.com/s01-front.png',
      },
      {
        index: 2,
        assetId: 'S01',
        name: '独立团团部 · 反打视角',
        kind: 'scene',
        viewKey: 'reverse',
        viewLabel: '反打视角',
        mediaKind: 'image',
        mediaUrl: 'https://cdn.example.com/s01-reverse.png',
        syncedImageUrl: 'https://cdn.example.com/s01-reverse.png',
      },
    ],
  }

  assert.deepEqual(findClipStaleAssetReferences(freshClip, [scene]), [])
  assert.equal(shouldRefreshRefsOnStaleRewrite(freshClip), true)

  const updatedScene = makeSceneAsset({
    sceneViews: {
      status: 'ready',
      views: {
        reverse: { url: 'https://cdn.example.com/s01-reverse-v2.png' },
      },
    },
  })
  assert.deepEqual(findClipStaleAssetReferences(freshClip, [updatedScene]), [
    { kind: 'scene', name: '独立团团部' },
  ])
})

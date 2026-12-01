import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  findClipStaleAssetReferences,
  findEpisodeMissingAssetImages,
  formatStaleAssetNotice,
  shouldRefreshRefsOnStaleRewrite,
} from '../src/features/studio/storyboard-asset-readiness.ts'
import type { StudioAsset } from '../src/features/studio/studio-assets.ts'
import type { StudioProject } from '../src/features/studio/studio-project.ts'
import type { StoryboardClip } from '../src/features/studio/studio-storyboard.ts'

function makeAsset(overrides: Partial<StudioAsset> & Pick<StudioAsset, 'id' | 'kind' | 'name'>): StudioAsset {
  return {
    description: '',
    prompt: '',
    ...overrides,
  }
}

function makeProject(overrides: Partial<StudioProject> = {}): StudioProject {
  return {
    id: 'proj-1',
    creation: {
      mode: 'story',
      story: 'story',
      settings: {
        name: '测试短剧',
        ratio: '16:9',
        visualStyle: 'live-action',
        language: 'zh-CN',
        episodeCount: 2,
        secondsPerEpisode: 120,
        maxSegmentDuration: 15,
        backgroundMusic: true,
      },
    },
    episodes: {
      1: { number: 1, title: '第 1 集', summary: '', script: '' },
    },
    scriptConfirmed: true,
    assets: [],
    ...overrides,
  }
}

const backendSettings = {
  name: '测试短剧',
  ratio: '16:9',
  visualStyle: 'live-action',
  language: 'zh-CN',
  episodeCount: 2,
  maxSegmentDuration: 15,
} as const

test('findEpisodeMissingAssetImages groups missing root assets by kind across fallback sources', () => {
  const assets: StudioAsset[] = [
    makeAsset({ id: 'S01', kind: 'scene', name: '雪茄吧', imageUrl: 'https://cdn.example.com/s01.png' }),
    makeAsset({ id: 'S02', kind: 'scene', name: '走廊', imageUrl: '' }),
    makeAsset({ id: 'C01', kind: 'character', name: '林晚' }),
    makeAsset({ id: 'C01_v1', parentAssetId: 'C01', kind: 'character', name: '林晚', variantLabel: '雨衣' }),
    makeAsset({ id: 'P01', kind: 'prop', name: '怀表', imageUrl: '  ' }),
    makeAsset({ id: 'S99', kind: 'scene', name: '其他集场景' }),
  ]

  const projectFromScript = makeProject({
    assets,
    scriptResult: {
      settings: backendSettings,
      outline: {
        characters: [],
        scenes: [],
        props: [],
        episodes: [],
      },
      episodes: [
        {
          number: 1,
          title: '第 1 集',
          summary: '',
          targetSeconds: 120,
          seconds: 60,
          hook: '',
          cliff: '',
          hookBeat: [1, 1],
          script: '正文',
          scenes: [
            { sceneId: 'S01', lighting: '', characters: ['C01'], props: ['P01'], flow: [] },
            { sceneId: 'S02', lighting: '', characters: ['C01'], props: [], flow: [] },
          ],
          warnings: [],
        },
      ],
    },
  })

  const missing = findEpisodeMissingAssetImages(projectFromScript, 1)
  assert.equal(missing.totalCount, 4)
  assert.equal(missing.missingCount, 3)
  assert.deepEqual(missing.missingScenes.map((item) => item.id), ['S02'])
  assert.deepEqual(missing.missingCharacters.map((item) => item.id), ['C01'])
  assert.deepEqual(missing.missingProps.map((item) => item.id), ['P01'])

  const projectFromAssetResult = makeProject({
    assets: assets.map((item) => ({ ...item, imageUrl: 'https://cdn.example.com/ready.png' })),
    assetResult: {
      settings: backendSettings,
      assets: [
        {
          id: 'S01',
          kind: 'scene',
          name: '雪茄吧',
          description: '',
          prompt: '',
          episodeNumbers: [2],
        },
      ],
    },
  })
  const ready = findEpisodeMissingAssetImages(projectFromAssetResult, 2)
  assert.equal(ready.totalCount, 1)
  assert.equal(ready.missingCount, 0)
})

test('findClipStaleAssetReferences tracks scene, character, and prop updates while ignoring legacy undefined syncedImageUrl', () => {
  const projectAssets: StudioAsset[] = [
    makeAsset({
      id: 'S01',
      backendId: 'uuid-s01',
      kind: 'scene',
      name: '雪茄吧',
      imageUrl: 'https://cdn.example.com/s01-v2.png',
    }),
    makeAsset({
      id: 'S02',
      kind: 'scene',
      name: '雨夜街角',
      imageUrl: 'https://cdn.example.com/s02-v1.png',
    }),
    makeAsset({
      id: 'C01',
      kind: 'character',
      name: '林晚',
      imageUrl: 'https://cdn.example.com/c01-v2.png',
    }),
    makeAsset({
      id: 'C01_v1',
      parentAssetId: 'C01',
      kind: 'character',
      name: '林晚',
      variantLabel: '雨衣',
      imageUrl: 'https://cdn.example.com/c01-v1-new.png',
    }),
    makeAsset({
      id: 'P01',
      kind: 'prop',
      name: '怀表',
      imageUrl: 'https://cdn.example.com/p01-v2.png',
    }),
  ]

  const legacyClip: StoryboardClip = {
    id: 1,
    durationSeconds: 8,
    prompt: 'legacy',
    assetIds: ['uuid-s01'],
    references: [{ index: 1, assetId: 'uuid-s01', name: '雪茄吧', kind: 'scene' }],
  }
  assert.deepEqual(findClipStaleAssetReferences(legacyClip, projectAssets), [])

  const clipWithMultiStale: StoryboardClip = {
    id: 2,
    durationSeconds: 8,
    prompt: 'stale-all-kinds',
    assetIds: ['uuid-s01', 'C01', 'C01_v1', 'P01'],
    references: [
      { index: 1, assetId: 'uuid-s01', name: '雪茄吧', kind: 'scene', syncedImageUrl: '' },
      {
        index: 2,
        assetId: 'C01',
        name: '林晚',
        kind: 'character',
        syncedImageUrl: 'https://cdn.example.com/c01-v1.png',
      },
      {
        index: 3,
        assetId: 'C01_v1',
        name: '林晚 · 雨衣',
        kind: 'character',
        syncedImageUrl: 'https://cdn.example.com/c01-v1-old.png',
      },
      {
        index: 4,
        assetId: 'P01',
        name: '怀表',
        kind: 'prop',
        syncedImageUrl: 'https://cdn.example.com/p01-v1.png',
      },
      {
        index: 5,
        assetId: 'img-1',
        name: '构图参考',
        kind: 'image',
        mediaUrl: 'https://cdn.example.com/custom.png',
        syncedImageUrl: 'https://cdn.example.com/custom-old.png',
      },
    ],
  }
  const stale = findClipStaleAssetReferences(clipWithMultiStale, projectAssets)
  assert.deepEqual(stale, [
    { kind: 'scene', name: '雪茄吧' },
    { kind: 'character', name: '林晚' },
    { kind: 'character', name: '林晚（雨衣）' },
    { kind: 'prop', name: '怀表' },
  ])
  assert.equal(
    formatStaleAssetNotice(stale),
    '角色「林晚、林晚（雨衣）」、场景「雪茄吧」、道具「怀表」图片已更新',
  )
  assert.equal(formatStaleAssetNotice([{ kind: 'scene', name: '雪茄吧' }]), '场景「雪茄吧」图片已更新')

  const clipMatchingUrl: StoryboardClip = {
    id: 3,
    durationSeconds: 8,
    prompt: 'matched',
    assetIds: ['S02'],
    references: [
      {
        index: 1,
        assetId: 'S02',
        name: '雨夜街角',
        kind: 'scene',
        syncedImageUrl: ' https://cdn.example.com/s02-v1.png ',
      },
    ],
  }
  assert.deepEqual(findClipStaleAssetReferences(clipMatchingUrl, projectAssets), [])

  const clearedSceneAssets: StudioAsset[] = [
    makeAsset({ id: 'S01', kind: 'scene', name: '雪茄吧', imageUrl: '' }),
  ]
  const clipHadOldUrl: StoryboardClip = {
    id: 4,
    durationSeconds: 8,
    prompt: 'cleared',
    assetIds: ['S01'],
    references: [
      {
        index: 1,
        assetId: 'S01',
        name: '雪茄吧',
        kind: 'scene',
        syncedImageUrl: 'https://cdn.example.com/s01-v1.png',
      },
    ],
  }
  assert.deepEqual(findClipStaleAssetReferences(clipHadOldUrl, clearedSceneAssets), [])
})

test('shouldRefreshRefsOnStaleRewrite locks custom media references and refreshes plain asset refs', () => {
  const plainClip: StoryboardClip = {
    id: 1,
    durationSeconds: 8,
    prompt: 'plain',
    assetIds: ['S01', 'C01'],
    references: [
      { index: 1, assetId: 'S01', name: '雪茄吧', kind: 'scene' },
      { index: 2, assetId: 'C01', name: '林晚', kind: 'character' },
    ],
  }
  assert.equal(shouldRefreshRefsOnStaleRewrite(plainClip), true)

  const customImageClip: StoryboardClip = {
    id: 2,
    durationSeconds: 8,
    prompt: 'custom',
    assetIds: ['S01', 'img-1'],
    references: [
      { index: 1, assetId: 'S01', name: '雪茄吧', kind: 'scene' },
      { index: 2, assetId: 'img-1', name: '构图参考', kind: 'image', mediaUrl: 'https://cdn.example.com/ref.png' },
    ],
  }
  assert.equal(shouldRefreshRefsOnStaleRewrite(customImageClip), false)
})

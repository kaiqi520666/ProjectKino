import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { test } from 'node:test'
import { createPinia, setActivePinia } from 'pinia'
import { useStudioStore } from '../src/features/studio/studio-store.ts'

test('all logout and 401 entry points delegate to unified resetSessionStores covering every user store', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const resetFile = readFileSync(path.join(srcRoot, 'session-reset.ts'), 'utf8')

  for (const requiredStore of [
    'useAuthStore',
    'useAnnouncementStore',
    'useArtStylesStore',
    'useBannersStore',
    'useUserAssetsStore',
    'useScriptJobStore',
    'useAssetExtractStore',
    'useStoryboardJobStore',
    'useBatchJobStore',
    'useStudioStore',
    'useCanvasStore',
    'useModelCatalogStore',
  ]) {
    assert.ok(resetFile.includes(requiredStore), `resetSessionStores must reset ${requiredStore}`)
  }

  for (const relEntry of [
    'main.ts',
    'layouts/WorkspaceLayout.vue',
    'features/account/views/AccountView.vue',
  ]) {
    const content = readFileSync(path.join(srcRoot, relEntry), 'utf8')
    assert.match(content, /resetSessionStores\(/u, `${relEntry} must call resetSessionStores`)
  }

  const authStoreSrc = readFileSync(path.join(srcRoot, 'stores/auth.ts'), 'utf8')
  assert.match(authStoreSrc, /redeemPurchaseUrl\.value\s*=\s*''/u)
  assert.match(authStoreSrc, /status\s*===\s*401/u)
})

test('hydrateProjectDetail and applyPersistedAsset preserve persisted asset imageKey', () => {
  setActivePinia(createPinia())
  const store = useStudioStore()
  const project = store.hydrateProjectDetail({
    id: 'proj-img-key',
    name: 'Key Test',
    mode: 'story',
    sourceText: 'test',
    settings: {
      name: 'Key Test',
      ratio: '16:9',
      visualStyle: 'live-action',
      language: 'zh-CN' as const,
      episodeCount: 1,
      maxSegmentDuration: 15 as const,
      backgroundMusic: true,
    },
    outline: null,
    scriptConfirmed: true,
    episodes: [],
    assets: [
      {
        id: 'asset-uuid-1',
        assetCode: 'C01',
        kind: 'character',
        name: '林晚',
        description: '主角',
        prompt: 'prompt',
        voice: '',
        episodeNumbers: [1],
        imageUrl: 'https://cdn.example.com/c01.png',
        imageKey: 'framedrama/c01.png',
        imageStatus: 'ready',
        imageHistory: [],
      },
    ],
    storyboards: {},
    activeJobs: [],
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:00Z',
  })

  assert.equal(project.assets?.[0]?.imageKey, 'framedrama/c01.png')

  store.applyPersistedAsset('proj-img-key', {
    id: 'asset-uuid-1',
    assetCode: 'C01',
    kind: 'character',
    name: '林晚',
    description: '主角',
    prompt: 'prompt 2',
    voice: '',
    episodeNumbers: [1],
    imageUrl: 'https://cdn.example.com/c01-v2.png',
    imageKey: 'framedrama/c01-v2.png',
    imageStatus: 'ready',
    imageHistory: [],
  })
  assert.equal(store.getProject('proj-img-key')?.assets?.[0]?.imageKey, 'framedrama/c01-v2.png')
})

test('hydrateProjectDetail preserves dirty clip prompt and ignores out-of-order stale detail responses', () => {
  setActivePinia(createPinia())
  const store = useStudioStore()
  const baseDetail = {
    id: 'proj-seq',
    name: 'Seq Test',
    mode: 'story' as const,
    sourceText: 'test',
    settings: {
      name: 'Seq Test',
      ratio: '16:9' as const,
      visualStyle: 'live-action',
      language: 'zh-CN' as const,
      episodeCount: 1,
      maxSegmentDuration: 15 as const,
      backgroundMusic: true,
    },
    outline: null,
    scriptConfirmed: true,
    episodes: [],
    assets: [],
    storyboards: {
      '1': [
        {
          id: 'clip-uuid-1',
          episodeId: 'ep-uuid-1',
          clipIndex: 1,
          durationSeconds: 5,
          prompt: 'server prompt v1',
          promptCustomized: false,
          references: [],
          videoStatus: 'idle' as const,
          videoHistory: [],
        },
      ],
    },
    activeJobs: [],
    createdAt: '2026-12-01T00:00:00Z',
    updatedAt: '2026-12-01T00:00:00Z',
  }

  store.markClipPromptDirty('proj-seq', 'clip-uuid-1', 'local unsaved edit')
  const seq1 = store.beginDetailFetch('proj-seq')
  const seq2 = store.beginDetailFetch('proj-seq')

  // Newer response arrives first
  store.hydrateProjectDetail(
    {
      ...baseDetail,
      name: 'Updated Name V2',
    },
    seq2,
  )
  assert.equal(store.getProject('proj-seq')?.creation.settings.name, 'Updated Name V2')
  // Dirty clip prompt is preserved across hydrate
  assert.equal(store.getProject('proj-seq')?.storyboards?.[1]?.clips[0]?.prompt, 'local unsaved edit')

  // Stale response arrives later and must be ignored
  store.hydrateProjectDetail(
    {
      ...baseDetail,
      name: 'Stale Name V1',
    },
    seq1,
  )
  assert.equal(store.getProject('proj-seq')?.creation.settings.name, 'Updated Name V2')

  // After clearing dirty prompt with matching saved value, next hydrate applies server prompt
  store.clearClipPromptDirty('proj-seq', 'clip-uuid-1', 'local unsaved edit')
  const seq3 = store.beginDetailFetch('proj-seq')
  store.hydrateProjectDetail(baseDetail, seq3)
  assert.equal(store.getProject('proj-seq')?.storyboards?.[1]?.clips[0]?.prompt, 'server prompt v1')
})

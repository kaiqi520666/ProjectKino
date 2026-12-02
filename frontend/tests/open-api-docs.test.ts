import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  buildApiDocsMarkdown,
  formatImagePriceSummary,
  formatVideoPriceSummary,
} from '../src/features/open-api/docs-markdown.ts'
import type { PublicApiCatalogOut } from '../src/features/open-api/api.ts'

const sampleCatalog: PublicApiCatalogOut = {
  image: [
    {
      id: 'gpt-image-2',
      mediaType: 'image',
      category: 'GPT Image 2',
      displayName: 'GPT Image 2',
      isDefault: true,
      isDefaultLong: false,
      capabilities: {
        tiers: ['1k', '2k'],
        ratios: ['16:9', '1:1'],
        maxReferenceImages: 9,
      },
      defaults: { tier: '1k' },
      imagePrices: [
        { tier: '1k', creditPrice: '2.0000' },
        { tier: '2k', creditPrice: '4.0000' },
      ],
      videoPrices: [],
    },
  ],
  video: [
    {
      id: 'cc-sd2-fast-720',
      mediaType: 'video',
      category: 'Seedance 2.0',
      displayName: 'Seedance 2.0 Fast 720p',
      isDefault: true,
      isDefaultLong: false,
      capabilities: {
        resolutions: ['720p'],
        ratios: ['16:9', '9:16'],
        minDuration: 4,
        maxDuration: 15,
        maxReferenceImages: 9,
        maxReferenceVideos: 3,
        maxReferenceAudios: 3,
      },
      defaults: { resolution: '720p', duration: 5 },
      imagePrices: [],
      videoPrices: [
        { ruleKey: 'default', unit: 'call', creditPrice: '8.0000' },
      ],
    },
  ],
  limits: {
    imagePollIntervalSeconds: 5,
    videoPollIntervalSeconds: 20,
    mediaRetentionHours: 24,
    maxInflightImages: 4,
    maxInflightVideos: 2,
    submitRpmLimit: 30,
    pollRpmLimit: 120,
  },
}

test('price formatters render clean human-readable credit strings', () => {
  assert.equal(formatImagePriceSummary(sampleCatalog.image[0]!), '1K: 2 / 2K: 4')
  assert.equal(formatVideoPriceSummary(sampleCatalog.video[0]!), '8 积分/条')
})

test('buildApiDocsMarkdown includes live models, Python examples, polling intervals, and 24h OSS notice', () => {
  const md = buildApiDocsMarkdown('https://framedrama.nodepass.net/v1/', sampleCatalog)

  assert.ok(md.includes('https://framedrama.nodepass.net/v1'))
  assert.ok(!md.includes('https://framedrama.nodepass.net/v1/images'))
  assert.ok(md.includes('`gpt-image-2`'))
  assert.ok(md.includes('`cc-sd2-fast-720`'))
  assert.ok(md.includes('1K: 2 / 2K: 4'))
  assert.ok(md.includes('8 积分/条'))
  assert.ok(md.includes('5 秒'))
  assert.ok(md.includes('20 秒'))
  assert.ok(md.includes('24 小时'))
  assert.ok(md.includes('@[图片1]'))
  assert.ok(md.includes('```python'))
  assert.ok(md.includes('/images/generations'))
  assert.ok(md.includes('/videos'))
  assert.ok(md.includes('/credits/balance'))
  assert.ok(md.includes('Idempotency-Key'))
})

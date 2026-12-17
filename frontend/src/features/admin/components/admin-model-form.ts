import type { AdminImagePrice, AdminModelItem } from '@/features/admin/api'

export const ALL_RESOLUTIONS = ['480p', '720p', '1080p', '4k'] as const
export const ALL_RATIOS = ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9'] as const
export const ALL_IMAGE_RATIOS = ['16:9', '9:16', '1:1', '4:3', '3:4', '3:2', '2:3', '5:4', '4:5', '21:9', '9:21', 'auto'] as const
export const ALL_TIERS = ['web', '1k', '2k', '4k'] as const
export const VIDEO_CATEGORY_PRESETS = ['Seedance 2.0', 'Seedance 2.5', 'Seedance 2.5 Flash', 'Wan 3.0'] as const
export const IMAGE_CATEGORY_PRESETS = ['GPT Image 2', 'GPT Image 2.5', 'GPT Image 2.6', 'Gemini 图像'] as const
export const TEXT_CATEGORY_PRESETS = ['OpenRouter', 'Qwen', 'DeepSeek'] as const
export const TEXT_SCOPE_OPTIONS = [
  { value: 'all', label: '通用（画布 + 短剧）' },
  { value: 'canvas', label: '仅画布' },
  { value: 'studio', label: '仅短剧' },
] as const
export const TEXT_REASONING_OPTIONS = [
  { value: 'none', label: '关闭思考（最快）' },
  { value: 'low', label: '轻度思考（low）' },
  { value: 'medium', label: '中度思考（medium）' },
] as const
export const IMAGE_PROTOCOL_OPTIONS = [
  { value: 'gpt_image', label: 'GPT Image（tier + quality）' },
  { value: 'gemini_quality', label: 'Gemini 图像（quality = 1k/2k/4k）' },
] as const
export const IMAGE_SERIES_OPTIONS = [
  { value: '', label: '标准（无变体）' },
  { value: 'flare', label: 'Flare 极速' },
  { value: 'sunburst', label: 'Sunburst 精修' },
] as const
export const IMAGE_QUALITY_OPTIONS = [
  { value: 'medium', label: 'medium' },
  { value: 'high', label: 'high' },
  { value: 'xhigh', label: 'xhigh' },
  { value: 'max', label: 'max' },
] as const

export const ENABLED_OPTIONS = [
  { value: 'true', label: '启用' },
  { value: 'false', label: '停用' },
]
export const DEFAULT_OPTIONS = [
  { value: 'true', label: '设为默认' },
  { value: 'false', label: '非默认' },
]
export const MEDIA_TYPE_CREATE_OPTIONS = [
  { value: 'video', label: '生视频' },
  { value: 'image', label: '生图' },
  { value: 'text', label: '文本' },
]
export const TIER_OPTIONS = [
  { value: 'web', label: 'web' },
  { value: '1k', label: '1k' },
  { value: '2k', label: '2k' },
  { value: '4k', label: '4k' },
]

export type ImagePriceFormRow = AdminImagePrice & { priceAdjustment: string; uid: number }

export function formatEditableDecimal(raw: string | number | undefined | null, fallback = '0'): string {
  const text = String(raw ?? '').trim()
  if (!text) return fallback
  const num = Number(text)
  if (!Number.isFinite(num)) return fallback
  if (Object.is(num, -0) || num === 0) return '0'
  return Number(num.toFixed(4)).toString()
}

export function computeEffectiveSalePrice(
  costRaw: string | number | undefined | null,
  adjRaw: string | number | undefined | null,
): number {
  const cost = Number(costRaw ?? 0)
  const adj = Number(String(adjRaw ?? '').trim() || '0')
  const safeCost = Number.isFinite(cost) ? cost : 0
  const safeAdj = Number.isFinite(adj) ? adj : 0
  const raw = Math.round((safeCost + safeAdj) * 10000) / 10000
  return raw > 0 ? raw : 0
}

export interface AdminModelFormState {
  id: string
  providerKey: string
  mediaType: 'text' | 'image' | 'video'
  category: string
  displayName: string
  description: string
  upstreamModelId: string
  enabled: string
  isDefault: string
  isDefaultLong: string
  sort: string
  resolutions: string[]
  ratios: string[]
  minDuration: string
  maxDuration: string
  maxPromptChars: string
  maxReferenceImages: string
  maxReferenceVideos: string
  maxReferenceAudios: string
  videoUnit: 'call' | 'second'
  videoCreditPrice: string
  videoPriceAdjustment: string
  textInputPrice: string
  textCachedPrice: string
  textOutputPrice: string
  textScope: 'all' | 'canvas' | 'studio'
  textReasoningEffort: 'none' | 'low' | 'medium'
  imageProtocol: 'gpt_image' | 'gemini_quality'
  imageSeries: '' | 'flare' | 'sunburst'
  imageQuality: string
  imageRatios: string[]
  imagePrices: ImagePriceFormRow[]
}

let imagePriceUidSeq = 1
export function createImagePriceRow(row: AdminImagePrice): ImagePriceFormRow {
  return {
    ...row,
    creditPrice: formatEditableDecimal(row.creditPrice, '0'),
    priceAdjustment: formatEditableDecimal(row.priceAdjustment, '0'),
    uid: imagePriceUidSeq++,
  }
}

export function createInitialAdminModelFormState(): AdminModelFormState {
  return {
    id: '',
    providerKey: 'cc',
    mediaType: 'video',
    category: 'Seedance 2.0',
    displayName: '',
    description: '',
    upstreamModelId: '',
    enabled: 'true',
    isDefault: 'false',
    isDefaultLong: 'false',
    sort: '100',
    resolutions: ['720p'],
    ratios: [...ALL_RATIOS],
    minDuration: '4',
    maxDuration: '15',
    maxPromptChars: '5000',
    maxReferenceImages: '9',
    maxReferenceVideos: '3',
    maxReferenceAudios: '3',
    videoUnit: 'call',
    videoCreditPrice: '15',
    videoPriceAdjustment: '0',
    textInputPrice: '0',
    textCachedPrice: '0',
    textOutputPrice: '0',
    textScope: 'all',
    textReasoningEffort: 'none',
    imageProtocol: 'gpt_image',
    imageSeries: '',
    imageQuality: 'high',
    imageRatios: [...ALL_IMAGE_RATIOS],
    imagePrices: [],
  }
}

export function hydrateAdminModelForm(
  form: AdminModelFormState,
  target: AdminModelItem | null,
  defaultMediaType: 'text' | 'image' | 'video',
) {
  if (!target) {
    const createImage = defaultMediaType === 'image'
    const createText = defaultMediaType === 'text'
    Object.assign(form, {
      id: '',
      providerKey: createImage ? 'cangyuan' : createText ? 'openrouter' : 'cc',
      mediaType: createImage ? 'image' : createText ? 'text' : 'video',
      category: createImage ? 'GPT Image 2.6' : createText ? 'OpenRouter' : 'Seedance 2.0',
      displayName: '',
      description: '',
      upstreamModelId: createImage ? 'gpt-image-2.6-x' : createText ? '@preset/ds-baidu' : '',
      enabled: 'true',
      isDefault: 'false',
      isDefaultLong: 'false',
      sort: '50',
      resolutions: ['720p'],
      ratios: [...ALL_RATIOS],
      minDuration: '4',
      maxDuration: '15',
      maxPromptChars: '5000',
      maxReferenceImages: '9',
      maxReferenceVideos: '3',
      maxReferenceAudios: '3',
      videoUnit: 'call',
      videoCreditPrice: '15',
      videoPriceAdjustment: '0',
      textInputPrice: createText ? '0.96' : '0',
      textCachedPrice: createText ? '0.12' : '0',
      textOutputPrice: createText ? '3.24' : '0',
      textScope: 'all',
      textReasoningEffort: 'none',
      imageProtocol: 'gpt_image',
      imageSeries: createImage ? 'flare' : '',
      imageQuality: 'high',
      imageRatios: [...ALL_IMAGE_RATIOS],
      imagePrices: [
        createImagePriceRow({ tier: 'web', creditPrice: '2' }),
        createImagePriceRow({ tier: '1k', creditPrice: '3.5' }),
        createImagePriceRow({ tier: '2k', creditPrice: '6' }),
        createImagePriceRow({ tier: '4k', creditPrice: '10' }),
      ],
    })
    return
  }

  const caps = target.capabilities || {}
  const cfg = target.configuration || {}
  const vp = target.videoPrices.find((p) => p.ruleKey === 'default') ?? target.videoPrices[0] ?? null
  const rawSeries = cfg.series ?? caps.variant
  const rawScopes = Array.isArray(caps.scopes) ? caps.scopes.map((s) => String(s).trim().toLowerCase()) : []
  const parsedScope: 'all' | 'canvas' | 'studio' =
    rawScopes.length === 1 && rawScopes[0] === 'canvas'
      ? 'canvas'
      : rawScopes.length === 1 && rawScopes[0] === 'studio'
        ? 'studio'
        : 'all'
  const rawReasoning = String(caps.reasoningEffort ?? 'none').trim().toLowerCase()
  const parsedReasoning: 'none' | 'low' | 'medium' =
    rawReasoning === 'low' || rawReasoning === 'medium' ? rawReasoning : 'none'

  Object.assign(form, {
    id: target.id,
    providerKey: target.providerKey,
    mediaType: target.mediaType,
    category: target.category || '',
    displayName: target.displayName,
    description: typeof caps.description === 'string' ? caps.description : '',
    upstreamModelId: target.upstreamModelId,
    enabled: target.enabled ? 'true' : 'false',
    isDefault: target.isDefault ? 'true' : 'false',
    isDefaultLong: target.isDefaultLong ? 'true' : 'false',
    sort: String(target.sort),
    resolutions: Array.isArray(caps.resolutions) && caps.resolutions.length ? caps.resolutions.map(String) : ['720p'],
    ratios: Array.isArray(caps.ratios) && caps.ratios.length ? caps.ratios.map(String) : [...ALL_RATIOS],
    minDuration: String(caps.minDuration ?? 4),
    maxDuration: String(caps.maxDuration ?? 15),
    maxPromptChars: String(caps.maxPromptChars ?? 5000),
    maxReferenceImages: String(caps.maxReferenceImages ?? 9),
    maxReferenceVideos: String(caps.maxReferenceVideos ?? 3),
    maxReferenceAudios: String(caps.maxReferenceAudios ?? 3),
    videoUnit: vp?.unit ?? 'call',
    videoCreditPrice: formatEditableDecimal(vp?.creditPrice, '0'),
    videoPriceAdjustment: formatEditableDecimal(vp?.priceAdjustment, '0'),
    textInputPrice: target.textPrice?.inputPricePerMillion ?? '0',
    textCachedPrice: target.textPrice?.cachedInputPricePerMillion ?? '0',
    textOutputPrice: target.textPrice?.outputPricePerMillion ?? '0',
    textScope: parsedScope,
    textReasoningEffort: parsedReasoning,
    imageProtocol: cfg.protocol === 'gemini_quality' ? 'gemini_quality' : 'gpt_image',
    imageSeries: rawSeries === 'flare' || rawSeries === 'sunburst' ? rawSeries : '',
    imageQuality: typeof cfg.quality === 'string' && cfg.quality ? cfg.quality : 'high',
    imageRatios: Array.isArray(caps.ratios) && caps.ratios.length ? caps.ratios.map(String) : [...ALL_IMAGE_RATIOS],
    imagePrices: target.imagePrices.map((x) => createImagePriceRow(x)),
  })
}

export function buildAdminModelPayload(form: AdminModelFormState, target: AdminModelItem | null) {
  let capabilities: Record<string, unknown> = target ? { ...target.capabilities } : {}
  let defaults: Record<string, unknown> = target ? { ...target.defaults } : {}
  let configuration: Record<string, unknown> = target?.configuration ? { ...target.configuration } : {}

  if (form.mediaType === 'video') {
    const minD = Math.max(1, Number.parseInt(form.minDuration, 10) || 4)
    const maxD = Math.max(minD, Number.parseInt(form.maxDuration, 10) || 15)
    const maxPrompt = Math.max(100, Number.parseInt(form.maxPromptChars, 10) || 5000)
    const orderedRes = ALL_RESOLUTIONS.filter((r) => form.resolutions.includes(r))
    const orderedRatios = ALL_RATIOS.filter((r) => form.ratios.includes(r))
    capabilities = {
      ...capabilities,
      description: form.description.trim(),
      resolutions: orderedRes.length ? orderedRes : ['720p'],
      ratios: orderedRatios.length ? orderedRatios : [...ALL_RATIOS],
      minDuration: minD,
      maxDuration: maxD,
      maxPromptChars: maxPrompt,
      maxReferenceImages: Math.max(0, Number.parseInt(form.maxReferenceImages, 10) || 0),
      maxReferenceVideos: Math.max(0, Number.parseInt(form.maxReferenceVideos, 10) || 0),
      maxReferenceAudios: Math.max(0, Number.parseInt(form.maxReferenceAudios, 10) || 0),
    }
    defaults = { ...defaults, resolution: orderedRes[0] ?? '720p' }
  } else if (form.mediaType === 'image') {
    const orderedTiers = ALL_TIERS.filter((t) => form.imagePrices.some((p) => p.tier === t))
    const orderedImgRatios = ALL_IMAGE_RATIOS.filter((r) => form.imageRatios.includes(r))
    const isGemini = form.imageProtocol === 'gemini_quality'
    const maxImgRefs = Math.max(0, Number.parseInt(form.maxReferenceImages, 10) || (isGemini ? 14 : 9))
    capabilities = {
      ...capabilities,
      description: form.description.trim(),
      variant: isGemini ? '' : form.imageSeries,
      tiers: orderedTiers.length ? orderedTiers : (isGemini ? ['1k', '2k', '4k'] : ['web', '1k', '2k', '4k']),
      ratios: orderedImgRatios.length ? orderedImgRatios : [...ALL_IMAGE_RATIOS],
      aspectRatios: { character: '16:9', scene: '16:9', prop: '1:1' },
      maxReferenceImages: maxImgRefs,
      supportsMask: !isGemini,
    }
    defaults = { ...defaults, tier: orderedTiers.includes('1k') ? '1k' : (orderedTiers[0] ?? '1k') }
    if (isGemini) {
      configuration = { ...configuration, protocol: 'gemini_quality', pollBySubmitEndpoint: true }
      delete configuration.series
      delete configuration.quality
    } else {
      configuration = { ...configuration, quality: form.imageQuality || 'high' }
      delete configuration.protocol
      delete configuration.pollBySubmitEndpoint
      if (form.imageSeries) configuration.series = form.imageSeries
      else delete configuration.series
    }
  } else if (form.mediaType === 'text') {
    capabilities = {
      ...capabilities,
      reasoningEffort: form.textReasoningEffort,
    }
    if (form.textScope === 'all') {
      delete capabilities.scopes
    } else {
      capabilities.scopes = [form.textScope]
    }
  }

  const priceFields: {
    textPrice?: { inputPricePerMillion: string; cachedInputPricePerMillion: string; outputPricePerMillion: string }
    imagePrices?: AdminImagePrice[]
    videoPrices?: { ruleKey: string; unit: 'call' | 'second'; creditPrice: string; priceAdjustment: string }[]
  } = {}

  if (form.mediaType === 'text') {
    priceFields.textPrice = {
      inputPricePerMillion: String(form.textInputPrice).trim() || '0',
      cachedInputPricePerMillion: String(form.textCachedPrice).trim() || '0',
      outputPricePerMillion: String(form.textOutputPrice).trim() || '0',
    }
  } else if (form.mediaType === 'image') {
    priceFields.imagePrices = form.imagePrices.map((row) => ({
      tier: row.tier,
      creditPrice: String(row.creditPrice).trim() || '0',
      priceAdjustment: String(row.priceAdjustment).trim() || '0',
    }))
  } else {
    priceFields.videoPrices = [
      {
        ruleKey: 'default',
        unit: form.videoUnit,
        creditPrice: String(form.videoCreditPrice).trim() || '0',
        priceAdjustment: String(form.videoPriceAdjustment).trim() || '0',
      },
    ]
  }

  return { capabilities, defaults, configuration, priceFields }
}

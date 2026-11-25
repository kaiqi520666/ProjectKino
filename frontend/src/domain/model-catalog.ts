export interface TextModelPriceOut {
  inputPricePerMillion: string
  cachedInputPricePerMillion: string
  outputPricePerMillion: string
}

export interface ImageModelPriceOut {
  tier: 'web' | '1k' | '2k' | '4k'
  creditPrice: string
}

export interface VideoModelPriceOut {
  ruleKey: string
  unit: 'second' | 'call'
  creditPrice: string
}

export interface ModelCatalogItemOut {
  id: string
  mediaType: 'text' | 'image' | 'video'
  category?: string
  displayName: string
  isDefault: boolean
  isDefaultLong?: boolean
  capabilities: Record<string, unknown>
  defaults: Record<string, unknown>
  textPrice?: TextModelPriceOut | null
  imagePrices: ImageModelPriceOut[]
  videoPrices: VideoModelPriceOut[]
}

export interface ModelCatalogOut {
  text: ModelCatalogItemOut[]
  image: ModelCatalogItemOut[]
  video: ModelCatalogItemOut[]
}

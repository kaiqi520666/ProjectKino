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

export type ModelScope = 'canvas' | 'studio'

export function modelMatchesScope(model: Pick<ModelCatalogItemOut, 'capabilities'>, scope: ModelScope): boolean {
  const rawScopes = model.capabilities?.scopes
  if (!Array.isArray(rawScopes) || rawScopes.length === 0) return true
  const normalized = rawScopes.map((item) => String(item).trim().toLowerCase()).filter(Boolean)
  if (!normalized.length) return true
  return normalized.includes(scope)
}

export function filterModelsByScope<T extends Pick<ModelCatalogItemOut, 'capabilities'>>(
  models: readonly T[],
  scope: ModelScope,
): T[] {
  const matched = models.filter((item) => modelMatchesScope(item, scope))
  return matched.length ? matched : [...models]
}

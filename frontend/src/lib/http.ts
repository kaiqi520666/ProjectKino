import axios, { type AxiosRequestConfig } from 'axios'

export const AUTH_TOKEN_STORAGE_KEY = 'framedrama_access_token'

export function encodePathSegment(value: string | number): string {
  return encodeURIComponent(String(value))
}

export function createClientId(): string {
  if (typeof globalThis.crypto?.randomUUID === 'function') {
    return globalThis.crypto.randomUUID()
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`
}

export function createIdempotencyKey(): string {
  return createClientId()
}

export function createActionIdempotencyTracker() {
  const keys = new Map<string, string>()
  return {
    acquire(scopeKey: string): string {
      const existing = keys.get(scopeKey)
      if (existing) return existing
      const next = createIdempotencyKey()
      keys.set(scopeKey, next)
      return next
    },
    release(scopeKey: string): void {
      keys.delete(scopeKey)
    },
    releaseOnError(scopeKey: string, error: unknown): void {
      // Keep the same key on network timeout / 5xx so immediate retries hit the same backend task;
      // release on definitive 4xx validation/balance errors so fixed retries get a fresh key.
      if (axios.isAxiosError(error) && error.response && error.response.status < 500) {
        keys.delete(scopeKey)
      }
    },
    clear(): void {
      keys.clear()
    },
  }
}

export function idempotencyConfig(key?: string): AxiosRequestConfig {
  const cleanKey = (key ?? '').trim() || createIdempotencyKey()
  return {
    headers: {
      'Idempotency-Key': cleanKey,
    },
  }
}

export function readStoredToken(): string | null {
  try {
    return typeof localStorage !== 'undefined' ? localStorage.getItem(AUTH_TOKEN_STORAGE_KEY) : null
  } catch {
    return null
  }
}

export function writeStoredToken(token: string | null): void {
  try {
    if (typeof localStorage === 'undefined') return
    if (token) localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, token)
    else localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY)
  } catch {
    // Ignore storage quota or privacy-mode errors.
  }
}

export interface ApiEnvelope<T> {
  code: string
  message: string
  data: T
}

export const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || '/api/v1').replace(/\/$/u, '')

export const http = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30_000,
  headers: { Accept: 'application/json' },
})

http.interceptors.request.use((config) => {
  const token = readStoredToken()
  if (token) {
    config.headers = config.headers ?? {}
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

const AUTH_EXEMPT_SUFFIXES = ['/auth/login', '/auth/register', '/auth/logout']

export function shouldTriggerUnauthorized(url?: string, skip = false): boolean {
  if (skip) return false
  if (typeof url !== 'string' || !url) return true
  const path = url.split('?')[0] ?? url
  return !AUTH_EXEMPT_SUFFIXES.some((suffix) => path.endsWith(suffix))
}

declare module 'axios' {
  export interface AxiosRequestConfig {
    skipUnauthorizedHandler?: boolean
  }
}

http.interceptors.response.use(
  (response) => response,
  (error) => {
    if (
      axios.isAxiosError(error)
      && error.response?.status === 401
      && shouldTriggerUnauthorized(error.config?.url, error.config?.skipUnauthorizedHandler)
    ) {
      unauthorizedHandler?.()
    }
    return Promise.reject(error)
  },
)

export function unwrap<T>(request: Promise<{ data: ApiEnvelope<T> }>): Promise<T> {
  return request.then((response) => response.data.data)
}

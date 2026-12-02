import axios from 'axios'
import { acceptHMRUpdate, defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { http, readStoredToken, unwrap, writeStoredToken } from '@/lib/http'

export interface AuthUser {
  id: number
  email: string
  nickname: string
  role: 'user' | 'operator' | 'admin'
  balance: string
  frozen: string
  usageMultiplier: string
}

export interface AuthSessionResponse {
  accessToken: string
  tokenType: string
  expiresIn: number
  user: AuthUser
}

export interface CreditBalanceResponse {
  balance: string
  frozen: string
  usageMultiplier: string
  redeemPurchaseUrl?: string
}

export interface AuthOptionsResponse {
  turnstileEnabled: boolean
  turnstileSiteKey: string
}

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(readStoredToken())
  const user = ref<AuthUser | null>(null)
  const redeemPurchaseUrl = ref('')
  const hydrateError = ref('')
  const loading = ref(false)
  let hydratePromise: Promise<AuthUser | null> | null = null

  const isAuthenticated = computed(() => !!token.value && !!user.value)
  const isAdmin = computed(() => user.value?.role === 'admin')
  const isStaff = computed(() => user.value?.role === 'admin' || user.value?.role === 'operator')
  const numericBalance = computed(() => {
    if (!user.value) return null
    const parsed = Number(user.value.balance)
    return Number.isFinite(parsed) ? parsed : 0
  })

  function applySession(session: AuthSessionResponse) {
    token.value = session.accessToken
    user.value = session.user
    hydrateError.value = ''
    writeStoredToken(session.accessToken)
  }

  function clearSession() {
    token.value = null
    user.value = null
    redeemPurchaseUrl.value = ''
    hydrateError.value = ''
    writeStoredToken(null)
  }

  async function hydrate() {
    if (hydratePromise) return hydratePromise
    const currentToken = token.value ?? readStoredToken()
    if (!currentToken) {
      user.value = null
      hydrateError.value = ''
      return null
    }
    token.value = currentToken
    loading.value = true
    hydrateError.value = ''
    hydratePromise = (async () => {
      try {
        const me = await unwrap<AuthUser>(http.get('/users/me', { skipUnauthorizedHandler: true }))
        user.value = me
        hydrateError.value = ''
        return me
      } catch (error) {
        if (axios.isAxiosError(error) && error.response?.status === 401) {
          clearSession()
        } else {
          hydrateError.value = '暂时无法验证登录状态，请稍后重试'
        }
        return null
      } finally {
        loading.value = false
        hydratePromise = null
      }
    })()
    return hydratePromise
  }

  async function fetchAuthOptions(signal?: AbortSignal): Promise<AuthOptionsResponse> {
    return unwrap<AuthOptionsResponse>(
      http.get('/auth/options', { skipUnauthorizedHandler: true, signal }),
    )
  }

  async function register(email: string, password: string, nickname = '', turnstileToken?: string) {
    const session = await unwrap<AuthSessionResponse>(
      http.post('/auth/register', {
        email,
        password,
        nickname,
        ...(turnstileToken ? { turnstileToken } : {}),
      }),
    )
    applySession(session)
    return session.user
  }

  async function login(email: string, password: string, turnstileToken?: string) {
    const session = await unwrap<AuthSessionResponse>(
      http.post('/auth/login', {
        email,
        password,
        ...(turnstileToken ? { turnstileToken } : {}),
      }),
    )
    applySession(session)
    return session.user
  }

  async function logout() {
    try {
      if (token.value) await http.post('/auth/logout')
    } catch {
      // Ignore network errors when revoking session.
    } finally {
      clearSession()
    }
  }

  async function refreshBalance() {
    if (!token.value) return
    try {
      const data = await unwrap<CreditBalanceResponse>(http.get('/credits/balance'))
      redeemPurchaseUrl.value = data.redeemPurchaseUrl ?? ''
      if (user.value) {
        user.value = {
          ...user.value,
          balance: data.balance,
          frozen: data.frozen,
          usageMultiplier: data.usageMultiplier,
        }
      }
    } catch {
      // Keep last known balance on transient network hiccup.
    }
  }

  async function updateProfile(nickname: string) {
    const updated = await unwrap<AuthUser>(http.patch('/users/me', { nickname: nickname.trim() }))
    user.value = updated
    return updated
  }

  async function changePassword(currentPassword: string, newPassword: string) {
    const session = await unwrap<AuthSessionResponse>(
      http.post('/users/me/password', { currentPassword, newPassword }),
    )
    applySession(session)
    return session.user
  }

  return {
    token,
    user,
    redeemPurchaseUrl,
    hydrateError,
    loading,
    isAuthenticated,
    isAdmin,
    isStaff,
    numericBalance,
    hydrate,
    fetchAuthOptions,
    register,
    login,
    logout,
    refreshBalance,
    updateProfile,
    changePassword,
    clearSession,
  }
})

if (import.meta.hot) {
  import.meta.hot.accept(acceptHMRUpdate(useAuthStore, import.meta.hot))
}

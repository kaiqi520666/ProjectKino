import { acceptHMRUpdate, defineStore } from 'pinia'
import { ref } from 'vue'
import { http, unwrap } from '@/lib/http'

export interface PublicCustomerServiceOut {
  qrCodeUrl?: string | null
}

export const useSiteStore = defineStore('site', () => {
  const customerServiceQrUrl = ref<string | null>(null)
  const loaded = ref(false)
  let inflight: Promise<string | null> | null = null

  async function ensureCustomerServiceLoaded(force = false): Promise<string | null> {
    if (loaded.value && !force) return customerServiceQrUrl.value
    if (inflight && !force) return inflight

    const req = unwrap<PublicCustomerServiceOut>(
      http.get('/site/customer-service', { skipUnauthorizedHandler: true }),
    )
      .then((res) => {
        const next = res.qrCodeUrl?.trim() || null
        customerServiceQrUrl.value = next
        loaded.value = true
        return next
      })
      .catch(() => customerServiceQrUrl.value)
      .finally(() => {
        if (inflight === req) inflight = null
      })

    inflight = req
    return req
  }

  function setCustomerServiceQrUrl(url: string | null) {
    customerServiceQrUrl.value = url?.trim() || null
    loaded.value = true
  }

  return {
    customerServiceQrUrl,
    loaded,
    ensureCustomerServiceLoaded,
    setCustomerServiceQrUrl,
  }
})

if (import.meta.hot) {
  import.meta.hot.accept(acceptHMRUpdate(useSiteStore, import.meta.hot))
}

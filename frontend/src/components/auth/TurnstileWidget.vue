<script lang="ts">
interface TurnstileApi {
  render: (container: HTMLElement, options: Record<string, unknown>) => string
  reset: (id: string) => void
  remove: (id: string) => void
}

let scriptPromise: Promise<TurnstileApi> | undefined

function getTurnstileApi(): TurnstileApi | undefined {
  return (window as Window & { turnstile?: TurnstileApi }).turnstile
}

function loadTurnstileScript(): Promise<TurnstileApi> {
  const loaded = getTurnstileApi()
  if (loaded) return Promise.resolve(loaded)
  if (!scriptPromise) {
    scriptPromise = new Promise<TurnstileApi>((resolve, reject) => {
      const script = document.createElement('script')
      const timer = window.setTimeout(fail, 15_000)
      function fail() {
        window.clearTimeout(timer)
        script.remove()
        reject(new Error('Turnstile unavailable'))
      }
      script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
      script.async = true
      script.onload = () => {
        window.clearTimeout(timer)
        const api = getTurnstileApi()
        if (api) resolve(api)
        else fail()
      }
      script.onerror = fail
      document.head.appendChild(script)
    }).catch((err) => {
      scriptPromise = undefined
      throw err
    })
  }
  return scriptPromise
}
</script>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import UiButton from '@/components/ui/UiButton.vue'

const props = defineProps<{
  siteKey: string
  action: 'login' | 'register'
  resetKey: number
}>()

const emit = defineEmits<{
  verified: [token: string]
  expired: []
}>()

const container = ref<HTMLElement>()
const failed = ref(false)
let widgetId: string | undefined
let revision = 0

function invalidate() {
  emit('expired')
}

function markFailed() {
  failed.value = true
  invalidate()
}

function cleanup() {
  revision += 1
  if (widgetId !== undefined) {
    getTurnstileApi()?.remove(widgetId)
  }
  widgetId = undefined
  invalidate()
}

async function renderWidget() {
  cleanup()
  const current = revision
  failed.value = false
  try {
    const api = await loadTurnstileScript()
    if (current !== revision || !container.value) return
    widgetId = api.render(container.value, {
      sitekey: props.siteKey,
      action: props.action,
      theme: 'dark',
      language: 'zh-cn',
      size: container.value.clientWidth < 300 ? 'compact' : 'flexible',
      'response-field': false,
      callback: (token: string) => {
        if (current !== revision) return
        failed.value = false
        emit('verified', token)
      },
      'expired-callback': () => {
        if (current === revision) invalidate()
      },
      'error-callback': () => {
        if (current === revision) markFailed()
      },
      'timeout-callback': () => {
        if (current === revision) invalidate()
      },
    })
  } catch {
    if (current === revision) markFailed()
  }
}

function retry() {
  if (widgetId === undefined) {
    void renderWidget()
    return
  }
  failed.value = false
  invalidate()
  getTurnstileApi()?.reset(widgetId)
}

watch(() => props.resetKey, retry)
watch(() => [props.siteKey, props.action], renderWidget)
onMounted(renderWidget)
onBeforeUnmount(cleanup)
</script>

<template>
  <div class="turnstile-box">
    <div ref="container" />
    <div v-if="failed" class="turnstile-error" role="alert">
      <span>人机验证加载失败，请重试</span>
      <UiButton type="button" variant="ghost" size="sm" @click="retry">重试</UiButton>
    </div>
  </div>
</template>

<style scoped>
.turnstile-box {
  min-height: 65px;
}

.turnstile-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  color: var(--danger, #f87171);
  font-size: 13px;
}
</style>

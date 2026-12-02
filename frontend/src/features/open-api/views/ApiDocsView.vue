<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  Activity,
  AlertCircle,
  Check,
  Copy,
  FileText,
  KeyRound,
  Link2,
} from 'lucide-vue-next'
import SiteFooter from '@/components/site/SiteFooter.vue'
import SiteHeader from '@/components/site/SiteHeader.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable from '@/components/ui/UiDataTable.vue'
import { extractErrorMessage } from '@/lib/format'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { fetchPublicApiCatalog, type PublicApiCatalogOut, type PublicApiModelItem } from '../api'
import ApiDocsMediaSections from '../components/ApiDocsMediaSections.vue'
import ApiDocsModelCatalog from '../components/ApiDocsModelCatalog.vue'
import { buildApiDocsMarkdown, DEFAULT_PUBLIC_API_LIMITS } from '../docs-markdown'
import { API_DOCS_SECTIONS, ENDPOINT_COLUMNS, ENDPOINT_ROWS } from '../docs-spec'
import './api-docs.css'

const router = useRouter()
const auth = useAuthStore()
const ui = useUiStore()

const loading = ref(false)
const loadError = ref('')
const catalog = ref<PublicApiCatalogOut | null>(null)
const copiedKey = ref('')
let copyTimer: ReturnType<typeof setTimeout> | null = null

const baseUrl = computed(() => {
  if (typeof window === 'undefined' || !window.location?.origin) {
    return 'https://framedrama.nodepass.net/v1'
  }
  return `${window.location.origin}/v1`
})

const limits = computed(() => catalog.value?.limits ?? DEFAULT_PUBLIC_API_LIMITS)
const imageModels = computed<PublicApiModelItem[]>(() => catalog.value?.image ?? [])
const videoModels = computed<PublicApiModelItem[]>(() => catalog.value?.video ?? [])

const defaultImageModelId = computed(
  () => imageModels.value.find((m) => m.isDefault)?.id ?? imageModels.value[0]?.id ?? 'gpt-image-2',
)
const defaultVideoModelId = computed(
  () => videoModels.value.find((m) => m.isDefault)?.id ?? videoModels.value[0]?.id ?? 'cc-sd2-fast-720',
)

async function loadCatalog() {
  loading.value = true
  loadError.value = ''
  try {
    catalog.value = await fetchPublicApiCatalog()
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载实时模型列表失败')
  } finally {
    loading.value = false
  }
}

async function copyText(key: string, text: string, successLabel: string) {
  try {
    await navigator.clipboard.writeText(text)
    copiedKey.value = key
    if (copyTimer) clearTimeout(copyTimer)
    copyTimer = setTimeout(() => {
      copiedKey.value = ''
    }, 1800)
    ui.notify(successLabel, 'success')
  } catch {
    ui.notify('复制失败，请检查浏览器剪贴板权限', 'error')
  }
}

async function copyFullMarkdown() {
  const md = buildApiDocsMarkdown(baseUrl.value, catalog.value)
  await copyText('full-md', md, '已复制完整 Markdown 对接文档')
}

async function openAccount(mode: 'login' | 'register' = 'register') {
  if (auth.isAuthenticated || (auth.token && (await auth.hydrate()))) {
    await router.push('/api-keys')
    return
  }
  await router.push({
    path: '/login',
    query: { next: '/api-keys', mode },
  })
}

onMounted(() => {
  if (auth.token && !auth.user) void auth.hydrate()
  void loadCatalog()
})

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})
</script>

<template>
  <div id="top" class="api-docs-page">
    <SiteHeader @account="openAccount" />

    <main class="api-docs-main site-container">
      <header class="api-docs-hero">
        <div class="api-docs-hero-copy">
          <div class="api-docs-hero-badges">
            <UiBadge tone="gold" pill>OpenAI 兼容协议</UiBadge>
            <UiBadge tone="info" pill>异步轮询</UiBadge>
            <UiBadge tone="neutral" pill>OSS 保留 {{ limits.mediaRetentionHours }} 小时</UiBadge>
          </div>
          <h1>开放 API 对接文档</h1>
          <div class="api-docs-baseurl">
            <span class="api-docs-baseurl-label">Base URL</span>
            <code>{{ baseUrl }}</code>
            <UiButton
              variant="ghost"
              size="xs"
              @click="copyText('base-url', baseUrl, '已复制 Base URL')"
            >
              <template #leading>
                <Check v-if="copiedKey === 'base-url'" :size="13" />
                <Copy v-else :size="13" />
              </template>
              {{ copiedKey === 'base-url' ? '已复制' : '复制' }}
            </UiButton>
          </div>
        </div>

        <div class="api-docs-hero-actions">
          <UiButton variant="primary" size="sm" @click="copyFullMarkdown">
            <template #leading>
              <Check v-if="copiedKey === 'full-md'" :size="15" />
              <FileText v-else :size="15" />
            </template>
            {{ copiedKey === 'full-md' ? '已复制 Markdown' : '复制为 Markdown' }}
          </UiButton>
        </div>
      </header>

      <div class="api-docs-layout">
        <aside class="api-docs-toc" aria-label="文档目录">
          <nav>
            <a v-for="sec in API_DOCS_SECTIONS" :key="sec.id" :href="`#${sec.id}`">
              <span class="api-docs-toc-num">{{ sec.num }}.</span>
              <span>{{ sec.label }}</span>
            </a>
          </nav>
        </aside>

        <div class="api-docs-content">
          <section id="overview" class="api-docs-section">
            <h2>1. 基础规范与限制</h2>

            <div class="api-spec-metrics">
              <div class="api-spec-metric">
                <span class="api-spec-metric-label">建议轮询间隔</span>
                <strong class="api-spec-metric-value">
                  {{ limits.imagePollIntervalSeconds }}s
                  <span class="api-spec-metric-slash">/</span>
                  {{ limits.videoPollIntervalSeconds }}s
                </strong>
                <span class="api-spec-metric-sub">
                  图片 {{ limits.imagePollIntervalSeconds }} 秒 · 视频 {{ limits.videoPollIntervalSeconds }} 秒
                </span>
              </div>
              <div class="api-spec-metric">
                <span class="api-spec-metric-label">产物留存时长</span>
                <strong class="api-spec-metric-value">{{ limits.mediaRetentionHours }} 小时</strong>
                <span class="api-spec-metric-sub">OSS 到期自动清理，请及时转存</span>
              </div>
              <div class="api-spec-metric">
                <span class="api-spec-metric-label">单用户在途并发</span>
                <strong class="api-spec-metric-value">
                  {{ limits.maxInflightImages }}
                  <span class="api-spec-metric-slash">/</span>
                  {{ limits.maxInflightVideos }}
                </strong>
                <span class="api-spec-metric-sub">
                  图片 {{ limits.maxInflightImages }} 个 · 视频 {{ limits.maxInflightVideos }} 个
                </span>
              </div>
              <div class="api-spec-metric">
                <span class="api-spec-metric-label">单密钥限频</span>
                <strong class="api-spec-metric-value">
                  {{ limits.submitRpmLimit }}
                  <span class="api-spec-metric-slash">/</span>
                  {{ limits.pollRpmLimit }}
                </strong>
                <span class="api-spec-metric-sub">
                  提交 {{ limits.submitRpmLimit }} · 轮询 {{ limits.pollRpmLimit }} 次/分
                </span>
              </div>
            </div>

            <div class="api-spec-list">
              <div class="api-spec-row">
                <div class="api-spec-key">
                  <KeyRound :size="14" aria-hidden="true" />
                  <span>鉴权与计费</span>
                </div>
                <div class="api-spec-val">
                  <p>
                    请求头携带 <code>Authorization: Bearer sk-fd-...</code>，提交接口支持可选
                    <code>Idempotency-Key</code>（≤ 128 字符）防重试重复扣费。
                  </p>
                  <p>共用账户积分余额与计费倍率；提交预冻结，成功结算，明确失败自动退还。</p>
                </div>
              </div>

              <div class="api-spec-row">
                <div class="api-spec-key">
                  <Link2 :size="14" aria-hidden="true" />
                  <span>参考素材与留存</span>
                </div>
                <div class="api-spec-val">
                  <p>
                    参考图、参考视频与参考音频统一通过公网 <code>http://</code> / <code>https://</code>
                    URL 直接传入，可直接复用自有对象存储或 CDN 链接，无需中转上传（不支持内网或本地地址）。
                  </p>
                  <p>
                    生成的图片与视频暂存于 OSS，<strong>保留 {{ limits.mediaRetentionHours }} 小时</strong>后自动清理，请及时下载转存。
                  </p>
                </div>
              </div>

              <div class="api-spec-row">
                <div class="api-spec-key">
                  <Activity :size="14" aria-hidden="true" />
                  <span>任务状态流转</span>
                </div>
                <div class="api-spec-val">
                  <p>
                    任务状态按 <code>queued</code> → <code>in_progress</code> → <code>completed</code> / <code>failed</code> 流转。
                  </p>
                  <p>
                    上游超时进入核对时返回 <code>status: "failed"</code> 及 <code>error.code: "pending_manual_review"</code>，核实未生成后自动退回冻结积分。
                  </p>
                </div>
              </div>

              <div class="api-spec-row">
                <div class="api-spec-key">
                  <AlertCircle :size="14" aria-hidden="true" />
                  <span>错误响应结构</span>
                </div>
                <div class="api-spec-val">
                  <p>
                    异常统一返回 OpenAI 风格 JSON：<code>{"error": {"message", "type", "param", "code"}}</code>，触发并发或限频返回 HTTP <code>429</code>。
                  </p>
                </div>
              </div>
            </div>
          </section>

          <section id="endpoints" class="api-docs-section">
            <h2>2. 接口清单</h2>
            <UiDataTable
              :columns="ENDPOINT_COLUMNS"
              :rows="ENDPOINT_ROWS"
              row-key="path"
              compact
            >
              <template #cell-method="{ row }">
                <UiBadge :tone="row.method === 'POST' ? 'gold' : 'info'">{{ row.method }}</UiBadge>
              </template>
              <template #cell-path="{ row }">
                <code class="api-docs-mono">{{ row.path }}</code>
              </template>
            </UiDataTable>
          </section>

          <ApiDocsMediaSections
            :base-url="baseUrl"
            :limits="limits"
            :default-image-model-id="defaultImageModelId"
            :default-video-model-id="defaultVideoModelId"
            :copied-key="copiedKey"
            @copy="copyText"
          />

          <ApiDocsModelCatalog
            :image-models="imageModels"
            :video-models="videoModels"
            :loading="loading"
            :load-error="loadError"
            :copied-key="copiedKey"
            @refresh="loadCatalog"
            @copy="copyText"
          />
        </div>
      </div>
    </main>

    <SiteFooter />
  </div>
</template>

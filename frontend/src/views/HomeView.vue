<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Check,
  Clapperboard,
  Code2,
  Copy,
  Film,
  Image as ImageIcon,
  Layers3,
  Network,
  Play,
  ShieldCheck,
  Sparkles,
  Video,
} from 'lucide-vue-next'
import SiteFooter from '@/components/site/SiteFooter.vue'
import SiteHeader from '@/components/site/SiteHeader.vue'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiTabs from '@/components/ui/UiTabs.vue'
import VideoPreview from '@/components/ui/VideoPreview.vue'
import {
  MODEL_MATRIX,
  OPEN_API_SNIPPET,
  STYLE_SAMPLES,
  WORKFLOW_PIPELINE,
  YUYE_SHOWCASE,
} from '@/features/home/home-showcase-data'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import '@/styles/home.css'

const router = useRouter()
const auth = useAuthStore()
const ui = useUiStore()

const heroVideoReady = ref(false)
const allowHeroVideo = ref(false)
const videoModalOpen = ref(false)
const assetTab = ref('bridge')
const engineTab = ref('studio')
const copiedApi = ref(false)

const assetTabs = [
  { value: 'bridge', label: '暴雨古石桥 · 4 视角', count: 4 },
  { value: 'temple', label: '烛火荒庙 · 4 视角', count: 4 },
  { value: 'cast', label: '角色与道具定妆', count: 4 },
]

const engineTabs = [
  { value: 'studio', label: 'AI 短剧工坊' },
  { value: 'canvas', label: '自由节点画布' },
  { value: 'api', label: '开放 API' },
]

const activeAssetItems = computed(() => {
  if (assetTab.value === 'temple') return YUYE_SHOWCASE.templeViews
  if (assetTab.value === 'cast') return YUYE_SHOWCASE.castAndProps
  return YUYE_SHOWCASE.bridgeViews
})

const activeAssetPreviewList = computed(() =>
  activeAssetItems.value.map((item) => ({
    src: item.src,
    title: `${item.sublabel} · ${item.label}`,
    downloadName: `${YUYE_SHOWCASE.title}_${item.sublabel}_${item.label}`,
  })),
)

const stylePreviewList = computed(() =>
  STYLE_SAMPLES.map((item) => ({
    src: item.src,
    title: `${item.title} · ${item.category}`,
    downloadName: `${item.title}_${item.category}`,
  })),
)

const videoModels = computed(() => MODEL_MATRIX.filter((item) => item.kind === 'video'))
const imageModels = computed(() => MODEL_MATRIX.filter((item) => item.kind === 'image'))

onMounted(() => {
  if (auth.token && !auth.user) void auth.hydrate()
  if (typeof window !== 'undefined') {
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
    const wide = window.matchMedia?.('(min-width: 769px)').matches ?? true
    allowHeroVideo.value = !reduced && wide
  }
})

async function openAccount(mode: 'login' | 'register' = 'register') {
  if (auth.isAuthenticated || (auth.token && (await auth.hydrate()))) {
    await router.push('/workspace')
    return
  }
  await router.push({
    path: '/login',
    query: { next: '/workspace', source: mode === 'login' ? 'header_login' : 'start_creating' },
  })
}

async function copyApiSnippet() {
  try {
    await navigator.clipboard.writeText(OPEN_API_SNIPPET)
    copiedApi.value = true
    ui.notify('示例代码已复制', 'success')
    window.setTimeout(() => {
      copiedApi.value = false
    }, 1800)
  } catch {
    ui.notify('无法访问剪贴板', 'error')
  }
}
</script>

<template>
  <div id="top" class="home-page">
    <a class="home-skip-link" href="#home-content">跳到主要内容</a>
    <SiteHeader @account="openAccount" />

    <main id="home-content">
      <!-- 1. Hero -->
      <section class="home-hero" aria-labelledby="home-title">
        <picture class="home-hero-picture">
          <source media="(max-width: 640px)" srcset="/images/home/hero-mobile.webp" />
          <img
            src="/images/home/hero-desktop.webp"
            alt="古风武侠暮色古城背景"
            width="1920"
            height="1080"
            fetchpriority="high"
          />
        </picture>
        <video
          v-if="allowHeroVideo"
          class="home-hero-video"
          :class="{ 'is-ready': heroVideoReady }"
          :src="YUYE_SHOWCASE.heroLoopUrl"
          :poster="YUYE_SHOWCASE.coverUrl"
          autoplay
          muted
          loop
          playsinline
          preload="metadata"
          aria-hidden="true"
          @canplay="heroVideoReady = true"
        />

        <div class="home-container home-hero-content">
          <p class="home-eyebrow"><Sparkles :size="15" aria-hidden="true" />AI 短剧工坊 · 多模态画布 · 开放 API</p>
          <h1 id="home-title">有嘉<span class="home-title-sub">短剧</span><span class="home-title-en">YOUJIA</span></h1>
          <p class="home-hero-tagline">一句话到成片，把故事直接拍出来。</p>
          <p class="home-hero-description">
            剧本拆集、角色定妆、场景四视角、连续分镜到整集合成；<br />
            同时内置自由节点画布与 OpenAI 兼容开放 API。
          </p>
          <div class="home-hero-actions">
            <UiButton variant="primary" size="lg" @click="openAccount()">
              开始创作<template #trailing><ArrowUpRight :size="18" aria-hidden="true" /></template>
            </UiButton>
            <UiButton variant="secondary" size="lg" @click="videoModalOpen = true">
              <template #leading><Play :size="16" aria-hidden="true" /></template>
              观看 60s 成片
            </UiButton>
          </div>
          <div class="home-hero-disciplines">
            <span><Clapperboard :size="15" aria-hidden="true" />剧本→成片一站式</span>
            <span><Layers3 :size="15" aria-hidden="true" />四视角与多图锁一致性</span>
            <span><Video :size="15" aria-hidden="true" />4K / 45s 长镜头模型聚合</span>
          </div>
        </div>
        <button type="button" class="home-hero-reel-pill" @click="videoModalOpen = true">
          <Play :size="12" aria-hidden="true" />
          <span>实拍样片 · 《{{ YUYE_SHOWCASE.title }}》60s</span>
        </button>
      </section>

      <!-- 2. Aggregated Model Matrix -->
      <section class="home-models-strip" aria-label="聚合旗舰模型">
        <div class="home-container home-models-inner">
          <div class="home-models-groups">
            <div class="home-models-group">
              <span class="home-models-group-label"><Film :size="13" aria-hidden="true" />视频模型</span>
              <div class="home-models-badges">
                <span v-for="item in videoModels" :key="item.name" class="home-model-chip">
                  <strong>{{ item.name }}</strong>
                  <small>{{ item.spec }}</small>
                </span>
              </div>
            </div>
            <div class="home-models-group">
              <span class="home-models-group-label"><ImageIcon :size="13" aria-hidden="true" />图像模型</span>
              <div class="home-models-badges">
                <span v-for="item in imageModels" :key="item.name" class="home-model-chip">
                  <strong>{{ item.name }}</strong>
                  <small>{{ item.spec }}</small>
                </span>
              </div>
            </div>
          </div>
          <RouterLink to="/api-docs" class="home-text-link">
            模型与 API<ArrowRight :size="15" aria-hidden="true" />
          </RouterLink>
        </div>
      </section>

      <!-- 3. Featured Real Production Case -->
      <section id="showcase" class="home-section home-showcase" aria-labelledby="showcase-title">
        <div class="home-container">
          <div class="home-section-heading">
            <div>
              <p class="home-eyebrow">全流程真实成片案例</p>
              <h2 id="showcase-title">《{{ YUYE_SHOWCASE.title }}》<span>从剧本定妆到 60 秒整集成片。</span></h2>
            </div>
            <div class="home-showcase-specs">
              <UiBadge v-for="spec in YUYE_SHOWCASE.specs" :key="spec" tone="gold">{{ spec }}</UiBadge>
            </div>
          </div>

          <div class="home-case-grid">
            <div class="home-case-player-col">
              <button
                type="button"
                class="home-case-poster"
                aria-label="播放《雨夜旧剑》60秒完整成片"
                @click="videoModalOpen = true"
              >
                <img
                  :src="YUYE_SHOWCASE.coverUrl"
                  alt="雨夜旧剑电影封面海报"
                  width="1280"
                  height="720"
                  loading="lazy"
                  decoding="async"
                />
                <span class="home-case-play-ring" aria-hidden="true">
                  <Play :size="26" />
                </span>
                <span class="home-case-poster-meta">
                  <strong>{{ YUYE_SHOWCASE.title }} · {{ YUYE_SHOWCASE.episodeTitle }}</strong>
                  <span>{{ YUYE_SHOWCASE.durationLabel }} · 1080p 成片</span>
                </span>
              </button>

              <div class="home-case-prompt-card">
                <div class="home-case-prompt-head">
                  <span>多模态连续分镜引用实录（片段 1 · 30s）</span>
                  <UiBadge tone="neutral">自动绑定参考图</UiBadge>
                </div>
                <div class="home-case-token-row">
                  <span v-for="token in YUYE_SHOWCASE.promptTokens" :key="token.key" class="home-prompt-token">
                    <code>{{ token.key }}</code>
                    <span>{{ token.label }}</span>
                  </span>
                </div>
              </div>
            </div>

            <div class="home-case-assets-col">
              <UiTabs v-model="assetTab" label="案例资产拆解" :tabs="assetTabs" variant="segment">
                <template v-for="tab in assetTabs" :key="tab.value" #[tab.value]>
                  <div class="home-case-asset-grid">
                    <ImagePreview
                      v-for="item in activeAssetItems"
                      :key="item.id"
                      :src="item.src"
                      :title="`${item.sublabel} · ${item.label}`"
                      :download-name="`${YUYE_SHOWCASE.title}_${item.sublabel}_${item.label}`"
                      :items="activeAssetPreviewList"
                      :collectable="false"
                    >
                      <template #trigger>
                        <button
                          type="button"
                          class="home-case-asset-tile"
                          :class="{ 'is-contain': assetTab === 'cast' }"
                          :aria-label="`查看大图 ${item.sublabel} ${item.label}`"
                        >
                          <img :src="item.src" :alt="item.alt" loading="lazy" decoding="async" />
                          <span class="home-case-asset-caption">
                            <strong>{{ item.label }}</strong>
                            <small>{{ item.sublabel }}</small>
                          </span>
                        </button>
                      </template>
                    </ImagePreview>
                  </div>
                </template>
              </UiTabs>
            </div>
          </div>

          <div class="home-style-strip" aria-label="多题材视觉样片">
            <div class="home-style-strip-head">
              <h3>支持多题材视觉风格</h3>
              <span>点击任意样片查看大图</span>
            </div>
            <div class="home-style-grid">
              <ImagePreview
                v-for="sample in STYLE_SAMPLES"
                :key="sample.id"
                :src="sample.src"
                :title="`${sample.title} · ${sample.category}`"
                :download-name="`${sample.title}_${sample.category}`"
                :items="stylePreviewList"
                :collectable="false"
              >
                <template #trigger>
                  <button type="button" class="home-style-card" :aria-label="`查看样片 ${sample.title}`">
                    <img :src="sample.src" :alt="sample.alt" loading="lazy" decoding="async" />
                    <span class="home-style-card-meta">
                      <small>{{ sample.category }}</small>
                      <strong>{{ sample.title }}</strong>
                    </span>
                  </button>
                </template>
              </ImagePreview>
            </div>
          </div>
        </div>
      </section>

      <!-- 4. Three Core Engines -->
      <section id="modes" class="home-section home-modes" aria-labelledby="modes-title">
        <div class="home-container">
          <div class="home-section-heading">
            <div>
              <p class="home-eyebrow">三大核心引擎</p>
              <h2 id="modes-title">短剧流水线、自由画布与开放 API<span>一体协同。</span></h2>
            </div>
          </div>

          <UiTabs v-model="engineTab" label="核心创作引擎" :tabs="engineTabs" variant="segment">
            <template #studio>
              <div class="home-engine-panel">
                <div class="home-engine-copy">
                  <span class="home-engine-kicker"><Clapperboard :size="16" aria-hidden="true" />AI 短剧工坊</span>
                  <h3>专为连续叙事打磨的工业级短剧工作台</h3>
                  <ul class="home-engine-list">
                    <li><Check :size="15" aria-hidden="true" />结构化剧本与自动分集，支持自定义单集时长与片段上限（15s / 30s）</li>
                    <li><Check :size="15" aria-hidden="true" />自动提取角色、场景、道具，一键拆分场景四视角锁死空间结构</li>
                    <li><Check :size="15" aria-hidden="true" />分镜自动绑定人物/场景参考图与上段尾帧，多模型批量并发出视频</li>
                    <li><Check :size="15" aria-hidden="true" />云端自动合成整集 MP4，支持任意单片段重绘替换与历史版本切换</li>
                  </ul>
                  <div class="home-engine-actions">
                    <UiButton variant="primary" @click="openAccount()">
                      创建短剧项目<template #trailing><ArrowUpRight :size="16" aria-hidden="true" /></template>
                    </UiButton>
                  </div>
                </div>
                <div class="home-engine-visual home-mock-studio" aria-hidden="true">
                  <div class="home-mock-bar">
                    <span class="home-mock-dots"><i /><i /><i /></span>
                    <strong>雨夜旧剑 · 第 1 集 分镜工作台</strong>
                    <UiBadge tone="success">2/2 片段已成片</UiBadge>
                  </div>
                  <div class="home-mock-studio-body">
                    <div class="home-mock-refs">
                      <div class="home-mock-ref"><img :src="YUYE_SHOWCASE.castAndProps[0]!.src" alt="" /><span>@[图片1] 沈孤舟</span></div>
                      <div class="home-mock-ref"><img :src="YUYE_SHOWCASE.castAndProps[1]!.src" alt="" /><span>@[图片2] 影七</span></div>
                      <div class="home-mock-ref"><img :src="YUYE_SHOWCASE.bridgeViews[0]!.src" alt="" /><span>@[图片3] 石桥主视角</span></div>
                      <div class="home-mock-ref"><img :src="YUYE_SHOWCASE.bridgeViews[1]!.src" alt="" /><span>@[图片4] 石桥反打</span></div>
                    </div>
                    <div class="home-mock-timeline">
                      <div class="home-mock-clip is-active">
                        <img :src="YUYE_SHOWCASE.bridgeViews[0]!.src" alt="" />
                        <div>
                          <strong>片段 01 · 30s</strong>
                          <small>Seedance 2.5 1080p · 暴雨古石桥对峙</small>
                        </div>
                      </div>
                      <div class="home-mock-clip">
                        <img :src="YUYE_SHOWCASE.templeViews[0]!.src" alt="" />
                        <div>
                          <strong>片段 02 · 30s</strong>
                          <small>Seedance 2.5 1080p · 烛火荒庙终局</small>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </template>

            <template #canvas>
              <div class="home-engine-panel">
                <div class="home-engine-copy">
                  <span class="home-engine-kicker"><Network :size="16" aria-hidden="true" />自由节点画布</span>
                  <h3>图 / 视 / 音 / 文自由连线，短剧之外同样胜任商拍与海报</h3>
                  <ul class="home-engine-list">
                    <li><Check :size="15" aria-hidden="true" />无限缩放画布，支持分组整理、多参考图连线与自定义引用顺序</li>
                    <li><Check :size="15" aria-hidden="true" />单节点自由切换 Nano Banana 3、GPT Image 2.6、HappyWan、Seedance 2.5 等模型</li>
                    <li><Check :size="15" aria-hidden="true" />每次重绘自动保留历史结果，随时对比回退，一键收藏至个人素材库</li>
                    <li><Check :size="15" aria-hidden="true" />支持电商商品精修、海报延展、镜头试验、MV 与广告分镜制作</li>
                  </ul>
                  <div class="home-engine-actions">
                    <UiButton variant="primary" @click="openAccount()">
                      打开自由画布<template #trailing><ArrowUpRight :size="16" aria-hidden="true" /></template>
                    </UiButton>
                  </div>
                </div>
                <div class="home-engine-visual home-mock-canvas" aria-hidden="true">
                  <div class="home-mock-bar">
                    <span class="home-mock-dots"><i /><i /><i /></span>
                    <strong>多模态节点连线画布</strong>
                    <UiBadge tone="gold">亮 / 暗主题自适应</UiBadge>
                  </div>
                  <div class="home-mock-graph">
                    <div class="home-mock-node">
                      <span class="home-mock-node-tag">参考资产</span>
                      <img :src="YUYE_SHOWCASE.bridgeViews[0]!.src" alt="" />
                      <strong>场景主图 · 暴雨古石桥</strong>
                    </div>
                    <span class="home-mock-wire" />
                    <div class="home-mock-node is-accent">
                      <span class="home-mock-node-tag">Nano Banana 3 · 4K</span>
                      <img :src="YUYE_SHOWCASE.coverUrl" alt="" />
                      <strong>海报视觉精修 · 16:9</strong>
                    </div>
                    <span class="home-mock-wire" />
                    <div class="home-mock-node">
                      <span class="home-mock-node-tag">Seedance 2.5 · 30s</span>
                      <img :src="YUYE_SHOWCASE.templeViews[0]!.src" alt="" />
                      <strong>图生视频 · 1080p 成片</strong>
                    </div>
                  </div>
                </div>
              </div>
            </template>

            <template #api>
              <div class="home-engine-panel">
                <div class="home-engine-copy">
                  <span class="home-engine-kicker"><Code2 :size="16" aria-hidden="true" />开放 API 接入</span>
                  <h3>一套 OpenAI 兼容协议，直接调用全站图片与视频旗舰模型</h3>
                  <ul class="home-engine-list">
                    <li><Check :size="15" aria-hidden="true" />标准异步接口 <code>/v1/images/generations</code> 与 <code>/v1/videos</code></li>
                    <li><Check :size="15" aria-hidden="true" />参考图、参考视频、参考音频直接传公网 URL，无需中转上传</li>
                    <li><Check :size="15" aria-hidden="true" />原生支持 <code>Idempotency-Key</code> 幂等防重，失败自动退还冻结积分</li>
                    <li><Check :size="15" aria-hidden="true" />与工作台共享账户积分余额，后台可创建与管理多枚 API 密钥</li>
                  </ul>
                  <div class="home-engine-actions">
                    <UiButton to="/api-docs" variant="primary">
                      <template #leading><BookOpen :size="16" aria-hidden="true" /></template>
                      查看完整 API 文档
                    </UiButton>
                  </div>
                </div>
                <div class="home-engine-visual home-mock-code">
                  <div class="home-mock-bar">
                    <span class="home-mock-dots"><i /><i /><i /></span>
                    <strong>Python · 异步视频生成示例</strong>
                    <button type="button" class="home-code-copy" @click="copyApiSnippet">
                      <Check v-if="copiedApi" :size="13" aria-hidden="true" />
                      <Copy v-else :size="13" aria-hidden="true" />
                      <span>{{ copiedApi ? '已复制' : '复制' }}</span>
                    </button>
                  </div>
                  <pre class="home-code-pre"><code>{{ OPEN_API_SNIPPET }}</code></pre>
                </div>
              </div>
            </template>
          </UiTabs>
        </div>
      </section>

      <!-- 5. 4-Step Industrial Workflow -->
      <section id="workflow" class="home-section home-workflow" aria-labelledby="workflow-title">
        <div class="home-container">
          <div class="home-section-heading">
            <div>
              <p class="home-eyebrow">短剧生产流水线</p>
              <h2 id="workflow-title">四步闭环，<span>从灵感到可交付高清成片。</span></h2>
            </div>
            <button type="button" class="home-text-link" @click="videoModalOpen = true">
              观看成片效果<ArrowRight :size="16" aria-hidden="true" />
            </button>
          </div>
          <ol class="home-pipeline-grid">
            <li v-for="step in WORKFLOW_PIPELINE" :key="step.number" class="home-pipeline-card">
              <div class="home-pipeline-head">
                <span class="home-pipeline-num">{{ step.number }}</span>
                <span class="home-pipeline-tag">{{ step.tag }}</span>
              </div>
              <h3>{{ step.title }}</h3>
              <p>{{ step.summary }}</p>
            </li>
          </ol>
        </div>
      </section>

      <!-- 6. Bottom CTA -->
      <section class="home-start" aria-labelledby="start-title">
        <div class="home-container home-start-inner">
          <div>
            <p class="home-eyebrow"><ShieldCheck :size="15" aria-hidden="true" />透明计费 · 安心创作</p>
            <h2 id="start-title">下一部短剧，<br class="home-mobile-break" />现在开拍。</h2>
            <p class="home-start-trust">按量消耗积分 · 无强制包月 · 生成失败自动退还积分</p>
          </div>
          <div class="home-start-actions">
            <UiButton variant="primary" size="lg" @click="openAccount()">
              立即进入工作台<template #trailing><ArrowUpRight :size="18" aria-hidden="true" /></template>
            </UiButton>
            <UiButton to="/api-docs" variant="secondary" size="lg">
              查看 API 文档
            </UiButton>
          </div>
        </div>
      </section>
    </main>

    <SiteFooter />

    <VideoPreview
      v-model:open="videoModalOpen"
      :src="YUYE_SHOWCASE.videoUrl"
      :poster="YUYE_SHOWCASE.coverUrl"
      :title="`${YUYE_SHOWCASE.title} · ${YUYE_SHOWCASE.episodeTitle}`"
      :download-name="`${YUYE_SHOWCASE.title}_第01集_成片`"
      :collectable="false"
      autoplay
    />
  </div>
</template>

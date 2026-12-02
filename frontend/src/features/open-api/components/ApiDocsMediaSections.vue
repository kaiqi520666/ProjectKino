<script setup lang="ts">
import { computed } from 'vue'
import { Check, Copy } from 'lucide-vue-next'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable from '@/components/ui/UiDataTable.vue'
import type { PublicApiLimits } from '../api'
import {
  buildPythonImageExample,
  buildPythonOverviewExample,
  buildPythonVideoExample,
} from '../docs-markdown'
import {
  buildImageCompleteExampleJson,
  buildImageSubmitExampleJson,
  buildVideoCompleteExampleJson,
  buildVideoSubmitExampleJson,
  IMAGE_PARAM_ROWS,
  PARAM_COLUMNS,
  VIDEO_PARAM_ROWS,
} from '../docs-spec'

const props = defineProps<{
  baseUrl: string
  limits: PublicApiLimits
  defaultImageModelId: string
  defaultVideoModelId: string
  copiedKey: string
}>()

const emit = defineEmits<{
  copy: [key: string, text: string, successLabel: string]
}>()

const pythonOverviewCode = computed(() => buildPythonOverviewExample(props.baseUrl))
const pythonImageCode = computed(() => buildPythonImageExample(props.baseUrl, props.defaultImageModelId))
const pythonVideoCode = computed(() => buildPythonVideoExample(props.baseUrl, props.defaultVideoModelId))

const imageSubmitExampleJson = computed(() =>
  buildImageSubmitExampleJson(props.defaultImageModelId, props.limits),
)
const imageCompleteExampleJson = computed(() =>
  buildImageCompleteExampleJson(props.defaultImageModelId),
)
const videoSubmitExampleJson = computed(() =>
  buildVideoSubmitExampleJson(props.defaultVideoModelId, props.limits),
)
const videoCompleteExampleJson = computed(() =>
  buildVideoCompleteExampleJson(props.defaultVideoModelId),
)
</script>

<template>
  <section id="image-api" class="api-docs-section">
    <h2>3. 图片异步生成与编辑</h2>

    <div class="api-endpoint-flow">
      <div class="api-endpoint-card">
        <div class="api-endpoint-card-head">
          <span class="api-endpoint-step">01 · 提交任务</span>
          <span class="api-endpoint-note">生图 / 图片编辑</span>
        </div>
        <div class="api-endpoint-url-row">
          <span class="api-endpoint-tag">生图</span>
          <UiBadge tone="gold">POST</UiBadge>
          <code class="api-endpoint-url" :title="`${baseUrl}/images/generations`">/v1/images/generations</code>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'ep-img-post', `${baseUrl}/images/generations`, '已复制生图提交地址')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'ep-img-post'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'ep-img-post' ? '已复制' : '复制' }}
          </UiButton>
        </div>
        <div class="api-endpoint-url-row">
          <span class="api-endpoint-tag">编辑</span>
          <UiBadge tone="gold">POST</UiBadge>
          <code class="api-endpoint-url" :title="`${baseUrl}/images/edits`">/v1/images/edits</code>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'ep-img-edit-post', `${baseUrl}/images/edits`, '已复制图片编辑提交地址')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'ep-img-edit-post'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'ep-img-edit-post' ? '已复制' : '复制' }}
          </UiButton>
        </div>
      </div>

      <div class="api-endpoint-card">
        <div class="api-endpoint-card-head">
          <span class="api-endpoint-step">02 · 轮询结果</span>
          <UiBadge tone="info">Retry-After: {{ limits.imagePollIntervalSeconds }}s</UiBadge>
        </div>
        <div class="api-endpoint-url-row">
          <span class="api-endpoint-tag">生图</span>
          <UiBadge tone="info">GET</UiBadge>
          <code class="api-endpoint-url" :title="`${baseUrl}/images/generations/{task_id}`">/v1/images/generations/{task_id}</code>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'ep-img-get', `${baseUrl}/images/generations/{task_id}`, '已复制生图查询地址')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'ep-img-get'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'ep-img-get' ? '已复制' : '复制' }}
          </UiButton>
        </div>
        <div class="api-endpoint-url-row">
          <span class="api-endpoint-tag">编辑</span>
          <UiBadge tone="info">GET</UiBadge>
          <code class="api-endpoint-url" :title="`${baseUrl}/images/edits/{task_id}`">/v1/images/edits/{task_id}</code>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'ep-img-edit-get', `${baseUrl}/images/edits/{task_id}`, '已复制图片编辑查询地址')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'ep-img-edit-get'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'ep-img-edit-get' ? '已复制' : '复制' }}
          </UiButton>
        </div>
      </div>
    </div>

    <div class="api-param-table">
      <UiDataTable
        :columns="PARAM_COLUMNS"
        :rows="IMAGE_PARAM_ROWS"
        row-key="field"
        compact
      >
        <template #cell-field="{ row }">
          <div class="api-param-field">
            <code class="api-docs-mono">{{ row.field }}</code>
            <span v-if="row.alias" class="api-param-alias">兼容 {{ row.alias }}</span>
          </div>
        </template>
        <template #cell-type="{ row }">
          <span class="api-param-type">{{ row.type }}</span>
        </template>
        <template #cell-required="{ row }">
          <UiBadge :tone="row.required ? 'gold' : 'neutral'">
            {{ row.required ? '必填' : '可选' }}
          </UiBadge>
        </template>
        <template #cell-description="{ row }">
          <div class="api-param-desc">
            <span>{{ row.description }}</span>
            <div v-if="row.codes?.length" class="api-param-codes">
              <code v-for="item in row.codes" :key="item">{{ item }}</code>
            </div>
          </div>
        </template>
      </UiDataTable>
    </div>

    <div class="api-docs-two-col">
      <div class="api-docs-code-card">
        <div class="api-docs-code-head">
          <div class="api-docs-code-title">
            <span>提交返回示例</span>
            <UiBadge tone="neutral">200 · queued</UiBadge>
          </div>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'json-img-submit', imageSubmitExampleJson, '已复制提交返回示例')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'json-img-submit'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'json-img-submit' ? '已复制' : '复制' }}
          </UiButton>
        </div>
        <pre><code>{{ imageSubmitExampleJson }}</code></pre>
      </div>
      <div class="api-docs-code-card">
        <div class="api-docs-code-head">
          <div class="api-docs-code-title">
            <span>轮询完成示例</span>
            <UiBadge tone="success">200 · completed</UiBadge>
          </div>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'json-img-done', imageCompleteExampleJson, '已复制轮询完成示例')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'json-img-done'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'json-img-done' ? '已复制' : '复制' }}
          </UiButton>
        </div>
        <pre><code>{{ imageCompleteExampleJson }}</code></pre>
      </div>
    </div>
  </section>

  <section id="video-api" class="api-docs-section">
    <h2>4. 视频异步生成</h2>

    <div class="api-endpoint-flow">
      <div class="api-endpoint-card">
        <div class="api-endpoint-card-head">
          <span class="api-endpoint-step">01 · 提交任务</span>
          <span class="api-endpoint-note">支持图 / 视 / 音多模态参考</span>
        </div>
        <div class="api-endpoint-url-row">
          <UiBadge tone="gold">POST</UiBadge>
          <code class="api-endpoint-url" :title="`${baseUrl}/videos`">/v1/videos</code>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'ep-vid-post', `${baseUrl}/videos`, '已复制生视频提交地址')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'ep-vid-post'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'ep-vid-post' ? '已复制' : '复制' }}
          </UiButton>
        </div>
      </div>

      <div class="api-endpoint-card">
        <div class="api-endpoint-card-head">
          <span class="api-endpoint-step">02 · 轮询结果</span>
          <UiBadge tone="info">Retry-After: {{ limits.videoPollIntervalSeconds }}s</UiBadge>
        </div>
        <div class="api-endpoint-url-row">
          <UiBadge tone="info">GET</UiBadge>
          <code class="api-endpoint-url" :title="`${baseUrl}/videos/{task_id}`">/v1/videos/{task_id}</code>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'ep-vid-get', `${baseUrl}/videos/{task_id}`, '已复制生视频查询地址')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'ep-vid-get'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'ep-vid-get' ? '已复制' : '复制' }}
          </UiButton>
        </div>
      </div>
    </div>

    <div class="api-param-table">
      <UiDataTable
        :columns="PARAM_COLUMNS"
        :rows="VIDEO_PARAM_ROWS"
        row-key="field"
        compact
      >
        <template #cell-field="{ row }">
          <div class="api-param-field">
            <code class="api-docs-mono">{{ row.field }}</code>
            <span v-if="row.alias" class="api-param-alias">兼容 {{ row.alias }}</span>
          </div>
        </template>
        <template #cell-type="{ row }">
          <span class="api-param-type">{{ row.type }}</span>
        </template>
        <template #cell-required="{ row }">
          <UiBadge :tone="row.required ? 'gold' : 'neutral'">
            {{ row.required ? '必填' : '可选' }}
          </UiBadge>
        </template>
        <template #cell-description="{ row }">
          <div class="api-param-desc">
            <span>{{ row.description }}</span>
            <div v-if="row.codes?.length" class="api-param-codes">
              <code v-for="item in row.codes" :key="item">{{ item }}</code>
            </div>
          </div>
        </template>
      </UiDataTable>
    </div>

    <div class="api-docs-two-col">
      <div class="api-docs-code-card">
        <div class="api-docs-code-head">
          <div class="api-docs-code-title">
            <span>提交返回示例</span>
            <UiBadge tone="neutral">200 · queued</UiBadge>
          </div>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'json-vid-submit', videoSubmitExampleJson, '已复制提交返回示例')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'json-vid-submit'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'json-vid-submit' ? '已复制' : '复制' }}
          </UiButton>
        </div>
        <pre><code>{{ videoSubmitExampleJson }}</code></pre>
      </div>
      <div class="api-docs-code-card">
        <div class="api-docs-code-head">
          <div class="api-docs-code-title">
            <span>轮询完成示例</span>
            <UiBadge tone="success">200 · completed</UiBadge>
          </div>
          <UiButton
            variant="ghost"
            size="xs"
            @click="emit('copy', 'json-vid-done', videoCompleteExampleJson, '已复制轮询完成示例')"
          >
            <template #leading>
              <Check v-if="copiedKey === 'json-vid-done'" :size="12" />
              <Copy v-else :size="12" />
            </template>
            {{ copiedKey === 'json-vid-done' ? '已复制' : '复制' }}
          </UiButton>
        </div>
        <pre><code>{{ videoCompleteExampleJson }}</code></pre>
      </div>
    </div>
  </section>

  <section id="python-examples" class="api-docs-section">
    <h2>5. Python 接入示例</h2>

    <div class="api-docs-code-card">
      <div class="api-docs-code-head">
        <span>查询模型与积分余额（Python）</span>
        <UiButton
          variant="ghost"
          size="xs"
          @click="emit('copy', 'py-overview', pythonOverviewCode, '已复制 Python 示例')"
        >
          <template #leading>
            <Check v-if="copiedKey === 'py-overview'" :size="13" />
            <Copy v-else :size="13" />
          </template>
          {{ copiedKey === 'py-overview' ? '已复制' : '复制' }}
        </UiButton>
      </div>
      <pre><code>{{ pythonOverviewCode }}</code></pre>
    </div>

    <div class="api-docs-code-card">
      <div class="api-docs-code-head">
        <span>图片异步生成 + 5 秒轮询（Python）</span>
        <UiButton
          variant="ghost"
          size="xs"
          @click="emit('copy', 'py-image', pythonImageCode, '已复制生图 Python 示例')"
        >
          <template #leading>
            <Check v-if="copiedKey === 'py-image'" :size="13" />
            <Copy v-else :size="13" />
          </template>
          {{ copiedKey === 'py-image' ? '已复制' : '复制' }}
        </UiButton>
      </div>
      <pre><code>{{ pythonImageCode }}</code></pre>
    </div>

    <div class="api-docs-code-card">
      <div class="api-docs-code-head">
        <span>视频异步生成 + 20 秒轮询（Python）</span>
        <UiButton
          variant="ghost"
          size="xs"
          @click="emit('copy', 'py-video', pythonVideoCode, '已复制生视频 Python 示例')"
        >
          <template #leading>
            <Check v-if="copiedKey === 'py-video'" :size="13" />
            <Copy v-else :size="13" />
          </template>
          {{ copiedKey === 'py-video' ? '已复制' : '复制' }}
        </UiButton>
      </div>
      <pre><code>{{ pythonVideoCode }}</code></pre>
    </div>
  </section>
</template>

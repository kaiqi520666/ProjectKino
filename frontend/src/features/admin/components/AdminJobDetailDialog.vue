<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { Check, Copy, Image as ImageIcon, Play } from 'lucide-vue-next'
import UiDialog from '@/components/ui/UiDialog.vue'
import type { AdminJobItem } from '@/features/admin/api'
import {
  formatCredits,
  formatDateTime,
  JOB_STATUS_LABELS,
  JOB_TYPE_LABELS,
  RESERVATION_STATUS_LABELS,
} from '@/features/admin/format'
import { getJobPreviewMedia } from '@/features/admin/useAdminJobs'
import { useUiStore } from '@/stores/ui'

const props = defineProps<{
  job: AdminJobItem | null
}>()

const open = defineModel<boolean>('open', { required: true })

defineEmits<{
  preview: [job: AdminJobItem]
}>()

const ui = useUiStore()
const copiedKey = ref<string | null>(null)
let copyTimer: ReturnType<typeof setTimeout> | null = null

const READABLE_INPUT_FIELDS: ReadonlyArray<{
  key: string
  label: string
  alwaysExtract?: boolean
}> = [
  { key: 'prompt', label: '提示词 (Prompt)', alwaysExtract: true },
  { key: 'text', label: '输入文本' },
  { key: 'feedback', label: '修改意见' },
]

const detailPreviewMedia = computed(() => (props.job ? getJobPreviewMedia(props.job) : null))

const detailInputView = computed(() => {
  const payload = props.job?.inputPayload ?? {}
  const textBlocks: Array<{ key: string; label: string; content: string }> = []
  const extractedKeys = new Set<string>()

  for (const field of READABLE_INPUT_FIELDS) {
    const raw = payload[field.key]
    if (typeof raw !== 'string') continue
    const trimmed = raw.trim()
    if (!trimmed) continue
    if (field.alwaysExtract || raw.includes('\n') || raw.includes('\\n') || raw.length > 80) {
      const normalized = raw.replace(/\r\n/g, '\n').replace(/\\n/g, '\n')
      textBlocks.push({ key: field.key, label: field.label, content: normalized })
      extractedKeys.add(field.key)
    }
  }

  const restPayload: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(payload)) {
    if (!extractedKeys.has(key)) restPayload[key] = value
  }

  return {
    textBlocks,
    restPayload,
    hasRestPayload: Object.keys(restPayload).length > 0,
  }
})

function prettyJson(obj: unknown): string {
  if (obj === null || obj === undefined) return 'null'
  try {
    return JSON.stringify(obj, null, 2)
  } catch {
    return String(obj)
  }
}

function clearCopyTimer() {
  if (copyTimer !== null) {
    clearTimeout(copyTimer)
    copyTimer = null
  }
}

async function copyText(key: string, text: string) {
  if (typeof navigator === 'undefined' || !navigator.clipboard) return
  try {
    await navigator.clipboard.writeText(text)
    copiedKey.value = key
    clearCopyTimer()
    copyTimer = setTimeout(() => {
      copiedKey.value = null
      copyTimer = null
    }, 1800)
  } catch {
    ui.notify('复制失败，请手动选中复制', 'error')
  }
}

onBeforeUnmount(() => {
  clearCopyTimer()
})
</script>

<template>
  <UiDialog
    v-model:open="open"
    size="landscape"
    :title="job ? `任务详情 · ${JOB_TYPE_LABELS[job.jobType] || job.jobType}` : '任务详情'"
    :description="job ? `Job ID: ${job.id}` : ''"
  >
    <template v-if="job">
      <dl class="admin-detail-grid">
        <div class="admin-detail-item">
          <dt>所属用户 / 项目·画布</dt>
          <dd>
            {{ job.userNickname || job.userEmail }}
            <template v-if="job.userNickname && job.userNickname !== job.userEmail">
              ({{ job.userEmail }})
            </template>
            · #{{ job.userId }}
            <template v-if="job.projectName"> · {{ job.projectName }}</template>
            <template v-else-if="job.canvasName"> · 画布：{{ job.canvasName }}</template>
          </dd>
        </div>
        <div class="admin-detail-item">
          <dt>任务类型 / 状态</dt>
          <dd>
            {{ JOB_TYPE_LABELS[job.jobType] || job.jobType }}
            (<span class="admin-mono">{{ job.jobType }}</span>)
            · {{ JOB_STATUS_LABELS[job.status] || job.status }} · {{ job.progress }}%
            <template v-if="job.stepLabel"> · {{ job.stepLabel }}</template>
          </dd>
        </div>
        <div class="admin-detail-item">
          <dt>上游任务 ID</dt>
          <dd class="admin-mono">{{ job.providerTaskId || '-' }}</dd>
        </div>
        <div class="admin-detail-item">
          <dt>预扣单</dt>
          <dd class="admin-mono">
            {{ job.reservationAmount ? `${formatCredits(job.reservationAmount)} 积分 · ${RESERVATION_STATUS_LABELS[job.reservationStatus || ''] || job.reservationStatus}` : '-' }}
          </dd>
        </div>
        <div class="admin-detail-item">
          <dt>创建 / 开始 / 结束时间</dt>
          <dd class="admin-mono">
            {{ formatDateTime(job.createdAt) }} / {{ formatDateTime(job.startedAt) }} / {{ formatDateTime(job.finishedAt) }}
          </dd>
        </div>
        <div class="admin-detail-item">
          <dt>错误信息</dt>
          <dd :style="job.errorMessage ? 'color: var(--color-error)' : ''">
            {{ job.errorCode ? `[${job.errorCode}] ` : '' }}{{ job.errorMessage || '无' }}
          </dd>
        </div>
      </dl>

      <div class="admin-form-stack">
        <div v-if="job.usageSummary">
          <div class="ui-label">用量摘要</div>
          <pre class="admin-json-block">{{ prettyJson(job.usageSummary) }}</pre>
        </div>
        <div v-for="block in detailInputView.textBlocks" :key="block.key">
          <div class="admin-block-head">
            <span class="ui-label">{{ block.label }}</span>
            <button
              type="button"
              class="admin-copy-btn"
              @click="copyText(block.key, block.content)"
            >
              <Check v-if="copiedKey === block.key" :size="12" aria-hidden="true" />
              <Copy v-else :size="12" aria-hidden="true" />
              <span>{{ copiedKey === block.key ? '已复制' : '复制' }}</span>
            </button>
          </div>
          <pre class="admin-prompt-block">{{ block.content }}</pre>
        </div>
        <div v-if="detailInputView.hasRestPayload || !detailInputView.textBlocks.length">
          <div class="admin-block-head">
            <span class="ui-label">{{ detailInputView.textBlocks.length ? '其他输入参数' : '输入参数' }}</span>
            <button
              type="button"
              class="admin-copy-btn"
              @click="copyText('inputPayload', prettyJson(job.inputPayload))"
            >
              <Check v-if="copiedKey === 'inputPayload'" :size="12" aria-hidden="true" />
              <Copy v-else :size="12" aria-hidden="true" />
              <span>{{ copiedKey === 'inputPayload' ? '已复制' : '复制完整 JSON' }}</span>
            </button>
          </div>
          <pre class="admin-json-block">{{ prettyJson(detailInputView.textBlocks.length ? detailInputView.restPayload : job.inputPayload) }}</pre>
        </div>
        <div>
          <div class="admin-block-head">
            <span class="ui-label">执行结果</span>
            <button
              v-if="detailPreviewMedia"
              type="button"
              class="admin-copy-btn admin-copy-btn--gold"
              @click="$emit('preview', job)"
            >
              <Play v-if="detailPreviewMedia.kind === 'video'" :size="12" aria-hidden="true" />
              <ImageIcon v-else :size="12" aria-hidden="true" />
              <span>{{ detailPreviewMedia.kind === 'video' ? '预览视频' : '预览图片' }}</span>
            </button>
          </div>
          <pre class="admin-json-block">{{ prettyJson(job.resultPayload) }}</pre>
        </div>
      </div>
    </template>
  </UiDialog>
</template>

<style scoped>
.admin-block-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.admin-copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border: 1px solid var(--border-control);
  border-radius: 6px;
  background: var(--surface-subtle);
  color: var(--color-muted);
  font-size: 12px;
  cursor: pointer;
  transition: background 0.14s, border-color 0.14s, color 0.14s;
}

.admin-copy-btn:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
  color: var(--color-text);
}

.admin-copy-btn--gold {
  border-color: var(--gold-border);
  background: var(--gold-tint);
  color: var(--color-gold-soft);
}

.admin-copy-btn--gold:hover {
  border-color: var(--gold-border-strong);
  background: var(--gold-tint-strong);
  color: var(--color-gold-soft);
}

.admin-prompt-block {
  margin: 6px 0 0;
  padding: 14px 16px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--color-surface-deep);
  color: var(--color-text);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.75;
  overflow-y: auto;
  max-height: 340px;
  white-space: pre-wrap;
  word-break: break-word;
  user-select: text;
}
</style>

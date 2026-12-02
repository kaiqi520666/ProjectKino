<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Check, Copy, Image as ImageIcon, Play, RefreshCw } from 'lucide-vue-next'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import MediaPlayer from '@/components/ui/MediaPlayer.vue'
import MediaPreviewDialog from '@/components/ui/MediaPreviewDialog.vue'
import UiBadge, { type UiBadgeTone } from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiIconButton from '@/components/ui/UiIconButton.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import { JOB_STATUS_LABELS, RESERVATION_STATUS_LABELS } from '@/domain/labels'
import { extractErrorMessage, formatCredits, formatDateTime } from '@/lib/format'
import { useUiStore } from '@/stores/ui'
import { listApiTasks, type ApiKeyItem, type ApiTaskRecordItem } from '../api'

const props = defineProps<{
  keys: ApiKeyItem[]
  active: boolean
  copiedId: string
}>()

const emit = defineEmits<{
  copy: [key: string, value: string, message: string]
  totalChange: [total: number | undefined]
}>()

const ui = useUiStore()
const loading = ref(false)
const loadedOnce = ref(false)
const tasks = ref<ApiTaskRecordItem[]>([])
const taskTotal = ref(0)
const taskPage = ref(1)
const taskPageSize = ref(20)
const filters = reactive<{
  jobType: 'all' | 'api_image' | 'api_video'
  status: string
  apiKeyId: string
}>({
  jobType: 'all',
  status: 'all',
  apiKeyId: 'all',
})

const imagePreviewOpen = ref(false)
const imagePreviewSrc = ref('')
const imagePreviewTitle = ref('')
const videoPreviewOpen = ref(false)
const videoPreviewSrc = ref('')
const videoPreviewTitle = ref('')

const taskColumns: DataTableColumn[] = [
  { key: 'taskId', label: '任务 ID', width: '170px' },
  { key: 'model', label: '类型 / 模型', width: '220px' },
  { key: 'apiKeyName', label: '密钥', width: '120px' },
  { key: 'status', label: '状态', width: '180px' },
  { key: 'credits', label: '积分', width: '130px', align: 'right' },
  { key: 'media', label: '产物（24h）', width: '176px' },
  { key: 'createdAt', label: '提交时间', width: '160px' },
]

const taskTypeOptions = [
  { value: 'all', label: '全部类型' },
  { value: 'api_image', label: 'API 生图' },
  { value: 'api_video', label: 'API 生视频' },
]

const taskStatusOptions = [
  { value: 'all', label: '全部状态' },
  { value: 'queued', label: '排队中' },
  { value: 'running', label: '执行中' },
  { value: 'polling', label: '轮询中' },
  { value: 'succeeded', label: '成功' },
  { value: 'failed', label: '失败' },
  { value: 'review', label: '待核对' },
]

const keyFilterOptions = computed(() => [
  { value: 'all', label: '全部密钥' },
  ...props.keys.map((item) => ({ value: item.id, label: item.name })),
])

watch(
  () => props.keys,
  (nextKeys) => {
    if (filters.apiKeyId !== 'all' && !nextKeys.some((item) => item.id === filters.apiKeyId)) {
      filters.apiKeyId = 'all'
    }
  },
)

watch(
  () => props.active,
  (isActive) => {
    if (isActive && !loadedOnce.value) {
      void loadTasks(true)
    }
  },
  { immediate: true },
)

async function loadTasks(resetPage = false) {
  if (resetPage) taskPage.value = 1
  loading.value = true
  try {
    const res = await listApiTasks({
      jobType: filters.jobType === 'all' ? undefined : filters.jobType,
      status: filters.status === 'all' ? undefined : filters.status,
      apiKeyId: filters.apiKeyId === 'all' ? undefined : filters.apiKeyId,
      limit: taskPageSize.value,
      offset: (taskPage.value - 1) * taskPageSize.value,
    })
    tasks.value = res.items
    taskTotal.value = res.total
    loadedOnce.value = true
    emit('totalChange', res.total)
  } catch (err) {
    ui.notify(extractErrorMessage(err, '加载调用记录失败'), 'error')
  } finally {
    loading.value = false
  }
}

function taskStatusTone(status: ApiTaskRecordItem['status']): UiBadgeTone {
  if (status === 'succeeded') return 'success'
  if (status === 'failed' || status === 'review') return 'danger'
  if (status === 'running' || status === 'polling') return 'gold'
  return 'neutral'
}

function reservationTone(status?: string | null): UiBadgeTone {
  if (status === 'settled') return 'success'
  if (status === 'frozen') return 'gold'
  if (status === 'released') return 'info'
  return 'neutral'
}

function formatRemainingRetention(expiresAt?: string | null): string {
  if (!expiresAt) return ''
  const ms = Date.parse(expiresAt) - Date.now()
  if (!Number.isFinite(ms) || ms <= 0) return '即将过期'
  const hours = Math.floor(ms / 3_600_000)
  const minutes = Math.floor((ms % 3_600_000) / 60_000)
  if (hours >= 1) return `剩 ${hours}h ${minutes}m`
  return `剩 ${Math.max(1, minutes)}m`
}

function openTaskMedia(row: ApiTaskRecordItem) {
  if (!row.mediaUrl) return
  const title = `${row.modelName || row.modelId} · ${row.taskId}`
  if (row.jobType === 'api_video') {
    videoPreviewSrc.value = row.mediaUrl
    videoPreviewTitle.value = title
    videoPreviewOpen.value = true
  } else {
    imagePreviewSrc.value = row.mediaUrl
    imagePreviewTitle.value = title
    imagePreviewOpen.value = true
  }
}
</script>

<template>
  <div class="api-keys-panel">
    <div class="api-tasks-toolbar">
      <div class="api-tasks-select">
        <UiSelect
          :model-value="filters.jobType"
          size="sm"
          :options="taskTypeOptions"
          @update:model-value="(val) => { filters.jobType = (val as 'all' | 'api_image' | 'api_video') || 'all'; void loadTasks(true) }"
        />
      </div>
      <div class="api-tasks-select">
        <UiSelect
          :model-value="filters.status"
          size="sm"
          :options="taskStatusOptions"
          @update:model-value="(val) => { filters.status = val || 'all'; void loadTasks(true) }"
        />
      </div>
      <div class="api-tasks-select">
        <UiSelect
          :model-value="filters.apiKeyId"
          size="sm"
          :options="keyFilterOptions"
          @update:model-value="(val) => { filters.apiKeyId = val || 'all'; void loadTasks(true) }"
        />
      </div>
      <UiButton variant="secondary" size="sm" :disabled="loading" @click="loadTasks(false)">
        <template #leading><RefreshCw :size="14" :class="{ 'ui-spin': loading }" /></template>
        刷新
      </UiButton>
    </div>

    <UiDataTable
      v-model:page="taskPage"
      v-model:page-size="taskPageSize"
      :columns="taskColumns"
      :rows="tasks"
      row-key="id"
      :loading="loading"
      empty-text="暂无 API 调用记录"
      paginated
      :total="taskTotal"
      @change="loadTasks(false)"
    >
      <template #cell-taskId="{ row }">
        <div class="api-task-id-cell">
          <code class="api-key-code" :title="row.taskId">{{ row.taskId.slice(0, 14) }}...</code>
          <UiIconButton
            label="复制任务 ID"
            @click="emit('copy', `task-${row.id}`, row.taskId, '已复制任务 ID')"
          >
            <Check v-if="copiedId === `task-${row.id}`" :size="13" />
            <Copy v-else :size="13" />
          </UiIconButton>
        </div>
      </template>

      <template #cell-model="{ row }">
        <div class="api-task-model-cell">
          <div class="api-task-model-row">
            <UiBadge :tone="row.jobType === 'api_video' ? 'purple' : 'info'">
              {{ row.jobType === 'api_video' ? '视频' : '图片' }}
            </UiBadge>
            <span class="api-task-model-name" :title="row.modelId">
              {{ row.modelName || row.modelId }}
            </span>
          </div>
          <small v-if="row.specSummary" class="api-muted">{{ row.specSummary }}</small>
        </div>
      </template>

      <template #cell-apiKeyName="{ row }">
        <span class="api-muted">{{ row.apiKeyName }}</span>
      </template>

      <template #cell-status="{ row }">
        <div class="api-task-status-cell">
          <UiBadge :tone="taskStatusTone(row.status)">
            {{ JOB_STATUS_LABELS[row.status] || row.status }}
            <template v-if="row.status === 'running' || row.status === 'polling'">
              · {{ row.progress }}%
            </template>
          </UiBadge>
          <small v-if="row.errorMessage" class="api-task-err" :title="row.errorMessage">
            {{ row.errorMessage }}
          </small>
        </div>
      </template>

      <template #cell-credits="{ row }">
        <div v-if="row.creditsAmount !== null && row.creditsAmount !== undefined" class="api-credits-cell">
          <span class="api-num">{{ formatCredits(row.creditsAmount) }}</span>
          <UiBadge v-if="row.reservationStatus" :tone="reservationTone(row.reservationStatus)">
            {{ RESERVATION_STATUS_LABELS[row.reservationStatus] || row.reservationStatus }}
          </UiBadge>
        </div>
        <span v-else class="api-muted">-</span>
      </template>

      <template #cell-media="{ row }">
        <template v-if="row.status === 'succeeded'">
          <UiBadge v-if="row.mediaExpired || !row.mediaUrl" tone="neutral">已过期（24h）</UiBadge>
          <div v-else class="api-media-cell">
            <UiButton variant="outline" size="xs" @click="openTaskMedia(row)">
              <template #leading>
                <Play v-if="row.jobType === 'api_video'" :size="12" />
                <ImageIcon v-else :size="12" />
              </template>
              预览
            </UiButton>
            <UiIconButton
              label="复制产物链接"
              @click="emit('copy', `media-${row.id}`, row.mediaUrl, '已复制产物链接')"
            >
              <Check v-if="copiedId === `media-${row.id}`" :size="13" />
              <Copy v-else :size="13" />
            </UiIconButton>
            <small v-if="row.mediaExpiresAt" class="api-muted">
              {{ formatRemainingRetention(row.mediaExpiresAt) }}
            </small>
          </div>
        </template>
        <span v-else class="api-muted">-</span>
      </template>

      <template #cell-createdAt="{ row }">
        <span class="api-muted">{{ formatDateTime(row.createdAt) }}</span>
      </template>
    </UiDataTable>

    <ImagePreview
      v-model:open="imagePreviewOpen"
      :src="imagePreviewSrc"
      :title="imagePreviewTitle"
      :collectable="false"
    />

    <MediaPreviewDialog v-model:open="videoPreviewOpen" :title="videoPreviewTitle">
      <MediaPlayer
        v-if="videoPreviewOpen && videoPreviewSrc"
        kind="video"
        :src="videoPreviewSrc"
        :label="videoPreviewTitle"
        autoplay
      />
    </MediaPreviewDialog>
  </div>
</template>

<style scoped>
.api-keys-panel { margin-top: 14px; }
.api-tasks-toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 14px; }
.api-tasks-select { width: 148px; }
.api-task-id-cell { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; }
.api-key-code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; color: var(--color-gold-soft); word-break: break-all; }
.api-num { font-variant-numeric: tabular-nums; }
.api-muted { color: var(--color-muted); font-size: 12.5px; }
.api-task-model-cell, .api-task-status-cell { display: flex; flex-direction: column; gap: 3px; }
.api-task-model-row { display: inline-flex; align-items: center; gap: 6px; min-width: 0; }
.api-task-model-name { font-size: 13px; color: #eceef4; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 150px; }
.api-task-err { color: var(--color-error); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 170px; }
.api-credits-cell { display: inline-flex; align-items: center; justify-content: flex-end; gap: 6px; }
.api-media-cell { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
@media (max-width: 640px) {
  .api-tasks-select { width: calc(50% - 5px); }
}
</style>

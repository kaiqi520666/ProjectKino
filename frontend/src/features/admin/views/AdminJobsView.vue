<script setup lang="ts">
import { type Component, computed, ref, useTemplateRef } from 'vue'
import {
  Activity,
  AlertTriangle,
  Clapperboard,
  Eye,
  FileText,
  Film,
  Image as ImageIcon,
  Layers,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
  Video,
  Wrench,
} from 'lucide-vue-next'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDateRangePicker from '@/components/ui/UiDateRangePicker.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import VideoPreview from '@/components/ui/VideoPreview.vue'
import WorkspacePageHeader from '@/components/workspace/WorkspacePageHeader.vue'
import type { AdminJobItem } from '@/features/admin/api'
import AdminJobActionDialogs from '@/features/admin/components/AdminJobActionDialogs.vue'
import AdminJobDetailDialog from '@/features/admin/components/AdminJobDetailDialog.vue'
import {
  formatCredits,
  formatDateTime,
  JOB_STATUS_LABELS,
  JOB_TYPE_LABELS,
  RESERVATION_STATUS_LABELS,
} from '@/features/admin/format'
import { formatJobSpec, readLlmCreditCost } from '@/features/admin/job-spec'
import {
  canRefundJob,
  canRescueJob,
  formatJobDuration,
  getJobPreviewMedia,
  reservationBadgeClass,
  statusBadgeClass,
  useAdminJobs,
} from '@/features/admin/useAdminJobs'

const {
  loading,
  jobs,
  modelNameMap,
  total,
  reviewCount,
  page,
  pageSize,
  filters,
  statusOptions,
  jobTypeOptions,
  hasNonDefaultFilters,
  imagePreviewOpen,
  imagePreviewSrc,
  imagePreviewTitle,
  videoPreviewOpen,
  videoPreviewSrc,
  videoPreviewTitle,
  loadJobs,
  handleStatusChange,
  jumpToReview,
  submitSearch,
  clearSearch,
  resetFilters,
  openMediaPreview,
} = useAdminJobs()

const detailDialogOpen = ref(false)
const detailJob = ref<AdminJobItem | null>(null)
const actionDialogs = useTemplateRef<InstanceType<typeof AdminJobActionDialogs>>('actionDialogs')

const jobColumns: DataTableColumn[] = [
  { key: 'createdAt', label: '创建时间', width: '138px' },
  { key: 'jobType', label: '任务类型', width: '132px' },
  { key: 'status', label: '状态', width: '88px' },
  { key: 'duration', label: '耗时', width: '62px', align: 'right' },
  { key: 'owner', label: '用户 / 项目' },
  { key: 'spec', label: '模型 / 规格' },
  { key: 'reservation', label: '积分', width: '124px' },
  { key: 'actions', label: '操作', align: 'right', width: '138px', stickyRight: true },
]

type JobTypeTone = 'script' | 'asset' | 'storyboard' | 'video' | 'default'

const JOB_TYPE_META: Record<string, { icon: Component; tone: JobTypeTone }> = {
  script_generate: { icon: FileText, tone: 'script' },
  script_regenerate: { icon: FileText, tone: 'script' },
  episode_rewrite: { icon: FileText, tone: 'script' },
  episode_append: { icon: FileText, tone: 'script' },
  assets_extract: { icon: Layers, tone: 'asset' },
  asset_image: { icon: ImageIcon, tone: 'asset' },
  storyboard_generate: { icon: Clapperboard, tone: 'storyboard' },
  clip_video: { icon: Film, tone: 'video' },
  episode_compose: { icon: Video, tone: 'video' },
  canvas_text: { icon: FileText, tone: 'script' },
  canvas_image: { icon: ImageIcon, tone: 'asset' },
  canvas_video: { icon: Film, tone: 'video' },
  api_image: { icon: ImageIcon, tone: 'asset' },
  api_video: { icon: Film, tone: 'video' },
}

function getJobTypeMeta(jobType: string): { icon: Component; tone: JobTypeTone } {
  return JOB_TYPE_META[jobType] ?? { icon: Activity, tone: 'default' }
}

const jobRowMetaMap = computed(() => {
  const map = new Map<
    string,
    {
      typeMeta: { icon: Component; tone: JobTypeTone }
      spec: ReturnType<typeof formatJobSpec>
      llmCost: ReturnType<typeof readLlmCreditCost>
      previewMedia: ReturnType<typeof getJobPreviewMedia>
    }
  >()
  const names = modelNameMap.value
  for (const job of jobs.value) {
    map.set(job.id, {
      typeMeta: getJobTypeMeta(job.jobType),
      spec: formatJobSpec(job, names),
      llmCost: readLlmCreditCost(job.usageSummary),
      previewMedia: getJobPreviewMedia(job),
    })
  }
  return map
})

function openDetail(job: AdminJobItem) {
  detailJob.value = job
  detailDialogOpen.value = true
}
</script>

<template>
  <section class="admin-section">
    <WorkspacePageHeader eyebrow="管理后台" title="任务与核对" :badge="total">
      <template #icon><Activity :size="19" :stroke-width="1.7" /></template>
      <template #actions>
        <UiButton variant="secondary" size="sm" :disabled="loading" @click="loadJobs()">
          <template #leading><RefreshCw :size="14" :class="{ 'ui-spin': loading }" /></template>
          刷新
        </UiButton>
      </template>
    </WorkspacePageHeader>

    <div v-if="reviewCount > 0 && filters.status !== 'review'" class="admin-review-banner">
      <div class="admin-review-banner-left">
        <AlertTriangle :size="18" aria-hidden="true" />
        <div>
          <strong>当前有 {{ reviewCount }} 条待核对任务</strong>
          <p>上游状态超时或存在异常，建议尽快人工核对补录成片或退还冻结积分。</p>
        </div>
      </div>
      <UiButton variant="danger" size="sm" @click="jumpToReview">
        查看待核对
      </UiButton>
    </div>

    <form class="admin-jobs-toolbar" @submit.prevent="submitSearch">
      <div class="admin-jobs-search-wrap">
        <UiInput
          v-model="filters.q"
          size="sm"
          clearable
          placeholder="搜索用户名或邮箱"
          aria-label="搜索用户名或邮箱"
          @clear="clearSearch"
        >
          <template #leading><Search :size="14" aria-hidden="true" /></template>
        </UiInput>
      </div>

      <div class="admin-jobs-select">
        <UiSelect
          :model-value="filters.status"
          size="sm"
          :options="statusOptions"
          placeholder="任务状态"
          @update:model-value="handleStatusChange"
        />
      </div>

      <div class="admin-jobs-select admin-jobs-select--type">
        <UiSelect
          v-model="filters.jobType"
          size="sm"
          :options="jobTypeOptions"
          placeholder="任务类型"
          @update:model-value="loadJobs(true)"
        />
      </div>

      <UiDateRangePicker
        v-model="filters.dateRange"
        size="sm"
        inline-presets
        @change="loadJobs(true)"
      />

      <UiButton
        v-if="hasNonDefaultFilters"
        variant="ghost"
        size="sm"
        class="admin-jobs-reset"
        @click="resetFilters"
      >
        重置
      </UiButton>
    </form>

    <UiDataTable
      v-model:page="page"
      v-model:page-size="pageSize"
      :columns="jobColumns"
      :rows="jobs"
      row-key="id"
      :loading="loading"
      loading-text="正在加载任务列表..."
      empty-text="当前筛选条件下暂无任务"
      compact
      paginated
      :total="total"
      @change="loadJobs()"
    >
      <template #cell-createdAt="{ row }">
        <span class="admin-mono admin-jobs-time">{{ formatDateTime(row.createdAt) }}</span>
      </template>

      <template #cell-jobType="{ row }">
        <div class="admin-job-type">
          <span
            class="admin-job-type-icon"
            :class="`admin-job-type-icon--${(jobRowMetaMap.get(row.id)?.typeMeta ?? getJobTypeMeta(row.jobType)).tone}`"
            aria-hidden="true"
          >
            <component :is="(jobRowMetaMap.get(row.id)?.typeMeta ?? getJobTypeMeta(row.jobType)).icon" :size="14" :stroke-width="1.8" />
          </span>
          <span class="admin-cell-primary">{{ JOB_TYPE_LABELS[row.jobType] || row.jobType }}</span>
        </div>
      </template>

      <template #cell-status="{ row }">
        <span class="admin-badge" :class="statusBadgeClass(row.status)">
          {{ JOB_STATUS_LABELS[row.status] || row.status }}
          <template v-if="(row.status === 'running' || row.status === 'polling') && row.progress > 0 && row.progress < 100">
            · {{ row.progress }}%
          </template>
        </span>
      </template>

      <template #cell-duration="{ row }">
        <span class="admin-mono admin-jobs-duration">{{ formatJobDuration(row) }}</span>
      </template>

      <template #cell-owner="{ row }">
        <div
          class="admin-cell-stack"
          :title="(row.projectName || row.canvasName) ? `${row.userEmail} · ${row.projectName || row.canvasName}` : row.userEmail"
        >
          <span class="admin-cell-primary admin-jobs-ellipsis">{{ row.userEmail }}</span>
          <span v-if="row.projectName || row.canvasName" class="admin-jobs-project">
            {{ row.projectName || row.canvasName }}
          </span>
        </div>
      </template>

      <template #cell-spec="{ row }">
        <div v-if="jobRowMetaMap.get(row.id)?.spec" class="admin-cell-stack">
          <span
            class="admin-cell-primary admin-job-spec-title"
            :title="jobRowMetaMap.get(row.id)?.spec?.title"
          >
            {{ jobRowMetaMap.get(row.id)?.spec?.title }}
          </span>
          <div v-if="jobRowMetaMap.get(row.id)?.spec?.meta.length" class="admin-jobs-meta-row">
            <span
              v-for="tag in jobRowMetaMap.get(row.id)?.spec?.meta"
              :key="tag"
              class="admin-spec-chip"
            >
              {{ tag }}
            </span>
          </div>
        </div>
        <span v-else class="admin-cell-sub">-</span>
      </template>

      <template #cell-reservation="{ row }">
        <template v-if="row.reservationAmount">
          <div class="admin-jobs-credit">
            <span class="admin-num">{{ formatCredits(row.reservationAmount) }} 积分</span>
            <span class="admin-badge" :class="reservationBadgeClass(row.reservationStatus)">
              {{ RESERVATION_STATUS_LABELS[row.reservationStatus || ''] || row.reservationStatus }}
            </span>
          </div>
        </template>
        <template v-else-if="jobRowMetaMap.get(row.id)?.llmCost">
          <div class="admin-jobs-credit">
            <span class="admin-num">{{ jobRowMetaMap.get(row.id)?.llmCost }} 积分</span>
            <span class="admin-badge admin-badge--success">已扣费</span>
          </div>
        </template>
        <span v-else class="admin-cell-sub">-</span>
      </template>

      <template #cell-actions="{ row }">
        <div class="admin-actions admin-actions--nowrap admin-jobs-actions">
          <UiButton
            v-if="jobRowMetaMap.get(row.id)?.previewMedia"
            variant="outline"
            size="xs"
            :aria-label="jobRowMetaMap.get(row.id)?.previewMedia?.kind === 'video' ? '预览视频' : '预览图片'"
            @click="openMediaPreview(row)"
          >
            <template #leading>
              <Play v-if="jobRowMetaMap.get(row.id)?.previewMedia?.kind === 'video'" :size="12" aria-hidden="true" />
              <ImageIcon v-else :size="12" aria-hidden="true" />
            </template>
            预览
          </UiButton>
          <UiButton variant="ghost" size="xs" @click="openDetail(row)">
            <template #leading><Eye :size="12" /></template>
            详情
          </UiButton>
          <UiButton
            v-if="canRescueJob(row)"
            variant="outline"
            size="xs"
            @click="actionDialogs?.openRescue(row)"
          >
            <template #leading><Wrench :size="12" /></template>
            补录成片
          </UiButton>
          <UiButton
            v-if="canRefundJob(row)"
            variant="danger"
            size="xs"
            @click="actionDialogs?.openRefund(row)"
          >
            <template #leading><RotateCcw :size="12" /></template>
            退还积分
          </UiButton>
        </div>
      </template>
    </UiDataTable>

    <AdminJobDetailDialog
      v-model:open="detailDialogOpen"
      :job="detailJob"
      @preview="openMediaPreview"
    />

    <ImagePreview
      v-model:open="imagePreviewOpen"
      :src="imagePreviewSrc"
      :title="imagePreviewTitle"
      :collectable="false"
    />
    <VideoPreview
      v-model:open="videoPreviewOpen"
      :src="videoPreviewSrc"
      :title="videoPreviewTitle"
      :collectable="false"
      autoplay
    />

    <AdminJobActionDialogs ref="actionDialogs" @completed="loadJobs()" />
  </section>
</template>

<style scoped>
.admin-jobs-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-panel);
  background: var(--color-surface);
}

.admin-jobs-search-wrap {
  position: relative;
  width: min(240px, 100%);
  flex: 1 1 200px;
  max-width: 280px;
}

.admin-jobs-search-icon {
  position: absolute;
  top: 50%;
  left: 12px;
  transform: translateY(-50%);
  color: var(--color-muted);
  pointer-events: none;
}

.admin-jobs-search-input {
  width: 100%;
  padding-left: 34px;
  padding-right: 30px;
}

.admin-jobs-search-clear {
  position: absolute;
  top: 50%;
  right: 8px;
  transform: translateY(-50%);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--color-muted);
  cursor: pointer;
}

.admin-jobs-search-clear:hover {
  background: var(--surface-active);
  color: var(--color-text);
}

.admin-jobs-select {
  width: 146px;
}

.admin-jobs-select--type {
  width: 168px;
}

.admin-jobs-reset {
  height: var(--control-height-sm);
}

.admin-jobs-time {
  white-space: nowrap;
}

.admin-jobs-duration {
  color: var(--color-muted);
  white-space: nowrap;
}

.admin-job-type {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}

.admin-job-type-icon {
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  flex-shrink: 0;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--surface-soft);
  color: var(--color-muted);
}

.admin-job-type-icon--script {
  border-color: var(--info-border);
  background: var(--info-tint);
  color: var(--color-info);
}

.admin-job-type-icon--asset {
  border-color: var(--purple-border);
  background: var(--purple-tint);
  color: var(--color-accent-purple);
}

.admin-job-type-icon--storyboard {
  border-color: var(--success-border);
  background: var(--success-tint);
  color: var(--color-success);
}

.admin-job-type-icon--video {
  border-color: var(--gold-border);
  background: var(--gold-tint);
  color: var(--color-gold);
}

.admin-jobs-ellipsis {
  display: block;
  max-width: 168px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.admin-jobs-project {
  font-size: 11px;
  color: var(--color-muted);
  max-width: 168px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.admin-jobs-meta-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}

.admin-jobs-credit {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}

.admin-jobs-actions {
  justify-content: flex-end;
  flex-wrap: nowrap;
  white-space: nowrap;
}

.admin-job-spec-title {
  display: block;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 175px;
}

.admin-spec-chip {
  display: inline-flex;
  align-items: center;
  height: 18px;
  padding: 0 5px;
  border-radius: var(--radius-badge);
  border: 1px solid var(--border-subtle);
  background: var(--surface-soft);
  color: var(--color-muted);
  font-size: 10px;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
</style>

<script setup lang="ts">
import { type Component, ref, useTemplateRef } from 'vue'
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
  X,
} from 'lucide-vue-next'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import UiDateRangePicker from '@/components/ui/UiDateRangePicker.vue'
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
  { key: 'createdAt', label: '创建时间', width: '164px' },
  { key: 'jobType', label: '任务类型', width: '172px' },
  { key: 'status', label: '状态', width: '104px' },
  { key: 'duration', label: '耗时', width: '78px', align: 'right' },
  { key: 'owner', label: '用户 / 项目' },
  { key: 'spec', label: '模型 / 规格' },
  { key: 'reservation', label: '积分', width: '146px' },
  { key: 'actions', label: '操作', width: '196px' },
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
}

function getJobTypeMeta(jobType: string): { icon: Component; tone: JobTypeTone } {
  return JOB_TYPE_META[jobType] ?? { icon: Activity, tone: 'default' }
}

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
        <Search :size="14" class="admin-jobs-search-icon" aria-hidden="true" />
        <input
          v-model="filters.q"
          class="ui-input ui-input--sm admin-jobs-search-input"
          type="text"
          placeholder="搜索用户名或邮箱"
          aria-label="搜索用户名或邮箱"
        />
        <button
          v-if="filters.q"
          type="button"
          class="admin-jobs-search-clear"
          aria-label="清空搜索"
          @click="clearSearch"
        >
          <X :size="13" aria-hidden="true" />
        </button>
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
            :class="`admin-job-type-icon--${getJobTypeMeta(row.jobType).tone}`"
            aria-hidden="true"
          >
            <component :is="getJobTypeMeta(row.jobType).icon" :size="14" :stroke-width="1.8" />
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
          class="admin-jobs-inline-cell"
          :title="(row.projectName || row.canvasName) ? `${row.userEmail} · ${row.projectName || row.canvasName}` : row.userEmail"
        >
          <span class="admin-cell-primary">{{ row.userEmail }}</span>
          <template v-if="row.projectName || row.canvasName">
            <span class="admin-jobs-sep" aria-hidden="true">·</span>
            <span class="admin-jobs-project">{{ row.projectName || row.canvasName }}</span>
          </template>
        </div>
      </template>

      <template #cell-spec="{ row }">
        <div v-if="formatJobSpec(row, modelNameMap)" class="admin-jobs-inline-cell">
          <span
            class="admin-cell-primary admin-job-spec-title"
            :title="formatJobSpec(row, modelNameMap)?.title"
          >
            {{ formatJobSpec(row, modelNameMap)?.title }}
          </span>
          <span
            v-for="tag in formatJobSpec(row, modelNameMap)?.meta"
            :key="tag"
            class="admin-spec-chip"
          >
            {{ tag }}
          </span>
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
        <template v-else-if="readLlmCreditCost(row.usageSummary)">
          <div class="admin-jobs-credit">
            <span class="admin-num">{{ readLlmCreditCost(row.usageSummary) }} 积分</span>
            <span class="admin-badge admin-badge--success">已扣费</span>
          </div>
        </template>
        <span v-else class="admin-cell-sub">-</span>
      </template>

      <template #cell-actions="{ row }">
        <div class="admin-actions admin-jobs-actions">
          <UiButton
            v-if="getJobPreviewMedia(row)"
            variant="outline"
            size="xs"
            :aria-label="getJobPreviewMedia(row)?.kind === 'video' ? '预览视频' : '预览图片'"
            @click="openMediaPreview(row)"
          >
            <template #leading>
              <Play v-if="getJobPreviewMedia(row)?.kind === 'video'" :size="12" aria-hidden="true" />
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
  background: rgb(255 255 255 / 10%);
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
  background: rgb(255 255 255 / 4%);
  color: var(--color-muted);
}

.admin-job-type-icon--script {
  border-color: rgb(143 185 233 / 28%);
  background: rgb(143 185 233 / 11%);
  color: #8fb9e9;
}

.admin-job-type-icon--asset {
  border-color: rgb(184 161 232 / 28%);
  background: rgb(184 161 232 / 11%);
  color: #b8a1e8;
}

.admin-job-type-icon--storyboard {
  border-color: rgb(110 200 190 / 28%);
  background: rgb(110 200 190 / 11%);
  color: #6ec8be;
}

.admin-job-type-icon--video {
  border-color: rgb(240 184 75 / 32%);
  background: rgb(240 184 75 / 12%);
  color: var(--color-gold);
}

.admin-jobs-inline-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}

.admin-jobs-sep {
  color: var(--color-muted);
  opacity: 0.6;
}

.admin-jobs-project {
  font-size: 12px;
  color: var(--color-muted);
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.admin-jobs-credit {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}

.admin-jobs-actions {
  flex-wrap: nowrap;
  white-space: nowrap;
}

.admin-job-spec-title {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 200px;
}

.admin-spec-chip {
  display: inline-flex;
  align-items: center;
  height: var(--badge-height);
  padding: 0 7px;
  border-radius: var(--radius-badge);
  border: 1px solid var(--border-subtle);
  background: rgb(255 255 255 / 4%);
  color: var(--color-muted);
  font-size: 11px;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
</style>

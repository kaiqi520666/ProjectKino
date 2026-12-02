import { computed, inject, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  createDateRangePreset,
  isDateRangeEqual,
  toUtcIsoBounds,
  type DateRangeValue,
} from '@/components/ui/date-range'
import {
  listAdminJobs,
  listAdminModels,
  type AdminJobItem,
} from '@/features/admin/api'
import {
  extractErrorMessage,
  JOB_TYPE_LABELS,
} from '@/features/admin/format'
import { useUiStore } from '@/stores/ui'

const VALID_STATUSES = new Set(['queued', 'running', 'polling', 'succeeded', 'failed', 'review'])
const MEDIA_JOB_TYPES = new Set([
  'asset_image',
  'clip_video',
  'canvas_image',
  'canvas_video',
  'api_image',
  'api_video',
])

export interface JobPreviewMedia {
  kind: 'image' | 'video'
  src: string
  title: string
}

function resolveRouteStatus(raw: unknown): string {
  return typeof raw === 'string' && VALID_STATUSES.has(raw) ? raw : 'all'
}

function readMediaUrl(
  payload: Record<string, unknown> | null | undefined,
  keys: readonly string[],
): string | null {
  if (!payload) return null
  for (const key of keys) {
    const value = payload[key]
    if (typeof value === 'string' && /^https?:\/\//i.test(value.trim())) {
      return value.trim()
    }
  }
  return null
}

export function canRefundJob(job: AdminJobItem): boolean {
  return MEDIA_JOB_TYPES.has(job.jobType) && job.reservationStatus === 'frozen'
}

export function canRescueJob(job: AdminJobItem): boolean {
  return MEDIA_JOB_TYPES.has(job.jobType) && (job.status === 'review' || job.status === 'failed')
}

export function getJobPreviewMedia(job: AdminJobItem): JobPreviewMedia | null {
  if (job.status !== 'succeeded' || !job.resultPayload) return null
  const label = JOB_TYPE_LABELS[job.jobType] || job.jobType
  const title = [label, job.projectName || job.canvasName].filter(Boolean).join(' · ')

  const videoUrl = readMediaUrl(job.resultPayload, ['videoUrl', 'composedVideoUrl'])
  if (videoUrl) return { kind: 'video', src: videoUrl, title }

  const imageUrl = readMediaUrl(job.resultPayload, ['imageUrl'])
  if (imageUrl) return { kind: 'image', src: imageUrl, title }

  return null
}

export function statusBadgeClass(status: string): string {
  if (status === 'succeeded') return 'admin-badge--success'
  if (status === 'failed' || status === 'review') return 'admin-badge--danger'
  if (status === 'running' || status === 'polling') return 'admin-badge--gold'
  return ''
}

export function reservationBadgeClass(status?: string | null): string {
  if (status === 'frozen') return 'admin-badge--gold'
  if (status === 'settled') return 'admin-badge--success'
  if (status === 'released' || status === 'refunded') return 'admin-badge--info'
  return ''
}

export function formatJobDuration(job: AdminJobItem): string {
  const startIso = job.startedAt || (job.finishedAt ? job.createdAt : null)
  if (!startIso) return '-'
  const startMs = Date.parse(startIso)
  const endMs = job.finishedAt ? Date.parse(job.finishedAt) : Date.now()
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return '-'
  const diffSec = Math.max(0, (endMs - startMs) / 1000)
  if (diffSec < 10) return `${diffSec.toFixed(1)}s`
  return `${Math.round(diffSec)}s`
}

export function useAdminJobs() {
  const route = useRoute()
  const router = useRouter()
  const ui = useUiStore()
  const refreshReviewBadge = inject<() => Promise<void>>('refreshAdminReviewBadge')

  const initialStatus = resolveRouteStatus(route.query.status)

  const loading = ref(false)
  const jobs = ref<AdminJobItem[]>([])
  const modelNameMap = ref<Record<string, string>>({})
  const total = ref(0)
  const reviewCount = ref(0)
  const page = ref(1)
  const pageSize = ref(30)

  const filters = reactive<{
    q: string
    status: string
    jobType: string
    dateRange: DateRangeValue
  }>({
    q: '',
    status: initialStatus,
    jobType: 'all',
    dateRange: initialStatus === 'review' ? { start: null, end: null } : createDateRangePreset('today'),
  })

  const imagePreviewOpen = ref(false)
  const imagePreviewSrc = ref('')
  const imagePreviewTitle = ref('')

  const videoPreviewOpen = ref(false)
  const videoPreviewSrc = ref('')
  const videoPreviewTitle = ref('')

  let searchTimer: ReturnType<typeof setTimeout> | null = null
  let activeRequestId = 0

  const statusOptions = computed(() => [
    { value: 'all', label: '全部状态' },
    { value: 'review', label: reviewCount.value > 0 ? `待核对 (${reviewCount.value})` : '待核对' },
    { value: 'running', label: '执行中' },
    { value: 'polling', label: '轮询中' },
    { value: 'queued', label: '排队中' },
    { value: 'succeeded', label: '成功' },
    { value: 'failed', label: '失败' },
  ])

  const jobTypeOptions = [
    { value: 'all', label: '全部任务类型' },
    ...Object.entries(JOB_TYPE_LABELS).map(([value, label]) => ({ value, label })),
  ]

  const hasNonDefaultFilters = computed(() => {
    const today = createDateRangePreset('today')
    return (
      filters.q.trim() !== ''
      || filters.status !== 'all'
      || filters.jobType !== 'all'
      || !isDateRangeEqual(filters.dateRange, today)
    )
  })

  function clearSearchTimer() {
    if (searchTimer !== null) {
      clearTimeout(searchTimer)
      searchTimer = null
    }
  }

  async function loadJobs(resetPage = false) {
    if (resetPage) page.value = 1
    const requestId = ++activeRequestId
    loading.value = true
    try {
      const bounds = toUtcIsoBounds(filters.dateRange)
      const res = await listAdminJobs({
        status: filters.status === 'all' ? undefined : filters.status,
        jobType: filters.jobType === 'all' ? undefined : filters.jobType,
        q: filters.q.trim() || undefined,
        createdFrom: bounds.createdFrom,
        createdTo: bounds.createdTo,
        limit: pageSize.value,
        offset: (page.value - 1) * pageSize.value,
      })
      if (requestId !== activeRequestId) return
      jobs.value = res.items
      total.value = res.total
      reviewCount.value = res.reviewCount
      await refreshReviewBadge?.()
    } catch (err) {
      if (requestId !== activeRequestId) return
      ui.notify(extractErrorMessage(err, '加载任务列表失败'), 'error')
    } finally {
      if (requestId === activeRequestId) {
        loading.value = false
      }
    }
  }

  function handleStatusChange(status: string | undefined) {
    const next = status || 'all'
    filters.status = next
    void router.replace({
      path: '/admin/jobs',
      query: next === 'all' ? {} : { status: next },
    })
    void loadJobs(true)
  }

  function jumpToReview() {
    filters.dateRange = { start: null, end: null }
    handleStatusChange('review')
  }

  function submitSearch() {
    clearSearchTimer()
    void loadJobs(true)
  }

  function clearSearch() {
    filters.q = ''
    submitSearch()
  }

  function resetFilters() {
    clearSearchTimer()
    filters.q = ''
    filters.status = 'all'
    filters.jobType = 'all'
    filters.dateRange = createDateRangePreset('today')
    void router.replace({ path: '/admin/jobs', query: {} })
    void loadJobs(true)
  }

  function openMediaPreview(job: AdminJobItem) {
    const media = getJobPreviewMedia(job)
    if (!media) return
    if (media.kind === 'image') {
      imagePreviewSrc.value = media.src
      imagePreviewTitle.value = media.title
      imagePreviewOpen.value = true
    } else {
      videoPreviewSrc.value = media.src
      videoPreviewTitle.value = media.title
      videoPreviewOpen.value = true
    }
  }

  async function loadModelNames() {
    try {
      const models = await listAdminModels()
      const next: Record<string, string> = {}
      for (const model of models) {
        if (model.displayName) next[model.id] = model.displayName
      }
      modelNameMap.value = next
    } catch {
      // Fallback to raw modelId when catalog fetch fails.
    }
  }

  watch(
    () => filters.q,
    () => {
      clearSearchTimer()
      searchTimer = setTimeout(() => {
        searchTimer = null
        void loadJobs(true)
      }, 300)
    },
  )

  watch(
    () => route.query.status,
    (val) => {
      const next = resolveRouteStatus(val)
      if (next !== filters.status) {
        filters.status = next
        if (next === 'review') {
          filters.dateRange = { start: null, end: null }
        }
        void loadJobs(true)
      }
    },
  )

  onBeforeUnmount(() => {
    clearSearchTimer()
  })

  onMounted(() => {
    void loadModelNames()
    void loadJobs(true)
  })

  return {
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
  }
}

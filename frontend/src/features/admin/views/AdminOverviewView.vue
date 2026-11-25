<script setup lang="ts">
import { computed, inject, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import {
  Activity,
  AlertTriangle,
  ArrowDownCircle,
  CheckCircle2,
  Cloud,
  Coins,
  Flame,
  FolderKanban,
  LayoutDashboard,
  RefreshCw,
  UserPlus,
  Users,
  XCircle,
} from 'lucide-vue-next'
import UiBadge, { type UiBadgeTone } from '@/components/ui/UiBadge.vue'
import UiDataTable, { type DataTableColumn } from '@/components/ui/UiDataTable.vue'
import WorkspacePageHeader from '@/components/workspace/WorkspacePageHeader.vue'
import {
  getAdminOverview,
  type AdminModelUsageItem,
  type AdminOverview,
} from '@/features/admin/api'
import { extractErrorMessage, formatCredits } from '@/features/admin/format'
import { useUiStore } from '@/stores/ui'

const ui = useUiStore()
const refreshReviewBadge = inject<() => Promise<void>>('refreshAdminReviewBadge')

const loading = ref(false)
const overview = ref<AdminOverview | null>(null)

const topModels = computed(() => overview.value?.topModels7d ?? [])
const providers = computed(() => overview.value?.providers ?? [])

const modelUsageColumns: DataTableColumn[] = [
  { key: 'model', label: '模型' },
  { key: 'mediaType', label: '类别' },
  { key: 'callCount', label: '调用次数', align: 'right' },
  { key: 'successRate', label: '成功率', align: 'right' },
  { key: 'creditsSpent', label: '消耗积分', align: 'right' },
]

const providerColumns: DataTableColumn[] = [
  { key: 'provider', label: '供应商' },
  { key: 'adapter', label: '适配器' },
  { key: 'baseUrl', label: '接口地址' },
  { key: 'apiKey', label: 'API Key' },
  { key: 'enabled', label: '状态' },
]

function mediaTypeLabel(type: AdminModelUsageItem['mediaType']): string {
  if (type === 'video') return '视频'
  if (type === 'image') return '图片'
  return '文本'
}

function mediaTypeTone(type: AdminModelUsageItem['mediaType']): UiBadgeTone {
  if (type === 'video') return 'purple'
  if (type === 'image') return 'gold'
  return 'info'
}

function formatSuccessRate(row: AdminModelUsageItem): string {
  const settled = row.succeededCount + row.failedCount
  if (settled <= 0) return '-'
  const pct = (row.succeededCount / settled) * 100
  return `${pct.toFixed(pct % 1 === 0 ? 0 : 1)}%`
}

async function loadOverview() {
  loading.value = true
  try {
    overview.value = await getAdminOverview()
    await refreshReviewBadge?.()
  } catch (err) {
    ui.notify(extractErrorMessage(err, '加载后台概览失败'), 'error')
  } finally {
    loading.value = false
  }
}

onMounted(loadOverview)
</script>

<template>
  <section class="admin-section">
    <WorkspacePageHeader eyebrow="管理后台" title="概览">
      <template #icon><LayoutDashboard :size="19" :stroke-width="1.7" /></template>
      <template #actions>
        <button type="button" class="ui-button ui-button--secondary ui-button--sm" :disabled="loading" @click="loadOverview">
          <RefreshCw :size="14" :class="{ 'ui-spin': loading }" />
          <span>刷新</span>
        </button>
      </template>
    </WorkspacePageHeader>

    <div v-if="overview && overview.reviewJobs > 0" class="admin-review-banner">
      <div class="admin-review-banner-left" style="align-items: center;">
        <AlertTriangle :size="18" />
        <strong>待核对任务 {{ overview.reviewJobs }} 条</strong>
      </div>
      <RouterLink :to="{ path: '/admin/jobs', query: { status: 'review' } }" class="ui-button ui-button--danger ui-button--sm">
        前往处理
      </RouterLink>
    </div>

    <div v-if="loading && !overview" class="admin-loading">正在加载概览数据...</div>

    <template v-else-if="overview">
      <div class="admin-kpi-grid">
        <div class="admin-kpi-card">
          <div class="admin-kpi-top">
            <span>今日新增用户</span>
            <UserPlus :size="16" />
          </div>
          <div class="admin-kpi-value">{{ overview.newUsersToday }}</div>
          <div class="admin-kpi-meta">
            <span>近 7 日 +{{ overview.newUsers7d }}</span>
            <span>累计 {{ overview.totalUsers }}</span>
          </div>
        </div>

        <div class="admin-kpi-card">
          <div class="admin-kpi-top">
            <span>今日消耗积分</span>
            <Flame :size="16" />
          </div>
          <div class="admin-kpi-value">{{ formatCredits(overview.creditsSpentToday) }}</div>
          <div class="admin-kpi-meta">
            <span>近 7 日 {{ formatCredits(overview.creditsSpent7d) }}</span>
          </div>
        </div>

        <div class="admin-kpi-card">
          <div class="admin-kpi-top">
            <span>今日入账积分</span>
            <ArrowDownCircle :size="16" />
          </div>
          <div class="admin-kpi-value">{{ formatCredits(overview.creditsGrantedToday) }}</div>
          <div class="admin-kpi-meta">
            <span>近 7 日 {{ formatCredits(overview.creditsGranted7d) }}</span>
          </div>
        </div>

        <div class="admin-kpi-card">
          <div class="admin-kpi-top">
            <span>今日完成任务</span>
            <CheckCircle2 :size="16" />
          </div>
          <div class="admin-kpi-value">{{ overview.jobsSucceededToday }}</div>
          <div class="admin-kpi-meta">
            <span>近 7 日 {{ overview.jobsSucceeded7d }}</span>
            <span>24h 失败 {{ overview.failedJobs24h }}</span>
          </div>
        </div>
      </div>

      <div class="admin-kpi-grid">
        <div class="admin-kpi-card">
          <div class="admin-kpi-top">
            <span>注册用户</span>
            <Users :size="16" />
          </div>
          <div class="admin-kpi-value">{{ overview.totalUsers }}</div>
          <div class="admin-kpi-meta">
            <span>正常 {{ overview.activeUsers }}</span>
            <span>管理员 {{ overview.adminCount }}</span>
            <span>运营 {{ overview.operatorCount }}</span>
          </div>
        </div>

        <div class="admin-kpi-card">
          <div class="admin-kpi-top">
            <span>短剧项目</span>
            <FolderKanban :size="16" />
          </div>
          <div class="admin-kpi-value">{{ overview.activeProjects }}</div>
          <div class="admin-kpi-meta">
            <span>进行中 {{ overview.activeProjects }}</span>
            <span>已软删留证 {{ overview.archivedProjects }}</span>
          </div>
        </div>

        <div class="admin-kpi-card" :class="{ 'admin-kpi-card--alert': overview.reviewJobs > 0 }">
          <div class="admin-kpi-top">
            <span>任务监控</span>
            <Activity :size="16" />
          </div>
          <div class="admin-kpi-value">{{ overview.runningJobs }}</div>
          <div class="admin-kpi-meta">
            <span>运行中 {{ overview.runningJobs }}</span>
            <span>待核对 {{ overview.reviewJobs }}</span>
            <span>24h 失败 {{ overview.failedJobs24h }}</span>
          </div>
        </div>

        <div class="admin-kpi-card">
          <div class="admin-kpi-top">
            <span>平台总积分</span>
            <Coins :size="16" />
          </div>
          <div class="admin-kpi-value">{{ formatCredits(overview.totalBalance) }}</div>
          <div class="admin-kpi-meta">
            <span>当前冻结 {{ formatCredits(overview.totalFrozen) }}</span>
          </div>
        </div>
      </div>

      <div class="admin-card">
        <div class="admin-card-head">
          <h3>近 7 日模型调用排行</h3>
          <span>Top {{ topModels.length }}</span>
        </div>
        <UiDataTable
          :columns="modelUsageColumns"
          :rows="topModels"
          row-key="modelId"
          empty-text="近 7 日暂无模型调用记录"
        >
          <template #cell-model="{ row }">
            <div class="admin-inline-meta">
              <strong>{{ row.displayName }}</strong>
              <span class="admin-inline-sep">·</span>
              <span class="admin-inline-sub admin-mono">{{ row.modelId }}</span>
            </div>
          </template>
          <template #cell-mediaType="{ row }">
            <UiBadge :tone="mediaTypeTone(row.mediaType)">
              {{ mediaTypeLabel(row.mediaType) }}
            </UiBadge>
          </template>
          <template #cell-callCount="{ row }">
            <span class="admin-num">{{ row.callCount }}</span>
          </template>
          <template #cell-successRate="{ row }">
            <span class="admin-num">{{ formatSuccessRate(row) }}</span>
          </template>
          <template #cell-creditsSpent="{ row }">
            <span class="admin-num">{{ formatCredits(row.creditsSpent) }}</span>
          </template>
        </UiDataTable>
      </div>

      <div class="admin-health-grid">
        <div class="admin-card">
          <div class="admin-card-head">
            <h3>阿里云 OSS</h3>
            <Cloud :size="16" />
          </div>
          <UiBadge :tone="overview.ossConfigured ? 'success' : 'danger'">
            <template #leading>
              <CheckCircle2 v-if="overview.ossConfigured" :size="12" />
              <XCircle v-else :size="12" />
            </template>
            {{ overview.ossConfigured ? '已配置' : '未配置' }}
          </UiBadge>
        </div>

        <div class="admin-card">
          <div class="admin-card-head">
            <h3>AI 供应商连接状态</h3>
            <span>共 {{ providers.length }} 个</span>
          </div>
          <UiDataTable :columns="providerColumns" :rows="providers" row-key="key">
            <template #cell-provider="{ row }">
              <div class="admin-inline-meta">
                <strong>{{ row.displayName }}</strong>
                <span class="admin-inline-sep">·</span>
                <span class="admin-inline-sub admin-mono">{{ row.key }}</span>
              </div>
            </template>
            <template #cell-adapter="{ row }">
              <span class="admin-mono">{{ row.adapter }}</span>
            </template>
            <template #cell-baseUrl="{ row }">
              <span class="admin-mono">{{ row.baseUrl || '-' }}</span>
            </template>
            <template #cell-apiKey="{ row }">
              <UiBadge :tone="row.hasApiKey ? 'success' : 'danger'">
                {{ row.hasApiKey ? '已配置' : '未配置' }}
              </UiBadge>
            </template>
            <template #cell-enabled="{ row }">
              <UiBadge :tone="row.enabled ? 'gold' : 'neutral'">
                {{ row.enabled ? '启用中' : '已停用' }}
              </UiBadge>
            </template>
          </UiDataTable>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import {
  AlertTriangle,
  Clock,
  Loader2,
  RefreshCw,
  RotateCcw,
  X,
} from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import { scriptJobTitle, type ScriptJobType } from '../script-job-helpers'

export interface ScriptBannerJob {
  jobType: ScriptJobType
  targetEpisodeNumber?: number | null
  stepLabel: string
  progress: number
  errorMessage?: string | null
}

defineProps<{
  running: boolean
  failed: boolean
  busy: boolean
  job: ScriptBannerJob | null
  showFullScriptCounter: boolean
  completedEpisodeCount: number
  plannedEpisodeCount: number
  elapsedLabel: string
  missingEpisodeCount: number
  canRewriteEpisode: boolean
  canRegenerateStory: boolean
  hasBackendScript: boolean
}>()

defineEmits<{
  'resume-missing': []
  'retry-rewrite': []
  'retry-story': []
  dismiss: []
}>()
</script>

<template>
  <div v-if="running && job" class="script-live-bar" role="status" aria-live="polite">
    <div class="script-live-bar-main">
      <div class="script-live-bar-left">
        <Loader2 class="script-live-spinner" :size="15" aria-hidden="true" />
        <strong class="script-live-title">{{ scriptJobTitle(job.jobType, job.targetEpisodeNumber ?? undefined) }}</strong>
        <span class="script-live-sep" aria-hidden="true">·</span>
        <span class="script-live-step">{{ job.stepLabel }}</span>
      </div>
      <div class="script-live-bar-right">
        <span v-if="showFullScriptCounter" class="script-live-pill">
          已完成 {{ completedEpisodeCount }}/{{ plannedEpisodeCount }} 集
        </span>
        <span class="script-live-pct">{{ job.progress }}%</span>
        <span class="script-live-timer">
          <Clock :size="13" aria-hidden="true" />
          {{ elapsedLabel }}
        </span>
      </div>
    </div>
    <div class="script-live-track" aria-hidden="true">
      <div class="script-live-fill" :style="{ width: `${Math.max(4, Math.min(100, job.progress))}%` }" />
    </div>
  </div>

  <div v-else-if="failed && job" class="script-live-error" role="alert">
    <div class="script-live-error-body">
      <AlertTriangle class="script-live-error-icon" :size="16" aria-hidden="true" />
      <div class="script-live-error-text">
        <strong>剧本生成任务中断</strong>
        <span>{{ job.errorMessage || '后台生成未能完成，请重试。' }}</span>
      </div>
    </div>
    <div class="script-live-error-actions">
      <UiButton
        v-if="missingEpisodeCount > 0"
        variant="primary"
        size="sm"
        :disabled="busy"
        @click="$emit('resume-missing')"
      >
        <template #leading><RefreshCw :size="14" aria-hidden="true" /></template>继续生成剩余 {{ missingEpisodeCount }} 集
      </UiButton>
      <UiButton
        v-else-if="job.jobType === 'episode_rewrite' && canRewriteEpisode"
        variant="outline"
        size="sm"
        :disabled="busy"
        @click="$emit('retry-rewrite')"
      >
        <template #leading><RefreshCw :size="14" aria-hidden="true" /></template>重新重写本集
      </UiButton>
      <UiButton
        v-else-if="canRegenerateStory"
        variant="outline"
        size="sm"
        :disabled="busy"
        @click="$emit('retry-story')"
      >
        <template #leading><RotateCcw :size="14" aria-hidden="true" /></template>{{ hasBackendScript ? '重生成全剧' : '生成全剧剧本' }}
      </UiButton>
      <button
        type="button"
        class="script-live-dismiss"
        aria-label="关闭失败提示"
        @click="$emit('dismiss')"
      >
        <X :size="15" aria-hidden="true" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.script-live-bar {
  position: relative;
  flex-shrink: 0;
  overflow: hidden;
  border: 1px solid var(--gold-border-subtle);
  border-radius: 8px;
  background: linear-gradient(90deg, var(--gold-tint), var(--surface-ghost) 55%, var(--surface-ghost));
}
.script-live-bar-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
  padding: 10px 14px;
}
.script-live-bar-left { display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1 1 260px; }
.script-live-title { flex-shrink: 0; color: var(--color-gold-soft); font-size: 13px; font-weight: 600; }
.script-live-sep { flex-shrink: 0; color: var(--color-muted); }
.script-live-step { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--color-text); font-size: 13px; }
.script-live-bar-right { display: flex; flex-shrink: 0; align-items: center; gap: 10px; font-size: 12px; font-variant-numeric: tabular-nums; }
.script-live-pill { padding: 2px 8px; border: 1px solid var(--gold-border-subtle); border-radius: 999px; background: var(--gold-tint); color: var(--color-gold-soft); font-weight: 500; }
.script-live-pct { color: var(--color-text); font-weight: 600; }
.script-live-timer { display: inline-flex; align-items: center; gap: 4px; color: var(--color-muted); }
.script-live-track { height: 2px; background: var(--surface-hover); }
.script-live-fill { height: 100%; background: linear-gradient(90deg, var(--color-gold), #ffe09a); transition: width .35s ease; }
.script-live-spinner { flex-shrink: 0; color: var(--color-gold-soft); animation: script-spin 1.1s linear infinite; }
.script-live-error {
  display: flex;
  flex-shrink: 0;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 14px;
  padding: 10px 14px;
  border: 1px solid var(--error-border);
  border-radius: 8px;
  background: var(--error-tint);
}
.script-live-error-body { display: flex; align-items: flex-start; gap: 10px; min-width: 0; flex: 1 1 260px; }
.script-live-error-icon { flex-shrink: 0; margin-top: 2px; color: var(--color-error); }
.script-live-error-text { display: grid; gap: 2px; min-width: 0; }
.script-live-error-text strong { color: var(--color-error); font-size: 13px; font-weight: 600; }
.script-live-error-text span { color: var(--color-text); font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }
.script-live-error-actions { display: flex; flex-shrink: 0; align-items: center; gap: 8px; }
.script-live-dismiss { display: grid; place-items: center; width: 28px; height: 28px; border-radius: 6px; color: var(--color-muted); transition: background .15s, color .15s; }
.script-live-dismiss:hover { background: var(--surface-active); color: var(--color-text); }
@keyframes script-spin {
  to { transform: rotate(360deg); }
}
</style>

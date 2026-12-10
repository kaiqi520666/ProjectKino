<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import {
  AlertTriangle,
  Check,
  CircleDashed,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
} from 'lucide-vue-next'
import UiAlert from '@/components/ui/UiAlert.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiTextarea from '@/components/ui/UiTextarea.vue'
import ScriptJobStatusBanner from '../components/ScriptJobStatusBanner.vue'
import ScriptOutlinePreview from '../components/ScriptOutlinePreview.vue'
import StructuredScriptEditor from '../components/StructuredScriptEditor.vue'
import StudioEpisodeList from '../components/StudioEpisodeList.vue'
import { useScriptEditor } from '../composables/useScriptEditor'
import { useScriptJobStatus } from '../composables/useScriptJobStatus'
import { useScriptRegen } from '../composables/useScriptRegen'
import type { StudioProject } from '../studio-project'

const props = defineProps<{ project: StudioProject }>()
const projectRef = computed(() => props.project)
const editFormId = useId()
const regenFormId = useId()
const number = ref(1)
const episodeList = ref<HTMLElement>()

const status = useScriptJobStatus({ project: projectRef, episodeNumber: number })
const submittingJob = ref(false)
const busy = computed(() => status.scriptJobRunning.value || submittingJob.value)

const editor = useScriptEditor({
  project: projectRef,
  episodeNumber: number,
  episode: status.episode,
  backendEpisode: status.backendEpisode,
  outline: status.outline,
  scriptJobRunning: status.scriptJobRunning,
  busy,
})

const regen = useScriptRegen({
  project: projectRef,
  episodeNumber: number,
  episodeList,
  outline: status.outline,
  total: status.total,
  missingEpisodeCount: status.missingEpisodeCount,
  hasBackendScript: status.hasBackendScript,
  submittingJob,
  busy,
  canLeave: editor.canLeave,
  clearEditDraft: editor.clearEditDraft,
})

const {
  activeJob,
  scriptJobRunning,
  scriptJobFailed,
  outline,
  total,
  completedEpisodeCount,
  plannedEpisodeCount,
  showFullScriptCounter,
  elapsedLabel,
  writingEpisodeNumber,
  episode,
  currentOutlineEpisode,
  episodeWarnings,
  missingEpisodeCount,
  episodeLabel,
  displayEpisodeTitle,
  hasBackendScript,
  showEpisodeStatusIcons,
  isCurrentEpisodeRewriting,
  sidebarEpisodeTitle,
  episodeStatus,
  episodeStatusLabel,
  dismissJobError,
} = status

const {
  draft,
  structuredDraft,
  isStructuredEditing,
  structuredError,
  estimatedSeconds,
  dirty,
  wordCount,
  clearEditDraft,
  startEdit,
  selectEpisode,
  save,
} = editor

const {
  regenMode,
  regenFeedback,
  canRegenerateStory,
  canRewriteEpisode,
  regenOpen,
  regenTitle,
  regenDescription,
  regenWarning,
  openRegen,
  addEpisode,
  submitRegen,
  resumeMissingEpisodes,
} = regen
</script>

<template>
  <section class="studio-script" aria-label="剧本确认">
    <ScriptJobStatusBanner
      :running="scriptJobRunning"
      :failed="scriptJobFailed"
      :busy="busy"
      :job="activeJob ?? null"
      :show-full-script-counter="showFullScriptCounter"
      :completed-episode-count="completedEpisodeCount"
      :planned-episode-count="plannedEpisodeCount"
      :elapsed-label="elapsedLabel"
      :missing-episode-count="missingEpisodeCount"
      :can-rewrite-episode="canRewriteEpisode"
      :can-regenerate-story="canRegenerateStory"
      :has-backend-script="hasBackendScript"
      @resume-missing="resumeMissingEpisodes"
      @retry-rewrite="openRegen('episode')"
      @retry-story="openRegen('story')"
      @dismiss="dismissJobError"
    />

    <div class="script-editor">
      <aside class="script-episodes">
        <div class="script-episodes-heading">
          <h2>分集</h2>
          <span v-if="scriptJobRunning && showFullScriptCounter">{{ completedEpisodeCount }}/{{ total }} 集</span>
          <span v-else>{{ total }} 集</span>
        </div>
        <div ref="episodeList" class="script-episodes-list">
          <StudioEpisodeList :total="total" :active="number">
            <template #default="{ number: index }">
              <button
                type="button"
                class="script-episode"
                :class="{
                  'is-writing': showEpisodeStatusIcons && episodeStatus(index) === 'writing',
                  'is-pending': showEpisodeStatusIcons && episodeStatus(index) === 'pending',
                }"
                :aria-current="index === number ? 'true' : undefined"
                @click="selectEpisode(index)"
              >
                <span class="script-episode-index">{{ index }}</span>
                <span class="script-episode-name">{{ sidebarEpisodeTitle(index) }}</span>
                <span
                  v-if="showEpisodeStatusIcons"
                  class="script-episode-status"
                  :title="episodeStatusLabel(episodeStatus(index))"
                  :aria-label="episodeStatusLabel(episodeStatus(index))"
                >
                  <Loader2
                    v-if="episodeStatus(index) === 'writing'"
                    class="script-ep-icon is-writing"
                    :size="13"
                    aria-hidden="true"
                  />
                  <AlertTriangle
                    v-else-if="episodeStatus(index) === 'warning'"
                    class="script-ep-icon is-warning"
                    :size="13"
                    aria-hidden="true"
                  />
                  <Check
                    v-else-if="episodeStatus(index) === 'completed'"
                    class="script-ep-icon is-done"
                    :size="13"
                    aria-hidden="true"
                  />
                  <CircleDashed
                    v-else
                    class="script-ep-icon is-pending"
                    :size="12"
                    aria-hidden="true"
                  />
                </span>
              </button>
            </template>
          </StudioEpisodeList>
        </div>
        <div v-if="!project.readOnly" class="script-episodes-footer">
          <UiButton
            v-if="missingEpisodeCount > 0 && !scriptJobRunning"
            class="script-resume-episodes"
            variant="primary"
            size="sm"
            :disabled="busy"
            @click="resumeMissingEpisodes"
          >
            <template #leading><RefreshCw :size="14" aria-hidden="true" /></template>继续生成剩余 {{ missingEpisodeCount }} 集
          </UiButton>
          <UiButton
            class="script-add-episode"
            variant="outline"
            size="sm"
            :disabled="total === Number.MAX_SAFE_INTEGER || busy || (project.persisted && !hasBackendScript)"
            @click="addEpisode"
          >
            <template #leading><Plus :size="15" aria-hidden="true" /></template>新增一集
          </UiButton>
          <UiButton
            v-if="canRegenerateStory"
            class="script-regen-all"
            variant="secondary"
            size="sm"
            :disabled="busy"
            @click="openRegen('story')"
          >
            <template #leading><RotateCcw :size="14" aria-hidden="true" /></template>{{ hasBackendScript ? '重生成全剧' : '生成全剧剧本' }}
          </UiButton>
        </div>
      </aside>

      <section class="script-document" aria-labelledby="script-episode-title">
        <header class="script-document-head">
          <div class="script-document-heading">
            <div class="script-document-title" :class="{ 'is-editing': draft }">
              <h2 id="script-episode-title">
                <span class="script-document-index">{{ episodeLabel }}</span>
                <span v-if="!draft && displayEpisodeTitle">{{ displayEpisodeTitle }}</span>
              </h2>
              <div v-if="draft" class="script-title-field">
                <UiInput v-model="draft.title" :form="editFormId" aria-label="本集标题" required />
              </div>
            </div>
            <span v-if="episode.example" class="script-example">示例草稿</span>
            <span v-if="dirty" class="script-example">未保存</span>
          </div>
          <div class="script-document-actions">
            <span v-if="estimatedSeconds !== null" class="script-duration">约 {{ estimatedSeconds }} 秒</span>
            <span class="script-word-count">{{ wordCount }}字/20000字</span>
            <UiButton
              v-if="!project.readOnly && !draft && canRewriteEpisode"
              variant="outline"
              size="sm"
              :disabled="busy"
              @click="openRegen('episode')"
            >
              <template #leading><RefreshCw :size="14" aria-hidden="true" /></template>重写本集
            </UiButton>
            <UiButton
              v-if="!project.readOnly && !draft"
              size="sm"
              :disabled="busy || (project.persisted && !episode.script.trim())"
              @click="startEdit"
            >
              <template #leading><Pencil :size="15" aria-hidden="true" /></template>编辑
            </UiButton>
          </div>
        </header>

        <div
          v-if="!draft && (
            (!scriptJobRunning && missingEpisodeCount > 0)
            || episodeWarnings.length > 0
            || (!scriptJobRunning && !hasBackendScript && canRegenerateStory)
            || isCurrentEpisodeRewriting
          )"
          class="script-banners"
        >
          <UiAlert
            v-if="isCurrentEpisodeRewriting"
            tone="info"
            title="正在按最新要求重写本集剧本"
          >
            下方为上一版本内容，重写完成并落库后会自动替换为新版正文。
          </UiAlert>
          <UiAlert
            v-if="!scriptJobRunning && !hasBackendScript && canRegenerateStory"
            tone="info"
            title="该项目尚未生成剧本正文"
          >
            上次创建任务可能在大纲阶段中断；点击左侧「生成全剧剧本」即可直接重新生成。
          </UiAlert>
          <UiAlert
            v-if="!scriptJobRunning && missingEpisodeCount > 0"
            tone="warning"
            :title="`全剧大纲已保存，还有 ${missingEpisodeCount} 集待继续生成`"
          >
            已完成的分集均已安全落库；点击左侧「继续生成剩余分集」可从断点接着补写，不会覆盖已有集数。
          </UiAlert>
          <UiAlert
            v-if="episodeWarnings.length > 0"
            tone="warning"
            title="本集质量门提醒"
          >
            {{ episodeWarnings.join('；') }}
          </UiAlert>
        </div>

        <form v-if="draft" :id="editFormId" class="script-edit-form" @submit.prevent="save">
          <StructuredScriptEditor
            v-if="isStructuredEditing && structuredDraft"
            v-model="structuredDraft"
            :outline="outline"
          />
          <div v-else class="script-body-field">
            <UiTextarea v-model="draft.script" label="剧本正文" :rows="4" />
          </div>
          <div class="script-edit-actions">
            <span v-if="structuredError" class="script-edit-error" role="alert">{{ structuredError }}</span>
            <UiButton variant="ghost" @click="clearEditDraft">取消编辑</UiButton>
            <UiButton type="submit" variant="primary" :disabled="!dirty || !draft.title.trim() || !!structuredError || busy">
              <template #leading><Save :size="16" aria-hidden="true" /></template>保存本集
            </UiButton>
          </div>
        </form>
        <div v-else class="script-reading">
          <p v-if="episode.script" class="script-prose">{{ episode.script }}</p>

          <ScriptOutlinePreview
            v-else-if="currentOutlineEpisode"
            :episode-number="number"
            :outline-episode="currentOutlineEpisode"
            :outline="outline"
            :writing-episode-number="writingEpisodeNumber"
            :script-job-running="scriptJobRunning"
            :missing-episode-count="missingEpisodeCount"
            :busy="busy"
            @resume-missing="resumeMissingEpisodes"
          />

          <div v-else-if="scriptJobRunning && activeJob" class="script-planning-skeleton">
            <div class="script-skeleton-lines" aria-hidden="true">
              <span class="script-skeleton-line is-wide" />
              <span class="script-skeleton-line is-medium" />
              <span class="script-skeleton-line is-short" />
            </div>
          </div>

          <p v-else class="script-muted">暂无剧本正文</p>
        </div>
      </section>
    </div>

    <UiDialog v-model:open="regenOpen" :title="regenTitle" :description="regenDescription">
      <form :id="regenFormId" class="script-regen-form" @submit.prevent="submitRegen">
        <UiAlert v-if="regenWarning" tone="warning" :title="regenWarning" />
        <UiTextarea
          v-model="regenFeedback"
          :label="regenMode === 'append' ? '本集剧情方向（可选）' : '修改意见（可选）'"
          :rows="4"
          :maxlength="500"
          :placeholder="regenMode === 'story'
            ? '可留空直接重来；或说明整体方向，例如：悬疑节奏更快、反转更出人意料、减少拖沓过场'
            : regenMode === 'append'
              ? '可留空由 AI 自动承接上一集悬念续写；或写一句方向，例如：揭开房东真实身份，引入老物业管理员'
              : '可留空直接换一版重写；或说明本集修改点，例如：冲突提前到前3拍、对白更口语、结尾悬念更强'"
        />
      </form>
      <template #footer>
        <UiButton variant="ghost" :disabled="submittingJob" @click="regenOpen = false">取消</UiButton>
        <UiButton type="submit" :form="regenFormId" variant="primary" :loading="submittingJob" :disabled="busy">
          <template v-if="!submittingJob" #leading>
            <RotateCcw v-if="regenMode === 'story'" :size="15" aria-hidden="true" />
            <Plus v-else-if="regenMode === 'append'" :size="15" aria-hidden="true" />
            <RefreshCw v-else :size="15" aria-hidden="true" />
          </template>
          {{ regenMode === 'story' ? (hasBackendScript ? '开始重生成全剧' : '开始生成全剧') : regenMode === 'append' ? `开始续写第 ${total + 1} 集` : `开始重写第 ${number} 集` }}
        </UiButton>
      </template>
    </UiDialog>
  </section>
</template>

<style scoped>
.studio-script { display: flex; flex: 1; flex-direction: column; gap: 12px; min-height: 0; padding-top: 12px; }
.script-editor { display: grid; flex: 1; min-height: 0; overflow: hidden; grid-template-columns: minmax(180px, 236px) minmax(0, 1fr); align-items: stretch; border: 1px solid var(--border-subtle); border-radius: 8px; background: var(--color-surface); }
.script-episodes { display: grid; grid-template-rows: auto minmax(0, 1fr) auto; min-width: 0; min-height: 0; border-right: 1px solid var(--border-subtle); padding: 16px 12px; background: var(--surface-ghost); }
.script-episodes-list { min-height: 0; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; scrollbar-color: var(--border-control) transparent; }
.script-episodes-list :deep(.studio-episode-list ul) { display: grid; gap: 6px; }
.script-episodes-list :deep(.studio-episode-list ul li + li) { border-top: 0; }
.script-episodes-footer { display: grid; gap: 8px; margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--border-subtle); }
.script-add-episode, .script-regen-all { width: 100%; height: var(--control-height-sm); min-height: var(--control-height-sm); }
.script-regen-all { color: var(--color-text-secondary); }
.script-regen-all:hover:not(:disabled) { border-color: var(--gold-border); color: var(--color-gold-soft); }
.script-episodes-heading { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin: 0 4px 14px; }
.script-episodes-heading h2 { margin: 0; color: var(--color-text); font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.script-episodes-heading > span { color: var(--color-muted); font-size: 12px; font-variant-numeric: tabular-nums; }
.script-episode { position: relative; display: grid; grid-template-columns: 22px minmax(0, 1fr) auto; align-items: center; gap: 8px; width: 100%; min-height: 40px; padding: 8px 10px; border: 1px solid transparent; border-radius: 7px; color: var(--color-muted); text-align: left; transition: background .15s, border-color .15s, color .15s; }
.script-episode:hover { border-color: var(--border-subtle); background: var(--surface-hover); color: var(--color-text); }
.script-episode.is-writing:not([aria-current="true"]) { border-color: var(--gold-border-subtle); border-style: dashed; background: var(--gold-tint-subtle); color: var(--color-text); }
.script-episode.is-pending:not([aria-current="true"]) { opacity: .72; }
.script-episode[aria-current="true"] { border-color: var(--gold-border-subtle); background: linear-gradient(90deg, var(--gold-tint-strong), var(--gold-tint-subtle)); color: var(--color-gold-soft); opacity: 1; }
.script-episode[aria-current="true"]::before { position: absolute; top: 8px; bottom: 8px; left: -1px; width: 2px; border-radius: 2px; background: var(--color-gold); content: ''; }
.script-episode-index { color: inherit; text-align: center; font-variant-numeric: tabular-nums; font-size: 12px; }
.script-episode-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; }
.script-episode-status { display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }
.script-ep-icon.is-writing { color: var(--color-gold-soft); animation: script-spin 1.1s linear infinite; }
.script-ep-icon.is-warning { color: var(--color-gold-soft); }
.script-ep-icon.is-done { color: var(--color-success); opacity: .88; }
.script-ep-icon.is-pending { color: var(--color-muted); opacity: .55; }

.script-document { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.script-document-head { display: flex; flex-shrink: 0; flex-wrap: wrap; align-items: center; gap: 8px 16px; padding: 12px 16px; border-bottom: 1px solid var(--border-subtle); }
.script-document-heading { display: flex; flex: 1 1 110px; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; min-width: 0; }
.script-document-title { display: flex; align-items: center; gap: 8px; min-width: 0; max-width: 100%; }
.script-document-title.is-editing { flex: 1 1 190px; }
.script-document-heading h2 { display: flex; align-items: baseline; gap: 8px; min-width: 0; margin: 0; font-size: var(--font-size-body); font-weight: 500; line-height: 1.4; overflow-wrap: anywhere; }
.script-document-index { flex-shrink: 0; color: var(--color-gold-soft); font-size: 13px; white-space: nowrap; }
.script-title-field { flex: 1; min-width: 0; max-width: 320px; }
.script-title-field :deep(.ui-input) { height: var(--control-height-sm); padding-inline: 8px; }
.script-document-actions { display: flex; align-items: center; justify-content: flex-end; gap: 8px; min-height: var(--control-height-sm); margin-left: auto; }
.script-word-count { color: var(--color-muted); font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.script-duration { padding: 2px 8px; border-radius: 999px; background: var(--gold-tint); color: var(--color-gold-soft); font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.script-muted { color: var(--color-muted); }
.script-example { color: var(--color-gold-soft); font-size: 12px; }
.script-reading, .script-edit-form { padding: 16px; }
.script-banners { display: grid; flex-shrink: 0; gap: 8px; padding: 12px 16px 0; }
.script-resume-episodes { width: 100%; }
.script-reading { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; scrollbar-color: var(--border-control) transparent; }
.script-reading p { margin: 0; overflow-wrap: anywhere; white-space: pre-wrap; }
.script-prose { line-height: 1.9; }

.script-planning-skeleton {
  display: grid;
  gap: 18px;
  max-width: 680px;
  padding: 20px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: var(--surface-ghost);
}
.script-skeleton-lines { display: grid; gap: 10px; }
.script-skeleton-line {
  display: block;
  height: 11px;
  border-radius: 6px;
  background: linear-gradient(90deg, var(--surface-soft), var(--surface-active), var(--surface-soft));
  background-size: 200% 100%;
  animation: script-shimmer 1.6s ease-in-out infinite;
}
.script-skeleton-line.is-wide { width: 92%; }
.script-skeleton-line.is-medium { width: 74%; }
.script-skeleton-line.is-short { width: 48%; }

.script-edit-form { display: grid; flex: 1; min-height: 0; grid-template-rows: minmax(0, 1fr) auto; gap: 14px; }
.script-body-field { display: grid; min-height: 0; }
.script-body-field :deep(.ui-field) { grid-template-rows: auto minmax(0, 1fr); min-height: 0; }
.script-body-field :deep(.ui-textarea) { height: 100%; overflow-y: auto; resize: none; }
.script-edit-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px 12px; }
.script-edit-error { margin-right: auto; color: var(--color-error); font-size: 12px; }
.script-regen-form { display: grid; gap: 16px; }
.script-regen-form :deep(.ui-alert) { padding: 10px 12px; }
.script-regen-form :deep(.ui-alert strong) { font-size: 13px; font-weight: 400; line-height: 1.55; }

@keyframes script-spin {
  to { transform: rotate(360deg); }
}
@keyframes script-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

@media (max-width: 640px) {
  .script-editor { flex: 1 0 auto; overflow: visible; grid-template-columns: minmax(0, 1fr); }
  .script-episodes { max-height: 230px; border-right: 0; border-bottom: 1px solid var(--border-subtle); }
  .script-reading { overflow-y: visible; }
  .script-document-head { gap: 8px; padding-inline: 12px; }
}
</style>

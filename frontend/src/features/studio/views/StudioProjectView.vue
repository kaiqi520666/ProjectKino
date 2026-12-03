<script setup lang="ts">
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Check, Copy, Heading, Pencil, SlidersHorizontal, Sparkles, X } from 'lucide-vue-next'
import EmptyState from '@/components/business/EmptyState.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiInput from '@/components/ui/UiInput.vue'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import { cloneExampleProjectApi, getProjectDetail, renameProjectApi } from '../api'
import { useAssetExtractStore } from '../asset-extract-store'
import { useArtStylesStore } from '@/features/art-styles/art-styles-store'
import { contentLanguages, formatDurationLabel } from '../components/drama-creation'
import { isScriptJobType } from '../script-job-helpers'
import { useScriptJobStore } from '../script-job-store'
import StudioProjectSettingsDialog from '../components/StudioProjectSettingsDialog.vue'
import { useStoryboardJobStore } from '../storyboard-job-store'
import { useStudioStore } from '../studio-store'

const route = useRoute()
const router = useRouter()
const artStylesStore = useArtStylesStore()
const studio = useStudioStore()
const scriptJobs = useScriptJobStore()
const assetExtractJobs = useAssetExtractStore()
const storyboardJobs = useStoryboardJobStore()
const ui = useUiStore()
const loadingProject = ref(false)
const loadError = ref('')
const projectId = computed(() => String(route.params.projectId))
const project = computed(() => studio.getProject(projectId.value))
const scriptJobRunning = computed(() => Boolean(project.value && scriptJobs.isRunning(project.value.id)))
const assetExtractRunning = computed(() => Boolean(project.value && assetExtractJobs.isRunning(project.value.id)))
const settings = computed(() => project.value?.creation.settings)
const isReadOnly = computed(() => Boolean(project.value?.readOnly))
const settingsOpen = ref(false)
const cloningExample = ref(false)
const draftName = ref<string>()
const nameInput = useTemplateRef<{ focus: () => void; select: () => void }>('nameInput')
const renameTrigger = useTemplateRef<HTMLButtonElement>('renameTrigger')
const artStyle = computed(() => artStylesStore.getByCode(settings.value?.visualStyle))
const language = computed(() => contentLanguages.find(({ value }) => value === settings.value?.language)?.label)
const world = computed(() => project.value?.scriptResult?.outline?.world)
const steps = [
  { name: 'studio-script', label: '剧本确认' },
  { name: 'studio-assets', label: '资产生成' },
  { name: 'studio-storyboard', label: '分镜制作' },
] as const
const active = computed(() => route.name === 'studio-episode' ? 'studio-storyboard' : route.name)
const fillHeight = computed(() => active.value === 'studio-script' || active.value === 'studio-assets')

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

async function ensureProjectLoaded(id: string) {
  const existing = studio.getProject(id)
  if (existing && (!existing.persisted || existing.loadedDetail)) {
    const existingScriptJob = existing.activeJobs?.find((item) => isScriptJobType(item.jobType))
    if (existingScriptJob) {
      scriptJobs.trackScriptJob(existing.id, existingScriptJob)
    }
    const existingAssetJob = existing.activeJobs?.find((item) => item.jobType === 'assets_extract')
    if (existingAssetJob) {
      assetExtractJobs.trackExtractJob(existing.id, existingAssetJob)
    }
    for (const activeJob of existing.activeJobs ?? []) {
      storyboardJobs.trackStoryboardJob(existing.id, activeJob)
    }
    return
  }
  if (!UUID_RE.test(id)) {
    loadError.value = '项目不存在或链接无效'
    return
  }
  loadingProject.value = true
  loadError.value = ''
  try {
    const seq = studio.beginDetailFetch(id)
    const detail = await getProjectDetail(id)
    const hydrated = studio.hydrateProjectDetail(detail, seq)
    const activeScriptJob = hydrated.activeJobs?.find((item) => isScriptJobType(item.jobType))
    if (activeScriptJob) {
      scriptJobs.trackScriptJob(detail.id, activeScriptJob)
    }
    const activeAssetJob = hydrated.activeJobs?.find((item) => item.jobType === 'assets_extract')
    if (activeAssetJob) {
      assetExtractJobs.trackExtractJob(detail.id, activeAssetJob)
    }
    storyboardJobs.trackFromProjectDetail(detail)
  } catch (error) {
    loadError.value = apiErrorMessage(error)
  } finally {
    loadingProject.value = false
  }
}

watch(projectId, (id) => {
  if (id) void ensureProjectLoaded(id)
}, { immediate: true })

watch([() => project.value?.id, () => route.name === 'studio-episode'], () => {
  draftName.value = undefined
})

watch([project, active, scriptJobRunning, assetExtractRunning], ([value, step, scriptRunning, assetsRunning]) => {
  if (!value || value.loadedDetail === false) return
  if (step !== 'studio-script' && (!value.scriptConfirmed || scriptRunning)) {
    void router.replace({ name: 'studio-script', params: { projectId: value.id } })
    return
  }
  if (step === 'studio-storyboard' && assetsRunning) {
    void router.replace({ name: 'studio-assets', params: { projectId: value.id } })
  }
}, { immediate: true })

function isStepLocked(stepName: (typeof steps)[number]['name']) {
  if (stepName !== 'studio-script' && scriptJobRunning.value) return true
  if (stepName === 'studio-storyboard' && assetExtractRunning.value) return true
  return false
}

function handleStepClick(event: MouseEvent, stepName: (typeof steps)[number]['name']) {
  if (stepName !== 'studio-script' && scriptJobRunning.value) {
    event.preventDefault()
    ui.notify('剧本正在后台生成中，请等本轮完成后再进入下一步', 'info')
    return
  }
  if (stepName === 'studio-storyboard' && assetExtractRunning.value) {
    event.preventDefault()
    ui.notify('资产正在后台识别中，请等识别完成后再进入分镜制作', 'info')
  }
}

async function handleCloneExample() {
  const source = project.value
  if (!source || cloningExample.value) return
  cloningExample.value = true
  try {
    const clonedDetail = await cloneExampleProjectApi(source.id)
    studio.hydrateProjectDetail(clonedDetail)
    ui.notify(`已复制为「${clonedDetail.name}」，现在可以自由编辑`, 'success')
    const targetName = typeof route.name === 'string' ? route.name : 'studio-storyboard'
    const nextParams: Record<string, string | number> = { projectId: clonedDetail.id }
    if (targetName === 'studio-episode' && route.params.episode) {
      nextParams.episode = String(route.params.episode)
    }
    await router.push({ name: targetName, params: nextParams })
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    cloningExample.value = false
  }
}

async function startRename() {
  if (!settings.value || isReadOnly.value) return

  draftName.value = settings.value.name
  await nextTick()
  nameInput.value?.focus()
  nameInput.value?.select()
}

async function closeRename() {
  draftName.value = undefined
  await nextTick()
  renameTrigger.value?.focus()
}

async function saveName() {
  if (!project.value || draftName.value === undefined) return
  const clean = draftName.value.trim()
  if (!clean) return
  if (project.value.persisted) {
    try {
      await renameProjectApi(project.value.id, clean)
    } catch (error) {
      ui.notify(apiErrorMessage(error), 'error')
      return
    }
  }
  if (studio.renameProject(project.value.id, clean)) {
    void closeRename()
  }
}

function handleNameEscape(event: KeyboardEvent) {
  if (event.isComposing) return

  event.preventDefault()
  void closeRename()
}
</script>

<template>
  <div class="studio-project" :class="{ 'studio-project--fill-height': project && fillHeight, 'studio-project--script': project && active === 'studio-script', 'studio-project--episode': route.name === 'studio-episode' }">
    <template v-if="project && settings">
      <div v-if="isReadOnly" class="studio-example-banner" role="status">
        <span class="studio-example-banner-label">
          <Sparkles :size="14" aria-hidden="true" />
          官方示例（只读预览）
        </span>
        <UiButton
          variant="primary"
          size="xs"
          :loading="cloningExample"
          :disabled="cloningExample"
          @click="handleCloneExample"
        >
          <template v-if="!cloningExample" #leading><Copy :size="13" aria-hidden="true" /></template>
          {{ cloningExample ? '正在复制…' : '复制为我的项目' }}
        </UiButton>
      </div>
      <header v-if="route.name !== 'studio-episode'" class="studio-project-head">
        <form v-if="!isReadOnly && draftName !== undefined" class="studio-project-rename" @submit.prevent="saveName" @keydown.esc="handleNameEscape">
          <UiInput ref="nameInput" v-model="draftName" size="sm" aria-label="项目名称" required />
          <UiButton class="studio-project-rename-action" type="submit" variant="outline" size="sm" aria-label="保存项目名称" title="保存项目名称" :disabled="!draftName.trim()">
            <template #leading><Check :size="15" aria-hidden="true" /></template>
          </UiButton>
          <UiButton class="studio-project-rename-action" variant="ghost" size="sm" aria-label="取消修改项目名称" title="取消修改项目名称" @click="closeRename">
            <template #leading><X :size="15" aria-hidden="true" /></template>
          </UiButton>
        </form>
        <h1 v-else-if="isReadOnly" class="studio-project-name">
          <span class="studio-project-name-static" :title="settings.name">
            <Heading :size="16" aria-hidden="true" />
            <span>{{ settings.name }}</span>
          </span>
        </h1>
        <h1 v-else class="studio-project-name">
          <button ref="renameTrigger" type="button" class="studio-project-name-button" :aria-label="`修改项目名称：${settings.name}`" :title="settings.name" @click="startRename">
            <Heading :size="16" aria-hidden="true" />
            <span>{{ settings.name }}</span>
            <Pencil class="studio-project-name-pencil" :size="13" aria-hidden="true" />
          </button>
        </h1>
        <nav class="studio-project-nav" aria-label="项目制作步骤">
          <ol class="studio-steps">
            <li v-for="(step, index) in steps" :key="step.name">
              <RouterLink
                class="studio-step"
                :class="{ 'is-locked': isStepLocked(step.name) }"
                :to="{ name: step.name, params: { projectId: project.id } }"
                aria-current-value="step"
                :aria-current="active === step.name ? 'step' : undefined"
                :aria-disabled="isStepLocked(step.name) ? 'true' : undefined"
                @click="handleStepClick($event, step.name)"
              >
                <span class="studio-step-number" aria-hidden="true"><Check v-if="index === 0 && project.scriptConfirmed && active !== step.name && !scriptJobRunning" :size="14" /><template v-else>{{ index + 1 }}</template></span>
                {{ step.label }}
              </RouterLink>
            </li>
          </ol>
        </nav>
        <div class="studio-project-meta-wrap">
          <dl class="studio-project-meta">
            <div>
              <dt>比例</dt>
              <dd>{{ settings.ratio }}</dd>
            </div>
            <div>
              <dt>语言</dt>
              <dd>{{ language }}</dd>
            </div>
            <div v-if="artStyle" class="studio-project-style">
              <dt>画风</dt>
              <dd :title="artStyle.label">
                <img
                  v-if="artStyle.imageUrl"
                  :src="ossImageUrl(artStyle.imageUrl, 'thumb')"
                  alt=""
                  loading="lazy"
                  decoding="async"
                  @error="fallbackImgToOriginal($event, artStyle.imageUrl)"
                />
                <span>{{ artStyle.label }}</span>
              </dd>
            </div>
            <div v-if="world" class="studio-project-world" :title="world.baseline">
              <dt>时代</dt>
              <dd>{{ world.era }}</dd>
            </div>
            <div>
              <dt>集数</dt>
              <dd>{{ settings.episodeCount }} 集</dd>
            </div>
            <div v-if="settings.secondsPerEpisode">
              <dt>单集</dt>
              <dd>约 {{ formatDurationLabel(settings.secondsPerEpisode) }}</dd>
            </div>
          </dl>
          <UiButton
            v-if="!isReadOnly"
            class="studio-project-settings-btn"
            variant="outline"
            size="sm"
            aria-label="项目默认配置"
            title="修改画风、比例与默认模型"
            @click="settingsOpen = true"
          >
            <template #leading><SlidersHorizontal :size="13" aria-hidden="true" /></template>
            设置
          </UiButton>
        </div>
      </header>
      <StudioProjectSettingsDialog v-if="!isReadOnly" v-model:open="settingsOpen" :project="project" />
      <RouterView v-if="active === 'studio-script' || project.scriptConfirmed" :key="project.id" :project="project" />
    </template>
    <EmptyState v-else-if="loadingProject" title="正在加载项目..." description="正在从服务器读取剧本、资产与分镜数据。" />
    <EmptyState v-else title="找不到该项目" :description="loadError || '项目可能已被删除或你暂无访问权限。'" />
  </div>
</template>

<style scoped>
.studio-project { container-type: inline-size; width: 100%; padding: 24px 12px 44px; }
.studio-project--fill-height { display: flex; flex-direction: column; min-height: inherit; padding-bottom: 12px; }
.studio-project--script { height: calc(100dvh - 64px); overflow: hidden; }
.studio-project--script > .studio-project-head { flex-shrink: 0; }
.studio-project--episode { display: flex; flex-direction: column; height: calc(100dvh - 64px); min-height: 0; overflow: hidden; padding-block: 12px; }
.studio-project--episode > :last-child { flex: 1; min-height: 0; }
.studio-example-banner { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-shrink: 0; margin-bottom: 10px; padding: 7px 12px; border: 1px solid var(--gold-border-subtle); border-radius: var(--radius-control); background: var(--gold-tint); }
.studio-example-banner-label { display: inline-flex; align-items: center; gap: 6px; color: var(--color-gold-soft); font-size: 13px; font-weight: 500; }
.studio-project-name-static { display: flex; align-items: center; gap: 8px; max-width: 100%; min-height: 34px; }
.studio-project-name-static svg { flex-shrink: 0; color: var(--color-gold-soft); }
.studio-project-head {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-areas: "name" "meta" "steps";
  align-items: center;
  gap: 10px 12px;
  padding: 8px 12px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-panel);
  background: var(--color-surface);
}
.studio-project-name, .studio-project-rename { grid-area: name; min-width: 0; margin: 0; }
.studio-project-name { font-size: var(--font-size-body); line-height: 1.4; }
.studio-project-name-button { display: flex; align-items: center; gap: 8px; max-width: 100%; min-height: 34px; padding: 0; text-align: left; cursor: pointer; }
.studio-project-name-button svg { flex-shrink: 0; color: var(--color-gold-soft); }
.studio-project-name-button .studio-project-name-pencil { color: var(--color-muted); }
.studio-project-name-button:is(:hover, :focus-visible) .studio-project-name-pencil { color: var(--color-gold-soft); }
.studio-project-name span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.studio-project-rename { display: flex; align-items: center; gap: 4px; }
.studio-project-rename :deep(.ui-field) { flex: 1; min-width: 0; }
.studio-project-rename :deep(.ui-input) { min-width: 0; height: 34px; padding-inline: 8px; }
.studio-project-rename-action { flex: 0 0 32px; padding-inline: 0; }
.studio-project-nav { grid-area: steps; width: min(100%, 416px); justify-self: center; }
.studio-project-meta-wrap { grid-area: meta; display: flex; align-items: center; gap: 8px 10px; min-width: 0; max-width: 100%; }
.studio-project-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; min-width: 0; flex: 1; overflow: hidden; margin: 0; font-size: 12px; }
.studio-project-settings-btn { flex-shrink: 0; }
.studio-project-meta > div { display: flex; align-items: center; gap: 4px; min-width: 0; }
.studio-project-meta dt { flex-shrink: 0; color: var(--color-muted); }
.studio-project-meta dd { min-width: 0; margin: 0; color: var(--color-text); overflow-wrap: anywhere; }
.studio-project-style dd { display: flex; align-items: center; gap: 4px; }
.studio-project-world dd { max-width: 148px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.studio-project-style img { flex-shrink: 0; width: 24px; height: 16px; border-radius: 3px; object-fit: cover; }
.studio-steps { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: 0; padding: 0; list-style: none; }
.studio-step { display: flex; align-items: center; justify-content: center; gap: 8px; min-height: 44px; height: 100%; padding: 6px 8px; border: 1px solid var(--border-control); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-text); font-size: 13px; font-weight: 600; line-height: 1.35; text-align: center; word-break: keep-all; }
.studio-step:hover { border-color: var(--color-gold); color: var(--color-gold-soft); }
.studio-step.is-locked { opacity: .48; cursor: not-allowed; }
.studio-step.is-locked:hover { border-color: var(--border-control); color: var(--color-text); }
.studio-step:focus-visible { outline: 2px solid var(--color-gold); outline-offset: 2px; }
.studio-step[aria-current="step"] { border-color: var(--color-gold); background: var(--gold-tint); color: var(--color-gold-soft); }
.studio-step-number { display: grid; flex: 0 0 22px; place-items: center; width: 22px; height: 22px; border: 1px solid var(--border-control); border-radius: 50%; color: var(--color-muted); font-size: 12px; font-variant-numeric: tabular-nums; }
.studio-step[aria-current="step"] .studio-step-number { border-color: var(--color-gold); background: var(--color-gold); color: var(--color-ink); }
@container (min-width: 560px) {
  .studio-project-head { grid-template-columns: minmax(0, 1fr) minmax(0, 420px); grid-template-areas: "name meta" "steps steps"; }
  .studio-project-meta-wrap { justify-content: flex-end; }
  .studio-project-meta { justify-content: flex-end; }
}
@container (min-width: 1040px) {
  .studio-project-head { grid-template-columns: minmax(140px, 0.68fr) 336px minmax(0, 1.32fr); grid-template-areas: "name steps meta"; }
  .studio-project-meta-wrap { justify-content: flex-end; }
  .studio-project-meta { justify-content: flex-end; flex-wrap: wrap; }
  .studio-project-meta > div:not(.studio-project-style):not(.studio-project-world) { flex-shrink: 0; }
  .studio-project-style span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
}
@container (min-width: 1440px) {
  .studio-project-meta { flex-wrap: nowrap; white-space: nowrap; }
  .studio-project-world dd { max-width: 180px; }
}
@media (max-width: 760px) {
  .studio-project--script,
  .studio-project--episode { height: calc(100dvh - 58px); }
}
@media (max-width: 640px) {
  .studio-project--script,
  .studio-project--episode { height: auto; overflow: visible; }
}
@media (max-width: 420px) {
  .studio-steps { gap: 6px; }
  .studio-step { gap: 5px; padding-inline: 4px; }
  .studio-step-number { flex-basis: 18px; width: 18px; height: 18px; }
}
@container (max-width: 320px) {
  .studio-step { flex-direction: column; }
}
</style>

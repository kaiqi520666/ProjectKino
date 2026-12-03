<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, Clapperboard, LayoutDashboard, Trash2 } from 'lucide-vue-next'
import EmptyState from '@/components/business/EmptyState.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import PromoCarousel from '../components/PromoCarousel.vue'
import ToolEntryCard from '../components/ToolEntryCard.vue'
import ProjectCard from '@/features/projects/components/ProjectCard.vue'
import ProjectEditDialog, {
  type ProjectEditTarget,
} from '@/features/projects/components/ProjectEditDialog.vue'
import {
  resolveProjectAutoCoverUrl,
  resolveProjectCoverUrl,
  resolveProjectProgress,
} from '@/features/projects/project-progress'
import ScriptCreationPanel from '@/features/studio/components/ScriptCreationPanel.vue'
import { useArtStylesStore } from '@/features/art-styles/art-styles-store'
import { useBannersStore } from '@/features/banners/banners-store'
import type { DramaCreation } from '@/features/studio/components/drama-creation'
import { apiErrorMessage } from '@/lib/api-error'
import { createActionIdempotencyTracker } from '@/lib/http'
import {
  archiveProjectApi,
  getProjectDetail,
  listExampleProjects,
  listProjects,
  startGenerateProject,
} from '@/features/studio/api'
import type { ProjectSummaryOut } from '@/features/studio/api-types'
import { useScriptJobStore } from '@/features/studio/script-job-store'
import type { StudioProject } from '@/features/studio/studio-project'
import { useStudioStore } from '@/features/studio/studio-store'
import { useUiStore } from '@/stores/ui'
import type { PromoSlide } from '../components/promo-types'

const router = useRouter()
const artStylesStore = useArtStylesStore()
const bannersStore = useBannersStore()
const studio = useStudioStore()
const scriptJobs = useScriptJobStore()
const ui = useUiStore()
const creating = ref(false)
const createIdemTracker = createActionIdempotencyTracker()
const deleteOpen = ref(false)
const deleting = ref(false)
const projectToDelete = ref<StudioProject>()
const editOpen = ref(false)
const projectToEdit = ref<ProjectEditTarget | null>(null)

const projectPage = ref(1)
const projectPageSize = ref(8)
const exampleProjects = ref<ProjectSummaryOut[]>([])

const ownedProjects = computed(() => studio.projects.filter((item) => !item.readOnly))
const projectCount = computed(() => ownedProjects.value.length)

const pagedProjects = computed(() => {
  const start = (projectPage.value - 1) * projectPageSize.value
  return ownedProjects.value.slice(start, start + projectPageSize.value)
})

function openCanvas() {
  void router.push('/canvas')
}

function projectFallbackCoverUrl(style?: string): string {
  return artStylesStore.getCoverUrl(style)
}

const slides = computed<PromoSlide[]>(() =>
  bannersStore.items.map((item) => ({
    id: String(item.id),
    title: item.title,
    imageUrl: item.imageUrl,
    imageAlt: item.title,
    linkUrl: item.linkUrl || undefined,
  })),
)

const studioEntryImageUrl = computed(() => bannersStore.entryImages.studio)
const canvasEntryImageUrl = computed(() => bannersStore.entryImages.canvas)

onMounted(async () => {
  void bannersStore.ensureLoaded()
  const [summariesRes, examplesRes] = await Promise.allSettled([
    listProjects(),
    listExampleProjects(),
  ])
  if (summariesRes.status === 'fulfilled') {
    studio.syncProjectSummaries(summariesRes.value)
  }
  if (examplesRes.status === 'fulfilled') {
    exampleProjects.value = examplesRes.value
  }
})

function selectPromo(slide: PromoSlide) {
  const target = slide.linkUrl?.trim()
  if (!target) return
  if (/^https?:\/\//i.test(target)) {
    window.open(target, '_blank', 'noopener,noreferrer')
    return
  }
  if (target.startsWith('/')) {
    void router.push(target)
  }
}

function openProjectEdit(project: StudioProject) {
  projectToEdit.value = {
    id: project.id,
    name: project.creation.settings.name,
    visualStyle: project.creation.settings.visualStyle,
    coverUrl: project.coverUrl ?? null,
    coverKey: project.coverKey ?? null,
    autoCoverUrl: project.autoCoverUrl ?? null,
    persisted: project.persisted,
    assets: project.assets,
  }
  editOpen.value = true
}

function confirmProjectDeletion(project: StudioProject) {
  projectToDelete.value = project
  deleteOpen.value = true
}

async function deleteProject() {
  const target = projectToDelete.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    if (target.persisted) {
      await archiveProjectApi(target.id)
    }
    studio.removeProject(target.id)
    deleteOpen.value = false
    projectToDelete.value = undefined
    ui.notify(`已删除项目《${target.creation.settings.name}》`, 'success')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    deleting.value = false
  }
}

function projectStyleLabel(style?: string): string {
  return artStylesStore.getLabel(style)
}

function recentProjectCoverUrl(project: StudioProject): string {
  return resolveProjectCoverUrl({
    coverUrl: project.coverUrl,
    autoCoverUrl: resolveProjectAutoCoverUrl({
      autoCoverUrl: project.autoCoverUrl,
      assets: project.assets,
      storyboards: project.storyboards,
    }),
    styleCoverUrl: artStylesStore.getCoverUrl(project.creation.settings.visualStyle),
    visualStyle: project.creation.settings.visualStyle,
  }).url
}

function exampleProjectCoverUrl(project: ProjectSummaryOut): string {
  return resolveProjectCoverUrl({
    coverUrl: project.coverUrl,
    autoCoverUrl: project.autoCoverUrl,
    styleCoverUrl: artStylesStore.getCoverUrl(project.settings.visualStyle),
    visualStyle: project.settings.visualStyle,
  }).url
}

function exampleProjectProgress(project: ProjectSummaryOut) {
  return resolveProjectProgress({
    scriptConfirmed: project.scriptConfirmed,
    episodeCount: project.episodeCount,
    plannedEpisodeCount: project.plannedEpisodeCount ?? project.settings.episodeCount,
    assetCount: project.assetCount,
    assetImageReadyCount: project.assetImageReadyCount,
    storyboardEpisodeCount: project.storyboardEpisodeCount,
    clipCount: project.clipCount,
    clipVideoReadyCount: project.clipVideoReadyCount,
    composedEpisodeCount: project.composedEpisodeCount,
  })
}

function recentProjectProgress(project: StudioProject) {
  const stats = project.progressStats
  return resolveProjectProgress({
    scriptConfirmed: project.scriptConfirmed,
    episodeCount: stats?.episodeCount ?? Object.keys(project.episodes).length,
    plannedEpisodeCount: stats?.plannedEpisodeCount ?? project.creation.settings.episodeCount,
    assetCount: stats?.assetCount ?? (project.assets?.length ?? 0),
    assetImageReadyCount: stats?.assetImageReadyCount ?? (project.assets?.filter((a) => Boolean(a.imageUrl)).length ?? 0),
    storyboardEpisodeCount: stats?.storyboardEpisodeCount ?? Object.keys(project.storyboards ?? {}).length,
    clipCount: stats?.clipCount ?? 0,
    clipVideoReadyCount: stats?.clipVideoReadyCount ?? 0,
    composedEpisodeCount: stats?.composedEpisodeCount ?? 0,
  })
}

async function createDrama(input: DramaCreation) {
  if (creating.value) return
  creating.value = true
  let idemScope = ''
  try {
    const text = input.mode === 'story' ? input.story : await input.file.text()
    idemScope = `${input.mode}:${input.settings.name.trim()}:${text.slice(0, 120)}:${text.length}`
    const idempotencyKey = createIdemTracker.acquire(idemScope)
    const stylePrompt = artStylesStore.getPrompt(input.settings.visualStyle)
    const accepted = await startGenerateProject(
      {
        settings: stylePrompt ? { ...input.settings, visualStyleLabel: stylePrompt } : input.settings,
        mode: input.mode,
        text,
      },
      idempotencyKey,
    )
    createIdemTracker.release(idemScope)
    const detail = await getProjectDetail(accepted.projectId)
    studio.hydrateProjectDetail(detail)
    scriptJobs.trackScriptJob(accepted.projectId, accepted.job)
    void listProjects().then((summaries) => studio.syncProjectSummaries(summaries)).catch(() => {})
    await router.push({ name: 'studio-script', params: { projectId: accepted.projectId } })
  } catch (error) {
    if (idemScope) createIdemTracker.releaseOnError(idemScope, error)
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <div class="workspace-home">
    <PromoCarousel :slides="slides" @select="selectPromo" />
    <section class="dashboard-create" aria-labelledby="dashboard-create-title">
      <h1 id="dashboard-create-title">今天，拍点什么？</h1>
      <div class="dashboard-create-grid">
        <ScriptCreationPanel
          :busy="creating"
          :image-url="studioEntryImageUrl"
          @submit="createDrama"
        />
        <ToolEntryCard
          title="画布"
          description="自由连接每一帧"
          :icon="LayoutDashboard"
          :image-url="canvasEntryImageUrl"
          @select="openCanvas"
        />
      </div>
    </section>

    <section v-if="exampleProjects.length" class="dashboard-projects" aria-labelledby="dashboard-examples-title">
      <div class="dashboard-section-heading">
        <div class="dashboard-section-title">
          <h2 id="dashboard-examples-title">官方示例</h2>
          <span class="dashboard-section-count">{{ exampleProjects.length }}</span>
        </div>
      </div>

      <ul class="dashboard-projects-grid" aria-label="官方示例列表">
        <ProjectCard
          v-for="example in exampleProjects"
          :key="example.id"
          :id="example.id"
          :name="example.name"
          :cover-url="exampleProjectCoverUrl(example)"
          :fallback-cover-url="projectFallbackCoverUrl(example.settings.visualStyle)"
          :style-label="projectStyleLabel(example.settings.visualStyle)"
          :ratio="example.settings.ratio || '16:9'"
          :episode-count="example.plannedEpisodeCount ?? example.settings.episodeCount ?? example.episodeCount"
          :asset-count="example.assetCount"
          :updated-at="example.updatedAt"
          :progress="exampleProjectProgress(example)"
          highlight-badge="官方示例"
          :show-delete="false"
        />
      </ul>
    </section>

    <section class="dashboard-projects" aria-labelledby="dashboard-projects-title">
      <div class="dashboard-section-heading">
        <div class="dashboard-section-title">
          <h2 id="dashboard-projects-title">最近项目</h2>
          <span v-if="projectCount" class="dashboard-section-count">{{ projectCount }}</span>
        </div>
        <RouterLink to="/projects">全部<ArrowRight :size="14" aria-hidden="true" /></RouterLink>
      </div>

      <template v-if="projectCount">
        <ul class="dashboard-projects-grid" aria-label="最近项目列表">
          <ProjectCard
            v-for="project in pagedProjects"
            :key="project.id"
            :id="project.id"
            :name="project.creation.settings.name"
            :cover-url="recentProjectCoverUrl(project)"
            :fallback-cover-url="projectFallbackCoverUrl(project.creation.settings.visualStyle)"
            :style-label="projectStyleLabel(project.creation.settings.visualStyle)"
            :ratio="project.creation.settings.ratio || '16:9'"
            :episode-count="project.progressStats?.plannedEpisodeCount ?? project.creation.settings.episodeCount"
            :asset-count="project.progressStats?.assetCount ?? (project.assets?.length ?? 0)"
            :updated-at="project.updatedAt"
            :progress="recentProjectProgress(project)"
            show-edit
            @edit="openProjectEdit(project)"
            @delete="confirmProjectDeletion(project)"
          />
        </ul>

        <UiPagination
          v-if="projectCount > 8"
          v-model:page="projectPage"
          v-model:page-size="projectPageSize"
          :total="projectCount"
          :page-size-options="[8, 12, 16]"
          item-label="个项目"
        />
      </template>

      <EmptyState v-else title="暂无项目" description="新建短剧后，项目会出现在这里">
        <template #icon><Clapperboard :size="26" :stroke-width="1.3" /></template>
      </EmptyState>
    </section>

    <ProjectEditDialog
      v-model:open="editOpen"
      :project="projectToEdit"
    />

    <UiDialog
      v-model:open="deleteOpen"
      title="删除项目"
      :description="`确定删除《${projectToDelete?.creation.settings.name ?? ''}》吗？`"
    >
      <p class="dashboard-delete-note">删除后该项目将从你的项目列表中移除，无法继续查看或编辑；已消耗的积分不予退还。</p>
      <template #footer>
        <UiButton variant="ghost" :disabled="deleting" @click="deleteOpen = false">取消</UiButton>
        <UiButton variant="danger" :loading="deleting" :disabled="deleting" @click="deleteProject">
          <template v-if="!deleting" #leading><Trash2 :size="14" aria-hidden="true" /></template>
          确认删除
        </UiButton>
      </template>
    </UiDialog>
  </div>
</template>

<style scoped>
.workspace-home { width: 100%; padding: 20px 24px 40px; }
.dashboard-create { margin-top: 27px; }
.dashboard-create h1 { margin: 0 0 22px; font-size: 26px; font-weight: 600; line-height: 1.5; }
.dashboard-create-grid { display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr); gap: 18px; }
.dashboard-projects { margin-top: 42px; }
.dashboard-section-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding-bottom: 16px; border-bottom: 1px solid var(--border-subtle); }
.dashboard-section-title { display: inline-flex; align-items: center; gap: 9px; }
.dashboard-section-heading h2 { margin: 0; font-size: 18px; font-weight: 500; }
.dashboard-section-count { display: inline-flex; align-items: center; height: 20px; padding: 0 7px; border-radius: 999px; border: 1px solid var(--border-subtle); background: var(--surface-soft); color: var(--color-muted); font-size: 11px; font-variant-numeric: tabular-nums; }
.dashboard-section-heading a { display: inline-flex; align-items: center; gap: 7px; color: #8e8e99; font-size: 12px; }
.dashboard-section-heading a:hover { color: var(--color-gold-soft); }
.dashboard-projects-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 18px; margin: 20px 0 0; padding: 0; list-style: none; }
.dashboard-delete-note { margin: 0; color: var(--color-muted); font-size: 13px; line-height: 1.6; }
.dashboard-projects :deep(.empty-state) { min-height: 220px; }
.dashboard-projects :deep(.empty-state-icon) { border: 0; background: transparent; }
@media (max-width: 1360px) { .dashboard-projects-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 1200px) { .workspace-home { padding: 26px 28px 40px; } .dashboard-create-grid { gap: 14px; } }
@media (max-width: 960px) { .dashboard-projects-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; } }
@media (max-width: 760px) { .workspace-home { padding: 22px 20px 36px; } .dashboard-create { margin-top: 20px; } .dashboard-create h1 { font-size: 24px; margin-bottom: 18px; } .dashboard-projects { margin-top: 30px; } }
@media (max-width: 600px) { .dashboard-projects-grid { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 560px) { .dashboard-create-grid { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 360px) { .workspace-home { padding-inline: 14px; } .dashboard-create-grid { gap: 10px; } }
</style>

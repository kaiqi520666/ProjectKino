<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  Clapperboard,
  Plus,
  Search,
} from 'lucide-vue-next'
import EmptyState from '@/components/business/EmptyState.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import WorkspacePageHeader from '@/components/workspace/WorkspacePageHeader.vue'
import { apiErrorMessage } from '@/lib/api-error'
import {
  archiveProjectApi,
  listProjects,
} from '@/features/studio/api'
import type { ProjectMetaOut, ProjectSummaryOut } from '@/features/studio/api-types'
import { useArtStylesStore } from '@/features/art-styles/art-styles-store'
import { useStudioStore } from '@/features/studio/studio-store'
import { useUiStore } from '@/stores/ui'
import ProjectCard from '../components/ProjectCard.vue'
import ProjectEditDialog, {
  type ProjectEditTarget,
} from '../components/ProjectEditDialog.vue'
import {
  resolveProjectCoverUrl,
  resolveProjectProgress,
} from '../project-progress'

const router = useRouter()
const artStylesStore = useArtStylesStore()
const studio = useStudioStore()
const ui = useUiStore()

const loading = ref(false)
const projects = ref<ProjectSummaryOut[]>([])
const keyword = ref('')
const page = ref(1)
const pageSize = ref(12)

const editOpen = ref(false)
const projectToEdit = ref<ProjectEditTarget | null>(null)

const deleteOpen = ref(false)
const deleting = ref(false)
const projectToDelete = ref<ProjectSummaryOut>()

const filteredProjects = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  if (!q) return projects.value
  return projects.value.filter((item) => item.name.toLowerCase().includes(q))
})

const pagedProjects = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return filteredProjects.value.slice(start, start + pageSize.value)
})

watch(keyword, () => {
  page.value = 1
})

function styleLabel(style?: string): string {
  return artStylesStore.getLabel(style)
}

function projectCoverUrl(project: ProjectSummaryOut): string {
  return resolveProjectCoverUrl({
    coverUrl: project.coverUrl,
    autoCoverUrl: project.autoCoverUrl,
    styleCoverUrl: artStylesStore.getCoverUrl(project.settings.visualStyle),
    visualStyle: project.settings.visualStyle,
  }).url
}

function projectProgress(project: ProjectSummaryOut) {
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

async function fetchProjects() {
  loading.value = true
  try {
    const list = await listProjects()
    projects.value = list
    studio.syncProjectSummaries(list)
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void fetchProjects()
})

function openEdit(project: ProjectSummaryOut) {
  projectToEdit.value = {
    id: project.id,
    name: project.name,
    visualStyle: project.settings.visualStyle,
    coverUrl: project.coverUrl ?? null,
    coverKey: project.coverKey ?? null,
    autoCoverUrl: project.autoCoverUrl ?? null,
    persisted: true,
  }
  editOpen.value = true
}

function handleProjectSaved(res: ProjectMetaOut) {
  projects.value = projects.value.map((item) =>
    item.id === res.id
      ? {
          ...item,
          name: res.name,
          settings: res.settings,
          coverUrl: res.coverUrl ?? null,
          coverKey: res.coverKey ?? null,
          updatedAt: res.updatedAt,
        }
      : item,
  )
  studio.syncProjectSummaries(projects.value)
  projectToEdit.value = null
}

function confirmDelete(project: ProjectSummaryOut) {
  projectToDelete.value = project
  deleteOpen.value = true
}

async function submitDelete() {
  const target = projectToDelete.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    await archiveProjectApi(target.id)
    projects.value = projects.value.filter((item) => item.id !== target.id)
    studio.removeProject(target.id)
    deleteOpen.value = false
    projectToDelete.value = undefined
    ui.notify(`已删除项目《${target.name}》`, 'success')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    deleting.value = false
  }
}
</script>

<template>
  <section class="projects-page" aria-labelledby="projects-page-title">
    <WorkspacePageHeader title="全部项目" title-id="projects-page-title" :badge="projects.length">
      <template #icon><Clapperboard :size="19" :stroke-width="1.7" /></template>
      <template #actions>
        <div class="projects-search-wrap">
          <UiInput
            v-model="keyword"
            size="sm"
            clearable
            placeholder="搜索项目"
            aria-label="搜索项目"
          >
            <template #leading><Search :size="13" aria-hidden="true" /></template>
          </UiInput>
        </div>
        <UiButton variant="primary" size="sm" @click="router.push('/workspace')">
          <template #leading><Plus :size="15" aria-hidden="true" /></template>
          新建短剧
        </UiButton>
      </template>
    </WorkspacePageHeader>

    <p v-if="loading && !projects.length" class="projects-status">正在加载项目…</p>

    <EmptyState
      v-else-if="!projects.length"
      title="暂无项目"
      description="前往创作首页生成你的第一部短剧"
    >
      <template #icon><Clapperboard :size="26" :stroke-width="1.4" /></template>
      <UiButton variant="primary" size="sm" @click="router.push('/workspace')">
        <template #leading><Plus :size="15" aria-hidden="true" /></template>
        新建短剧
      </UiButton>
    </EmptyState>

    <p v-else-if="!filteredProjects.length" class="projects-status">未找到匹配项目</p>

    <template v-else>
      <ul class="projects-grid" aria-label="短剧项目列表">
        <ProjectCard
          v-for="project in pagedProjects"
          :key="project.id"
          :id="project.id"
          :name="project.name"
          :cover-url="projectCoverUrl(project)"
          :fallback-cover-url="artStylesStore.getCoverUrl(project.settings.visualStyle)"
          :style-label="styleLabel(project.settings.visualStyle)"
          :ratio="project.settings.ratio || '16:9'"
          :episode-count="project.plannedEpisodeCount ?? project.settings.episodeCount ?? project.episodeCount"
          :asset-count="project.assetCount"
          :updated-at="project.updatedAt"
          :progress="projectProgress(project)"
          show-edit
          @edit="openEdit(project)"
          @delete="confirmDelete(project)"
        />
      </ul>

      <UiPagination
        v-model:page="page"
        v-model:page-size="pageSize"
        :total="filteredProjects.length"
        :page-size-options="[12, 24, 48]"
        item-label="个项目"
      />
    </template>

    <ProjectEditDialog
      v-model:open="editOpen"
      :project="projectToEdit"
      @saved="handleProjectSaved"
    />

    <UiDialog
      v-model:open="deleteOpen"
      title="删除项目"
      :description="projectToDelete ? `确定删除《${projectToDelete.name}》吗？` : ''"
    >
      <template #footer>
        <UiButton variant="ghost" :disabled="deleting" @click="deleteOpen = false">取消</UiButton>
        <UiButton variant="danger" :disabled="deleting" :loading="deleting" @click="submitDelete">
          确认删除
        </UiButton>
      </template>
    </UiDialog>
  </section>
</template>

<style scoped>
.projects-page { width: 100%; padding: 20px 24px 40px; }
.projects-search-wrap { width: 204px; }
.projects-status { padding: 48px 0; text-align: center; color: var(--color-muted); font-size: var(--font-size-body); }
.projects-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 18px; margin: 20px 0 0; padding: 0; list-style: none; }
@media (max-width: 1360px) { .projects-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 960px) { .projects-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; } }
@media (max-width: 640px) {
  .projects-page { padding: 18px 16px 32px; }
  .projects-search { width: 100%; }
  .projects-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>

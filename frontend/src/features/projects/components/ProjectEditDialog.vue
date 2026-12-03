<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { Save } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import { useArtStylesStore } from '@/features/art-styles/art-styles-store'
import { getProjectDetail, updateProjectApi } from '@/features/studio/api'
import type { ProjectMetaOut } from '@/features/studio/api-types'
import type { StudioAsset } from '@/features/studio/studio-assets'
import { useStudioStore } from '@/features/studio/studio-store'
import { apiErrorMessage } from '@/lib/api-error'
import { useUiStore } from '@/stores/ui'
import { resolveProjectAutoCoverUrl } from '../project-progress'
import ProjectCoverField from './ProjectCoverField.vue'

export interface ProjectEditTarget {
  id: string
  name: string
  visualStyle?: string
  coverUrl?: string | null
  coverKey?: string | null
  autoCoverUrl?: string | null
  persisted?: boolean
  assets?: readonly StudioAsset[]
}

const props = defineProps<{
  project: ProjectEditTarget | null
}>()

const open = defineModel<boolean>('open', { required: true })

const emit = defineEmits<{
  saved: [meta: ProjectMetaOut]
}>()

const artStylesStore = useArtStylesStore()
const studio = useStudioStore()
const ui = useUiStore()

const formId = `${useId()}-project-edit-form`
const saving = ref(false)
const uploadingCover = ref(false)
const draftName = ref('')
const draftCoverUrl = ref<string | null>(null)
const draftCoverKey = ref<string | null>(null)
let detailLoadSeq = 0

const storeProject = computed(() => (props.project ? studio.getProject(props.project.id) : undefined))

const projectAssets = computed<readonly StudioAsset[]>(() => {
  if (props.project?.assets?.length) return props.project.assets
  return storeProject.value?.assets ?? []
})

const effectiveAutoCoverUrl = computed(() =>
  resolveProjectAutoCoverUrl({
    autoCoverUrl: props.project?.autoCoverUrl ?? storeProject.value?.autoCoverUrl,
    assets: projectAssets.value,
    storyboards: storeProject.value?.storyboards,
  }),
)

const styleCoverUrl = computed(() => artStylesStore.getCoverUrl(props.project?.visualStyle))

function syncFromProject() {
  const target = props.project
  if (!target) return
  draftName.value = target.name
  draftCoverUrl.value = target.coverUrl ?? null
  draftCoverKey.value = target.coverKey ?? null
}

async function ensureProjectAssetsLoaded(target: ProjectEditTarget) {
  if (target.persisted === false) return
  if (target.assets?.length) return
  const existing = studio.getProject(target.id)
  if (existing?.loadedDetail) return

  const seq = ++detailLoadSeq
  try {
    const detail = await getProjectDetail(target.id)
    if (seq !== detailLoadSeq || !open.value || props.project?.id !== target.id) return
    studio.hydrateProjectDetail(detail)
  } catch {
    // 列表页按需加载项目资产失败时，仍可继续使用个人素材库与本地上传。
  }
}

watch(
  [open, () => props.project],
  ([isOpen, target]) => {
    if (!isOpen || !target) return
    syncFromProject()
    void ensureProjectAssetsLoaded(target)
  },
)

async function submit() {
  const target = props.project
  const name = draftName.value.trim()
  if (!target || !name || saving.value || uploadingCover.value) return
  if (target.persisted === false) {
    const local = studio.getProject(target.id)
    if (local) {
      local.creation.settings = { ...local.creation.settings, name }
      local.coverUrl = draftCoverUrl.value
      local.coverKey = draftCoverKey.value
    }
    open.value = false
    ui.notify('项目信息已更新', 'success')
    return
  }
  saving.value = true
  try {
    const res = await updateProjectApi(target.id, {
      name,
      coverUrl: draftCoverUrl.value,
      coverKey: draftCoverKey.value,
    })
    studio.applyProjectMeta(target.id, res)
    emit('saved', res)
    open.value = false
    ui.notify('项目信息已更新', 'success')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UiDialog v-model:open="open" title="编辑项目">
    <form :id="formId" class="project-edit-form" @submit.prevent="submit">
      <UiInput v-model="draftName" label="项目名称" required autofocus />
      <ProjectCoverField
        v-model:cover-url="draftCoverUrl"
        v-model:cover-key="draftCoverKey"
        v-model:uploading="uploadingCover"
        :auto-cover-url="effectiveAutoCoverUrl"
        :style-cover-url="styleCoverUrl"
        :visual-style="project?.visualStyle"
        :project-assets="projectAssets"
        :disabled="saving"
      />
    </form>

    <template #footer>
      <UiButton variant="ghost" :disabled="saving" @click="open = false">取消</UiButton>
      <UiButton
        type="submit"
        :form="formId"
        variant="primary"
        :disabled="!draftName.trim() || saving || uploadingCover"
        :loading="saving"
      >
        <template v-if="!saving" #leading><Save :size="15" aria-hidden="true" /></template>
        保存
      </UiButton>
    </template>
  </UiDialog>
</template>

<style scoped>
.project-edit-form {
  display: grid;
  gap: 16px;
}
</style>

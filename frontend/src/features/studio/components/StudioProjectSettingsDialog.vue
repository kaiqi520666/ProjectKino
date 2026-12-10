<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { Music, Save } from 'lucide-vue-next'
import UiAlert from '@/components/ui/UiAlert.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import type { ImageAspectRatio } from '@/components/ui/image-types'
import { storeToRefs } from 'pinia'
import { useModelCatalogStore } from '@/stores/modelCatalog'
import { useUiStore } from '@/stores/ui'
import { apiErrorMessage } from '@/lib/api-error'
import { updateProjectApi } from '../api'
import type { ProjectMetaUpdatePayload } from '../api-types'
import {
  availableImageTiers,
  IMAGE_TIER_OPTIONS,
  modelMaxDuration,
  resolveDefaultImageModel,
  resolveDefaultVideoModel,
  resolveImageTierForModel,
  type ImageTier,
} from '../model-defaults'
import type { StudioProject } from '../studio-project'
import { useArtStylesStore } from '@/features/art-styles/art-styles-store'
import ProjectCoverField from '@/features/projects/components/ProjectCoverField.vue'
import { resolveProjectAutoCoverUrl } from '@/features/projects/project-progress'
import { useStudioStore } from '../studio-store'
import ArtStylePicker from './ArtStylePicker.vue'
import {
  defaultSegmentDuration,
  segmentDurations,
  videoRatios,
  type SegmentDuration,
} from './drama-creation'
import ImageModelPicker from './ImageModelPicker.vue'
import VideoModelPicker from './VideoModelPicker.vue'

const props = defineProps<{
  project: StudioProject
}>()

const open = defineModel<boolean>('open', { required: true })

const studio = useStudioStore()
const artStylesStore = useArtStylesStore()
const ui = useUiStore()
const modelCatalog = useModelCatalogStore()
const { imageModels, videoModels } = storeToRefs(modelCatalog)
const { ensureLoaded: ensureModelCatalog } = modelCatalog

const id = useId()
const formId = `${id}-form`
const saving = ref(false)
const uploadingCover = ref(false)

const coverUrl = ref<string | null>(null)
const coverKey = ref<string | null>(null)
const visualStyle = ref('')
const ratio = ref<ImageAspectRatio>('16:9')
const maxSegmentDuration = ref<SegmentDuration>(defaultSegmentDuration)
const backgroundMusic = ref(true)
const selectedImageModelId = ref('')
const selectedImageTier = ref<ImageTier>('1k')
const selectedVideoModelId = ref('')

const currentImageModel = computed(
  () => imageModels.value.find((m) => m.id === selectedImageModelId.value) ?? null,
)

const imageTierChoices = computed(() => {
  const allowed = availableImageTiers(currentImageModel.value)
  return IMAGE_TIER_OPTIONS.filter((opt) => allowed.includes(opt.value))
})

const effectiveAutoCoverUrl = computed(() =>
  resolveProjectAutoCoverUrl({
    autoCoverUrl: props.project.autoCoverUrl,
    assets: props.project.assets,
    storyboards: props.project.storyboards,
  }),
)

const styleCoverUrl = computed(() => artStylesStore.getCoverUrl(visualStyle.value))

function syncDraftFromProject() {
  const settings = props.project.creation.settings
  coverUrl.value = props.project.coverUrl ?? null
  coverKey.value = props.project.coverKey ?? null
  visualStyle.value = settings.visualStyle
  ratio.value = settings.ratio
  maxSegmentDuration.value = settings.maxSegmentDuration ?? defaultSegmentDuration
  backgroundMusic.value = settings.backgroundMusic ?? true

  const imgModel = resolveDefaultImageModel(imageModels.value, settings.imageModelId)
  selectedImageModelId.value = settings.imageModelId || imgModel?.id || ''
  selectedImageTier.value = resolveImageTierForModel(imgModel, settings.imageTier)

  const vidModel = resolveDefaultVideoModel(
    videoModels.value,
    maxSegmentDuration.value,
    settings.videoModelId,
  )
  selectedVideoModelId.value = settings.videoModelId || vidModel?.id || ''
}

watch(
  open,
  async (isOpen) => {
    if (!isOpen) return
    syncDraftFromProject()
    await ensureModelCatalog()
    if (open.value) syncDraftFromProject()
  },
)

watch(maxSegmentDuration, (cap) => {
  if (!open.value || !videoModels.value.length) return
  const current = videoModels.value.find((m) => m.id === selectedVideoModelId.value)
  if (cap >= 30 && (!current || modelMaxDuration(current) < 30)) {
    const resolved = resolveDefaultVideoModel(videoModels.value, 30)
    if (resolved) selectedVideoModelId.value = resolved.id
  } else if (!current) {
    const resolved = resolveDefaultVideoModel(videoModels.value, cap)
    if (resolved) selectedVideoModelId.value = resolved.id
  }
})

watch(selectedImageModelId, () => {
  if (!open.value) return
  selectedImageTier.value = resolveImageTierForModel(currentImageModel.value, selectedImageTier.value)
})

const hasChanges = computed(() => {
  const s = props.project.creation.settings
  return (
    (coverUrl.value ?? null) !== (props.project.coverUrl ?? null)
    || (coverKey.value ?? null) !== (props.project.coverKey ?? null)
    || visualStyle.value !== s.visualStyle
    || ratio.value !== s.ratio
    || maxSegmentDuration.value !== (s.maxSegmentDuration ?? defaultSegmentDuration)
    || backgroundMusic.value !== (s.backgroundMusic ?? true)
    || (selectedImageModelId.value || null) !== (s.imageModelId ?? null)
    || selectedImageTier.value !== (s.imageTier ?? '1k')
    || (selectedVideoModelId.value || null) !== (s.videoModelId ?? null)
  )
})

async function submit() {
  if (saving.value || uploadingCover.value) return
  if (!props.project.persisted) {
    props.project.coverUrl = coverUrl.value
    props.project.coverKey = coverKey.value
    props.project.creation.settings = {
      ...props.project.creation.settings,
      visualStyle: visualStyle.value,
      ratio: ratio.value,
      maxSegmentDuration: maxSegmentDuration.value,
      backgroundMusic: backgroundMusic.value,
      imageModelId: selectedImageModelId.value || undefined,
      imageTier: selectedImageTier.value,
      videoModelId: selectedVideoModelId.value || undefined,
    }
    open.value = false
    ui.notify('项目默认配置已更新', 'success')
    return
  }

  const stylePrompt = artStylesStore.getPrompt(visualStyle.value)
  const payload: ProjectMetaUpdatePayload = {
    coverUrl: coverUrl.value,
    coverKey: coverKey.value,
    visualStyle: visualStyle.value,
    visualStyleLabel: stylePrompt || null,
    ratio: ratio.value,
    maxSegmentDuration: maxSegmentDuration.value,
    backgroundMusic: backgroundMusic.value,
    imageModelId: selectedImageModelId.value || null,
    imageTier: selectedImageTier.value,
    videoModelId: selectedVideoModelId.value || null,
  }

  saving.value = true
  try {
    const updated = await updateProjectApi(props.project.id, payload)
    studio.applyProjectMeta(props.project.id, updated)
    open.value = false
    ui.notify('项目默认配置已更新', 'success')
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UiDialog
    v-model:open="open"
    title="项目默认配置"
    size="wide"
  >
    <form :id="formId" class="proj-settings-form" @submit.prevent="submit">
      <UiAlert
        tone="info"
        title="修改仅对后续新建或重绘的资产、分镜与视频生效，不会改动已生成的成片与素材。"
      />

      <ProjectCoverField
        v-model:cover-url="coverUrl"
        v-model:cover-key="coverKey"
        v-model:uploading="uploadingCover"
        :auto-cover-url="effectiveAutoCoverUrl"
        :style-cover-url="styleCoverUrl"
        :visual-style="visualStyle"
        :project-assets="project.assets ?? []"
        :disabled="saving"
      />

      <ArtStylePicker v-model="visualStyle" />

      <div class="proj-settings-row">
        <fieldset class="proj-settings-choice">
          <legend class="ui-label">视频比例</legend>
          <div class="proj-settings-segments proj-settings-ratios">
            <label v-for="item in videoRatios" :key="item">
              <input v-model="ratio" type="radio" :name="`${id}-ratio`" :value="item" />
              <span>{{ item }}</span>
            </label>
          </div>
        </fieldset>

        <div class="ui-field">
          <span class="ui-label">背景音乐</span>
          <div class="proj-settings-switch" :class="{ 'is-active': backgroundMusic }">
            <span class="proj-settings-switch-icon" aria-hidden="true">
              <Music :size="15" :stroke-width="1.8" />
            </span>
            <UiSwitch v-model="backgroundMusic" class="proj-settings-switch-control" label="生成背景音乐" />
          </div>
        </div>
      </div>

      <fieldset class="proj-settings-card">
        <legend class="proj-settings-card-title">默认模型</legend>
        <div class="proj-settings-card-body">
          <fieldset class="proj-settings-choice">
            <legend class="ui-label">单片段最长时长</legend>
            <div class="proj-settings-segments proj-settings-durations">
              <label v-for="duration in segmentDurations" :key="duration">
                <input
                  v-model="maxSegmentDuration"
                  type="radio"
                  :name="`${id}-duration`"
                  :value="duration"
                />
                <span>
                  <strong class="proj-settings-duration-main">{{ duration }} 秒</strong>
                </span>
              </label>
            </div>
          </fieldset>

          <div class="ui-field">
            <span class="ui-label">默认视频模型（按 {{ maxSegmentDuration }} 秒档自动匹配）</span>
            <VideoModelPicker
              v-model="selectedVideoModelId"
              :models="videoModels"
              :project-ratio="ratio"
              :min-max-duration="maxSegmentDuration === 30 ? 30 : undefined"
              placeholder="加载视频模型…"
              block
            />
          </div>

          <div class="proj-settings-image-grid">
            <div class="ui-field">
              <span class="ui-label">默认图片模型</span>
              <ImageModelPicker
                v-model="selectedImageModelId"
                :models="imageModels"
                :tier="selectedImageTier"
                placeholder="加载图片模型…"
                block
              />
            </div>

            <fieldset class="proj-settings-choice">
              <legend class="ui-label">默认图片清晰度</legend>
              <div
                class="proj-settings-segments proj-settings-tiers"
                :style="{ gridTemplateColumns: `repeat(${Math.max(1, imageTierChoices.length)}, minmax(0, 1fr))` }"
              >
                <label v-for="opt in imageTierChoices" :key="opt.value">
                  <input
                    v-model="selectedImageTier"
                    type="radio"
                    :name="`${id}-tier`"
                    :value="opt.value"
                  />
                  <span>{{ opt.label }}</span>
                </label>
              </div>
            </fieldset>
          </div>
        </div>
      </fieldset>
    </form>

    <template #footer>
      <UiButton variant="ghost" :disabled="saving" @click="open = false">取消</UiButton>
      <UiButton
        type="submit"
        :form="formId"
        variant="primary"
        :loading="saving"
        :disabled="saving || uploadingCover || !hasChanges"
      >
        <template v-if="!saving" #leading><Save :size="14" aria-hidden="true" /></template>
        保存配置
      </UiButton>
    </template>
  </UiDialog>
</template>

<style scoped>
.proj-settings-form {
  display: grid;
  gap: 18px;
}

.proj-settings-row {
  display: grid;
  grid-template-columns: minmax(0, 1.45fr) minmax(0, 1fr);
  gap: 12px;
  align-items: end;
}

.proj-settings-choice {
  margin: 0;
  padding: 0;
  border: 0;
  min-width: 0;
}

.proj-settings-choice > legend {
  margin-bottom: 8px;
  padding: 0;
}

.proj-settings-segments {
  display: grid;
  gap: 4px;
  padding: 3px;
  border: 1px solid var(--border-control);
  border-radius: var(--radius-control);
  background: var(--color-surface);
}

.proj-settings-ratios {
  grid-template-columns: repeat(5, minmax(0, 1fr));
}

.proj-settings-durations {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.proj-settings-segments label {
  position: relative;
  display: block;
  min-width: 0;
  cursor: pointer;
}

.proj-settings-segments input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.proj-settings-segments span {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: calc(var(--control-height-md) - 8px);
  padding: 2px 6px;
  border: 1px solid transparent;
  border-radius: 5px;
  color: var(--color-muted);
  font-size: 13px;
  line-height: 1.25;
  text-align: center;
  transition: border-color 140ms ease, background-color 140ms ease, color 140ms ease;
}

.proj-settings-segments label:hover span {
  color: var(--color-text);
  background: var(--surface-hover);
}

.proj-settings-duration-main {
  font-weight: 500;
}

.proj-settings-segments input:checked + span {
  border-color: var(--gold-border-subtle);
  background: var(--gold-tint);
  color: var(--color-gold-soft);
}

.proj-settings-segments input:focus-visible + span {
  outline: 2px solid var(--color-gold);
  outline-offset: -2px;
}

.proj-settings-switch {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: var(--control-height-md);
  padding: 0 12px;
  border: 1px solid var(--border-control);
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
  transition: border-color 150ms ease, background-color 150ms ease;
}

.proj-settings-switch:hover {
  border-color: var(--border-strong);
}

.proj-settings-switch.is-active {
  border-color: var(--gold-border);
  background: var(--gold-tint-subtle);
}

.proj-settings-switch-icon {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  flex-shrink: 0;
  border-radius: 6px;
  background: var(--surface-hover);
  color: var(--color-muted);
  transition: background-color 150ms ease, color 150ms ease;
}

.proj-settings-switch.is-active .proj-settings-switch-icon {
  background: var(--gold-tint);
  color: var(--color-gold-soft);
}

.proj-settings-switch-control {
  flex: 1;
  min-width: 0;
  min-height: 0;
}

.proj-settings-switch-control :deep(label) {
  flex: 1;
  color: var(--color-text-secondary);
  font-size: 13px;
  font-weight: 500;
}

.proj-settings-switch.is-active .proj-settings-switch-control :deep(label) {
  color: var(--color-text);
}

.proj-settings-card {
  min-width: 0;
  margin: 0;
  padding: 16px;
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--surface-ghost);
}

.proj-settings-card-title {
  float: left;
  width: 100%;
  margin: 0 0 14px;
  padding: 0;
  color: var(--color-text);
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.proj-settings-card-body {
  clear: left;
  display: grid;
  gap: 14px;
}

.proj-settings-image-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: 12px;
  align-items: end;
}

@media (max-width: 640px) {
  .proj-settings-row,
  .proj-settings-image-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

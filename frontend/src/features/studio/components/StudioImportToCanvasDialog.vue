<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { AlertCircle, CheckCircle2, Workflow } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiSegmented from '@/components/ui/UiSegmented.vue'
import UiSelect from '@/components/ui/UiSelect.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import {
  importStudioToCanvasApi,
  previewStudioCanvasImportApi,
  type StudioCanvasImportPreviewOut,
} from '@/features/canvas/api'
import { useCanvasStore } from '@/features/canvas/canvas-store'
import { apiErrorMessage } from '@/lib/api-error'
import { useUiStore } from '@/stores/ui'

const NEW_CANVAS_VALUE = '__new__'

const props = defineProps<{
  projectId: string
  projectName: string
  episodeNumber: number
  clip?: { backendId: string; index: number } | null
}>()

const open = defineModel<boolean>('open', { required: true })

const router = useRouter()
const ui = useUiStore()
const canvasStore = useCanvasStore()

const loading = ref(false)
const submitting = ref(false)
const loadError = ref('')
const preview = ref<StudioCanvasImportPreviewOut | null>(null)
const targetChoice = ref<string>(NEW_CANVAS_VALUE)
const newCanvasName = ref('')
const clipAction = ref<'update' | 'append'>('update')
const openAfterImport = ref(true)

const scope = computed<'episode' | 'clip'>(() => (props.clip ? 'clip' : 'episode'))

const dialogTitle = computed(() =>
  props.clip
    ? `导入片段 ${String(props.clip.index).padStart(2, '0')} 到画布`
    : `导入第 ${props.episodeNumber} 集分镜到画布`,
)

const targetOptions = computed(() => {
  const existing = (preview.value?.existingCanvases ?? []).map((canvas) => ({
    value: canvas.id,
    label: `${canvas.name}（${canvas.nodeCount} 节点）`,
  }))
  return [
    ...existing,
    { value: NEW_CANVAS_VALUE, label: '新建独立画布' },
  ]
})

const selectedExistingCanvas = computed(() =>
  (preview.value?.existingCanvases ?? []).find((c) => c.id === targetChoice.value) ?? null,
)

const isCreatingNew = computed(
  () => targetChoice.value === NEW_CANVAS_VALUE || !selectedExistingCanvas.value,
)

const episodeDiffStats = computed(() => {
  const data = preview.value
  if (!data) return { total: 0, newCount: 0, existingCount: 0 }
  if (isCreatingNew.value || !selectedExistingCanvas.value) {
    return { total: data.totalClips, newCount: data.totalClips, existingCount: 0 }
  }
  const imported = new Set(selectedExistingCanvas.value.importedClipIds)
  const existingCount = data.targetClipIds.filter((id) => imported.has(id)).length
  return {
    total: data.totalClips,
    newCount: Math.max(0, data.totalClips - existingCount),
    existingCount,
  }
})

const hasClipConflict = computed(() => {
  if (scope.value !== 'clip' || !props.clip || isCreatingNew.value || !selectedExistingCanvas.value) {
    return false
  }
  return selectedExistingCanvas.value.importedClipIds.includes(props.clip.backendId)
})

const canSubmit = computed(() => {
  if (loading.value || submitting.value || !preview.value) return false
  if (isCreatingNew.value && !newCanvasName.value.trim()) return false
  if (scope.value === 'episode') {
    if (preview.value.totalClips === 0) return false
    if (!isCreatingNew.value && episodeDiffStats.value.newCount === 0) return false
  }
  return true
})

async function loadPreview() {
  if (!props.projectId) return
  loading.value = true
  loadError.value = ''
  try {
    const res = await previewStudioCanvasImportApi({
      projectId: props.projectId,
      episodeNumber: props.episodeNumber,
      clipId: props.clip?.backendId,
    })
    preview.value = res
    newCanvasName.value = res.defaultCanvasName
    targetChoice.value = res.existingCanvases[0]?.id ?? NEW_CANVAS_VALUE
    clipAction.value = 'update'
  } catch (error) {
    loadError.value = apiErrorMessage(error)
    preview.value = null
  } finally {
    loading.value = false
  }
}

watch(
  () => open.value,
  (isOpen) => {
    if (isOpen) {
      void loadPreview()
    }
  },
)

async function submitImport() {
  if (!canSubmit.value || !preview.value) return
  submitting.value = true
  try {
    const res = await importStudioToCanvasApi({
      scope: scope.value,
      projectId: props.projectId,
      episodeNumber: props.episodeNumber,
      clipId: props.clip?.backendId,
      targetMode: isCreatingNew.value ? 'new' : 'existing',
      targetCanvasId: isCreatingNew.value ? undefined : selectedExistingCanvas.value?.id,
      canvasName: isCreatingNew.value ? newCanvasName.value.trim() : undefined,
      existingClipAction:
        scope.value === 'episode'
          ? 'skip'
          : (hasClipConflict.value ? clipAction.value : 'append'),
    })
    canvasStore.applyImportedSummary(res.canvas)
    open.value = false

    const parts: string[] = []
    if (res.addedClips) parts.push(`新增 ${res.addedClips} 个片段`)
    if (res.updatedClips) parts.push(`更新 ${res.updatedClips} 个片段`)
    if (res.skippedClips) parts.push(`跳过 ${res.skippedClips} 个已导入片段`)
    if (res.mergedAssetHistories) parts.push(`同步 ${res.mergedAssetHistories} 项资产历史图`)
    const summaryText = parts.length ? parts.join('，') : `已写入画布「${res.canvas.name}」`
    ui.notify(summaryText, 'success')

    if (openAfterImport.value) {
      void router.push({ name: 'canvas-editor', params: { canvasId: res.canvas.id } })
    }
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <UiDialog v-model:open="open" :title="dialogTitle">
    <div v-if="loading" class="studio-import-state">正在读取分集画布状态…</div>
    <div v-else-if="loadError" class="studio-import-alert is-error">
      <AlertCircle :size="15" aria-hidden="true" />
      <span>{{ loadError }}</span>
    </div>
    <div v-else-if="preview" class="studio-import-body">
      <UiSelect
        v-model="targetChoice"
        label="目标画布"
        :options="targetOptions"
        :disabled="submitting"
      />

      <UiInput
        v-if="isCreatingNew"
        v-model="newCanvasName"
        label="画布名称"
        placeholder="输入画布名称"
        maxlength="120"
        required
      />

      <div v-if="scope === 'episode'" class="studio-import-summary">
        <template v-if="episodeDiffStats.total === 0">
          <div class="studio-import-alert is-warn">
            <AlertCircle :size="15" aria-hidden="true" />
            <span>当前分集暂无片段可导入</span>
          </div>
        </template>
        <template v-else-if="!isCreatingNew && episodeDiffStats.newCount === 0">
          <div class="studio-import-alert is-warn">
            <AlertCircle :size="15" aria-hidden="true" />
            <span>本集 {{ episodeDiffStats.total }} 个片段均已导入该画布，可切换为「新建独立画布」或到单个片段选择「更新旧节点」</span>
          </div>
        </template>
        <template v-else>
          <div class="studio-import-alert is-info">
            <CheckCircle2 :size="15" aria-hidden="true" />
            <span>
              共 {{ episodeDiffStats.total }} 个片段 · 将新增 {{ episodeDiffStats.newCount }} 个<template v-if="episodeDiffStats.existingCount > 0">，跳过已导入 {{ episodeDiffStats.existingCount }} 个</template>
            </span>
          </div>
        </template>
      </div>

      <div v-else-if="hasClipConflict" class="studio-import-conflict">
        <span class="ui-label">该片段已在目标画布中</span>
        <UiSegmented
          v-model="clipAction"
          :options="[
            { value: 'update', label: '更新旧节点' },
            { value: 'append', label: '追加副本' },
          ]"
          size="sm"
          aria-label="已有片段处理方式"
        />
      </div>

      <UiSwitch
        v-model="openAfterImport"
        label="导入后立即打开画布"
        :disabled="submitting"
      />
    </div>

    <template #footer>
      <UiButton variant="ghost" :disabled="submitting" @click="open = false">取消</UiButton>
      <UiButton
        variant="primary"
        :loading="submitting"
        :disabled="!canSubmit"
        @click="submitImport"
      >
        <template v-if="!submitting" #leading><Workflow :size="15" aria-hidden="true" /></template>
        {{ isCreatingNew ? '新建画布并导入' : hasClipConflict && clipAction === 'update' ? '更新到画布' : '导入画布' }}
      </UiButton>
    </template>
  </UiDialog>
</template>

<style scoped>
.studio-import-state {
  padding: 20px 0;
  color: var(--color-muted);
  font-size: var(--font-size-body);
  text-align: center;
}

.studio-import-body {
  display: grid;
  gap: 14px;
}

.studio-import-conflict {
  display: grid;
  gap: 7px;
}

.studio-import-alert {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 11px;
  border-radius: 7px;
  border: 1px solid var(--border-subtle);
  background: rgb(255 255 255 / 3%);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.studio-import-alert svg {
  flex: none;
  margin-top: 2px;
}

.studio-import-alert.is-info {
  border-color: rgb(128 201 161 / 28%);
  background: rgb(128 201 161 / 8%);
  color: #bde6cf;
}

.studio-import-alert.is-warn {
  border-color: rgb(240 184 75 / 32%);
  background: rgb(240 184 75 / 9%);
  color: var(--color-gold-soft);
}

.studio-import-alert.is-error {
  border-color: rgb(239 146 146 / 32%);
  background: rgb(239 146 146 / 9%);
  color: var(--color-error);
}
</style>

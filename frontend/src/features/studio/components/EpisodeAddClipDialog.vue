<script setup lang="ts">
import { useId } from 'vue'
import { Plus, Sparkles } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import UiTextarea from '@/components/ui/UiTextarea.vue'
import type { StoryboardClip } from '../studio-storyboard'

defineProps<{
  clip?: StoryboardClip
  clipCount: number
  addClipMaxDuration: number
  addClipDurationPresets: number[]
  addClipBusy: boolean
  submittingAction: boolean
  episodeActionsLocked: boolean
}>()

const open = defineModel<boolean>('open', { required: true })
const feedback = defineModel<string>('feedback', { required: true })
const position = defineModel<'after' | 'end'>('position', { required: true })
const duration = defineModel<number>('duration', { required: true })

const emit = defineEmits<{
  createBlankClip: []
  submitAiAddClip: []
}>()

const addClipFormId = useId()
</script>

<template>
  <UiDialog
    v-model:open="open"
    title="新增片段"
    :description="`单片段时长支持 4–${addClipMaxDuration} 秒（跟随当前项目上限）。可用 AI 结合上下文生成，或直接创建空白片段。`"
  >
    <form :id="addClipFormId" class="episode-modal-form" @submit.prevent="emit('submitAiAddClip')">
      <UiTextarea
        v-model="feedback"
        label="片段内容 / 导演要求（可选）"
        :rows="4"
        :maxlength="500"
        placeholder="可留空由 AI 承接上一片段自然续写；或写一句剧情/画面意图，例如：补一段 6 秒悬念过渡，林晓推开档案室门，手电光扫过墙上的旧照片"
      />

      <div class="episode-add-grid">
        <div v-if="clip?.backendId" class="episode-add-field">
          <span class="ui-label">插入位置</span>
          <div class="episode-add-pills">
            <button
              type="button"
              class="episode-add-pill"
              :class="{ 'is-active': position === 'after' }"
              @click="position = 'after'"
            >
              当前片段后（片段 {{ clip.id + 1 }}）
            </button>
            <button
              type="button"
              class="episode-add-pill"
              :class="{ 'is-active': position === 'end' }"
              @click="position = 'end'"
            >
              本集末尾（片段 {{ clipCount + 1 }}）
            </button>
          </div>
        </div>

        <div class="episode-add-field">
          <span class="ui-label">目标时长（4–{{ addClipMaxDuration }} 秒）</span>
          <div class="episode-add-duration-row">
            <div class="episode-add-pills">
              <button
                v-for="sec in addClipDurationPresets"
                :key="sec"
                type="button"
                class="episode-add-pill"
                :class="{ 'is-active': duration === sec }"
                @click="duration = sec"
              >
                {{ sec }}s
              </button>
            </div>
            <label class="episode-add-duration-input">
              <input
                v-model.number="duration"
                type="number"
                min="4"
                :max="addClipMaxDuration"
                step="1"
                aria-label="自定义目标时长（秒）"
              />
              <span>秒</span>
            </label>
          </div>
        </div>
      </div>
    </form>
    <template #footer>
      <div class="episode-add-footer">
        <UiButton
          variant="outline"
          size="sm"
          :loading="addClipBusy"
          :disabled="addClipBusy || submittingAction || episodeActionsLocked"
          @click="emit('createBlankClip')"
        >
          <template #leading><Plus :size="14" aria-hidden="true" /></template>
          创建空白片段
        </UiButton>
        <div class="episode-add-footer-right">
          <UiButton variant="ghost" size="sm" :disabled="addClipBusy || submittingAction" @click="open = false">取消</UiButton>
          <UiButton
            type="submit"
            :form="addClipFormId"
            variant="primary"
            size="sm"
            :disabled="addClipBusy || submittingAction || episodeActionsLocked"
          >
            <template #leading><Sparkles :size="14" aria-hidden="true" /></template>
            AI 生成新片段
          </UiButton>
        </div>
      </div>
    </template>
  </UiDialog>
</template>

<style scoped>
.episode-modal-form { display: flex; flex-direction: column; gap: 12px; }
.episode-add-grid { display: flex; flex-direction: column; gap: 10px; }
.episode-add-field { display: flex; flex-direction: column; gap: 6px; }
.episode-add-duration-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.episode-add-pills { display: flex; flex-wrap: wrap; gap: 6px; }
.episode-add-pill {
  padding: 4px 10px;
  border: 1px solid var(--border-control);
  border-radius: 6px;
  background: var(--color-canvas);
  color: var(--color-muted);
  font-size: 12px;
  cursor: pointer;
  transition: border-color 140ms ease, color 140ms ease, background-color 140ms ease;
}
.episode-add-pill:hover { border-color: var(--gold-border); color: var(--color-text); }
.episode-add-pill.is-active { border-color: var(--color-gold); background: var(--gold-tint); color: var(--color-gold-soft); font-weight: 500; }
.episode-add-duration-input {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border: 1px solid var(--border-control);
  border-radius: 6px;
  background: var(--color-canvas);
  font-size: 12px;
  color: var(--color-muted);
}
.episode-add-duration-input input {
  width: 46px;
  border: 0;
  background: transparent;
  color: var(--color-text);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  text-align: center;
  outline: none;
}
.episode-add-footer { display: flex; align-items: center; justify-content: space-between; gap: 10px; width: 100%; }
.episode-add-footer-right { display: inline-flex; align-items: center; gap: 8px; }
</style>

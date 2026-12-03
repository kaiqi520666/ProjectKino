<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import UiAlert from '@/components/ui/UiAlert.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import { apiErrorMessage } from '@/lib/api-error'
import { useUiStore } from '@/stores/ui'
import { assistProjectStoryApi } from '../api'
import type { AssistStoryOut } from '../api-types'
import {
  maxStoryAssistGenres,
  storyAssistGenres,
  type StoryAssistGenre,
} from './drama-creation'

const props = defineProps<{
  visualStyle: string
  language: string
  hasExistingContent: boolean
}>()

const open = defineModel<boolean>('open', { required: true })

const emit = defineEmits<{
  generated: [result: AssistStoryOut]
}>()

const ui = useUiStore()
const selectedGenres = ref<StoryAssistGenre[]>([])
const generating = ref(false)
let requestSeq = 0

watch(open, (isOpen) => {
  if (!isOpen) {
    requestSeq += 1
    generating.value = false
  }
})

const reachedMax = computed(() => selectedGenres.value.length >= maxStoryAssistGenres)

function isSelected(genre: StoryAssistGenre): boolean {
  return selectedGenres.value.includes(genre)
}

function toggleGenre(genre: StoryAssistGenre) {
  if (generating.value) return
  if (isSelected(genre)) {
    selectedGenres.value = selectedGenres.value.filter((item) => item !== genre)
    return
  }
  if (reachedMax.value) return
  selectedGenres.value = [...selectedGenres.value, genre]
}

function clearSelection() {
  if (generating.value) return
  selectedGenres.value = []
}

async function generate() {
  if (generating.value || !selectedGenres.value.length) return
  const seq = ++requestSeq
  generating.value = true
  try {
    const result = await assistProjectStoryApi({
      genres: [...selectedGenres.value],
      visualStyle: props.visualStyle,
      language: props.language,
    })
    if (seq !== requestSeq || !open.value) return
    emit('generated', result)
    open.value = false
    ui.notify('已填入 AI 生成的项目名称与故事梗概', 'success')
  } catch (error) {
    if (seq !== requestSeq || !open.value) return
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    if (seq === requestSeq) {
      generating.value = false
    }
  }
}
</script>

<template>
  <UiDialog v-model:open="open" title="AI 帮写">
    <div class="story-assist-body">
      <UiAlert
        v-if="hasExistingContent"
        tone="info"
        title="生成后将直接覆盖当前的项目名称与故事梗概。"
      />

      <div class="story-assist-header">
        <span class="ui-label">选择题材（最多 {{ maxStoryAssistGenres }} 个）</span>
        <div class="story-assist-meta">
          <span class="story-assist-count">{{ selectedGenres.length }} / {{ maxStoryAssistGenres }}</span>
          <UiButton
            v-if="selectedGenres.length"
            variant="ghost"
            size="xs"
            :disabled="generating"
            @click="clearSelection"
          >
            清空
          </UiButton>
        </div>
      </div>

      <div class="story-assist-grid" role="group" aria-label="题材类型">
        <button
          v-for="genre in storyAssistGenres"
          :key="genre"
          type="button"
          class="story-assist-pill"
          :class="{ 'is-selected': isSelected(genre) }"
          :aria-pressed="isSelected(genre)"
          :disabled="generating || (!isSelected(genre) && reachedMax)"
          @click="toggleGenre(genre)"
        >
          {{ genre }}
        </button>
      </div>
    </div>

    <template #footer>
      <UiButton variant="ghost" :disabled="generating" @click="open = false">取消</UiButton>
      <UiButton
        variant="primary"
        :loading="generating"
        :disabled="generating || !selectedGenres.length"
        @click="generate"
      >
        <template v-if="!generating" #leading><Sparkles :size="14" aria-hidden="true" /></template>
        {{ generating ? '正在生成…' : '生成故事' }}
      </UiButton>
    </template>
  </UiDialog>
</template>

<style scoped>
.story-assist-body {
  display: grid;
  gap: 14px;
}

.story-assist-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.story-assist-meta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.story-assist-count {
  color: var(--color-muted);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.story-assist-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 8px;
}

.story-assist-pill {
  min-height: 34px;
  padding: 0 8px;
  border: 1px solid var(--border-control);
  border-radius: var(--radius-control);
  background: var(--color-surface);
  color: var(--color-muted);
  font-size: 13px;
  cursor: pointer;
  transition: border-color 140ms ease, background-color 140ms ease, color 140ms ease, opacity 140ms ease;
}

.story-assist-pill:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--surface-hover);
  color: var(--color-text);
}

.story-assist-pill.is-selected {
  border-color: var(--gold-border-subtle);
  background: var(--gold-tint);
  color: var(--color-gold-soft);
  font-weight: 500;
}

.story-assist-pill:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}

.story-assist-pill:focus-visible {
  outline: 2px solid var(--color-gold);
  outline-offset: -2px;
}

@media (max-width: 540px) {
  .story-assist-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}
</style>

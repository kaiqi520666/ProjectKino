<script setup lang="ts">
import { computed } from 'vue'
import { Clock, Loader2, RefreshCw, Sparkles } from 'lucide-vue-next'
import UiButton from '@/components/ui/UiButton.vue'
import type { BackendOutline, BackendOutlineEpisode } from '../api-types'

const props = defineProps<{
  episodeNumber: number
  outlineEpisode: BackendOutlineEpisode
  outline?: BackendOutline | null
  writingEpisodeNumber: number | null
  scriptJobRunning: boolean
  missingEpisodeCount: number
  busy: boolean
}>()

defineEmits<{
  'resume-missing': []
}>()

const outlineCharacters = computed(() => {
  const ids = props.outlineEpisode.characterIds ?? []
  const byId = new Map((props.outline?.characters ?? []).map((item) => [item.id, item]))
  return ids.map((id) => ({
    id,
    name: byId.get(id)?.name || id,
    role: byId.get(id)?.role || '',
  }))
})

const outlineScenes = computed(() => {
  const ids = props.outlineEpisode.sceneIds ?? []
  const byId = new Map((props.outline?.scenes ?? []).map((item) => [item.id, item]))
  return ids.map((id) => {
    const item = byId.get(id)
    return {
      id,
      name: item?.name || id,
      meta: item ? `${item.kind} · ${item.time}` : '',
    }
  })
})

const outlineProps = computed(() => {
  const ids = props.outlineEpisode.propIds ?? []
  const byId = new Map((props.outline?.props ?? []).map((item) => [item.id, item]))
  return ids.map((id) => ({
    id,
    name: byId.get(id)?.name || id,
    role: byId.get(id)?.role || '',
  }))
})
</script>

<template>
  <article class="script-outline-preview">
    <div class="script-outline-status">
      <span
        class="script-outline-badge"
        :class="{ 'is-writing': writingEpisodeNumber === episodeNumber }"
      >
        <Loader2 v-if="writingEpisodeNumber === episodeNumber" class="script-live-spinner" :size="13" aria-hidden="true" />
        <Clock v-else-if="scriptJobRunning" :size="13" aria-hidden="true" />
        <Sparkles v-else :size="13" aria-hidden="true" />
        <template v-if="writingEpisodeNumber === episodeNumber">
          正在撰写第 {{ episodeNumber }} 集正文，完成后自动展示
        </template>
        <template v-else-if="scriptJobRunning">
          排队撰写中 · 先预览本集分集大纲
        </template>
        <template v-else>
          本集正文尚未生成 · 分集大纲预览
        </template>
      </span>
      <UiButton
        v-if="!scriptJobRunning && missingEpisodeCount > 0"
        variant="outline"
        size="sm"
        :disabled="busy"
        @click="$emit('resume-missing')"
      >
        <template #leading><RefreshCw :size="13" aria-hidden="true" /></template>继续生成剩余 {{ missingEpisodeCount }} 集
      </UiButton>
    </div>

    <div v-if="outlineEpisode.summary" class="script-outline-section">
      <h3>本集梗概</h3>
      <p>{{ outlineEpisode.summary }}</p>
    </div>

    <div
      v-if="outlineEpisode.hook || outlineEpisode.suspense || outlineEpisode.ending"
      class="script-outline-grid"
    >
      <div v-if="outlineEpisode.hook" class="script-outline-card">
        <h3>开场钩子</h3>
        <p>{{ outlineEpisode.hook }}</p>
      </div>
      <div v-if="outlineEpisode.suspense" class="script-outline-card">
        <h3>中段悬念</h3>
        <p>{{ outlineEpisode.suspense }}</p>
      </div>
      <div v-if="outlineEpisode.ending" class="script-outline-card">
        <h3>结尾钩子</h3>
        <p>{{ outlineEpisode.ending }}</p>
      </div>
    </div>

    <div
      v-if="outlineCharacters.length || outlineScenes.length || outlineProps.length"
      class="script-outline-tags"
    >
      <div v-if="outlineCharacters.length" class="script-outline-tag-group">
        <h4>出场角色</h4>
        <ul>
          <li v-for="item in outlineCharacters" :key="item.id" :title="item.role || item.id">
            <span>{{ item.name }}</span>
            <small>{{ item.id }}</small>
          </li>
        </ul>
      </div>
      <div v-if="outlineScenes.length" class="script-outline-tag-group">
        <h4>涉及场景</h4>
        <ul>
          <li v-for="item in outlineScenes" :key="item.id" :title="item.meta || item.id">
            <span>{{ item.name }}</span>
            <small v-if="item.meta">{{ item.meta }}</small>
          </li>
        </ul>
      </div>
      <div v-if="outlineProps.length" class="script-outline-tag-group">
        <h4>关键道具</h4>
        <ul>
          <li v-for="item in outlineProps" :key="item.id" :title="item.role || item.id">
            <span>{{ item.name }}</span>
            <small>{{ item.id }}</small>
          </li>
        </ul>
      </div>
    </div>
  </article>
</template>

<style scoped>
.script-outline-preview { display: grid; gap: 16px; max-width: 820px; }
.script-outline-status { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; }
.script-outline-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border: 1px solid var(--border-subtle);
  border-radius: 999px;
  background: rgb(255 255 255 / 3%);
  color: var(--color-muted);
  font-size: 12px;
}
.script-outline-badge.is-writing {
  border-color: rgb(240 184 75 / 32%);
  background: rgb(240 184 75 / 10%);
  color: var(--color-gold-soft);
}
.script-live-spinner { flex-shrink: 0; color: var(--color-gold-soft); animation: script-spin 1.1s linear infinite; }
.script-outline-section {
  display: grid;
  gap: 6px;
  padding: 14px 16px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: rgb(255 255 255 / 2%);
}
.script-outline-section h3, .script-outline-card h3 { margin: 0; color: var(--color-gold-soft); font-size: 12px; font-weight: 600; letter-spacing: .02em; }
.script-outline-section p, .script-outline-card p { margin: 0; color: var(--color-text); font-size: 14px; line-height: 1.75; overflow-wrap: anywhere; white-space: pre-wrap; }
.script-outline-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }
.script-outline-card {
  display: grid;
  align-content: start;
  gap: 6px;
  padding: 12px 14px;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: rgb(255 255 255 / 1.8%);
}
.script-outline-tags { display: grid; gap: 12px; padding-top: 4px; }
.script-outline-tag-group { display: grid; gap: 6px; }
.script-outline-tag-group h4 { margin: 0; color: var(--color-muted); font-size: 12px; font-weight: 500; }
.script-outline-tag-group ul { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; padding: 0; list-style: none; }
.script-outline-tag-group li {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border: 1px solid var(--border-subtle);
  border-radius: 999px;
  background: rgb(255 255 255 / 2.5%);
  color: var(--color-text);
  font-size: 12px;
}
.script-outline-tag-group li small { color: var(--color-muted); font-size: 11px; }
@keyframes script-spin {
  to { transform: rotate(360deg); }
}
</style>

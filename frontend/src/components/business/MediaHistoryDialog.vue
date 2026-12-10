<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Download, Film, Play, Trash2 } from 'lucide-vue-next'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialog from '@/components/ui/UiDialog.vue'
import { buildDownloadFilename, downloadMediaUrl } from '@/lib/media-download'
import { fallbackImgToOriginal, ossImageUrl, ossVideoSnapshotUrl } from '@/lib/oss-media'

export interface MediaHistoryItem {
  id: string
  url: string
  key?: string | null
  name?: string
  source?: 'ai' | 'upload' | 'rescue'
  jobId?: string | null
  modelId?: string | null
  tier?: string | null
  resolution?: string | null
  ratio?: string | null
  duration?: number | null
  createdAt?: string | null
}

const props = withDefaults(
  defineProps<{
    kind: 'image' | 'video'
    title: string
    downloadPrefix?: string
    items: readonly MediaHistoryItem[]
    currentUrl?: string
    selecting?: boolean
    deletingId?: string | null
    deletable?: boolean
    modelNames?: Readonly<Record<string, string>>
  }>(),
  {
    downloadPrefix: undefined,
    currentUrl: undefined,
    selecting: false,
    deletingId: null,
    deletable: false,
    modelNames: undefined,
  },
)

const emit = defineEmits<{
  select: [item: MediaHistoryItem]
  delete: [item: MediaHistoryItem]
}>()

const open = defineModel<boolean>('open', { default: false })
const selectedId = ref<string>()
const playingVideoId = ref<string | null>(null)
const downloading = ref(false)
const failedVideoSnapshots = ref<Record<string, true>>({})

const reversedItems = computed(() => [...props.items].reverse())

const selected = computed<MediaHistoryItem | undefined>(() => {
  if (!reversedItems.value.length) return undefined
  if (selectedId.value) {
    const found = reversedItems.value.find((item) => item.id === selectedId.value)
    if (found) return found
  }
  const active = props.currentUrl
    ? reversedItems.value.find((item) => item.url === props.currentUrl)
    : undefined
  return active ?? reversedItems.value[0]
})

const previewImages = computed(() =>
  reversedItems.value.map((item) => ({
    src: item.url,
    title: displayLabel(item),
    downloadName: downloadName(item),
  })),
)

watch(open, (visible) => {
  playingVideoId.value = null
  if (!visible) return
  const active = props.currentUrl
    ? reversedItems.value.find((item) => item.url === props.currentUrl)
    : undefined
  selectedId.value = active?.id ?? reversedItems.value[0]?.id
})

watch(selectedId, () => {
  playingVideoId.value = null
})

watch(
  () => props.items,
  (next) => {
    if (!open.value) return
    if (!next.length) {
      selectedId.value = undefined
      return
    }
    if (selectedId.value && next.some((item) => item.id === selectedId.value)) return
    const active = props.currentUrl ? next.find((item) => item.url === props.currentUrl) : undefined
    selectedId.value = active?.id ?? next.at(-1)?.id
  },
)

function isCurrent(item?: MediaHistoryItem): boolean {
  return !!item && !!props.currentUrl && item.url === props.currentUrl
}

function sourceLabel(source?: MediaHistoryItem['source']): string {
  if (source === 'upload') return '本地上传'
  if (source === 'rescue') return '后台补录'
  return 'AI 生成'
}

function displayLabel(item: MediaHistoryItem): string {
  if (item.modelId) {
    const mapped = props.modelNames?.[item.modelId]
    if (mapped) return mapped
    return item.modelId
  }
  if (item.source === 'upload') return '本地上传'
  if (item.source === 'rescue') return '后台补录'
  if (item.name?.trim()) return item.name.trim()
  return props.kind === 'image' ? '历史图片' : '历史视频'
}

function formatTier(tier?: string | null): string | null {
  if (!tier) return null
  if (tier.toLowerCase() === 'web') return 'Web'
  return tier.toUpperCase()
}

function formatMetaChips(item: MediaHistoryItem): string[] {
  const chips: string[] = []
  if (item.source === 'rescue') chips.push('补录')
  else if (item.source === 'upload' && item.modelId) chips.push('上传')
  const tier = formatTier(item.tier)
  if (tier) chips.push(tier)
  if (item.resolution) chips.push(item.resolution)
  if (item.ratio) chips.push(item.ratio)
  if (typeof item.duration === 'number' && Number.isFinite(item.duration) && item.duration > 0) {
    chips.push(`${item.duration.toFixed(1).replace(/\.0$/, '')}s`)
  }
  return chips
}

function formatTime(iso?: string | null): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function confirmSelect() {
  if (!selected.value || isCurrent(selected.value) || props.selecting) return
  emit('select', selected.value)
}

function versionOf(item: MediaHistoryItem): number {
  const index = props.items.findIndex((entry) => entry.id === item.id)
  return index >= 0 ? index + 1 : 1
}

function downloadName(item: MediaHistoryItem): string {
  const fallbackBase = props.title
    .replace(/\s*[·•-]\s*历史(?:图片|视频)\s*$/u, '')
    .replace(/^历史(?:图片|视频)$/u, '')
    .trim()
  const base = props.downloadPrefix?.trim() || fallbackBase || (props.kind === 'image' ? 'image' : 'video')
  return buildDownloadFilename([base, `v${versionOf(item)}`], {
    fallback: props.kind === 'image' ? 'image' : 'video',
    timestamp: item.createdAt || new Date(),
  })
}

async function handleDownload(item: MediaHistoryItem) {
  if (!item.url || downloading.value) return
  downloading.value = true
  try {
    await downloadMediaUrl(item.url, downloadName(item))
  } finally {
    downloading.value = false
  }
}
</script>

<template>
  <UiDialog v-model:open="open" :title="title" size="wide">
    <div v-if="reversedItems.length" class="media-history">
      <div class="media-history-list" role="list" :aria-label="title">
        <div
          v-for="(item, idx) in reversedItems"
          :key="item.id"
          role="listitem"
          class="media-history-row"
          :class="{ 'is-selected': selected?.id === item.id, 'is-current': isCurrent(item) }"
        >
          <button
            type="button"
            class="media-history-item"
            :aria-pressed="selected?.id === item.id"
            @click="selectedId = item.id"
          >
            <span class="media-history-thumb">
              <img
                v-if="kind === 'image'"
                :src="ossImageUrl(item.url, 'thumb')"
                alt=""
                loading="lazy"
                decoding="async"
                @error="fallbackImgToOriginal($event, item.url)"
              />
              <img
                v-else-if="ossVideoSnapshotUrl(item.url, 'thumb') && !failedVideoSnapshots[item.url]"
                :src="ossVideoSnapshotUrl(item.url, 'thumb')"
                alt=""
                loading="lazy"
                decoding="async"
                @error="failedVideoSnapshots = { ...failedVideoSnapshots, [item.url]: true }"
              />
              <span v-else class="media-history-thumb-fallback" aria-hidden="true">
                <Film :size="15" />
              </span>
            </span>
            <span class="media-history-info">
              <span class="media-history-head">
                <strong class="media-history-name">{{ displayLabel(item) }}</strong>
                <span v-if="isCurrent(item)" class="media-history-badge">当前</span>
              </span>
              <span class="media-history-meta">
                <span class="media-history-ver">#{{ reversedItems.length - idx }}</span>
                <span v-for="chip in formatMetaChips(item)" :key="chip" class="media-history-chip">{{ chip }}</span>
                <span v-if="formatTime(item.createdAt)" class="media-history-time">{{ formatTime(item.createdAt) }}</span>
              </span>
            </span>
          </button>
          <button
            v-if="deletable && !isCurrent(item)"
            type="button"
            class="media-history-delete"
            :disabled="deletingId === item.id || selecting"
            aria-label="删除此历史版本"
            title="从历史记录中移除"
            @click.stop="emit('delete', item)"
          >
            <Trash2 :size="14" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div v-if="selected" class="media-history-stage">
        <ImagePreview
          v-if="kind === 'image'"
          :src="selected.url"
          :title="displayLabel(selected)"
          :download-name="downloadName(selected)"
          :items="previewImages"
        >
          <template #trigger>
            <button type="button" class="media-history-zoom" aria-label="放大预览历史图片" title="点击放大预览">
              <img
                class="media-history-preview"
                :src="ossImageUrl(selected.url, 'stage')"
                :alt="displayLabel(selected)"
                decoding="async"
                @error="fallbackImgToOriginal($event, selected.url)"
              />
            </button>
          </template>
        </ImagePreview>
        <video
          v-else-if="playingVideoId === selected.id"
          :key="selected.url"
          class="media-history-video"
          :src="selected.url"
          :poster="ossVideoSnapshotUrl(selected.url, 'poster') || undefined"
          controls
          autoplay
          playsinline
          preload="metadata"
        />
        <button
          v-else
          type="button"
          class="media-history-video-cover"
          aria-label="播放历史视频"
          title="点击播放源视频"
          @click="playingVideoId = selected.id"
        >
          <img
            v-if="ossVideoSnapshotUrl(selected.url, 'poster') && !failedVideoSnapshots[selected.url]"
            class="media-history-preview"
            :src="ossVideoSnapshotUrl(selected.url, 'poster')"
            :alt="displayLabel(selected)"
            decoding="async"
            @error="failedVideoSnapshots = { ...failedVideoSnapshots, [selected.url]: true }"
          />
          <span v-else class="media-history-video-placeholder" aria-hidden="true">
            <Film :size="30" />
          </span>
          <span class="media-history-play-btn" aria-hidden="true">
            <Play :size="20" />
          </span>
        </button>

        <div class="media-history-detail">
          <div class="media-history-detail-meta">
            <span>{{ sourceLabel(selected.source) }}</span>
            <span v-if="selected.modelId">· {{ displayLabel(selected) }}</span>
            <span v-for="chip in formatMetaChips(selected)" :key="chip">· {{ chip }}</span>
            <span v-if="formatTime(selected.createdAt)">· {{ formatTime(selected.createdAt) }}</span>
          </div>
          <button
            type="button"
            class="media-history-download"
            :disabled="downloading"
            @click="handleDownload(selected)"
          >
            <Download :size="14" aria-hidden="true" />下载
          </button>
        </div>
      </div>
    </div>
    <p v-else class="media-history-empty">暂无历史版本记录。</p>

    <template #footer>
      <span v-if="selected && isCurrent(selected)" class="media-history-footer-hint">当前正在使用此版本</span>
      <UiButton variant="ghost" @click="open = false">取消</UiButton>
      <UiButton
        variant="primary"
        :disabled="!selected || isCurrent(selected) || selecting"
        @click="confirmSelect"
      >
        {{ selecting ? '切换中...' : '设为当前版本' }}
      </UiButton>
    </template>
  </UiDialog>
</template>

<style scoped src="./media-history-dialog.css"></style>

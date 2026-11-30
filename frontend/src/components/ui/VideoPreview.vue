<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Bookmark, Download, Loader2 } from 'lucide-vue-next'
import { isCollectableMediaUrl } from '@/features/assets/user-assets-helpers'
import { useUserAssetsStore } from '@/features/assets/user-assets-store'
import { apiErrorMessage } from '@/lib/api-error'
import { downloadMediaUrl } from '@/lib/media-download'
import { ossImageUrl, ossVideoSnapshotUrl } from '@/lib/oss-media'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import MediaPlayer from './MediaPlayer.vue'
import MediaPreviewDialog from './MediaPreviewDialog.vue'

const props = withDefaults(
  defineProps<{
    src: string
    title: string
    poster?: string
    autoplay?: boolean
    collectable?: boolean
    librarySourceType?: 'studio' | 'canvas' | 'upload'
    librarySourceId?: string | null
  }>(),
  {
    poster: undefined,
    autoplay: false,
    collectable: true,
    librarySourceType: 'studio',
    librarySourceId: null,
  },
)
const open = defineModel<boolean>('open', { default: false })
const auth = useAuthStore()
const ui = useUiStore()
const userAssets = useUserAssetsStore()
const player = ref<InstanceType<typeof MediaPlayer>>()
const downloading = ref(false)
const togglingLibrary = ref(false)

const resolvedPoster = computed(() => {
  if (props.poster?.trim()) return ossImageUrl(props.poster, 'stage')
  return ossVideoSnapshotUrl(props.src, 'poster') || undefined
})

const canCollect = computed(() => props.collectable && auth.isAuthenticated && isCollectableMediaUrl(props.src))
const isSavedInLibrary = computed(() => canCollect.value && userAssets.isSaved('video', props.src))

const downloadFilename = computed(() => {
  const cleaned = props.title.trim().replace(/[\\/:*?"<>|]+/g, '_') || 'video'
  return /\.(mp4|mov|webm|m4v|mkv)$/i.test(cleaned) ? cleaned : `${cleaned}.mp4`
})

watch(
  open,
  (visible) => {
    if (visible && props.collectable && auth.isAuthenticated) {
      void userAssets.ensureLoaded().catch(() => {})
    }
  },
  { immediate: true },
)

async function downloadVideo() {
  if (!props.src || downloading.value) return
  downloading.value = true
  try {
    await downloadMediaUrl(props.src, downloadFilename.value)
  } finally {
    downloading.value = false
  }
}

async function toggleLibrary() {
  if (!canCollect.value || togglingLibrary.value) return
  togglingLibrary.value = true
  const title = props.title.trim() || '视频素材'
  try {
    const result = await userAssets.toggleMediaAsset({
      kind: 'video',
      title,
      mediaUrl: props.src,
      mediaKey: null,
      mediaName: downloadFilename.value,
      sourceType: props.librarySourceType,
      sourceId: props.librarySourceId ?? null,
    })
    ui.notify(
      result.saved ? '已保存到素材库' : '已从素材库移出',
      result.saved ? 'success' : 'info',
    )
  } catch (error) {
    ui.notify(apiErrorMessage(error), 'error')
  } finally {
    togglingLibrary.value = false
  }
}
</script>

<template>
  <MediaPreviewDialog v-model:open="open" :title="title" @keydown="player?.handlePreviewKey($event)">
    <template v-if="$slots.trigger" #trigger><slot name="trigger" /></template>
    <template #header-actions>
      <button
        v-if="canCollect"
        type="button"
        class="ui-icon-button video-preview-action"
        :class="{ 'is-saved': isSavedInLibrary }"
        :disabled="togglingLibrary"
        :aria-pressed="isSavedInLibrary"
        :aria-label="isSavedInLibrary ? '已在素材库（点击移出）' : '保存到素材库'"
        :title="isSavedInLibrary ? '已在素材库（点击移出）' : '保存到素材库'"
        @click="toggleLibrary"
      >
        <Loader2 v-if="togglingLibrary" class="video-preview-spin" :size="18" aria-hidden="true" />
        <Bookmark v-else :size="18" :fill="isSavedInLibrary ? 'currentColor' : 'none'" aria-hidden="true" />
      </button>
      <button
        v-if="src"
        type="button"
        class="ui-icon-button video-preview-action"
        :disabled="downloading"
        aria-label="下载视频"
        title="下载视频"
        @click="downloadVideo"
      >
        <Loader2 v-if="downloading" class="video-preview-spin" :size="18" aria-hidden="true" />
        <Download v-else :size="18" aria-hidden="true" />
      </button>
    </template>
    <MediaPlayer
      v-if="open"
      :key="src"
      ref="player"
      kind="video"
      :src="src"
      :label="title"
      :poster="resolvedPoster"
      :autoplay="autoplay"
      @backdrop-click="open = false"
    />
  </MediaPreviewDialog>
</template>

<style scoped>
.video-preview-action {
  width: 40px;
  height: 40px;
  color: var(--color-text);
  background: var(--color-elevated);
  border-color: var(--border-control);
}
.video-preview-action:is(:hover, :focus-visible):not(:disabled) {
  border-color: rgb(240 184 75 / 45%);
  color: var(--color-gold-soft);
}
.video-preview-action.is-saved {
  border-color: rgb(240 184 75 / 55%);
  background: rgb(26 22 14 / 92%);
  color: var(--color-gold-soft);
}
.video-preview-spin {
  animation: video-preview-spin 1s linear infinite;
}
@keyframes video-preview-spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
</style>

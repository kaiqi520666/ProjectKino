<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { apiErrorMessage } from '@/lib/api-error'
import { buildDownloadFilename, downloadMediaUrl } from '@/lib/media-download'
import { getMediaLibraryCollector, isCollectableMediaUrl } from '@/lib/media-library-collector'
import { ossImageUrl, ossVideoSnapshotUrl } from '@/lib/oss-media'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import MediaPlayer from './MediaPlayer.vue'
import MediaPreviewDialog from './MediaPreviewDialog.vue'

const props = withDefaults(
  defineProps<{
    src: string
    title: string
    downloadName?: string
    poster?: string
    autoplay?: boolean
    collectable?: boolean
    librarySourceType?: 'studio' | 'canvas' | 'upload'
    librarySourceId?: string | null
  }>(),
  {
    downloadName: undefined,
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
const player = ref<InstanceType<typeof MediaPlayer>>()
const downloading = ref(false)
const togglingLibrary = ref(false)

const resolvedPoster = computed(() => {
  if (props.poster?.trim()) return ossImageUrl(props.poster, 'stage')
  return ossVideoSnapshotUrl(props.src, 'poster') || undefined
})

const canCollect = computed(() =>
  Boolean(props.collectable && auth.isAuthenticated && getMediaLibraryCollector() && isCollectableMediaUrl(props.src)),
)
const isSavedInLibrary = computed(() =>
  Boolean(canCollect.value && getMediaLibraryCollector()?.isSaved('video', props.src)),
)

const libraryMediaName = computed(() => {
  const cleaned = props.title.trim().replace(/[\\/:*?"<>|]+/g, '_') || 'video'
  return /\.(mp4|mov|webm|m4v|mkv)$/i.test(cleaned) ? cleaned : `${cleaned}.mp4`
})

const resolvedDownloadName = computed(() => {
  const rawName = (props.downloadName || props.title).trim()
  return /_\d{4}-\d{6}$/u.test(rawName)
    ? rawName
    : buildDownloadFilename([rawName], { fallback: 'video' })
})

watch(
  open,
  (visible) => {
    if (visible && props.collectable && auth.isAuthenticated) {
      void getMediaLibraryCollector()?.ensureLoaded().catch(() => {})
    }
  },
  { immediate: true },
)

async function downloadVideo() {
  if (!props.src || downloading.value) return
  downloading.value = true
  try {
    await downloadMediaUrl(props.src, resolvedDownloadName.value)
  } finally {
    downloading.value = false
  }
}

async function toggleLibrary() {
  const collector = getMediaLibraryCollector()
  if (!canCollect.value || !collector || togglingLibrary.value) return
  togglingLibrary.value = true
  const title = props.title.trim() || '视频素材'
  try {
    const result = await collector.toggleMediaAsset({
      kind: 'video',
      title,
      mediaUrl: props.src,
      mediaKey: null,
      mediaName: libraryMediaName.value,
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
  <MediaPreviewDialog
    v-model:open="open"
    :title="title"
    :can-collect="canCollect"
    :is-saved-in-library="isSavedInLibrary"
    :toggling-library="togglingLibrary"
    :can-download="Boolean(src)"
    :downloading="downloading"
    download-label="下载视频"
    @toggle-library="toggleLibrary"
    @download="downloadVideo"
    @keydown="player?.handlePreviewKey($event)"
  >
    <template v-if="$slots.trigger" #trigger><slot name="trigger" /></template>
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

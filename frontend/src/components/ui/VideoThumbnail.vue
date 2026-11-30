<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Film, Play } from 'lucide-vue-next'
import { ossImageUrl, ossVideoSnapshotUrl } from '@/lib/oss-media'

const props = defineProps<{ src: string; label: string; poster?: string; duration?: number }>()
const emit = defineEmits<{ ratio: [value: number]; play: [] }>()
const measuredDuration = ref(0)
const snapshotFailed = ref(false)
const videoFailed = ref(false)

const snapshotSrc = computed(() => {
  if (props.poster?.trim()) return ossImageUrl(props.poster, 'card')
  return ossVideoSnapshotUrl(props.src, 'card')
})

const canUseLocalVideoFallback = computed(
  () => !videoFailed.value && props.src.trim().startsWith('blob:'),
)

watch(
  () => [props.src, props.poster],
  () => {
    measuredDuration.value = 0
    snapshotFailed.value = false
    videoFailed.value = false
  },
)

const time = computed(() => {
  const duration = measuredDuration.value || props.duration || 0
  if (!duration) return ''
  return Math.floor(duration / 60) + ':' + String(Math.floor(duration % 60)).padStart(2, '0')
})

function onImageLoad(event: Event) {
  const img = event.currentTarget as HTMLImageElement
  if (img.naturalWidth > 0 && img.naturalHeight > 0) {
    emit('ratio', img.naturalWidth / img.naturalHeight)
  }
}

function metadata(event: Event) {
  const video = event.currentTarget as HTMLVideoElement
  measuredDuration.value = Number.isFinite(video.duration) ? video.duration : 0
  if (video.videoWidth > 0 && video.videoHeight > 0) emit('ratio', video.videoWidth / video.videoHeight)
}
</script>

<template>
  <div class="video-thumbnail">
    <img
      v-if="snapshotSrc && !snapshotFailed"
      :src="snapshotSrc"
      alt=""
      loading="lazy"
      decoding="async"
      draggable="false"
      @load="onImageLoad"
      @error="snapshotFailed = true"
    />
    <video
      v-else-if="canUseLocalVideoFallback"
      :src="src"
      muted
      playsinline
      preload="metadata"
      aria-hidden="true"
      @loadedmetadata="metadata"
      @error="videoFailed = true"
    />
    <Film v-else :size="28" class="video-thumbnail-fallback" aria-hidden="true" />
    <button
      type="button"
      class="video-thumbnail-play nodrag nopan"
      :aria-label="label"
      :title="label"
      @click.stop="emit('play')"
    >
      <Play :size="19" aria-hidden="true" />
    </button>
    <span v-if="time" class="video-thumbnail-time">{{ time }}</span>
  </div>
</template>

<style scoped>
.video-thumbnail {
  display: grid; place-items: center; position: relative; width: 100%; height: 100%;
  overflow: hidden; border-radius: 5px; background: var(--color-canvas); color: var(--color-text);
}
.video-thumbnail :is(video, img) { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; pointer-events: none; user-select: none; }
.video-thumbnail-fallback { position: absolute; top: 10px; left: 10px; color: var(--color-muted); pointer-events: none; }
.video-thumbnail-play {
  position: relative; z-index: 1; display: grid; place-items: center; width: 44px; height: 44px;
  border: 1px solid rgb(255 255 255 / 38%); border-radius: 50%; background: rgb(7 8 10 / 78%);
  color: inherit; cursor: pointer;
  transition: color .15s, background .15s, border-color .15s;
}
.video-thumbnail-play svg { margin-left: 2px; fill: currentColor; }
.video-thumbnail-play:is(:hover, :focus-visible) { background: var(--color-gold); border-color: var(--color-gold); color: var(--color-canvas); }
.video-thumbnail-time {
  position: absolute; right: 8px; bottom: 8px; padding: 2px 6px;
  border-radius: 4px; background: rgb(7 8 10 / 88%); font-size: var(--font-size-caption); font-variant-numeric: tabular-nums; pointer-events: none;
}
</style>

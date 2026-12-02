<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  FileText,
  Film,
  Image as ImageIcon,
  Loader2,
  Maximize2,
  Music,
  Pause,
  Play,
  Trash2,
} from 'lucide-vue-next'
import { fallbackImgToOriginal, ossImageUrl, ossVideoSnapshotUrl } from '@/lib/oss-media'
import type { AssetLibraryItem } from './asset-library-types'
import { PROJECT_KIND_ICONS } from './asset-library-icons'

const props = defineProps<{
  item: AssetLibraryItem
  selectedOrder?: number
  disabled: boolean
  disabledTag: string
  isPlayingAudio: boolean
  deletable: boolean
  isPendingDelete: boolean
  isDeleting: boolean
}>()

defineEmits<{
  click: [item: AssetLibraryItem]
  'toggle-audio': [item: AssetLibraryItem]
  preview: [item: AssetLibraryItem]
  'request-delete': [id: string]
}>()

const snapshotFailed = ref(false)

watch(
  () => props.item.mediaUrl,
  () => {
    snapshotFailed.value = false
  },
)

const imageThumbSrc = computed(() =>
  props.item.kind === 'image' && props.item.mediaUrl
    ? ossImageUrl(props.item.mediaUrl, 'card')
    : '',
)

const videoSnapshotSrc = computed(() =>
  props.item.kind === 'video' && props.item.mediaUrl
    ? ossVideoSnapshotUrl(props.item.mediaUrl, 'card')
    : '',
)
</script>

<template>
  <article
    class="asset-lib-card asset-lib-item"
    :class="{
      'is-selected': selectedOrder !== undefined,
      'is-disabled': disabled,
      'is-audio': item.kind === 'audio',
      'is-text': item.kind === 'text',
    }"
  >
    <button
      type="button"
      class="asset-lib-hit"
      :disabled="disabled"
      :aria-label="item.title"
      @click="$emit('click', item)"
    >
      <div class="asset-lib-stage">
        <img
          v-if="imageThumbSrc"
          :src="imageThumbSrc"
          loading="lazy"
          decoding="async"
          alt=""
          class="asset-lib-media asset-lib-media--image"
          @error="fallbackImgToOriginal($event, item.mediaUrl)"
        />
        <template v-else-if="item.kind === 'video' && item.mediaUrl">
          <img
            v-if="videoSnapshotSrc && !snapshotFailed"
            :src="videoSnapshotSrc"
            loading="lazy"
            decoding="async"
            alt=""
            class="asset-lib-media"
            @error="snapshotFailed = true"
          />
          <div v-else class="asset-lib-placeholder">
            <Film :size="22" :stroke-width="1.5" aria-hidden="true" />
          </div>
          <span class="asset-lib-video-play" aria-hidden="true">
            <Play :size="15" />
          </span>
        </template>
        <div v-else-if="item.kind === 'audio'" class="asset-lib-audio-stage">
          <span
            class="asset-lib-audio-wave"
            :class="{ 'is-playing': isPlayingAudio }"
            aria-hidden="true"
          >
            <i /><i /><i /><i /><i />
          </span>
        </div>
        <div v-else-if="item.kind === 'text'" class="asset-lib-text-stage">
          <p>{{ item.text }}</p>
        </div>
        <div v-else class="asset-lib-placeholder">
          <component
            :is="item.projectAsset ? PROJECT_KIND_ICONS[item.projectAsset.kind] : ImageIcon"
            :size="22"
            :stroke-width="1.5"
          />
        </div>
      </div>

      <div class="asset-lib-caption">
        <span class="asset-lib-name" :title="item.title">{{ item.title }}</span>
        <span v-if="item.tag" class="asset-lib-tag">{{ item.tag }}</span>
      </div>
    </button>

    <button
      v-if="item.kind === 'audio' && item.mediaUrl"
      type="button"
      class="asset-lib-audio-btn"
      :class="{ 'is-playing': isPlayingAudio }"
      :aria-label="isPlayingAudio ? '暂停' : '试听'"
      @click.stop="$emit('toggle-audio', item)"
    >
      <Pause v-if="isPlayingAudio" :size="15" />
      <Play v-else :size="15" />
    </button>

    <span v-if="selectedOrder !== undefined" class="asset-lib-order">
      {{ selectedOrder }}
    </span>
    <span v-else-if="disabledTag" class="asset-lib-status-badge">
      {{ disabledTag }}
    </span>
    <span v-else-if="item.kind === 'video'" class="asset-lib-kind-badge">
      <Film :size="11" />
    </span>
    <span v-else-if="item.kind === 'audio'" class="asset-lib-kind-badge">
      <Music :size="11" />
    </span>
    <span v-else-if="item.kind === 'text'" class="asset-lib-kind-badge">
      <FileText :size="11" />
    </span>

    <div class="asset-lib-actions">
      <button
        v-if="(item.kind === 'image' || item.kind === 'video') && item.mediaUrl"
        type="button"
        class="asset-lib-action-btn"
        title="预览"
        aria-label="预览"
        @click.stop="$emit('preview', item)"
      >
        <Maximize2 :size="13" />
      </button>
      <button
        v-if="deletable && item.source === 'personal'"
        type="button"
        class="asset-lib-action-btn"
        :class="{ 'is-danger-confirm': isPendingDelete }"
        :disabled="isDeleting"
        :title="isPendingDelete ? '再次点击确认删除' : '删除'"
        :aria-label="isPendingDelete ? '确认删除' : '删除'"
        @click.stop="$emit('request-delete', item.id)"
      >
        <Loader2 v-if="isDeleting" :size="13" class="ui-spin" />
        <span v-else-if="isPendingDelete" class="asset-lib-confirm-txt">删除</span>
        <Trash2 v-else :size="13" />
      </button>
    </div>
  </article>
</template>

<style scoped>
.asset-lib-card {
  position: relative;
  display: flex;
  flex-direction: column;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  background: var(--color-surface);
  transition: border-color 150ms ease, box-shadow 150ms ease;
}

.asset-lib-item:hover:not(.is-disabled) {
  border-color: var(--focus-ring);
}

.asset-lib-item.is-selected {
  border-color: var(--color-gold);
  box-shadow: 0 0 0 1px var(--color-gold);
}

.asset-lib-item.is-disabled {
  opacity: 0.48;
}

.asset-lib-hit {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.asset-lib-hit:disabled {
  cursor: not-allowed;
}

.asset-lib-stage {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 10;
  overflow: hidden;
  background: var(--color-canvas);
}

.asset-lib-media {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.asset-lib-media--image {
  object-fit: contain;
}

.asset-lib-video-play {
  position: absolute;
  top: 50%;
  left: 50%;
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  border: 1px solid rgb(255 255 255 / 32%);
  background: rgb(7 8 10 / 74%);
  color: var(--color-text);
  transform: translate(-50%, -50%);
  pointer-events: none;
}

.asset-lib-video-play svg {
  margin-left: 2px;
  fill: currentColor;
}

.asset-lib-audio-stage {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  background: radial-gradient(circle at 50% 48%, rgb(212 175 55 / 12%), var(--color-canvas) 74%);
}

.asset-lib-audio-wave {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 30px;
  opacity: 0.45;
}

.asset-lib-audio-wave i {
  display: block;
  width: 3px;
  border-radius: 3px;
  background: var(--color-gold-soft);
}

.asset-lib-audio-wave i:nth-child(1) { height: 12px; }
.asset-lib-audio-wave i:nth-child(2) { height: 22px; }
.asset-lib-audio-wave i:nth-child(3) { height: 30px; }
.asset-lib-audio-wave i:nth-child(4) { height: 18px; }
.asset-lib-audio-wave i:nth-child(5) { height: 10px; }

.asset-lib-audio-wave.is-playing {
  opacity: 0.85;
}

.asset-lib-audio-wave.is-playing i {
  animation: asset-wave 0.9s ease-in-out infinite alternate;
}

.asset-lib-audio-wave.is-playing i:nth-child(2) { animation-delay: 0.15s; }
.asset-lib-audio-wave.is-playing i:nth-child(3) { animation-delay: 0.3s; }
.asset-lib-audio-wave.is-playing i:nth-child(4) { animation-delay: 0.45s; }
.asset-lib-audio-wave.is-playing i:nth-child(5) { animation-delay: 0.6s; }

@keyframes asset-wave {
  from { transform: scaleY(0.45); }
  to { transform: scaleY(1.1); }
}

.asset-lib-audio-btn {
  position: absolute;
  top: calc((100% - 35px) / 2);
  left: 50%;
  z-index: 2;
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  border: 1px solid rgb(212 175 55 / 45%);
  background: rgb(12 13 17 / 80%);
  color: var(--color-gold-soft);
  transform: translate(-50%, -50%);
  cursor: pointer;
  backdrop-filter: blur(6px);
  transition: transform 140ms ease, background 140ms ease;
}

.asset-lib-audio-btn:hover,
.asset-lib-audio-btn.is-playing {
  background: var(--color-gold);
  color: #14120c;
  transform: translate(-50%, -50%) scale(1.06);
}

.asset-lib-text-stage {
  display: flex;
  align-items: flex-start;
  width: 100%;
  height: 100%;
  padding: 28px 12px 12px;
  background: var(--color-elevated);
}

.asset-lib-text-stage p {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--color-muted);
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.asset-lib-placeholder {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  color: var(--color-muted);
  background: var(--color-elevated);
}

.asset-lib-caption {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 35px;
  padding: 8px 10px;
  border-top: 1px solid var(--border-subtle);
  background: var(--color-surface);
}

.asset-lib-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  font-weight: 500;
  color: var(--color-text);
}

.asset-lib-tag {
  flex: none;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--color-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--color-muted);
  font-size: 10px;
}

.asset-lib-order {
  position: absolute;
  top: 7px;
  left: 7px;
  z-index: 3;
  display: grid;
  place-items: center;
  min-width: 22px;
  height: 22px;
  padding: 0 6px;
  border-radius: 99px;
  background: var(--color-gold);
  color: #14120c;
  font-size: 11px;
  font-weight: 700;
  pointer-events: none;
}

.asset-lib-status-badge {
  position: absolute;
  top: 7px;
  left: 7px;
  z-index: 3;
  padding: 2px 6px;
  border-radius: 5px;
  background: rgb(10 11 14 / 82%);
  color: var(--color-muted);
  font-size: 10px;
  pointer-events: none;
}

.asset-lib-kind-badge {
  position: absolute;
  top: 7px;
  left: 7px;
  z-index: 2;
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: rgb(10 11 14 / 72%);
  color: #e9e4d8;
  backdrop-filter: blur(4px);
  pointer-events: none;
}

.asset-lib-actions {
  position: absolute;
  top: 7px;
  right: 7px;
  z-index: 3;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  opacity: 0;
  transition: opacity 140ms ease;
}

.asset-lib-item:hover .asset-lib-actions,
.asset-lib-item:focus-within .asset-lib-actions,
.asset-lib-actions:has(.is-danger-confirm) {
  opacity: 1;
}

.asset-lib-action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 26px;
  height: 26px;
  padding: 0 5px;
  border: 1px solid var(--border-control);
  border-radius: 6px;
  background: rgb(12 13 17 / 80%);
  color: #f3f1ec;
  cursor: pointer;
  backdrop-filter: blur(6px);
  transition: background 140ms ease, border-color 140ms ease, color 140ms ease;
}

.asset-lib-action-btn:hover {
  border-color: rgb(212 175 55 / 55%);
  color: var(--color-gold-soft);
}

.asset-lib-action-btn.is-danger-confirm {
  border-color: rgb(239 68 68 / 65%);
  background: rgb(220 38 38 / 90%);
  color: var(--color-white);
}

.asset-lib-confirm-txt {
  font-size: 11px;
  font-weight: 600;
  padding: 0 2px;
}
</style>

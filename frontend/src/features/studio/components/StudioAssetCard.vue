<script setup lang="ts">
import { computed, type Component } from 'vue'
import {
  AlertCircle,
  Check,
  Clock,
  Eye,
  History,
  ImageIcon,
  ImageOff,
  Loader2,
  Pencil,
  Plus,
  Trash2,
  X,
} from 'lucide-vue-next'
import ImagePreview from '@/components/ui/ImagePreview.vue'
import UiBadge from '@/components/ui/UiBadge.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import type { AssetJobAlertInfo } from '../composables/useAssetImageBatch'
import {
  assetDisplayName,
  assetStateLabel,
  countAssetSceneViews,
  SCENE_VIEW_KEYS,
  SCENE_VIEW_LABELS,
  type StudioAsset,
} from '../studio-assets'

const props = defineProps<{
  root: StudioAsset
  items: StudioAsset[]
  active: StudioAsset
  projectName?: string
  groupIcon: Component
  groupImages: Array<{ src: string; title: string; downloadName?: string }>
  persisted: boolean
  readOnly?: boolean
  extractBusy: boolean
  selectMode: boolean
  checked: boolean
  generating: boolean
  generatingSceneViews?: boolean
  alert: AssetJobAlertInfo | null
  isVariantGenerating: (asset: StudioAsset) => boolean
  hasVariantAlert: (asset: StudioAsset) => boolean
}>()

const activeDownloadName = computed(() =>
  props.projectName ? `${props.projectName}_${assetDisplayName(props.active)}` : assetDisplayName(props.active),
)

const sceneViewGallery = computed<Array<{ src: string; title: string; downloadName: string }>>(() => {
  if (props.active.kind !== 'scene') return []
  const items: Array<{ src: string; title: string; downloadName: string }> = []
  const prefix = props.projectName ? `${props.projectName}_${props.active.name}` : props.active.name
  if (props.active.imageUrl) {
    items.push({
      src: props.active.imageUrl,
      title: `${props.active.name} · ${SCENE_VIEW_LABELS.front}`,
      downloadName: `${prefix}_${SCENE_VIEW_LABELS.front}`,
    })
  }
  const views = props.active.sceneViews?.views
  if (views) {
    for (const key of SCENE_VIEW_KEYS) {
      const url = views[key]?.url?.trim()
      if (url && /^https?:\/\//i.test(url)) {
        items.push({
          src: url,
          title: `${props.active.name} · ${SCENE_VIEW_LABELS[key]}`,
          downloadName: `${prefix}_${SCENE_VIEW_LABELS[key]}`,
        })
      }
    }
  }
  return items
})

defineEmits<{
  'toggle-check': [asset: StudioAsset]
  'select-variant': [root: StudioAsset, variant: StudioAsset]
  'add-variant': [root: StudioAsset, event: MouseEvent]
  'dismiss-alert': [jobId: string]
  'open-history': [asset: StudioAsset]
  edit: [asset: StudioAsset, event: MouseEvent]
  delete: [asset: StudioAsset]
}>()
</script>

<template>
  <article
    class="studio-asset-card"
    :class="{
      'is-generating': generating,
      'is-select-mode': selectMode && !!active.backendId,
      'is-checked': selectMode && !!active.backendId && checked,
    }"
  >
    <button
      v-if="selectMode && active.backendId"
      type="button"
      class="studio-asset-check"
      :class="{ 'is-checked': checked }"
      :disabled="generating"
      :aria-label="`选择 ${assetDisplayName(active)}`"
      @click="$emit('toggle-check', active)"
    >
      <Check v-if="checked" :size="12" :stroke-width="2.6" />
    </button>
    <div class="studio-asset-main">
      <div class="studio-asset-thumb-wrap">
        <ImagePreview
          v-if="active.imageUrl"
          :src="active.imageUrl"
          :title="assetDisplayName(active)"
          :download-name="activeDownloadName"
          :items="groupImages"
          :collectable="persisted"
          :library-source-id="active.backendId ?? null"
        >
          <template #trigger>
            <button type="button" class="studio-asset-thumb" :aria-label="'预览 ' + assetDisplayName(active)">
              <img
                :src="ossImageUrl(active.imageUrl, 'card')"
                alt=""
                loading="lazy"
                decoding="async"
                @error="fallbackImgToOriginal($event, active.imageUrl)"
              />
            </button>
          </template>
        </ImagePreview>
        <div v-else class="studio-asset-thumb">
          <component :is="groupIcon" :size="26" :stroke-width="1.5" aria-hidden="true" />
        </div>
      </div>
      <div class="studio-asset-details">
        <div class="studio-asset-title-row">
          <h2 :title="active.name">{{ active.name }}</h2>
          <UiBadge
            v-if="active.kind === 'scene' && active.sceneViewsStale"
            tone="danger"
            title="主图已更新，当前多视角已过期"
          >
            视角过期
          </UiBadge>
          <UiBadge
            v-else-if="active.kind === 'scene' && active.sceneViews?.status === 'failed_crop' && countAssetSceneViews(active) === 0"
            tone="gold"
            title="上次未生成 2×2 分屏，请重新生成"
          >
            未分屏
          </UiBadge>
          <UiBadge
            v-else-if="active.kind === 'scene' && countAssetSceneViews(active) > 0"
            tone="success"
          >
            {{ countAssetSceneViews(active) }} 视角
          </UiBadge>
          <UiBadge
            v-else-if="active.kind === 'scene' && active.sceneViewRecommended"
            tone="gold"
          >
            推荐多视角
          </UiBadge>
          <button
            v-else-if="!readOnly && root.kind !== 'scene' && items.length === 1 && persisted && root.backendId && !selectMode"
            type="button"
            class="studio-variant-add-inline"
            :disabled="extractBusy"
            :title="`为「${root.name}」新增换装/状态变体`"
            @click="$emit('add-variant', root, $event)"
          >
            <Plus :size="11" aria-hidden="true" />变体
          </button>
        </div>
        <p v-if="active.description">{{ active.description }}</p>
      </div>
    </div>
    <div v-if="root.kind !== 'scene' && items.length > 1" class="studio-asset-variants" role="tablist" :aria-label="`${root.name}状态变体`">
      <button
        v-for="variant in items"
        :key="variant.backendId || variant.id"
        type="button"
        class="studio-variant-pill"
        :class="{
          'is-active': (variant.backendId || variant.id) === (active.backendId || active.id),
          'has-image': !!variant.imageUrl,
          'is-generating': isVariantGenerating(variant),
          'is-alert': !isVariantGenerating(variant) && hasVariantAlert(variant),
        }"
        @click="$emit('select-variant', root, variant)"
      >
        <span class="studio-variant-dot" aria-hidden="true" />
        <span>{{ assetStateLabel(variant) }}</span>
      </button>
      <button
        v-if="!readOnly && persisted && root.backendId"
        type="button"
        class="studio-variant-pill is-add"
        :disabled="extractBusy"
        :title="`为「${root.name}」新增状态变体`"
        @click="$emit('add-variant', root, $event)"
      >
        <Plus :size="11" aria-hidden="true" />变体
      </button>
    </div>
    <div
      v-if="alert"
      class="studio-asset-job-banner"
      :class="alert.status === 'review' ? 'is-review' : 'is-failed'"
      :title="alert.message"
    >
      <Clock v-if="alert.status === 'review'" :size="13" aria-hidden="true" />
      <AlertCircle v-else :size="13" aria-hidden="true" />
      <span class="studio-asset-job-banner-text">
        <strong>{{ alert.status === 'review' ? '最近重绘待核对（积分冻结中）' : '最近重绘失败' }}：</strong>
        {{ alert.message }}
      </span>
      <button
        v-if="alert.jobId"
        type="button"
        class="studio-asset-job-close"
        aria-label="忽略本次提示"
        title="忽略本次提示"
        @click.stop="$emit('dismiss-alert', alert.jobId)"
      >
        <X :size="12" aria-hidden="true" />
      </button>
    </div>
    <div class="studio-asset-actions">
      <span
        class="studio-asset-status"
        :class="{
          'is-generating': generating || generatingSceneViews,
          'is-review': !generating && !generatingSceneViews && alert?.status === 'review',
          'is-failed': !generating && !generatingSceneViews && (active.imageStatus === 'failed' || alert?.status === 'failed'),
          'has-image': !generating && !generatingSceneViews && !alert && !!active.imageUrl,
        }"
        :title="alert?.message"
      >
        <Loader2 v-if="generating || generatingSceneViews" class="is-spin" :size="14" aria-hidden="true" />
        <Clock v-else-if="alert?.status === 'review'" :size="14" aria-hidden="true" />
        <AlertCircle
          v-else-if="active.imageStatus === 'failed' || alert?.status === 'failed'"
          :size="14"
          aria-hidden="true"
        />
        <component :is="active.imageUrl ? ImageIcon : ImageOff" v-else :size="14" aria-hidden="true" />
        <template v-if="generating">生图中…</template>
        <template v-else-if="generatingSceneViews">多视角生成中…</template>
        <template v-else-if="alert?.status === 'review'">待核对</template>
        <template v-else-if="alert?.status === 'failed'">{{ active.imageUrl ? '重绘失败' : '生成失败' }}</template>
        <template v-else-if="active.imageStatus === 'failed'">生成失败</template>
        <template v-else>{{ active.imageUrl ? '已有图片' : '暂无图片' }}</template>
      </span>
      <div class="studio-asset-buttons">
        <ImagePreview
          v-if="readOnly && sceneViewGallery.length > 1"
          :src="sceneViewGallery[0]!.src"
          :title="sceneViewGallery[0]!.title"
          :download-name="sceneViewGallery[0]!.downloadName"
          :items="sceneViewGallery"
        >
          <template #trigger>
            <UiButton variant="outline" size="sm">
              <template #leading><Eye :size="14" aria-hidden="true" /></template>
              查看 {{ sceneViewGallery.length }} 视角
            </UiButton>
          </template>
        </ImagePreview>
        <template v-else-if="!readOnly">
          <UiButton
            v-if="persisted && active.backendId && (active.imageHistory?.length ?? 0) >= 2"
            variant="outline"
            size="sm"
            :disabled="generating"
            :aria-label="`查看${assetDisplayName(active)}历史图片`"
            @click="$emit('open-history', active)"
          >
            <template #leading><History :size="14" aria-hidden="true" /></template>
            历史 · {{ active.imageHistory?.length }}
          </UiButton>
          <UiButton
            variant="outline"
            size="sm"
            :disabled="extractBusy"
            :aria-label="`编辑${assetDisplayName(active)}`"
            @click="$emit('edit', active, $event)"
          >
            <template #leading><Pencil :size="14" aria-hidden="true" /></template>编辑
          </UiButton>
          <UiButton
            class="studio-asset-delete"
            variant="secondary"
            size="sm"
            :disabled="extractBusy || generating"
            :aria-label="`删除${assetDisplayName(active)}`"
            title="删除当前状态"
            @click="$emit('delete', active)"
          >
            <template #leading><Trash2 :size="14" aria-hidden="true" /></template>
          </UiButton>
        </template>
      </div>
    </div>
  </article>
</template>

<style scoped>
.studio-asset-card { position: relative; display: flex; flex-direction: column; height: 100%; padding: 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-panel); background: var(--color-surface); transition: border-color .15s; }
.studio-asset-card.is-generating { border-color: var(--gold-border); }
.studio-asset-card.is-checked { border-color: var(--color-gold); background: color-mix(in srgb, var(--color-surface) 92%, var(--color-gold) 8%); }
.studio-asset-card.is-select-mode .studio-asset-details h2 { padding-right: 26px; }
.studio-asset-main { display: grid; grid-template-columns: 104px minmax(0, 1fr); align-items: start; gap: 12px; margin-bottom: 10px; }
.studio-asset-thumb-wrap { position: relative; }
.studio-asset-check {
  position: absolute;
  top: 10px;
  right: 10px;
  z-index: 2;
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border: 1px solid var(--border-control);
  border-radius: 5px;
  background: var(--color-canvas);
  color: var(--color-ink);
  cursor: pointer;
}
.studio-asset-check.is-checked {
  border-color: var(--color-gold);
  background: var(--color-gold);
}
.studio-asset-thumb { display: grid; place-items: center; overflow: hidden; width: 100%; aspect-ratio: 4 / 3; border: 1px solid var(--border-subtle); border-radius: 6px; background: var(--color-elevated); color: var(--color-muted); }
.studio-asset-thumb img { width: 100%; height: 100%; min-height: 0; object-fit: cover; }
button.studio-asset-thumb { cursor: zoom-in; }
.studio-asset-details h2 { margin: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--font-size-body); font-weight: 600; }
.studio-asset-title-row { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 5px; min-width: 0; }
.studio-variant-add-inline {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px 6px;
  border: 1px dashed var(--border-control);
  border-radius: 999px;
  color: var(--color-muted);
  font-size: 11px;
  line-height: 1.3;
  cursor: pointer;
  transition: border-color 140ms, color 140ms, background-color 140ms;
}
.studio-variant-add-inline:hover {
  border-color: var(--color-gold);
  color: var(--color-gold-soft);
  background: var(--gold-tint);
}
.studio-asset-variants {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-bottom: 10px;
}
.studio-variant-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border: 1px solid var(--border-control);
  border-radius: 999px;
  background: var(--color-canvas);
  color: var(--color-muted);
  font-size: 11px;
  line-height: 1.4;
  cursor: pointer;
  transition: border-color 140ms, color 140ms, background-color 140ms;
}
.studio-variant-pill:hover {
  border-color: var(--border-strong);
  color: var(--color-text);
}
.studio-variant-pill.is-active {
  border-color: var(--color-gold);
  background: var(--gold-tint);
  color: var(--color-gold-soft);
  font-weight: 500;
}
.studio-variant-pill.is-add {
  border-style: dashed;
  gap: 2px;
  padding-inline: 7px;
}
.studio-variant-pill.is-add:hover {
  border-color: var(--color-gold);
  color: var(--color-gold-soft);
}
.studio-variant-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-subtle);
}
.studio-variant-pill.has-image .studio-variant-dot { background: var(--color-success); }
.studio-variant-pill.is-generating .studio-variant-dot { background: var(--color-gold); }
.studio-variant-pill.is-alert .studio-variant-dot { background: var(--color-error); }
.studio-asset-details p { display: -webkit-box; overflow: hidden; margin: 0; color: var(--color-muted); font-size: var(--font-size-caption); overflow-wrap: anywhere; -webkit-box-orient: vertical; -webkit-line-clamp: 3; }
.studio-asset-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; padding-top: 10px; border-top: 1px solid var(--border-subtle); }
.studio-asset-buttons { display: flex; gap: 6px; margin-left: auto; }
.studio-asset-delete.ui-button { width: 32px; padding: 0; color: var(--color-muted); }
.studio-asset-delete.ui-button:is(:hover, :focus-visible) { color: var(--color-error); }
.studio-asset-status { display: inline-flex; align-items: center; gap: 6px; color: var(--color-muted); font-size: var(--font-size-caption); }
.studio-asset-status.has-image { color: var(--color-success); }
.studio-asset-status.is-generating { color: var(--color-gold-soft); }
.studio-asset-status.is-review { color: var(--color-gold-soft); }
.studio-asset-status.is-failed { color: var(--color-error); }
.studio-asset-job-banner {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-bottom: 10px;
  padding: 6px 8px;
  border-radius: 6px;
  font-size: 12px;
  line-height: 1.4;
}
.studio-asset-job-banner svg { flex: none; margin-top: 2px; }
.studio-asset-job-banner.is-failed {
  border: 1px solid color-mix(in srgb, var(--color-error) 35%, transparent);
  background: color-mix(in srgb, var(--color-error) 10%, transparent);
  color: var(--color-error);
}
.studio-asset-job-banner.is-review {
  border: 1px solid color-mix(in srgb, var(--color-gold) 40%, transparent);
  background: color-mix(in srgb, var(--color-gold) 10%, transparent);
  color: var(--color-gold-soft);
}
.studio-asset-job-banner-text {
  flex: 1 1 auto;
  min-width: 0;
  display: -webkit-box;
  overflow: hidden;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.studio-asset-job-close {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 4px;
  color: inherit;
  opacity: 0.72;
  cursor: pointer;
}
.studio-asset-job-close:hover { opacity: 1; background: var(--surface-active); }
.is-spin { animation: spin 1s linear infinite; }
@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
@media (max-width: 380px) {
  .studio-asset-main { grid-template-columns: 84px minmax(0, 1fr); gap: 8px; }
}
</style>

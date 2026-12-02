<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, Pause, Play } from 'lucide-vue-next'
import UiIconButton from '@/components/ui/UiIconButton.vue'
import { fallbackImgToOriginal, ossImageUrl } from '@/lib/oss-media'
import { wrapSlideIndex } from './carousel-index'
import type { PromoSlide } from './promo-types'

const props = withDefaults(defineProps<{
  slides: PromoSlide[]
  autoplay?: boolean
  interval?: number
}>(), { autoplay: true, interval: 6500 })
const emit = defineEmits<{ select: [slide: PromoSlide] }>()
const model = defineModel<number>({ default: 0 })
const active = computed(() => wrapSlideIndex(model.value, props.slides.length))
const hovered = ref(false)
const focused = ref(false)
const paused = ref(false)
const hidden = ref(false)
const reducedMotion = ref(false)
const mounted = ref(false)
const carousel = ref<HTMLElement>()
let timer: ReturnType<typeof setInterval> | undefined
let motionQuery: MediaQueryList | undefined
const running = computed(() => props.autoplay && props.slides.length > 1 && !paused.value && !hovered.value && !focused.value && !hidden.value && !reducedMotion.value)

function move(offset: number) {
  model.value = wrapSlideIndex(active.value + offset, props.slides.length)
  restart()
}

function choose(index: number) {
  if (index === active.value) {
    const slide = props.slides[index]
    if (slide?.linkUrl) emit('select', slide)
  }
  else {
    model.value = index
    restart()
  }
}

function restart() {
  clearInterval(timer)
  if (mounted.value && running.value) {
    const delay = Number.isFinite(props.interval) ? Math.max(1000, props.interval) : 6500
    timer = setInterval(() => { model.value = wrapSlideIndex(active.value + 1, props.slides.length) }, delay)
  }
}

function slidePosition(index: number) {
  const count = props.slides.length
  if (count <= 1 || index === active.value) return 'is-current'
  if (count === 2) return index === wrapSlideIndex(active.value + 1, count) ? 'is-next' : 'is-previous'
  if (index === wrapSlideIndex(active.value - 1, count)) return 'is-previous'
  if (index === wrapSlideIndex(active.value + 1, count)) return 'is-next'
  return 'is-hidden'
}

function onVisibilityChange() {
  hidden.value = document.hidden
}

function onMotionChange(event: MediaQueryListEvent) {
  reducedMotion.value = event.matches
}

function onFocusOut(event: FocusEvent) {
  if (!carousel.value?.contains(event.relatedTarget as Node | null)) focused.value = false
}

function onArrow(event: KeyboardEvent, offset: number) {
  if (props.slides.length <= 1 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  if (!carousel.value?.contains(event.target as Node | null)) return
  event.preventDefault()
  move(offset)
  void nextTick(() => {
    const current = carousel.value?.querySelector<HTMLElement>('.promo-slide.is-current[tabindex="0"]')
    if (document.activeElement?.closest('.promo-carousel-track')) current?.focus()
  })
}

watch([running, () => props.interval, () => props.slides.length], restart)
onMounted(() => {
  mounted.value = true
  hidden.value = document.hidden
  document.addEventListener('visibilitychange', onVisibilityChange)
  if (typeof window.matchMedia === 'function') {
    motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    reducedMotion.value = motionQuery.matches
    motionQuery.addEventListener('change', onMotionChange)
  }
  restart()
})
onUnmounted(() => {
  clearInterval(timer)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  motionQuery?.removeEventListener('change', onMotionChange)
})
</script>

<template>
  <section
    v-if="slides.length"
    ref="carousel"
    class="promo-carousel"
    aria-roledescription="carousel"
    aria-label="工作台精选"
    @mouseenter="hovered = true"
    @mouseleave="hovered = false"
    @focusin="focused = true"
    @focusout="onFocusOut"
    @keydown.left="onArrow($event, -1)"
    @keydown.right="onArrow($event, 1)"
  >
    <div class="promo-carousel-track" :aria-live="running ? 'off' : 'polite'" aria-atomic="false">
      <component
        :is="slide.linkUrl ? 'button' : 'div'"
        v-for="(slide, index) in slides"
        :key="slide.id"
        :type="slide.linkUrl ? 'button' : undefined"
        class="promo-slide"
        :class="[slidePosition(index), { 'is-clickable': Boolean(slide.linkUrl) }]"
        :tabindex="index === active && slide.linkUrl ? 0 : -1"
        :aria-hidden="index !== active"
        :aria-label="slide.linkUrl ? slide.title : undefined"
        @click="choose(index)"
      >
        <img
          :src="ossImageUrl(slide.imageUrl, 'stage')"
          :alt="slide.imageAlt"
          :style="{ objectPosition: slide.imagePosition || 'center' }"
          :loading="index === 0 ? 'eager' : 'lazy'"
          decoding="async"
          @error="fallbackImgToOriginal($event, slide.imageUrl)"
        />
      </component>
    </div>
    <div v-if="slides.length > 1" class="promo-carousel-controls">
      <UiIconButton label="上一张推广图片" @click="move(-1)"><ChevronLeft :size="15" /></UiIconButton>
      <div class="promo-carousel-dots" role="group" aria-label="选择推广图片">
        <button
          v-for="(slide, index) in slides"
          :key="slide.id"
          type="button"
          :class="{ 'is-active': index === active }"
          :aria-label="`第 ${index + 1} 张：${slide.title}`"
          :aria-current="index === active ? 'true' : undefined"
          @click="model = index; restart()"
        ><span /></button>
      </div>
      <UiIconButton label="下一张推广图片" @click="move(1)"><ChevronRight :size="15" /></UiIconButton>
      <UiIconButton v-if="autoplay && !reducedMotion" :label="paused ? '恢复自动轮播' : '暂停自动轮播'" @click="paused = !paused"><Play v-if="paused" :size="13" /><Pause v-else :size="13" /></UiIconButton>
    </div>
  </section>
</template>

<style scoped>
.promo-carousel { min-width: 0; }
.promo-carousel-track { position: relative; height: 248px; overflow: hidden; }
.promo-slide { position: absolute; top: 0; left: 50%; display: block; width: 68%; height: 100%; overflow: hidden; padding: 0; border: 1px solid rgb(255 255 255 / 10%); border-radius: 8px; background: var(--color-surface-raised); transform: translateX(-50%); transition: transform .5s ease, opacity .5s ease; }
.promo-slide.is-clickable { cursor: pointer; }
.promo-slide img { display: block; width: 100%; height: 100%; object-fit: cover; }
.promo-slide.is-current { z-index: 3; }
.promo-slide.is-previous { z-index: 1; opacity: .68; transform: translateX(-122%) scale(.87); cursor: pointer; }
.promo-slide.is-next { z-index: 1; opacity: .68; transform: translateX(22%) scale(.87); cursor: pointer; }
.promo-slide.is-hidden { visibility: hidden; opacity: 0; transform: translateX(-50%) scale(.8); }
.promo-carousel-controls { display: flex; align-items: center; justify-content: center; gap: 8px; height: 42px; }
.promo-carousel-controls .ui-icon-button { width: 24px; height: 24px; }
.promo-carousel-dots { display: flex; align-items: center; }
.promo-carousel-dots button { display: flex; align-items: center; justify-content: center; width: 24px; height: 24px; padding: 4px; border: 0; background: transparent; }
.promo-carousel-dots span { width: 5px; height: 5px; border-radius: 3px; background: #55535a; transition: width .2s, background .2s; }
.promo-carousel-dots .is-active span { width: 16px; background: var(--color-gold); }
@media (min-width: 1500px) { .promo-carousel-track { height: 280px; } }
@media (max-width: 960px) { .promo-slide { width: 80%; } }
@media (max-width: 560px) {
  .promo-carousel-track { height: 206px; }
  .promo-slide { width: 100%; }
  .promo-slide.is-next, .promo-slide.is-previous { visibility: hidden; }
}
@media (prefers-reduced-motion: reduce) { .promo-slide { transition: none; } }
</style>

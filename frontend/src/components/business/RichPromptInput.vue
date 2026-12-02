<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import XSender, { type AnyTagProps, type MentionItem } from 'x-sender'
import 'x-sender/lib/XSender.css'
import './rich-prompt-input.css'
import { ossImageUrl } from '@/lib/oss-media'
import {
  formatPromptToken,
  hasPromptToken,
  parsePromptLine,
  type PromptReferenceKind,
  type PromptReferenceOption,
} from './prompt-references'

const props = withDefaults(
  defineProps<{
    references: readonly PromptReferenceOption[]
    placeholder?: string
    mentionTitle?: string
    expanded?: boolean
    bordered?: boolean
    minHeight?: number
    maxHeight?: string
    disabled?: boolean
  }>(),
  {
    placeholder: '输入提示词，输入 @ 引用素材',
    mentionTitle: '引用素材',
    expanded: false,
    bordered: false,
    minHeight: 94,
    maxHeight: '194px',
    disabled: false,
  },
)

const prompt = defineModel<string>({ default: '' })
const host = ref<HTMLElement>()
const busKey = `richPrompt_${Math.random().toString(36).slice(2, 9)}`
let sender: XSender | undefined
let popup: HTMLDivElement | undefined

const SVG_NS = 'http://www.w3.org/2000/svg'

function svgDataUri(innerSvg: string, bg = '#1e2028', stroke = '#f0c66c'): string {
  const raw = `<svg xmlns="${SVG_NS}" width="28" height="28" viewBox="0 0 28 28"><rect width="28" height="28" rx="6" fill="${bg}"/><g transform="translate(6 6)" fill="none" stroke="${stroke}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${innerSvg}</g></svg>`
  return `data:image/svg+xml;utf8,${encodeURIComponent(raw)}`
}

const ICON_PATHS: Record<PromptReferenceKind | 'broken', string> = {
  image: '<rect x="2" y="2" width="12" height="12" rx="2"/><circle cx="6" cy="6" r="1.2"/><path d="m14 10-3.2-3.2L4 14"/>',
  video: '<rect x="1.5" y="3" width="13" height="10" rx="2"/><path d="m6.5 6 4 2-4 2V6Z"/>',
  audio: '<path d="M6 12V4.5l7-1.5v7.5"/><circle cx="4.5" cy="12" r="1.8"/><circle cx="11.5" cy="10.5" r="1.8"/>',
  text: '<path d="M3 3h10v10H3z"/><path d="M5.5 6.5h5M5.5 9.5h3.5"/>',
  broken: '<circle cx="8" cy="8" r="6"/><path d="M8 5v3.5M8 11h.01"/>',
}

const POPUP_AVATARS: Record<PromptReferenceKind, string> = {
  image: svgDataUri(ICON_PATHS.image, '#1e2028', '#f0c66c'),
  video: svgDataUri(ICON_PATHS.video, '#1a2234', '#7cc4ff'),
  audio: svgDataUri(ICON_PATHS.audio, '#162825', '#6ee7b7'),
  text: svgDataUri(ICON_PATHS.text, '#222229', '#c4c4cf'),
}

function createInlineIcon(kind: PromptReferenceKind | 'broken'): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, 'svg')
  svg.setAttribute('viewBox', '0 0 16 16')
  svg.setAttribute('width', '13')
  svg.setAttribute('height', '13')
  svg.setAttribute('fill', 'none')
  svg.setAttribute('stroke', 'currentColor')
  svg.setAttribute('stroke-width', '1.6')
  svg.setAttribute('stroke-linecap', 'round')
  svg.setAttribute('stroke-linejoin', 'round')
  svg.setAttribute('aria-hidden', 'true')
  svg.classList.add('rich-prompt-ref-icon')
  svg.innerHTML = ICON_PATHS[kind]
  return svg
}

const mentions = computed<MentionItem[]>(() =>
  props.references.map((item) => ({
    id: item.tokenKey,
    name: item.label,
    avatar: item.kind === 'image' && item.thumbnailUrl ? ossImageUrl(item.thumbnailUrl, 'thumb') : POPUP_AVATARS[item.kind],
  })),
)

function mentionConfig() {
  return { dialogTitle: props.mentionTitle, callEvery: false, options: mentions.value }
}

function buildReferenceElement(tokenKey: string, removedLabel?: string): HTMLSpanElement {
  const tag = document.createElement('span')
  const item = !removedLabel
    ? props.references.find((entry) => entry.tokenKey === tokenKey)
    : undefined

  if (removedLabel || !item) {
    tag.className = 'rich-prompt-ref is-broken'
    if (removedLabel) {
      tag.dataset.removed = removedLabel
      tag.dataset.reference = ''
    } else {
      tag.dataset.reference = tokenKey
    }
    tag.append(createInlineIcon('broken'))
    const text = document.createElement('span')
    text.textContent = removedLabel ? `${removedLabel} · 已移除` : `${tokenKey} · 已移除`
    tag.append(text)
    return tag
  }

  tag.className = `rich-prompt-ref is-${item.kind}`
  tag.dataset.reference = item.tokenKey

  if (item.kind === 'image' && item.thumbnailUrl) {
    const img = document.createElement('img')
    img.src = ossImageUrl(item.thumbnailUrl, 'thumb')
    img.alt = ''
    img.loading = 'lazy'
    img.decoding = 'async'
    tag.append(img)
  } else {
    tag.append(createInlineIcon(item.kind))
  }

  const labelEl = document.createElement('span')
  labelEl.textContent = item.label
  tag.append(labelEl)
  return tag
}

function referenceHtml(tokenKey: string, removedLabel?: string): string {
  return buildReferenceElement(tokenKey, removedLabel).outerHTML
}

function toModel(value: string): AnyTagProps[][] {
  return value.split('\n').map((line) => {
    const tags: AnyTagProps[] = []
    for (const seg of parsePromptLine(line)) {
      if (seg.type === 'text') {
        tags.push({ type: 'Write', text: seg.text })
        continue
      }
      if (tags.at(-1)?.type !== 'Write') tags.push({ type: 'Write', text: '' })
      tags.push({ type: 'Custom', html: referenceHtml(seg.tokenKey, seg.removedLabel) })
    }
    if (tags.at(-1)?.type !== 'Write') tags.push({ type: 'Write', text: '' })
    return tags
  })
}

function toText(model: AnyTagProps[][]): string {
  return model
    .map((line) =>
      line
        .map((tag) => {
          if (tag.type === 'Write' || tag.type === 'Input') return tag.text ?? ''
          if (tag.type === 'Custom') {
            const template = document.createElement('template')
            template.innerHTML = tag.html
            const el = template.content.querySelector<HTMLElement>('[data-reference], [data-removed]')
            const removed = el?.dataset.removed
            if (removed) return formatPromptToken('', removed)
            const id = el?.dataset.reference
            return id ? formatPromptToken(id) : ''
          }
          return (tag.type === 'Mention' ? '@' : '') + tag.name
        })
        .join(''),
    )
    .join('\n')
}

function close() {
  sender?.bus.emit(XSender.EventSet.EVENT_COMMON_DIALOG_CLOSE)
}

async function insertMention(event: MouseEvent) {
  const id = (event.target as Element).closest<HTMLElement>('.chat-mention-dialog-item')?.dataset.id
  const instance = sender
  if (!instance || !id || !props.references.some((item) => item.tokenKey === id)) return
  const cursor = instance.getCurrentNode()
  if (!cursor || cursor.instance.type !== 'Write') return
  const textBefore = (cursor.node.textContent ?? '').slice(0, cursor.offset)
  const start = textBefore.lastIndexOf('@')
  if (start < 0 || start >= cursor.offset) return
  event.preventDefault()
  event.stopPropagation()
  close()
  const del = cursor.offset - start
  const scrollTop = instance.chatElement.rollBox.scrollTop
  await new Promise<void>((resolve) => {
    instance.bus.emit(
      XSender.EventSet.EVENT_EDITOR_INSERT_CUSTOM,
      { html: referenceHtml(id), del },
      resolve,
    )
  })
  if (sender === instance) {
    prompt.value = toText(instance.getModel())
    instance.chatElement.rollBox.scrollTop = scrollTop
  }
}

async function insertReference(tokenKey: string) {
  const instance = sender
  if (!instance || props.disabled) return
  if (!props.references.some((item) => item.tokenKey === tokenKey)) return
  const cursor = instance.getCurrentNode()
  if (!cursor || cursor.instance.type !== 'Write') {
    instance.focus('last')
  }
  const scrollTop = instance.chatElement.rollBox.scrollTop
  await new Promise<void>((resolve) => {
    instance.bus.emit(
      XSender.EventSet.EVENT_EDITOR_INSERT_CUSTOM,
      { html: referenceHtml(tokenKey), del: 0 },
      resolve,
    )
  })
  if (sender === instance) {
    prompt.value = toText(instance.getModel())
    instance.chatElement.rollBox.scrollTop = scrollTop
  }
}

function handleKey(event: KeyboardEvent) {
  if (event.key === 'Escape') close()
  if (!popup || event.isComposing || !['ArrowUp', 'ArrowDown', 'Enter'].includes(event.key)) return
  const items = [...popup.querySelectorAll<HTMLElement>('.chat-mention-dialog-item')]
  if (!items.length || !items[0]?.getClientRects().length) return
  const active = items.findIndex((item) => item.hasAttribute('data-rich-active'))
  if (event.key === 'Enter') {
    event.preventDefault()
    event.stopImmediatePropagation()
    items[Math.max(0, active)]?.click()
    return
  }
  event.preventDefault()
  event.stopImmediatePropagation()
  items[active]?.removeAttribute('data-rich-active')
  const step = event.key === 'ArrowDown' ? 1 : -1
  const index =
    active < 0
      ? step > 0
        ? 0
        : items.length - 1
      : (active + step + items.length) % items.length
  const next = items[index]
  next?.setAttribute('data-rich-active', '')
  next?.scrollIntoView({ block: 'nearest' })
}

function handlePaste() {
  const instance = sender
  if (!instance) return
  window.setTimeout(() => {
    if (sender !== instance) return
    const text = toText(instance.getModel())
    const hasRawTokenInWrite = instance.getModel().some((line) =>
      line.some((tag) => tag.type === 'Write' && hasPromptToken(tag.text ?? '')),
    )
    if (hasRawTokenInWrite) {
      void instance.reset({ chatNode: toModel(text), clearHistory: false })
    }
    if (prompt.value !== text) prompt.value = text
  }, 0)
}

function closeOutside(event: PointerEvent) {
  if (
    event.target instanceof Node
    && !host.value?.contains(event.target)
    && !popup?.contains(event.target)
  ) {
    close()
  }
}

function syncEditableState() {
  if (!sender) return
  const editable = sender.chatElement.richText.querySelector<HTMLElement>('[contenteditable]')
  if (editable) {
    editable.setAttribute('contenteditable', props.disabled ? 'false' : 'true')
  }
}

function refreshRenderedChips() {
  if (!host.value) return
  for (const tag of host.value.querySelectorAll<HTMLElement>('[data-reference], [data-removed]')) {
    const removed = tag.dataset.removed
    const nextEl = buildReferenceElement(tag.dataset.reference ?? '', removed || undefined)
    tag.className = nextEl.className
    tag.replaceChildren(...nextEl.childNodes)
  }
}

onMounted(async () => {
  await nextTick()
  if (!host.value) return
  popup = document.createElement('div')
  const dialog = host.value.closest('.ui-dialog')
  popup.className = dialog ? 'rich-mention-layer rich-mention-layer--dialog' : 'rich-mention-layer'
  const container = dialog ?? document.body
  container.append(popup)
  popup.addEventListener('mousedown', (event) => event.preventDefault())
  popup.addEventListener('click', insertMention, true)
  host.value.addEventListener('keydown', handleKey, true)
  host.value.addEventListener('paste', handlePaste, true)
  document.addEventListener('pointerdown', closeOutside, true)

  const instance = new XSender(host.value, {
    placeholder: props.placeholder,
    autoFocus: false,
    chatStyle: {
      maxHeight: props.expanded ? '100%' : props.maxHeight,
      fontSize: '14px',
      lineHeight: '1.6',
    },
    getPopupContainer: () => popup!,
    mentionConfig: mentionConfig(),
    keyboardSendFun: () => false,
    keyboardWrapFun: (event) => event.key === 'Enter' && !event.isComposing,
  })
  sender = instance
  instance.chatElement.richText.setAttribute('aria-label', '提示词')
  instance.chatElement.richText.setAttribute('role', 'textbox')
  instance.chatElement.richText.setAttribute('aria-multiline', 'true')
  instance.bus.on(busKey, XSender.EventSet.EVENT_COMMON_CHANGE, () => {
    const value = toText(instance.getModel())
    if (prompt.value !== value) prompt.value = value
  })
  await instance.reset({ chatNode: toModel(prompt.value), clearHistory: true })
  instance.chatElement.rollBox.scrollTop = 0
  if (document.activeElement === instance.chatElement.richText) {
    instance.chatElement.richText.blur()
  }
  syncEditableState()
})

watch(
  () => props.references,
  () => {
    if (!sender) return
    sender.updateConfig({ mentionConfig: mentionConfig() })
    if (!hasPromptToken(prompt.value)) return
    refreshRenderedChips()
  },
  { deep: true },
)

watch(
  () => props.disabled,
  () => syncEditableState(),
)

watch(prompt, (value) => {
  if (sender && value !== toText(sender.getModel())) {
    void sender.reset({ chatNode: toModel(value), clearHistory: false }).then(() => {
      syncEditableState()
    })
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', closeOutside, true)
  host.value?.removeEventListener('keydown', handleKey, true)
  host.value?.removeEventListener('paste', handlePaste, true)
  sender?.bus.offKeyEvent(busKey)
  close()
  sender?.bus.emit(XSender.EventSet.EVENT_COMMON_DESTROY)
  popup?.remove()
})

defineExpose({ insertReference })
</script>

<template>
  <div
    ref="host"
    class="rich-prompt-input nodrag nopan nowheel"
    :style="{ '--rich-prompt-min-height': `${minHeight}px` }"
    :data-has-prompt="!!prompt.trim()"
    :data-expanded="expanded"
    :data-bordered="bordered"
    :data-disabled="disabled"
    @pointerdown.stop
    @mousedown.stop
    @keydown.stop
    @wheel.stop
  />
</template>

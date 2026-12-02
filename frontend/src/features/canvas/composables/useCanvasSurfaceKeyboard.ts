import { onBeforeUnmount, onMounted, type Ref } from 'vue'

export interface UseCanvasSurfaceKeyboardOptions {
  interactionMode: Ref<'select' | 'pan'>
  spacePanning: Ref<boolean>
  isBlocked: () => boolean
  isDirty: () => boolean
  onGroup: () => void
  onUngroup: () => void
}

function isTextEditingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false
  return Boolean(
    target.closest("input, textarea, select, [contenteditable]:not([contenteditable='false']), [role='textbox']"),
  )
}

function isInteractiveControlTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false
  return Boolean(
    target.closest("button, a[href], [role='button'], [role='combobox'], [role='menuitem'], [role='option'], summary, video, audio"),
  )
}

function hasOpenModalDialog(): boolean {
  return Boolean(document.querySelector('[role="dialog"], [role="alertdialog"]'))
}

export function useCanvasSurfaceKeyboard(options: UseCanvasSurfaceKeyboardOptions) {
  function handleWindowKeyDown(event: KeyboardEvent) {
    if (
      event.isComposing
      || isTextEditingTarget(event.target)
      || options.isBlocked()
      || hasOpenModalDialog()
    ) {
      return
    }
    const onInteractiveControl = isInteractiveControlTarget(event.target)
    if (event.code === 'Space') {
      if (onInteractiveControl) return
      event.preventDefault()
      options.spacePanning.value = true
      return
    }
    if (!event.ctrlKey && !event.metaKey && !event.altKey) {
      if (onInteractiveControl) return
      const lower = event.key.toLowerCase()
      if (lower === 'v') {
        options.interactionMode.value = 'select'
        return
      }
      if (lower === 'h') {
        options.interactionMode.value = 'pan'
        return
      }
    }
    if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 'g') {
      event.preventDefault()
      if (event.shiftKey) options.onUngroup()
      else options.onGroup()
    }
  }

  function handleWindowKeyUp(event: KeyboardEvent) {
    if (event.code === 'Space') {
      options.spacePanning.value = false
    }
  }

  function handleWindowBlur() {
    options.spacePanning.value = false
  }

  function handleBeforeUnload(event: BeforeUnloadEvent) {
    if (!options.isDirty()) return
    event.preventDefault()
  }

  onMounted(() => {
    window.addEventListener('keydown', handleWindowKeyDown)
    window.addEventListener('keyup', handleWindowKeyUp)
    window.addEventListener('blur', handleWindowBlur)
    window.addEventListener('beforeunload', handleBeforeUnload)
  })

  onBeforeUnmount(() => {
    window.removeEventListener('keydown', handleWindowKeyDown)
    window.removeEventListener('keyup', handleWindowKeyUp)
    window.removeEventListener('blur', handleWindowBlur)
    window.removeEventListener('beforeunload', handleBeforeUnload)
  })
}

import { computed, nextTick, onBeforeUnmount, ref, type Ref } from 'vue'
import type { Connection, FinalConnectionState, XYPosition } from '@xyflow/vue'
import {
  canvasWorkNodeKinds,
  canConnectCanvasKinds,
  type CanvasDocument,
  type CanvasNode,
  type CanvasNodeKind,
} from '../canvas-model'
import type { CanvasMenuState } from '../components/CanvasContextMenu.vue'

export interface UseCanvasContextMenuOptions {
  getCanvas: () => CanvasDocument
  stage: Ref<HTMLElement | undefined>
  getMenuRoot: () => HTMLElement | undefined
  snap: Ref<boolean>
  connecting: Ref<boolean>
  screenToFlowPosition: (point: XYPosition) => XYPosition
  addCanvasNode: (canvas: CanvasDocument, type: CanvasNodeKind, x: number, y: number) => CanvasNode
  connect: (connection: Connection) => void
}

export function useCanvasContextMenu(options: UseCanvasContextMenuOptions) {
  const menu = ref<CanvasMenuState>()
  let touchStart: { point: XYPosition; timer: number } | undefined

  const menuKinds = computed(() => {
    const source = options.getCanvas().nodes.find((node) => node.id === menu.value?.from)
    if (!source) return canvasWorkNodeKinds
    return canvasWorkNodeKinds.filter((kind) =>
      menu.value?.reverse ? canConnectCanvasKinds(kind, source.type) : canConnectCanvasKinds(source.type, kind),
    )
  })

  async function openMenu(
    point: XYPosition,
    details: Pick<CanvasMenuState, 'node' | 'edge' | 'from' | 'reverse'> = {},
  ) {
    const bounds = options.stage.value?.getBoundingClientRect()
    if (!bounds) return
    const position = options.screenToFlowPosition(point)
    if (options.snap.value) {
      position.x = Math.round(position.x / 24) * 24
      position.y = Math.round(position.y / 24) * 24
    }
    menu.value = { x: point.x - bounds.left, y: point.y - bounds.top, position, ...details }
    if (details.from && !menuKinds.value.length) {
      menu.value = undefined
      return
    }
    await nextTick()
    const menuEl = options.getMenuRoot()
    if (!menu.value || !menuEl) return
    menu.value.x = Math.max(6, Math.min(menu.value.x, bounds.width - menuEl.offsetWidth - 6))
    menu.value.y = Math.max(6, Math.min(menu.value.y, bounds.height - menuEl.offsetHeight - 6))
    menuEl.querySelector<HTMLButtonElement>('button[role="menuitem"]')?.focus({ preventScroll: true })
  }

  function contextMenu(event: MouseEvent, details?: Parameters<typeof openMenu>[1]) {
    event.preventDefault()
    if ((event.target as Element).closest('input, textarea, [contenteditable]')) return
    void openMenu({ x: event.clientX, y: event.clientY }, details)
  }

  function stageKey(event: KeyboardEvent) {
    if (event.key === 'Escape' && menu.value) {
      menu.value = undefined
      options.stage.value?.focus()
    }
    if (event.target !== options.stage.value || !((event.shiftKey && event.key === 'F10') || event.key === 'ContextMenu')) {
      return
    }
    event.preventDefault()
    const bounds = options.stage.value.getBoundingClientRect()
    void openMenu({ x: bounds.left + bounds.width / 3, y: bounds.top + bounds.height / 3 })
  }

  function cancelTouchMenu() {
    if (!touchStart) return
    window.clearTimeout(touchStart.timer)
    touchStart = undefined
  }

  function stagePointerDown(event: PointerEvent) {
    if (!options.getMenuRoot()?.contains(event.target as Node)) menu.value = undefined
    cancelTouchMenu()
    if (
      event.pointerType !== 'touch'
      || !(event.target instanceof Element)
      || !event.target.closest('.vue-flow__pane')
      || event.target.closest('.vue-flow__node, .vue-flow__edge')
    ) {
      return
    }
    const point = { x: event.clientX, y: event.clientY }
    touchStart = {
      point,
      timer: window.setTimeout(() => {
        touchStart = undefined
        void openMenu(point)
      }, 500),
    }
  }

  function stagePointerMove(event: PointerEvent) {
    if (touchStart && Math.hypot(touchStart.point.x - event.clientX, touchStart.point.y - event.clientY) > 8) {
      cancelTouchMenu()
    }
  }

  function addNode(type: CanvasNodeKind) {
    const placement = menu.value
    if (!placement) return
    menu.value = undefined
    const node = options.addCanvasNode(options.getCanvas(), type, placement.position.x, placement.position.y)
    if (placement.from) {
      options.connect({
        source: placement.reverse ? node.id : placement.from,
        target: placement.reverse ? placement.from : node.id,
        sourceHandle: null,
        targetHandle: null,
      })
    }
  }

  function connectionEnded(event: MouseEvent | TouchEvent, connection: FinalConnectionState) {
    options.connecting.value = false
    const from = connection.fromNode?.id
    if (connection.isValid || !from) return
    const point = 'changedTouches' in event ? event.changedTouches[0] : event
    if (!point) return
    const target = document.elementFromPoint(point.clientX, point.clientY)
    if (!target?.closest('.vue-flow__pane') || target.closest('.vue-flow__node, .vue-flow__handle, .vue-flow__edge')) return
    void openMenu({ x: point.clientX, y: point.clientY }, { from, reverse: connection.fromHandle?.type === 'target' })
  }

  onBeforeUnmount(cancelTouchMenu)

  return {
    menu,
    menuKinds,
    contextMenu,
    stageKey,
    cancelTouchMenu,
    stagePointerDown,
    stagePointerMove,
    addNode,
    connectionEnded,
  }
}

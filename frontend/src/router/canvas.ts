import type { RouteRecordRaw } from 'vue-router'

export const canvasEditorRoute: RouteRecordRaw = {
  path: '/canvas/:canvasId([A-Za-z0-9_-]+)',
  name: 'canvas-editor',
  component: () => import('@/features/canvas/views/CanvasEditorView.vue'),
  props: true,
  meta: { title: '画布编辑', requiresAuth: true },
}

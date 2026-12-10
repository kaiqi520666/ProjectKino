import type { Component } from 'vue'
import { BookOpen, Film, Sparkles, Workflow } from 'lucide-vue-next'

export interface SiteNavItem {
  label: string
  to: string
  icon?: Component
}

export const siteNavigation: readonly SiteNavItem[] = [
  { label: '成片案例', to: '/#showcase', icon: Film },
  { label: '创作引擎', to: '/#modes', icon: Sparkles },
  { label: '制作流程', to: '/#workflow', icon: Workflow },
  { label: 'API 文档', to: '/api-docs', icon: BookOpen },
]

import type { Component } from 'vue'
import { BookOpen, Film, Sparkles, Workflow } from 'lucide-vue-next'

export interface SiteNavItem {
  label: string
  to: string
  icon?: Component
}

export const siteNavigation: readonly SiteNavItem[] = [
  { label: '作品展示', to: '/#works', icon: Film },
  { label: '创作能力', to: '/#features', icon: Sparkles },
  { label: '创作流程', to: '/#workflow', icon: Workflow },
  { label: 'API 文档', to: '/api-docs', icon: BookOpen },
]

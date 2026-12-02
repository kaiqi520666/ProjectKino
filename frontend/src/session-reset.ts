import type { Pinia } from 'pinia'
import { useAnnouncementStore } from '@/features/announcements/announcement-store'
import { useArtStylesStore } from '@/features/art-styles/art-styles-store'
import { useUserAssetsStore } from '@/features/assets/user-assets-store'
import { useBannersStore } from '@/features/banners/banners-store'
import { useCanvasStore } from '@/features/canvas/canvas-store'
import { useAssetExtractStore } from '@/features/studio/asset-extract-store'
import { useBatchJobStore } from '@/features/studio/batch-job-store'
import { useScriptJobStore } from '@/features/studio/script-job-store'
import { useStoryboardJobStore } from '@/features/studio/storyboard-job-store'
import { useStudioStore } from '@/features/studio/studio-store'
import { useAuthStore } from '@/stores/auth'
import { useModelCatalogStore } from '@/stores/modelCatalog'

/**
 * Reset every user-scoped and session-cached Pinia store on logout or 401 expiry
 * so switching accounts in the same browser tab never leaks stale state.
 */
export function resetSessionStores(pinia?: Pinia): void {
  useAuthStore(pinia).clearSession()
  useAnnouncementStore(pinia).clearSession()
  useArtStylesStore(pinia).clear()
  useBannersStore(pinia).clear()
  useUserAssetsStore(pinia).clear()
  useScriptJobStore(pinia).clearAll()
  useAssetExtractStore(pinia).clearAll()
  useStoryboardJobStore(pinia).clearAll()
  useBatchJobStore(pinia).clearAll()
  useStudioStore(pinia).clearProjects()
  useCanvasStore(pinia).clearAll()
  useModelCatalogStore(pinia).clear()
}

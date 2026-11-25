import {
  FileText,
  Film,
  Image as ImageIcon,
  Music,
  Package,
  UserRound,
} from 'lucide-vue-next'
import type { StudioAssetKind } from '@/features/studio/studio-assets'
import type { AssetMediaKind } from './asset-library-types'

export const ASSET_KIND_ICONS: Record<AssetMediaKind, typeof ImageIcon> = {
  image: ImageIcon,
  video: Film,
  audio: Music,
  text: FileText,
}

export const PROJECT_KIND_ICONS: Record<StudioAssetKind, typeof UserRound> = {
  character: UserRound,
  scene: ImageIcon,
  prop: Package,
}

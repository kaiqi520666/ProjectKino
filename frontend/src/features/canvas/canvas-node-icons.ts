import { AudioLines, Box, Clapperboard, FileText, Group, Image, ImagePlus, Video } from 'lucide-vue-next'
import type { CanvasNodeKind } from './canvas-model'

export const canvasNodeIcons = {
  text: FileText,
  image: Image,
  video: Clapperboard,
  audio: AudioLines,
  'image-generation': ImagePlus,
  'video-generation': Video,
  director: Box,
  group: Group,
} satisfies Record<CanvasNodeKind, typeof Image>

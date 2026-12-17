import { uploadFileToOss } from '@/lib/oss'
import type { CanvasMedia } from '../canvas-model'
import type { DirectorSceneState } from './types'

export interface DirectorCoverResult {
  url: string
  key: string
  media: CanvasMedia
}

/**
 * 懒加载 Three.js 离屏导出器，抓取主机位缩略图并上传 OSS。
 * 这样主画布包无需同步引入 Three.js，同时保证导演台封面与下游参考图始终为持久化 URL。
 */
export async function captureDirectorNodeCover(options: {
  scene: DirectorSceneState
  title: string
  upstreamPanoramaUrl?: string
  shortSide?: number
}): Promise<DirectorCoverResult> {
  const { exportDirectorScreenshot } = await import('./media-exporter')
  const file = await exportDirectorScreenshot({
    scene: options.scene,
    cameraId: options.scene.activeCameraId,
    progress01: 0,
    upstreamPanoramaUrl: options.upstreamPanoramaUrl,
    shortSide: options.shortSide ?? 540,
    format: 'image/jpeg',
    quality: 0.88,
  })
  const uploaded = await uploadFileToOss(file, 'image')
  const name = `${options.title.trim() || '3D 导演台'}-构图.jpg`
  return {
    url: uploaded.url,
    key: uploaded.key,
    media: {
      url: uploaded.url,
      key: uploaded.key,
      name,
      createdAt: new Date().toISOString(),
    },
  }
}

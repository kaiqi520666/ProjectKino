import type { ImageAspectRatio } from '../../../components/ui/image-types'
import { defaultArtStyle } from './art-styles.ts'

export const videoRatios: readonly ImageAspectRatio[] = ['9:16', '16:9', '1:1', '4:3', '3:4']
export const segmentDurations = [15, 30] as const
export type SegmentDuration = typeof segmentDurations[number]
export const defaultSegmentDuration: SegmentDuration = 30
export const episodeDurationPresets = [60, 90, 120, 180, 300] as const
export const minEpisodeDuration = 60
export const maxEpisodeDuration = 600
export const defaultEpisodeDuration = 60
export const maxInitialEpisodes = 30
export const maxInitialTotalSeconds = 3600
export const maxScriptUploadMb = 2
export const contentLanguages = [
  { value: 'zh-CN', label: '简体中文' },
]
export const storyAssistGenres = [
  '玄幻',
  '剧情',
  '奇幻',
  '科幻',
  '冒险',
  '动作',
  '爱情',
  '年代',
  '传奇',
  '成长',
  '家庭',
  '家族',
  '萌宝',
  '悬疑',
  '惊悚',
  '恐怖',
  '志怪',
  '古装',
  '都市',
  '青春',
  '喜剧',
  '灾难',
  '战争',
  '魔幻',
] as const
export type StoryAssistGenre = typeof storyAssistGenres[number]
export const maxStoryAssistGenres = 3
export const storyAssistCharacterCounts = [1, 2, 3, 4] as const
export const storyAssistSceneCounts = [1, 2, 3] as const
export const storyAssistPropCounts = [0, 1, 2, 3] as const
export const defaultStoryAssistCounts = {
  characterCount: 2,
  sceneCount: 2,
  propCount: 2,
} as const
export type DramaImageTier = 'web' | '1k' | '2k' | '4k'

export interface DramaSettings {
  name: string
  ratio: ImageAspectRatio
  language: string
  visualStyle: string
  episodeCount: number
  maxSegmentDuration: SegmentDuration
  secondsPerEpisode?: number
  backgroundMusic: boolean
  imageModelId?: string
  imageTier?: DramaImageTier
  videoModelId?: string
}

export type DramaCreation =
  | { mode: 'story'; settings: DramaSettings; story: string }
  | { mode: 'upload'; settings: DramaSettings; file: File }

type DramaSettingsDraft = Omit<DramaSettings, 'episodeCount' | 'secondsPerEpisode'> & {
  episodeCount: number | ''
  secondsPerEpisode: number | ''
}

export function maxEpisodesForDuration(secondsPerEpisode: number | ''): number {
  if (
    typeof secondsPerEpisode !== 'number' ||
    !Number.isFinite(secondsPerEpisode) ||
    secondsPerEpisode < minEpisodeDuration
  ) {
    return maxInitialEpisodes
  }
  const clamped = Math.min(maxEpisodeDuration, Math.round(secondsPerEpisode))
  return Math.max(1, Math.min(maxInitialEpisodes, Math.floor(maxInitialTotalSeconds / clamped)))
}

export function formatDurationPresetLabel(seconds: number): string {
  const safe = Math.max(0, Math.round(seconds))
  if (safe >= 60 && safe % 30 === 0) {
    return `${safe / 60} 分钟`
  }
  return formatDurationLabel(safe)
}

export function formatDurationLabel(seconds: number): string {
  const safe = Math.max(0, Math.round(seconds))
  const mins = Math.floor(safe / 60)
  const rem = safe % 60
  if (mins === 0) return `${rem} 秒`
  if (rem === 0) return `${mins} 分钟`
  return `${mins} 分 ${rem} 秒`
}

export function initialDramaSettings(): DramaSettingsDraft {
  return {
    name: '',
    ratio: '9:16',
    language: 'zh-CN',
    visualStyle: defaultArtStyle,
    episodeCount: 1,
    maxSegmentDuration: defaultSegmentDuration,
    secondsPerEpisode: defaultEpisodeDuration,
    backgroundMusic: false,
    imageModelId: undefined,
    imageTier: '1k',
    videoModelId: undefined,
  }
}

export function resolveDramaSettings(draft: DramaSettingsDraft): DramaSettings | null {
  const name = draft.name.trim()
  const visualStyle = draft.visualStyle.trim()
  const { episodeCount, secondsPerEpisode } = draft
  if (
    !name ||
    !videoRatios.includes(draft.ratio) ||
    !contentLanguages.some(({ value }) => value === draft.language) ||
    !visualStyle ||
    !segmentDurations.includes(draft.maxSegmentDuration) ||
    typeof draft.backgroundMusic !== 'boolean' ||
    typeof episodeCount !== 'number' ||
    !Number.isSafeInteger(episodeCount) ||
    episodeCount < 1 ||
    episodeCount > maxInitialEpisodes ||
    typeof secondsPerEpisode !== 'number' ||
    !Number.isSafeInteger(secondsPerEpisode) ||
    secondsPerEpisode < minEpisodeDuration ||
    secondsPerEpisode > maxEpisodeDuration ||
    episodeCount * secondsPerEpisode > maxInitialTotalSeconds
  ) {
    return null
  }
  return { ...draft, name, visualStyle, episodeCount, secondsPerEpisode }
}

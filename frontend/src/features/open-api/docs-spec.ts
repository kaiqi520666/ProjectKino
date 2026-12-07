import type { DataTableColumn } from '@/components/ui/UiDataTable.vue'
import type { PublicApiLimits } from './api'

export interface ApiParamRow {
  field: string
  alias?: string
  type: string
  required: boolean
  description: string
  codes?: readonly string[]
}

export const API_DOCS_SECTIONS = [
  { id: 'overview', num: '1', label: '基础规范' },
  { id: 'endpoints', num: '2', label: '接口清单' },
  { id: 'image-api', num: '3', label: '图片生成与编辑' },
  { id: 'video-api', num: '4', label: '视频生成' },
  { id: 'python-examples', num: '5', label: 'Python 示例' },
  { id: 'models', num: '6', label: '可用模型与单价' },
] as const

export const ENDPOINT_ROWS = [
  { method: 'GET', path: '/models', summary: '查询当前可用图片/视频模型清单与账号折算单价' },
  { method: 'GET', path: '/credits/balance', summary: '查询账户可用积分、冻结积分与倍率' },
  { method: 'POST', path: '/images/generations', summary: '提交异步生图任务（文生图，也支持传入可选参考图 URL）' },
  { method: 'GET', path: '/images/generations/{task_id}', summary: '间隔 5 秒轮询生图结果' },
  { method: 'POST', path: '/images/edits', summary: '提交异步图片编辑任务（基于参考图 URL 按提示词编辑或重绘）' },
  { method: 'GET', path: '/images/edits/{task_id}', summary: '间隔 5 秒轮询图片编辑结果' },
  { method: 'POST', path: '/videos', summary: '提交异步生视频任务（支持参考图/视频/音频 URL）' },
  { method: 'GET', path: '/videos/{task_id}', summary: '间隔 20 秒轮询视频结果与进度' },
] as const

export const ENDPOINT_COLUMNS: DataTableColumn[] = [
  { key: 'method', label: '方法', width: '88px' },
  { key: 'path', label: '路径', width: '280px' },
  { key: 'summary', label: '说明' },
]

export const PARAM_COLUMNS: DataTableColumn[] = [
  { key: 'field', label: '参数', width: '200px' },
  { key: 'type', label: '类型', width: '108px' },
  { key: 'required', label: '必填', width: '76px', align: 'center' },
  { key: 'description', label: '说明' },
]

export const IMAGE_PARAM_ROWS: readonly ApiParamRow[] = [
  { field: 'prompt', type: 'string', required: true, description: '生图或图片编辑提示词' },
  { field: 'model', type: 'string', required: false, description: '图片模型 ID，见下方实时可用模型清单' },
  {
    field: 'size',
    alias: 'ratio',
    type: 'string',
    required: false,
    description: '画面比例或常见像素尺寸（默认 16:9）',
    codes: ['16:9', '9:16', '1:1', '1024x1024'],
  },
  {
    field: 'tier',
    alias: 'quality',
    type: 'string',
    required: false,
    description: '分辨率档位（默认 1k）',
    codes: ['web', '1k', '2k', '4k'],
  },
  {
    field: 'images',
    alias: 'image / reference_images',
    type: 'string[]',
    required: false,
    description: '参考图公网 http(s) URL 数组；图片编辑（/v1/images/edits）必填，生图可选，数量不超过模型上限',
  },
  {
    field: 'n / response_format',
    type: 'int / string',
    required: false,
    description: 'n 固定为 1；response_format 固定为 url',
  },
]

export const VIDEO_PARAM_ROWS: readonly ApiParamRow[] = [
  {
    field: 'prompt',
    type: 'string',
    required: true,
    description: '视频提示词；传入参考素材后可按数组顺序使用标签引用对应素材',
    codes: ['@[图片1]', '@[视频1]', '@[音频1]'],
  },
  { field: 'model', type: 'string', required: false, description: '视频模型 ID，见下方实时可用模型清单' },
  {
    field: 'ratio',
    alias: 'size',
    type: 'string',
    required: false,
    description: '画面比例或像素尺寸',
    codes: ['16:9', '9:16', '1:1', '1280x720'],
  },
  {
    field: 'resolution',
    type: 'string',
    required: false,
    description: '输出分辨率，需符合所选模型支持列表',
    codes: ['480p', '720p', '1080p', '4k'],
  },
  {
    field: 'duration',
    alias: 'seconds',
    type: 'int',
    required: false,
    description: '视频时长（秒），须在所选模型支持的时长范围内',
  },
  {
    field: 'reference_*',
    alias: 'media',
    type: 'string[]',
    required: false,
    description: '公网 http(s) URL 数组，兼容 media: [{"type", "url"}]',
    codes: ['reference_images', 'reference_videos', 'reference_audios'],
  },
]

export function buildImageSubmitExampleJson(modelId: string, limits: PublicApiLimits): string {
  return JSON.stringify(
    {
      id: 'img_550e8400-e29b-41d4-a716-446655440000',
      object: 'image.task',
      model: modelId,
      status: 'queued',
      progress: 0,
      created: 1764658000,
      poll_interval: limits.imagePollIntervalSeconds,
    },
    null,
    2,
  )
}

export function buildImageCompleteExampleJson(modelId: string): string {
  return JSON.stringify(
    {
      id: 'img_550e8400-e29b-41d4-a716-446655440000',
      object: 'image.task',
      model: modelId,
      status: 'completed',
      progress: 100,
      expires_at: '2026-12-03T07:00:25+00:00',
      expired: false,
      data: [{ url: 'https://.../api-temp/.../image.png' }],
      usage: { credits: '2.0000' },
    },
    null,
    2,
  )
}

export function buildVideoSubmitExampleJson(modelId: string, limits: PublicApiLimits): string {
  return JSON.stringify(
    {
      id: 'vid_550e8400-e29b-41d4-a716-446655440000',
      object: 'video',
      model: modelId,
      status: 'queued',
      progress: 0,
      created_at: 1764658000,
      seconds: 5,
      resolution: '720p',
      ratio: '16:9',
      poll_interval: limits.videoPollIntervalSeconds,
    },
    null,
    2,
  )
}

export function buildVideoCompleteExampleJson(modelId: string): string {
  return JSON.stringify(
    {
      id: 'vid_550e8400-e29b-41d4-a716-446655440000',
      object: 'video',
      model: modelId,
      status: 'completed',
      progress: 100,
      expires_at: '2026-12-03T07:02:00+00:00',
      expired: false,
      duration: 5.04,
      video_url: 'https://.../api-temp/.../video.mp4',
      usage: { credits: '8.0000' },
    },
    null,
    2,
  )
}

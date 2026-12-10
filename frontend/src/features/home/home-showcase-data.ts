export interface ShowcaseMediaItem {
  id: string
  label: string
  sublabel: string
  src: string
  alt: string
}

export interface ModelBadgeItem {
  name: string
  spec: string
  kind: 'video' | 'image'
}

export interface StyleSampleItem {
  id: string
  title: string
  category: string
  src: string
  alt: string
}

export interface WorkflowPipelineStep {
  number: string
  title: string
  summary: string
  tag: string
}

export const YUYE_SHOWCASE = {
  title: '雨夜旧剑',
  episodeTitle: '第 1 集 · 断桥旧怨',
  durationLabel: '01:00',
  videoUrl: 'https://image.nodepass.net/framedrama/system/showcase/yuye/ep1-web.mp4',
  heroLoopUrl: 'https://image.nodepass.net/framedrama/system/showcase/yuye/hero-loop.mp4',
  coverUrl: '/images/home/yuye/cover.webp',
  specs: ['真人电影写实', '16:9', '2×30s 连续分镜', 'Seedance 2.5 1080p'] as const,
  promptTokens: [
    { key: '@[图片1]', label: '沈孤舟 · 角色定妆' },
    { key: '@[图片2]', label: '影七 · 角色定妆' },
    { key: '@[图片3~6]', label: '暴雨古石桥 · 4 视角空间锁定' },
  ] as const,
  bridgeViews: [
    { id: 'bridge-front', label: '主视角', sublabel: '暴雨古石桥', src: '/images/home/yuye/bridge-front.webp', alt: '暴雨古石桥主视角，青石拱桥与暖橘灯笼' },
    { id: 'bridge-reverse', label: '反打视角', sublabel: '同空间对向机位', src: '/images/home/yuye/bridge-reverse.webp', alt: '暴雨古石桥反打视角，桥面延伸至雨雾竹林' },
    { id: 'bridge-left', label: '侧面视角', sublabel: '空间纵深延续', src: '/images/home/yuye/bridge-left.webp', alt: '暴雨古石桥侧面机位' },
    { id: 'bridge-high', label: '俯拍全景', sublabel: '全局调度参考', src: '/images/home/yuye/bridge-high.webp', alt: '暴雨古石桥俯拍全景' },
  ] as readonly ShowcaseMediaItem[],
  templeViews: [
    { id: 'temple-front', label: '主视角', sublabel: '烛火荒庙', src: '/images/home/yuye/temple-front.webp', alt: '烛火荒庙大堂主视角，门外暴雨闪电与室内暖烛' },
    { id: 'temple-reverse', label: '反打视角', sublabel: '同空间对向机位', src: '/images/home/yuye/temple-reverse.webp', alt: '烛火荒庙反打视角' },
    { id: 'temple-left', label: '侧面视角', sublabel: '红柱纵深机位', src: '/images/home/yuye/temple-left.webp', alt: '烛火荒庙侧面机位' },
    { id: 'temple-high', label: '俯拍全景', sublabel: '全局调度参考', src: '/images/home/yuye/temple-high.webp', alt: '烛火荒庙俯拍全景' },
  ] as readonly ShowcaseMediaItem[],
  castAndProps: [
    { id: 'char-shen', label: '沈孤舟', sublabel: '角色定妆 · 面部 + 三视图', src: '/images/home/yuye/char-shen.webp', alt: '沈孤舟角色定妆图，素白粗麻长衫与面部特写' },
    { id: 'char-ying', label: '影七', sublabel: '角色定妆 · 面部 + 三视图', src: '/images/home/yuye/char-ying.webp', alt: '影七角色定妆图，玄黑斗篷刺客与面部特写' },
    { id: 'prop-sword', label: '青钢长剑', sublabel: '道具设定', src: '/images/home/yuye/prop-sword.webp', alt: '青钢长剑道具设定图' },
    { id: 'prop-daggers', label: '精钢双短刃', sublabel: '道具设定', src: '/images/home/yuye/prop-daggers.webp', alt: '精钢双短刃道具设定图' },
  ] as readonly ShowcaseMediaItem[],
} as const

export const MODEL_MATRIX: readonly ModelBadgeItem[] = [
  { name: 'Seedance 2.5', spec: '4K · 30s', kind: 'video' },
  { name: 'HappyWan', spec: '45s · 50 图参考', kind: 'video' },
  { name: 'Magi 2', spec: '1080p 长镜头', kind: 'video' },
  { name: 'Seedance 2.0', spec: '极速出片', kind: 'video' },
  { name: 'Nano Banana 3', spec: '4K · 14 图参考', kind: 'image' },
  { name: 'GPT Image 2.6', spec: '精修 & 局部还原', kind: 'image' },
]

export const STYLE_SAMPLES: readonly StyleSampleItem[] = [
  { id: 'wuxia', title: '竹影行', category: '东方武侠', src: '/images/home/cover-wuxia.webp', alt: '红衣女侠立于青绿竹林中' },
  { id: 'city', title: '下一站，晴天', category: '都市奇遇', src: '/images/home/cover-city.webp', alt: '白夹克短发女孩站在有轨电车街头' },
  { id: 'fantasy', title: '云上来信', category: '奇幻远景', src: '/images/home/scene-fantasy.webp', alt: '旅行者立于古石桥望向云海悬崖城堡' },
  { id: 'scifi', title: '星际回声', category: '未来科幻', src: '/images/home/scene-scifi.webp', alt: '宇航员透过空间站观景窗望向行星' },
]

export const WORKFLOW_PIPELINE: readonly WorkflowPipelineStep[] = [
  { number: '01', title: '剧本与分集', summary: '一句灵感扩写或粘贴既有剧本，自动拆解集数、场次与节奏。', tag: '结构化剧本' },
  { number: '02', title: '资产定妆与四视角', summary: '自动提取角色、场景与道具，一键生成定妆图与场景四机位视角。', tag: '一致性锁定' },
  { number: '03', title: '多模态连续分镜', summary: '自动绑定角色参考图与上段尾帧，支持多模型并发批量出视频。', tag: '首尾帧衔接' },
  { number: '04', title: '一键合成整集', summary: '云端自动拼接成片，支持单段重绘替换，直接下载高清 MP4。', tag: '成品直出' },
]

export const OPEN_API_SNIPPET = `import requests

BASE = "https://framedrama.nodepass.net/v1"
HEADERS = {
    "Authorization": "Bearer sk-fd-your-api-key",
    "Idempotency-Key": "yuye-clip-01",
}

resp = requests.post(f"{BASE}/videos", headers=HEADERS, json={
    "model": "cc-sd2.5-1080",
    "prompt": "雨夜青石桥，@[图片1] 沈孤舟拔剑迎击 @[图片2] 影七，电影冷暖光影",
    "ratio": "16:9",
    "duration": 15,
    "image_urls": [
        "https://cdn.example.com/shen.jpg",
        "https://cdn.example.com/ying.jpg",
    ],
})
task_id = resp.json()["id"]  # GET /v1/videos/{task_id} 轮询结果`

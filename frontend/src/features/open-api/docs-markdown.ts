import type { PublicApiCatalogOut, PublicApiLimits, PublicApiModelItem } from './api'

export const DEFAULT_PUBLIC_API_LIMITS: PublicApiLimits = {
  imagePollIntervalSeconds: 5,
  videoPollIntervalSeconds: 20,
  mediaRetentionHours: 24,
  maxInflightImages: 4,
  maxInflightVideos: 2,
  submitRpmLimit: 30,
  pollRpmLimit: 120,
}

export function formatCreditNumber(value: string | number): string {
  const num = Number(value)
  if (!Number.isFinite(num)) return String(value)
  return Number(num.toFixed(4)).toString()
}

export function readStringArray(caps: Record<string, unknown>, key: string): string[] {
  const raw = caps[key]
  if (!Array.isArray(raw)) return []
  return raw.filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
}

export function readNumberCap(caps: Record<string, unknown>, key: string, fallback: number): number {
  const raw = caps[key]
  const parsed = typeof raw === 'number' ? raw : Number(raw)
  return Number.isFinite(parsed) ? parsed : fallback
}

export function formatImagePriceSummary(model: PublicApiModelItem): string {
  if (!model.imagePrices.length) return '-'
  return model.imagePrices
    .map((p) => `${p.tier.toUpperCase()}: ${formatCreditNumber(p.creditPrice)}`)
    .join(' / ')
}

export function formatVideoPriceSummary(model: PublicApiModelItem): string {
  if (!model.videoPrices.length) return '-'
  return model.videoPrices
    .map((p) => {
      const unitLabel = p.unit === 'second' ? '积分/秒' : '积分/条'
      const prefix = p.ruleKey && p.ruleKey !== 'default' ? `${p.ruleKey}: ` : ''
      return `${prefix}${formatCreditNumber(p.creditPrice)} ${unitLabel}`
    })
    .join(' / ')
}

export function buildPythonOverviewExample(baseUrl: string): string {
  return `import requests

BASE_URL = "${baseUrl}"
API_KEY = "sk-fd-你的密钥"
HEADERS = {"Authorization": f"Bearer {API_KEY}"}

# 1. 查询当前可用图片 / 视频模型列表与单价
models = requests.get(f"{BASE_URL}/models", headers=HEADERS, timeout=30).json()
print("可用模型数:", len(models["data"]))

# 2. 查询账户积分余额
balance = requests.get(f"{BASE_URL}/credits/balance", headers=HEADERS, timeout=30).json()
print("可用积分:", balance["balance"], "冻结积分:", balance["frozen"])`
}

export function buildPythonImageExample(baseUrl: string, modelId: string): string {
  return `import time
import uuid
import requests

BASE_URL = "${baseUrl}"
API_KEY = "sk-fd-你的密钥"
HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
    "Idempotency-Key": str(uuid.uuid4()),  # 可选：重试防重复扣费
}

# 1. 提交异步生图任务（生图调用 /images/generations；图片编辑调用 /images/edits 并在 images 中传入参考图 URL）
payload = {
    "model": "${modelId}",
    "prompt": "电影感古风竹林女侠，晨雾逆光，写实光影",
    "size": "16:9",       # 支持比例（如 16:9 / 9:16 / 1:1）或常见像素（如 1024x1024）
    "tier": "1k",         # 可选：web / 1k / 2k / 4k（默认 1k）
    "images": [
        # "https://your-cdn.example.com/ref-character.jpg",
    ],
}
submit_resp = requests.post(
    f"{BASE_URL}/images/generations",
    headers=HEADERS,
    json=payload,
    timeout=30,
)
submit_resp.raise_for_status()
task = submit_resp.json()
task_id = task["id"]
print("已提交生图任务:", task_id)

# 2. 间隔 5 秒轮询结果（产物保存在 OSS，24 小时后自动清理，请及时下载转存）
while True:
    time.sleep(5)
    poll_resp = requests.get(
        f"{BASE_URL}/images/generations/{task_id}",
        headers={"Authorization": f"Bearer {API_KEY}"},
        timeout=30,
    )
    poll_resp.raise_for_status()
    result = poll_resp.json()
    status = result["status"]
    if status == "completed":
        print("生成成功:", result["data"][0]["url"])
        print("过期时间:", result.get("expires_at"))
        break
    if status == "failed":
        raise RuntimeError(f"生成失败: {result.get('error')}")`
}

export function buildPythonVideoExample(baseUrl: string, modelId: string): string {
  return `import time
import uuid
import requests

BASE_URL = "${baseUrl}"
API_KEY = "sk-fd-你的密钥"
HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
    "Idempotency-Key": str(uuid.uuid4()),  # 可选：重试防重复扣费
}

# 1. 提交异步生视频任务
# 参考图 / 参考视频 / 参考音频均接收公网 http/https URL，提示词中可按顺序用 @[图片1]、@[视频1]、@[音频1] 引用
payload = {
    "model": "${modelId}",
    "prompt": "镜头缓缓推进，@[图片1] 中的红衣女侠转身拔剑，衣袂随风飘动",
    "ratio": "16:9",
    "resolution": "720p",
    "duration": 5,
    "reference_images": [
        # "https://your-cdn.example.com/character.png",
    ],
    "reference_videos": [],
    "reference_audios": [],
}
submit_resp = requests.post(
    f"{BASE_URL}/videos",
    headers=HEADERS,
    json=payload,
    timeout=30,
)
submit_resp.raise_for_status()
task = submit_resp.json()
task_id = task["id"]
print("已提交视频任务:", task_id)

# 2. 间隔 20 秒轮询结果（视频仅保留 24 小时，请下载转存到自有存储）
while True:
    time.sleep(20)
    poll_resp = requests.get(
        f"{BASE_URL}/videos/{task_id}",
        headers={"Authorization": f"Bearer {API_KEY}"},
        timeout=30,
    )
    poll_resp.raise_for_status()
    result = poll_resp.json()
    status = result["status"]
    print(f"状态: {status}, 进度: {result.get('progress', 0)}%")
    if status == "completed":
        print("生成成功:", result["video_url"])
        print("过期时间:", result.get("expires_at"))
        break
    if status == "failed":
        raise RuntimeError(f"生成失败: {result.get('error')}")`
}

function escapeMdCell(text: string): string {
  return text.replace(/\|/g, '\\|').replace(/\r?\n/g, ' ')
}

export function buildApiDocsMarkdown(
  baseUrl: string,
  catalog: PublicApiCatalogOut | null,
): string {
  const cleanBase = baseUrl.replace(/\/+$/u, '')
  const limits = catalog?.limits ?? DEFAULT_PUBLIC_API_LIMITS
  const imageModels = catalog?.image ?? []
  const videoModels = catalog?.video ?? []
  const defaultImageModel = imageModels.find((m) => m.isDefault)?.id ?? imageModels[0]?.id ?? 'gpt-image-2'
  const defaultVideoModel = videoModels.find((m) => m.isDefault)?.id ?? videoModels[0]?.id ?? 'cc-sd2-fast-720'

  const lines: string[] = [
    '# FrameDrama 开放 API 对接文档',
    '',
    '本文档覆盖 FrameDrama 图片模型与视频模型的对外异步 API（OpenAI 兼容协议）。',
    '',
    '## 1. 基础信息与约束',
    '',
    `- **Base URL**：\`${cleanBase}\``,
    '- **鉴权请求头**：`Authorization: Bearer <YOUR_API_KEY>`（密钥在工作台「密钥」页面创建，格式为 `sk-fd-...`）',
    '- **请求格式**：`Content-Type: application/json`；参考图、参考视频与参考音频统一通过公网 `http://` / `https://` URL 直接传入（可直接复用自有对象存储或 CDN 链接，无需中转上传；不支持内网或本地地址）',
    `- **轮询间隔**：图片任务建议间隔 **${limits.imagePollIntervalSeconds} 秒** 查询；视频任务建议间隔 **${limits.videoPollIntervalSeconds} 秒** 查询`,
    `- **结果留存**：生成的图片与视频暂存于 OSS，**仅保留 ${limits.mediaRetentionHours} 小时**，到期后自动清理，请及时下载转存至自有存储`,
    `- **并发与限频**：单用户同时进行中任务上限为图片 ${limits.maxInflightImages} 个、视频 ${limits.maxInflightVideos} 个；单密钥提交上限 ${limits.submitRpmLimit} 次/分钟、轮询上限 ${limits.pollRpmLimit} 次/分钟`,
    '- **幂等防重**：图片/视频提交接口支持可选请求头 `Idempotency-Key`（≤ 128 字符），重试时返回原任务不重复扣费',
    '- **计费说明**：与账号共享积分余额，按账号倍率（`usage_multiplier`）结算；提交时预冻结积分，成功结算，明确失败自动退还',
    '',
    '## 2. 接口清单',
    '',
    '| 方法 | 路径 | 说明 |',
    '|---|---|---|',
    '| `GET` | `/models` | 查询当前可用图片/视频模型清单与按账号倍率折算后的积分单价 |',
    '| `GET` | `/credits/balance` | 查询当前账户可用积分、冻结积分与计费倍率 |',
    '| `POST` | `/images/generations` | 提交异步生图任务（文生图，也支持传入可选参考图 URL） |',
    '| `GET` | `/images/generations/{task_id}` | 间隔 5 秒轮询生图结果 |',
    '| `POST` | `/images/edits` | 提交异步图片编辑任务（基于参考图 URL 按提示词编辑或重绘，`images` 必填） |',
    '| `GET` | `/images/edits/{task_id}` | 间隔 5 秒轮询图片编辑结果 |',
    '| `POST` | `/videos` | 提交异步生视频任务（支持参考图/参考视频/参考音频 URL） |',
    '| `GET` | `/videos/{task_id}` | 轮询视频任务状态与结果 |',
    '',
    '## 3. 请求参数与响应结构',
    '',
    '### 3.1 图片生成与图片编辑：`POST /images/generations` / `POST /images/edits`',
    '',
    '- `POST /images/generations`：生图接口（文生图，`images` 可选）',
    '- `POST /images/edits`：图片编辑接口（基于参考图编辑/重绘，`images` / `image` 必填）',
    '- `model`（string，可选）：模型 ID，不传使用默认图片模型',
    '- `prompt`（string，必填）：生图或图片编辑提示词',
    '- `size` / `ratio`（string，可选，默认 `"16:9"`）：支持比例（如 `"16:9"`, `"9:16"`, `"1:1"`, `"4:3"`, `"3:4"`, `"3:2"`, `"2:3"`, `"21:9"`, `"auto"`）及常见像素映射（如 `"1024x1024"`→`"1:1"`、`"1792x1024"`→`"16:9"`、`"1024x1792"`→`"9:16"`）',
    '- `tier`（string，可选，默认 `"1k"`）：分辨率档位 `"web" | "1k" | "2k" | "4k"`（兼容 `quality`: `"low"->"1k"`, `"medium"->"2k"`, `"high"->"4k"`）',
    '- `images` / `image` / `reference_images`（string[]）：参考图公网 HTTP(S) URL 数组；`/images/edits` 必填，`/images/generations` 可选，数量不超过模型上限',
    '- `n`（int，固定 `1`）、`response_format`（string，固定 `"url"`）',
    '',
    '提交返回示例：',
    '```json',
    '{',
    '  "id": "img_550e8400-e29b-41d4-a716-446655440000",',
    '  "object": "image.task",',
    `  "model": "${defaultImageModel}",`,
    '  "status": "queued",',
    '  "progress": 0,',
    '  "created": 1764658000,',
    `  "poll_interval": ${limits.imagePollIntervalSeconds}`,
    '}',
    '```',
    '',
    '轮询完成返回示例（`GET /images/generations/{task_id}`）：',
    '```json',
    '{',
    '  "id": "img_550e8400-e29b-41d4-a716-446655440000",',
    '  "object": "image.task",',
    `  "model": "${defaultImageModel}",`,
    '  "status": "completed",',
    '  "progress": 100,',
    '  "created": 1764658000,',
    '  "completed_at": 1764658025,',
    '  "expires_at": "2026-12-03T07:00:25+00:00",',
    '  "expired": false,',
    '  "data": [{ "url": "https://oss.example.com/.../api-temp/.../image.png" }],',
    '  "usage": { "credits": "2.0000" }',
    '}',
    '```',
    '',
    '### 3.2 视频生成：`POST /videos`',
    '',
    '- `model`（string，可选）：视频模型 ID，不传使用默认视频模型',
    '- `prompt`（string，必填）：视频提示词；多模态参考素材可在提示词中按数组顺序用 `@[图片1]`、`@[视频1]`、`@[音频1]` 引用',
    '- `ratio`（string，可选）：画面比例，如 `"16:9"`, `"9:16"`, `"1:1"`（兼容 `size` 如 `"1280x720"`）',
    '- `resolution`（string，可选）：分辨率，如 `"480p"`, `"720p"`, `"1080p"`, `"4k"`（须符合所选模型支持列表）',
    '- `duration` / `seconds`（int，可选）：时长秒数，须在模型 `minDuration` ~ `maxDuration` 范围内',
    '- `reference_images` / `reference_videos` / `reference_audios`（string[]，可选）：参考图、参考视频、参考音频的公网 HTTP(S) URL 数组（也兼容 `media: [{"type": "reference_image"|"reference_video"|"reference_audio", "url": "..."}]`）',
    '',
    '提交返回示例：',
    '```json',
    '{',
    '  "id": "vid_550e8400-e29b-41d4-a716-446655440000",',
    '  "object": "video",',
    `  "model": "${defaultVideoModel}",`,
    '  "status": "queued",',
    '  "progress": 0,',
    '  "created_at": 1764658000,',
    '  "seconds": 5,',
    '  "resolution": "720p",',
    '  "ratio": "16:9",',
    `  "poll_interval": ${limits.videoPollIntervalSeconds}`,
    '}',
    '```',
    '',
    '轮询完成返回示例（`GET /videos/{task_id}`）：',
    '```json',
    '{',
    '  "id": "vid_550e8400-e29b-41d4-a716-446655440000",',
    '  "object": "video",',
    `  "model": "${defaultVideoModel}",`,
    '  "status": "completed",',
    '  "progress": 100,',
    '  "created_at": 1764658000,',
    '  "completed_at": 1764658120,',
    '  "expires_at": "2026-12-03T07:02:00+00:00",',
    '  "expired": false,',
    '  "seconds": 5,',
    '  "duration": 5.04,',
    '  "resolution": "720p",',
    '  "ratio": "16:9",',
    '  "video_url": "https://oss.example.com/.../api-temp/.../video.mp4",',
    '  "usage": { "credits": "8.0000" }',
    '}',
    '```',
    '',
    '### 3.3 状态与错误体说明',
    '',
    '- 任务状态 `status`：`queued`（排队中）→ `in_progress`（生成中）→ `completed`（完成）或 `failed`（失败）',
    '- 超过 24 小时再查询已完成任务时，`expired` 为 `true`，媒体 URL 返回空值',
    '- 异常状态码与 OpenAI 风格错误体一致：`{"error": {"message": "...", "type": "...", "param": null, "code": "..."}}`（`400` 参数错误、`401` 密钥无效、`402` 积分不足、`404` 任务不存在、`429` 并发或限频、`503` 服务暂不可用）',
    '- 若任务因上游超时进入平台核对，`status` 返回 `failed` 且 `error.code` 为 `pending_manual_review`，平台核实未出图/出片后自动退还冻结积分',
    '',
    '## 4. Python 接入示例',
    '',
    '### 4.1 查询模型列表与积分余额',
    '',
    '```python',
    buildPythonOverviewExample(cleanBase),
    '```',
    '',
    '### 4.2 图片异步生成（5 秒轮询）',
    '',
    '```python',
    buildPythonImageExample(cleanBase, defaultImageModel),
    '```',
    '',
    '### 4.3 视频异步生成（20 秒轮询，支持参考图/视频/音频 URL）',
    '',
    '```python',
    buildPythonVideoExample(cleanBase, defaultVideoModel),
    '```',
    '',
    '## 5. 当前实时可用模型与标准积分单价（1.0x）',
    '',
    '> 实际扣费 = 标准单价 × 账号计费倍率（`usage_multiplier`）。以 `GET /models` 返回为准。',
    '',
    '### 5.1 图片模型',
    '',
  ]

  if (imageModels.length > 0) {
    lines.push('| 模型 ID | 名称 | 支持档位 | 支持比例 | 参考图上限 | 标准积分单价 |')
    lines.push('|---|---|---|---|---|---|')
    for (const model of imageModels) {
      const tiers = readStringArray(model.capabilities, 'tiers').map((t) => t.toUpperCase()).join(', ') || '1K'
      const ratios = readStringArray(model.capabilities, 'ratios').join(', ') || '16:9'
      const maxRefs = readNumberCap(model.capabilities, 'maxReferenceImages', 9)
      const priceText = formatImagePriceSummary(model)
      lines.push(
        `| \`${escapeMdCell(model.id)}\` | ${escapeMdCell(model.displayName)} | ${escapeMdCell(tiers)} | ${escapeMdCell(ratios)} | ${maxRefs} 张 | ${escapeMdCell(priceText)} |`,
      )
    }
  } else {
    lines.push('暂无启用中的图片模型。')
  }

  lines.push('', '### 5.2 视频模型', '')

  if (videoModels.length > 0) {
    lines.push('| 模型 ID | 名称 | 分辨率 | 时长范围 | 支持比例 | 参考上限（图/视频/音频） | 标准积分单价 |')
    lines.push('|---|---|---|---|---|---|---|')
    for (const model of videoModels) {
      const resolutions = readStringArray(model.capabilities, 'resolutions').join(', ') || '720p'
      const minDur = readNumberCap(model.capabilities, 'minDuration', 4)
      const maxDur = readNumberCap(model.capabilities, 'maxDuration', 15)
      const ratios = readStringArray(model.capabilities, 'ratios').join(', ') || '16:9'
      const maxImg = readNumberCap(model.capabilities, 'maxReferenceImages', 0)
      const maxVid = readNumberCap(model.capabilities, 'maxReferenceVideos', 0)
      const maxAud = readNumberCap(model.capabilities, 'maxReferenceAudios', 0)
      const priceText = formatVideoPriceSummary(model)
      lines.push(
        `| \`${escapeMdCell(model.id)}\` | ${escapeMdCell(model.displayName)} | ${escapeMdCell(resolutions)} | ${minDur}–${maxDur}s | ${escapeMdCell(ratios)} | ${maxImg} / ${maxVid} / ${maxAud} | ${escapeMdCell(priceText)} |`,
      )
    }
  } else {
    lines.push('暂无启用中的视频模型。')
  }

  lines.push('')
  return lines.join('\n')
}

# ProjectKino

AI 短剧创作与多模态制作全栈工作台，覆盖「剧本规划 → 资产设定与场景多视角 → 单集分镜 → 图片/视频异步生成 → FFmpeg 成片合成」，并包含自由画布编辑器、积分计费体系、开放 API 与管理后台。

## 技术栈

| 层级 | 技术选型 |
| --- | --- |
| Frontend (`frontend/`) | Vue 3.5 + TypeScript 5.9 + Vite 8 + Tailwind CSS v4 + Pinia + Vue Router + Reka UI + Vue Flow + `oxlint` |
| Backend (`backend/`) | FastAPI + SQLAlchemy 2 (Async) + PostgreSQL 16 + Redis 7 + Taskiq + Alembic + Pydantic AI + `uv` + `ruff` |

## 核心代码地图

| 路径 | 职责 |
| --- | --- |
| `backend/app/api/v1/` | REST API 路由（认证、项目、短剧工坊、画布、资产、计费、管理后台、开放 API） |
| `backend/app/modules/llm_engine/` | LLM 编排与校验（`story_assist.py`、`script_gen.py`、`asset_gen.py`、`storyboard_gen.py`） |
| `backend/skills/` | 各阶段 LLM 提示词规范（`plan-episodes`、`write-episode`、`analyze-assets`、`plan-storyboard` 等） |
| `backend/app/workers/` | Taskiq 异步任务：`ai_tasks.py`、`image_tasks.py`、`video_tasks.py`、`media_tasks.py`、`sweeper.py` |
| `backend/app/modules/media_providers/` | 上游图片与视频供应商适配器（如 `cangyuan_image.py`、`cc_video.py`） |
| `backend/app/modules/storage/` | 阿里云 OSS 存储封装与公共媒体下载/探测（`media.py`） |
| `backend/app/modules/credits/` & `jobs/` | 积分预冻结/结算/退还、任务状态机与错误文案脱敏 |
| `backend/alembic/versions/` | 数据库迁移脚本 |
| `frontend/src/features/studio/` | 短剧创作工坊（剧本、资产/多视角、分镜、成片合成） |
| `frontend/src/features/canvas/` | 基于 Vue Flow 的自由画布编辑器 |
| `frontend/src/features/admin/` | 管理后台（模型、任务/人工补录与退款、用户、系统设置） |
| `frontend/src/components/ui/` | 统一基础 UI 组件原语与设计令牌 |

## 环境准备与本地启动

各子目录均提供 `.env.example`，本地开发复制为 `.env` 并填写 PostgreSQL、Redis、OSS 及模型供应商凭证（**切勿提交 `.env` 或密钥**）。

### 1. 后端（`backend/`）

```powershell
uv sync --locked
uv run --locked alembic upgrade head

# API 服务（127.0.0.1:8000）
uv run --locked uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000

# AI 异步 Worker（剧本 / 资产 / 分镜 / 生图 / 生视频 / 任务巡检）
uv run --locked taskiq worker app.workers.broker:ai_broker app.workers.ai_tasks --workers 1 --max-async-tasks 20 --reload --reload-dir app

# 媒体合成 Worker（FFmpeg 单集视频合成，按需启动）
uv run --locked taskiq worker app.workers.broker:media_broker app.workers.media_tasks --workers 1 --max-async-tasks 2 --reload --reload-dir app
```

### 2. 前端（`frontend/`）

```powershell
npm install
npm run dev
```

## 质量校验

```powershell
# 后端（backend/）
uv run --locked ruff check app alembic tests
uv run --locked pytest -q

# 前端（frontend/）
npm run lint
npm test
npm run build
```

## 相关文档

- Agent 开发规范与避坑约束：[AGENTS.md](./AGENTS.md)
- 前端详细目录与开发地址：[frontend/README.md](./frontend/README.md)
- 后端 Docker 基础设施与探针地址：[backend/README.md](./backend/README.md)

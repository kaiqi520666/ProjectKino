# ProjectKino Agent Guidelines

## 验证命令（修改后必跑）

- **前端**（在 `frontend/` 执行）：
  - 全量校验与构建：`npm run lint` → `npm test` → `npm run build`
  - 单文件快测：`node --experimental-strip-types --test tests/<file>.test.ts`
- **后端**（在 `backend/` 执行，所有命令经 `uv run --locked`）：
  - 全量校验与测试：`uv run --locked ruff check app alembic tests` → `uv run --locked pytest -q`
  - 单文件快测：`uv run --locked pytest -q tests/<file>.py`
  - 数据库迁移：`uv run --locked alembic upgrade head`

## 代码检索（CodeGraph 优先）

- 工作区存在 `.codegraph/` 且已接入 `codegraph` MCP 时，查代码、调用链、影响面或改代码前**必须优先调用 `codegraph_explore`**，不要先用 `grep` / `Select-String` + 批量 `read_file` 扫描。
- 若 MCP 服务端未绑定默认项目（如全局拉起的 IDE 会话），调用 `codegraph_explore` 时**直接显式传入当前工作区绝对路径作为 `projectPath`**。
- `codegraph_explore` 返回的带行号源码视为已读，勿重复 `read_file`；仅对未索引的非代码文件（配置、文档、Alembic 迁移、`SKILL.md` 等）或刚修改待同步文件直接读取。

## 硬约束与避坑点

- **对外命名**：仓库文档与对外文案统一使用 `ProjectKino`，不要替换为其他产品名或域名。
- **前端 TypeScript 与 UI**：严格模式（禁止 `any` 和 `@ts-ignore`）；严格复用 `frontend/src/components/ui/` 已统一原语（`UiButton`、`UiInput`、`UiSelect`、`UiDateRangePicker`、`UiBadge`、`UiSegmented`、`UiTabs`、`UiPagination`、`UiDataTable`、`UiDialog`、`UiSwitch` 等），禁止手写杂散尺寸与重复样式；确需新增基础组件必须先征得用户同意。
- **前端文案密度**：不写解释常识的副标题、状态废话和与 `label`/`placeholder` 重复的提示，只保留真实风险、不可逆操作、计费规则或校验错误提示。
- **后端 LLM 技能同步**：剧本、资产、分镜等核心提示词规则位于 `backend/skills/*/SKILL.md` 而非纯 Python；修改 `backend/app/modules/llm_engine/` 行为时，务必核对并同步对应 `SKILL.md`。
- **数据库与异步任务**：表结构变更必须配 Alembic 迁移（`backend/alembic/versions/`）；AI 生文/生图/生视频由 `ai_worker` 消费，FFmpeg 合成由 `media_worker` 消费。
- **安全与生产边界**：禁止在日志、终端输出或提交内容中暴露 `.env`、API Key 或 OSS 凭证；线上检查或发布仅通过工作区部署 skill 执行，严禁修改同服务器上的其他项目。

## 按需查阅

- 架构地图、模块路径与本地启动命令：见 [README.md](./README.md)
- 前端模块与开发地址：见 [frontend/README.md](./frontend/README.md)
- 后端进程与 Docker 依赖启动：见 [backend/README.md](./backend/README.md)

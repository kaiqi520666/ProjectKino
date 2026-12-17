# ProjectKino 并发瓶颈与扩容待办清单

本文记录 ProjectKino 当前后端与部署配置在高并发场景下已知的瓶颈与约束（排除上游模型商限流，聚焦自身系统侧），便于后续按优先级一并排查与整改。

---

## 一、现状基线速览

| 组件 / 配置 | 当前默认值 | 代码位置 |
| --- | --- | --- |
| API 进程 | 单进程 `uvicorn` | `backend/Dockerfile` |
| Worker 启动方式 | `ai-worker` / `media-worker` 未显式指定 `--workers` 与 `--max-async-tasks` | `deploy/docker-compose.yml` |
| PostgreSQL 连接池 | 每进程 `db_pool_size=10`, `db_max_overflow=20`（上限 30）；PG 默认 `max_connections=100` | `backend/app/core/config.py`, `backend/app/db/session.py` |
| 进程级 HTTP 连接池 | `max_connections=100`, `max_keepalive_connections=20` | `backend/app/core/http.py` |
| 生图并发槽位 | 站内 `image_concurrency=4` (`le=20`)；开放 API `api_image_concurrency=4` (`le=20`) | `backend/app/core/config.py`, `backend/app/workers/task_utils.py` |
| 生视频并发槽位 | 站内 `video_concurrency=3` (`le=20`)；开放 API `api_video_concurrency=3` (`le=20`) | `backend/app/core/config.py`, `backend/app/workers/video_tasks.py` |
| 视频下载转存槽位 | 站内 `video_download_concurrency=1` (`le=10`)；开放 API `api_video_download_concurrency=1` (`le=10`) | `backend/app/core/config.py`, `backend/app/workers/video_tasks.py` |
| LLM 并发槽位 | `llm_max_concurrency=20` (`le=500`) | `backend/app/core/config.py` |

---

## 二、待整改瓶颈清单（按触发优先级排序）

### [P0-1] 并发硬上限过低，且生产 Compose 未显式约束 Worker 进程/协程数

- **现状**：
  - `backend/app/core/config.py` 中 `image_concurrency`、`video_concurrency`、`api_image_concurrency`、`api_video_concurrency` 的校验上限写死为 `le=20`，`video_download_concurrency` / `api_video_download_concurrency` 写死为 `le=10`。
  - `deploy/docker-compose.yml` 中 `ai-worker`、`media-worker` 未显式传入 `--workers` 与 `--max-async-tasks`；Taskiq 默认按 CPU 核数启动多进程，而 `ai-worker` 属于高 IO 等待型任务，多进程反而放大数据库连接与内存占用；若 `--max-async-tasks` 偏小则会提前阻塞队列消费。
- **影响**：上游放开配额后，无法仅通过环境变量将单机在途并发调高至 50–200；高核数机器启动多 Worker 进程会无谓消耗 PG 连接数。
- **整改方案**：
  1. 放宽 `Settings` 中图片/视频/下载并发上限（例如媒体并发 `le=200`，下载并发 `le=50`），保持安全默认值不变。
  2. 在 `deploy/docker-compose.yml` 中为 `backend`、`ai-worker`、`media-worker` 显式配置可由环境变量覆盖的 `--workers` 与 `--max-async-tasks`（例如 `ai-worker` 默认 `--workers 1 --max-async-tasks 64`，`media-worker` 默认 `--workers 1 --max-async-tasks 2`）。
- **验收标准**：高核数宿主上启动栈后，进程数与协程上限可精确受控，且调高环境变量并发配额后可正常生效。

---

### [P0-2] 多进程/多副本扩容时 PostgreSQL 连接数耗尽风险

- **现状**：
  - 每个 Python 进程默认连接池上限为 `10 + 20 = 30`，而 `deploy/docker-compose.yml` 中的 `postgres:16-alpine` 未调大 `max_connections`（默认 `100`）。
  - 在途任务每 20–30 秒需写入心跳续约（`heartbeat_job_lease`）与进度更新（`set_progress`）。
- **影响**：当 `backend` 开多 Worker 或横向扩 `ai-worker` / `media-worker` 副本，总进程数超过 3–4 个时，峰值并发下会触发 PostgreSQL `too many clients already`。
- **整改方案**：
  1. 在 `deploy/docker-compose.yml` 中为 `db` 显式配置合理 `max_connections`（如 `300`），并按进程角色区分连接池大小（Worker 进程可配较小的 `FRAMEDRAMA_DB_POOL_SIZE` / `FRAMEDRAMA_DB_MAX_OVERFLOW`）。
  2. 多机规模化部署时引入 PgBouncer 做事务级连接池复用。
- **验收标准**：按「总进程数 × `(pool_size + max_overflow)` < `max_connections * 0.8`」建立明确配比并在启动文档中固化。

---

### [P1-1] 媒体转存受服务器公网带宽与同步 `oss2` 线程池双重限制

- **现状**：
  - `backend/app/workers/video_tasks.py`（及 `image_tasks.py`）在生成完成后需将上游文件下载到 Worker 本地临时目录，经 `ffprobe` 校验后再通过 `await asyncio.to_thread(storage.put_file, ...)` 上传至阿里云 OSS。
  - `oss2` 为同步 SDK，依赖 Python 默认 `ThreadPoolExecutor`（线程数上限 `min(32, cpu_count + 4)`，4 核机器仅 8 个线程）。
- **影响**：
  - 服务器与 OSS 若未走同地域内网，视频转存会同时消耗公网入站与出站带宽，高并发下极易因下载/上传超时触发任务转 `review`；
  - 超过 8 个大文件同时上传 OSS 时会在默认线程池排队，拖长任务槽位占用时间。
- **整改方案**：
  1. 生产环境支持分离「OSS 上传内网 Endpoint」与「对外公网访问域名」（同地域服务器走阿里云内网直传 OSS，免上传公网带宽且吞吐达千兆级）。
  2. 为 `storage.put_file` 配置独立可控大小的上传线程池（或改用异步流式上传），并配合环境变量放宽 `video_download_concurrency`。
- **验收标准**：并发转存 10+ 条 20 MB 视频时，无线程池排队超时且不占用应用服务器公网出站带宽。

---

### [P1-2] `httpx.AsyncClient` 连接池硬编码上限（100）

- **现状**：
  - `backend/app/core/http.py` 中 `create_http_client()` 默认写死 `max_connections=100`、`max_keepalive_connections=20`。
- **影响**：当单 `ai-worker` 进程同时承载 100+ 并发 LLM 请求、媒体状态轮询及上游下载时，会触发 `httpx.PoolTimeout`（`pool=15s`）。
- **整改方案**：
  - 将 `http_max_connections` 与 `http_max_keepalive_connections` 接入 `Settings`（环境变量可配，默认可适当提高如 `200 / 50`），在 `broker.py` 和 `main.py` 创建客户端时显式透传。
- **验收标准**：单 Worker 并发执行 100+ 模拟异步上游请求压测时无 `PoolTimeout`。

---

### [P2-1] 单一大客户高频并发时的同用户积分行锁竞争

- **现状**：
  - 预冻结与结算积分需对 `users` 表对应用户行加行锁（保证账本强一致，防止并发超扣）。
- **影响**：多用户分散并发无瓶颈；但若单个开放 API 大客户在 1 秒内突发数十上百个并发提交，同一用户行锁会串行化，可能增加提交接口尾延迟。
- **整改方案**：
  - 短期保持行锁强一致，确保锁内只做最小 SQL（绝不在持有行锁期间做网络 IO）；
  - 长期如出现超高频单租户 API 客户，可评估批量预扣/子账户配额或队列削峰方案。

---

### [P2-2] 千级并发在途视频任务下的「占槽长协程轮询」天花板

- **现状**：
  - `video_tasks.py` / `image_tasks.py` 目前为单任务占槽长协程模式：提交上游后在协程内每 20 秒 `sleep` 轮询直至终态再转存。
  - 在 200–300 以内并发非常简洁稳定，但在 1,000+ 同时在途生视频场景下，长协程与心跳写入会持续占用 Worker 容量和数据库连接。
- **整改方案（大流量阶段演进）**：
  - 拆分为三段无状态流水线：**提交任务即释放协程** → **上游 Webhook 回调（辅以集中批量轮询器兜底）** → **终态后投递独立下载转存队列**。
- **验收标准**：支持千级在途任务挂起时不占用 Worker 执行槽位，Worker 重启不影响在途任务状态回收。

---

## 三、不同规模部署调优参考

| 目标规模 | 建议配置方向 |
| --- | --- |
| **当前小规模（2核4G ~ 4核8G）** | 保持现有默认保守配额，优先确保 OSS 同地域内网上传 + 固定 `ai-worker --workers 1` |
| **中规模放量（4核8G ~ 8核16G，百级 AI 并发）** | 完成 **P0-1、P0-2、P1-1、P1-2**；PG `max_connections=300`；`backend` 2–4 进程；`ai-worker` 1–2 副本高协程 |
| **大规模商业化（多机 / 千级在途任务）** | 引入 PgBouncer + 多副本横向扩缩容 + 演进 **P2-2** 回调唤醒架构 |

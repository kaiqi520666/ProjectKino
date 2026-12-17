import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from pydantic_ai import RunUsage
from pydantic_ai.models import Model
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from taskiq import Context, TaskiqDepends

from app.core.errors import AppError
from app.modules.canvas.generation import generate_canvas_text
from app.modules.canvas.service import (
    patch_canvas_node_error,
    patch_canvas_node_text,
)
from app.modules.credits.service import (
    charge_llm_usage,
)
from app.modules.jobs.models import Job
from app.modules.jobs.service import (
    claim_job_lease,
    heartbeat_job_lease,
    publish_job_event,
    update_job_progress,
)
from app.modules.llm_engine.asset_gen import analyze_assets
from app.modules.llm_engine.provider import DEFAULT_TEXT_MODEL_ID, resolve_text_model
from app.modules.llm_engine.schema import AssetResult, ProjectSettings
from app.modules.llm_engine.script_gen import (
    Source,
    append_episode,
    plan_script_outline,
    regenerate_episode,
    write_single_script_episode,
)
from app.modules.llm_engine.storyboard_gen import (
    DESIGN_BATCH_SEGMENTS,
    extract_clip_scene_codes,
    extract_prompt_boundary_cuts,
    generate_new_clip_storyboard,
    regenerate_clip_storyboard,
    split_episode,
    storyboard,
    storyboard_episode,
)
from app.modules.studio.models import Episode, Project, StoryboardClip
from app.modules.studio.service import (
    apply_regenerated_clip,
    build_asset_result_from_db,
    build_script_result_from_db,
    persist_appended_episode,
    persist_extracted_assets,
    persist_generated_new_clip,
    persist_project_outline,
    persist_rewritten_episode,
    persist_single_episode,
    persist_storyboard_batch,
    persist_storyboard_result,
)
from app.workers.broker import WorkerRuntime, ai_broker
from app.workers.image_tasks import run_asset_image_job_core
from app.workers.llm_limiter import (
    acquire_llm_slot,
    is_retryable_llm_error,
    retry_backoff_seconds,
)
from app.workers.task_utils import (
    _format_error,
    _format_llm_charge_reason,
    _get_api_image_semaphore,
    _get_api_video_download_semaphore,
    _get_api_video_semaphore,
    _merge_usage_summary,
)
from app.workers.video_tasks import run_clip_video_job_core

logger = structlog.get_logger(__name__)


async def _default_enqueue_llm_job(job_id: str) -> None:
    await execute_llm_job.kiq(job_id)

async def _run_script_step_job(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    job: Job,
    model_override: tuple[Model, str] | None = None,
    enqueue_next: Callable[[str], Awaitable[None]] | None = None,
) -> None:
    """
    剧本按集短任务链核心执行器（零持 DB 连接 + 按步落库接力 + 指数退避重试 + 全局并发闸门）：
    - 每次 Worker 抢占只执行 1 个原子步骤（规划大纲 OR 撰写 1 集，约 30-90s）；
    - LLM 调用期间不持有 PostgreSQL 连接，仅在读/写瞬间打开短事务；
    - 每步落库后若仍有未写集数，释放租约并重新入队下一步，实现多用户公平轮转与发版零中断；
    - 遇到上游 429/5xx/网络超时自动指数退避（5s -> 15s -> 30s），用户全程无感；
    - finally 按步骤幂等扣费并累加汇总到 job.usage_summary。
    """
    job_id = job.id
    dispatch_next = enqueue_next or _default_enqueue_llm_job
    payload = dict(job.input_payload or {})
    feedback = str(payload.get("feedback", ""))
    attempt_no = int(payload.get("stepAttempts") or 0) + 1
    crash_no = int(payload.get("crashRecoveries") or 0)
    run_usage = RunUsage()
    model_id = DEFAULT_TEXT_MODEL_ID
    step_key = "init"
    target_episode_number: int | None = None

    async def on_progress(step_index: int, step_total: int, label: str, progress: int) -> None:
        await update_job_progress(
            sessions,
            redis,
            settings,
            job_id=job_id,
            step_index=step_index,
            step_total=step_total,
            step_label=label,
            progress=progress,
        )

    try:
        # Phase A: 短 DB 会话只负责读取状态与规划本步要做什么，读完立刻关闭连接。
        async with sessions() as read_db:
            requested_model_id = (
                str(payload.get("modelId")).strip() if payload.get("modelId") else None
            )
            if model_override is not None:
                model, model_id = model_override
            else:
                model, model_id = await resolve_text_model(read_db, model_id=requested_model_id)

            project = (
                await read_db.scalar(select(Project).where(Project.id == job.project_id))
                if job.project_id
                else None
            )
            if project is None:
                raise AppError(404, "project_not_found", "关联项目不存在")

            project_uuid = project.id
            proj_settings = ProjectSettings.model_validate(project.settings)
            source = Source.from_text(project.mode, project.source_text)  # type: ignore[arg-type]

            outline_ready = bool(payload.get("outlineReady"))
            is_resume = bool(payload.get("resume")) and job.job_type == "script_generate"
            existing_outline = None
            existing_episodes: list[Any] = []
            if outline_ready or is_resume:
                existing_script = await build_script_result_from_db(read_db, project)
                existing_outline = existing_script.outline
                existing_episodes = list(existing_script.episodes)

        # 判断本步该执行：大纲规划 / 撰写首个未写分集 / 已全部完成收尾。
        next_plan = None
        previous_ep = None
        if existing_outline is None:
            step_key = "outline"
        else:
            done_numbers = {ep.number for ep in existing_episodes}
            for plan in existing_outline.episodes:
                if plan.number not in done_numbers:
                    next_plan = plan
                    break
            if next_plan is None:
                # 兜底：所有集已落库（例如上次写完最后一集后崩溃），直接收尾标记成功。
                now = datetime.now(UTC)
                async with sessions() as write_db:
                    db_job = await write_db.scalar(select(Job).where(Job.id == job_id))
                    if db_job is not None:
                        db_job.status = "succeeded"
                        db_job.progress = 100
                        db_job.step_index = db_job.step_total
                        db_job.step_label = "已完成"
                        db_job.result_payload = {
                            "projectId": str(project_uuid),
                            "episodeCount": len(existing_episodes),
                        }
                        db_job.finished_at = now
                        db_job.lease_token = None
                        db_job.lease_until = None
                    await write_db.commit()
                    if db_job is not None:
                        await write_db.refresh(db_job)
                        await publish_job_event(redis, settings, db_job)
                return

            target_episode_number = next_plan.number
            step_key = f"ep{next_plan.number}"
            previous_ep = next(
                (ep for ep in reversed(existing_episodes) if ep.number < next_plan.number),
                None,
            )

        # Phase B: 零 DB 连接 + 全局 Redis LLM 并发闸门保护下执行单步 LLM 调用。
        planned_outline = None
        written_episode = None
        async with acquire_llm_slot(redis, settings, model_id):
            if step_key == "outline":
                planned_outline = await plan_script_outline(
                    model,
                    proj_settings,
                    source,
                    feedback=feedback,
                    usage=run_usage,
                    on_progress=on_progress,
                )
            else:
                assert existing_outline is not None and next_plan is not None
                written_episode = await write_single_script_episode(
                    model,
                    settings=proj_settings,
                    outline=existing_outline,
                    plan=next_plan,
                    source=source,
                    previous=previous_ep,
                    previous_episodes=[
                        ep for ep in existing_episodes if ep.number < next_plan.number
                    ],
                    feedback=feedback,
                    usage=run_usage,
                    on_progress=on_progress,
                )

        # Phase C: 短 DB 会话提交本步成果并决定接力下一步还是终态完成。
        should_enqueue_next = False
        published_job: Job | None = None
        now = datetime.now(UTC)

        async with sessions() as write_db:
            proj_row = await write_db.scalar(select(Project).where(Project.id == project_uuid))
            if proj_row is None:
                raise AppError(404, "project_not_found", "关联项目不存在")
            db_job = await write_db.scalar(select(Job).where(Job.id == job_id))

            if step_key == "outline":
                assert planned_outline is not None
                await persist_project_outline(
                    write_db,
                    proj_row,
                    proj_settings,
                    planned_outline,
                    reset_downstream=(job.job_type == "script_regenerate"),
                )
                total_eps = max(1, len(planned_outline.episodes))
                if db_job is not None:
                    db_job.input_payload = {
                        **payload,
                        "outlineReady": True,
                        "stepAttempts": 0,
                    }
                    db_job.status = "queued"
                    db_job.lease_token = None
                    db_job.lease_until = None
                    db_job.step_index = 1
                    db_job.step_total = total_eps + 2
                    db_job.step_label = f"全剧 {total_eps} 集大纲已保存，开始逐集撰写正文"
                    db_job.progress = 18
                    db_job.dispatch_after = now
                    db_job.next_attempt_at = now
                should_enqueue_next = True
            else:
                assert existing_outline is not None and written_episode is not None
                await persist_single_episode(write_db, proj_row, written_episode)
                done_numbers = {ep.number for ep in existing_episodes} | {written_episode.number}
                total_eps = max(1, len(existing_outline.episodes))
                remaining = [p for p in existing_outline.episodes if p.number not in done_numbers]

                if remaining:
                    saved_pct = min(96, 20 + int(len(done_numbers) / total_eps * 75))
                    if db_job is not None:
                        db_job.input_payload = {
                            **payload,
                            "outlineReady": True,
                            "stepAttempts": 0,
                        }
                        db_job.status = "queued"
                        db_job.lease_token = None
                        db_job.lease_until = None
                        db_job.step_index = len(done_numbers) + 1
                        db_job.step_total = total_eps + 2
                        db_job.step_label = (
                            f"第 {written_episode.number}/{total_eps} 集《{written_episode.title}》已保存"
                        )
                        db_job.progress = saved_pct
                        db_job.dispatch_after = now
                        db_job.next_attempt_at = now
                    should_enqueue_next = True
                else:
                    if db_job is not None:
                        db_job.input_payload = {
                            **payload,
                            "outlineReady": True,
                            "stepAttempts": 0,
                        }
                        db_job.status = "succeeded"
                        db_job.progress = 100
                        db_job.step_index = total_eps + 2
                        db_job.step_total = total_eps + 2
                        db_job.step_label = "已完成"
                        db_job.result_payload = {
                            "projectId": str(project_uuid),
                            "episodeCount": len(done_numbers),
                        }
                        db_job.finished_at = now
                        db_job.lease_token = None
                        db_job.lease_until = None

            await write_db.commit()
            if db_job is not None:
                await write_db.refresh(db_job)
                published_job = db_job

        if published_job is not None:
            await publish_job_event(redis, settings, published_job)

        if should_enqueue_next:
            try:
                await dispatch_next(str(job_id))
            except Exception as exc:
                # 已持久化 status=queued，Sweeper 将在下一个周期自动补投递。
                logger.warning(
                    "script_step_enqueue_failed_will_sweep",
                    job_id=str(job_id),
                    step_key=step_key,
                    error=str(exc),
                )

    except Exception as exc:
        code, message = _format_error(exc)
        max_retries = max(0, int(getattr(settings, "script_step_max_retries", 3) or 0))
        current_attempts = int(payload.get("stepAttempts") or 0)

        if is_retryable_llm_error(exc) and current_attempts < max_retries:
            next_attempt = current_attempts + 1
            delay = retry_backoff_seconds(next_attempt)
            retry_at = datetime.now(UTC) + timedelta(seconds=delay)
            step_desc = (
                "全剧大纲规划"
                if step_key == "outline"
                else (f"第 {target_episode_number} 集" if target_episode_number else "当前步骤")
            )
            logger.warning(
                "script_step_retrying",
                job_id=str(job_id),
                step_key=step_key,
                attempt=next_attempt,
                max_retries=max_retries,
                delay_seconds=delay,
                error=message,
            )
            async with sessions() as session:
                db_job = await session.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.input_payload = {**payload, "stepAttempts": next_attempt}
                    db_job.status = "queued"
                    db_job.lease_token = None
                    db_job.lease_until = None
                    db_job.dispatch_after = retry_at
                    db_job.next_attempt_at = retry_at
                    db_job.step_label = (
                        f"{step_desc}服务响应较慢，{delay} 秒后自动重试（第 {next_attempt}/{max_retries} 次）"
                    )
                await session.commit()
                if db_job is not None:
                    await session.refresh(db_job)
                    await publish_job_event(redis, settings, db_job)
        else:
            logger.warning(
                "llm_job_failed",
                job_id=str(job_id),
                step_key=step_key,
                code=code,
                error=message,
            )
            async with sessions() as session:
                db_job = await session.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.status = "failed"
                    db_job.error_code = code
                    db_job.error_message = message
                    db_job.finished_at = datetime.now(UTC)
                    db_job.lease_token = None
                    db_job.lease_until = None
                await session.commit()
                if db_job is not None:
                    await session.refresh(db_job)
                    await publish_job_event(redis, settings, db_job)
    finally:
        if run_usage.input_tokens > 0 or run_usage.output_tokens > 0:
            try:
                async with sessions() as session:
                    ledger = await charge_llm_usage(
                        session,
                        user_id=job.user_id,
                        model_id=model_id,
                        job_id=job.id,
                        input_tokens=run_usage.input_tokens,
                        cache_read_tokens=run_usage.cache_read_tokens,
                        output_tokens=run_usage.output_tokens,
                        idempotency_key=f"llm:{job.id}:{step_key}:r{crash_no}:a{attempt_no}",
                        reason=_format_llm_charge_reason(job.job_type, step_key),
                    )
                    db_job = await session.scalar(select(Job).where(Job.id == job_id))
                    if db_job is not None and ledger is not None:
                        db_job.usage_summary = _merge_usage_summary(
                            db_job.usage_summary, ledger.token_usage
                        )
                    await session.commit()
            except Exception:
                logger.exception(
                    "llm_postpaid_charge_failed",
                    job_id=str(job_id),
                    step_key=step_key,
                )

async def _run_assets_extract_job(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    job: Job,
    model_override: tuple[Model, str] | None = None,
) -> None:
    """
    资产识别专用执行器（零持 DB 连接 + 按大类边提边落库 + 指数退避重试 + 全局并发闸门）：
    - 角色/场景/道具三路并发设计，哪一类先完成立刻增量写库并推 SSE；
    - LLM 调用期间不持有 PostgreSQL 连接；
    - 遇到上游 429/5xx/超时自动退避重试（已落库分类在重试时自动复用不重复耗费 token）。
    """
    job_id = job.id
    payload = dict(job.input_payload or {})
    mode = str(payload.get("mode", "incremental"))
    attempt_no = int(payload.get("stepAttempts") or 0) + 1
    crash_no = int(payload.get("crashRecoveries") or 0)
    completed_kinds: list[str] = [
        str(k) for k in (payload.get("completedKinds") or []) if str(k) in ("character", "scene", "prop")
    ]
    kind_labels = {"character": "角色", "scene": "场景", "prop": "道具"}
    run_usage = RunUsage()
    model_id = DEFAULT_TEXT_MODEL_ID

    async def on_progress(step_index: int, step_total: int, label: str, progress: int) -> None:
        await update_job_progress(
            sessions,
            redis,
            settings,
            job_id=job_id,
            step_index=step_index,
            step_total=step_total,
            step_label=label,
            progress=progress,
        )

    try:
        # Phase A: 短 DB 会话读取剧本与需要复用的已有资产，读完立即释放连接。
        async with sessions() as read_db:
            requested_model_id = (
                str(payload.get("modelId")).strip() if payload.get("modelId") else None
            )
            if model_override is not None:
                model, model_id = model_override
            else:
                model, model_id = await resolve_text_model(read_db, model_id=requested_model_id)

            project = (
                await read_db.scalar(select(Project).where(Project.id == job.project_id))
                if job.project_id
                else None
            )
            if project is None:
                raise AppError(404, "project_not_found", "关联项目不存在")

            project_uuid = project.id
            script_result = await build_script_result_from_db(read_db, project)
            all_existing_assets = (
                await build_asset_result_from_db(read_db, project, include_variants=True)
            ).assets
            if mode == "incremental":
                existing_assets = all_existing_assets
            elif completed_kinds:
                # 全量模式重试/崩溃恢复时，自动复用本任务已落库的分类，避免重复消耗 token。
                completed_set = set(completed_kinds)
                existing_assets = [a for a in all_existing_assets if a.kind in completed_set]
            else:
                existing_assets = []

        # Phase B: 零 DB 连接 + 全局 Redis LLM 并发闸门保护下并发设计三大类，完成一类立刻落库。
        async def _on_kind_ready(kind: str, kind_assets: list[Any]) -> None:
            if kind not in completed_kinds:
                completed_kinds.append(kind)
            root_count = sum(1 for a in kind_assets if not a.parentId)
            variant_count = len(kind_assets) - root_count
            count_text = (
                f"{root_count} 项 + {variant_count} 个变体"
                if variant_count > 0
                else f"{root_count} 项"
            )
            done_pct = min(92, 30 + len(completed_kinds) * 20)
            remaining_labels = [
                kind_labels[k] for k in ("character", "scene", "prop") if k not in completed_kinds
            ]
            label = (
                f"{kind_labels[kind]}设定已保存（{count_text}），其余分类（{'/'.join(remaining_labels)}）设计中"
                if remaining_labels
                else f"{kind_labels[kind]}设定已保存（{count_text}），正在最终同步"
            )
            published_job: Job | None = None
            async with sessions() as write_db:
                proj_row = await write_db.scalar(
                    select(Project).where(Project.id == project_uuid)
                )
                if proj_row is not None:
                    await persist_extracted_assets(
                        write_db,
                        proj_row,
                        AssetResult(settings=script_result.settings, assets=kind_assets),
                        preserve_edits=(mode == "incremental"),
                        prune_missing=False,
                    )
                db_job = await write_db.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.input_payload = {
                        **payload,
                        "completedKinds": list(completed_kinds),
                    }
                    db_job.step_index = min(3, 1 + len(completed_kinds))
                    db_job.step_total = 4
                    db_job.step_label = label[:200]
                    db_job.progress = done_pct
                await write_db.commit()
                if db_job is not None:
                    await write_db.refresh(db_job)
                    published_job = db_job
            if published_job is not None:
                await publish_job_event(redis, settings, published_job)

        async with acquire_llm_slot(redis, settings, model_id):
            extracted = await analyze_assets(
                model,
                script_result,
                existing=existing_assets,
                usage=run_usage,
                on_progress=on_progress,
                on_kind_ready=_on_kind_ready,
            )

        # Phase C: 最终同步落库（清理已从剧本删除的旧脚本主资产）并标记成功。
        now = datetime.now(UTC)
        published_done: Job | None = None
        async with sessions() as write_db:
            proj_row = await write_db.scalar(select(Project).where(Project.id == project_uuid))
            if proj_row is None:
                raise AppError(404, "project_not_found", "关联项目不存在")
            saved = await persist_extracted_assets(
                write_db,
                proj_row,
                extracted,
                preserve_edits=(mode == "incremental"),
                prune_missing=True,
            )
            db_job = await write_db.scalar(select(Job).where(Job.id == job_id))
            if db_job is not None:
                db_job.input_payload = {
                    **payload,
                    "completedKinds": ["character", "scene", "prop"],
                    "stepAttempts": 0,
                }
                db_job.status = "succeeded"
                db_job.progress = 100
                db_job.step_index = 4
                db_job.step_total = 4
                db_job.step_label = "已完成"
                db_job.result_payload = {
                    "projectId": str(project_uuid),
                    "assetCount": len(saved),
                }
                db_job.finished_at = now
                db_job.lease_token = None
                db_job.lease_until = None
            await write_db.commit()
            if db_job is not None:
                await write_db.refresh(db_job)
                published_done = db_job

        if published_done is not None:
            await publish_job_event(redis, settings, published_done)

    except Exception as exc:
        code, message = _format_error(exc)
        max_retries = max(0, int(getattr(settings, "script_step_max_retries", 3) or 0))
        current_attempts = int(payload.get("stepAttempts") or 0)

        if is_retryable_llm_error(exc) and current_attempts < max_retries:
            next_attempt = current_attempts + 1
            delay = retry_backoff_seconds(next_attempt)
            retry_at = datetime.now(UTC) + timedelta(seconds=delay)
            logger.warning(
                "assets_extract_retrying",
                job_id=str(job_id),
                attempt=next_attempt,
                max_retries=max_retries,
                delay_seconds=delay,
                error=message,
            )
            async with sessions() as session:
                db_job = await session.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.input_payload = {
                        **payload,
                        "completedKinds": list(completed_kinds),
                        "stepAttempts": next_attempt,
                    }
                    db_job.status = "queued"
                    db_job.lease_token = None
                    db_job.lease_until = None
                    db_job.dispatch_after = retry_at
                    db_job.next_attempt_at = retry_at
                    db_job.step_label = (
                        f"资产识别服务响应较慢，{delay} 秒后自动重试（第 {next_attempt}/{max_retries} 次）"
                    )
                await session.commit()
                if db_job is not None:
                    await session.refresh(db_job)
                    await publish_job_event(redis, settings, db_job)
        else:
            logger.warning("llm_job_failed", job_id=str(job_id), code=code, error=message)
            async with sessions() as session:
                db_job = await session.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.status = "failed"
                    db_job.error_code = code
                    db_job.error_message = message
                    db_job.finished_at = datetime.now(UTC)
                    db_job.lease_token = None
                    db_job.lease_until = None
                await session.commit()
                if db_job is not None:
                    await session.refresh(db_job)
                    await publish_job_event(redis, settings, db_job)
    finally:
        if run_usage.input_tokens > 0 or run_usage.output_tokens > 0:
            try:
                async with sessions() as session:
                    ledger = await charge_llm_usage(
                        session,
                        user_id=job.user_id,
                        model_id=model_id,
                        job_id=job.id,
                        input_tokens=run_usage.input_tokens,
                        cache_read_tokens=run_usage.cache_read_tokens,
                        output_tokens=run_usage.output_tokens,
                        idempotency_key=f"llm:{job.id}:assets:r{crash_no}:a{attempt_no}",
                        reason=_format_llm_charge_reason("assets_extract"),
                    )
                    db_job = await session.scalar(select(Job).where(Job.id == job_id))
                    if db_job is not None and ledger is not None:
                        db_job.usage_summary = _merge_usage_summary(
                            db_job.usage_summary, ledger.token_usage
                        )
                    await session.commit()
            except Exception:
                logger.exception("llm_postpaid_charge_failed", job_id=str(job_id))

def _clip_neighbor_context(row: StoryboardClip | None) -> dict[str, Any] | None:
    if row is None:
        return None
    boundary = extract_prompt_boundary_cuts(row.prompt or "", row.references)
    scene_codes = extract_clip_scene_codes(row.references)
    ctx: dict[str, Any] = {
        "clipIndex": row.clip_index,
        "blocking": row.blocking or "",
        "firstCut": boundary["firstCut"],
        "lastCut": boundary["lastCut"],
    }
    if scene_codes:
        ctx["sceneCodes"] = scene_codes
    return ctx

async def _run_storyboard_job(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    job: Job,
    model_override: tuple[Model, str] | None = None,
) -> None:
    """
    分镜任务专用执行器（零持 DB 连接 + 按批每 4 段增量落库 + 断点自动退避重试 + 全局并发闸门）：
    - action='episode'：每完成 1 批（最多 4 段）立刻落库并记录 completedBatches/lastBlocking，推 SSE；
    - action='clip_regenerate' / 'clip_create' / 'all'：Phase A 短读、无 DB 调 LLM、Phase C 短写；
    - 遇到上游 429/5xx/超时自动指数退避重试（已落库批次自动跳过不重复消耗 token）。
    """
    job_id = job.id
    payload = dict(job.input_payload or {})
    attempt_no = int(payload.get("stepAttempts") or 0) + 1
    crash_no = int(payload.get("crashRecoveries") or 0)
    raw_action = payload.get("action")
    if raw_action in ("clip_regenerate", "clip_create", "episode"):
        action = str(raw_action)
    elif payload.get("episodeNumber") is not None:
        action = "episode"
    else:
        action = "all"

    ep_hint = payload.get("episodeNumber")
    target_desc = (
        "单段分镜重生成"
        if action == "clip_regenerate"
        else (
            "AI 新增片段"
            if action == "clip_create"
            else (f"第 {ep_hint} 集分镜" if ep_hint is not None else "分镜任务")
        )
    )
    run_usage = RunUsage()
    model_id = DEFAULT_TEXT_MODEL_ID

    async def on_progress(step_index: int, step_total: int, label: str, progress: int) -> None:
        await update_job_progress(
            sessions,
            redis,
            settings,
            job_id=job_id,
            step_index=step_index,
            step_total=step_total,
            step_label=label,
            progress=progress,
        )

    try:
        # Phase A: 短 DB 会话加载剧本、资产、片段上下文与断点；读取完成后立刻释放连接。
        project_uuid: UUID
        script_result: Any
        asset_result: Any
        phase_a_publish: Job | None = None

        # action='episode' context
        ep_num = 0
        ep_id: UUID | None = None
        llm_ep: Any = None
        segment_count = 0
        total_batches = 0
        completed_batches = 0
        last_blocking: dict[str, Any] | None = None

        # action='clip_regenerate' context
        clip_uuid: UUID | None = None
        clip_index = 0
        clip_duration = 10
        current_prompt = ""
        current_references: list[dict[str, Any]] = []
        refresh_refs = True
        beat_tuple: tuple[int, int] | None = None
        prev_ctx: dict[str, Any] | None = None
        next_ctx: dict[str, Any] | None = None

        # action='clip_create' context
        duration_sec = 10
        insert_after_id: UUID | None = None

        async with sessions() as read_db:
            requested_model_id = (
                str(payload.get("modelId")).strip() if payload.get("modelId") else None
            )
            if model_override is not None:
                model, model_id = model_override
            else:
                model, model_id = await resolve_text_model(read_db, model_id=requested_model_id)

            project = (
                await read_db.scalar(select(Project).where(Project.id == job.project_id))
                if job.project_id
                else None
            )
            if project is None:
                raise AppError(404, "project_not_found", "关联项目不存在")
            project_uuid = project.id

            script_result = await build_script_result_from_db(read_db, project)
            asset_result = await build_asset_result_from_db(
                read_db, project, include_variants=True
            )

            if action == "clip_regenerate":
                if not asset_result.assets:
                    raise AppError(400, "assets_required", "请先识别并生成项目资产后再重生成分镜")
                clip_uuid = UUID(str(payload["clipId"]))
                clip_row = await read_db.scalar(
                    select(StoryboardClip).where(
                        StoryboardClip.id == clip_uuid,
                        StoryboardClip.project_id == project.id,
                    )
                )
                if clip_row is None:
                    raise AppError(404, "clip_not_found", "片段不存在")
                ep_row = await read_db.scalar(
                    select(Episode).where(
                        Episode.id == clip_row.episode_id,
                        Episode.project_id == project.id,
                    )
                )
                if ep_row is None:
                    raise AppError(404, "episode_not_found", "关联分集不存在")
                ep_num = ep_row.number
                target_desc = f"第 {ep_num} 集片段 {clip_row.clip_index} 分镜"
                llm_ep = next((e for e in script_result.episodes if e.number == ep_num), None)
                if llm_ep is None:
                    raise AppError(404, "episode_not_found", f"剧本里缺少第 {ep_num} 集")
                ep_clips = list(
                    await read_db.scalars(
                        select(StoryboardClip)
                        .where(StoryboardClip.episode_id == ep_row.id)
                        .order_by(StoryboardClip.clip_index)
                    )
                )
                pos = next((i for i, c in enumerate(ep_clips) if c.id == clip_row.id), -1)
                prev_ctx = _clip_neighbor_context(ep_clips[pos - 1] if pos > 0 else None)
                next_ctx = _clip_neighbor_context(
                    ep_clips[pos + 1] if 0 <= pos < len(ep_clips) - 1 else None
                )
                clip_index = clip_row.clip_index
                clip_duration = clip_row.duration_seconds
                current_prompt = clip_row.prompt or ""
                current_references = list(clip_row.references or [])
                refresh_refs = bool(payload.get("refreshReferences", True))
                beat_tuple = (
                    (int(clip_row.beats[0]), int(clip_row.beats[1]))
                    if isinstance(clip_row.beats, list) and len(clip_row.beats) == 2
                    else None
                )

            elif action == "clip_create":
                if not asset_result.assets:
                    raise AppError(400, "assets_required", "请先识别并生成项目资产后再新增片段")
                ep_num = int(payload["episodeNumber"])
                target_desc = f"第 {ep_num} 集新增片段"
                duration_sec = int(payload.get("durationSeconds") or 10)
                insert_after_raw = payload.get("insertAfterClipId")
                insert_after_id = UUID(str(insert_after_raw)) if insert_after_raw else None
                ep_row = await read_db.scalar(
                    select(Episode).where(
                        Episode.project_id == project.id,
                        Episode.number == ep_num,
                    )
                )
                if ep_row is None:
                    raise AppError(404, "episode_not_found", f"第 {ep_num} 集不存在")
                llm_ep = next((e for e in script_result.episodes if e.number == ep_num), None)
                if llm_ep is None:
                    raise AppError(404, "episode_not_found", f"剧本里缺少第 {ep_num} 集")
                ep_clips = list(
                    await read_db.scalars(
                        select(StoryboardClip)
                        .where(StoryboardClip.episode_id == ep_row.id)
                        .order_by(StoryboardClip.clip_index)
                    )
                )
                insert_pos = len(ep_clips)
                if insert_after_id is not None:
                    anchor = next(
                        (i for i, c in enumerate(ep_clips) if c.id == insert_after_id),
                        None,
                    )
                    if anchor is not None:
                        insert_pos = anchor + 1
                prev_ctx = _clip_neighbor_context(ep_clips[insert_pos - 1] if insert_pos > 0 else None)
                next_ctx = _clip_neighbor_context(
                    ep_clips[insert_pos] if insert_pos < len(ep_clips) else None
                )

            elif action == "episode":
                if not asset_result.assets:
                    raise AppError(400, "assets_required", "请先识别并生成项目资产后再生成分镜")
                ep_num = int(payload["episodeNumber"])
                target_desc = f"第 {ep_num} 集分镜"
                ep_row = await read_db.scalar(
                    select(Episode).where(
                        Episode.project_id == project.id,
                        Episode.number == ep_num,
                    )
                )
                if ep_row is None:
                    raise AppError(404, "episode_not_found", f"第 {ep_num} 集不存在")
                ep_id = ep_row.id
                llm_ep = next((e for e in script_result.episodes if e.number == ep_num), None)
                if llm_ep is None:
                    raise AppError(404, "episode_not_found", f"剧本里缺少第 {ep_num} 集")

                segments = split_episode(llm_ep, script_result.settings.maxSegmentDuration)
                segment_count = len(segments)
                total_batches = (
                    (segment_count + DESIGN_BATCH_SEGMENTS - 1) // DESIGN_BATCH_SEGMENTS
                    if segment_count > 0
                    else 1
                )
                completed_batches = max(0, int(payload.get("completedBatches") or 0))
                last_blocking = (
                    payload.get("lastBlocking")
                    if isinstance(payload.get("lastBlocking"), dict)
                    else None
                )
                if completed_batches > 0 and last_blocking is None:
                    completed_batches = 0
                if completed_batches > total_batches:
                    completed_batches = total_batches

                payload.update(
                    {
                        "action": "episode",
                        "episodeNumber": ep_num,
                        "segmentCount": segment_count,
                        "totalBatches": total_batches,
                        "completedBatches": completed_batches,
                    }
                )
                db_job = await read_db.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.input_payload = dict(payload)
                    db_job.step_index = max(1, min(total_batches + 1, completed_batches + 1))
                    db_job.step_total = total_batches + 1
                    db_job.progress = max(
                        8, min(90, 10 + int(completed_batches / max(1, total_batches) * 75))
                    )
                    db_job.step_label = (
                        f"第 {ep_num} 集共 {segment_count} 个片段，"
                        f"从第 {completed_batches + 1}/{total_batches} 批恢复设计"
                        if completed_batches > 0
                        else f"第 {ep_num} 集共 {segment_count} 个片段（分 {total_batches} 批设计）"
                    )
                await read_db.commit()
                if db_job is not None:
                    await read_db.refresh(db_job)
                    phase_a_publish = db_job
            else:
                if not asset_result.assets:
                    raise AppError(400, "assets_required", "请先识别并生成项目资产后再生成分镜")

        if phase_a_publish is not None:
            await publish_job_event(redis, settings, phase_a_publish)

        # Phase B: 零 DB 连接 + Redis 全局 LLM 并发闸门内执行推理（episode 模式按批实时写库推 SSE）。
        spec_result: Any = None
        board_result: Any = None

        async def _on_batch_ready(
            batch_idx: int,
            batches_total: int,
            batch_clips: list[Any],
            next_blocking: dict[str, Any],
        ) -> None:
            remaining = max(0, batches_total - batch_idx)
            done_pct = min(92, 15 + int(batch_idx / max(1, batches_total) * 75))
            label = (
                f"第 {ep_num} 集已落库 {batch_idx}/{batches_total} 批，正在收尾"
                if remaining == 0
                else f"第 {ep_num} 集已落库 {batch_idx}/{batches_total} 批，继续设计下一批"
            )
            next_payload = {
                **payload,
                "completedBatches": batch_idx,
                "totalBatches": batches_total,
                "segmentCount": segment_count,
                "lastBlocking": next_blocking,
            }
            published_batch_job: Job | None = None
            async with sessions() as write_db:
                proj_row = await write_db.scalar(select(Project).where(Project.id == project_uuid))
                if proj_row is not None:
                    await persist_storyboard_batch(
                        write_db,
                        proj_row,
                        episode_number=ep_num,
                        clips=batch_clips,
                        replace_existing=(batch_idx == 1),
                    )
                db_job = await write_db.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.input_payload = next_payload
                    db_job.step_index = min(batches_total + 1, batch_idx)
                    db_job.step_total = batches_total + 1
                    db_job.step_label = label[:200]
                    db_job.progress = done_pct
                await write_db.commit()
                if db_job is not None:
                    await write_db.refresh(db_job)
                    published_batch_job = db_job
            payload.update(next_payload)
            if published_batch_job is not None:
                await publish_job_event(redis, settings, published_batch_job)

        async with acquire_llm_slot(redis, settings, model_id):
            if action == "clip_regenerate":
                spec_result = await regenerate_clip_storyboard(
                    model,
                    script=script_result,
                    episode=llm_ep,
                    assets=asset_result,
                    clip_index=clip_index,
                    clip_beats=beat_tuple,
                    duration_seconds=clip_duration,
                    current_prompt=current_prompt,
                    current_references=current_references,
                    refresh_references=refresh_refs,
                    feedback=str(payload.get("feedback", "")),
                    prev_clip=prev_ctx,
                    next_clip=next_ctx,
                    usage=run_usage,
                    on_progress=on_progress,
                )
            elif action == "clip_create":
                spec_result = await generate_new_clip_storyboard(
                    model,
                    script=script_result,
                    episode=llm_ep,
                    assets=asset_result,
                    duration_seconds=duration_sec,
                    feedback=str(payload.get("feedback", "")),
                    prev_clip=prev_ctx,
                    next_clip=next_ctx,
                    usage=run_usage,
                    on_progress=on_progress,
                )
            elif action == "episode":
                if segment_count > 0 and completed_batches < total_batches:
                    await storyboard_episode(
                        model,
                        llm_ep,
                        script_result,
                        asset_result,
                        feedback=str(payload.get("feedback", "")),
                        initial_blocking=last_blocking,
                        start_batch_index=completed_batches + 1,
                        usage=run_usage,
                        on_progress=on_progress,
                        on_batch_ready=_on_batch_ready,
                    )
            else:
                board_result = await storyboard(
                    model,
                    script_result,
                    asset_result,
                    only_episode=None,
                    feedback=str(payload.get("feedback", "")),
                    usage=run_usage,
                    on_progress=on_progress,
                )

        # Phase C: 短 DB 会话落库最终结果并标记 succeeded。
        now = datetime.now(UTC)
        published_done: Job | None = None
        result_payload: dict[str, Any] = {"projectId": str(project_uuid)}
        async with sessions() as write_db:
            proj_row = await write_db.scalar(select(Project).where(Project.id == project_uuid))
            if proj_row is None:
                raise AppError(404, "project_not_found", "关联项目不存在")

            if action == "clip_regenerate" and clip_uuid is not None:
                updated = await apply_regenerated_clip(
                    write_db,
                    project=proj_row,
                    clip_id=clip_uuid,
                    prompt_text=spec_result.prompt,
                    blocking=spec_result.blocking,
                    cuts=[c.model_dump() for c in spec_result.cuts] if spec_result.cuts else None,
                    raw_references=(
                        [r.model_dump() for r in spec_result.references] if refresh_refs else None
                    ),
                    refresh_references=refresh_refs,
                )
                result_payload["episodeNumber"] = ep_num
                result_payload["clipId"] = str(updated.id)
                result_payload["clipIndex"] = updated.clip_index
            elif action == "clip_create":
                created = await persist_generated_new_clip(
                    write_db,
                    project=proj_row,
                    episode_number=ep_num,
                    duration_seconds=duration_sec,
                    prompt_text=spec_result.prompt,
                    blocking=spec_result.blocking,
                    cuts=[c.model_dump() for c in spec_result.cuts] if spec_result.cuts else None,
                    raw_references=[r.model_dump() for r in spec_result.references],
                    insert_after_clip_id=insert_after_id,
                )
                result_payload["episodeNumber"] = ep_num
                result_payload["clipId"] = str(created.id)
                result_payload["clipIndex"] = created.clip_index
            elif action == "episode":
                if segment_count == 0 and ep_id is not None:
                    await persist_storyboard_batch(
                        write_db,
                        proj_row,
                        episode_number=ep_num,
                        clips=[],
                        replace_existing=True,
                    )
                clip_count = (
                    int(
                        await write_db.scalar(
                            select(func.count(StoryboardClip.id)).where(
                                StoryboardClip.episode_id == ep_id
                            )
                        )
                        or 0
                    )
                    if ep_id is not None
                    else 0
                )
                result_payload["episodeNumber"] = ep_num
                result_payload["episodes"] = [ep_num]
                result_payload["clipCount"] = clip_count
            elif board_result is not None:
                await persist_storyboard_result(write_db, proj_row, board_result)
                result_payload["episodes"] = [item.number for item in board_result.episodes]

            final_payload = {k: v for k, v in payload.items() if k != "lastBlocking"}
            final_payload["stepAttempts"] = 0
            if action == "episode":
                final_payload["completedBatches"] = total_batches
            db_job = await write_db.scalar(select(Job).where(Job.id == job_id))
            if db_job is not None:
                db_job.input_payload = final_payload
                db_job.status = "succeeded"
                db_job.progress = 100
                db_job.step_index = db_job.step_total
                db_job.step_label = "已完成"
                db_job.result_payload = result_payload
                db_job.finished_at = now
                db_job.lease_token = None
                db_job.lease_until = None
            await write_db.commit()
            if db_job is not None:
                await write_db.refresh(db_job)
                published_done = db_job

        if published_done is not None:
            await publish_job_event(redis, settings, published_done)

    except Exception as exc:
        code, message = _format_error(exc)
        max_retries = max(0, int(getattr(settings, "script_step_max_retries", 3) or 0))
        current_attempts = int(payload.get("stepAttempts") or 0)

        if is_retryable_llm_error(exc) and current_attempts < max_retries:
            next_attempt = current_attempts + 1
            delay = retry_backoff_seconds(next_attempt)
            retry_at = datetime.now(UTC) + timedelta(seconds=delay)
            logger.warning(
                "storyboard_job_retrying",
                job_id=str(job_id),
                action=action,
                attempt=next_attempt,
                max_retries=max_retries,
                delay_seconds=delay,
                error=message,
            )
            async with sessions() as session:
                db_job = await session.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.input_payload = {
                        **payload,
                        "stepAttempts": next_attempt,
                    }
                    db_job.status = "queued"
                    db_job.lease_token = None
                    db_job.lease_until = None
                    db_job.dispatch_after = retry_at
                    db_job.next_attempt_at = retry_at
                    db_job.step_label = (
                        f"{target_desc}服务响应较慢，{delay} 秒后自动重试"
                        f"（第 {next_attempt}/{max_retries} 次）"
                    )
                await session.commit()
                if db_job is not None:
                    await session.refresh(db_job)
                    await publish_job_event(redis, settings, db_job)
        else:
            logger.warning("llm_job_failed", job_id=str(job_id), code=code, error=message)
            async with sessions() as session:
                db_job = await session.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.status = "failed"
                    db_job.error_code = code
                    db_job.error_message = message
                    db_job.finished_at = datetime.now(UTC)
                    db_job.lease_token = None
                    db_job.lease_until = None
                await session.commit()
                if db_job is not None:
                    await session.refresh(db_job)
                    await publish_job_event(redis, settings, db_job)
    finally:
        if run_usage.input_tokens > 0 or run_usage.output_tokens > 0:
            try:
                async with sessions() as session:
                    ledger = await charge_llm_usage(
                        session,
                        user_id=job.user_id,
                        model_id=model_id,
                        job_id=job.id,
                        input_tokens=run_usage.input_tokens,
                        cache_read_tokens=run_usage.cache_read_tokens,
                        output_tokens=run_usage.output_tokens,
                        idempotency_key=f"llm:{job.id}:sb:r{crash_no}:a{attempt_no}",
                        reason=_format_llm_charge_reason("storyboard_generate", action),
                    )
                    db_job = await session.scalar(select(Job).where(Job.id == job_id))
                    if db_job is not None and ledger is not None:
                        db_job.usage_summary = _merge_usage_summary(
                            db_job.usage_summary, ledger.token_usage
                        )
                    await session.commit()
            except Exception:
                logger.exception("llm_postpaid_charge_failed", job_id=str(job_id))

async def run_llm_job_core(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    job_id: UUID,
    model_override: tuple[Model, str] | None = None,
    enqueue_next: Callable[[str], Awaitable[None]] | None = None,
) -> None:
    """
    执行单条 LLM 任务的核心状态机：
    - 租约抢占 + 30s 心跳续约
    - script_generate / script_regenerate 走按集短任务链（零持 DB 连接 + 自动退避重试 + 崩溃自愈）
    - 其余单步 LLM 任务同样受全局 Redis LLM 并发闸门保护并在 finally 按实结算
    """
    claimed = await claim_job_lease(sessions, job_id)
    if claimed is None:
        return
    job, lease_token = claimed
    await publish_job_event(redis, settings, job)

    heartbeat = asyncio.create_task(heartbeat_job_lease(sessions, job_id, lease_token))
    if job.job_type in ("script_generate", "script_regenerate"):
        try:
            await _run_script_step_job(
                sessions=sessions,
                redis=redis,
                settings=settings,
                job=job,
                model_override=model_override,
                enqueue_next=enqueue_next,
            )
        finally:
            heartbeat.cancel()
            try:
                await heartbeat
            except asyncio.CancelledError:
                pass
        return

    if job.job_type == "assets_extract":
        try:
            await _run_assets_extract_job(
                sessions=sessions,
                redis=redis,
                settings=settings,
                job=job,
                model_override=model_override,
            )
        finally:
            heartbeat.cancel()
            try:
                await heartbeat
            except asyncio.CancelledError:
                pass
        return

    if job.job_type == "storyboard_generate":
        try:
            await _run_storyboard_job(
                sessions=sessions,
                redis=redis,
                settings=settings,
                job=job,
                model_override=model_override,
            )
        finally:
            heartbeat.cancel()
            try:
                await heartbeat
            except asyncio.CancelledError:
                pass
        return

    run_usage = RunUsage()
    model_id = DEFAULT_TEXT_MODEL_ID

    async def on_progress(step_index: int, step_total: int, label: str, progress: int) -> None:
        await update_job_progress(
            sessions,
            redis,
            settings,
            job_id=job_id,
            step_index=step_index,
            step_total=step_total,
            step_label=label,
            progress=progress,
        )

    try:
        payload = dict(job.input_payload or {})
        requested_model_id = (
            str(payload.get("modelId")).strip() if payload.get("modelId") else None
        )
        if model_override is not None:
            model, model_id = model_override
        else:
            text_scope = "canvas" if job.job_type == "canvas_text" else "studio"
            async with sessions() as model_db:
                model, model_id = await resolve_text_model(
                    model_db, model_id=requested_model_id, scope=text_scope
                )

        # 阶段 A（短连接读 DB）：仅加载 LLM 所需快照，避免调用期间长占 PostgreSQL 连接。
        script_result = None
        source = None
        ep_num = 0
        if job.job_type == "canvas_text":
            if job.canvas_id is None or not job.target_id:
                raise AppError(400, "canvas_target_missing", "画布文本任务缺少关联画布或节点 ID")
        elif job.job_type in ("episode_rewrite", "episode_append"):
            if job.job_type == "episode_rewrite":
                ep_num = int(payload["episodeNumber"])
            async with sessions() as session:
                project = (
                    await session.scalar(select(Project).where(Project.id == job.project_id))
                    if job.project_id
                    else None
                )
                if project is None:
                    raise AppError(404, "project_not_found", "关联项目不存在")
                script_result = await build_script_result_from_db(session, project)
                source = (
                    Source.from_text(project.mode, project.source_text)  # type: ignore[arg-type]
                    if project.source_text.strip()
                    else None
                )
        else:
            raise AppError(400, "unsupported_job_type", f"不支持的 LLM 任务类型：{job.job_type}")

        # 阶段 B（零 DB 连接）：仅在真正发起 LLM 请求时占用并发槽位。
        generated_text: str | None = None
        rewritten = None
        updated = None
        async with acquire_llm_slot(redis, settings, model_id):
            if job.job_type == "canvas_text":
                generated_text = await generate_canvas_text(
                    model,
                    prompt=str(payload.get("prompt") or ""),
                    current_text=(
                        str(payload["currentText"])
                        if isinstance(payload.get("currentText"), str)
                        else None
                    ),
                    reference_texts=(
                        payload.get("referenceTexts")
                        if isinstance(payload.get("referenceTexts"), list)
                        else None
                    ),
                    reference_urls=(
                        payload.get("referenceUrls")
                        if isinstance(payload.get("referenceUrls"), list)
                        else None
                    ),
                    reference_images=(
                        payload.get("referenceImages")
                        if isinstance(payload.get("referenceImages"), list)
                        else None
                    ),
                    reference_videos=(
                        payload.get("referenceVideos")
                        if isinstance(payload.get("referenceVideos"), list)
                        else None
                    ),
                    reference_audios=(
                        payload.get("referenceAudios")
                        if isinstance(payload.get("referenceAudios"), list)
                        else None
                    ),
                    usage=run_usage,
                    on_progress=on_progress,
                )
            elif job.job_type == "episode_rewrite":
                assert script_result is not None
                rewritten = await regenerate_episode(
                    model,
                    script_result,
                    ep_num,
                    source=source,
                    feedback=str(payload.get("feedback", "")),
                    usage=run_usage,
                    on_progress=on_progress,
                )
            elif job.job_type == "episode_append":
                assert script_result is not None
                updated = await append_episode(
                    model,
                    script_result,
                    source=source,
                    feedback=str(payload.get("feedback", "")),
                    usage=run_usage,
                    on_progress=on_progress,
                )

        # 阶段 C（短连接写 DB）：回写业务结果并标记任务成功。
        async with sessions() as session:
            if job.job_type == "canvas_text":
                assert job.canvas_id is not None and job.target_id and generated_text is not None
                await patch_canvas_node_text(
                    session,
                    canvas_id=job.canvas_id,
                    node_id=job.target_id,
                    text=generated_text,
                    base_text=(
                        str(payload["currentText"])
                        if isinstance(payload.get("currentText"), str)
                        else None
                    ),
                    job_id=job_id,
                )
                result_payload: dict[str, Any] = {
                    "canvasId": str(job.canvas_id),
                    "nodeId": job.target_id,
                    "modelId": model_id,
                    "text": generated_text,
                }
            else:
                project = (
                    await session.scalar(select(Project).where(Project.id == job.project_id))
                    if job.project_id
                    else None
                )
                if project is None:
                    raise AppError(404, "project_not_found", "关联项目不存在")
                result_payload = {"projectId": str(project.id)}
                if job.job_type == "episode_rewrite":
                    assert rewritten is not None
                    await persist_rewritten_episode(session, project, rewritten)
                    result_payload["episodeNumber"] = rewritten.number
                elif job.job_type == "episode_append":
                    assert updated is not None
                    appended = await persist_appended_episode(session, project, updated)
                    result_payload["episodeNumber"] = appended.number

            db_job = await session.scalar(select(Job).where(Job.id == job_id))
            if db_job is not None:
                db_job.status = "succeeded"
                db_job.progress = 100
                db_job.step_index = db_job.step_total
                db_job.step_label = "已完成"
                db_job.result_payload = result_payload
                db_job.finished_at = datetime.now(UTC)
                db_job.lease_token = None
            await session.commit()
            if db_job is not None:
                await session.refresh(db_job)
                await publish_job_event(redis, settings, db_job)

    except Exception as exc:
        code, message = _format_error(exc)
        logger.warning("llm_job_failed", job_id=str(job_id), code=code, error=message)
        async with sessions() as session:
            if job.job_type == "canvas_text" and job.canvas_id and job.target_id:
                await patch_canvas_node_error(
                    session,
                    canvas_id=job.canvas_id,
                    node_id=job.target_id,
                    error_message=message,
                    job_id=job_id,
                    error_code=code,
                    job_type=job.job_type,
                )
            db_job = await session.scalar(select(Job).where(Job.id == job_id))
            if db_job is not None:
                db_job.status = "failed"
                db_job.error_code = code
                db_job.error_message = message
                db_job.finished_at = datetime.now(UTC)
                db_job.lease_token = None
            await session.commit()
            if db_job is not None:
                await session.refresh(db_job)
                await publish_job_event(redis, settings, db_job)
    finally:
        heartbeat.cancel()
        try:
            await heartbeat
        except asyncio.CancelledError:
            pass

        # 只要 DeepSeek 消耗了任何 token，无论最终成功还是中途失败，全额按实计费（零垫资）。
        if run_usage.input_tokens > 0 or run_usage.output_tokens > 0:
            try:
                async with sessions() as session:
                    ledger = await charge_llm_usage(
                        session,
                        user_id=job.user_id,
                        model_id=model_id,
                        job_id=job.id,
                        input_tokens=run_usage.input_tokens,
                        cache_read_tokens=run_usage.cache_read_tokens,
                        output_tokens=run_usage.output_tokens,
                        idempotency_key=f"llm:{job.id}",
                        reason=_format_llm_charge_reason(job.job_type),
                    )
                    db_job = await session.scalar(select(Job).where(Job.id == job_id))
                    if db_job is not None and ledger is not None:
                        db_job.usage_summary = ledger.token_usage
                    await session.commit()
            except Exception:
                logger.exception("llm_postpaid_charge_failed", job_id=str(job_id))

@ai_broker.task(task_name="framedrama.ai.execute_llm_job")
async def execute_llm_job(
    job_id: str,
    context: Context = TaskiqDepends(),
) -> None:
    runtime: WorkerRuntime = context.state.runtime
    await run_llm_job_core(
        sessions=runtime.sessions,
        redis=runtime.redis,
        settings=runtime.settings,
        job_id=UUID(job_id),
    )

@ai_broker.task(task_name="framedrama.ai.execute_asset_image_job")
async def execute_asset_image_job(
    job_id: str,
    context: Context = TaskiqDepends(),
) -> None:
    runtime: WorkerRuntime = context.state.runtime
    await run_asset_image_job_core(
        sessions=runtime.sessions,
        redis=runtime.redis,
        settings=runtime.settings,
        job_id=UUID(job_id),
        http_client=runtime.http,
    )

@ai_broker.task(task_name="framedrama.ai.execute_clip_video_job")
async def execute_clip_video_job(
    job_id: str,
    context: Context = TaskiqDepends(),
) -> None:
    runtime: WorkerRuntime = context.state.runtime
    await run_clip_video_job_core(
        sessions=runtime.sessions,
        redis=runtime.redis,
        settings=runtime.settings,
        job_id=UUID(job_id),
        http_client=runtime.http,
    )


@ai_broker.task(task_name="framedrama.ai.execute_api_image_job")
async def execute_api_image_job(
    job_id: str,
    context: Context = TaskiqDepends(),
) -> None:
    runtime: WorkerRuntime = context.state.runtime
    await run_asset_image_job_core(
        sessions=runtime.sessions,
        redis=runtime.redis,
        settings=runtime.settings,
        job_id=UUID(job_id),
        concurrency_semaphore=_get_api_image_semaphore(
            getattr(runtime.settings, "api_image_concurrency", 4)
        ),
        http_client=runtime.http,
    )


@ai_broker.task(task_name="framedrama.ai.execute_api_video_job")
async def execute_api_video_job(
    job_id: str,
    context: Context = TaskiqDepends(),
) -> None:
    runtime: WorkerRuntime = context.state.runtime
    await run_clip_video_job_core(
        sessions=runtime.sessions,
        redis=runtime.redis,
        settings=runtime.settings,
        job_id=UUID(job_id),
        concurrency_semaphore=_get_api_video_semaphore(
            getattr(runtime.settings, "api_video_concurrency", 3)
        ),
        download_semaphore=_get_api_video_download_semaphore(
            getattr(runtime.settings, "api_video_download_concurrency", 1)
        ),
        http_client=runtime.http,
    )

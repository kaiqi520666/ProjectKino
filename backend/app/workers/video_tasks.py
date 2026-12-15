import asyncio
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import undefer

from app.core.errors import AppError
from app.modules.canvas.service import (
    patch_canvas_node_error,
    patch_canvas_node_media,
)
from app.modules.catalog.models import AiModel, AiProvider
from app.modules.credits.models import CreditReservation
from app.modules.credits.service import (
    release_media_credits,
    settle_media_credits,
)
from app.modules.jobs.models import Job
from app.modules.jobs.service import (
    TERMINAL_STATUSES,
    claim_job_lease,
    heartbeat_job_lease,
    publish_job_event,
    update_job_progress,
)
from app.modules.media_providers.cangyuan_image import (
    MediaProviderError,
)
from app.modules.media_providers.cc_video import CcVideoAdapter
from app.modules.storage.media import (
    download_and_probe_video,
    download_to_file,
    format_exception_detail,
    probe_video_duration,
)
from app.modules.storage.oss import OssStorage, load_storage
from app.modules.studio.models import StoryboardClip
from app.modules.studio.service import (
    append_clip_video_history,
)
from app.workers.task_utils import (
    _get_api_video_download_semaphore,
    _get_video_download_semaphore,
    _get_video_semaphore,
    resolve_provider_duration_seconds,
)

logger = structlog.get_logger(__name__)


async def run_clip_video_job_core(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    job_id: UUID,
    adapter: CcVideoAdapter | None = None,
    storage_loader: Callable[[AsyncSession], Awaitable[OssStorage]] = load_storage,
    file_downloader: Callable[[str, Path], Awaitable[int]] = download_to_file,
    duration_prober: Callable[..., Awaitable[float]] = probe_video_duration,
    poll_interval_seconds: float | None = None,
    enforce_min_interval: bool = True,
    max_wait_seconds: float | None = None,
    concurrency_semaphore: asyncio.Semaphore | None = None,
    download_semaphore: asyncio.Semaphore | None = None,
    transfer_attempts: int = 4,
    transfer_retry_delay_seconds: float = 2.0,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    """
    CC 片段视频生成核心状态机（Seedance 2.0 / 2.5）：
    - 独立视频并发信号量限流（默认 3 并发），排队阶段不占租约与心跳
    - 租约抢占 + 30s 心跳续约
    - 提交后立即落库 provider_task_id，最小 20s 间隔轮询进度
    - 下载限流槽 -> 下载至临时目录 + ffprobe 闭环校验重试 -> 上传阿里云 OSS -> 结算冻结积分
    - 明确失败退还冻结积分；状态不明/转存异常保留冻结并转 review
    """
    sem = concurrency_semaphore or _get_video_semaphore(getattr(settings, "video_concurrency", 3))
    async with sem:
        await _execute_clip_video_under_slot(
            sessions=sessions,
            redis=redis,
            settings=settings,
            job_id=job_id,
            adapter=adapter,
            storage_loader=storage_loader,
            file_downloader=file_downloader,
            duration_prober=duration_prober,
            poll_interval_seconds=poll_interval_seconds,
            enforce_min_interval=enforce_min_interval,
            max_wait_seconds=max_wait_seconds,
            download_semaphore=download_semaphore,
            transfer_attempts=transfer_attempts,
            transfer_retry_delay_seconds=transfer_retry_delay_seconds,
            http_client=http_client,
        )

async def _execute_clip_video_under_slot(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    job_id: UUID,
    adapter: CcVideoAdapter | None = None,
    storage_loader: Callable[[AsyncSession], Awaitable[OssStorage]] = load_storage,
    file_downloader: Callable[[str, Path], Awaitable[int]] = download_to_file,
    duration_prober: Callable[..., Awaitable[float]] = probe_video_duration,
    poll_interval_seconds: float | None = None,
    enforce_min_interval: bool = True,
    max_wait_seconds: float | None = None,
    download_semaphore: asyncio.Semaphore | None = None,
    transfer_attempts: int = 4,
    transfer_retry_delay_seconds: float = 2.0,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    claimed = await claim_job_lease(sessions, job_id)
    if claimed is None:
        return
    job, lease_token = claimed
    await publish_job_event(redis, settings, job)

    heartbeat = asyncio.create_task(heartbeat_job_lease(sessions, job_id, lease_token))
    client_adapter = adapter or CcVideoAdapter(http_client=http_client)
    if file_downloader is download_to_file and http_client is not None:
        file_downloader = partial(download_to_file, http_client=http_client)
    payload_in = dict(job.input_payload or {})
    is_canvas = job.job_type == "canvas_video"
    is_api = job.job_type == "api_video"
    clip_id = None if (is_canvas or is_api) else UUID(str(job.target_id or payload_in["clipId"]))
    canvas_node_id = str(job.target_id or payload_in.get("nodeId") or "") if is_canvas else ""
    api_key_name = str(payload_in.get("apiKeyName") or "").strip() if is_api else ""

    async def set_progress(step_index: int, label: str, progress: int) -> None:
        await update_job_progress(
            sessions,
            redis,
            settings,
            job_id=job_id,
            step_index=step_index,
            step_total=4,
            step_label=label,
            progress=progress,
        )

    try:
        async with sessions() as session:
            if is_canvas:
                if job.canvas_id is None or not canvas_node_id:
                    raise MediaProviderError(
                        "canvas_target_missing", "画布生视频缺少关联画布或节点 ID", rejected=True
                    )
                model_id = str(payload_in.get("modelId") or "seedance-2.0")
                resolution = str(payload_in.get("resolution") or "720p")
                ratio = str(payload_in.get("ratio") or "16:9")
                duration_seconds = int(payload_in.get("durationSeconds") or 5)
                prompt = str(payload_in.get("prompt") or "").strip()
            elif is_api:
                model_id = str(payload_in.get("modelId") or "cc-sd2-fast-720")
                resolution = str(payload_in.get("resolution") or "720p")
                ratio = str(payload_in.get("ratio") or "16:9")
                duration_seconds = int(payload_in.get("durationSeconds") or 5)
                prompt = str(payload_in.get("prompt") or "").strip()
            else:
                clip = await session.scalar(select(StoryboardClip).where(StoryboardClip.id == clip_id))
                if clip is None:
                    raise MediaProviderError("clip_not_found", "关联分镜片段不存在", rejected=True)
                model_id = str(payload_in.get("modelId") or "seedance-2.0")
                resolution = str(payload_in.get("resolution") or "720p")
                ratio = str(payload_in.get("ratio") or "16:9")
                duration_seconds = int(payload_in.get("durationSeconds") or clip.duration_seconds)
                prompt = str(payload_in.get("prompt") or clip.prompt or "").strip()
            reference_urls = [str(u) for u in (payload_in.get("referenceUrls") or []) if str(u).strip()]
            reference_video_urls = [
                str(u) for u in (payload_in.get("referenceVideoUrls") or []) if str(u).strip()
            ]
            reference_audio_urls = [
                str(u) for u in (payload_in.get("referenceAudioUrls") or []) if str(u).strip()
            ]
            if not prompt:
                raise MediaProviderError("prompt_missing", "提示词为空，无法生成视频", rejected=True)

            model = await session.scalar(select(AiModel).where(AiModel.id == model_id))
            if model is None:
                raise MediaProviderError("model_not_found", f"视频模型 {model_id} 不存在", rejected=True)
            model_display_name = (model.display_name or "").strip() or model_id
            provider = await session.scalar(
                select(AiProvider)
                .options(undefer(AiProvider.api_key))
                .where(AiProvider.id == model.provider_id)
            )
            if provider is None or not provider.api_key.strip():
                raise MediaProviderError(
                    "provider_not_configured", "尚未配置 CC 视频供应商 API Key", rejected=True
                )

            storage = await storage_loader(session)
            provider_base_url = provider.base_url
            provider_api_key = provider.api_key
            provider_auth_type = provider.auth_type
            provider_auth_header = provider.auth_header
            timeout_seconds = resolve_provider_duration_seconds(
                provider.configuration,
                "timeoutMs",
                default_seconds=30.0,
                min_seconds=5.0,
                max_seconds=120.0,
            )
            submit_timeout_seconds = max(timeout_seconds, 120.0)
            raw_poll_interval = (
                resolve_provider_duration_seconds(
                    provider.configuration,
                    "pollIntervalMs",
                    default_seconds=20.0,
                    min_seconds=1.0,
                    max_seconds=120.0,
                )
                if poll_interval_seconds is None
                else poll_interval_seconds
            )
            effective_interval = (
                max(raw_poll_interval, float(client_adapter.minimum_poll_interval))
                if enforce_min_interval
                else max(0.0, raw_poll_interval)
            )
            effective_max_wait = (
                resolve_provider_duration_seconds(
                    provider.configuration,
                    "maxPollMs",
                    default_seconds=1200.0,
                    min_seconds=60.0,
                    max_seconds=7200.0,
                )
                if max_wait_seconds is None
                else max(0.0, max_wait_seconds)
            )
            req_payload = client_adapter.build_payload(
                upstream_model_id=model.upstream_model_id,
                prompt=prompt,
                reference_urls=reference_urls,
                reference_video_urls=reference_video_urls,
                reference_audio_urls=reference_audio_urls,
                ratio=ratio,
                resolution=resolution,
                duration=duration_seconds,
                parameter_bindings=model.parameter_bindings,
            )
            existing_task_id = job.provider_task_id

        if not existing_task_id:
            await set_progress(
                1,
                f"正在提交视频生成任务（{model_display_name} · {duration_seconds}s · {resolution}）...",
                10,
            )
            submit_result = await client_adapter.submit(
                base_url=provider_base_url,
                api_key=provider_api_key,
                auth_type=provider_auth_type,
                auth_header=provider_auth_header,
                payload=req_payload,
                timeout_seconds=submit_timeout_seconds,
            )
            if submit_result.status == "failed":
                raise MediaProviderError(
                    "provider_failed", submit_result.message or "视频任务被供应商拒绝", rejected=True
                )
            if submit_result.task_id:
                existing_task_id = submit_result.task_id
                async with sessions() as session:
                    db_job = await session.scalar(select(Job).where(Job.id == job_id))
                    if db_job is not None:
                        db_job.provider_task_id = existing_task_id
                        if submit_result.status != "completed":
                            db_job.status = "polling"
                        await session.commit()
            elif submit_result.status != "completed":
                raise MediaProviderError(
                    "submissionUnknown",
                    "视频供应商未返回任务编号，请人工核对后再决定是否退款",
                    uncertain=True,
                )
            result = submit_result
        else:
            result = await client_adapter.query(
                base_url=provider_base_url,
                api_key=provider_api_key,
                auth_type=provider_auth_type,
                auth_header=provider_auth_header,
                task_id=existing_task_id,
                timeout_seconds=timeout_seconds,
            )

        elapsed = 0.0
        transient_errors = 0
        poll_count = 0
        while result.status != "completed":
            if result.status == "failed":
                raise MediaProviderError(
                    "provider_failed", result.message or "视频生成失败", rejected=True
                )
            if not existing_task_id:
                raise MediaProviderError(
                    "submissionUnknown", "缺少供应商任务编号，转人工核对", uncertain=True
                )
            if elapsed >= effective_max_wait:
                raise MediaProviderError(
                    "poll_timeout", "视频生成轮询超时，待人工核对供应商结果", uncertain=True
                )

            poll_count += 1
            mapped_pct = (
                20 + int(result.progress * 0.58)
                if result.progress > 0
                else min(76, 18 + poll_count * 4)
            )
            label = (
                f"视频渲染中（{result.progress}%）..."
                if result.progress > 0
                else "视频渲染中，请稍候..."
            )
            await set_progress(2, label, mapped_pct)
            if effective_interval > 0:
                await asyncio.sleep(effective_interval)
            elapsed += max(effective_interval, 0.01)

            try:
                result = await client_adapter.query(
                    base_url=provider_base_url,
                    api_key=provider_api_key,
                    auth_type=provider_auth_type,
                    auth_header=provider_auth_header,
                    task_id=existing_task_id,
                    timeout_seconds=timeout_seconds,
                )
                transient_errors = 0
            except MediaProviderError as poll_exc:
                if poll_exc.rejected:
                    raise
                transient_errors += 1
                if transient_errors >= 3:
                    raise MediaProviderError(
                        "poll_failed",
                        f"视频状态查询连续失败：{poll_exc.message}",
                        uncertain=True,
                    ) from None

        if not result.url:
            raise MediaProviderError("result_url_missing", "视频生成完成但未返回下载地址", uncertain=True)

        await set_progress(3, "正在校验并保存成片...", 85)
        try:
            transfer_sem = download_semaphore or (
                _get_api_video_download_semaphore(
                    getattr(settings, "api_video_download_concurrency", 1)
                )
                if is_api
                else _get_video_download_semaphore(
                    getattr(settings, "video_download_concurrency", 1)
                )
            )
            async with transfer_sem:
                with tempfile.TemporaryDirectory(prefix="framedrama_vid_") as tmp_dir:
                    local_path = Path(tmp_dir) / f"{job.id}.mp4"
                    _, actual_duration = await download_and_probe_video(
                        result.url,
                        local_path,
                        file_downloader=file_downloader,
                        duration_prober=duration_prober,
                        ffprobe_path=getattr(settings, "ffprobe_path", "ffprobe"),
                        http_client=http_client,
                        attempts=transfer_attempts,
                        retry_delay_seconds=transfer_retry_delay_seconds,
                    )
                    key = (
                        storage.make_api_temp_key(job.user_id, "videos", f"{job.id}.mp4")
                        if is_api
                        else storage.make_key(job.user_id, "videos", f"{job.id}.mp4")
                    )
                    await asyncio.to_thread(storage.put_file, key, str(local_path), "video/mp4")
                    public_url = storage.public_url(key)
        except Exception as transfer_exc:
            async with sessions() as session:
                db_job = await session.scalar(select(Job).where(Job.id == job_id))
                if db_job is not None:
                    db_job.result_payload = {
                        **(db_job.result_payload or {}),
                        "upstreamUrl": result.url,
                    }
                    await session.commit()
            raise MediaProviderError(
                "oss_transfer_failed",
                f"视频已生成，但校验或转存阿里云 OSS 失败：{format_exception_detail(transfer_exc)}",
                uncertain=True,
            ) from None

        async with sessions() as session:
            db_job = await session.scalar(
                select(Job)
                .where(Job.id == job_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if db_job is None or db_job.status in TERMINAL_STATUSES:
                return
            reservation = await session.scalar(
                select(CreditReservation).where(
                    CreditReservation.business_type == "video",
                    CreditReservation.business_id == job_id,
                )
            )
            if reservation is not None:
                settle_reason = (
                    f"画布视频完成结算（{duration_seconds}s）"
                    if is_canvas
                    else (
                        f"API「{api_key_name}」视频完成结算（{duration_seconds}s）"
                        if is_api and api_key_name
                        else (
                            f"API 视频完成结算（{duration_seconds}s）"
                            if is_api
                            else f"片段视频完成结算（{duration_seconds}s）"
                        )
                    )
                )
                await settle_media_credits(
                    session,
                    reservation_id=reservation.id,
                    reason=settle_reason,
                )
            if is_canvas and job.canvas_id is not None:
                await patch_canvas_node_media(
                    session,
                    canvas_id=job.canvas_id,
                    node_id=canvas_node_id,
                    media={
                        "url": public_url,
                        "key": key,
                        "name": f"{model_display_name}.mp4",
                        "modelId": model_id,
                    },
                    job_id=job_id,
                )
            elif clip_id is not None:
                db_clip = await session.scalar(select(StoryboardClip).where(StoryboardClip.id == clip_id))
                if db_clip is not None:
                    db_clip.video_key = key
                    db_clip.video_url = public_url
                    db_clip.video_model_id = model_id
                    db_clip.video_status = "ready"
                    db_clip.last_job_id = job_id
                    append_clip_video_history(
                        db_clip,
                        url=public_url,
                        key=key,
                        source="ai",
                        job_id=job_id,
                        model_id=model_id,
                        resolution=resolution,
                        ratio=ratio,
                        duration=actual_duration,
                    )
            finished_now = datetime.now(UTC)
            db_job.status = "succeeded"
            db_job.progress = 100
            db_job.step_index = 4
            db_job.step_total = 4
            db_job.step_label = (
                "画布视频生成完成"
                if is_canvas
                else ("API 视频生成完成" if is_api else "片段视频生成完成")
            )
            if is_canvas:
                db_job.result_payload = {
                    "canvasId": str(job.canvas_id) if job.canvas_id else None,
                    "nodeId": canvas_node_id,
                    "videoUrl": public_url,
                    "videoKey": key,
                    "duration": actual_duration,
                    "modelId": model_id,
                    "mediaName": f"{model_display_name}.mp4",
                    "resolution": resolution,
                    "ratio": ratio,
                }
            elif is_api:
                retention_hours = max(1, int(getattr(settings, "api_media_retention_hours", 24) or 24))
                expires_at = finished_now + timedelta(hours=retention_hours)
                db_job.media_expires_at = expires_at
                db_job.result_payload = {
                    "videoUrl": public_url,
                    "videoKey": key,
                    "duration": actual_duration,
                    "modelId": model_id,
                    "resolution": resolution,
                    "ratio": ratio,
                    "expiresAt": expires_at.isoformat(),
                }
            else:
                db_job.result_payload = {
                    "projectId": str(job.project_id) if job.project_id else None,
                    "clipId": str(clip_id),
                    "videoUrl": public_url,
                    "videoKey": key,
                    "duration": actual_duration,
                    "modelId": model_id,
                    "resolution": resolution,
                }
            db_job.finished_at = finished_now
            db_job.lease_token = None
            await session.commit()
            await session.refresh(db_job)
            await publish_job_event(redis, settings, db_job)

    except Exception as exc:
        is_uncertain = isinstance(exc, MediaProviderError) and exc.uncertain
        code = exc.code if isinstance(exc, (AppError, MediaProviderError)) else type(exc).__name__
        fallback_err = (
            "画布视频生成失败"
            if is_canvas
            else ("API 视频生成失败" if is_api else "片段视频生成失败")
        )
        message = (
            exc.message
            if isinstance(exc, (AppError, MediaProviderError))
            else (str(exc)[:1000] or fallback_err)
        )
        logger.warning(
            "clip_video_job_failed",
            job_id=str(job_id),
            code=code,
            uncertain=is_uncertain,
            error=message,
        )
        async with sessions() as session:
            db_job = await session.scalar(
                select(Job)
                .where(Job.id == job_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if db_job is None or db_job.status in TERMINAL_STATUSES:
                return
            reservation = await session.scalar(
                select(CreditReservation).where(
                    CreditReservation.business_type == "video",
                    CreditReservation.business_id == job_id,
                )
            )
            if reservation is not None and not is_uncertain and reservation.status == "frozen":
                release_reason = (
                    "画布视频失败，已退还冻结积分"
                    if is_canvas
                    else (
                        f"API「{api_key_name}」视频失败，已退还冻结积分"
                        if is_api and api_key_name
                        else (
                            "API 视频失败，已退还冻结积分"
                            if is_api
                            else "片段视频失败，已退还冻结积分"
                        )
                    )
                )
                await release_media_credits(
                    session,
                    reservation_id=reservation.id,
                    reason=release_reason,
                )
            if is_canvas and job.canvas_id is not None and canvas_node_id:
                await patch_canvas_node_error(
                    session,
                    canvas_id=job.canvas_id,
                    node_id=canvas_node_id,
                    error_message=message,
                    job_id=job_id,
                    error_code=code,
                    job_type=job.job_type,
                )
            elif clip_id is not None:
                db_clip = await session.scalar(select(StoryboardClip).where(StoryboardClip.id == clip_id))
                if db_clip is not None:
                    db_clip.video_status = "ready" if db_clip.video_url else "failed"
                    db_clip.last_job_id = job_id
            db_job.status = "review" if is_uncertain else "failed"
            db_job.error_code = code
            db_job.error_message = message
            db_job.finished_at = datetime.now(UTC)
            db_job.lease_token = None
            await session.commit()
            await session.refresh(db_job)
            await publish_job_event(redis, settings, db_job)
    finally:
        heartbeat.cancel()
        try:
            await heartbeat
        except asyncio.CancelledError:
            pass

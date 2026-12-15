import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from uuid import UUID

import httpx
import structlog
from pydantic_ai import RunUsage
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
    charge_llm_usage,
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
from app.modules.llm_engine.keyframe_grid_gen import (
    GRID_LAYOUT_LABELS,
    allocate_cut_cells,
    plan_keyframe_grid,
    upsert_storyboard_grid_prompt,
)
from app.modules.llm_engine.provider import resolve_text_model
from app.modules.llm_engine.scene_views_gen import (
    DEFAULT_SCENE_VIEWS_MODEL_ID,
    DEFAULT_SCENE_VIEWS_TIER,
    build_scene_views_2x2_prompt,
)
from app.modules.media.scene_view_cropper import (
    crop_2x2_scene_views,
    detect_image_aspect_ratio,
)
from app.modules.media_providers.cangyuan_image import (
    CangyuanImageAdapter,
    MediaProviderError,
    asset_aspect_ratio,
)
from app.modules.storage.media import (
    detect_image_format,
    download_public_media,
    format_exception_detail,
)
from app.modules.storage.oss import OssStorage, load_storage
from app.modules.studio.models import Project, ProjectAsset, StoryboardClip
from app.modules.studio.service import (
    append_asset_image_history,
    append_storyboard_grid_history,
    collect_clip_grid_planning_inputs,
)
from app.workers.llm_limiter import (
    acquire_llm_slot,
)
from app.workers.task_utils import (
    _get_image_semaphore,
    _merge_usage_summary,
    resolve_provider_duration_seconds,
)

logger = structlog.get_logger(__name__)


def _resolve_recorded_image_ratio(
    asset: ProjectAsset,
    source_url: str,
    supported_ratios: list[str],
) -> str | None:
    """优先从 asset.image_history 读取当前主图已记录的画幅比例，避免白下几 MB 原图只为量宽高。"""
    target = source_url.strip()
    if not target:
        return None
    allowed = {r.strip() for r in supported_ratios if r and r.strip() and r.strip() != "auto"}
    raw_history = asset.image_history if isinstance(asset.image_history, list) else []
    for item in reversed(raw_history):
        if not isinstance(item, dict):
            continue
        if str(item.get("url") or "").strip() != target:
            continue
        ratio = str(item.get("ratio") or "").strip()
        if not ratio or ratio == "auto":
            continue
        if not allowed or ratio in allowed:
            return ratio
    return None


async def run_asset_image_job_core(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    job_id: UUID,
    adapter: CangyuanImageAdapter | None = None,
    storage_loader: Callable[[AsyncSession], Awaitable[OssStorage]] = load_storage,
    downloader: Callable[[str], Awaitable[bytes]] = download_public_media,
    poll_interval_seconds: float | None = None,
    max_wait_seconds: float | None = None,
    concurrency_semaphore: asyncio.Semaphore | None = None,
    grid_planner_model_override: tuple[Any, str] | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    """
    沧元资产生图核心状态机：
    - 并发信号量限流（默认 4 并发），排队阶段不占用租约与心跳
    - 租约抢占 + 心跳续约
    - 异步提交后立即落库 provider_task_id，重启恢复直接续查不重复扣费
    - 成功转存 OSS 后结算冻结积分；明确拒绝/失败释放积分；状态不明标记 review 保留冻结
    """
    sem = concurrency_semaphore or _get_image_semaphore(getattr(settings, "image_concurrency", 4))
    async with sem:
        await _execute_asset_image_under_slot(
            sessions=sessions,
            redis=redis,
            settings=settings,
            job_id=job_id,
            adapter=adapter,
            storage_loader=storage_loader,
            downloader=downloader,
            poll_interval_seconds=poll_interval_seconds,
            max_wait_seconds=max_wait_seconds,
            grid_planner_model_override=grid_planner_model_override,
            http_client=http_client,
        )

async def _execute_asset_image_under_slot(
    *,
    sessions: async_sessionmaker[AsyncSession],
    redis: Any,
    settings: Any,
    job_id: UUID,
    adapter: CangyuanImageAdapter | None = None,
    storage_loader: Callable[[AsyncSession], Awaitable[OssStorage]] = load_storage,
    downloader: Callable[[str], Awaitable[bytes]] = download_public_media,
    poll_interval_seconds: float | None = None,
    max_wait_seconds: float | None = None,
    grid_planner_model_override: tuple[Any, str] | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    claimed = await claim_job_lease(sessions, job_id)
    if claimed is None:
        return
    job, lease_token = claimed
    await publish_job_event(redis, settings, job)

    heartbeat = asyncio.create_task(heartbeat_job_lease(sessions, job_id, lease_token))
    client_adapter = adapter or CangyuanImageAdapter(http_client=http_client)
    if downloader is download_public_media and http_client is not None:
        downloader = partial(download_public_media, http_client=http_client)
    payload_in = dict(job.input_payload or {})
    is_canvas = job.job_type == "canvas_image"
    is_api = job.job_type == "api_image"
    is_clip_grid = (not is_canvas) and (not is_api) and payload_in.get("action") == "clip_storyboard_grid"
    is_scene_views = (not is_canvas) and (not is_api) and payload_in.get("action") == "scene_views_2x2"
    clip_id = UUID(str(job.target_id or payload_in["clipId"])) if is_clip_grid else None
    asset_id = (
        None
        if (is_canvas or is_api or is_clip_grid)
        else UUID(str(job.target_id or payload_in["assetId"]))
    )
    canvas_node_id = str(job.target_id or payload_in.get("nodeId") or "") if is_canvas else ""
    api_key_name = str(payload_in.get("apiKeyName") or "").strip() if is_api else ""
    clip_index = int(payload_in.get("clipIndex") or 1)
    episode_number = int(payload_in.get("episodeNumber") or 1)
    grid_layout = str(payload_in.get("gridLayout") or "")
    cell_mapping: list[dict[str, Any]] = list(payload_in.get("cellMapping") or [])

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
        existing_task_id = job.provider_task_id
        if is_clip_grid and not existing_task_id and not str(payload_in.get("prompt") or "").strip():
            await set_progress(1, f"正在规划片段 {clip_index} 的分镜宫格布局...", 8)
            async with sessions() as read_db:
                db_clip = await read_db.scalar(
                    select(StoryboardClip).where(StoryboardClip.id == clip_id)
                )
                if db_clip is None:
                    raise MediaProviderError("clip_not_found", "关联片段不存在", rejected=True)
                project = await read_db.scalar(select(Project).where(Project.id == db_clip.project_id))
                if project is None:
                    raise MediaProviderError("project_not_found", "关联项目不存在", rejected=True)
                project_assets = list(
                    await read_db.scalars(
                        select(ProjectAsset).where(ProjectAsset.project_id == project.id)
                    )
                )
                if grid_planner_model_override is not None:
                    text_model, text_model_id = grid_planner_model_override
                else:
                    text_model, text_model_id = await resolve_text_model(read_db)

                proj_settings = dict(project.settings or {})
                ratio_for_plan = str(payload_in.get("ratio") or proj_settings.get("ratio") or "16:9")
                grid_model_row = await read_db.scalar(
                    select(AiModel).where(
                        AiModel.id == str(payload_in.get("modelId") or "gemini-nano-banana-2.1")
                    )
                )
                grid_max_refs = (
                    int((grid_model_row.capabilities or {}).get("maxReferenceImages") or 9)
                    if grid_model_row is not None
                    else 9
                )
                (
                    visual_style,
                    world_summary,
                    ref_assets_payload,
                    reference_visuals,
                    forbidden_names,
                ) = collect_clip_grid_planning_inputs(
                    project, db_clip, project_assets, max_count=grid_max_refs
                )
                clip_cuts = list(db_clip.cuts or [])
                clip_blocking = str(db_clip.blocking or "")
                clip_prompt_text = str(db_clip.prompt or "")
                clip_index = db_clip.clip_index

            plan_usage = RunUsage()
            async with acquire_llm_slot(redis, settings, text_model_id):
                planned = await plan_keyframe_grid(
                    text_model,
                    cuts=clip_cuts,
                    blocking=clip_blocking,
                    clip_prompt=clip_prompt_text,
                    ratio=ratio_for_plan,
                    visual_style=visual_style,
                    world_summary=world_summary,
                    reference_assets=ref_assets_payload,
                    forbidden_names=forbidden_names,
                    reference_visuals=reference_visuals,
                    usage=plan_usage,
                )
            grid_layout = planned.grid_layout
            cell_mapping = planned.cell_mapping
            payload_in = {
                **payload_in,
                "prompt": planned.image_prompt,
                "gridLayout": grid_layout,
                "cellMapping": cell_mapping,
            }
            async with sessions() as write_db:
                db_job_plan = await write_db.scalar(select(Job).where(Job.id == job_id))
                if db_job_plan is not None:
                    db_job_plan.input_payload = payload_in
                if plan_usage.input_tokens > 0 or plan_usage.output_tokens > 0:
                    try:
                        ledger = await charge_llm_usage(
                            write_db,
                            user_id=job.user_id,
                            model_id=text_model_id,
                            input_tokens=plan_usage.input_tokens,
                            cache_read_tokens=plan_usage.cache_read_tokens,
                            output_tokens=plan_usage.output_tokens,
                            job_id=job_id,
                            idempotency_key=f"llm_grid_plan:{job_id}",
                            reason=f"片段 {clip_index} 分镜宫格规划",
                        )
                        if db_job_plan is not None and ledger is not None:
                            db_job_plan.usage_summary = _merge_usage_summary(
                                db_job_plan.usage_summary, ledger.token_usage
                            )
                    except Exception:
                        logger.exception("clip_grid_llm_charge_failed", job_id=str(job_id))
                await write_db.commit()

        if is_scene_views and not existing_task_id and not str(payload_in.get("prompt") or "").strip():
            await set_progress(1, "正在准备场景四视角任务...", 8)
            async with sessions() as read_db:
                db_asset = await read_db.scalar(
                    select(ProjectAsset).where(ProjectAsset.id == asset_id)
                )
                if db_asset is None:
                    raise MediaProviderError("asset_not_found", "关联场景资产不存在", rejected=True)
                project = await read_db.scalar(select(Project).where(Project.id == db_asset.project_id))
                if project is None:
                    raise MediaProviderError("project_not_found", "关联项目不存在", rejected=True)
                img_model_row = await read_db.scalar(
                    select(AiModel).where(
                        AiModel.id == str(payload_in.get("modelId") or DEFAULT_SCENE_VIEWS_MODEL_ID)
                    )
                )
                supported_ratios = (
                    list((img_model_row.capabilities or {}).get("ratios") or [])
                    if img_model_row
                    else []
                )
                proj_settings = dict(project.settings or {})
                source_image_url = str(
                    payload_in.get("sourceImageUrl") or db_asset.image_url or ""
                ).strip()
                if not source_image_url.startswith(("http://", "https://")):
                    raise MediaProviderError(
                        "scene_main_image_required", "场景主图缺失，无法生成多视角", rejected=True
                    )
                fallback_ratio = str(payload_in.get("ratio") or proj_settings.get("ratio") or "16:9")
                recorded_ratio = _resolve_recorded_image_ratio(
                    db_asset, source_image_url, supported_ratios
                )

            if recorded_ratio:
                detected_ratio = recorded_ratio
            else:
                detected_ratio = fallback_ratio
                try:
                    main_bytes = await downloader(source_image_url)
                    detected_ratio, _, _ = await asyncio.to_thread(
                        detect_image_aspect_ratio,
                        main_bytes,
                        supported_ratios,
                        fallback=fallback_ratio,
                    )
                except Exception as ratio_exc:
                    logger.warning(
                        "scene_views_ratio_detect_fallback",
                        job_id=str(job_id),
                        exc_type=type(ratio_exc).__name__,
                        error=str(ratio_exc),
                    )

            payload_in = {
                **payload_in,
                "prompt": build_scene_views_2x2_prompt(),
                "ratio": detected_ratio,
                "sourceImageUrl": source_image_url,
                "referenceUrls": [source_image_url],
            }
            async with sessions() as write_db:
                db_job_plan = await write_db.scalar(select(Job).where(Job.id == job_id))
                if db_job_plan is not None:
                    db_job_plan.input_payload = payload_in
                await write_db.commit()

        async with sessions() as session:
            if is_canvas:
                if job.canvas_id is None or not canvas_node_id:
                    raise MediaProviderError(
                        "canvas_target_missing", "画布生图缺少关联画布或节点 ID", rejected=True
                    )
                model_id = str(payload_in.get("modelId") or "gpt-image-2")
                tier = str(payload_in.get("tier") or "1k")
                ratio = str(payload_in.get("ratio") or "16:9")
                prompt = str(payload_in.get("prompt") or "").strip()
            elif is_api:
                model_id = str(payload_in.get("modelId") or "gpt-image-2")
                tier = str(payload_in.get("tier") or "1k")
                ratio = str(payload_in.get("ratio") or "16:9")
                prompt = str(payload_in.get("prompt") or "").strip()
            elif is_clip_grid:
                if clip_id is None:
                    raise MediaProviderError("clip_not_found", "关联片段不存在", rejected=True)
                model_id = str(payload_in.get("modelId") or "gemini-nano-banana-2.1")
                tier = str(payload_in.get("tier") or "2k")
                ratio = str(payload_in.get("ratio") or "16:9")
                prompt = str(payload_in.get("prompt") or "").strip()
            else:
                asset = await session.scalar(select(ProjectAsset).where(ProjectAsset.id == asset_id))
                if asset is None:
                    raise MediaProviderError("asset_not_found", "关联资产不存在", rejected=True)
                default_model = DEFAULT_SCENE_VIEWS_MODEL_ID if is_scene_views else "gpt-image-2"
                default_tier = DEFAULT_SCENE_VIEWS_TIER if is_scene_views else "1k"
                model_id = str(payload_in.get("modelId") or default_model)
                tier = str(payload_in.get("tier") or default_tier)
                ratio = str(payload_in.get("ratio") or asset_aspect_ratio(asset.kind))
                prompt = str(payload_in.get("prompt") or asset.prompt or "").strip()
            if not prompt:
                raise MediaProviderError("prompt_missing", "提示词为空，无法生图", rejected=True)
            reference_urls = [
                str(u).strip() for u in (payload_in.get("referenceUrls") or []) if str(u).strip()
            ]

            model = await session.scalar(select(AiModel).where(AiModel.id == model_id))
            if model is None:
                raise MediaProviderError("model_not_found", f"图片模型 {model_id} 不存在", rejected=True)
            model_display_name = (model.display_name or "").strip() or model_id
            max_ref_images = int(model.capabilities.get("maxReferenceImages") or 9)
            if len(reference_urls) > max_ref_images:
                raise MediaProviderError(
                    "reference_images_exceed_limit",
                    (
                        f"{model.display_name} 最多支持 {max_ref_images} 张参考图，"
                        f"当前为 {len(reference_urls)} 张"
                    ),
                    rejected=True,
                )
            provider = await session.scalar(
                select(AiProvider)
                .options(undefer(AiProvider.api_key))
                .where(AiProvider.id == model.provider_id)
            )
            if provider is None or not provider.api_key.strip():
                raise MediaProviderError(
                    "provider_not_configured", "尚未配置沧元图片供应商 API Key", rejected=True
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
            effective_poll_interval = (
                resolve_provider_duration_seconds(
                    provider.configuration,
                    "pollIntervalMs",
                    default_seconds=5.0,
                    min_seconds=1.0,
                    max_seconds=60.0,
                )
                if poll_interval_seconds is None
                else max(0.0, poll_interval_seconds)
            )
            effective_max_wait = (
                resolve_provider_duration_seconds(
                    provider.configuration,
                    "maxPollMs",
                    default_seconds=600.0,
                    min_seconds=30.0,
                    max_seconds=3600.0,
                )
                if max_wait_seconds is None
                else max(0.0, max_wait_seconds)
            )
            image_protocol = str(model.configuration.get("protocol") or "gpt_image")
            poll_by_submit_endpoint = bool(model.configuration.get("pollBySubmitEndpoint"))
            req_payload, submit_endpoint = client_adapter.build_payload(
                upstream_model_id=model.upstream_model_id,
                prompt=prompt,
                tier=tier,
                ratio=ratio,
                quality=str(model.configuration.get("quality") or "high"),
                series=model.configuration.get("series"),
                reference_urls=reference_urls,
                protocol=image_protocol,
            )
            poll_endpoint = submit_endpoint if poll_by_submit_endpoint else "generations"
            existing_task_id = job.provider_task_id

        if not existing_task_id:
            submit_label = (
                f"正在提交生图任务（{model_display_name} · {tier.upper()} · "
                f"{ratio} · {len(reference_urls)} 张参考图）..."
                if reference_urls
                else f"正在提交生图任务（{model_display_name} · {tier.upper()} · {ratio}）..."
            )
            await set_progress(1, submit_label, 15)
            submit_result = await client_adapter.submit(
                base_url=provider_base_url,
                api_key=provider_api_key,
                auth_type=provider_auth_type,
                auth_header=provider_auth_header,
                endpoint=submit_endpoint,
                payload=req_payload,
                timeout_seconds=timeout_seconds,
            )
            if submit_result.status == "failed":
                raise MediaProviderError("provider_failed", submit_result.message, rejected=True)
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
                    "图片供应商未返回任务编号，请人工核对后再决定是否退款",
                    uncertain=True,
                )
            result = submit_result
        else:
            result = await client_adapter.query(
                base_url=provider_base_url,
                api_key=provider_api_key,
                auth_type=provider_auth_type,
                auth_header=provider_auth_header,
                endpoint=poll_endpoint,
                task_id=existing_task_id,
                timeout_seconds=timeout_seconds,
                preserve_endpoint=poll_by_submit_endpoint,
            )

        elapsed = 0.0
        transient_errors = 0
        poll_count = 0
        while result.status != "completed":
            if result.status == "failed":
                raise MediaProviderError("provider_failed", result.message, rejected=True)
            if not existing_task_id:
                raise MediaProviderError(
                    "submissionUnknown", "缺少供应商任务编号，转人工核对", uncertain=True
                )
            if elapsed >= effective_max_wait:
                raise MediaProviderError(
                    "poll_timeout", "图片生成轮询超时，待人工核对供应商结果", uncertain=True
                )

            poll_count += 1
            pct = min(75, 25 + poll_count * 6)
            await set_progress(2, "图片生成中，正在等待结果返回...", pct)
            if effective_poll_interval > 0:
                await asyncio.sleep(effective_poll_interval)
            elapsed += max(effective_poll_interval, 0.01)

            try:
                result = await client_adapter.query(
                    base_url=provider_base_url,
                    api_key=provider_api_key,
                    auth_type=provider_auth_type,
                    auth_header=provider_auth_header,
                    endpoint=poll_endpoint,
                    task_id=existing_task_id,
                    timeout_seconds=timeout_seconds,
                    preserve_endpoint=poll_by_submit_endpoint,
                )
                transient_errors = 0
            except MediaProviderError as poll_exc:
                if poll_exc.rejected:
                    raise
                transient_errors += 1
                if transient_errors >= 3:
                    raise MediaProviderError(
                        "poll_failed",
                        f"图片状态查询连续失败：{poll_exc.message}",
                        uncertain=True,
                    ) from None

        if not result.url:
            raise MediaProviderError("result_url_missing", "图片生成完成但未返回下载地址", uncertain=True)

        await set_progress(3, "正在裁切并保存多视角图..." if is_scene_views else "正在保存成图...", 85)
        scene_crop_detected = True
        cropped_views_payload: dict[str, dict[str, Any]] = {}
        try:
            image_bytes = await downloader(result.url)
            ext, mime_type = detect_image_format(image_bytes)
            key = (
                storage.make_api_temp_key(job.user_id, "images", f"{job.id}.{ext}")
                if is_api
                else storage.make_key(job.user_id, "images", f"{job.id}.{ext}")
            )
            await asyncio.to_thread(storage.put_bytes, key, image_bytes, mime_type)
            public_url = storage.public_url(key)
            if is_scene_views:
                crop_result = await asyncio.to_thread(crop_2x2_scene_views, image_bytes)
                scene_crop_detected = crop_result.detected
                if crop_result.detected:
                    async def _upload_tile(vk: str, tile: Any) -> tuple[str, dict[str, Any]]:
                        tile_key = storage.make_key(job.user_id, "images", f"{job.id}_{vk}.png")
                        await asyncio.to_thread(storage.put_bytes, tile_key, tile.png_bytes, "image/png")
                        return vk, {
                            "url": storage.public_url(tile_key),
                            "key": tile_key,
                            "width": tile.width,
                            "height": tile.height,
                        }

                    uploaded_tiles = await asyncio.gather(
                        *(_upload_tile(vk, tile) for vk, tile in crop_result.tiles.items())
                    )
                    cropped_views_payload = dict(uploaded_tiles)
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
                f"供应商已出图，但转存阿里云 OSS 失败：{format_exception_detail(transfer_exc)}",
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
                    CreditReservation.business_type == "image",
                    CreditReservation.business_id == job_id,
                )
            )
            if reservation is not None:
                settle_reason = (
                    f"画布生图完成结算（{tier.upper()}）"
                    if is_canvas
                    else (
                        f"API「{api_key_name}」生图完成结算（{tier.upper()}）"
                        if is_api and api_key_name
                        else (
                            f"API 生图完成结算（{tier.upper()}）"
                            if is_api
                            else (
                                f"片段 {clip_index} 分镜宫格完成结算（{tier.upper()}）"
                                if is_clip_grid
                                else (
                                    f"场景 2×2 多视角生图完成结算（{tier.upper()}）"
                                    if is_scene_views
                                    else f"资产生图完成结算（{tier.upper()}）"
                                )
                            )
                        )
                    )
                )
                await settle_media_credits(
                    session,
                    reservation_id=reservation.id,
                    reason=settle_reason,
                )
            grid_image_slot = 0
            if is_canvas and job.canvas_id is not None:
                await patch_canvas_node_media(
                    session,
                    canvas_id=job.canvas_id,
                    node_id=canvas_node_id,
                    media={
                        "url": public_url,
                        "key": key,
                        "name": f"{model_display_name}.{ext}",
                        "modelId": model_id,
                    },
                    job_id=job_id,
                )
            elif is_clip_grid and clip_id is not None:
                db_clip = await session.scalar(
                    select(StoryboardClip).where(StoryboardClip.id == clip_id)
                )
                if db_clip is not None:
                    existing_refs = [
                        dict(item) for item in (db_clip.references or []) if isinstance(item, dict)
                    ]
                    existing_grid_idx = next(
                        (
                            idx
                            for idx, item in enumerate(existing_refs)
                            if item.get("kind") == "storyboard_grid"
                            or str(item.get("assetId") or "").startswith("grid:")
                        ),
                        None,
                    )
                    existing_grid_ref = (
                        existing_refs[existing_grid_idx] if existing_grid_idx is not None else None
                    )
                    prev_plan = (
                        dict(db_clip.grid_plan) if isinstance(db_clip.grid_plan, dict) else {}
                    )
                    layout_key = (
                        grid_layout
                        or str(prev_plan.get("gridLayout") or "").strip()
                        or (
                            str(existing_grid_ref.get("gridLayout") or "").strip()
                            if existing_grid_ref
                            else ""
                        )
                    )
                    if not cell_mapping:
                        raw_plan_map = prev_plan.get("cellMapping")
                        if isinstance(raw_plan_map, list) and raw_plan_map:
                            cell_mapping = list(raw_plan_map)
                        elif existing_grid_ref and isinstance(
                            existing_grid_ref.get("cellMapping"), list
                        ):
                            cell_mapping = list(existing_grid_ref["cellMapping"])
                    if not layout_key or not cell_mapping:
                        (_, _, fallback_layout), _, fallback_mapping = allocate_cut_cells(
                            list(db_clip.cuts or [])
                        )
                        if not layout_key:
                            layout_key = fallback_layout
                        if not cell_mapping:
                            cell_mapping = fallback_mapping

                    layout_label = GRID_LAYOUT_LABELS.get(layout_key, layout_key.replace("x", "×"))
                    grid_history = append_storyboard_grid_history(
                        existing_grid_ref,
                        url=public_url,
                        key=key,
                        job_id=job_id,
                        model_id=model_id,
                        tier=tier,
                        ratio=ratio,
                    )
                    grid_ref_entry: dict[str, Any] = {
                        "index": 1,
                        "assetId": f"grid:{db_clip.id}",
                        "name": f"分镜宫格（{layout_label}）",
                        "kind": "storyboard_grid",
                        "mediaKind": "image",
                        "mediaUrl": public_url,
                        "mediaKey": key,
                        "prompt": prompt,
                        "modelId": model_id,
                        "tier": tier,
                        "ratio": ratio,
                        "jobId": str(job_id),
                        "imageHistory": grid_history,
                        "gridLayout": layout_key,
                        "cellMapping": cell_mapping,
                    }
                    if existing_grid_idx is not None:
                        existing_refs[existing_grid_idx] = grid_ref_entry
                    else:
                        existing_refs.append(grid_ref_entry)
                    reindexed_refs: list[dict[str, Any]] = []
                    img_slot = 0
                    for pos, item in enumerate(existing_refs, 1):
                        item["index"] = pos
                        media_kind = str(item.get("mediaKind") or "").strip().lower()
                        raw_kind = str(item.get("kind") or "").strip().lower()
                        is_image_ref = media_kind not in ("video", "audio") and raw_kind not in (
                            "video",
                            "audio",
                        )
                        if is_image_ref:
                            img_slot += 1
                        if item.get("kind") == "storyboard_grid" or str(
                            item.get("assetId") or ""
                        ).startswith("grid:"):
                            grid_image_slot = img_slot
                        reindexed_refs.append(item)
                    db_clip.references = reindexed_refs
                    db_clip.grid_plan = {
                        **prev_plan,
                        "prompt": prompt,
                        "gridLayout": layout_key,
                        "cellMapping": cell_mapping,
                        "ratio": ratio,
                        "modelId": model_id,
                        "tier": tier,
                    }
                    if grid_image_slot > 0:
                        db_clip.prompt = upsert_storyboard_grid_prompt(
                            db_clip.prompt or "",
                            slot_index=grid_image_slot,
                            grid_layout=layout_key,
                            cell_mapping=cell_mapping,
                        )
            elif is_scene_views and asset_id is not None:
                db_asset = await session.scalar(
                    select(ProjectAsset).where(ProjectAsset.id == asset_id).with_for_update()
                )
                if db_asset is not None:
                    src_url = str(
                        payload_in.get("sourceImageUrl") or db_asset.image_url or ""
                    ).strip()
                    now_iso = datetime.now(UTC).isoformat()
                    if scene_crop_detected and cropped_views_payload:
                        db_asset.scene_views = {
                            "sourceImageUrl": src_url,
                            "sheetImageUrl": public_url,
                            "sheetImageKey": key,
                            "modelId": model_id,
                            "tier": tier,
                            "ratio": ratio,
                            "status": "ready",
                            "warning": "",
                            "updatedAt": now_iso,
                            "views": cropped_views_payload,
                        }
                    else:
                        prev_sv = (
                            dict(db_asset.scene_views)
                            if isinstance(db_asset.scene_views, dict)
                            else {}
                        )
                        db_asset.scene_views = {
                            **prev_sv,
                            "sourceImageUrl": str(prev_sv.get("sourceImageUrl") or src_url),
                            "sheetImageUrl": public_url,
                            "sheetImageKey": key,
                            "modelId": model_id,
                            "tier": tier,
                            "ratio": ratio,
                            "status": "failed_crop",
                            "warning": "本次未成功生成 2×2 分屏，请重新生成",
                            "updatedAt": now_iso,
                        }
            elif asset_id is not None:
                db_asset = await session.scalar(select(ProjectAsset).where(ProjectAsset.id == asset_id))
                if db_asset is not None:
                    db_asset.image_key = key
                    db_asset.image_url = public_url
                    db_asset.image_model_id = model_id
                    db_asset.image_tier = tier
                    db_asset.image_status = "ready"
                    db_asset.last_job_id = job_id
                    append_asset_image_history(
                        db_asset,
                        url=public_url,
                        key=key,
                        source="ai",
                        job_id=job_id,
                        model_id=model_id,
                        tier=tier,
                        ratio=ratio,
                    )
            finished_now = datetime.now(UTC)
            db_job.status = "succeeded"
            db_job.progress = 100
            db_job.step_index = 4
            db_job.step_total = 4
            db_job.step_label = (
                "画布图片生成完成"
                if is_canvas
                else (
                    "API 图片生成完成"
                    if is_api
                    else (
                        f"片段 {clip_index} 分镜宫格图生成完成"
                        if is_clip_grid
                        else (
                            (
                                "场景多视角生成完成"
                                if scene_crop_detected
                                else "未检测到 2×2 分屏，请重新生成"
                            )
                            if is_scene_views
                            else "资产形象生成完成"
                        )
                    )
                )
            )
            if is_canvas:
                db_job.result_payload = {
                    "canvasId": str(job.canvas_id) if job.canvas_id else None,
                    "nodeId": canvas_node_id,
                    "imageUrl": public_url,
                    "imageKey": key,
                    "modelId": model_id,
                    "mediaName": f"{model_display_name}.{ext}",
                    "tier": tier,
                    "ratio": ratio,
                }
            elif is_api:
                retention_hours = max(1, int(getattr(settings, "api_media_retention_hours", 24) or 24))
                expires_at = finished_now + timedelta(hours=retention_hours)
                db_job.media_expires_at = expires_at
                db_job.result_payload = {
                    "imageUrl": public_url,
                    "imageKey": key,
                    "modelId": model_id,
                    "tier": tier,
                    "ratio": ratio,
                    "expiresAt": expires_at.isoformat(),
                }
            elif is_clip_grid:
                db_job.result_payload = {
                    "projectId": str(job.project_id) if job.project_id else None,
                    "episodeNumber": episode_number,
                    "clipId": str(clip_id),
                    "imageUrl": public_url,
                    "imageKey": key,
                    "modelId": model_id,
                    "tier": tier,
                    "ratio": ratio,
                    "gridLayout": grid_layout or "3x3",
                    "cellMapping": cell_mapping,
                    "slotIndex": grid_image_slot,
                }
            elif is_scene_views:
                db_job.result_payload = {
                    "projectId": str(job.project_id) if job.project_id else None,
                    "assetId": str(asset_id),
                    "action": "scene_views_2x2",
                    "cropDetected": scene_crop_detected,
                    "warning": "" if scene_crop_detected else "本次未成功生成 2×2 分屏，请重新生成",
                    "imageUrl": public_url,
                    "imageKey": key,
                    "modelId": model_id,
                    "tier": tier,
                    "ratio": ratio,
                    "views": cropped_views_payload,
                }
            else:
                db_job.result_payload = {
                    "projectId": str(job.project_id) if job.project_id else None,
                    "assetId": str(asset_id),
                    "imageUrl": public_url,
                    "imageKey": key,
                    "modelId": model_id,
                    "tier": tier,
                    "ratio": ratio,
                }
            db_job.finished_at = finished_now
            db_job.lease_token = None
            await session.commit()
            await session.refresh(db_job)
            await publish_job_event(redis, settings, db_job)

    except Exception as exc:
        is_uncertain = isinstance(exc, MediaProviderError) and exc.uncertain
        code = exc.code if isinstance(exc, (AppError, MediaProviderError)) else type(exc).__name__
        message = (
            exc.message
            if isinstance(exc, (AppError, MediaProviderError))
            else (
                str(exc)[:1000]
                or ("画布生图失败" if is_canvas else ("API 生图失败" if is_api else "资产生图失败"))
            )
        )
        logger.warning(
            "asset_image_job_failed",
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
                    CreditReservation.business_type == "image",
                    CreditReservation.business_id == job_id,
                )
            )
            if reservation is not None and not is_uncertain and reservation.status == "frozen":
                release_reason = (
                    "画布生图失败，已退还冻结积分"
                    if is_canvas
                    else (
                        f"API「{api_key_name}」生图失败，已退还冻结积分"
                        if is_api and api_key_name
                        else (
                            "API 生图失败，已退还冻结积分"
                            if is_api
                            else (
                                "片段分镜宫格失败，已退还冻结积分"
                                if is_clip_grid
                                else "资产生图失败，已退还冻结积分"
                            )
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
            elif asset_id is not None and not is_scene_views:
                db_asset = await session.scalar(select(ProjectAsset).where(ProjectAsset.id == asset_id))
                if db_asset is not None:
                    db_asset.image_status = "ready" if db_asset.image_url else "failed"
                    db_asset.last_job_id = job_id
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

from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends, Header, Query
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
from pydantic_ai.usage import RunUsage
from sqlalchemy import asc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.auth.deps import get_current_user
from app.modules.auth.models import User
from app.modules.canvas.generation import resolve_canvas_generation_inputs
from app.modules.canvas.models import Canvas
from app.modules.canvas.schemas import (
    CanvasCreateRequest,
    CanvasDetailOut,
    CanvasDirectorStageOut,
    CanvasDirectorStageRequest,
    CanvasGenerateRequest,
    CanvasJobAcceptedOut,
    CanvasListOut,
    CanvasUpdateRequest,
    StudioCanvasImportOut,
    StudioCanvasImportPreviewOut,
    StudioCanvasImportRequest,
    StudioImportTargetCanvasOut,
    UserAssetCreateRequest,
    UserAssetListOut,
    UserAssetOut,
)
from app.modules.canvas.service import (
    archive_canvas,
    create_canvas,
    create_user_asset,
    delete_user_asset,
    get_user_canvas,
    list_canvas_active_jobs,
    list_episode_linked_canvases,
    list_user_assets,
    list_user_canvases,
    resolve_canvas_source_project_names,
    serialize_canvas_detail,
    serialize_canvas_summary,
    update_canvas,
)
from app.modules.canvas.studio_import import (
    ImportAssetSpec,
    ImportClipSpec,
    StudioImportSourceData,
    build_or_merge_studio_import_graph,
    extract_imported_clip_ids,
)
from app.modules.catalog.models import AiModel, AiProvider
from app.modules.catalog.service import quote_image_price, quote_video_price
from app.modules.catalog.validation import (
    check_video_ref_limits,
    validate_image_model_and_infra,
    validate_video_model_and_infra,
)
from app.modules.credits.service import (
    assert_llm_balance_positive,
    charge_llm_usage,
    freeze_media_credits,
)
from app.modules.jobs.dispatch import (
    enqueue_asset_image_job,
    enqueue_clip_video_job,
    enqueue_llm_job,
)
from app.modules.jobs.models import Job
from app.modules.jobs.schemas import JobOut
from app.modules.jobs.service import (
    ACTIVE_JOB_STATUSES,
    create_job_with_status,
    find_job_by_idempotency_key,
)
from app.modules.llm_engine.director_stage_gen import generate_director_stage
from app.modules.llm_engine.provider import model_matches_scope, resolve_text_model
from app.modules.studio.models import Episode, ProjectAsset, StoryboardClip
from app.modules.studio.service import get_owned_project

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/canvases", tags=["canvases"])
assets_router = APIRouter(prefix="/assets", tags=["assets"])


@router.get("", response_model=ApiResponse[CanvasListOut])
async def list_canvases(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CanvasListOut]:
    canvases = await list_user_canvases(session, user_id=user.id)
    project_names = await resolve_canvas_source_project_names(session, canvases)
    return ApiResponse(
        data=CanvasListOut(
            items=[
                serialize_canvas_summary(
                    c,
                    source_project_name=(
                        project_names.get(c.source_project_id) if c.source_project_id else None
                    ),
                )
                for c in canvases
            ]
        )
    )


@router.post("", response_model=ApiResponse[CanvasDetailOut], status_code=201)
async def create_canvas_endpoint(
    body: CanvasCreateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CanvasDetailOut]:
    canvas = await create_canvas(session, user_id=user.id, body=body)
    await session.commit()
    await session.refresh(canvas)
    return ApiResponse(data=serialize_canvas_detail(canvas, []))


@router.get("/studio-import/preview", response_model=ApiResponse[StudioCanvasImportPreviewOut])
async def preview_studio_import_endpoint(
    project_id: UUID = Query(alias="projectId"),
    episode_number: int = Query(alias="episodeNumber", ge=1),
    clip_id: UUID | None = Query(default=None, alias="clipId"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[StudioCanvasImportPreviewOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    episode = await session.scalar(
        select(Episode).where(Episode.project_id == project.id, Episode.number == episode_number)
    )
    if episode is None:
        raise AppError(404, "episode_not_found", f"第 {episode_number} 集不存在")

    clips = list(
        await session.scalars(
            select(StoryboardClip)
            .where(StoryboardClip.episode_id == episode.id)
            .order_by(asc(StoryboardClip.clip_index), asc(StoryboardClip.id))
        )
    )
    if clip_id is not None:
        target_clips = [c for c in clips if c.id == clip_id]
        if not target_clips:
            raise AppError(404, "clip_not_found", "片段不存在")
    else:
        target_clips = clips

    linked = await list_episode_linked_canvases(
        session,
        user_id=user.id,
        project_id=project.id,
        episode_number=episode_number,
    )
    default_name = f"《{project.name}》· 第 {episode_number} 集"[:120]
    ep_title = episode.title.strip() or f"第 {episode_number} 集"
    return ApiResponse(
        data=StudioCanvasImportPreviewOut(
            project_id=project.id,
            project_name=project.name,
            episode_number=episode_number,
            episode_title=ep_title,
            total_clips=len(target_clips),
            target_clip_ids=[str(c.id) for c in target_clips],
            default_canvas_name=default_name,
            existing_canvases=[
                StudioImportTargetCanvasOut(
                    id=c.id,
                    name=c.name,
                    node_count=c.node_count,
                    updated_at=c.updated_at,
                    imported_clip_ids=extract_imported_clip_ids(c.graph_data),
                )
                for c in linked
            ],
        )
    )


@router.post("/studio-import", response_model=ApiResponse[StudioCanvasImportOut])
async def import_studio_to_canvas_endpoint(
    body: StudioCanvasImportRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[StudioCanvasImportOut]:
    project = await get_owned_project(session, project_id=body.project_id, user_id=user.id)
    episode = await session.scalar(
        select(Episode).where(
            Episode.project_id == project.id, Episode.number == body.episode_number
        )
    )
    if episode is None:
        raise AppError(404, "episode_not_found", f"第 {body.episode_number} 集不存在")

    clips = list(
        await session.scalars(
            select(StoryboardClip)
            .where(StoryboardClip.episode_id == episode.id)
            .order_by(asc(StoryboardClip.clip_index), asc(StoryboardClip.id))
        )
    )
    if body.scope == "clip":
        if body.clip_id is None:
            raise AppError(400, "clip_id_required", "单片段导入必须指定片段 ID")
        target_clips = [c for c in clips if c.id == body.clip_id]
        if not target_clips:
            raise AppError(404, "clip_not_found", "片段不存在")
    else:
        if not clips:
            raise AppError(400, "episode_clips_empty", "当前分集暂无分镜片段可导入")
        target_clips = clips

    asset_rows = list(
        await session.scalars(
            select(ProjectAsset).where(ProjectAsset.project_id == project.id)
        )
    )
    settings_dict = dict(project.settings or {})

    source_data = StudioImportSourceData(
        project_id=str(project.id),
        project_name=project.name,
        project_ratio=str(settings_dict.get("ratio") or "9:16"),
        default_image_model_id=(
            str(settings_dict.get("imageModelId")).strip()
            if settings_dict.get("imageModelId")
            else None
        ),
        default_image_tier=(
            str(settings_dict.get("imageTier")).strip()
            if settings_dict.get("imageTier")
            else None
        ),
        default_video_model_id=(
            str(settings_dict.get("videoModelId")).strip()
            if settings_dict.get("videoModelId")
            else None
        ),
        episode_number=body.episode_number,
        assets_by_id={
            str(a.id): ImportAssetSpec(
                id=str(a.id),
                kind=a.kind,
                name=a.name,
                prompt=a.prompt,
                variant_label=a.variant_label or "",
                parent_asset_id=str(a.parent_asset_id) if a.parent_asset_id else None,
                image_url=a.image_url,
                image_key=a.image_key,
                image_model_id=a.image_model_id,
                image_tier=a.image_tier,
                image_history=list(a.image_history or []),
                scene_views=dict(a.scene_views) if isinstance(a.scene_views, dict) else None,
            )
            for a in asset_rows
        },
        clips=[
            ImportClipSpec(
                id=str(c.id),
                clip_index=c.clip_index,
                duration_seconds=c.duration_seconds,
                prompt=c.prompt,
                references=list(c.references or []),
                video_url=c.video_url,
                video_key=c.video_key,
                video_model_id=c.video_model_id,
                video_history=list(c.video_history or []),
            )
            for c in target_clips
        ],
    )

    created_canvas = False
    canvas: Canvas | None = None
    if body.target_mode == "existing":
        if body.target_canvas_id is not None:
            canvas = await get_user_canvas(
                session, canvas_id=body.target_canvas_id, user_id=user.id, for_update=True
            )
        else:
            linked = await list_episode_linked_canvases(
                session,
                user_id=user.id,
                project_id=project.id,
                episode_number=body.episode_number,
            )
            if linked:
                canvas = await get_user_canvas(
                    session, canvas_id=linked[0].id, user_id=user.id, for_update=True
                )

    if canvas is None:
        created_canvas = True
        canvas_name = (
            (body.canvas_name or "").strip() or f"《{project.name}》· 第 {body.episode_number} 集"
        )[:120]
        canvas = Canvas(
            user_id=user.id,
            name=canvas_name,
            description=f"来自短剧《{project.name}》第 {body.episode_number} 集分镜",
            source_project_id=project.id,
            source_episode_number=body.episode_number,
            status="active",
            schema_version=1,
            version=1,
            node_count=0,
            graph_data={"nodes": [], "edges": []},
        )
        session.add(canvas)
        await session.flush()

    existing_clip_action = "skip" if body.scope == "episode" else body.existing_clip_action
    plan = build_or_merge_studio_import_graph(
        existing_graph=canvas.graph_data,
        source=source_data,
        existing_clip_action=existing_clip_action,
    )
    canvas.graph_data = plan.graph_data
    canvas.node_count = plan.node_count
    if not created_canvas:
        canvas.version += 1
        if canvas.source_project_id is None:
            canvas.source_project_id = project.id
        if canvas.source_episode_number is None:
            canvas.source_episode_number = body.episode_number
    if not canvas.cover_url and plan.suggested_cover_url:
        canvas.cover_url = plan.suggested_cover_url
        canvas.cover_key = plan.suggested_cover_key

    await session.commit()
    await session.refresh(canvas)
    return ApiResponse(
        data=StudioCanvasImportOut(
            canvas=serialize_canvas_summary(canvas, source_project_name=project.name),
            created_canvas=created_canvas,
            added_clips=plan.added_clips,
            updated_clips=plan.updated_clips,
            skipped_clips=plan.skipped_clips,
            added_assets=plan.added_assets,
            merged_asset_histories=plan.merged_asset_histories,
        )
    )


@router.get("/{canvas_id}", response_model=ApiResponse[CanvasDetailOut])
async def get_canvas_endpoint(
    canvas_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CanvasDetailOut]:
    canvas = await get_user_canvas(session, canvas_id=canvas_id, user_id=user.id)
    active_jobs = await list_canvas_active_jobs(session, canvas_id=canvas.id, user_id=user.id)
    project_names = await resolve_canvas_source_project_names(session, [canvas])
    return ApiResponse(
        data=serialize_canvas_detail(
            canvas,
            active_jobs,
            source_project_name=(
                project_names.get(canvas.source_project_id) if canvas.source_project_id else None
            ),
        )
    )


@router.patch("/{canvas_id}", response_model=ApiResponse[CanvasDetailOut])
async def update_canvas_endpoint(
    canvas_id: UUID,
    body: CanvasUpdateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CanvasDetailOut]:
    canvas = await update_canvas(session, canvas_id=canvas_id, user_id=user.id, body=body)
    await session.commit()
    await session.refresh(canvas)
    active_jobs = await list_canvas_active_jobs(session, canvas_id=canvas.id, user_id=user.id)
    project_names = await resolve_canvas_source_project_names(session, [canvas])
    return ApiResponse(
        data=serialize_canvas_detail(
            canvas,
            active_jobs,
            source_project_name=(
                project_names.get(canvas.source_project_id) if canvas.source_project_id else None
            ),
        )
    )


@router.delete("/{canvas_id}", response_model=ApiResponse[dict])
async def delete_canvas_endpoint(
    canvas_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    await archive_canvas(session, canvas_id=canvas_id, user_id=user.id)
    await session.commit()
    return ApiResponse(data={"id": str(canvas_id), "archived": True})


@router.post(
    "/{canvas_id}/nodes/{node_id}/generate",
    response_model=ApiResponse[CanvasJobAcceptedOut],
    status_code=202,
)
async def generate_canvas_node_endpoint(
    canvas_id: UUID,
    node_id: str,
    body: CanvasGenerateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CanvasJobAcceptedOut]:
    clean_node_id = node_id.strip()
    if not clean_node_id or len(clean_node_id) > 64:
        raise AppError(400, "invalid_node_id", "节点 ID 不合法")

    canvas = await get_user_canvas(
        session, canvas_id=canvas_id, user_id=user.id, for_update=True
    )

    idem_prefix = {"text": "canvas_txt", "image": "canvas_img", "video": "canvas_vid"}[body.kind]
    full_idem_key = f"{idem_prefix}:{user.id}:{idempotency_key}" if idempotency_key else None
    if full_idem_key:
        existing_job = await find_job_by_idempotency_key(
            session, user_id=user.id, idempotency_key=full_idem_key
        )
        if existing_job is not None and existing_job.canvas_id == canvas.id:
            return ApiResponse(
                data=CanvasJobAcceptedOut(
                    canvas_id=canvas.id,
                    node_id=existing_job.target_id or clean_node_id,
                    job=JobOut.model_validate(existing_job),
                )
            )

    existing_active = await session.scalar(
        select(Job.id).where(
            Job.canvas_id == canvas.id,
            Job.target_id == clean_node_id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if existing_active is not None:
        raise AppError(409, "canvas_node_in_progress", "该节点已有正在执行的生成任务，请等待完成")

    resolved = resolve_canvas_generation_inputs(body)

    if body.kind == "text":
        await assert_llm_balance_positive(session, user.id)
        stmt = (
            select(AiModel)
            .join(AiProvider, AiModel.provider_id == AiProvider.id)
            .where(AiModel.media_type == "text", AiModel.enabled.is_(True), AiProvider.enabled.is_(True))
        )
        if body.model_id:
            text_model = await session.scalar(stmt.where(AiModel.id == body.model_id))
            chosen_model_id = text_model.id if text_model is not None else body.model_id
        else:
            candidates = list(
                await session.scalars(stmt.order_by(AiModel.is_default.desc(), AiModel.sort, AiModel.id))
            )
            matched = next((m for m in candidates if model_matches_scope(m, "canvas")), None)
            text_model = matched or (candidates[0] if candidates else None)
            chosen_model_id = text_model.id if text_model is not None else None

        job, created = await create_job_with_status(
            session,
            user_id=user.id,
            project_id=None,
            canvas_id=canvas.id,
            job_type="canvas_text",
            target_id=clean_node_id,
            input_payload={
                "canvasId": str(canvas.id),
                "nodeId": clean_node_id,
                "modelId": chosen_model_id,
                "prompt": resolved.resolved_prompt,
                "rawPrompt": body.prompt,
                "currentText": body.current_text,
                "referenceTexts": resolved.reference_texts,
                "referenceImages": resolved.reference_images,
                "referenceVideos": resolved.reference_videos,
                "referenceAudios": resolved.reference_audios,
            },
            step_total=2,
            step_label="画布文本生成任务已排队",
            idempotency_key=full_idem_key,
        )
        if not created:
            return ApiResponse(
                data=CanvasJobAcceptedOut(
                    canvas_id=canvas.id,
                    node_id=job.target_id or clean_node_id,
                    job=JobOut.model_validate(job),
                )
            )
        await session.commit()
        await enqueue_llm_job(job.id)
        return ApiResponse(
            data=CanvasJobAcceptedOut(
                canvas_id=canvas.id, node_id=clean_node_id, job=JobOut.model_validate(job)
            )
        )

    if body.kind == "image":
        tier = body.tier or "1k"
        ratio = (body.ratio or "").strip() or "16:9"
        chosen_model_id = body.model_id
        if not chosen_model_id:
            default_img = await session.scalar(
                select(AiModel)
                .where(AiModel.media_type == "image", AiModel.enabled.is_(True))
                .order_by(AiModel.is_default.desc(), AiModel.sort, AiModel.id)
            )
            if default_img is None:
                raise AppError(503, "image_model_unavailable", "暂无可用的生图模型")
            chosen_model_id = default_img.id

        model = await validate_image_model_and_infra(
            session, model_id=chosen_model_id, tier=tier, ratio=ratio
        )
        max_ref_images = int(model.capabilities.get("maxReferenceImages") or 9)
        if len(resolved.reference_urls) > max_ref_images:
            raise AppError(
                400,
                "reference_images_exceed_limit",
                (
                    f"{model.display_name} 最多支持 {max_ref_images} 张参考图，"
                    f"当前连接了 {len(resolved.reference_urls)} 张"
                ),
            )
        amount, rate_snapshot = await quote_image_price(
            session,
            model_id=model.id,
            tier=tier,
            usage_multiplier=user.usage_multiplier,
        )
        job, created = await create_job_with_status(
            session,
            user_id=user.id,
            project_id=None,
            canvas_id=canvas.id,
            job_type="canvas_image",
            target_id=clean_node_id,
            input_payload={
                "canvasId": str(canvas.id),
                "nodeId": clean_node_id,
                "modelId": model.id,
                "tier": tier,
                "ratio": ratio,
                "prompt": resolved.resolved_prompt,
                "referenceUrls": resolved.reference_urls,
            },
            step_total=4,
            step_label="画布生图任务已排队",
            idempotency_key=full_idem_key,
        )
        if not created:
            return ApiResponse(
                data=CanvasJobAcceptedOut(
                    canvas_id=canvas.id,
                    node_id=job.target_id or clean_node_id,
                    job=JobOut.model_validate(job),
                )
            )
        await freeze_media_credits(
            session,
            user_id=user.id,
            business_type="image",
            business_id=job.id,
            model_id=model.id,
            amount=amount,
            rate_snapshot=rate_snapshot,
            reason=f"画布「{canvas.name}」生图（{tier.upper()}）",
        )
        await session.commit()
        await enqueue_asset_image_job(job.id)
        return ApiResponse(
            data=CanvasJobAcceptedOut(
                canvas_id=canvas.id, node_id=clean_node_id, job=JobOut.model_validate(job)
            )
        )

    # kind == "video"
    chosen_model_id = body.model_id
    if not chosen_model_id:
        default_vid = await session.scalar(
            select(AiModel)
            .where(AiModel.media_type == "video", AiModel.enabled.is_(True))
            .order_by(AiModel.is_default.desc(), AiModel.sort, AiModel.id)
        )
        if default_vid is None:
            raise AppError(503, "video_model_unavailable", "暂无可用的生视频模型")
        chosen_model_id = default_vid.id

    resolution = (body.resolution or "").strip().lower() or "720p"
    ratio = (body.ratio or "").strip() or "16:9"
    model, limits = await validate_video_model_and_infra(
        session, model_id=chosen_model_id, resolution=resolution, ratio=ratio
    )
    min_duration = limits["minDuration"]
    max_duration = limits["maxDuration"]
    max_prompt_chars = limits["maxPromptChars"]

    duration_seconds = body.duration_seconds if body.duration_seconds is not None else min_duration
    if duration_seconds < min_duration or duration_seconds > max_duration:
        raise AppError(
            400,
            "duration_out_of_range",
            (
                f"{model.display_name} 支持时长为 {min_duration}–{max_duration} 秒，"
                f"当前请求为 {duration_seconds} 秒"
            ),
        )
    if len(resolved.resolved_prompt) > max_prompt_chars:
        raise AppError(
            400,
            "prompt_exceeds_model_limit",
            (
                f"{model.display_name} 提示词上限为 {max_prompt_chars} 字，"
                f"当前为 {len(resolved.resolved_prompt)} 字"
            ),
        )
    limit_err = check_video_ref_limits(
        model_name=model.display_name,
        image_count=len(resolved.reference_urls),
        video_count=len(resolved.reference_video_urls),
        audio_count=len(resolved.reference_audio_urls),
        limits=limits,
    )
    if limit_err is not None:
        raise AppError(400, limit_err[0], limit_err[1])

    amount, rate_snapshot = await quote_video_price(
        session,
        model_id=model.id,
        rule_key=resolution,
        duration_seconds=duration_seconds,
        usage_multiplier=user.usage_multiplier,
    )
    job, created = await create_job_with_status(
        session,
        user_id=user.id,
        project_id=None,
        canvas_id=canvas.id,
        job_type="canvas_video",
        target_id=clean_node_id,
        input_payload={
            "canvasId": str(canvas.id),
            "nodeId": clean_node_id,
            "modelId": model.id,
            "resolution": resolution,
            "ratio": ratio,
            "durationSeconds": duration_seconds,
            "prompt": resolved.resolved_prompt,
            "referenceUrls": resolved.reference_urls,
            "referenceVideoUrls": resolved.reference_video_urls,
            "referenceAudioUrls": resolved.reference_audio_urls,
        },
        step_total=4,
        step_label="画布生视频任务已排队",
        idempotency_key=full_idem_key,
    )
    if not created:
        return ApiResponse(
            data=CanvasJobAcceptedOut(
                canvas_id=canvas.id,
                node_id=job.target_id or clean_node_id,
                job=JobOut.model_validate(job),
            )
        )
    await freeze_media_credits(
        session,
        user_id=user.id,
        business_type="video",
        business_id=job.id,
        model_id=model.id,
        amount=amount,
        rate_snapshot=rate_snapshot,
        reason=f"画布「{canvas.name}」视频生成（{duration_seconds}s）",
    )
    await session.commit()
    await enqueue_clip_video_job(job.id)
    return ApiResponse(
        data=CanvasJobAcceptedOut(
            canvas_id=canvas.id, node_id=clean_node_id, job=JobOut.model_validate(job)
        )
    )


@router.post(
    "/{canvas_id}/nodes/{node_id}/director-stage",
    response_model=ApiResponse[CanvasDirectorStageOut],
)
async def generate_director_stage_endpoint(
    canvas_id: UUID,
    node_id: str,
    body: CanvasDirectorStageRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CanvasDirectorStageOut]:
    clean_node_id = node_id.strip()
    if not clean_node_id or len(clean_node_id) > 64:
        raise AppError(400, "invalid_node_id", "节点 ID 不合法")

    canvas = await get_user_canvas(session, canvas_id=canvas_id, user_id=user.id)
    await assert_llm_balance_positive(session, user.id)
    model, resolved_model_id = await resolve_text_model(
        session, model_id=body.model_id, scope="canvas"
    )

    usage = RunUsage()
    try:
        generated = await generate_director_stage(
            model,
            prompt=body.prompt,
            mode=body.mode,
            current_scene=body.current_scene,
            reference_image_urls=body.reference_image_urls,
            usage=usage,
        )
    except (UnexpectedModelBehavior, ModelHTTPError, TimeoutError) as exc:
        logger.warning(
            "director_stage_llm_failed",
            canvas_id=str(canvas.id),
            node_id=clean_node_id,
            model_id=resolved_model_id,
            error=str(exc)[:300],
        )
        raise AppError(
            502,
            "director_stage_llm_failed",
            "AI 搭景暂时失败，请稍后重试或简化描述",
        ) from exc

    clean_idem = (idempotency_key or "").strip()[:80]
    ledger_idem_key = (
        f"director_stage:{user.id}:{clean_idem}"
        if clean_idem
        else f"director_stage:{uuid4().hex}"
    )
    ledger = await charge_llm_usage(
        session,
        user_id=user.id,
        model_id=resolved_model_id,
        job_id=None,
        input_tokens=usage.input_tokens or 0,
        cache_read_tokens=usage.cache_read_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        idempotency_key=ledger_idem_key,
        reason=f"画布「{canvas.name}」3D 导演台 AI 搭景",
    )
    await session.commit()
    return ApiResponse(
        data=CanvasDirectorStageOut(
            scene=generated.scene,
            summary=generated.summary,
            model_id=resolved_model_id,
            token_usage=ledger.token_usage if ledger is not None else None,
        )
    )


@assets_router.get("", response_model=ApiResponse[UserAssetListOut])
async def list_assets_endpoint(
    kind: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[UserAssetListOut]:
    assets = await list_user_assets(session, user_id=user.id, kind=kind)
    return ApiResponse(data=UserAssetListOut(items=[UserAssetOut.model_validate(a) for a in assets]))


@assets_router.post("", response_model=ApiResponse[UserAssetOut], status_code=201)
async def create_asset_endpoint(
    body: UserAssetCreateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[UserAssetOut]:
    asset = await create_user_asset(session, user_id=user.id, body=body)
    await session.commit()
    await session.refresh(asset)
    return ApiResponse(data=UserAssetOut.model_validate(asset))


@assets_router.delete("/{asset_id}", response_model=ApiResponse[dict])
async def delete_asset_endpoint(
    asset_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    await delete_user_asset(session, asset_id=asset_id, user_id=user.id)
    await session.commit()
    return ApiResponse(data={"id": str(asset_id), "deleted": True})

import hashlib
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header
from pydantic_ai import RunUsage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.auth.deps import get_current_user
from app.modules.auth.models import User
from app.modules.canvas.generation import find_removed_prompt_refs
from app.modules.catalog.service import (
    compute_video_price,
    get_video_price_rule,
    quote_image_price,
    quote_video_price,
)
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
    enqueue_episode_compose_job,
    enqueue_llm_job,
)
from app.modules.jobs.models import Job
from app.modules.jobs.schemas import JobOut
from app.modules.jobs.service import (
    ACTIVE_JOB_STATUSES,
    create_job,
    create_job_with_status,
    find_job_by_idempotency_key,
)
from app.modules.llm_engine.keyframe_grid_gen import plan_keyframe_grid
from app.modules.llm_engine.provider import resolve_text_model
from app.modules.storage.oss import load_storage
from app.modules.studio.models import Episode, ProjectAsset, StoryboardClip
from app.modules.studio.schemas import (
    BatchClipVideoAcceptedOut,
    BatchGenerateClipVideosRequest,
    BatchSkippedClipOut,
    ClipCreateRequest,
    ClipReorderRequest,
    ClipUpdateRequest,
    GenerateClipGridRequest,
    GenerateClipVideoRequest,
    GenerateNewClipRequest,
    GenerateStoryboardRequest,
    PlanClipGridOut,
    PlanClipGridRequest,
    ProjectJobAcceptedOut,
    RegenerateClipRequest,
    SelectMediaHistoryRequest,
    StoryboardClipOut,
)
from app.modules.studio.service import (
    collect_clip_grid_image_references,
    collect_clip_grid_planning_inputs,
    create_clip,
    delete_clip,
    delete_clip_video_history,
    get_owned_project,
    reorder_episode_clips,
    select_clip_video_history,
    update_clip,
)

from .common import (
    _assert_no_active_episode_board_or_compose_job,
    _resolve_clip_references,
    _serialize_single_clip,
)

router = APIRouter()


@router.post(
    "/{project_id}/episodes/{episode_number}/storyboard/generate",
    response_model=ApiResponse[ProjectJobAcceptedOut],
    status_code=202,
)
async def generate_episode_storyboard(
    project_id: UUID,
    episode_number: int,
    body: GenerateStoryboardRequest | None = None,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    await assert_llm_balance_positive(session, user.id)
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clean_idem = (idempotency_key or "").strip()
    full_idem_key = f"sb_ep:{user.id}:{clean_idem}" if clean_idem else None
    if full_idem_key:
        existing_job = await find_job_by_idempotency_key(
            session, user_id=user.id, idempotency_key=full_idem_key
        )
        if existing_job is not None and existing_job.project_id == project.id:
            return ApiResponse(
                data=ProjectJobAcceptedOut(
                    project_id=project.id, job=JobOut.model_validate(existing_job)
                )
            )
    ep = await session.scalar(
        select(Episode).where(Episode.project_id == project.id, Episode.number == episode_number)
    )
    if ep is None:
        raise AppError(404, "episode_not_found", f"第 {episode_number} 集不存在")
    await _assert_no_active_episode_board_or_compose_job(
        session, project_id=project.id, episode=ep
    )
    feedback = body.feedback.strip() if body else ""
    job, created = await create_job_with_status(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="storyboard_generate",
        target_id=str(episode_number),
        input_payload={
            "action": "episode",
            "episodeNumber": episode_number,
            **({"feedback": feedback} if feedback else {}),
        },
        step_total=3,
        step_label=f"第 {episode_number} 集分镜任务已排队",
        idempotency_key=full_idem_key,
    )
    if not created:
        return ApiResponse(
            data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job))
        )
    await session.commit()
    await enqueue_llm_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.post(
    "/{project_id}/clips/{clip_id}/regenerate",
    response_model=ApiResponse[ProjectJobAcceptedOut],
    status_code=202,
)
async def regenerate_episode_clip(
    project_id: UUID,
    clip_id: UUID,
    body: RegenerateClipRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    await assert_llm_balance_positive(session, user.id)
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clip = await session.scalar(
        select(StoryboardClip).where(
            StoryboardClip.id == clip_id, StoryboardClip.project_id == project.id
        )
    )
    if clip is None:
        raise AppError(404, "clip_not_found", "片段不存在")
    ep = await session.scalar(select(Episode).where(Episode.id == clip.episode_id))
    if ep is None:
        raise AppError(404, "episode_not_found", "所属分集不存在")
    await _assert_no_active_episode_board_or_compose_job(
        session, project_id=project.id, episode=ep
    )
    feedback = body.feedback.strip()
    job = await create_job(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="storyboard_generate",
        target_id=str(clip.id),
        input_payload={
            "action": "clip_regenerate",
            "episodeNumber": ep.number,
            "clipId": str(clip.id),
            "refreshReferences": body.refresh_references,
            **({"feedback": feedback} if feedback else {}),
        },
        step_total=2,
        step_label=f"片段 {clip.clip_index} 分镜重生成已排队",
    )
    await session.commit()
    await enqueue_llm_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.post(
    "/{project_id}/episodes/{episode_number}/clips/generate",
    response_model=ApiResponse[ProjectJobAcceptedOut],
    status_code=202,
)
async def generate_new_episode_clip(
    project_id: UUID,
    episode_number: int,
    body: GenerateNewClipRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    await assert_llm_balance_positive(session, user.id)
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    ep = await session.scalar(
        select(Episode).where(Episode.project_id == project.id, Episode.number == episode_number)
    )
    if ep is None:
        raise AppError(404, "episode_not_found", f"第 {episode_number} 集不存在")
    await _assert_no_active_episode_board_or_compose_job(
        session, project_id=project.id, episode=ep
    )
    cap = int((project.settings or {}).get("maxSegmentDuration") or 15)
    if body.duration_seconds > cap:
        raise AppError(
            400,
            "duration_exceeds_project_cap",
            f"当前项目单片段时长上限为 {cap} 秒，请将目标时长调整至 {cap} 秒以内",
        )
    feedback = body.feedback.strip()
    job = await create_job(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="storyboard_generate",
        target_id=str(episode_number),
        input_payload={
            "action": "clip_create",
            "episodeNumber": episode_number,
            "durationSeconds": body.duration_seconds,
            **(
                {"insertAfterClipId": str(body.insert_after_clip_id)}
                if body.insert_after_clip_id
                else {}
            ),
            **({"feedback": feedback} if feedback else {}),
        },
        step_total=2,
        step_label=f"第 {episode_number} 集新增片段任务已排队",
    )
    await session.commit()
    await enqueue_llm_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.post(
    "/{project_id}/episodes/{episode_number}/clips",
    response_model=ApiResponse[StoryboardClipOut],
    status_code=201,
)
async def add_episode_clip(
    project_id: UUID,
    episode_number: int,
    body: ClipCreateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[StoryboardClipOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clip = await create_clip(session, project=project, episode_number=episode_number, body=body)
    await session.commit()
    await session.refresh(clip)
    return ApiResponse(data=StoryboardClipOut.model_validate(clip))

@router.put(
    "/{project_id}/episodes/{episode_number}/clips/reorder",
    response_model=ApiResponse[list[StoryboardClipOut]],
)
async def reorder_clips(
    project_id: UUID,
    episode_number: int,
    body: ClipReorderRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[list[StoryboardClipOut]]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    ordered = await reorder_episode_clips(
        session, project=project, episode_number=episode_number, clip_ids=body.clip_ids
    )
    await session.commit()
    return ApiResponse(data=[StoryboardClipOut.model_validate(item) for item in ordered])

@router.patch("/{project_id}/clips/{clip_id}", response_model=ApiResponse[StoryboardClipOut])
async def edit_episode_clip(
    project_id: UUID,
    clip_id: UUID,
    body: ClipUpdateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[StoryboardClipOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clip = await update_clip(session, project=project, clip_id=clip_id, body=body)
    await session.commit()
    await session.refresh(clip)
    return ApiResponse(data=await _serialize_single_clip(session, clip))

@router.post(
    "/{project_id}/episodes/{episode_number}/clips/{clip_id}/history/select",
    response_model=ApiResponse[StoryboardClipOut],
)
async def select_episode_clip_history(
    project_id: UUID,
    episode_number: int,
    clip_id: UUID,
    body: SelectMediaHistoryRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[StoryboardClipOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clip = await select_clip_video_history(
        session,
        project=project,
        episode_number=episode_number,
        clip_id=clip_id,
        history_id=body.history_id,
    )
    await session.commit()
    await session.refresh(clip)
    return ApiResponse(data=await _serialize_single_clip(session, clip))

@router.delete(
    "/{project_id}/episodes/{episode_number}/clips/{clip_id}/history/{history_id}",
    response_model=ApiResponse[StoryboardClipOut],
)
async def remove_episode_clip_history(
    project_id: UUID,
    episode_number: int,
    clip_id: UUID,
    history_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[StoryboardClipOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clip = await delete_clip_video_history(
        session,
        project=project,
        episode_number=episode_number,
        clip_id=clip_id,
        history_id=history_id,
    )
    await session.commit()
    await session.refresh(clip)
    return ApiResponse(data=await _serialize_single_clip(session, clip))

@router.delete("/{project_id}/clips/{clip_id}", response_model=ApiResponse[dict])
async def remove_episode_clip(
    project_id: UUID,
    clip_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    await delete_clip(session, project=project, clip_id=clip_id)
    await session.commit()
    return ApiResponse(data={"deleted": True})

@router.post(
    "/{project_id}/episodes/{episode_number}/clips/batch-generate-video",
    response_model=ApiResponse[BatchClipVideoAcceptedOut],
    status_code=202,
)
async def batch_generate_clip_videos(
    project_id: UUID,
    episode_number: int,
    body: BatchGenerateClipVideosRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[BatchClipVideoAcceptedOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clean_idem = (idempotency_key or "").strip()
    batch_tag = (
        hashlib.sha256(f"{user.id}:{project.id}:{episode_number}:{clean_idem}".encode()).hexdigest()[
            :24
        ]
        if clean_idem
        else None
    )
    if batch_tag:
        existing_batch_jobs = list(
            await session.scalars(
                select(Job)
                .where(
                    Job.user_id == user.id,
                    Job.project_id == project.id,
                    Job.job_type == "clip_video",
                    Job.idempotency_key.like(f"bvid:{batch_tag}:%"),
                )
                .order_by(Job.created_at, Job.id)
            )
        )
        if existing_batch_jobs:
            replayed_duration = sum(
                int((j.input_payload or {}).get("durationSeconds") or 0)
                for j in existing_batch_jobs
            )
            return ApiResponse(
                data=BatchClipVideoAcceptedOut(
                    project_id=project.id,
                    episode_number=episode_number,
                    batch_id=f"idem-{batch_tag[:12]}",
                    accepted_count=len(existing_batch_jobs),
                    total_duration_seconds=replayed_duration,
                    total_frozen_credits=Decimal("0.0000"),
                    jobs=[JobOut.model_validate(j) for j in existing_batch_jobs],
                    skipped=[],
                )
            )
    episode = await session.scalar(
        select(Episode).where(Episode.project_id == project.id, Episode.number == episode_number)
    )
    if episode is None:
        raise AppError(404, "episode_not_found", f"第 {episode_number} 集不存在")
    await _assert_no_active_episode_board_or_compose_job(
        session, project_id=project.id, episode=episode
    )

    ratio = (body.ratio or "").strip() or str(project.settings.get("ratio") or "16:9")
    model, limits = await validate_video_model_and_infra(
        session, model_id=body.model_id, resolution=body.resolution, ratio=ratio
    )
    min_duration = limits["minDuration"]
    max_duration = limits["maxDuration"]
    max_prompt_chars = limits["maxPromptChars"]

    if body.duration_seconds is not None and (
        body.duration_seconds < min_duration or body.duration_seconds > max_duration
    ):
        raise AppError(
            400,
            "duration_exceeds_model_limit",
            (
                f"{model.display_name} 支持 {min_duration}–{max_duration} 秒，"
                f"当前指定时长为 {body.duration_seconds} 秒"
            ),
        )

    unique_ids = list(dict.fromkeys(body.clip_ids))
    rows = list(
        await session.scalars(
            select(StoryboardClip).where(
                StoryboardClip.project_id == project.id,
                StoryboardClip.episode_id == episode.id,
                StoryboardClip.id.in_(unique_ids),
            )
        )
    )
    clips_by_id = {row.id: row for row in rows}
    active_target_ids = set(
        await session.scalars(
            select(Job.target_id).where(
                Job.project_id == project.id,
                Job.job_type == "clip_video",
                Job.status.in_(ACTIVE_JOB_STATUSES),
                Job.target_id.is_not(None),
            )
        )
    )
    project_assets = list(
        await session.scalars(select(ProjectAsset).where(ProjectAsset.project_id == project.id))
    )
    by_uuid = {str(a.id): a for a in project_assets}
    by_code = {a.asset_code: a for a in project_assets}

    video_price_rule = await get_video_price_rule(
        session,
        model_id=model.id,
        rule_key=body.resolution,
    )

    eligible: list[tuple[StoryboardClip, list[str], list[str], list[str], Decimal, dict]] = []
    skipped: list[BatchSkippedClipOut] = []
    for cid in unique_ids:
        clip = clips_by_id.get(cid)
        if clip is None:
            skipped.append(BatchSkippedClipOut(clip_id=cid, reason="片段不存在"))
            continue
        if str(clip.id) in active_target_ids:
            skipped.append(
                BatchSkippedClipOut(clip_id=clip.id, clip_index=clip.clip_index, reason="正在生成视频中")
            )
            continue
        prompt_text = (clip.prompt or "").strip()
        if not prompt_text:
            skipped.append(
                BatchSkippedClipOut(clip_id=clip.id, clip_index=clip.clip_index, reason="缺少视频提示词")
            )
            continue
        removed_refs = find_removed_prompt_refs(prompt_text)
        if removed_refs:
            labels = "、".join(removed_refs[:3])
            skipped.append(
                BatchSkippedClipOut(
                    clip_id=clip.id,
                    clip_index=clip.clip_index,
                    reason=f"提示词包含已移除的引用（{labels}），请先清理后再生成",
                )
            )
            continue
        if len(prompt_text) > max_prompt_chars:
            skipped.append(
                BatchSkippedClipOut(
                    clip_id=clip.id,
                    clip_index=clip.clip_index,
                    reason=f"提示词 {len(prompt_text)} 字超过模型上限 {max_prompt_chars} 字",
                )
            )
            continue
        effective_duration = (
            body.duration_seconds
            if body.duration_seconds is not None
            else clip.duration_seconds
        )
        if effective_duration < min_duration or effective_duration > max_duration:
            skipped.append(
                BatchSkippedClipOut(
                    clip_id=clip.id,
                    clip_index=clip.clip_index,
                    reason=f"时长 {effective_duration}s 不在模型支持范围 {min_duration}–{max_duration}s",
                )
            )
            continue
        ref_images, ref_videos, ref_audios, missing_ref = _resolve_clip_references(
            clip, by_uuid=by_uuid, by_code=by_code
        )
        if missing_ref is not None:
            skipped.append(
                BatchSkippedClipOut(
                    clip_id=clip.id,
                    clip_index=clip.clip_index,
                    reason=f"参考素材「{missing_ref}」缺少公网媒体文件",
                )
            )
            continue
        limit_err = check_video_ref_limits(
            model_name=model.display_name,
            image_count=len(ref_images),
            video_count=len(ref_videos),
            audio_count=len(ref_audios),
            limits=limits,
        )
        if limit_err is not None:
            skipped.append(
                BatchSkippedClipOut(
                    clip_id=clip.id,
                    clip_index=clip.clip_index,
                    reason=limit_err[1],
                )
            )
            continue
        amount, rate_snapshot = compute_video_price(
            video_price_rule,
            duration_seconds=effective_duration,
            usage_multiplier=user.usage_multiplier,
        )
        eligible.append((clip, ref_images, ref_videos, ref_audios, amount, rate_snapshot))

    if not eligible:
        raise AppError(
            400,
            "no_eligible_clips",
            "所选片段当前均不可生成视频（可能正在生成、缺少参考素材或超出模型限制）",
        )

    total_cost = sum((item[4] for item in eligible), Decimal("0.0000")).quantize(Decimal("0.0001"))
    total_duration = sum(
        (body.duration_seconds if body.duration_seconds is not None else item[0].duration_seconds)
        for item in eligible
    )

    locked_user = await session.scalar(select(User).where(User.id == user.id).with_for_update())
    if locked_user is None:
        raise AppError(404, "user_not_found", "用户不存在")
    if locked_user.balance < total_cost:
        raise AppError(
            402,
            "insufficient_credits",
            (
                f"积分不足：本次共 {len(eligible)} 段（{total_duration}s）需预冻结 {total_cost} 积分，"
                f"当前可用 {locked_user.balance} 积分"
            ),
        )

    batch_id = f"idem-{batch_tag[:12]}" if batch_tag else uuid4().hex[:16]
    created_jobs: list[Job] = []
    newly_created_jobs: list[Job] = []
    for clip, ref_images, ref_videos, ref_audios, amount, rate_snapshot in eligible:
        effective_duration = (
            body.duration_seconds
            if body.duration_seconds is not None
            else clip.duration_seconds
        )
        if body.duration_seconds is not None:
            clip.duration_seconds = body.duration_seconds
        item_idem_key = f"bvid:{batch_tag}:{clip.id.hex[:12]}" if batch_tag else None
        job, created = await create_job_with_status(
            session,
            user_id=user.id,
            project_id=project.id,
            job_type="clip_video",
            target_id=str(clip.id),
            input_payload={
                "clipId": str(clip.id),
                "episodeNumber": episode.number,
                "batchId": batch_id,
                "modelId": model.id,
                "resolution": body.resolution,
                "ratio": ratio,
                "durationSeconds": effective_duration,
                "prompt": clip.prompt.strip(),
                "referenceUrls": ref_images,
                "referenceVideoUrls": ref_videos,
                "referenceAudioUrls": ref_audios,
            },
            step_total=4,
            step_label=f"片段 {clip.clip_index} 批量生视频已排队",
            idempotency_key=item_idem_key,
        )
        if not created:
            created_jobs.append(job)
            continue
        await freeze_media_credits(
            session,
            user_id=user.id,
            business_type="video",
            business_id=job.id,
            model_id=model.id,
            amount=amount,
            rate_snapshot=rate_snapshot,
            reason=f"批量片段 {clip.clip_index} 视频生成（{effective_duration}s）",
            locked_user=locked_user,
            skip_existing_check=True,
        )
        clip.video_status = "generating"
        clip.video_model_id = model.id
        clip.last_job_id = job.id
        created_jobs.append(job)
        newly_created_jobs.append(job)

    await session.commit()
    for job in newly_created_jobs:
        await enqueue_clip_video_job(job.id)

    return ApiResponse(
        data=BatchClipVideoAcceptedOut(
            project_id=project.id,
            episode_number=episode.number,
            batch_id=batch_id,
            accepted_count=len(created_jobs),
            total_duration_seconds=total_duration,
            total_frozen_credits=total_cost,
            jobs=[JobOut.model_validate(j) for j in created_jobs],
            skipped=skipped,
        )
    )

@router.post(
    "/{project_id}/clips/{clip_id}/generate-video",
    response_model=ApiResponse[ProjectJobAcceptedOut],
    status_code=202,
)
async def generate_clip_video(
    project_id: UUID,
    clip_id: UUID,
    body: GenerateClipVideoRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clip = await session.scalar(
        select(StoryboardClip).where(
            StoryboardClip.id == clip_id, StoryboardClip.project_id == project.id
        )
    )
    if clip is None:
        raise AppError(404, "clip_not_found", "片段不存在")
    prompt = (clip.prompt or "").strip()
    if not prompt:
        raise AppError(400, "prompt_missing", "片段提示词为空，无法生成视频")
    removed_refs = find_removed_prompt_refs(prompt)
    if removed_refs:
        labels = "、".join(removed_refs[:3])
        raise AppError(
            400,
            "prompt_has_removed_reference",
            f"提示词包含已移除的引用（{labels}），请先删除或重新 @ 引用素材后再生成",
        )

    full_idem_key = f"clip_vid:{user.id}:{idempotency_key}" if idempotency_key else None
    if full_idem_key:
        existing_job = await find_job_by_idempotency_key(
            session, user_id=user.id, idempotency_key=full_idem_key
        )
        if existing_job is not None and existing_job.project_id == project.id:
            return ApiResponse(
                data=ProjectJobAcceptedOut(
                    project_id=project.id, job=JobOut.model_validate(existing_job)
                )
            )

    existing_active = await session.scalar(
        select(Job.id).where(
            Job.project_id == project.id,
            Job.job_type == "clip_video",
            Job.target_id == str(clip.id),
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if existing_active is not None:
        raise AppError(
            409, "clip_video_in_progress", f"片段 {clip.clip_index} 正在生成视频中，请等待当前任务完成"
        )

    ratio = (body.ratio or "").strip() or str(project.settings.get("ratio") or "16:9")
    model, limits = await validate_video_model_and_infra(
        session, model_id=body.model_id, resolution=body.resolution, ratio=ratio
    )
    min_duration = limits["minDuration"]
    max_duration = limits["maxDuration"]
    max_prompt_chars = limits["maxPromptChars"]

    effective_duration = body.duration_seconds if body.duration_seconds is not None else clip.duration_seconds
    if len(prompt) > max_prompt_chars:
        raise AppError(
            400,
            "prompt_exceeds_model_limit",
            f"{model.display_name} 提示词上限为 {max_prompt_chars} 字，当前为 {len(prompt)} 字",
        )
    if effective_duration < min_duration or effective_duration > max_duration:
        raise AppError(
            400,
            "duration_exceeds_model_limit",
            (
                f"{model.display_name} 支持 {min_duration}–{max_duration} 秒，"
                f"当前片段为 {effective_duration} 秒，请切换模型或调整片段时长"
            ),
        )
    if body.duration_seconds is not None:
        clip.duration_seconds = body.duration_seconds

    project_assets = list(
        await session.scalars(select(ProjectAsset).where(ProjectAsset.project_id == project.id))
    )
    by_uuid = {str(a.id): a for a in project_assets}
    by_code = {a.asset_code: a for a in project_assets}
    ref_images, ref_videos, ref_audios, missing_ref = _resolve_clip_references(
        clip, by_uuid=by_uuid, by_code=by_code
    )
    if missing_ref is not None:
        raise AppError(
            400,
            "reference_image_missing",
            f"参考素材「{missing_ref}」尚未生成或上传公网媒体文件，请先完成生图或上传",
        )
    limit_err = check_video_ref_limits(
        model_name=model.display_name,
        image_count=len(ref_images),
        video_count=len(ref_videos),
        audio_count=len(ref_audios),
        limits=limits,
    )
    if limit_err is not None:
        raise AppError(400, limit_err[0], limit_err[1])
    amount, rate_snapshot = await quote_video_price(
        session,
        model_id=model.id,
        duration_seconds=clip.duration_seconds,
        rule_key=body.resolution,
        usage_multiplier=user.usage_multiplier,
    )
    job, created = await create_job_with_status(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="clip_video",
        target_id=str(clip.id),
        input_payload={
            "clipId": str(clip.id),
            "modelId": model.id,
            "resolution": body.resolution,
            "ratio": ratio,
            "durationSeconds": clip.duration_seconds,
            "prompt": prompt,
            "referenceUrls": ref_images,
            "referenceVideoUrls": ref_videos,
            "referenceAudioUrls": ref_audios,
        },
        step_total=4,
        step_label=f"片段 {clip.clip_index} 视频生成任务已排队",
        idempotency_key=full_idem_key,
    )
    if not created:
        return ApiResponse(
            data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job))
        )
    await freeze_media_credits(
        session,
        user_id=user.id,
        business_type="video",
        business_id=job.id,
        model_id=model.id,
        amount=amount,
        rate_snapshot=rate_snapshot,
        reason=f"片段 {clip.clip_index} 视频生成（{clip.duration_seconds}s）",
    )
    clip.video_status = "generating"
    clip.video_model_id = model.id
    clip.last_job_id = job.id
    await session.commit()
    await enqueue_clip_video_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.post(
    "/{project_id}/clips/{clip_id}/plan-storyboard-grid",
    response_model=ApiResponse[PlanClipGridOut],
)
async def plan_clip_storyboard_grid(
    project_id: UUID,
    clip_id: UUID,
    body: PlanClipGridRequest | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[PlanClipGridOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clip = await session.scalar(
        select(StoryboardClip).where(
            StoryboardClip.id == clip_id, StoryboardClip.project_id == project.id
        )
    )
    if clip is None:
        raise AppError(404, "clip_not_found", "片段不存在")
    if not (clip.cuts or (clip.prompt or "").strip()):
        raise AppError(400, "clip_empty", "片段缺少镜头与提示词，无法规划分镜宫格提示词")

    await assert_llm_balance_positive(session, user.id)
    text_model, text_model_id = await resolve_text_model(session)
    ratio = (
        (body.ratio if body else None) or ""
    ).strip() or str(project.settings.get("ratio") or "16:9")

    project_assets = list(
        await session.scalars(select(ProjectAsset).where(ProjectAsset.project_id == project.id))
    )
    grid_model_id = (body.model_id if body else None) or ""
    max_ref_images: int | None = None
    if grid_model_id.strip():
        from app.modules.catalog.models import AiModel

        img_model = await session.scalar(
            select(AiModel).where(AiModel.id == grid_model_id.strip(), AiModel.media_type == "image")
        )
        if img_model is not None:
            max_ref_images = int((img_model.capabilities or {}).get("maxReferenceImages") or 9)
    all_grid_refs = collect_clip_grid_image_references(clip, project_assets)
    (
        visual_style,
        world_summary,
        ref_assets_payload,
        reference_visuals,
        forbidden_names,
    ) = collect_clip_grid_planning_inputs(
        project, clip, project_assets, max_count=max_ref_images
    )

    usage = RunUsage()
    planned = await plan_keyframe_grid(
        text_model,
        cuts=list(clip.cuts or []),
        blocking=str(clip.blocking or ""),
        clip_prompt=str(clip.prompt or ""),
        ratio=ratio,
        visual_style=visual_style,
        world_summary=world_summary,
        reference_assets=ref_assets_payload,
        forbidden_names=forbidden_names,
        reference_visuals=reference_visuals,
        usage=usage,
    )

    await charge_llm_usage(
        session,
        user_id=user.id,
        model_id=text_model_id,
        job_id=None,
        input_tokens=usage.input_tokens or 0,
        cache_read_tokens=usage.cache_read_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        idempotency_key=f"plan_clip_grid:{uuid4().hex}",
        reason=f"片段 {clip.clip_index} 分镜宫格提示词规划",
    )

    prev_plan = dict(clip.grid_plan) if isinstance(clip.grid_plan, dict) else {}
    clip.grid_plan = {
        **prev_plan,
        "prompt": planned.image_prompt,
        "gridLayout": planned.grid_layout,
        "cellMapping": planned.cell_mapping,
        "ratio": ratio,
    }
    await session.commit()
    return ApiResponse(
        data=PlanClipGridOut(
            prompt=planned.image_prompt,
            grid_layout=planned.grid_layout,
            cell_mapping=planned.cell_mapping,
            ratio=ratio,
            used_reference_count=len(ref_assets_payload),
            total_reference_count=len(all_grid_refs),
        )
    )


@router.post(
    "/{project_id}/clips/{clip_id}/generate-storyboard-grid",
    response_model=ApiResponse[ProjectJobAcceptedOut],
    status_code=202,
)
async def generate_clip_storyboard_grid(
    project_id: UUID,
    clip_id: UUID,
    body: GenerateClipGridRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clip = await session.scalar(
        select(StoryboardClip).where(
            StoryboardClip.id == clip_id, StoryboardClip.project_id == project.id
        )
    )
    if clip is None:
        raise AppError(404, "clip_not_found", "片段不存在")
    custom_prompt = (body.prompt or "").strip()
    if not (clip.cuts or (clip.prompt or "").strip() or custom_prompt):
        raise AppError(400, "clip_empty", "片段缺少镜头与提示词，无法生成分镜宫格图")

    full_idem_key = f"clip_grid:{user.id}:{idempotency_key}" if idempotency_key else None
    if full_idem_key:
        existing_job = await find_job_by_idempotency_key(
            session, user_id=user.id, idempotency_key=full_idem_key
        )
        if existing_job is not None and existing_job.project_id == project.id:
            return ApiResponse(
                data=ProjectJobAcceptedOut(
                    project_id=project.id, job=JobOut.model_validate(existing_job)
                )
            )

    existing_active = await session.scalar(
        select(Job.id).where(
            Job.project_id == project.id,
            Job.target_id == str(clip.id),
            Job.job_type.in_(("asset_image", "clip_video")),
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if existing_active is not None:
        raise AppError(
            409,
            "clip_grid_in_progress",
            f"片段 {clip.clip_index} 正在生成宫格图或视频中，请等待当前任务完成",
        )

    await assert_llm_balance_positive(session, user.id)
    ratio = (body.ratio or "").strip() or str(project.settings.get("ratio") or "16:9")
    model = await validate_image_model_and_infra(
        session, model_id=body.model_id, tier=body.tier, ratio=ratio
    )
    max_ref_images = int(model.capabilities.get("maxReferenceImages") or 9)

    episode = await session.scalar(select(Episode).where(Episode.id == clip.episode_id))
    project_assets = list(
        await session.scalars(select(ProjectAsset).where(ProjectAsset.project_id == project.id))
    )
    grid_refs = collect_clip_grid_image_references(
        clip, project_assets, max_count=max_ref_images
    )
    ref_urls = [str(item["url"]) for item in grid_refs]

    prev_grid_plan = dict(clip.grid_plan) if isinstance(clip.grid_plan, dict) else {}
    existing_grid_ref = next(
        (
            r
            for r in (clip.references or [])
            if isinstance(r, dict)
            and (r.get("kind") == "storyboard_grid" or str(r.get("assetId") or "").startswith("grid:"))
        ),
        None,
    )
    resolved_layout = (
        (body.grid_layout or "").strip()
        or str(prev_grid_plan.get("gridLayout") or "").strip()
        or (str(existing_grid_ref.get("gridLayout") or "").strip() if existing_grid_ref else "")
        or None
    )
    resolved_cell_mapping = (
        body.cell_mapping
        or prev_grid_plan.get("cellMapping")
        or (existing_grid_ref.get("cellMapping") if existing_grid_ref else None)
    )
    if custom_prompt:
        clip.grid_plan = {
            **prev_grid_plan,
            "prompt": custom_prompt,
            **({"gridLayout": resolved_layout} if resolved_layout else {}),
            **({"cellMapping": resolved_cell_mapping} if resolved_cell_mapping else {}),
            "ratio": ratio,
            "modelId": model.id,
            "tier": body.tier,
        }

    amount, rate_snapshot = await quote_image_price(
        session,
        model_id=model.id,
        tier=body.tier,
        usage_multiplier=user.usage_multiplier,
    )
    job, created = await create_job_with_status(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="asset_image",
        target_id=str(clip.id),
        input_payload={
            "action": "clip_storyboard_grid",
            "clipId": str(clip.id),
            "episodeId": str(clip.episode_id),
            "episodeNumber": episode.number if episode is not None else 1,
            "clipIndex": clip.clip_index,
            "modelId": model.id,
            "tier": body.tier,
            "ratio": ratio,
            **({"prompt": custom_prompt} if custom_prompt else {}),
            **({"gridLayout": resolved_layout} if resolved_layout else {}),
            **({"cellMapping": resolved_cell_mapping} if resolved_cell_mapping else {}),
            **({"referenceUrls": ref_urls} if ref_urls else {}),
        },
        step_total=4,
        step_label=f"片段 {clip.clip_index} 分镜宫格任务已排队",
        idempotency_key=full_idem_key,
    )
    if not created:
        return ApiResponse(
            data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job))
        )
    await freeze_media_credits(
        session,
        user_id=user.id,
        business_type="image",
        business_id=job.id,
        model_id=model.id,
        amount=amount,
        rate_snapshot=rate_snapshot,
        reason=f"片段 {clip.clip_index} 分镜宫格图（{body.tier.upper()}）",
    )
    await session.commit()
    await enqueue_asset_image_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

@router.post(
    "/{project_id}/episodes/{episode_number}/compose",
    response_model=ApiResponse[ProjectJobAcceptedOut],
    status_code=202,
)
async def compose_project_episode(
    project_id: UUID,
    episode_number: int,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clean_idem = (idempotency_key or "").strip()
    full_idem_key = f"ep_cmp:{user.id}:{clean_idem}" if clean_idem else None
    if full_idem_key:
        existing_job = await find_job_by_idempotency_key(
            session, user_id=user.id, idempotency_key=full_idem_key
        )
        if existing_job is not None and existing_job.project_id == project.id:
            return ApiResponse(
                data=ProjectJobAcceptedOut(
                    project_id=project.id, job=JobOut.model_validate(existing_job)
                )
            )
    episode = await session.scalar(
        select(Episode).where(Episode.project_id == project.id, Episode.number == episode_number)
    )
    if episode is None:
        raise AppError(404, "episode_not_found", f"第 {episode_number} 集不存在")
    await _assert_no_active_episode_board_or_compose_job(
        session, project_id=project.id, episode=episode
    )

    clips = list(
        await session.scalars(
            select(StoryboardClip)
            .where(StoryboardClip.episode_id == episode.id)
            .order_by(StoryboardClip.clip_index)
        )
    )
    if not clips:
        raise AppError(400, "clips_required", "本集尚无分镜片段，无法合成")
    missing = [str(c.clip_index) for c in clips if not (c.video_key or c.video_url)]
    if missing:
        raise AppError(
            400,
            "clip_videos_incomplete",
            f"片段 {'、'.join(missing)} 尚未生成视频，请先完成全部片段生成后再合成本集",
        )

    await load_storage(session)

    # 本集 FFmpeg 合成免费（0 积分），直接入 media_broker 独立队列。
    job, created = await create_job_with_status(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="episode_compose",
        target_id=str(episode.id),
        input_payload={
            "episodeId": str(episode.id),
            "episodeNumber": episode.number,
            "clipCount": len(clips),
        },
        step_total=4,
        step_label=f"第 {episode.number} 集视频合成任务已排队",
        idempotency_key=full_idem_key,
    )
    if not created:
        return ApiResponse(
            data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job))
        )
    await session.commit()
    await enqueue_episode_compose_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))

from hashlib import sha256
from typing import Any

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.rate_limit import enforce_rate_limit
from app.db.session import get_session
from app.modules.catalog.models import AiModel, AiProvider
from app.modules.catalog.service import (
    list_enabled_catalog,
    quote_image_price,
    quote_video_price,
)
from app.modules.catalog.validation import (
    check_video_ref_limits,
    validate_image_model_and_infra,
    validate_video_model_and_infra,
)
from app.modules.credits.models import CreditReservation
from app.modules.credits.service import freeze_media_credits
from app.modules.jobs.dispatch import enqueue_api_image_job, enqueue_api_video_job
from app.modules.jobs.models import Job
from app.modules.jobs.service import (
    TERMINAL_STATUSES,
    create_job_with_status,
    find_job_by_idempotency_key,
)
from app.modules.open_api.deps import ApiKeyAuthContext, authenticate_api_key
from app.modules.open_api.schemas import OpenAiImageGenerateRequest, OpenAiVideoCreateRequest
from app.modules.open_api.service import (
    check_user_api_inflight_limit,
    normalize_image_request_params,
    normalize_video_request_params,
    parse_task_id,
    serialize_openai_image_task,
    serialize_openai_video_task,
    validate_external_reference_urls,
)

router = APIRouter(tags=["open-v1"])

IMAGE_POLL_INTERVAL_SECONDS = 5
VIDEO_POLL_INTERVAL_SECONDS = 20


def _build_idempotency_key(prefix: str, user_id: int, raw: str | None) -> str | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    if len(cleaned) > 128:
        raise AppError(
            400,
            "invalid_idempotency_key",
            "Idempotency-Key 长度不能超过 128 字符",
            details={"param": "Idempotency-Key"},
        )
    full = f"{prefix}:{user_id}:{cleaned}"
    if len(full) <= 128:
        return full
    digest = sha256(cleaned.encode("utf-8")).hexdigest()[:48]
    return f"{prefix}:{user_id}:h:{digest}"


async def _enforce_open_api_rate_limit(
    request: Request,
    *,
    scope: str,
    api_key_id: str,
    limit: int,
    message: str,
) -> None:
    redis = getattr(request.app.state, "redis", None)
    settings = getattr(request.app.state, "settings", None)
    await enforce_rate_limit(
        redis,
        settings,
        scope=scope,
        identifier=api_key_id,
        limit=limit,
        window_seconds=60,
        message=message,
    )


async def _resolve_default_model_id(
    session: AsyncSession,
    *,
    media_type: str,
    unavailable_code: str,
    unavailable_message: str,
) -> str:
    row = await session.scalar(
        select(AiModel)
        .join(AiProvider, AiModel.provider_id == AiProvider.id)
        .where(
            AiModel.media_type == media_type,
            AiModel.enabled.is_(True),
            AiModel.upstream_available.is_(True),
            AiProvider.enabled.is_(True),
        )
        .order_by(AiModel.is_default.desc(), AiModel.sort, AiModel.id)
    )
    if row is None:
        raise AppError(503, unavailable_code, unavailable_message)
    return row.id


@router.get("/models")
async def list_openai_models(
    auth: ApiKeyAuthContext = Depends(authenticate_api_key),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    catalog = await list_enabled_catalog(session, usage_multiplier=auth.user.usage_multiplier)
    data: list[dict[str, Any]] = []
    for item in catalog.image:
        data.append(
            {
                "id": item.id,
                "object": "model",
                "created": 1700000000,
                "owned_by": "framedrama",
                "media_type": "image",
                "category": item.category,
                "display_name": item.display_name,
                "is_default": item.is_default,
                "capabilities": item.capabilities,
                "defaults": item.defaults,
                "pricing": [
                    {"tier": p.tier, "credits": str(p.credit_price)} for p in item.image_prices
                ],
            }
        )
    for item in catalog.video:
        data.append(
            {
                "id": item.id,
                "object": "model",
                "created": 1700000000,
                "owned_by": "framedrama",
                "media_type": "video",
                "category": item.category,
                "display_name": item.display_name,
                "is_default": item.is_default,
                "is_default_long": item.is_default_long,
                "capabilities": item.capabilities,
                "defaults": item.defaults,
                "pricing": [
                    {
                        "rule_key": p.rule_key,
                        "unit": p.unit,
                        "credits": str(p.credit_price),
                    }
                    for p in item.video_prices
                ],
            }
        )
    return {"object": "list", "data": data}


@router.get("/credits/balance")
async def get_openai_credit_balance(
    auth: ApiKeyAuthContext = Depends(authenticate_api_key),
) -> dict[str, Any]:
    return {
        "object": "credit.balance",
        "balance": str(auth.user.balance),
        "frozen": str(auth.user.frozen),
        "usage_multiplier": str(auth.user.usage_multiplier),
    }


async def _submit_openai_image_task(
    *,
    body: OpenAiImageGenerateRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None,
    auth: ApiKeyAuthContext,
    session: AsyncSession,
    require_reference_images: bool = False,
) -> dict[str, Any]:
    settings = getattr(request.app.state, "settings", None)
    submit_limit = int(getattr(settings, "api_submit_rpm_limit", 30) or 30)
    await _enforce_open_api_rate_limit(
        request,
        scope="open_api_submit",
        api_key_id=str(auth.api_key.id),
        limit=submit_limit,
        message=f"提交请求过于频繁（上限 {submit_limit} 次/分钟），请稍后重试",
    )

    full_idem_key = _build_idempotency_key("open_img", auth.user.id, idempotency_key)
    if full_idem_key:
        existing_job = await find_job_by_idempotency_key(
            session, user_id=auth.user.id, idempotency_key=full_idem_key
        )
        if existing_job is not None and existing_job.job_type == "api_image":
            res = await session.scalar(
                select(CreditReservation).where(
                    CreditReservation.business_type == "image",
                    CreditReservation.business_id == existing_job.id,
                )
            )
            if existing_job.status not in TERMINAL_STATUSES:
                response.headers["Retry-After"] = str(IMAGE_POLL_INTERVAL_SECONDS)
            return serialize_openai_image_task(existing_job, reservation=res)

    chosen_model_id = (body.model or "").strip()
    if not chosen_model_id:
        chosen_model_id = await _resolve_default_model_id(
            session,
            media_type="image",
            unavailable_code="image_model_unavailable",
            unavailable_message="暂无可用的生图模型",
        )

    pre_model = await session.scalar(
        select(AiModel).where(AiModel.id == chosen_model_id, AiModel.media_type == "image")
    )
    default_tier = (
        str((pre_model.defaults or {}).get("tier") or "1k") if pre_model is not None else "1k"
    )
    ratio, tier, raw_refs = normalize_image_request_params(body, default_tier=default_tier)
    model = await validate_image_model_and_infra(
        session, model_id=chosen_model_id, tier=tier, ratio=ratio
    )
    if not model.upstream_available:
        raise AppError(
            400,
            "image_model_upstream_offline",
            f"模型 {model.display_name} 当前暂不可用，请切换其他模型",
        )

    max_ref_images = int((model.capabilities or {}).get("maxReferenceImages") or 9)
    if require_reference_images and not raw_refs:
        raise AppError(
            400,
            "reference_images_required",
            "图片编辑接口至少需要传入 1 张参考图 URL（images 或 image）",
            details={"param": "images"},
        )
    if len(raw_refs) > max_ref_images:
        raise AppError(
            400,
            "reference_images_exceed_limit",
            f"{model.display_name} 最多支持 {max_ref_images} 张参考图，当前传入 {len(raw_refs)} 张",
            details={"param": "images"},
        )

    validated_refs = await validate_external_reference_urls(
        raw_refs, label="参考图", param_name="images"
    )

    inflight_limit = int(getattr(settings, "api_user_max_inflight_images", 4) or 4)
    await check_user_api_inflight_limit(
        session, user_id=auth.user.id, job_type="api_image", limit=inflight_limit
    )

    amount, rate_snapshot = await quote_image_price(
        session,
        model_id=model.id,
        tier=tier,
        usage_multiplier=auth.user.usage_multiplier,
    )
    job, created = await create_job_with_status(
        session,
        user_id=auth.user.id,
        project_id=None,
        canvas_id=None,
        api_key_id=auth.api_key.id,
        job_type="api_image",
        input_payload={
            "modelId": model.id,
            "tier": tier,
            "ratio": ratio,
            "prompt": body.prompt,
            "referenceUrls": validated_refs,
            "apiKeyName": auth.api_key.name,
        },
        step_total=4,
        step_label="API 生图任务已排队",
        idempotency_key=full_idem_key,
    )
    if not created:
        res = await session.scalar(
            select(CreditReservation).where(
                CreditReservation.business_type == "image",
                CreditReservation.business_id == job.id,
            )
        )
        if job.status not in TERMINAL_STATUSES:
            response.headers["Retry-After"] = str(IMAGE_POLL_INTERVAL_SECONDS)
        return serialize_openai_image_task(job, reservation=res)

    await freeze_media_credits(
        session,
        user_id=auth.user.id,
        business_type="image",
        business_id=job.id,
        model_id=model.id,
        amount=amount,
        rate_snapshot=rate_snapshot,
        reason=f"API「{auth.api_key.name}」生图（{tier.upper()}）",
    )
    await session.commit()
    await session.refresh(job)
    await enqueue_api_image_job(job.id)
    response.headers["Retry-After"] = str(IMAGE_POLL_INTERVAL_SECONDS)
    return serialize_openai_image_task(job)


async def _get_openai_image_task(
    *,
    task_id: str,
    request: Request,
    response: Response,
    auth: ApiKeyAuthContext,
    session: AsyncSession,
) -> dict[str, Any]:
    settings = getattr(request.app.state, "settings", None)
    poll_limit = int(getattr(settings, "api_poll_rpm_limit", 120) or 120)
    await _enforce_open_api_rate_limit(
        request,
        scope="open_api_poll",
        api_key_id=str(auth.api_key.id),
        limit=poll_limit,
        message=f"查询请求过于频繁（上限 {poll_limit} 次/分钟），图片任务请间隔 5 秒查询",
    )

    job_uuid = parse_task_id(task_id, expected_prefix="img")
    job = await session.scalar(
        select(Job).where(
            Job.id == job_uuid,
            Job.user_id == auth.user.id,
            Job.job_type == "api_image",
        )
    )
    if job is None:
        raise AppError(404, "task_not_found", "图片生成任务不存在")

    res = await session.scalar(
        select(CreditReservation).where(
            CreditReservation.business_type == "image",
            CreditReservation.business_id == job.id,
        )
    )
    if job.status not in TERMINAL_STATUSES:
        response.headers["Retry-After"] = str(IMAGE_POLL_INTERVAL_SECONDS)
    return serialize_openai_image_task(job, reservation=res)


@router.post("/images/generations")
async def create_openai_image_generation(
    body: OpenAiImageGenerateRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: ApiKeyAuthContext = Depends(authenticate_api_key),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _submit_openai_image_task(
        body=body,
        request=request,
        response=response,
        idempotency_key=idempotency_key,
        auth=auth,
        session=session,
    )


@router.post("/images/edits")
async def create_openai_image_edit(
    body: OpenAiImageGenerateRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: ApiKeyAuthContext = Depends(authenticate_api_key),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _submit_openai_image_task(
        body=body,
        request=request,
        response=response,
        idempotency_key=idempotency_key,
        auth=auth,
        session=session,
        require_reference_images=True,
    )


@router.get("/images/generations/{task_id}")
async def get_openai_image_generation(
    task_id: str,
    request: Request,
    response: Response,
    auth: ApiKeyAuthContext = Depends(authenticate_api_key),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _get_openai_image_task(
        task_id=task_id,
        request=request,
        response=response,
        auth=auth,
        session=session,
    )


@router.get("/images/edits/{task_id}")
async def get_openai_image_edit(
    task_id: str,
    request: Request,
    response: Response,
    auth: ApiKeyAuthContext = Depends(authenticate_api_key),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await _get_openai_image_task(
        task_id=task_id,
        request=request,
        response=response,
        auth=auth,
        session=session,
    )


@router.post("/videos")
async def create_openai_video(
    body: OpenAiVideoCreateRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: ApiKeyAuthContext = Depends(authenticate_api_key),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    settings = getattr(request.app.state, "settings", None)
    submit_limit = int(getattr(settings, "api_submit_rpm_limit", 30) or 30)
    await _enforce_open_api_rate_limit(
        request,
        scope="open_api_submit",
        api_key_id=str(auth.api_key.id),
        limit=submit_limit,
        message=f"提交请求过于频繁（上限 {submit_limit} 次/分钟），请稍后重试",
    )

    full_idem_key = _build_idempotency_key("open_vid", auth.user.id, idempotency_key)
    if full_idem_key:
        existing_job = await find_job_by_idempotency_key(
            session, user_id=auth.user.id, idempotency_key=full_idem_key
        )
        if existing_job is not None and existing_job.job_type == "api_video":
            res = await session.scalar(
                select(CreditReservation).where(
                    CreditReservation.business_type == "video",
                    CreditReservation.business_id == existing_job.id,
                )
            )
            if existing_job.status not in TERMINAL_STATUSES:
                response.headers["Retry-After"] = str(VIDEO_POLL_INTERVAL_SECONDS)
            return serialize_openai_video_task(existing_job, reservation=res)

    chosen_model_id = (body.model or "").strip()
    if not chosen_model_id:
        chosen_model_id = await _resolve_default_model_id(
            session,
            media_type="video",
            unavailable_code="video_model_unavailable",
            unavailable_message="暂无可用的生视频模型",
        )

    pre_model = await session.scalar(
        select(AiModel).where(AiModel.id == chosen_model_id, AiModel.media_type == "video")
    )
    default_resolution = "720p"
    default_ratio = "16:9"
    if pre_model is not None:
        caps = pre_model.capabilities or {}
        defaults = pre_model.defaults or {}
        allowed_res = caps.get("resolutions") or []
        default_resolution = str(
            defaults.get("resolution") or (allowed_res[0] if allowed_res else "720p")
        ).lower()
        allowed_ratios = caps.get("ratios") or []
        default_ratio = str(
            defaults.get("ratio")
            or ("16:9" if "16:9" in allowed_ratios else (allowed_ratios[0] if allowed_ratios else "16:9"))
        )

    ratio, resolution, raw_duration, raw_img_refs, raw_vid_refs, raw_aud_refs = (
        normalize_video_request_params(
            body,
            default_resolution=default_resolution,
            default_ratio=default_ratio,
        )
    )
    model, limits = await validate_video_model_and_infra(
        session, model_id=chosen_model_id, resolution=resolution, ratio=ratio
    )
    min_duration = limits["minDuration"]
    max_duration = limits["maxDuration"]
    max_prompt_chars = limits["maxPromptChars"]

    default_dur = int((model.defaults or {}).get("duration") or min_duration)
    default_dur = max(min_duration, min(default_dur, max_duration))
    duration_seconds = raw_duration if raw_duration is not None else default_dur
    if duration_seconds < min_duration or duration_seconds > max_duration:
        raise AppError(
            400,
            "duration_out_of_range",
            (
                f"{model.display_name} 支持时长为 {min_duration}–{max_duration} 秒，"
                f"当前请求为 {duration_seconds} 秒"
            ),
            details={"param": "duration"},
        )
    if len(body.prompt) > max_prompt_chars:
        raise AppError(
            400,
            "prompt_exceeds_model_limit",
            f"{model.display_name} 提示词上限为 {max_prompt_chars} 字，当前为 {len(body.prompt)} 字",
            details={"param": "prompt"},
        )

    limit_err = check_video_ref_limits(
        model_name=model.display_name,
        image_count=len(raw_img_refs),
        video_count=len(raw_vid_refs),
        audio_count=len(raw_aud_refs),
        limits=limits,
    )
    if limit_err is not None:
        raise AppError(400, limit_err[0], limit_err[1])

    validated_images = await validate_external_reference_urls(
        raw_img_refs, label="参考图", param_name="reference_images"
    )
    validated_videos = await validate_external_reference_urls(
        raw_vid_refs, label="参考视频", param_name="reference_videos"
    )
    validated_audios = await validate_external_reference_urls(
        raw_aud_refs, label="参考音频", param_name="reference_audios"
    )

    inflight_limit = int(getattr(settings, "api_user_max_inflight_videos", 2) or 2)
    await check_user_api_inflight_limit(
        session, user_id=auth.user.id, job_type="api_video", limit=inflight_limit
    )

    amount, rate_snapshot = await quote_video_price(
        session,
        model_id=model.id,
        rule_key=resolution,
        duration_seconds=duration_seconds,
        usage_multiplier=auth.user.usage_multiplier,
    )
    job, created = await create_job_with_status(
        session,
        user_id=auth.user.id,
        project_id=None,
        canvas_id=None,
        api_key_id=auth.api_key.id,
        job_type="api_video",
        input_payload={
            "modelId": model.id,
            "resolution": resolution,
            "ratio": ratio,
            "durationSeconds": duration_seconds,
            "prompt": body.prompt,
            "referenceUrls": validated_images,
            "referenceVideoUrls": validated_videos,
            "referenceAudioUrls": validated_audios,
            "apiKeyName": auth.api_key.name,
        },
        step_total=4,
        step_label="API 视频生成任务已排队",
        idempotency_key=full_idem_key,
    )
    if not created:
        res = await session.scalar(
            select(CreditReservation).where(
                CreditReservation.business_type == "video",
                CreditReservation.business_id == job.id,
            )
        )
        if job.status not in TERMINAL_STATUSES:
            response.headers["Retry-After"] = str(VIDEO_POLL_INTERVAL_SECONDS)
        return serialize_openai_video_task(job, reservation=res)

    await freeze_media_credits(
        session,
        user_id=auth.user.id,
        business_type="video",
        business_id=job.id,
        model_id=model.id,
        amount=amount,
        rate_snapshot=rate_snapshot,
        reason=f"API「{auth.api_key.name}」视频生成（{duration_seconds}s · {resolution}）",
    )
    await session.commit()
    await session.refresh(job)
    await enqueue_api_video_job(job.id)
    response.headers["Retry-After"] = str(VIDEO_POLL_INTERVAL_SECONDS)
    return serialize_openai_video_task(job)


@router.get("/videos/{task_id}")
async def get_openai_video(
    task_id: str,
    request: Request,
    response: Response,
    auth: ApiKeyAuthContext = Depends(authenticate_api_key),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    settings = getattr(request.app.state, "settings", None)
    poll_limit = int(getattr(settings, "api_poll_rpm_limit", 120) or 120)
    await _enforce_open_api_rate_limit(
        request,
        scope="open_api_poll",
        api_key_id=str(auth.api_key.id),
        limit=poll_limit,
        message=f"查询请求过于频繁（上限 {poll_limit} 次/分钟），视频任务请间隔 20 秒查询",
    )

    job_uuid = parse_task_id(task_id, expected_prefix="vid")
    job = await session.scalar(
        select(Job).where(
            Job.id == job_uuid,
            Job.user_id == auth.user.id,
            Job.job_type == "api_video",
        )
    )
    if job is None:
        raise AppError(404, "task_not_found", "视频生成任务不存在")

    res = await session.scalar(
        select(CreditReservation).where(
            CreditReservation.business_type == "video",
            CreditReservation.business_id == job.id,
        )
    )
    if job.status not in TERMINAL_STATUSES:
        response.headers["Retry-After"] = str(VIDEO_POLL_INTERVAL_SECONDS)
    return serialize_openai_video_task(job, reservation=res)

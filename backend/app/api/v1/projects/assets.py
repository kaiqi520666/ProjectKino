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
from app.modules.catalog.service import (
    quote_image_price,
)
from app.modules.catalog.validation import (
    validate_image_model_and_infra,
)
from app.modules.credits.service import (
    assert_llm_balance_positive,
    charge_llm_usage,
    freeze_media_credits,
)
from app.modules.jobs.dispatch import (
    enqueue_asset_image_job,
)
from app.modules.jobs.models import Job
from app.modules.jobs.schemas import JobOut
from app.modules.jobs.service import (
    ACTIVE_JOB_STATUSES,
    create_job_with_status,
    find_job_by_idempotency_key,
)
from app.modules.llm_engine.asset_gen import suggest_variant_prompt
from app.modules.llm_engine.provider import resolve_text_model
from app.modules.media_providers.cangyuan_image import asset_aspect_ratio
from app.modules.studio.models import ProjectAsset
from app.modules.studio.schemas import (
    AssetCreateRequest,
    AssetUpdateRequest,
    BatchAssetImageAcceptedOut,
    BatchGenerateAssetImagesRequest,
    BatchSkippedAssetOut,
    GenerateAssetImageRequest,
    GenerateSceneViewsRequest,
    ProjectAssetOut,
    ProjectJobAcceptedOut,
    SelectMediaHistoryRequest,
    SuggestVariantPromptOut,
    SuggestVariantPromptRequest,
    UpdateSceneViewRequest,
)
from app.modules.studio.service import (
    create_project_asset,
    delete_asset_image_history,
    delete_project_asset,
    get_owned_project,
    select_asset_image_history,
    update_asset_scene_view,
    update_project_asset,
)

from .common import (
    _serialize_single_asset,
)

router = APIRouter()


@router.post("/{project_id}/assets", response_model=ApiResponse[ProjectAssetOut], status_code=201)
async def add_project_asset(
    project_id: UUID,
    body: AssetCreateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectAssetOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    asset = await create_project_asset(session, project=project, body=body)
    await session.commit()
    await session.refresh(asset)
    return ApiResponse(data=await _serialize_single_asset(session, asset))

@router.patch("/{project_id}/assets/{asset_id}", response_model=ApiResponse[ProjectAssetOut])
async def edit_project_asset(
    project_id: UUID,
    asset_id: UUID,
    body: AssetUpdateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectAssetOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    asset = await update_project_asset(session, project=project, asset_id=asset_id, body=body)
    await session.commit()
    await session.refresh(asset)
    return ApiResponse(data=await _serialize_single_asset(session, asset))

@router.post(
    "/{project_id}/assets/{asset_id}/history/select",
    response_model=ApiResponse[ProjectAssetOut],
)
async def select_project_asset_history(
    project_id: UUID,
    asset_id: UUID,
    body: SelectMediaHistoryRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectAssetOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    asset = await select_asset_image_history(
        session, project=project, asset_id=asset_id, history_id=body.history_id
    )
    await session.commit()
    await session.refresh(asset)
    return ApiResponse(data=await _serialize_single_asset(session, asset))

@router.delete(
    "/{project_id}/assets/{asset_id}/history/{history_id}",
    response_model=ApiResponse[ProjectAssetOut],
)
async def remove_project_asset_history(
    project_id: UUID,
    asset_id: UUID,
    history_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectAssetOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    asset = await delete_asset_image_history(
        session, project=project, asset_id=asset_id, history_id=history_id
    )
    await session.commit()
    await session.refresh(asset)
    return ApiResponse(data=await _serialize_single_asset(session, asset))

@router.delete("/{project_id}/assets/{asset_id}", response_model=ApiResponse[dict])
async def remove_project_asset(
    project_id: UUID,
    asset_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    await delete_project_asset(session, project=project, asset_id=asset_id)
    await session.commit()
    return ApiResponse(data={"deleted": True})

@router.post(
    "/{project_id}/assets/{asset_id}/suggest-variant-prompt",
    response_model=ApiResponse[SuggestVariantPromptOut],
)
async def suggest_asset_variant_prompt_endpoint(
    project_id: UUID,
    asset_id: UUID,
    body: SuggestVariantPromptRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[SuggestVariantPromptOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    target = await session.scalar(
        select(ProjectAsset).where(
            ProjectAsset.id == asset_id,
            ProjectAsset.project_id == project.id,
        )
    )
    if target is None:
        raise AppError(404, "asset_not_found", "资产不存在")
    if target.kind == "scene":
        raise AppError(400, "scene_variant_not_supported", "场景资产不支持变体，请新建独立场景资产")
    parent = target
    if target.parent_asset_id is not None:
        root = await session.scalar(
            select(ProjectAsset).where(
                ProjectAsset.id == target.parent_asset_id,
                ProjectAsset.project_id == project.id,
            )
        )
        if root is not None:
            parent = root

    await assert_llm_balance_positive(session, user.id)
    model, model_id = await resolve_text_model(session)
    usage = RunUsage()
    settings_payload = dict(project.settings or {})
    if isinstance(project.outline, dict) and project.outline.get("world"):
        settings_payload["world"] = project.outline["world"]

    suggestion = await suggest_variant_prompt(
        model,
        kind=parent.kind,  # type: ignore[arg-type]
        name=parent.name,
        parent_description=parent.description or parent.name,
        parent_prompt=parent.prompt or parent.name,
        variant_label=body.variant_label,
        note=body.note,
        settings_payload=settings_payload,
        usage=usage,
    )
    await charge_llm_usage(
        session,
        user_id=user.id,
        model_id=model_id,
        job_id=None,
        input_tokens=usage.input_tokens or 0,
        cache_read_tokens=usage.cache_read_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        idempotency_key=f"suggest_variant:{uuid4().hex}",
        reason=f"AI 生成变体提示词 ({parent.name} · {body.variant_label.strip()})",
    )
    await session.commit()
    return ApiResponse(
        data=SuggestVariantPromptOut(
            description=suggestion.description,
            prompt=suggestion.prompt,
        )
    )

@router.post(
    "/{project_id}/assets/batch-generate-image",
    response_model=ApiResponse[BatchAssetImageAcceptedOut],
    status_code=202,
)
async def batch_generate_asset_images(
    project_id: UUID,
    body: BatchGenerateAssetImagesRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[BatchAssetImageAcceptedOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    clean_idem = (idempotency_key or "").strip()
    batch_tag = (
        hashlib.sha256(f"{user.id}:{project.id}:{clean_idem}".encode()).hexdigest()[:24]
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
                    Job.job_type == "asset_image",
                    Job.idempotency_key.like(f"bimg:{batch_tag}:%"),
                )
                .order_by(Job.created_at, Job.id)
            )
        )
        if existing_batch_jobs:
            return ApiResponse(
                data=BatchAssetImageAcceptedOut(
                    project_id=project.id,
                    batch_id=f"idem-{batch_tag[:12]}",
                    accepted_count=len(existing_batch_jobs),
                    total_frozen_credits=Decimal("0.0000"),
                    jobs=[JobOut.model_validate(j) for j in existing_batch_jobs],
                    skipped=[],
                )
            )
    override_ratio = (body.ratio or "").strip() or None
    model = await validate_image_model_and_infra(
        session, model_id=body.model_id, tier=body.tier, ratio=override_ratio
    )

    # 去重并保持用户选择顺序
    unique_ids = list(dict.fromkeys(body.asset_ids))
    rows = list(
        await session.scalars(
            select(ProjectAsset).where(
                ProjectAsset.project_id == project.id,
                ProjectAsset.id.in_(unique_ids),
            )
        )
    )
    assets_by_id = {row.id: row for row in rows}
    active_target_ids = set(
        await session.scalars(
            select(Job.target_id).where(
                Job.project_id == project.id,
                Job.job_type == "asset_image",
                Job.status.in_(ACTIVE_JOB_STATUSES),
                Job.target_id.is_not(None),
            )
        )
    )

    eligible: list[ProjectAsset] = []
    skipped: list[BatchSkippedAssetOut] = []
    for aid in unique_ids:
        asset = assets_by_id.get(aid)
        if asset is None:
            skipped.append(BatchSkippedAssetOut(asset_id=aid, name="未知资产", reason="资产不存在"))
            continue
        if str(asset.id) in active_target_ids:
            skipped.append(BatchSkippedAssetOut(asset_id=asset.id, name=asset.name, reason="正在生图中"))
            continue
        if not (asset.prompt or "").strip():
            skipped.append(
                BatchSkippedAssetOut(asset_id=asset.id, name=asset.name, reason="缺少文生图提示词")
            )
            continue
        eligible.append(asset)

    if not eligible:
        raise AppError(
            400,
            "no_eligible_assets",
            "所选资产当前均不可生图（可能正在生图中或缺少文生图提示词）",
        )

    unit_price, rate_snapshot = await quote_image_price(
        session,
        model_id=model.id,
        tier=body.tier,
        usage_multiplier=user.usage_multiplier,
    )
    total_cost = (unit_price * Decimal(len(eligible))).quantize(Decimal("0.0001"))

    # 一次性锁用户行校验总余额，避免扣到一半失败
    locked_user = await session.scalar(select(User).where(User.id == user.id).with_for_update())
    if locked_user is None:
        raise AppError(404, "user_not_found", "用户不存在")
    if locked_user.balance < total_cost:
        raise AppError(
            402,
            "insufficient_credits",
            (
                f"积分不足：本次共 {len(eligible)} 张需预冻结 {total_cost} 积分，"
                f"当前可用 {locked_user.balance} 积分"
            ),
        )

    parent_ids_needed = {
        a.parent_asset_id
        for a in eligible
        if body.use_parent_reference
        and a.parent_asset_id is not None
        and a.parent_asset_id not in assets_by_id
    }
    if parent_ids_needed:
        parent_rows = list(
            await session.scalars(
                select(ProjectAsset).where(
                    ProjectAsset.project_id == project.id,
                    ProjectAsset.id.in_(parent_ids_needed),
                )
            )
        )
        for prow in parent_rows:
            assets_by_id[prow.id] = prow

    batch_id = f"idem-{batch_tag[:12]}" if batch_tag else uuid4().hex[:16]
    created_jobs: list[Job] = []
    newly_created_jobs: list[Job] = []
    for asset in eligible:
        ratio = override_ratio or asset_aspect_ratio(asset.kind)
        ref_urls: list[str] = []
        if body.use_parent_reference and asset.parent_asset_id is not None:
            parent_row = assets_by_id.get(asset.parent_asset_id)
            parent_url = (parent_row.image_url or "").strip() if parent_row is not None else ""
            if parent_url.startswith(("http://", "https://")):
                ref_urls = [parent_url]
        item_idem_key = f"bimg:{batch_tag}:{asset.id.hex[:12]}" if batch_tag else None
        job, created = await create_job_with_status(
            session,
            user_id=user.id,
            project_id=project.id,
            job_type="asset_image",
            target_id=str(asset.id),
            input_payload={
                "assetId": str(asset.id),
                "batchId": batch_id,
                "modelId": model.id,
                "tier": body.tier,
                "ratio": ratio,
                "prompt": asset.prompt.strip(),
                **({"referenceUrls": ref_urls} if ref_urls else {}),
            },
            step_total=4,
            step_label=f"资产「{asset.name}」批量生图已排队",
            idempotency_key=item_idem_key,
        )
        if not created:
            created_jobs.append(job)
            continue
        await freeze_media_credits(
            session,
            user_id=user.id,
            business_type="image",
            business_id=job.id,
            model_id=model.id,
            amount=unit_price,
            rate_snapshot=rate_snapshot,
            reason=f"批量资产「{asset.name}」生图（{body.tier.upper()}）",
            locked_user=locked_user,
            skip_existing_check=True,
        )
        asset.image_status = "generating"
        asset.image_model_id = model.id
        asset.image_tier = body.tier
        asset.last_job_id = job.id
        created_jobs.append(job)
        newly_created_jobs.append(job)

    await session.commit()
    for job in newly_created_jobs:
        await enqueue_asset_image_job(job.id)

    return ApiResponse(
        data=BatchAssetImageAcceptedOut(
            project_id=project.id,
            batch_id=batch_id,
            accepted_count=len(created_jobs),
            total_frozen_credits=total_cost,
            jobs=[JobOut.model_validate(j) for j in created_jobs],
            skipped=skipped,
        )
    )

@router.post(
    "/{project_id}/assets/{asset_id}/generate-image",
    response_model=ApiResponse[ProjectJobAcceptedOut],
    status_code=202,
)
async def generate_asset_image(
    project_id: UUID,
    asset_id: UUID,
    body: GenerateAssetImageRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    asset = await session.scalar(
        select(ProjectAsset).where(ProjectAsset.id == asset_id, ProjectAsset.project_id == project.id)
    )
    if asset is None:
        raise AppError(404, "asset_not_found", "资产不存在")
    prompt = (asset.prompt or "").strip()
    if not prompt:
        raise AppError(400, "prompt_missing", "请先填写资产的视觉描述/生图提示词")

    full_idem_key = f"asset_img:{user.id}:{idempotency_key}" if idempotency_key else None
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
            Job.job_type == "asset_image",
            Job.target_id == str(asset.id),
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if existing_active is not None:
        raise AppError(409, "asset_image_in_progress", f"资产「{asset.name}」正在生图中，请等待当前任务完成")

    override_ratio = (body.ratio or "").strip() or None
    model = await validate_image_model_and_infra(
        session, model_id=body.model_id, tier=body.tier, ratio=override_ratio
    )
    cleaned_ref_urls: list[str] = []
    for raw_url in body.reference_urls:
        u = raw_url.strip()
        if not u:
            continue
        if not u.startswith(("http://", "https://")):
            raise AppError(400, "invalid_reference_url", "参考图地址必须为可访问的 HTTP/HTTPS 链接")
        cleaned_ref_urls.append(u)
    max_ref_images = int(model.capabilities.get("maxReferenceImages") or 9)
    if len(cleaned_ref_urls) > max_ref_images:
        raise AppError(
            400,
            "reference_images_exceed_limit",
            f"{model.display_name} 最多支持 {max_ref_images} 张参考图，当前传入了 {len(cleaned_ref_urls)} 张",
        )

    ratio = override_ratio or asset_aspect_ratio(asset.kind)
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
        target_id=str(asset.id),
        input_payload={
            "assetId": str(asset.id),
            "modelId": model.id,
            "tier": body.tier,
            "ratio": ratio,
            "prompt": prompt,
            **({"referenceUrls": cleaned_ref_urls} if cleaned_ref_urls else {}),
        },
        step_total=4,
        step_label=f"资产「{asset.name}」生图任务已排队",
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
        reason=f"资产「{asset.name}」生图（{body.tier.upper()}）",
    )
    asset.image_status = "generating"
    asset.image_model_id = model.id
    asset.image_tier = body.tier
    asset.last_job_id = job.id
    await session.commit()
    await enqueue_asset_image_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))


@router.post(
    "/{project_id}/assets/{asset_id}/scene-views/generate",
    response_model=ApiResponse[ProjectJobAcceptedOut],
    status_code=202,
)
async def generate_asset_scene_views(
    project_id: UUID,
    asset_id: UUID,
    body: GenerateSceneViewsRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectJobAcceptedOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    asset = await session.scalar(
        select(ProjectAsset).where(ProjectAsset.id == asset_id, ProjectAsset.project_id == project.id)
    )
    if asset is None:
        raise AppError(404, "asset_not_found", "资产不存在")
    if asset.kind != "scene":
        raise AppError(400, "scene_asset_required", "仅场景资产支持生成多视角")
    main_image_url = (asset.image_url or "").strip()
    if not main_image_url.startswith(("http://", "https://")):
        raise AppError(400, "scene_main_image_required", "请先生成或上传场景主图后再生成多视角")

    full_idem_key = f"scene_views:{user.id}:{idempotency_key}" if idempotency_key else None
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
            Job.job_type == "asset_image",
            Job.target_id == str(asset.id),
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if existing_active is not None:
        raise AppError(409, "asset_image_in_progress", f"场景「{asset.name}」正在生图中，请等待当前任务完成")

    model = await validate_image_model_and_infra(
        session, model_id=body.model_id, tier=body.tier, ratio=None
    )
    amount, rate_snapshot = await quote_image_price(
        session,
        model_id=model.id,
        tier=body.tier,
        usage_multiplier=user.usage_multiplier,
    )
    fallback_ratio = str(project.settings.get("ratio") or "16:9")
    job, created = await create_job_with_status(
        session,
        user_id=user.id,
        project_id=project.id,
        job_type="asset_image",
        target_id=str(asset.id),
        input_payload={
            "action": "scene_views_2x2",
            "assetId": str(asset.id),
            "modelId": model.id,
            "tier": body.tier,
            "ratio": fallback_ratio,
            "sourceImageUrl": main_image_url,
            "referenceUrls": [main_image_url],
        },
        step_total=4,
        step_label=f"场景「{asset.name}」多视角任务已排队",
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
        reason=f"场景「{asset.name}」2×2 多视角生图（{body.tier.upper()}）",
    )
    await session.commit()
    await enqueue_asset_image_job(job.id)
    return ApiResponse(data=ProjectJobAcceptedOut(project_id=project.id, job=JobOut.model_validate(job)))


@router.patch(
    "/{project_id}/assets/{asset_id}/scene-views/{view_key}",
    response_model=ApiResponse[ProjectAssetOut],
)
async def patch_asset_scene_view(
    project_id: UUID,
    asset_id: UUID,
    view_key: str,
    body: UpdateSceneViewRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ProjectAssetOut]:
    project = await get_owned_project(session, project_id=project_id, user_id=user.id)
    asset = await update_asset_scene_view(
        session, project=project, asset_id=asset_id, view_key=view_key, body=body
    )
    await session.commit()
    await session.refresh(asset)
    return ApiResponse(data=await _serialize_single_asset(session, asset))

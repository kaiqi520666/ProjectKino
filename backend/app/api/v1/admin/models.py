from typing import Any

import structlog
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.errors import AppError
from app.core.schemas import ApiResponse, CamelModel
from app.db.session import get_session
from app.modules.admin.schemas import (
    AdminImagePriceInOut,
    AdminModelCreateRequest,
    AdminModelItemOut,
    AdminModelReorderRequest,
    AdminModelSyncLogListOut,
    AdminModelSyncLogOut,
    AdminModelUpdateRequest,
    AdminProviderOut,
    AdminTextPriceInOut,
    AdminVideoPriceInOut,
)
from app.modules.auth.deps import require_admin
from app.modules.auth.models import User
from app.modules.catalog.models import (
    AiModel,
    AiModelSyncLog,
    AiProvider,
    ImageModelPrice,
    TextModelPrice,
    VideoModelPrice,
)
from app.modules.catalog.upstream_sync import sync_provider_models_in_session
from app.modules.credits.models import CreditReservation

logger = structlog.get_logger(__name__)
router = APIRouter()


class ProviderUpdate(CamelModel):
    display_name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    auth_type: str | None = None
    auth_header: str | None = None
    enabled: bool | None = None
    configuration: dict[str, Any] | None = None

@router.get("/providers", response_model=ApiResponse[list[AdminProviderOut]])
async def admin_list_providers(
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[list[AdminProviderOut]]:
    providers = list(
        await session.scalars(
            select(AiProvider).options(undefer(AiProvider.api_key)).order_by(AiProvider.id)
        )
    )
    items = [
        AdminProviderOut(
            id=p.id,
            key=p.key,
            display_name=p.display_name,
            base_url=p.base_url,
            adapter=p.adapter,
            auth_type=p.auth_type,
            auth_header=p.auth_header,
            enabled=p.enabled,
            has_api_key=bool((p.api_key or "").strip()),
            configuration=p.configuration or {},
        )
        for p in providers
    ]
    return ApiResponse(data=items)

async def _serialize_admin_models(
    session: AsyncSession,
    models: list[AiModel],
) -> list[AdminModelItemOut]:
    if not models:
        return []
    model_ids = [m.id for m in models]
    provider_ids = {m.provider_id for m in models}
    providers_map = {
        p.id: p
        for p in await session.scalars(select(AiProvider).where(AiProvider.id.in_(provider_ids)))
    }
    text_map = {
        p.model_id: p
        for p in await session.scalars(
            select(TextModelPrice).where(TextModelPrice.model_id.in_(model_ids))
        )
    }
    image_map: dict[str, list[ImageModelPrice]] = {}
    for row in await session.scalars(
        select(ImageModelPrice)
        .where(ImageModelPrice.model_id.in_(model_ids))
        .order_by(ImageModelPrice.id)
    ):
        image_map.setdefault(row.model_id, []).append(row)
    video_map: dict[str, list[VideoModelPrice]] = {}
    for row in await session.scalars(
        select(VideoModelPrice)
        .where(VideoModelPrice.model_id.in_(model_ids))
        .order_by(VideoModelPrice.id)
    ):
        video_map.setdefault(row.model_id, []).append(row)

    tier_order = {"web": 0, "1k": 1, "2k": 2, "4k": 3}
    items: list[AdminModelItemOut] = []
    for m in models:
        provider = providers_map.get(m.provider_id)
        tp = text_map.get(m.id)
        ips = sorted(image_map.get(m.id, []), key=lambda x: tier_order.get(x.tier, 99))
        vps = video_map.get(m.id, [])
        items.append(
            AdminModelItemOut(
                id=m.id,
                provider_id=m.provider_id,
                provider_key=provider.key if provider else str(m.provider_id),
                provider_name=provider.display_name if provider else "-",
                media_type=m.media_type,  # type: ignore[arg-type]
                category=m.category or "",
                display_name=m.display_name,
                upstream_model_id=m.upstream_model_id,
                enabled=m.enabled,
                upstream_available=m.upstream_available,
                last_synced_at=m.last_synced_at,
                is_default=bool(m.is_default),
                is_default_long=bool(m.is_default_long),
                sort=m.sort,
                capabilities=m.capabilities or {},
                defaults=m.defaults or {},
                configuration=m.configuration or {},
                text_price=AdminTextPriceInOut(
                    input_price_per_million=tp.input_price_per_million,
                    cached_input_price_per_million=tp.cached_input_price_per_million,
                    output_price_per_million=tp.output_price_per_million,
                )
                if tp
                else None,
                image_prices=[
                    AdminImagePriceInOut(
                        tier=ip.tier,  # type: ignore[arg-type]
                        credit_price=ip.credit_price,
                        price_adjustment=ip.price_adjustment,
                    )
                    for ip in ips
                ],
                video_prices=[
                    AdminVideoPriceInOut(
                        rule_key=vp.rule_key,
                        unit=vp.unit,  # type: ignore[arg-type]
                        credit_price=vp.credit_price,
                        price_adjustment=vp.price_adjustment,
                    )
                    for vp in vps
                ],
            )
        )
    return items

@router.get("/models", response_model=ApiResponse[list[AdminModelItemOut]])
async def admin_list_models(
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[list[AdminModelItemOut]]:
    models = list(
        await session.scalars(select(AiModel).order_by(AiModel.media_type, AiModel.sort, AiModel.id))
    )
    return ApiResponse(data=await _serialize_admin_models(session, models))

def _validate_default_long(
    *,
    media_type: str,
    enabled: bool,
    is_default_long: bool,
    capabilities: dict[str, Any] | None,
) -> None:
    if not is_default_long:
        return
    if media_type != "video":
        raise AppError(400, "default_long_video_only", "仅视频模型支持设为 30s 默认")
    if not enabled:
        raise AppError(400, "default_model_must_be_enabled", "默认模型必须保持启用状态")
    try:
        max_duration = int((capabilities or {}).get("maxDuration") or 15)
    except (TypeError, ValueError):
        max_duration = 15
    if max_duration < 30:
        raise AppError(
            400,
            "default_long_requires_30s",
            "设为 30s 默认的视频模型最长时长须 ≥ 30 秒",
        )

@router.post("/models", response_model=ApiResponse[AdminModelItemOut], status_code=201)
async def admin_create_model(
    body: AdminModelCreateRequest,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminModelItemOut]:
    existing = await session.scalar(select(AiModel).where(AiModel.id == body.id.strip()))
    if existing is not None:
        raise AppError(409, "model_exists", f"模型 ID {body.id} 已存在")

    provider = await session.scalar(select(AiProvider).where(AiProvider.key == body.provider_key.strip()))
    if provider is None:
        raise AppError(404, "provider_not_found", f"供应商 {body.provider_key} 不存在")

    if body.is_default and not body.enabled:
        raise AppError(400, "default_model_must_be_enabled", "默认模型必须保持启用状态")
    _validate_default_long(
        media_type=body.media_type,
        enabled=body.enabled,
        is_default_long=body.is_default_long,
        capabilities=body.capabilities,
    )
    if body.is_default:
        await session.execute(
            update(AiModel)
            .where(AiModel.media_type == body.media_type)
            .values(is_default=False)
        )
    if body.is_default_long:
        await session.execute(
            update(AiModel)
            .where(AiModel.media_type == "video")
            .values(is_default_long=False)
        )

    model = AiModel(
        id=body.id.strip(),
        provider_id=provider.id,
        media_type=body.media_type,
        category=body.category.strip(),
        display_name=body.display_name.strip(),
        upstream_model_id=body.upstream_model_id.strip(),
        enabled=body.enabled,
        upstream_available=True,
        is_default=body.is_default,
        is_default_long=body.is_default_long,
        sort=body.sort,
        capabilities=dict(body.capabilities or {}),
        defaults=dict(body.defaults or {}),
        configuration=dict(body.configuration or {}),
    )
    session.add(model)
    await session.flush()

    if body.text_price is not None and model.media_type == "text":
        session.add(
            TextModelPrice(
                model_id=model.id,
                input_price_per_million=body.text_price.input_price_per_million,
                cached_input_price_per_million=body.text_price.cached_input_price_per_million,
                output_price_per_million=body.text_price.output_price_per_million,
            )
        )
    if body.image_prices is not None and model.media_type == "image":
        for item in body.image_prices:
            session.add(
                ImageModelPrice(
                    model_id=model.id,
                    tier=item.tier,
                    credit_price=item.credit_price,
                    price_adjustment=item.price_adjustment,
                )
            )
    if body.video_prices is not None and model.media_type == "video":
        for item in body.video_prices:
            session.add(
                VideoModelPrice(
                    model_id=model.id,
                    rule_key=item.rule_key.strip() or "default",
                    unit=item.unit,
                    credit_price=item.credit_price,
                    price_adjustment=item.price_adjustment,
                )
            )

    await session.commit()
    await session.refresh(model)
    serialized = await _serialize_admin_models(session, [model])
    return ApiResponse(data=serialized[0])

@router.patch("/models/{model_id}", response_model=ApiResponse[AdminModelItemOut])
async def admin_update_model(
    model_id: str,
    body: AdminModelUpdateRequest,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminModelItemOut]:
    model = await session.scalar(select(AiModel).where(AiModel.id == model_id))
    if model is None:
        raise AppError(404, "model_not_found", f"模型 {model_id} 不存在")

    if body.category is not None:
        model.category = body.category.strip()
    if body.display_name is not None:
        model.display_name = body.display_name.strip()
    if body.upstream_model_id is not None:
        model.upstream_model_id = body.upstream_model_id.strip()
    if body.sort is not None:
        model.sort = body.sort
    if body.capabilities is not None:
        model.capabilities = dict(body.capabilities)
    if body.defaults is not None:
        model.defaults = dict(body.defaults)
    if body.configuration is not None:
        model.configuration = dict(body.configuration)

    next_enabled = model.enabled if body.enabled is None else body.enabled
    next_default = model.is_default if body.is_default is None else body.is_default
    next_default_long = (
        model.is_default_long if body.is_default_long is None else body.is_default_long
    )
    if next_default and not next_enabled:
        raise AppError(400, "default_model_must_be_enabled", "默认模型必须保持启用状态")
    _validate_default_long(
        media_type=model.media_type,
        enabled=next_enabled,
        is_default_long=next_default_long,
        capabilities=model.capabilities,
    )

    if body.is_default is True and not model.is_default:
        await session.execute(
            update(AiModel)
            .where(AiModel.media_type == model.media_type, AiModel.id != model.id)
            .values(is_default=False)
        )
    if body.is_default_long is True and not model.is_default_long:
        await session.execute(
            update(AiModel)
            .where(AiModel.media_type == "video", AiModel.id != model.id)
            .values(is_default_long=False)
        )
    model.enabled = next_enabled
    model.is_default = next_default
    model.is_default_long = next_default_long

    if body.text_price is not None and model.media_type == "text":
        tp = await session.scalar(select(TextModelPrice).where(TextModelPrice.model_id == model.id))
        if tp is None:
            tp = TextModelPrice(
                model_id=model.id,
                input_price_per_million=body.text_price.input_price_per_million,
                cached_input_price_per_million=body.text_price.cached_input_price_per_million,
                output_price_per_million=body.text_price.output_price_per_million,
            )
            session.add(tp)
        else:
            tp.input_price_per_million = body.text_price.input_price_per_million
            tp.cached_input_price_per_million = body.text_price.cached_input_price_per_million
            tp.output_price_per_million = body.text_price.output_price_per_million

    if body.image_prices is not None and model.media_type == "image":
        existing_ips = {
            row.tier: row
            for row in await session.scalars(
                select(ImageModelPrice).where(ImageModelPrice.model_id == model.id)
            )
        }
        seen_tiers: set[str] = set()
        for item in body.image_prices:
            seen_tiers.add(item.tier)
            if item.tier in existing_ips:
                existing_ips[item.tier].credit_price = item.credit_price
                existing_ips[item.tier].price_adjustment = item.price_adjustment
            else:
                session.add(
                    ImageModelPrice(
                        model_id=model.id,
                        tier=item.tier,
                        credit_price=item.credit_price,
                        price_adjustment=item.price_adjustment,
                    )
                )
        for tier, row in existing_ips.items():
            if tier not in seen_tiers:
                await session.delete(row)

    if body.video_prices is not None and model.media_type == "video":
        existing_vps = {
            row.rule_key: row
            for row in await session.scalars(
                select(VideoModelPrice).where(VideoModelPrice.model_id == model.id)
            )
        }
        seen_rules: set[str] = set()
        for item in body.video_prices:
            key = item.rule_key.strip() or "default"
            seen_rules.add(key)
            if key in existing_vps:
                existing_vps[key].unit = item.unit
                existing_vps[key].credit_price = item.credit_price
                existing_vps[key].price_adjustment = item.price_adjustment
            else:
                session.add(
                    VideoModelPrice(
                        model_id=model.id,
                        rule_key=key,
                        unit=item.unit,
                        credit_price=item.credit_price,
                        price_adjustment=item.price_adjustment,
                    )
                )
        for rule_key, row in existing_vps.items():
            if rule_key not in seen_rules:
                await session.delete(row)

    await session.commit()
    await session.refresh(model)
    serialized = await _serialize_admin_models(session, [model])
    return ApiResponse(data=serialized[0])

@router.delete("/models/{model_id}", response_model=ApiResponse[dict])
async def admin_delete_model(
    model_id: str,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    model = await session.scalar(select(AiModel).where(AiModel.id == model_id))
    if model is None:
        raise AppError(404, "model_not_found", f"模型 {model_id} 不存在")
    if model.is_default or model.is_default_long:
        raise AppError(409, "cannot_delete_default_model", "请先将其他模型设为默认后再删除")
    used_res = await session.scalar(
        select(CreditReservation.id).where(CreditReservation.model_id == model.id).limit(1)
    )
    if used_res is not None:
        raise AppError(409, "model_in_use", "该模型已存在历史扣费记录，不可删除，请直接停用")
    await session.delete(model)
    await session.commit()
    return ApiResponse(data={"id": model_id, "deleted": True})

@router.put("/models/reorder", response_model=ApiResponse[dict])
async def admin_reorder_models(
    body: AdminModelReorderRequest,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    unique_ids = list(dict.fromkeys(mid.strip() for mid in body.model_ids if mid.strip()))
    if len(unique_ids) < 2:
        raise AppError(400, "invalid_reorder", "至少需要 2 个模型才能调整排序")

    rows = list(await session.scalars(select(AiModel).where(AiModel.id.in_(unique_ids))))
    by_id = {row.id: row for row in rows}
    ordered = [by_id[mid] for mid in unique_ids if mid in by_id]
    if len(ordered) < 2:
        raise AppError(404, "model_not_found", "待排序模型不存在")

    sort_pool = sorted(row.sort for row in ordered)
    assigned: list[int] = []
    for idx, row in enumerate(ordered):
        next_sort = sort_pool[idx]
        if assigned and next_sort <= assigned[-1]:
            next_sort = assigned[-1] + 1
        row.sort = next_sort
        assigned.append(next_sort)

    await session.commit()
    return ApiResponse(
        data={
            "updated": len(ordered),
            "sorts": {row.id: row.sort for row in ordered},
        }
    )

@router.post("/models/sync", response_model=ApiResponse[dict])
async def admin_sync_upstream_models(
    request: Request,
    provider_key: str = Query(default="cc"),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    http_client = getattr(getattr(request.app, "state", None), "http", None)
    result = await sync_provider_models_in_session(
        session,
        provider_key=provider_key,
        http_client=http_client,
    )
    return ApiResponse(data=result)

@router.get("/models/sync-logs", response_model=ApiResponse[AdminModelSyncLogListOut])
async def admin_list_model_sync_logs(
    provider_key: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminModelSyncLogListOut]:
    stmt = select(AiModelSyncLog)
    count_stmt = select(func.count()).select_from(AiModelSyncLog)
    if provider_key and provider_key.strip():
        stmt = stmt.where(AiModelSyncLog.provider_key == provider_key.strip())
        count_stmt = count_stmt.where(AiModelSyncLog.provider_key == provider_key.strip())

    total = int(await session.scalar(count_stmt) or 0)
    rows = list(
        await session.scalars(
            stmt.order_by(desc(AiModelSyncLog.created_at), desc(AiModelSyncLog.id))
            .limit(limit)
            .offset(offset)
        )
    )
    return ApiResponse(
        data=AdminModelSyncLogListOut(
            items=[
                AdminModelSyncLogOut(
                    id=r.id,
                    provider_key=r.provider_key,
                    model_id=r.model_id,
                    upstream_model_id=r.upstream_model_id,
                    event_type=r.event_type,  # type: ignore[arg-type]
                    summary=r.summary,
                    created_at=r.created_at,
                )
                for r in rows
            ],
            total=total,
        )
    )

@router.put("/providers/{provider_key}", response_model=ApiResponse[dict])
async def update_provider(
    provider_key: str,
    body: ProviderUpdate,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    provider = await session.scalar(select(AiProvider).where(AiProvider.key == provider_key))
    if provider is None:
        raise AppError(404, "provider_not_found", f"供应商 {provider_key} 不存在")
    if body.display_name is not None:
        provider.display_name = body.display_name
    if body.base_url is not None:
        provider.base_url = body.base_url.rstrip("/")
    if body.api_key is not None and body.api_key.strip():
        provider.api_key = body.api_key.strip()
    if body.auth_type is not None:
        provider.auth_type = body.auth_type
    if body.auth_header is not None:
        provider.auth_header = body.auth_header
    if body.enabled is not None:
        provider.enabled = body.enabled
    if body.configuration is not None:
        provider.configuration = body.configuration
    await session.commit()
    return ApiResponse(
        data={
            "key": provider.key,
            "displayName": provider.display_name,
            "baseUrl": provider.base_url,
            "enabled": provider.enabled,
        }
    )

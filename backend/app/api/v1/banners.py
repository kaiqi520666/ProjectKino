from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.auth.deps import get_current_user, require_admin
from app.modules.auth.models import User
from app.modules.banners import service
from app.modules.banners.schemas import (
    AdminPromoBannerListOut,
    AdminPromoBannerOut,
    BannerUploadPolicyRequest,
    PromoBannerCreateRequest,
    PromoBannerListOut,
    PromoBannerUpdateRequest,
)
from app.modules.storage.oss import load_storage, try_load_storage
from app.modules.storage.schemas import OssUploadPolicyOut

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/banners", tags=["banners"])
admin_router = APIRouter(
    prefix="/admin/banners",
    tags=["admin-banners"],
    dependencies=[Depends(require_admin)],
)


async def _cleanup_old_oss_key(session: AsyncSession, key: str | None) -> None:
    if not key:
        return
    storage = await try_load_storage(session)
    if storage is None:
        return
    required_prefix = f"{storage.config.prefix}/system/{service.SYSTEM_BANNERS_CATEGORY}/"
    if not key.startswith(required_prefix):
        return
    try:
        storage.delete_objects([key], required_prefix=required_prefix)
    except Exception:
        logger.warning("banner_oss_cleanup_failed", key=key)


@router.get("", response_model=ApiResponse[PromoBannerListOut])
async def list_banners(
    _user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[PromoBannerListOut]:
    rows = await service.list_enabled_banners(session)
    storage = await try_load_storage(session)
    return ApiResponse(
        data=PromoBannerListOut(
            items=[service.serialize_banner(row, storage) for row in rows],
            entry_images=service.resolve_workspace_entry_images(storage),
        )
    )


@admin_router.get("", response_model=ApiResponse[AdminPromoBannerListOut])
async def admin_list_banners(
    keyword: str | None = Query(default=None, max_length=100),
    status: Literal["all", "enabled", "disabled"] = Query(default="all"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminPromoBannerListOut]:
    rows, total = await service.list_admin_banners(
        session,
        keyword=keyword,
        status=status,
        limit=limit,
        offset=offset,
    )
    storage = await try_load_storage(session)
    return ApiResponse(
        data=AdminPromoBannerListOut(
            items=[service.serialize_admin_banner(row, storage) for row in rows],
            total=total,
        )
    )


@admin_router.post("/upload-policy", response_model=ApiResponse[OssUploadPolicyOut])
async def admin_banner_upload_policy(
    body: BannerUploadPolicyRequest,
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[OssUploadPolicyOut]:
    if not body.mime_type.lower().startswith("image/"):
        raise AppError(400, "invalid_mime_type", "轮播图仅支持图片格式")
    storage = await load_storage(session)
    policy = storage.system_upload_policy(
        category=service.SYSTEM_BANNERS_CATEGORY,
        file_name=body.file_name,
        mime_type=body.mime_type,
        size=body.size,
        slug="banner",
    )
    return ApiResponse(data=OssUploadPolicyOut.model_validate(policy))


@admin_router.post("", response_model=ApiResponse[AdminPromoBannerOut], status_code=201)
async def admin_create_banner(
    body: PromoBannerCreateRequest,
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminPromoBannerOut]:
    row = await service.create_banner(session, body)
    await session.commit()
    await session.refresh(row)
    storage = await try_load_storage(session)
    return ApiResponse(data=service.serialize_admin_banner(row, storage))


@admin_router.patch("/{banner_id}", response_model=ApiResponse[AdminPromoBannerOut])
async def admin_update_banner(
    banner_id: Annotated[int, Path(ge=1)],
    body: PromoBannerUpdateRequest,
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminPromoBannerOut]:
    row, old_key = await service.update_banner(session, banner_id=banner_id, body=body)
    await session.commit()
    await session.refresh(row)
    await _cleanup_old_oss_key(session, old_key)
    storage = await try_load_storage(session)
    return ApiResponse(data=service.serialize_admin_banner(row, storage))


@admin_router.delete("/{banner_id}", response_model=ApiResponse[dict])
async def admin_delete_banner(
    banner_id: Annotated[int, Path(ge=1)],
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    image_key = await service.delete_banner(session, banner_id=banner_id)
    await session.commit()
    await _cleanup_old_oss_key(session, image_key)
    return ApiResponse(data={"id": banner_id, "deleted": True})

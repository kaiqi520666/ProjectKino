from typing import Literal

from sqlalchemy import asc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.banners.models import PromoBanner
from app.modules.banners.schemas import (
    AdminPromoBannerOut,
    PromoBannerCreateRequest,
    PromoBannerOut,
    PromoBannerUpdateRequest,
    WorkspaceEntryImagesOut,
)
from app.modules.storage.oss import OssStorage

SYSTEM_BANNERS_CATEGORY = "banners"
SYSTEM_WORKSPACE_CATEGORY = "workspace"
WORKSPACE_ENTRY_STUDIO_FILENAME = "entry-studio-0b2b4a1124.webp"
WORKSPACE_ENTRY_CANVAS_FILENAME = "entry-canvas-d35700de7e.webp"
WORKSPACE_ENTRY_STUDIO_FALLBACK = "/images/workspace/entry-studio.jpg"
WORKSPACE_ENTRY_CANVAS_FALLBACK = "/images/workspace/entry-canvas.jpg"


def resolve_workspace_entry_images(storage: OssStorage | None) -> WorkspaceEntryImagesOut:
    if storage is None:
        return WorkspaceEntryImagesOut(
            studio=WORKSPACE_ENTRY_STUDIO_FALLBACK,
            canvas=WORKSPACE_ENTRY_CANVAS_FALLBACK,
        )
    return WorkspaceEntryImagesOut(
        studio=storage.public_url(
            storage.make_system_key(SYSTEM_WORKSPACE_CATEGORY, WORKSPACE_ENTRY_STUDIO_FILENAME)
        ),
        canvas=storage.public_url(
            storage.make_system_key(SYSTEM_WORKSPACE_CATEGORY, WORKSPACE_ENTRY_CANVAS_FILENAME)
        ),
    )


def resolve_banner_url(row: PromoBanner, storage: OssStorage | None) -> str:
    if storage is not None and row.image_key:
        return storage.public_url(row.image_key)
    return row.image_url


def serialize_banner(row: PromoBanner, storage: OssStorage | None) -> PromoBannerOut:
    return PromoBannerOut(
        id=row.id,
        title=row.title,
        image_url=resolve_banner_url(row, storage),
        link_url=row.link_url,
        is_enabled=row.is_enabled,
        sort_order=row.sort_order,
    )


def serialize_admin_banner(row: PromoBanner, storage: OssStorage | None) -> AdminPromoBannerOut:
    return AdminPromoBannerOut(
        id=row.id,
        title=row.title,
        image_key=row.image_key,
        image_url=resolve_banner_url(row, storage),
        link_url=row.link_url,
        is_enabled=row.is_enabled,
        sort_order=row.sort_order,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def list_enabled_banners(session: AsyncSession) -> list[PromoBanner]:
    return list(
        await session.scalars(
            select(PromoBanner)
            .where(PromoBanner.is_enabled.is_(True))
            .order_by(asc(PromoBanner.sort_order), asc(PromoBanner.id))
        )
    )


async def list_admin_banners(
    session: AsyncSession,
    *,
    keyword: str | None = None,
    status: Literal["all", "enabled", "disabled"] = "all",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[PromoBanner], int]:
    conditions = []
    if status == "enabled":
        conditions.append(PromoBanner.is_enabled.is_(True))
    elif status == "disabled":
        conditions.append(PromoBanner.is_enabled.is_(False))

    clean_kw = (keyword or "").strip()
    if clean_kw:
        pattern = f"%{clean_kw}%"
        conditions.append(
            or_(
                PromoBanner.title.ilike(pattern),
                PromoBanner.link_url.ilike(pattern),
            )
        )

    total = int(await session.scalar(select(func.count(PromoBanner.id)).where(*conditions)) or 0)
    rows = list(
        await session.scalars(
            select(PromoBanner)
            .where(*conditions)
            .order_by(asc(PromoBanner.sort_order), asc(PromoBanner.id))
            .limit(max(1, min(limit, 200)))
            .offset(max(0, offset))
        )
    )
    return rows, total


async def create_banner(
    session: AsyncSession,
    body: PromoBannerCreateRequest,
) -> PromoBanner:
    row = PromoBanner(
        title=body.title,
        image_key=body.image_key,
        image_url=body.image_url,
        link_url=body.link_url,
        is_enabled=body.is_enabled,
        sort_order=body.sort_order,
    )
    session.add(row)
    await session.flush()
    return row


async def update_banner(
    session: AsyncSession,
    *,
    banner_id: int,
    body: PromoBannerUpdateRequest,
) -> tuple[PromoBanner, str | None]:
    row = await session.scalar(
        select(PromoBanner).where(PromoBanner.id == banner_id).with_for_update()
    )
    if row is None:
        raise AppError(404, "banner_not_found", "轮播图不存在")

    old_image_key: str | None = None

    if body.title is not None:
        row.title = body.title
    if body.link_url is not None:
        row.link_url = body.link_url
    if body.is_enabled is not None:
        row.is_enabled = body.is_enabled
    if body.sort_order is not None:
        row.sort_order = body.sort_order

    if body.image_key is not None or body.image_url is not None:
        if body.image_key is None or body.image_url is None:
            raise AppError(400, "banner_image_incomplete", "替换图片时需同时提供图片路径与访问地址")
        if body.image_key != row.image_key:
            old_image_key = row.image_key
        row.image_key = body.image_key
        row.image_url = body.image_url

    await session.flush()
    return row, old_image_key


async def delete_banner(
    session: AsyncSession,
    *,
    banner_id: int,
) -> str:
    row = await session.scalar(
        select(PromoBanner).where(PromoBanner.id == banner_id).with_for_update()
    )
    if row is None:
        raise AppError(404, "banner_not_found", "轮播图不存在")
    image_key = row.image_key
    await session.delete(row)
    await session.flush()
    return image_key

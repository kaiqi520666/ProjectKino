from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.catalog.service import list_enabled_catalog
from app.modules.open_api.schemas import PublicApiCatalogOut, PublicApiModelOut

router = APIRouter(prefix="/public", tags=["public-api-docs"])


@router.get("/api-models", response_model=ApiResponse[PublicApiCatalogOut])
async def get_public_api_models(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[PublicApiCatalogOut]:
    """免登录获取对外 API 实时可用的图片与视频模型清单、能力参数及 1.0x 标准积分单价。"""
    catalog = await list_enabled_catalog(session, usage_multiplier=Decimal("1.0000"))
    settings = getattr(request.app.state, "settings", None)

    images = [
        PublicApiModelOut(
            id=item.id,
            media_type="image",
            category=item.category,
            display_name=item.display_name,
            is_default=item.is_default,
            is_default_long=False,
            capabilities=item.capabilities,
            defaults=item.defaults,
            image_prices=item.image_prices,
            video_prices=[],
        )
        for item in catalog.image
    ]
    videos = [
        PublicApiModelOut(
            id=item.id,
            media_type="video",
            category=item.category,
            display_name=item.display_name,
            is_default=item.is_default,
            is_default_long=item.is_default_long,
            capabilities=item.capabilities,
            defaults=item.defaults,
            image_prices=[],
            video_prices=item.video_prices,
        )
        for item in catalog.video
    ]
    limits = {
        "imagePollIntervalSeconds": 5,
        "videoPollIntervalSeconds": 20,
        "mediaRetentionHours": int(getattr(settings, "api_media_retention_hours", 24) or 24),
        "maxInflightImages": int(getattr(settings, "api_user_max_inflight_images", 4) or 4),
        "maxInflightVideos": int(getattr(settings, "api_user_max_inflight_videos", 2) or 2),
        "submitRpmLimit": int(getattr(settings, "api_submit_rpm_limit", 30) or 30),
        "pollRpmLimit": int(getattr(settings, "api_poll_rpm_limit", 120) or 120),
    }
    return ApiResponse(data=PublicApiCatalogOut(image=images, video=videos, limits=limits))

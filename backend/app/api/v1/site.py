from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.schemas import ApiResponse, CamelModel
from app.db.session import get_session
from app.modules.settings.service import (
    get_customer_service_config,
    resolve_customer_service_qr_url,
)
from app.modules.storage.oss import try_load_storage

router = APIRouter(prefix="/site", tags=["site"])


class CustomerServicePublicOut(CamelModel):
    qr_code_url: str | None = None


@router.get("/customer-service", response_model=ApiResponse[CustomerServicePublicOut])
async def get_public_customer_service(
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CustomerServicePublicOut]:
    response.headers["Cache-Control"] = "no-store"
    qr_key, qr_url = await get_customer_service_config(session)
    storage = await try_load_storage(session)
    resolved = resolve_customer_service_qr_url(qr_key, qr_url, storage)
    return ApiResponse(data=CustomerServicePublicOut(qr_code_url=resolved or None))

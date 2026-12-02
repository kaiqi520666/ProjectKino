from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.auth.deps import get_current_user
from app.modules.auth.models import User
from app.modules.open_api.schemas import (
    ApiKeyCreateRequest,
    ApiKeyListOut,
    ApiKeyOut,
    ApiKeyUpdateRequest,
    ApiTaskRecordListOut,
)
from app.modules.open_api.service import (
    create_user_api_key,
    delete_user_api_key,
    list_user_api_keys,
    list_user_api_tasks,
    serialize_api_key,
    update_user_api_key,
)

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


def _max_keys_limit(request: Request) -> int:
    settings = getattr(request.app.state, "settings", None)
    return max(1, int(getattr(settings, "api_max_keys_per_user", 10) or 10))


@router.get("", response_model=ApiResponse[ApiKeyListOut])
async def list_api_keys_endpoint(
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ApiKeyListOut]:
    rows = await list_user_api_keys(session, user_id=user.id)
    items = [serialize_api_key(row) for row in rows]
    return ApiResponse(
        data=ApiKeyListOut(items=items, total=len(items), max_keys=_max_keys_limit(request))
    )


@router.post("", response_model=ApiResponse[ApiKeyOut], status_code=201)
async def create_api_key_endpoint(
    body: ApiKeyCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ApiKeyOut]:
    row = await create_user_api_key(
        session,
        user_id=user.id,
        name=body.name,
        max_keys=_max_keys_limit(request),
    )
    await session.commit()
    await session.refresh(row)
    return ApiResponse(data=serialize_api_key(row))


@router.patch("/{key_id}", response_model=ApiResponse[ApiKeyOut])
async def update_api_key_endpoint(
    key_id: UUID,
    body: ApiKeyUpdateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ApiKeyOut]:
    row = await update_user_api_key(
        session,
        user_id=user.id,
        key_id=key_id,
        name=body.name,
        status=body.status,
    )
    await session.commit()
    await session.refresh(row)
    return ApiResponse(data=serialize_api_key(row))


@router.delete("/{key_id}", response_model=ApiResponse[dict])
async def delete_api_key_endpoint(
    key_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    await delete_user_api_key(session, user_id=user.id, key_id=key_id)
    await session.commit()
    return ApiResponse(data={"deleted": True, "id": str(key_id)})


@router.get("/tasks", response_model=ApiResponse[ApiTaskRecordListOut])
async def list_api_tasks_endpoint(
    job_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    api_key_id: UUID | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[ApiTaskRecordListOut]:
    items, total = await list_user_api_tasks(
        session,
        user_id=user.id,
        job_type=job_type,
        status=status,
        api_key_id=api_key_id,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(data=ApiTaskRecordListOut(items=items, total=total))

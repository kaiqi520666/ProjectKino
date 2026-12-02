from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, Header, Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.rate_limit import extract_client_ip
from app.db.session import get_session
from app.modules.auth.models import User
from app.modules.open_api.models import ApiKey


@dataclass(frozen=True)
class ApiKeyAuthContext:
    api_key: ApiKey
    user: User


def extract_api_bearer_key(authorization: str | None = Header(default=None)) -> str:
    if not authorization:
        raise AppError(401, "missing_api_key", "缺少 Authorization Bearer API Key")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AppError(401, "invalid_api_key", "无效的 Authorization 请求头格式")
    token = parts[1].strip()
    if len(token) > 128:
        raise AppError(401, "invalid_api_key", "无效的 API Key")
    return token


async def authenticate_api_key(
    request: Request,
    raw_key: str = Depends(extract_api_bearer_key),
    session: AsyncSession = Depends(get_session),
) -> ApiKeyAuthContext:
    key_row = await session.scalar(select(ApiKey).where(ApiKey.api_key == raw_key))
    if key_row is None:
        raise AppError(401, "invalid_api_key", "API Key 无效或已删除")
    if key_row.status != "active":
        raise AppError(401, "api_key_disabled", "该 API Key 已被停用")

    user = await session.scalar(select(User).where(User.id == key_row.user_id))
    if user is None or user.status != "active":
        raise AppError(401, "account_disabled", "关联账号不可用，无法调用 API")

    settings = getattr(request.app.state, "settings", None)
    client_ip = extract_client_ip(request, settings)[:64]
    now = datetime.now(UTC)
    await session.execute(
        update(ApiKey)
        .where(ApiKey.id == key_row.id)
        .values(
            request_count=ApiKey.request_count + 1,
            last_used_at=now,
            last_used_ip=client_ip,
        )
    )
    await session.commit()
    return ApiKeyAuthContext(api_key=key_row, user=user)

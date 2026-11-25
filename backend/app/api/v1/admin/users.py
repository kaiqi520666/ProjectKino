from decimal import Decimal
from uuid import uuid4

import structlog
from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.schemas import ApiResponse, CamelModel
from app.db.session import get_session
from app.modules.admin.schemas import (
    AdminUserItemOut,
    AdminUserLedgersOut,
    AdminUserListOut,
    AdminUserUpdateRequest,
)
from app.modules.auth.deps import require_admin
from app.modules.auth.models import User
from app.modules.credits.schemas import (
    CreditLedgerOut,
)
from app.modules.credits.service import (
    grant_credits,
    list_user_ledgers,
)
from app.modules.jobs.models import Job
from app.modules.studio.models import Project

logger = structlog.get_logger(__name__)
router = APIRouter()


class AdminCreditAdjustRequest(CamelModel):
    amount: Decimal
    reason: str = Field(min_length=1, max_length=200)
    idempotency_key: str | None = None

async def _build_user_item(session: AsyncSession, user: User) -> AdminUserItemOut:
    proj_cnt = int(
        await session.scalar(
            select(func.count()).select_from(Project).where(Project.user_id == user.id)
        )
        or 0
    )
    job_cnt = int(
        await session.scalar(select(func.count()).select_from(Job).where(Job.user_id == user.id)) or 0
    )
    return AdminUserItemOut(
        id=user.id,
        email=user.email,
        nickname=user.nickname,
        role=user.role,  # type: ignore[arg-type]
        status=user.status,  # type: ignore[arg-type]
        balance=user.balance,
        frozen=user.frozen,
        usage_multiplier=user.usage_multiplier,
        project_count=proj_cnt,
        job_count=job_cnt,
        created_at=user.created_at,
    )

@router.get("/users", response_model=ApiResponse[AdminUserListOut])
async def admin_list_users(
    q: str | None = Query(default=None, max_length=120),
    role: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminUserListOut]:
    stmt = select(User)
    count_stmt = select(func.count()).select_from(User)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        cond = or_(User.email.ilike(pattern), User.nickname.ilike(pattern))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if role in ("user", "operator", "admin"):
        stmt = stmt.where(User.role == role)
        count_stmt = count_stmt.where(User.role == role)
    if status in ("active", "disabled"):
        stmt = stmt.where(User.status == status)
        count_stmt = count_stmt.where(User.status == status)

    total = int(await session.scalar(count_stmt) or 0)
    users = list(
        await session.scalars(
            stmt.order_by(desc(User.created_at), desc(User.id)).limit(limit).offset(offset)
        )
    )
    user_ids = [u.id for u in users]
    proj_counts: dict[int, int] = {}
    job_counts: dict[int, int] = {}
    if user_ids:
        proj_counts = {
            uid: int(cnt)
            for uid, cnt in (
                await session.execute(
                    select(Project.user_id, func.count())
                    .where(Project.user_id.in_(user_ids))
                    .group_by(Project.user_id)
                )
            ).all()
        }
        job_counts = {
            uid: int(cnt)
            for uid, cnt in (
                await session.execute(
                    select(Job.user_id, func.count())
                    .where(Job.user_id.in_(user_ids))
                    .group_by(Job.user_id)
                )
            ).all()
        }

    items = [
        AdminUserItemOut(
            id=u.id,
            email=u.email,
            nickname=u.nickname,
            role=u.role,  # type: ignore[arg-type]
            status=u.status,  # type: ignore[arg-type]
            balance=u.balance,
            frozen=u.frozen,
            usage_multiplier=u.usage_multiplier,
            project_count=proj_counts.get(u.id, 0),
            job_count=job_counts.get(u.id, 0),
            created_at=u.created_at,
        )
        for u in users
    ]
    return ApiResponse(data=AdminUserListOut(items=items, total=total))

@router.patch("/users/{user_id}", response_model=ApiResponse[AdminUserItemOut])
async def admin_update_user(
    user_id: int,
    body: AdminUserUpdateRequest,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminUserItemOut]:
    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise AppError(404, "user_not_found", "用户不存在")

    removing_admin = user.role == "admin" and (
        (body.role is not None and body.role != "admin")
        or (body.status is not None and body.status != "active")
    )
    if removing_admin:
        if user.id == admin.id:
            raise AppError(400, "cannot_demote_self", "不能取消或禁用当前登录的管理员账号")
        other_admins = int(
            await session.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == "admin", User.status == "active", User.id != user.id)
            )
            or 0
        )
        if other_admins == 0:
            raise AppError(400, "last_admin_protected", "系统至少需要保留一位可用的管理员")

    if body.nickname is not None:
        user.nickname = body.nickname.strip()
    if body.role is not None:
        user.role = body.role
    if body.status is not None:
        user.status = body.status
    if body.usage_multiplier is not None:
        user.usage_multiplier = body.usage_multiplier
    await session.commit()
    await session.refresh(user)
    return ApiResponse(data=await _build_user_item(session, user))

@router.get("/users/{user_id}/ledgers", response_model=ApiResponse[AdminUserLedgersOut])
async def admin_user_ledgers(
    user_id: int,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminUserLedgersOut]:
    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise AppError(404, "user_not_found", "用户不存在")
    rows, total = await list_user_ledgers(session, user_id=user.id, limit=limit, offset=offset)
    return ApiResponse(
        data=AdminUserLedgersOut(
            user=await _build_user_item(session, user),
            items=[CreditLedgerOut.model_validate(row) for row in rows],
            total=total,
        )
    )

@router.post("/users/{user_id}/credits", response_model=ApiResponse[CreditLedgerOut])
async def admin_adjust_credits(
    user_id: int,
    body: AdminCreditAdjustRequest,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CreditLedgerOut]:
    operation = "grant" if body.amount > 0 else "adjust"
    ledger = await grant_credits(
        session,
        user_id=user_id,
        amount=body.amount,
        reason=body.reason,
        idempotency_key=body.idempotency_key or f"admin:{admin.id}:{user_id}:{uuid4().hex}",
        operation=operation,
        operator_id=admin.id,
    )
    await session.commit()
    return ApiResponse(data=CreditLedgerOut.model_validate(ledger))

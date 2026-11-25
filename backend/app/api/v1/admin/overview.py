from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.errors import AppError
from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.admin.schemas import (
    AdminModelUsageItemOut,
    AdminOverviewOut,
    AdminProviderHealthOut,
)
from app.modules.auth.deps import require_admin
from app.modules.auth.models import User
from app.modules.catalog.models import (
    AiModel,
    AiProvider,
)
from app.modules.credits.models import CreditLedger, CreditReservation
from app.modules.jobs.models import Job
from app.modules.jobs.service import ACTIVE_JOB_STATUSES
from app.modules.storage.oss import load_storage
from app.modules.studio.models import Project

logger = structlog.get_logger(__name__)
router = APIRouter()


CN_TZ = timezone(timedelta(hours=8))

def _business_window_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    """按东八区自然日计算今日零点与近 7 日（含今日共 7 天）起始时间（UTC）。"""
    current_cn = (now or datetime.now(UTC)).astimezone(CN_TZ)
    today_cn = current_cn.replace(hour=0, minute=0, second=0, microsecond=0)
    return today_cn.astimezone(UTC), (today_cn - timedelta(days=6)).astimezone(UTC)

def _merge_top_model_usage(
    media_rows: list[tuple[str, str, int, int, int, Decimal]],
    text_rows: list[tuple[str | None, int, Decimal]],
    models_by_id: dict[str, tuple[str, str]],
    *,
    limit: int = 10,
) -> list[AdminModelUsageItemOut]:
    stats: dict[str, dict[str, Any]] = {}

    def _resolve_media_type(model_id: str, fallback: str) -> Literal["text", "image", "video"]:
        meta = models_by_id.get(model_id)
        candidate = meta[1] if meta else fallback
        if candidate == "video":
            return "video"
        if candidate == "image":
            return "image"
        return "text"

    def _ensure_bucket(model_id: str, fallback_media_type: str) -> dict[str, Any]:
        bucket = stats.get(model_id)
        if bucket is None:
            meta = models_by_id.get(model_id)
            bucket = {
                "model_id": model_id,
                "display_name": meta[0] if meta and meta[0] else model_id,
                "media_type": _resolve_media_type(model_id, fallback_media_type),
                "call_count": 0,
                "succeeded_count": 0,
                "failed_count": 0,
                "credits_spent": Decimal("0.0000"),
            }
            stats[model_id] = bucket
        return bucket

    for model_id, business_type, call_count, succeeded_count, failed_count, credits_spent in media_rows:
        clean_id = (model_id or "").strip()
        if not clean_id:
            continue
        bucket = _ensure_bucket(clean_id, business_type)
        bucket["call_count"] += int(call_count or 0)
        bucket["succeeded_count"] += int(succeeded_count or 0)
        bucket["failed_count"] += int(failed_count or 0)
        bucket["credits_spent"] += Decimal(str(credits_spent or 0))

    for model_id, call_count, credits_spent in text_rows:
        clean_id = (model_id or "").strip()
        if not clean_id:
            continue
        bucket = _ensure_bucket(clean_id, "text")
        count_val = int(call_count or 0)
        bucket["call_count"] += count_val
        bucket["succeeded_count"] += count_val
        bucket["credits_spent"] += Decimal(str(credits_spent or 0))

    ranked = sorted(
        stats.values(),
        key=lambda item: (-item["call_count"], -item["credits_spent"], item["model_id"]),
    )[: max(1, limit)]

    return [
        AdminModelUsageItemOut(
            model_id=item["model_id"],
            display_name=item["display_name"],
            media_type=item["media_type"],
            call_count=item["call_count"],
            succeeded_count=item["succeeded_count"],
            failed_count=item["failed_count"],
            credits_spent=item["credits_spent"].quantize(Decimal("0.0001")),
        )
        for item in ranked
    ]

@router.get("/overview", response_model=ApiResponse[AdminOverviewOut])
async def admin_overview(
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminOverviewOut]:
    now_utc = datetime.now(UTC)
    today_start, seven_days_start = _business_window_bounds(now_utc)

    total_users = int(await session.scalar(select(func.count()).select_from(User)) or 0)
    active_users = int(
        await session.scalar(select(func.count()).select_from(User).where(User.status == "active")) or 0
    )
    operator_count = int(
        await session.scalar(select(func.count()).select_from(User).where(User.role == "operator")) or 0
    )
    admin_count = int(
        await session.scalar(select(func.count()).select_from(User).where(User.role == "admin")) or 0
    )
    new_users_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(case((User.created_at >= today_start, 1), else_=0)), 0),
                func.count(User.id),
            ).where(User.created_at >= seven_days_start)
        )
    ).one()
    new_users_today = int(new_users_row[0] or 0)
    new_users_7d = int(new_users_row[1] or 0)

    active_projects = int(
        await session.scalar(select(func.count()).select_from(Project).where(Project.status == "active")) or 0
    )
    archived_projects = int(
        await session.scalar(select(func.count()).select_from(Project).where(Project.status == "archived"))
        or 0
    )
    running_jobs = int(
        await session.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status.in_(ACTIVE_JOB_STATUSES))
        )
        or 0
    )
    review_jobs = int(
        await session.scalar(select(func.count()).select_from(Job).where(Job.status == "review")) or 0
    )
    since = now_utc - timedelta(hours=24)
    failed_jobs_24h = int(
        await session.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status == "failed", Job.created_at >= since)
        )
        or 0
    )
    job_completed_at = func.coalesce(Job.finished_at, Job.created_at)
    succeeded_jobs_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(case((job_completed_at >= today_start, 1), else_=0)), 0),
                func.count(Job.id),
            ).where(Job.status == "succeeded", job_completed_at >= seven_days_start)
        )
    ).one()
    jobs_succeeded_today = int(succeeded_jobs_row[0] or 0)
    jobs_succeeded_7d = int(succeeded_jobs_row[1] or 0)

    total_balance = Decimal(
        await session.scalar(select(func.coalesce(func.sum(User.balance), Decimal("0.0000")))) or 0
    )
    total_frozen = Decimal(
        await session.scalar(select(func.coalesce(func.sum(User.frozen), Decimal("0.0000")))) or 0
    )

    spent_expr = case(
        (CreditLedger.operation == "llm_consume", -CreditLedger.balance_change),
        (CreditLedger.operation == "settle", -CreditLedger.frozen_change),
        else_=Decimal("0.0000"),
    )
    spent_row = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (CreditLedger.created_at >= today_start, spent_expr),
                            else_=Decimal("0.0000"),
                        )
                    ),
                    Decimal("0.0000"),
                ),
                func.coalesce(func.sum(spent_expr), Decimal("0.0000")),
            ).where(
                CreditLedger.created_at >= seven_days_start,
                CreditLedger.operation.in_(("llm_consume", "settle")),
            )
        )
    ).one()
    credits_spent_today = Decimal(str(spent_row[0] or 0)).quantize(Decimal("0.0001"))
    credits_spent_7d = Decimal(str(spent_row[1] or 0)).quantize(Decimal("0.0001"))

    granted_row = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (CreditLedger.created_at >= today_start, CreditLedger.balance_change),
                            else_=Decimal("0.0000"),
                        )
                    ),
                    Decimal("0.0000"),
                ),
                func.coalesce(func.sum(CreditLedger.balance_change), Decimal("0.0000")),
            ).where(
                CreditLedger.created_at >= seven_days_start,
                CreditLedger.operation.in_(("grant", "adjust", "redeem")),
                CreditLedger.balance_change > 0,
            )
        )
    ).one()
    credits_granted_today = Decimal(str(granted_row[0] or 0)).quantize(Decimal("0.0001"))
    credits_granted_7d = Decimal(str(granted_row[1] or 0)).quantize(Decimal("0.0001"))

    media_usage_rows = [
        (
            str(row[0]),
            str(row[1]),
            int(row[2] or 0),
            int(row[3] or 0),
            int(row[4] or 0),
            Decimal(str(row[5] or 0)),
        )
        for row in (
            await session.execute(
                select(
                    CreditReservation.model_id,
                    CreditReservation.business_type,
                    func.count(CreditReservation.id),
                    func.coalesce(
                        func.sum(case((CreditReservation.status == "settled", 1), else_=0)), 0
                    ),
                    func.coalesce(
                        func.sum(case((CreditReservation.status == "released", 1), else_=0)), 0
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    CreditReservation.status == "settled",
                                    func.coalesce(CreditReservation.consumed, CreditReservation.amount),
                                ),
                                else_=Decimal("0.0000"),
                            )
                        ),
                        Decimal("0.0000"),
                    ),
                )
                .where(CreditReservation.created_at >= seven_days_start)
                .group_by(CreditReservation.model_id, CreditReservation.business_type)
            )
        ).all()
    ]

    llm_model_expr = func.coalesce(
        CreditLedger.token_usage["modelId"].astext,
        CreditLedger.token_usage["model"].astext,
    )
    text_usage_rows = [
        (
            str(row[0]) if row[0] is not None else None,
            int(row[1] or 0),
            Decimal(str(row[2] or 0)),
        )
        for row in (
            await session.execute(
                select(
                    llm_model_expr,
                    func.count(CreditLedger.id),
                    func.coalesce(func.sum(-CreditLedger.balance_change), Decimal("0.0000")),
                )
                .where(
                    CreditLedger.operation == "llm_consume",
                    CreditLedger.created_at >= seven_days_start,
                )
                .group_by(llm_model_expr)
            )
        ).all()
    ]

    referenced_model_ids = {
        mid for mid, *_ in media_usage_rows if mid
    } | {
        mid for mid, *_ in text_usage_rows if mid
    }
    models_by_id: dict[str, tuple[str, str]] = {}
    if referenced_model_ids:
        model_rows = (
            await session.execute(
                select(AiModel.id, AiModel.display_name, AiModel.media_type).where(
                    AiModel.id.in_(referenced_model_ids)
                )
            )
        ).all()
        models_by_id = {str(m[0]): (str(m[1]), str(m[2])) for m in model_rows}

    top_models_7d = _merge_top_model_usage(
        media_usage_rows,
        text_usage_rows,
        models_by_id,
        limit=10,
    )

    oss_ok = True
    try:
        await load_storage(session)
    except AppError:
        oss_ok = False

    providers = list(
        await session.scalars(
            select(AiProvider).options(undefer(AiProvider.api_key)).order_by(AiProvider.id)
        )
    )
    provider_items = [
        AdminProviderHealthOut(
            key=p.key,
            display_name=p.display_name,
            adapter=p.adapter,
            base_url=p.base_url,
            enabled=p.enabled,
            has_api_key=bool((p.api_key or "").strip()),
        )
        for p in providers
    ]

    return ApiResponse(
        data=AdminOverviewOut(
            total_users=total_users,
            active_users=active_users,
            operator_count=operator_count,
            admin_count=admin_count,
            new_users_today=new_users_today,
            new_users_7d=new_users_7d,
            active_projects=active_projects,
            archived_projects=archived_projects,
            running_jobs=running_jobs,
            review_jobs=review_jobs,
            failed_jobs_24h=failed_jobs_24h,
            jobs_succeeded_today=jobs_succeeded_today,
            jobs_succeeded_7d=jobs_succeeded_7d,
            total_balance=total_balance,
            total_frozen=total_frozen,
            credits_spent_today=credits_spent_today,
            credits_spent_7d=credits_spent_7d,
            credits_granted_today=credits_granted_today,
            credits_granted_7d=credits_granted_7d,
            oss_configured=oss_ok,
            providers=provider_items,
            top_models_7d=top_models_7d,
        )
    )

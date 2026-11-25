from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import enforce_rate_limit, extract_client_ip
from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.auth.deps import get_current_user
from app.modules.auth.models import User
from app.modules.credits.redeem_service import redeem_code_for_user
from app.modules.credits.schemas import (
    CreditBalanceOut,
    CreditBillListOut,
    CreditLedgerListOut,
    CreditSummaryOut,
    RedeemCodeRequest,
    RedeemCodeResultOut,
)
from app.modules.credits.service import (
    get_user_credit_summary,
    list_enriched_user_ledgers,
    list_user_bills,
)
from app.modules.settings.service import get_redeem_purchase_url

router = APIRouter(prefix="/credits", tags=["credits"])


@router.get("/balance", response_model=ApiResponse[CreditBalanceOut])
async def get_balance(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CreditBalanceOut]:
    purchase_url = await get_redeem_purchase_url(session)
    return ApiResponse(
        data=CreditBalanceOut(
            balance=user.balance,
            frozen=user.frozen,
            usage_multiplier=user.usage_multiplier,
            redeem_purchase_url=purchase_url,
        )
    )


CREDITS_REDEEM_IP_LIMIT = 20
CREDITS_REDEEM_IP_WINDOW = 300
CREDITS_REDEEM_USER_LIMIT = 10
CREDITS_REDEEM_USER_WINDOW = 300


@router.post("/redeem", response_model=ApiResponse[RedeemCodeResultOut])
async def redeem_credits(
    body: RedeemCodeRequest,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[RedeemCodeResultOut]:
    redis = getattr(request.app.state, "redis", None)
    settings = getattr(request.app.state, "settings", None)
    client_ip = extract_client_ip(request, settings)
    await enforce_rate_limit(
        redis,
        settings,
        scope="credits_redeem_ip",
        identifier=client_ip,
        limit=CREDITS_REDEEM_IP_LIMIT,
        window_seconds=CREDITS_REDEEM_IP_WINDOW,
        message="兑换请求过于频繁，请稍后再试",
    )
    await enforce_rate_limit(
        redis,
        settings,
        scope="credits_redeem_user",
        identifier=str(user.id),
        limit=CREDITS_REDEEM_USER_LIMIT,
        window_seconds=CREDITS_REDEEM_USER_WINDOW,
        message="兑换尝试过于频繁，请 5 分钟后再试",
    )
    code_row, ledger = await redeem_code_for_user(
        session,
        user_id=user.id,
        raw_code=body.code,
        redis=redis,
        settings=settings,
    )
    await session.commit()
    return ApiResponse(
        data=RedeemCodeResultOut(
            credits=code_row.credits,
            balance=ledger.balance_after,
            batch_name=code_row.batch_name,
            redeemed_at=ledger.created_at or datetime.now(UTC),
        )
    )


@router.get("/summary", response_model=ApiResponse[CreditSummaryOut])
async def get_summary(
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CreditSummaryOut]:
    summary = await get_user_credit_summary(
        session,
        user=user,
        start_at=start_at,
        end_at=end_at,
    )
    return ApiResponse(data=summary)


@router.get("/bills", response_model=ApiResponse[CreditBillListOut])
async def get_bills(
    category: Literal["text", "image", "video", "income"] | None = Query(default=None),
    status: Literal["charged", "frozen", "refunded", "credited"] | None = Query(default=None),
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    keyword: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CreditBillListOut]:
    items, total = await list_user_bills(
        session,
        user_id=user.id,
        category=category,
        status=status,
        start_at=start_at,
        end_at=end_at,
        keyword=keyword,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(data=CreditBillListOut(items=items, total=total))


@router.get("/ledgers", response_model=ApiResponse[CreditLedgerListOut])
async def get_ledgers(
    operation: Literal["grant", "freeze", "settle", "release", "llm_consume", "adjust", "redeem"]
    | None = Query(default=None),
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    keyword: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[CreditLedgerListOut]:
    items, total = await list_enriched_user_ledgers(
        session,
        user_id=user.id,
        operation=operation,
        start_at=start_at,
        end_at=end_at,
        keyword=keyword,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(data=CreditLedgerListOut(items=items, total=total))

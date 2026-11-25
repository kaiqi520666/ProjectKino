import asyncio
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.modules.auth.models import User
from app.modules.credits.models import CreditLedger, CreditReservation, RedeemCode
from app.modules.credits.redeem_service import redeem_code_for_user
from app.modules.credits.service import (
    freeze_media_credits,
    grant_credits,
    release_media_credits,
    settle_media_credits,
)
from app.modules.jobs.models import Job
from app.modules.jobs.service import claim_job_lease, create_job_with_status

pytestmark = pytest.mark.integration


async def _create_user(
    sessions: async_sessionmaker[AsyncSession],
    *,
    email: str,
    balance: Decimal = Decimal("0.0000"),
) -> User:
    async with sessions() as session:
        user = User(
            email=email,
            password_hash="scrypt$test$hash",
            nickname=email.split("@", 1)[0],
            role="user",
            status="active",
            balance=balance,
            frozen=Decimal("0.0000"),
            usage_multiplier=Decimal("1.0000"),
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user


async def test_pg_db_constraints_reject_negative_frozen_and_duplicate_reservation(
    pg_sessions: async_sessionmaker[AsyncSession],
):
    """真实 PG 约束：禁止 frozen < 0，且同一 (business_type, business_id) 仅允许一条冻结记录。"""
    user = await _create_user(pg_sessions, email="constraint@test.local", balance=Decimal("100.0000"))

    async with pg_sessions() as session:
        db_user = await session.scalar(select(User).where(User.id == user.id))
        assert db_user is not None
        db_user.frozen = Decimal("-1.0000")
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    biz_id = uuid4()
    async with pg_sessions() as session:
        session.add(
            CreditReservation(
                user_id=user.id,
                business_type="image",
                business_id=biz_id,
                model_id="img-1",
                amount=Decimal("5.0000"),
                status="frozen",
            )
        )
        await session.commit()

    async with pg_sessions() as session:
        session.add(
            CreditReservation(
                user_id=user.id,
                business_type="image",
                business_id=biz_id,
                model_id="img-1",
                amount=Decimal("5.0000"),
                status="frozen",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()


async def test_pg_concurrent_create_job_with_status_deduplicates_via_savepoint(
    pg_sessions: async_sessionmaker[AsyncSession],
):
    """真实 PG 并发：相同 idempotency_key 并发建单仅落库 1 条，另一条通过 SAVEPOINT 优雅返回原任务。"""
    user = await _create_user(pg_sessions, email="job-idem@test.local", balance=Decimal("10.0000"))
    idem_key = f"script_gen:{user.id}:{uuid4().hex}"

    async def worker() -> tuple[str, bool]:
        async with pg_sessions() as session:
            job, created = await create_job_with_status(
                session,
                user_id=user.id,
                project_id=None,
                job_type="script_generate",
                input_payload={"feedback": ""},
                idempotency_key=idem_key,
            )
            await session.commit()
            return str(job.id), created

    results = await asyncio.gather(worker(), worker(), worker())
    job_ids = {jid for jid, _ in results}
    created_flags = [flag for _, flag in results]

    assert len(job_ids) == 1
    assert created_flags.count(True) == 1
    assert created_flags.count(False) == 2

    async with pg_sessions() as session:
        count = int(
            await session.scalar(
                select(func.count()).select_from(Job).where(Job.idempotency_key == idem_key)
            )
            or 0
        )
        assert count == 1


async def test_pg_concurrent_grant_credits_idempotency_under_row_lock(
    pg_sessions: async_sessionmaker[AsyncSession],
):
    """真实 PG 并发：相同 idempotency_key 并发入账在行锁+二次校验下只入账一次。"""
    user = await _create_user(pg_sessions, email="grant-race@test.local", balance=Decimal("10.0000"))
    idem_key = f"grant:{user.id}:{uuid4().hex}"

    async def do_grant() -> str:
        async with pg_sessions() as session:
            ledger = await grant_credits(
                session,
                user_id=user.id,
                amount=Decimal("25.0000"),
                reason="并发入账测试",
                idempotency_key=idem_key,
            )
            await session.commit()
            return str(ledger.id)

    ledger_ids = await asyncio.gather(do_grant(), do_grant(), do_grant())
    assert len(set(ledger_ids)) == 1

    async with pg_sessions() as session:
        refreshed = await session.scalar(select(User).where(User.id == user.id))
        assert refreshed is not None
        assert refreshed.balance == Decimal("35.0000")
        ledger_count = int(
            await session.scalar(
                select(func.count())
                .select_from(CreditLedger)
                .where(CreditLedger.idempotency_key == idem_key)
            )
            or 0
        )
        assert ledger_count == 1


async def test_pg_concurrent_freeze_prevents_overdraft(
    pg_sessions: async_sessionmaker[AsyncSession],
):
    """真实 PG 并发：余额 100 并发 5 笔各冻结 30，必须精确成功 3 笔、拒绝 2 笔、余额不透支。"""
    user = await _create_user(pg_sessions, email="freeze-race@test.local", balance=Decimal("100.0000"))

    async def try_freeze(idx: int) -> str:
        async with pg_sessions() as session:
            try:
                await freeze_media_credits(
                    session,
                    user_id=user.id,
                    business_type="video",
                    business_id=uuid4(),
                    model_id="seedance-2",
                    amount=Decimal("30.0000"),
                    rate_snapshot={"idx": idx},
                    reason=f"并发冻结 #{idx}",
                )
                await session.commit()
                return "ok"
            except AppError as exc:
                await session.rollback()
                return exc.code

    outcomes = await asyncio.gather(*(try_freeze(i) for i in range(5)))
    assert outcomes.count("ok") == 3
    assert outcomes.count("insufficient_credits") == 2

    async with pg_sessions() as session:
        refreshed = await session.scalar(select(User).where(User.id == user.id))
        assert refreshed is not None
        assert refreshed.balance == Decimal("10.0000")
        assert refreshed.frozen == Decimal("90.0000")


async def test_pg_full_credit_lifecycle_settle_and_release_idempotent(
    pg_sessions: async_sessionmaker[AsyncSession],
):
    """真实 PG 资金闭环：grant -> freeze -> settle 与 freeze -> release，并验证重放幂等。"""
    user = await _create_user(pg_sessions, email="lifecycle@test.local", balance=Decimal("0.0000"))

    async with pg_sessions() as session:
        await grant_credits(
            session,
            user_id=user.id,
            amount=Decimal("50.0000"),
            reason="初始充值",
            idempotency_key=f"init:{user.id}",
        )
        res_settle = await freeze_media_credits(
            session,
            user_id=user.id,
            business_type="image",
            business_id=uuid4(),
            model_id="img-1",
            amount=Decimal("12.5000"),
            rate_snapshot={},
            reason="生图冻结",
        )
        res_release = await freeze_media_credits(
            session,
            user_id=user.id,
            business_type="video",
            business_id=uuid4(),
            model_id="vid-1",
            amount=Decimal("20.0000"),
            rate_snapshot={},
            reason="视频冻结",
        )
        await session.commit()

    async with pg_sessions() as session:
        s1 = await settle_media_credits(session, reservation_id=res_settle.id, reason="生图成功结算")
        s2 = await settle_media_credits(session, reservation_id=res_settle.id, reason="重复结算")
        r1 = await release_media_credits(session, reservation_id=res_release.id, reason="视频失败退款")
        r2 = await release_media_credits(session, reservation_id=res_release.id, reason="重复退款")
        await session.commit()
        assert s1.status == "settled" and s2.status == "settled"
        assert r1.status == "released" and r2.status == "released"

    async with pg_sessions() as session:
        refreshed = await session.scalar(select(User).where(User.id == user.id))
        assert refreshed is not None
        assert refreshed.balance == Decimal("37.5000")
        assert refreshed.frozen == Decimal("0.0000")


async def test_pg_concurrent_redeem_code_exhaustion_and_same_user_dedup(
    pg_sessions: async_sessionmaker[AsyncSession],
):
    """真实 PG 并发：单次卡密多用户争抢仅 1 人成功；多次卡密同用户并发仅成功 1 次。"""
    u1 = await _create_user(pg_sessions, email="redeem-u1@test.local")
    u2 = await _create_user(pg_sessions, email="redeem-u2@test.local")

    async with pg_sessions() as session:
        single_code = RedeemCode(
            code="AAAA-BBBB-CCCC-DDDD-EEEE",
            code_normalized="AAAABBBBCCCCDDDDEEEE",
            batch_name="single",
            credits=Decimal("100.0000"),
            max_uses=1,
            used_count=0,
            status="active",
        )
        multi_code = RedeemCode(
            code="FFFF-GGGG-HHHH-JJJJ-KKKK",
            code_normalized="FFFFGGGGHHHHJJJJKKKK",
            batch_name="multi",
            credits=Decimal("50.0000"),
            max_uses=5,
            used_count=0,
            status="active",
        )
        session.add_all([single_code, multi_code])
        await session.commit()

    async def attempt(uid: int, code: str) -> str:
        async with pg_sessions() as session:
            try:
                await redeem_code_for_user(session, user_id=uid, raw_code=code)
                await session.commit()
                return "ok"
            except AppError as exc:
                await session.rollback()
                return exc.code

    r_single = await asyncio.gather(
        attempt(u1.id, "AAAA-BBBB-CCCC-DDDD-EEEE"),
        attempt(u2.id, "AAAA-BBBB-CCCC-DDDD-EEEE"),
    )
    assert sorted(r_single) == ["ok", "redeem_code_exhausted"]

    r_same_user = await asyncio.gather(
        attempt(u1.id, "FFFF-GGGG-HHHH-JJJJ-KKKK"),
        attempt(u1.id, "FFFF-GGGG-HHHH-JJJJ-KKKK"),
    )
    assert sorted(r_same_user) == ["ok", "redeem_code_already_used_by_user"]


async def test_pg_concurrent_claim_job_lease_grants_exclusively_one_worker(
    pg_sessions: async_sessionmaker[AsyncSession],
):
    """真实 PG 并发：3 个 Worker 同时抢占同一 queued 任务租约，仅 1 个成功。"""
    user = await _create_user(pg_sessions, email="lease@test.local")
    async with pg_sessions() as session:
        job, _ = await create_job_with_status(
            session,
            user_id=user.id,
            project_id=None,
            job_type="script_generate",
            input_payload={},
        )
        await session.commit()
        job_id = job.id

    claims = await asyncio.gather(
        claim_job_lease(pg_sessions, job_id),
        claim_job_lease(pg_sessions, job_id),
        claim_job_lease(pg_sessions, job_id),
    )
    winners = [c for c in claims if c is not None]
    assert len(winners) == 1
    assert winners[0][0].status == "running"
    assert winners[0][1]

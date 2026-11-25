from decimal import Decimal

import pytest

from app.core.errors import AppError
from app.modules.auth.deps import require_admin, require_staff
from app.modules.auth.models import User


def _user(role: str) -> User:
    return User(
        id=1,
        email=f"{role}@framedrama.local",
        password_hash="scrypt:a:b",
        nickname=role,
        role=role,
        status="active",
        balance=Decimal("10.0000"),
        frozen=Decimal("0.0000"),
        usage_multiplier=Decimal("1.0000"),
    )


async def test_role_guards_enforce_admin_and_operator_boundaries():
    admin = _user("admin")
    operator = _user("operator")
    normal = _user("user")

    assert await require_admin(admin) is admin
    with pytest.raises(AppError) as op_err:
        await require_admin(operator)
    assert op_err.value.status_code == 403

    with pytest.raises(AppError) as user_err:
        await require_admin(normal)
    assert user_err.value.status_code == 403

    assert await require_staff(admin) is admin
    assert await require_staff(operator) is operator
    with pytest.raises(AppError) as staff_err:
        await require_staff(normal)
    assert staff_err.value.status_code == 403


def test_admin_batch2_schemas_serialize_camel_case_and_validate_bounds():
    from pydantic import ValidationError

    from app.modules.admin.schemas import (
        AdminModelUpdateRequest,
        AdminRegistrationSettingsUpdate,
        AdminTextPriceInOut,
    )

    req = AdminModelUpdateRequest.model_validate(
        {
            "displayName": "DeepSeek Chat",
            "upstreamModelId": "deepseek-chat",
            "isDefault": True,
            "textPrice": {
                "inputPricePerMillion": "2.0",
                "cachedInputPricePerMillion": "0.2",
                "outputPricePerMillion": "3.0",
            },
        }
    )
    assert req.display_name == "DeepSeek Chat"
    assert req.upstream_model_id == "deepseek-chat"
    assert req.text_price == AdminTextPriceInOut(
        input_price_per_million=Decimal("2.0"),
        cached_input_price_per_million=Decimal("0.2"),
        output_price_per_million=Decimal("3.0"),
    )

    reg = AdminRegistrationSettingsUpdate.model_validate(
        {"initialCredits": "50", "defaultUsageMultiplier": "1.0"}
    )
    assert reg.initial_credits == Decimal("50")
    assert reg.default_usage_multiplier == Decimal("1.0")

    with pytest.raises(ValidationError):
        AdminRegistrationSettingsUpdate.model_validate(
            {"initialCredits": "-1", "defaultUsageMultiplier": "1.0"}
        )


def test_admin_job_filters_compile_user_search_and_date_bounds():
    from datetime import UTC, datetime
    from uuid import uuid4

    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    from app.api.v1.admin import _apply_admin_job_filters
    from app.modules.admin.schemas import AdminJobItemOut
    from app.modules.jobs.models import Job

    dt_from = datetime(2026, 11, 21, 0, 0, tzinfo=UTC)
    dt_to = datetime(2026, 11, 22, 0, 0, tzinfo=UTC)
    stmt = _apply_admin_job_filters(
        select(Job),
        status="failed",
        job_type="script_generate",
        q="  alice  ",
        created_from=dt_from,
        created_to=dt_to,
    )
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled)

    assert "jobs.status =" in sql
    assert "jobs.job_type =" in sql
    assert "users.nickname ILIKE" in sql
    assert "users.email ILIKE" in sql
    assert "jobs.created_at >=" in sql
    assert "jobs.created_at <" in sql
    assert "%alice%" in compiled.params.values()

    item = AdminJobItemOut(
        id=uuid4(),
        user_id=7,
        user_email="alice@framedrama.local",
        user_nickname="Alice",
        job_type="script_generate",
        status="succeeded",
        step_index=1,
        step_total=1,
        step_label="已完成",
        progress=100,
        input_payload={},
        created_at=dt_from,
    )
    dumped = item.model_dump(by_alias=True)
    assert dumped["userNickname"] == "Alice"
    assert dumped["userEmail"] == "alice@framedrama.local"


def test_admin_overview_business_window_and_top_model_ranking():
    from datetime import UTC, datetime

    from app.api.v1.admin import _business_window_bounds, _merge_top_model_usage
    from app.modules.admin.schemas import AdminOverviewOut

    # 2026-11-25 10:30 UTC+8 == 2026-11-25 02:30 UTC -> today_start is 2026-11-24 16:00 UTC
    today_start, seven_days_start = _business_window_bounds(
        datetime(2026, 11, 25, 2, 30, tzinfo=UTC)
    )
    assert today_start == datetime(2026, 11, 24, 16, 0, tzinfo=UTC)
    assert seven_days_start == datetime(2026, 11, 18, 16, 0, tzinfo=UTC)

    ranked = _merge_top_model_usage(
        media_rows=[
            ("seedream-4.5", "image", 12, 10, 2, Decimal("60.0")),
            ("kling-2.6", "video", 5, 4, 1, Decimal("120.5")),
        ],
        text_rows=[
            ("deepseek-chat", 20, Decimal("8.25")),
            (None, 3, Decimal("1.0")),
        ],
        models_by_id={
            "deepseek-chat": ("DeepSeek Chat", "text"),
            "seedream-4.5": ("即梦 4.5", "image"),
            "kling-2.6": ("可灵 2.6", "video"),
        },
        limit=10,
    )
    assert [r.model_id for r in ranked] == ["deepseek-chat", "seedream-4.5", "kling-2.6"]
    assert ranked[0].display_name == "DeepSeek Chat"
    assert ranked[0].media_type == "text"
    assert ranked[0].credits_spent == Decimal("8.2500")
    assert ranked[1].failed_count == 2
    assert ranked[2].media_type == "video"

    overview = AdminOverviewOut(
        total_users=10,
        active_users=9,
        operator_count=1,
        admin_count=1,
        new_users_today=2,
        new_users_7d=6,
        active_projects=4,
        archived_projects=1,
        running_jobs=1,
        review_jobs=0,
        failed_jobs_24h=1,
        jobs_succeeded_today=5,
        jobs_succeeded_7d=22,
        total_balance=Decimal("1000.0000"),
        total_frozen=Decimal("20.0000"),
        credits_spent_today=Decimal("32.5000"),
        credits_spent_7d=Decimal("188.7500"),
        credits_granted_today=Decimal("500.0000"),
        credits_granted_7d=Decimal("1200.0000"),
        oss_configured=True,
        providers=[],
        top_models_7d=ranked,
    )
    payload = overview.model_dump(by_alias=True)
    assert payload["newUsersToday"] == 2
    assert payload["newUsers7d"] == 6
    assert payload["failedJobs24h"] == 1
    assert payload["jobsSucceeded7d"] == 22
    assert payload["creditsSpent7d"] == Decimal("188.7500")
    assert payload["creditsGrantedToday"] == Decimal("500.0000")
    assert payload["creditsGranted7d"] == Decimal("1200.0000")
    assert payload["topModels7d"][0]["modelId"] == "deepseek-chat"


def test_customer_service_qr_url_resolves_dynamically_with_oss():
    from app.modules.settings.service import resolve_customer_service_qr_url
    from app.modules.storage.oss import OssConfig, OssStorage

    storage = OssStorage(
        OssConfig(
            endpoint="https://oss-cn-hangzhou.aliyuncs.com",
            bucket="demo-bucket",
            access_key_id="ak",
            access_key_secret="sk",
            public_domain="https://cdn.framedrama.example",
            prefix="framedrama",
        )
    )
    assert (
        resolve_customer_service_qr_url(
            "framedrama/system/customer-service/qr-1.webp",
            "https://old.example.com/qr-1.webp",
            storage,
        )
        == "https://cdn.framedrama.example/framedrama/system/customer-service/qr-1.webp"
    )
    assert (
        resolve_customer_service_qr_url(
            "framedrama/system/customer-service/qr-1.webp",
            "https://old.example.com/qr-1.webp",
            None,
        )
        == "https://old.example.com/qr-1.webp"
    )
    assert resolve_customer_service_qr_url("", "", storage) == ""




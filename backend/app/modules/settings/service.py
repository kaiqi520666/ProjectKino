from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.settings.models import SystemSetting

DEFAULT_REGISTRATION_SETTINGS: dict[str, Any] = {
    "initial_credits": "0.0000",
    "default_usage_multiplier": "1.0000",
}

DEFAULT_OSS_SETTINGS: dict[str, Any] = {
    "endpoint": "",
    "bucket": "",
    "access_key_id": "",
    "access_key_secret": "",
    "public_base_url": "",
    "prefix": "framedrama",
    "timeout_seconds": 30,
}

DEFAULT_REDEEM_SETTINGS: dict[str, Any] = {
    "purchase_url": "",
}

CUSTOMER_SERVICE_SETTING_KEY = "site.customer_service"
SYSTEM_CUSTOMER_SERVICE_CATEGORY = "customer-service"
DEFAULT_CUSTOMER_SERVICE_SETTINGS: dict[str, Any] = {
    "qr_image_key": "",
    "qr_image_url": "",
}

LOGIN_SETTINGS_KEY = "auth.sessions"
DEFAULT_LOGIN_SETTINGS: dict[str, Any] = {
    "allow_concurrent_login": False,
}

TURNSTILE_SETTINGS_KEY = "auth.turnstile"
DEFAULT_TURNSTILE_SETTINGS: dict[str, Any] = {
    "enabled": False,
    "site_key": "",
    "secret_key": "",
}


async def get_setting(
    session: AsyncSession,
    key: str,
    default: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row = await session.scalar(select(SystemSetting).where(SystemSetting.key == key))
    base = dict(default or {})
    if row is not None and isinstance(row.value, dict):
        base.update(row.value)
    return base


async def upsert_setting(
    session: AsyncSession,
    key: str,
    value: dict[str, Any],
) -> SystemSetting:
    row = await session.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if row is None:
        row = SystemSetting(key=key, value=dict(value))
        session.add(row)
    else:
        row.value = dict(value)
    await session.flush()
    return row


async def get_registration_policy(session: AsyncSession) -> tuple[Decimal, Decimal]:
    cfg = await get_setting(session, "registration", DEFAULT_REGISTRATION_SETTINGS)
    initial_credits = Decimal(str(cfg.get("initial_credits", "0")))
    multiplier = Decimal(str(cfg.get("default_usage_multiplier", "1")))
    if initial_credits < 0:
        initial_credits = Decimal("0")
    if multiplier <= 0:
        multiplier = Decimal("1")
    return initial_credits, multiplier


async def get_redeem_purchase_url(session: AsyncSession) -> str:
    cfg = await get_setting(session, "redeem", DEFAULT_REDEEM_SETTINGS)
    raw = str(cfg.get("purchase_url") or "").strip()
    if raw and raw.startswith(("http://", "https://")):
        return raw
    return ""


async def set_redeem_purchase_url(session: AsyncSession, url: str) -> str:
    cleaned = url.strip()
    if cleaned:
        if len(cleaned) > 500 or not cleaned.startswith(("http://", "https://")):
            from app.core.errors import AppError

            raise AppError(400, "invalid_purchase_url", "购买链接必须以 http:// 或 https:// 开头")
    await upsert_setting(session, "redeem", {"purchase_url": cleaned})
    return cleaned


async def get_customer_service_config(session: AsyncSession) -> tuple[str, str]:
    cfg = await get_setting(session, CUSTOMER_SERVICE_SETTING_KEY, DEFAULT_CUSTOMER_SERVICE_SETTINGS)
    qr_key = str(cfg.get("qr_image_key") or cfg.get("qrImageKey") or "").strip()
    qr_url = str(cfg.get("qr_image_url") or cfg.get("qrImageUrl") or "").strip()
    return qr_key, qr_url


def resolve_customer_service_qr_url(
    qr_image_key: str,
    qr_image_url: str,
    storage: Any,
) -> str:
    clean_key = qr_image_key.strip()
    clean_url = qr_image_url.strip()
    if storage is not None and clean_key:
        return str(storage.public_url(clean_key))
    if clean_url.startswith(("http://", "https://", "/")):
        return clean_url
    return ""


async def set_customer_service_config(
    session: AsyncSession,
    *,
    qr_image_key: str,
    qr_image_url: str,
) -> tuple[str, str, str | None]:
    from app.core.errors import AppError

    clean_key = qr_image_key.strip()
    clean_url = qr_image_url.strip()

    if clean_key or clean_url:
        if not clean_key or not clean_url:
            raise AppError(400, "customer_service_incomplete", "保存客服二维码时需同时提供路径与访问地址")
        if not clean_url.startswith(("http://", "https://")):
            raise AppError(400, "invalid_qr_url", "客服二维码地址必须以 http:// 或 https:// 开头")

    old_key, _ = await get_customer_service_config(session)
    cleanup_key = old_key if (old_key and old_key != clean_key) else None

    await upsert_setting(
        session,
        CUSTOMER_SERVICE_SETTING_KEY,
        {"qr_image_key": clean_key, "qr_image_url": clean_url},
    )
    return clean_key, clean_url, cleanup_key


async def get_login_policy(session: AsyncSession) -> bool:
    """返回是否允许同一账号多端同时登录（默认 False，新登录失效旧会话）。"""
    cfg = await get_setting(session, LOGIN_SETTINGS_KEY, DEFAULT_LOGIN_SETTINGS)
    raw = cfg.get("allow_concurrent_login")
    if raw is None:
        raw = cfg.get("allowConcurrentLogin", False)
    return bool(raw)


async def set_login_policy(session: AsyncSession, *, allow_concurrent_login: bool) -> bool:
    flag = bool(allow_concurrent_login)
    await upsert_setting(
        session,
        LOGIN_SETTINGS_KEY,
        {"allow_concurrent_login": flag},
    )
    return flag

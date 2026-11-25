import re
from dataclasses import dataclass

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.settings.service import (
    DEFAULT_TURNSTILE_SETTINGS,
    TURNSTILE_SETTINGS_KEY,
    get_setting,
    upsert_setting,
)

TURNSTILE_SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
_KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{0,256}$")


@dataclass(frozen=True, slots=True)
class TurnstileConfig:
    enabled: bool = False
    site_key: str = ""
    secret_key: str = ""

    @property
    def has_secret_key(self) -> bool:
        return bool(self.secret_key)


def _validate_key_format(value: str, label: str) -> str:
    cleaned = value.strip()
    if not _KEY_PATTERN.fullmatch(cleaned):
        raise AppError(400, "invalid_turnstile_key", f"{label}格式无效")
    return cleaned


async def get_turnstile_config(session: AsyncSession) -> TurnstileConfig:
    cfg = await get_setting(session, TURNSTILE_SETTINGS_KEY, DEFAULT_TURNSTILE_SETTINGS)
    enabled = bool(cfg.get("enabled", False))
    site_key = str(cfg.get("site_key") or cfg.get("siteKey") or "").strip()
    secret_key = str(cfg.get("secret_key") or cfg.get("secretKey") or "").strip()
    return TurnstileConfig(enabled=enabled, site_key=site_key, secret_key=secret_key)


async def save_turnstile_config(
    session: AsyncSession,
    *,
    enabled: bool,
    site_key: str,
    secret_key: str | None = None,
) -> TurnstileConfig:
    existing = await get_turnstile_config(session)
    clean_site_key = _validate_key_format(site_key, "站点密钥（Site Key）")
    incoming_secret = (secret_key or "").strip()
    clean_secret_key = (
        _validate_key_format(incoming_secret, "密钥（Secret Key）")
        if incoming_secret
        else existing.secret_key
    )

    if enabled and not (clean_site_key and clean_secret_key):
        raise AppError(
            400,
            "turnstile_keys_required",
            "启用人机验证前请填写站点密钥（Site Key）与密钥（Secret Key）",
        )

    await upsert_setting(
        session,
        TURNSTILE_SETTINGS_KEY,
        {
            "enabled": bool(enabled),
            "site_key": clean_site_key,
            "secret_key": clean_secret_key,
        },
    )
    return TurnstileConfig(
        enabled=bool(enabled),
        site_key=clean_site_key,
        secret_key=clean_secret_key,
    )


async def verify_turnstile_token(
    session: AsyncSession,
    *,
    token: str | None,
    action: str,
    remote_ip: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    cfg = await get_turnstile_config(session)
    if not cfg.enabled:
        return
    if not cfg.site_key or not cfg.secret_key:
        raise AppError(503, "turnstile_misconfigured", "人机验证配置无效，请联系管理员")

    clean_token = (token or "").strip()
    if not clean_token:
        raise AppError(422, "turnstile_required", "请先完成人机验证")

    form_data: dict[str, str] = {
        "secret": cfg.secret_key,
        "response": clean_token,
    }
    if remote_ip and remote_ip != "unknown":
        form_data["remoteip"] = remote_ip

    try:
        if http_client is not None:
            reply = await http_client.post(
                TURNSTILE_SITEVERIFY_URL,
                data=form_data,
                timeout=10.0,
            )
        else:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
                reply = await client.post(TURNSTILE_SITEVERIFY_URL, data=form_data)
        reply.raise_for_status()
        result = reply.json()
    except (httpx.HTTPError, ValueError):
        raise AppError(503, "turnstile_unavailable", "人机验证服务暂时不可用，请重试") from None

    if not isinstance(result, dict):
        raise AppError(503, "turnstile_unavailable", "人机验证服务暂时不可用，请重试")

    if result.get("success") is not True or result.get("action") != action:
        raise AppError(422, "turnstile_failed", "人机验证失败或已过期，请重新验证")

from hashlib import sha256
from typing import Any

from fastapi import Request

from app.core.config import Settings
from app.core.errors import AppError

DEFAULT_REDIS_PREFIX = "framedrama:"


def extract_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        first_hop = forwarded.split(",", 1)[0].strip()
        if first_hop:
            return first_hop[:64]

    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip[:64]

    if request.client and request.client.host:
        return str(request.client.host).strip()[:64] or "unknown"

    return "unknown"


def _rate_limit_key(settings: Settings | None, scope: str, identifier: str) -> str:
    prefix = settings.redis_key_prefix if settings is not None else DEFAULT_REDIS_PREFIX
    normalized = identifier.strip().lower()
    digest = sha256(normalized.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}rl:{scope}:{digest}"


async def _resolve_retry_after(redis: Any, key: str, fallback_seconds: int) -> int:
    ttl_fn = getattr(redis, "ttl", None)
    if callable(ttl_fn):
        try:
            ttl = int(await ttl_fn(key))
            if ttl > 0:
                return ttl
        except Exception:
            pass
    return max(1, int(fallback_seconds))


def _raise_rate_limited(message: str, retry_after: int) -> None:
    raise AppError(
        429,
        "rate_limited",
        message,
        details={"retryAfter": retry_after},
        headers={"Retry-After": str(retry_after)},
    )


async def check_rate_limit(
    redis: Any,
    settings: Settings | None,
    *,
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int,
    message: str,
) -> None:
    """只读校验当前计数是否已达到上限（适用于仅统计失败次数的场景）。"""
    if redis is None or limit <= 0 or window_seconds <= 0:
        return
    get_fn = getattr(redis, "get", None)
    if not callable(get_fn):
        return
    key = _rate_limit_key(settings, scope, identifier)
    raw = await get_fn(key)
    if raw is None:
        return
    try:
        current = int(raw)
    except (TypeError, ValueError):
        return
    if current >= limit:
        retry_after = await _resolve_retry_after(redis, key, window_seconds)
        _raise_rate_limited(message, retry_after)


async def record_rate_limit_hit(
    redis: Any,
    settings: Settings | None,
    *,
    scope: str,
    identifier: str,
    window_seconds: int,
) -> int:
    """累加一次计数并在首次写入时设置固定窗口过期时间。"""
    if redis is None or window_seconds <= 0:
        return 0
    incr_fn = getattr(redis, "incr", None)
    if not callable(incr_fn):
        return 0
    key = _rate_limit_key(settings, scope, identifier)
    count = int(await incr_fn(key))
    if count == 1:
        expire_fn = getattr(redis, "expire", None)
        if callable(expire_fn):
            await expire_fn(key, window_seconds)
    return count


async def enforce_rate_limit(
    redis: Any,
    settings: Settings | None,
    *,
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int,
    message: str,
) -> int:
    """计数并校验是否超限，超限抛出 429 AppError。"""
    if redis is None or limit <= 0 or window_seconds <= 0:
        return 0
    count = await record_rate_limit_hit(
        redis,
        settings,
        scope=scope,
        identifier=identifier,
        window_seconds=window_seconds,
    )
    if count > limit:
        key = _rate_limit_key(settings, scope, identifier)
        retry_after = await _resolve_retry_after(redis, key, window_seconds)
        _raise_rate_limited(message, retry_after)
    return count


async def clear_rate_limit(
    redis: Any,
    settings: Settings | None,
    *,
    scope: str,
    identifier: str,
) -> None:
    if redis is None:
        return
    delete_fn = getattr(redis, "delete", None)
    if not callable(delete_fn):
        return
    key = _rate_limit_key(settings, scope, identifier)
    await delete_fn(key)

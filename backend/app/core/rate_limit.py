import ipaddress
from collections.abc import Sequence
from hashlib import sha256
from typing import Any

from fastapi import Request

from app.core.config import Settings
from app.core.errors import AppError

DEFAULT_REDIS_PREFIX = "framedrama:"
DEFAULT_TRUSTED_PROXIES: tuple[str, ...] = ("127.0.0.1", "::1")


def _is_trusted_proxy(peer_ip: str, trusted_proxies: Sequence[str]) -> bool:
    cleaned = peer_ip.strip()
    if not cleaned or not trusted_proxies:
        return False
    try:
        peer_addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return cleaned in trusted_proxies
    if isinstance(peer_addr, ipaddress.IPv6Address) and peer_addr.ipv4_mapped is not None:
        peer_addr = peer_addr.ipv4_mapped
    for raw_entry in trusted_proxies:
        entry = str(raw_entry).strip()
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            if cleaned == entry:
                return True
            continue
        if peer_addr.version == network.version and peer_addr in network:
            return True
    return False


def _resolve_trusted_proxies(
    request: Request,
    settings: Settings | None = None,
    trusted_proxies: Sequence[str] | None = None,
) -> Sequence[str]:
    if trusted_proxies is not None:
        return trusted_proxies
    cfg = settings
    if cfg is None:
        app = request.scope.get("app") if hasattr(request, "scope") else None
        state = getattr(app, "state", None)
        cfg = getattr(state, "settings", None)
    if cfg is not None and hasattr(cfg, "trusted_proxies"):
        return cfg.trusted_proxies
    return DEFAULT_TRUSTED_PROXIES


def extract_client_ip(
    request: Request,
    settings: Settings | None = None,
    *,
    trusted_proxies: Sequence[str] | None = None,
) -> str:
    peer_ip = (
        str(request.client.host).strip()[:64]
        if request.client and request.client.host
        else ""
    )
    if not peer_ip:
        return "unknown"

    proxies = _resolve_trusted_proxies(request, settings=settings, trusted_proxies=trusted_proxies)
    if not _is_trusted_proxy(peer_ip, proxies):
        return peer_ip

    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        hops = [part.strip()[:64] for part in forwarded.split(",") if part.strip()]
        if hops:
            # 从右向左跳过受信任代理节点，取最右侧非受信任 IP，防止客户端前置伪造 XFF 绕过限流。
            for hop in reversed(hops):
                if not _is_trusted_proxy(hop, proxies):
                    return hop
            return hops[0]

    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip[:64]

    return peer_ip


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

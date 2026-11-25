from types import SimpleNamespace

import pytest
from starlette.requests import Request

from app.core.errors import AppError
from app.core.rate_limit import (
    check_rate_limit,
    clear_rate_limit,
    enforce_rate_limit,
    extract_client_ip,
    record_rate_limit_hit,
)


class FakeRateLimitRedis:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, key: str) -> str | None:
        val = self.counts.get(key)
        return None if val is None else str(val)

    async def incr(self, key: str) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        return True

    async def ttl(self, key: str) -> int:
        return self.ttls.get(key, -1)

    async def delete(self, key: str) -> int:
        existed = key in self.counts
        self.counts.pop(key, None)
        self.ttls.pop(key, None)
        return 1 if existed else 0


def _make_request(
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
    client_host: str = "127.0.0.1",
) -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": headers or [],
        "client": (client_host, 12345),
    }
    return Request(scope)


def test_extract_client_ip_prefers_forwarded_headers():
    # 受信任本地反代：从右向左取最右侧非受信任 IP，避免客户端前置伪造 XFF。
    req_xff_spoof = _make_request(
        headers=[(b"x-forwarded-for", b"1.1.1.1, 203.0.113.9"), (b"x-real-ip", b"198.51.100.7")],
        client_host="127.0.0.1",
    )
    assert extract_client_ip(req_xff_spoof) == "203.0.113.9"

    # 多层代理：将内网负载均衡网段加入 trusted_proxies 后可穿透至真实客户端 IP。
    req_xff_multi_hop = _make_request(
        headers=[(b"x-forwarded-for", b"203.0.113.9, 10.0.0.1")],
        client_host="127.0.0.1",
    )
    assert (
        extract_client_ip(req_xff_multi_hop, trusted_proxies=["127.0.0.1", "10.0.0.0/8"])
        == "203.0.113.9"
    )

    req_real = _make_request(
        headers=[(b"x-real-ip", b"198.51.100.7")],
        client_host="127.0.0.1",
    )
    assert extract_client_ip(req_real) == "198.51.100.7"

    req_direct = _make_request(client_host="192.0.2.15")
    assert extract_client_ip(req_direct) == "192.0.2.15"


def test_extract_client_ip_ignores_spoofed_headers_from_untrusted_peer():
    req_spoofed = _make_request(
        headers=[
            (b"x-forwarded-for", b"203.0.113.99"),
            (b"x-real-ip", b"203.0.113.88"),
        ],
        client_host="198.51.100.50",
    )
    assert extract_client_ip(req_spoofed) == "198.51.100.50"

    # 显式清空 trusted_proxies 时，即使来自 127.0.0.1 也不信任转发头。
    req_no_proxy = _make_request(
        headers=[(b"x-forwarded-for", b"203.0.113.99")],
        client_host="127.0.0.1",
    )
    settings_no_proxy = SimpleNamespace(trusted_proxies=[])
    assert extract_client_ip(req_no_proxy, settings_no_proxy) == "127.0.0.1"  # type: ignore[arg-type]


async def test_enforce_rate_limit_blocks_after_threshold_with_retry_after():
    redis = FakeRateLimitRedis()
    settings = SimpleNamespace(redis_key_prefix="test:")

    assert await enforce_rate_limit(
        redis,
        settings,  # type: ignore[arg-type]
        scope="credits_redeem_user",
        identifier="42",
        limit=2,
        window_seconds=300,
        message="兑换过于频繁",
    ) == 1
    assert await enforce_rate_limit(
        redis,
        settings,  # type: ignore[arg-type]
        scope="credits_redeem_user",
        identifier="42",
        limit=2,
        window_seconds=300,
        message="兑换过于频繁",
    ) == 2

    with pytest.raises(AppError) as exc_info:
        await enforce_rate_limit(
            redis,
            settings,  # type: ignore[arg-type]
            scope="credits_redeem_user",
            identifier="42",
            limit=2,
            window_seconds=300,
            message="兑换过于频繁",
        )

    assert exc_info.value.status_code == 429
    assert exc_info.value.code == "rate_limited"
    assert exc_info.value.details == {"retryAfter": 300}
    assert exc_info.value.headers == {"Retry-After": "300"}

    # Different account identifier remains unaffected.
    assert await enforce_rate_limit(
        redis,
        settings,  # type: ignore[arg-type]
        scope="credits_redeem_user",
        identifier="43",
        limit=2,
        window_seconds=300,
        message="兑换过于频繁",
    ) == 1


async def test_login_failure_counter_blocks_and_clears_on_success():
    redis = FakeRateLimitRedis()
    settings = SimpleNamespace(redis_key_prefix="test:")

    for _ in range(3):
        await record_rate_limit_hit(
            redis,
            settings,  # type: ignore[arg-type]
            scope="auth_login_email_fail",
            identifier="User@Example.COM",
            window_seconds=600,
        )

    # Case-insensitive email normalization triggers block.
    with pytest.raises(AppError) as blocked:
        await check_rate_limit(
            redis,
            settings,  # type: ignore[arg-type]
            scope="auth_login_email_fail",
            identifier="user@example.com",
            limit=3,
            window_seconds=600,
            message="密码连续错误次数过多",
        )
    assert blocked.value.status_code == 429

    # Clearing resets the counter cleanly.
    await clear_rate_limit(
        redis,
        settings,  # type: ignore[arg-type]
        scope="auth_login_email_fail",
        identifier="user@example.com",
    )
    await check_rate_limit(
        redis,
        settings,  # type: ignore[arg-type]
        scope="auth_login_email_fail",
        identifier="user@example.com",
        limit=3,
        window_seconds=600,
        message="密码连续错误次数过多",
    )


async def test_rate_limit_is_noop_when_redis_unavailable():
    assert await enforce_rate_limit(
        None,
        None,
        scope="auth_login_ip",
        identifier="127.0.0.1",
        limit=1,
        window_seconds=60,
        message="too many",
    ) == 0
    await check_rate_limit(
        None,
        None,
        scope="auth_login_email_fail",
        identifier="a@b.com",
        limit=1,
        window_seconds=60,
        message="too many",
    )
    await clear_rate_limit(None, None, scope="auth_login_email_fail", identifier="a@b.com")

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.main import create_app
from app.modules.auth.turnstile import (
    TURNSTILE_SITEVERIFY_URL,
    get_turnstile_config,
    save_turnstile_config,
    verify_turnstile_token,
)
from app.modules.settings.service import set_login_policy, upsert_setting


class _FakeSettingSession:
    def __init__(self, initial: dict | None = None) -> None:
        self.row = SimpleNamespace(key="auth.turnstile", value=dict(initial)) if initial is not None else None

    async def scalar(self, _stmt):
        return self.row

    def add(self, obj) -> None:
        self.row = obj

    async def flush(self) -> None:
        return None


async def test_turnstile_config_validates_and_retains_secret():
    session = _FakeSettingSession()

    # 启用但缺少密钥 -> 400
    with pytest.raises(AppError) as exc_info:
        await save_turnstile_config(
            session,  # type: ignore[arg-type]
            enabled=True,
            site_key="0x4AAAAAA_site",
            secret_key="",
        )
    assert exc_info.value.status_code == 400
    assert exc_info.value.code == "turnstile_keys_required"

    # 非法字符 -> 400
    with pytest.raises(AppError) as bad_fmt:
        await save_turnstile_config(
            session,  # type: ignore[arg-type]
            enabled=False,
            site_key="bad key with spaces!",
            secret_key="",
        )
    assert bad_fmt.value.code == "invalid_turnstile_key"

    # 首次保存两项密钥
    saved = await save_turnstile_config(
        session,  # type: ignore[arg-type]
        enabled=True,
        site_key="0x4AAAAAA_site",
        secret_key="0x4AAAAAA_secret",
    )
    assert saved.enabled is True
    assert saved.site_key == "0x4AAAAAA_site"
    assert saved.has_secret_key is True

    # 留空 secret_key 再次保存 -> 保留已有密钥
    retained = await save_turnstile_config(
        session,  # type: ignore[arg-type]
        enabled=True,
        site_key="0x4AAAAAA_site_2",
        secret_key="",
    )
    assert retained.site_key == "0x4AAAAAA_site_2"
    assert retained.secret_key == "0x4AAAAAA_secret"

    loaded = await get_turnstile_config(session)  # type: ignore[arg-type]
    assert loaded == retained


async def test_verify_turnstile_token_fails_closed_and_validates_action():
    # 未启用时直接放行，不请求 Cloudflare
    disabled_session = _FakeSettingSession({"enabled": False, "site_key": "", "secret_key": ""})
    await verify_turnstile_token(disabled_session, token=None, action="login")  # type: ignore[arg-type]

    enabled_session = _FakeSettingSession(
        {"enabled": True, "site_key": "0x4site", "secret_key": "0x4secret"}
    )

    # 缺少 token -> 422
    with pytest.raises(AppError) as missing:
        await verify_turnstile_token(enabled_session, token="   ", action="login")  # type: ignore[arg-type]
    assert missing.value.status_code == 422
    assert missing.value.code == "turnstile_required"

    # 网络/HTTP 异常 -> 503 fail closed
    class _BrokenClient:
        async def post(self, *_args, **_kwargs):
            raise httpx.ConnectTimeout("timeout")

    with pytest.raises(AppError) as unavailable:
        await verify_turnstile_token(
            enabled_session,  # type: ignore[arg-type]
            token="tok-1",
            action="login",
            http_client=_BrokenClient(),  # type: ignore[arg-type]
        )
    assert unavailable.value.status_code == 503
    assert unavailable.value.code == "turnstile_unavailable"

    # action 不匹配或 success=False -> 422
    class _MockClient:
        def __init__(self, payload: dict) -> None:
            self.payload = payload
            self.calls: list[tuple[str, dict]] = []

        async def post(self, url: str, *, data: dict, **_kwargs):
            self.calls.append((url, data))
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: self.payload,
            )

    wrong_action = _MockClient({"success": True, "action": "register"})
    with pytest.raises(AppError) as bad_action:
        await verify_turnstile_token(
            enabled_session,  # type: ignore[arg-type]
            token="tok-2",
            action="login",
            http_client=wrong_action,  # type: ignore[arg-type]
        )
    assert bad_action.value.status_code == 422
    assert bad_action.value.code == "turnstile_failed"

    ok_client = _MockClient({"success": True, "action": "login"})
    await verify_turnstile_token(
        enabled_session,  # type: ignore[arg-type]
        token="tok-ok",
        action="login",
        remote_ip="203.0.113.10",
        http_client=ok_client,  # type: ignore[arg-type]
    )
    assert ok_client.calls == [
        (
            TURNSTILE_SITEVERIFY_URL,
            {"secret": "0x4secret", "response": "tok-ok", "remoteip": "203.0.113.10"},
        )
    ]


class _MemRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.sets: dict[str, set[str]] = {}

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> bool:
        if nx and key in self.kv:
            return False
        self.kv[key] = str(value)
        return True

    async def incr(self, key: str) -> int:
        val = int(self.kv.get(key, "0")) + 1
        self.kv[key] = str(val)
        return val

    async def expire(self, _key: str, _seconds: int) -> bool:
        return True

    async def ttl(self, _key: str) -> int:
        return 60

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            if key in self.kv:
                del self.kv[key]
                removed += 1
            if key in self.sets:
                del self.sets[key]
        return removed

    async def sadd(self, key: str, *values: str) -> int:
        bucket = self.sets.setdefault(key, set())
        before = len(bucket)
        bucket.update(str(v) for v in values)
        return len(bucket) - before

    async def smembers(self, key: str) -> set[str]:
        return set(self.sets.get(key, set()))

    async def srem(self, key: str, *values: str) -> int:
        bucket = self.sets.get(key)
        if not bucket:
            return 0
        removed = 0
        for v in values:
            if str(v) in bucket:
                bucket.remove(str(v))
                removed += 1
        return removed


@pytest.mark.integration
async def test_pg_auth_options_turnstile_concurrent_login_and_registration_policy(
    pg_sessions: async_sessionmaker[AsyncSession],
):
    """真实 PG 端到端：公开 /auth/options 不泄露密钥、Turnstile 门禁、单端/多端登录策略、注册赠分与倍率。"""
    settings = Settings(environment="test")
    app = create_app(settings)
    app.state.settings = settings
    app.state.sessions = pg_sessions
    app.state.redis = _MemRedis()

    class _VerifyHttp:
        async def post(self, url: str, *, data: dict, **_kwargs):
            assert url == TURNSTILE_SITEVERIFY_URL
            token = data.get("response", "")
            if token == "valid-register":
                return SimpleNamespace(
                    raise_for_status=lambda: None,
                    json=lambda: {"success": True, "action": "register"},
                )
            if token == "valid-login":
                return SimpleNamespace(
                    raise_for_status=lambda: None,
                    json=lambda: {"success": True, "action": "login"},
                )
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {"success": False},
            )

    app.state.http = _VerifyHttp()

    # 配置：开启 Turnstile + 禁止同时登录 + 注册赠送 88.50 积分 & 默认消费倍率 1.2500
    async with pg_sessions() as session:
        await save_turnstile_config(
            session,
            enabled=True,
            site_key="0x4AAAAAA_PUBLIC_SITE",
            secret_key="0x4AAAAAA_TOP_SECRET",
        )
        await set_login_policy(session, allow_concurrent_login=False)
        await upsert_setting(
            session,
            "registration",
            {"initial_credits": "88.50", "default_usage_multiplier": "1.2500"},
        )
        await session.commit()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1) 公开 options 只返回 enabled + siteKey，绝不返回 secret
        opts = await client.get("/api/v1/auth/options")
        assert opts.status_code == 200
        assert opts.headers.get("cache-control") == "no-store"
        assert opts.json()["data"] == {
            "turnstileEnabled": True,
            "turnstileSiteKey": "0x4AAAAAA_PUBLIC_SITE",
        }
        assert "TOP_SECRET" not in opts.text

        # 2) 未带 Turnstile token 注册被 422 拦截
        blocked_reg = await client.post(
            "/api/v1/auth/register",
            json={"email": "policy@test.local", "password": "password123"},
        )
        assert blocked_reg.status_code == 422
        assert blocked_reg.json()["code"] == "turnstile_required"

        # 3) 带合法 token 注册成功，自动获赠 88.5000 积分与 1.2500 倍率
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "policy@test.local",
                "password": "password123",
                "turnstileToken": "valid-register",
            },
        )
        assert reg.status_code == 201
        user_data = reg.json()["data"]["user"]
        assert Decimal(user_data["balance"]) == Decimal("88.5000")
        assert Decimal(user_data["usageMultiplier"]) == Decimal("1.2500")
        token_reg = reg.json()["data"]["accessToken"]

        # 4) 默认禁止同时登录：新登录必须踢掉旧会话
        login1 = await client.post(
            "/api/v1/auth/login",
            json={
                "email": "policy@test.local",
                "password": "password123",
                "turnstileToken": "valid-login",
            },
        )
        assert login1.status_code == 200
        token_1 = login1.json()["data"]["accessToken"]

        # 旧 token_reg 已失效，token_1 有效
        assert (
            await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token_reg}"})
        ).status_code == 401
        assert (
            await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token_1}"})
        ).status_code == 200

        # 5) 开启允许同时登录：新登录后旧 token_1 与新 token_2 均保持有效
        async with pg_sessions() as session:
            await set_login_policy(session, allow_concurrent_login=True)
            await session.commit()

        login2 = await client.post(
            "/api/v1/auth/login",
            json={
                "email": "policy@test.local",
                "password": "password123",
                "turnstileToken": "valid-login",
            },
        )
        assert login2.status_code == 200
        token_2 = login2.json()["data"]["accessToken"]

        assert (
            await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token_1}"})
        ).status_code == 200
        assert (
            await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token_2}"})
        ).status_code == 200

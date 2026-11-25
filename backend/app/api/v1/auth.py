from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.rate_limit import (
    check_rate_limit,
    clear_rate_limit,
    enforce_rate_limit,
    extract_client_ip,
    record_rate_limit_hit,
)
from app.core.schemas import ApiResponse
from app.db.session import get_session
from app.modules.auth.deps import extract_bearer_token, get_current_user
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    AuthOptionsOut,
    AuthSessionOut,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    UpdateProfileRequest,
    UserOut,
)
from app.modules.auth.service import (
    change_user_password,
    login_user,
    register_user,
    revoke_session,
    update_user_profile,
)
from app.modules.auth.turnstile import get_turnstile_config, verify_turnstile_token

router = APIRouter(tags=["auth"])

AUTH_LOGIN_IP_LIMIT = 20
AUTH_LOGIN_IP_WINDOW = 300
AUTH_LOGIN_EMAIL_FAIL_LIMIT = 8
AUTH_LOGIN_EMAIL_FAIL_WINDOW = 600

AUTH_REGISTER_IP_LIMIT = 5
AUTH_REGISTER_IP_WINDOW = 3600
AUTH_REGISTER_EMAIL_LIMIT = 5
AUTH_REGISTER_EMAIL_WINDOW = 900


@router.get("/auth/options", response_model=ApiResponse[AuthOptionsOut])
async def auth_options(
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AuthOptionsOut]:
    response.headers["Cache-Control"] = "no-store"
    cfg = await get_turnstile_config(session)
    return ApiResponse(
        data=AuthOptionsOut(
            turnstile_enabled=cfg.enabled,
            turnstile_site_key=cfg.site_key if cfg.enabled else "",
        )
    )


@router.post("/auth/register", response_model=ApiResponse[AuthSessionOut], status_code=201)
async def register(
    body: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AuthSessionOut]:
    redis = getattr(request.app.state, "redis", None)
    settings = getattr(request.app.state, "settings", None)
    http_client = getattr(request.app.state, "http", None)
    client_ip = extract_client_ip(request, settings)
    await enforce_rate_limit(
        redis,
        settings,
        scope="auth_register_ip",
        identifier=client_ip,
        limit=AUTH_REGISTER_IP_LIMIT,
        window_seconds=AUTH_REGISTER_IP_WINDOW,
        message="当前网络注册过于频繁，请稍后再试",
    )
    await enforce_rate_limit(
        redis,
        settings,
        scope="auth_register_email",
        identifier=body.email,
        limit=AUTH_REGISTER_EMAIL_LIMIT,
        window_seconds=AUTH_REGISTER_EMAIL_WINDOW,
        message="该邮箱注册尝试过于频繁，请稍后再试",
    )
    await verify_turnstile_token(
        session,
        token=body.turnstile_token,
        action="register",
        remote_ip=client_ip,
        http_client=http_client,
    )
    result = await register_user(session, request.app.state.redis, request.app.state.settings, body)
    return ApiResponse(data=result)


@router.post("/auth/login", response_model=ApiResponse[AuthSessionOut])
async def login(
    body: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AuthSessionOut]:
    redis = getattr(request.app.state, "redis", None)
    settings = getattr(request.app.state, "settings", None)
    http_client = getattr(request.app.state, "http", None)
    client_ip = extract_client_ip(request, settings)
    await enforce_rate_limit(
        redis,
        settings,
        scope="auth_login_ip",
        identifier=client_ip,
        limit=AUTH_LOGIN_IP_LIMIT,
        window_seconds=AUTH_LOGIN_IP_WINDOW,
        message="登录请求过于频繁，请稍后再试",
    )
    await check_rate_limit(
        redis,
        settings,
        scope="auth_login_email_fail",
        identifier=body.email,
        limit=AUTH_LOGIN_EMAIL_FAIL_LIMIT,
        window_seconds=AUTH_LOGIN_EMAIL_FAIL_WINDOW,
        message="该账号密码连续错误次数过多，请 10 分钟后再试",
    )
    await verify_turnstile_token(
        session,
        token=body.turnstile_token,
        action="login",
        remote_ip=client_ip,
        http_client=http_client,
    )
    try:
        result = await login_user(session, request.app.state.redis, request.app.state.settings, body)
    except AppError as exc:
        if exc.code == "invalid_credentials":
            await record_rate_limit_hit(
                redis,
                settings,
                scope="auth_login_email_fail",
                identifier=body.email,
                window_seconds=AUTH_LOGIN_EMAIL_FAIL_WINDOW,
            )
        raise
    await clear_rate_limit(
        redis,
        settings,
        scope="auth_login_email_fail",
        identifier=body.email,
    )
    return ApiResponse(data=result)


@router.post("/auth/logout", response_model=ApiResponse[dict])
async def logout(
    request: Request,
    token: str = Depends(extract_bearer_token),
) -> ApiResponse[dict]:
    await revoke_session(request.app.state.redis, request.app.state.settings, token)
    return ApiResponse(data={"loggedOut": True})


@router.get("/users/me", response_model=ApiResponse[UserOut])
async def me(user: User = Depends(get_current_user)) -> ApiResponse[UserOut]:
    return ApiResponse(data=UserOut.model_validate(user))


@router.patch("/users/me", response_model=ApiResponse[UserOut])
async def patch_me(
    body: UpdateProfileRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[UserOut]:
    updated = await update_user_profile(session, user=user, body=body)
    return ApiResponse(data=updated)


@router.post("/users/me/password", response_model=ApiResponse[AuthSessionOut])
async def post_change_password(
    body: ChangePasswordRequest,
    request: Request,
    token: str = Depends(extract_bearer_token),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AuthSessionOut]:
    refreshed = await change_user_password(
        session,
        request.app.state.redis,
        request.app.state.settings,
        user=user,
        current_token=token,
        body=body,
    )
    return ApiResponse(data=refreshed)

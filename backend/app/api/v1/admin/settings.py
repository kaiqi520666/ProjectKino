
import structlog
from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.schemas import ApiResponse, CamelModel
from app.db.session import get_session
from app.modules.admin.schemas import (
    AdminCustomerServiceSettingsOut,
    AdminCustomerServiceSettingsUpdate,
    AdminCustomerServiceUploadPolicyRequest,
    AdminLoginSettingsOut,
    AdminLoginSettingsUpdate,
    AdminOssSettingsOut,
    AdminRegistrationSettingsOut,
    AdminRegistrationSettingsUpdate,
    AdminSettingsOut,
    AdminTurnstileSettingsOut,
    AdminTurnstileSettingsUpdate,
)
from app.modules.auth.deps import require_admin
from app.modules.auth.models import User
from app.modules.auth.turnstile import get_turnstile_config, save_turnstile_config
from app.modules.settings.service import (
    DEFAULT_OSS_SETTINGS,
    SYSTEM_CUSTOMER_SERVICE_CATEGORY,
    get_customer_service_config,
    get_login_policy,
    get_registration_policy,
    get_setting,
    resolve_customer_service_qr_url,
    set_customer_service_config,
    set_login_policy,
    upsert_setting,
)
from app.modules.storage.oss import load_storage, try_load_storage
from app.modules.storage.schemas import OssUploadPolicyOut

logger = structlog.get_logger(__name__)
router = APIRouter()


class OssSettingUpdate(CamelModel):
    endpoint: str = Field(min_length=1)
    bucket: str = Field(min_length=1)
    access_key_id: str | None = None
    access_key_secret: str | None = None
    public_base_url: str = Field(default="")
    prefix: str = Field(default="framedrama", min_length=1)
    timeout_seconds: int = Field(default=30, ge=5, le=120)

@router.get("/settings", response_model=ApiResponse[AdminSettingsOut])
async def admin_get_settings(
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminSettingsOut]:
    raw_oss = await get_setting(session, "storage.oss", DEFAULT_OSS_SETTINGS)
    key_id = str(raw_oss.get("access_key_id") or raw_oss.get("accessKeyId") or "").strip()
    key_secret = str(
        raw_oss.get("access_key_secret") or raw_oss.get("accessKeySecret") or ""
    ).strip()
    public_base = str(
        raw_oss.get("public_base_url")
        or raw_oss.get("publicBaseUrl")
        or raw_oss.get("public_domain")
        or raw_oss.get("publicDomain")
        or ""
    ).strip()
    storage = await try_load_storage(session)
    oss_ok = storage is not None

    initial_credits, default_multiplier = await get_registration_policy(session)
    cs_key, cs_url = await get_customer_service_config(session)
    resolved_cs_url = resolve_customer_service_qr_url(cs_key, cs_url, storage)
    turnstile_cfg = await get_turnstile_config(session)
    allow_concurrent_login = await get_login_policy(session)
    return ApiResponse(
        data=AdminSettingsOut(
            oss=AdminOssSettingsOut(
                endpoint=str(raw_oss.get("endpoint") or ""),
                bucket=str(raw_oss.get("bucket") or ""),
                public_base_url=public_base,
                prefix=str(raw_oss.get("prefix") or "framedrama"),
                timeout_seconds=int(
                    raw_oss.get("timeout_seconds") or raw_oss.get("timeoutSeconds") or 30
                ),
                has_credentials=bool(key_id and key_secret),
                configured=oss_ok,
            ),
            registration=AdminRegistrationSettingsOut(
                initial_credits=initial_credits,
                default_usage_multiplier=default_multiplier,
            ),
            customer_service=AdminCustomerServiceSettingsOut(
                qr_image_key=cs_key,
                qr_image_url=resolved_cs_url,
                configured=bool(resolved_cs_url),
            ),
            turnstile=AdminTurnstileSettingsOut(
                enabled=turnstile_cfg.enabled,
                site_key=turnstile_cfg.site_key,
                has_secret_key=turnstile_cfg.has_secret_key,
            ),
            login=AdminLoginSettingsOut(
                allow_concurrent_login=allow_concurrent_login,
            ),
        )
    )

@router.put("/settings/oss", response_model=ApiResponse[dict])
async def update_oss_settings(
    body: OssSettingUpdate,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[dict]:
    existing = await get_setting(session, "storage.oss", DEFAULT_OSS_SETTINGS)
    existing_key_id = str(
        existing.get("access_key_id") or existing.get("accessKeyId") or ""
    ).strip()
    existing_key_secret = str(
        existing.get("access_key_secret") or existing.get("accessKeySecret") or ""
    ).strip()

    key_id = (body.access_key_id or "").strip() or existing_key_id
    key_secret = (body.access_key_secret or "").strip() or existing_key_secret
    if not key_id or not key_secret:
        raise AppError(400, "oss_credentials_required", "首次配置阿里云 OSS 必须填写 AccessKey ID 与 Secret")

    payload = {
        "endpoint": body.endpoint.strip(),
        "bucket": body.bucket.strip(),
        "access_key_id": key_id,
        "access_key_secret": key_secret,
        "public_base_url": body.public_base_url.strip(),
        "prefix": body.prefix.strip("/") or "framedrama",
        "timeout_seconds": body.timeout_seconds,
    }
    await upsert_setting(session, "storage.oss", payload)
    await session.commit()
    return ApiResponse(
        data={
            "endpoint": payload["endpoint"],
            "bucket": payload["bucket"],
            "publicBaseUrl": payload["public_base_url"],
            "prefix": payload["prefix"],
            "timeoutSeconds": payload["timeout_seconds"],
            "hasCredentials": True,
            "configured": True,
        }
    )

@router.put("/settings/registration", response_model=ApiResponse[AdminRegistrationSettingsOut])
async def update_registration_settings(
    body: AdminRegistrationSettingsUpdate,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminRegistrationSettingsOut]:
    payload = {
        "initial_credits": str(body.initial_credits),
        "default_usage_multiplier": str(body.default_usage_multiplier),
    }
    await upsert_setting(session, "registration", payload)
    await session.commit()
    return ApiResponse(
        data=AdminRegistrationSettingsOut(
            initial_credits=body.initial_credits,
            default_usage_multiplier=body.default_usage_multiplier,
        )
    )


@router.put("/settings/turnstile", response_model=ApiResponse[AdminTurnstileSettingsOut])
async def update_turnstile_settings(
    body: AdminTurnstileSettingsUpdate,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminTurnstileSettingsOut]:
    saved = await save_turnstile_config(
        session,
        enabled=body.enabled,
        site_key=body.site_key,
        secret_key=body.secret_key,
    )
    await session.commit()
    return ApiResponse(
        data=AdminTurnstileSettingsOut(
            enabled=saved.enabled,
            site_key=saved.site_key,
            has_secret_key=saved.has_secret_key,
        )
    )


@router.put("/settings/login", response_model=ApiResponse[AdminLoginSettingsOut])
async def update_login_settings(
    body: AdminLoginSettingsUpdate,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminLoginSettingsOut]:
    saved = await set_login_policy(
        session,
        allow_concurrent_login=body.allow_concurrent_login,
    )
    await session.commit()
    return ApiResponse(data=AdminLoginSettingsOut(allow_concurrent_login=saved))

@router.post(
    "/settings/customer-service/upload-policy",
    response_model=ApiResponse[OssUploadPolicyOut],
)
async def admin_customer_service_upload_policy(
    body: AdminCustomerServiceUploadPolicyRequest,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[OssUploadPolicyOut]:
    if not body.mime_type.lower().startswith("image/"):
        raise AppError(400, "invalid_mime_type", "客服二维码仅支持图片格式")
    storage = await load_storage(session)
    policy = storage.system_upload_policy(
        category=SYSTEM_CUSTOMER_SERVICE_CATEGORY,
        file_name=body.file_name,
        mime_type=body.mime_type,
        size=body.size,
        slug="qr",
    )
    return ApiResponse(data=OssUploadPolicyOut.model_validate(policy))

@router.put(
    "/settings/customer-service",
    response_model=ApiResponse[AdminCustomerServiceSettingsOut],
)
async def update_customer_service_settings(
    body: AdminCustomerServiceSettingsUpdate,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[AdminCustomerServiceSettingsOut]:
    qr_key, qr_url, old_key = await set_customer_service_config(
        session,
        qr_image_key=body.qr_image_key,
        qr_image_url=body.qr_image_url,
    )
    await session.commit()

    storage = await try_load_storage(session)
    if old_key and storage is not None:
        required_prefix = f"{storage.config.prefix}/system/{SYSTEM_CUSTOMER_SERVICE_CATEGORY}/"
        if old_key.startswith(required_prefix):
            try:
                storage.delete_objects([old_key], required_prefix=required_prefix)
            except Exception:
                logger.warning("customer_service_oss_cleanup_failed", key=old_key)

    resolved_url = resolve_customer_service_qr_url(qr_key, qr_url, storage)
    return ApiResponse(
        data=AdminCustomerServiceSettingsOut(
            qr_image_key=qr_key,
            qr_image_url=resolved_url,
            configured=bool(resolved_url),
        )
    )

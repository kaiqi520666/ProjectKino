from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.schemas import ApiResponse, CamelModel
from app.db.session import get_session
from app.modules.auth.deps import get_current_user
from app.modules.auth.models import User
from app.modules.storage.oss import load_storage, try_load_storage
from app.modules.storage.schemas import OssDownloadUrlOut, OssUploadPolicyOut

router = APIRouter(prefix="/uploads", tags=["uploads"])

_MAX_BYTES = {
    "image": 20 * 1024 * 1024,
    "video": 500 * 1024 * 1024,
    "audio": 50 * 1024 * 1024,
}

_ALLOWED_MIME_TYPES: dict[str, set[str]] = {
    "image": {
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/webp",
        "image/gif",
        "image/avif",
        "image/bmp",
    },
    "video": {
        "video/mp4",
        "video/quicktime",
        "video/webm",
        "video/x-matroska",
        "video/x-m4v",
        "video/mpeg",
    },
    "audio": {
        "audio/mpeg",
        "audio/mp3",
        "audio/wav",
        "audio/x-wav",
        "audio/wave",
        "audio/mp4",
        "audio/x-m4a",
        "audio/m4a",
        "audio/aac",
        "audio/ogg",
        "audio/flac",
        "audio/x-flac",
        "audio/webm",
    },
}


class OssUploadPolicyRequest(CamelModel):
    kind: Literal["image", "video", "audio"] = "image"
    file_name: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=3, max_length=120)
    size: int = Field(gt=0, le=500 * 1024 * 1024)


@router.post("/oss-policy", response_model=ApiResponse[OssUploadPolicyOut])
async def create_oss_upload_policy(
    body: OssUploadPolicyRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[OssUploadPolicyOut]:
    normalized_mime = body.mime_type.strip().lower().split(";", 1)[0].strip()
    if normalized_mime not in _ALLOWED_MIME_TYPES[body.kind]:
        raise AppError(400, "invalid_mime_type", f"不支持该文件类型 {body.mime_type}（类别：{body.kind}）")
    limit = _MAX_BYTES[body.kind]
    if body.size > limit:
        raise AppError(400, "file_too_large", f"文件体积超过限制（最大 {limit // (1024 * 1024)} MB）")

    storage = await load_storage(session)
    policy = storage.upload_policy(
        user_id=user.id,
        kind=body.kind,
        file_name=body.file_name,
        mime_type=normalized_mime,
        size=body.size,
    )
    return ApiResponse(data=OssUploadPolicyOut.model_validate(policy))


class OssDownloadUrlRequest(CamelModel):
    url: str = Field(min_length=8, max_length=2048)
    file_name: str | None = Field(default=None, max_length=255)


@router.post("/download-url", response_model=ApiResponse[OssDownloadUrlOut])
async def create_oss_download_url(
    body: OssDownloadUrlRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiResponse[OssDownloadUrlOut]:
    raw_url = body.url.strip()
    if not (raw_url.startswith("https://") or raw_url.startswith("http://")):
        raise AppError(400, "invalid_download_url", "下载地址格式无效")

    fallback_name = (body.file_name or "").strip() or "download"
    storage = await try_load_storage(session)
    if storage is None:
        return ApiResponse(data=OssDownloadUrlOut(url=raw_url, file_name=fallback_name, signed=False))

    key = storage.extract_key_from_url(raw_url)
    if key is None:
        return ApiResponse(data=OssDownloadUrlOut(url=raw_url, file_name=fallback_name, signed=False))

    prefix = storage.config.prefix.strip("/")
    is_allowed = (
        user.role == "admin"
        or key.startswith(f"{prefix}/{user.id}/")
        or key.startswith(f"{prefix}/system/")
    )
    if not is_allowed:
        raise AppError(403, "forbidden", "无权下载该资源")

    signed_url, resolved_name = storage.signed_download_url(key, file_name=body.file_name)
    return ApiResponse(data=OssDownloadUrlOut(url=signed_url, file_name=resolved_name, signed=True))

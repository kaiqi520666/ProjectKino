from datetime import datetime

from pydantic import Field, field_validator

from app.core.schemas import CamelModel


def _validate_image_url(value: str) -> str:
    cleaned = value.strip()
    if not cleaned.startswith(("http://", "https://")):
        raise ValueError("图片链接必须为有效的 http/https 地址")
    return cleaned


def _validate_link_url(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        return ""
    if cleaned.startswith("/") and not cleaned.startswith("//"):
        return cleaned
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    raise ValueError("跳转链接须为站内路径（以 / 开头）或 http/https 链接")


class PromoBannerOut(CamelModel):
    id: int
    title: str
    image_url: str
    link_url: str
    is_enabled: bool
    sort_order: int


class WorkspaceEntryImagesOut(CamelModel):
    studio: str
    canvas: str


class PromoBannerListOut(CamelModel):
    items: list[PromoBannerOut]
    entry_images: WorkspaceEntryImagesOut


class AdminPromoBannerOut(PromoBannerOut):
    image_key: str
    created_at: datetime
    updated_at: datetime


class AdminPromoBannerListOut(CamelModel):
    items: list[AdminPromoBannerOut]
    total: int


class BannerUploadPolicyRequest(CamelModel):
    file_name: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=3, max_length=120)
    size: int = Field(gt=0, le=10 * 1024 * 1024)


class PromoBannerCreateRequest(CamelModel):
    title: str = Field(min_length=1, max_length=100)
    image_key: str = Field(min_length=1, max_length=512)
    image_url: str = Field(min_length=1, max_length=2048)
    link_url: str = Field(default="", max_length=512)
    is_enabled: bool = True
    sort_order: int = Field(default=100, ge=0, le=99999)

    @field_validator("title", "image_key")
    @classmethod
    def validate_nonempty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned

    @field_validator("image_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return _validate_image_url(value)

    @field_validator("link_url")
    @classmethod
    def validate_link(cls, value: str) -> str:
        return _validate_link_url(value)


class PromoBannerUpdateRequest(CamelModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    image_key: str | None = Field(default=None, min_length=1, max_length=512)
    image_url: str | None = Field(default=None, min_length=1, max_length=2048)
    link_url: str | None = Field(default=None, max_length=512)
    is_enabled: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=99999)

    @field_validator("title", "image_key")
    @classmethod
    def validate_optional_nonempty(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned

    @field_validator("image_url")
    @classmethod
    def validate_optional_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_image_url(value)

    @field_validator("link_url")
    @classmethod
    def validate_optional_link(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_link_url(value)

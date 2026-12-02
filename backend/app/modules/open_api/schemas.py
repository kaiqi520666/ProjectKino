from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.schemas import CamelModel
from app.modules.catalog.schemas import ImageModelPriceOut, VideoModelPriceOut

# ---- Web 密钥管理 & 调用记录（CamelCase，遵循站内 /api/v1 规范） ----


class ApiKeyCreateRequest(CamelModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("密钥名称不能为空")
        return cleaned


class ApiKeyUpdateRequest(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    status: Literal["active", "disabled"] | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("密钥名称不能为空")
        return cleaned


class ApiKeyOut(CamelModel):
    id: UUID
    name: str
    api_key: str
    key_preview: str
    status: Literal["active", "disabled"]
    request_count: int
    last_used_at: datetime | None = None
    last_used_ip: str | None = None
    created_at: datetime
    updated_at: datetime


class ApiKeyListOut(CamelModel):
    items: list[ApiKeyOut]
    total: int
    max_keys: int


class ApiTaskRecordOut(CamelModel):
    id: UUID
    task_id: str
    job_type: Literal["api_image", "api_video"]
    status: str
    progress: int
    api_key_id: UUID | None = None
    api_key_name: str
    model_id: str
    model_name: str | None = None
    prompt: str
    spec_summary: str
    credits_amount: Decimal | None = None
    reservation_status: str | None = None
    media_url: str | None = None
    media_expires_at: datetime | None = None
    media_expired: bool = False
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ApiTaskRecordListOut(CamelModel):
    items: list[ApiTaskRecordOut]
    total: int


class PublicApiModelOut(CamelModel):
    id: str
    media_type: Literal["image", "video"]
    category: str = ""
    display_name: str
    is_default: bool = False
    is_default_long: bool = False
    capabilities: dict[str, Any] = Field(default_factory=dict)
    defaults: dict[str, Any] = Field(default_factory=dict)
    image_prices: list[ImageModelPriceOut] = Field(default_factory=list)
    video_prices: list[VideoModelPriceOut] = Field(default_factory=list)


class PublicApiCatalogOut(CamelModel):
    image: list[PublicApiModelOut]
    video: list[PublicApiModelOut]
    limits: dict[str, int]


# ---- 对外 OpenAI 兼容协议（snake_case，挂载于 /v1/*） ----


class OpenAiImageGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str | None = Field(default=None, max_length=64)
    prompt: str = Field(min_length=1, max_length=15000)
    size: str | None = Field(default=None, max_length=32)
    ratio: str | None = Field(default=None, max_length=16)
    tier: str | None = Field(default=None, max_length=16)
    quality: str | None = Field(default=None, max_length=16)
    images: list[str] | None = None
    reference_images: list[str] | None = None
    image: str | list[str] | None = None
    n: int = 1
    response_format: str = "url"

    @field_validator("prompt")
    @classmethod
    def clean_prompt(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("prompt 不能为空")
        return cleaned


class OpenAiVideoMediaItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: Literal["reference_image", "reference_video", "reference_audio", "image", "video", "audio"]
    url: str = Field(min_length=1, max_length=2048)


class OpenAiVideoCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str | None = Field(default=None, max_length=64)
    prompt: str = Field(min_length=1, max_length=20000)
    ratio: str | None = Field(default=None, max_length=16)
    size: str | None = Field(default=None, max_length=32)
    resolution: str | None = Field(default=None, max_length=16)
    duration: int | None = Field(default=None, ge=1, le=60)
    seconds: int | None = Field(default=None, ge=1, le=60)
    reference_images: list[str] | None = None
    reference_videos: list[str] | None = None
    reference_audios: list[str] | None = None
    media: list[OpenAiVideoMediaItem] | None = None

    @field_validator("prompt")
    @classmethod
    def clean_prompt(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("prompt 不能为空")
        return cleaned

import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.core.schemas import CamelModel
from app.modules.jobs.schemas import JobOut

CanvasNodeKind = Literal[
    "text",
    "image",
    "video",
    "audio",
    "image-generation",
    "video-generation",
    "director",
    "group",
]
_MAX_DIRECTOR_SCENE_BYTES = 128 * 1024
_MAX_DIRECTOR_META_BYTES = 4 * 1024
CanvasGroupColor = Literal["gold", "indigo", "emerald", "violet", "rose"]
UserAssetKind = Literal["text", "image", "video", "audio"]
UserAssetSource = Literal["canvas", "studio", "upload"]


def _validate_persisted_url(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    lowered = cleaned.lower()
    if lowered.startswith(("blob:", "data:")):
        raise ValueError("暂不支持保存本地临时文件，请等待上传完成后重试")
    if not (lowered.startswith("https://") or lowered.startswith("http://") or cleaned.startswith("/")):
        raise ValueError("媒体链接格式不合法")
    if len(cleaned) > 4000:
        raise ValueError("媒体链接长度超过限制")
    return cleaned


class CanvasMediaPayload(CamelModel):
    url: str = Field(min_length=1, max_length=4000)
    key: str | None = Field(default=None, max_length=512)
    name: str = Field(default="", max_length=255)
    job_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=48)
    created_at: str | None = Field(default=None, max_length=64)

    @field_validator("url")
    @classmethod
    def check_url(cls, value: str) -> str:
        validated = _validate_persisted_url(value)
        if not validated:
            raise ValueError("媒体链接不能为空")
        return validated


class CanvasGenerationSettingsPayload(CamelModel):
    model_id: str | None = Field(default=None, max_length=48)
    ratio: str | None = Field(default=None, max_length=16)
    tier: Literal["web", "1k", "2k", "4k"] | None = None
    resolution: str | None = Field(default=None, max_length=16)
    duration_seconds: int | None = Field(default=None, ge=1, le=60)


class CanvasNodeSourceMeta(CamelModel):
    project_id: str | None = Field(default=None, max_length=64)
    episode_number: int | None = Field(default=None, ge=1)
    kind: Literal["style", "asset", "grid", "clip_ref", "clip"]
    asset_id: str | None = Field(default=None, max_length=64)
    clip_id: str | None = Field(default=None, max_length=64)
    ref_key: str | None = Field(default=None, max_length=128)
    imported_at: str | None = Field(default=None, max_length=64)


class CanvasNodeDataPayload(CamelModel):
    title: str | None = Field(default=None, max_length=120)
    text: str | None = Field(default=None, max_length=50000)
    draft: str | None = Field(default=None, max_length=50000)
    prompt: str | None = Field(default=None, max_length=20000)
    media: CanvasMediaPayload | None = None
    history: list[CanvasMediaPayload] | None = Field(default=None, max_length=20)
    settings: CanvasGenerationSettingsPayload | None = None
    reference_order: list[str] | None = Field(default=None, max_length=64)
    color: CanvasGroupColor | None = None
    source_meta: CanvasNodeSourceMeta | None = None
    director_scene: dict[str, Any] | None = None
    director_meta: dict[str, Any] | None = None
    last_job_id: str | None = Field(default=None, max_length=64)
    last_error: str | None = Field(default=None, max_length=1000)

    @field_validator("director_scene")
    @classmethod
    def check_director_scene(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > _MAX_DIRECTOR_SCENE_BYTES:
            raise ValueError("导演台场景数据超出大小限制（最大 128KB）")
        preview_url = value.get("previewUrl")
        if isinstance(preview_url, str) and preview_url.strip():
            _validate_persisted_url(preview_url)
        env = value.get("environment")
        if isinstance(env, dict):
            pano_url = env.get("panoramaUrl")
            if isinstance(pano_url, str) and pano_url.strip():
                _validate_persisted_url(pano_url)
        shots = value.get("shots")
        if isinstance(shots, list):
            if len(shots) > 20:
                raise ValueError("导演台快照数量不能超过 20 条")
            for shot in shots:
                if isinstance(shot, dict):
                    shot_url = shot.get("previewUrl")
                    if isinstance(shot_url, str) and shot_url.strip():
                        _validate_persisted_url(shot_url)
        return value

    @field_validator("director_meta")
    @classmethod
    def check_director_meta(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > _MAX_DIRECTOR_META_BYTES:
            raise ValueError("导演台导出元数据超出大小限制")
        return value


class CanvasPositionPayload(CamelModel):
    x: float
    y: float


class CanvasNodePayload(CamelModel):
    id: str = Field(min_length=1, max_length=64)
    type: CanvasNodeKind
    position: CanvasPositionPayload
    parent_id: str | None = Field(default=None, max_length=64)
    width: float | None = Field(default=None, gt=0, le=10000)
    height: float | None = Field(default=None, gt=0, le=10000)
    data: CanvasNodeDataPayload = Field(default_factory=CanvasNodeDataPayload)


class CanvasEdgePayload(CamelModel):
    id: str = Field(min_length=1, max_length=128)
    source: str = Field(min_length=1, max_length=64)
    target: str = Field(min_length=1, max_length=64)


class CanvasViewportPayload(CamelModel):
    x: float = 0.0
    y: float = 0.0
    zoom: float = Field(default=1.0, gt=0.05, le=20.0)


class CanvasGraphPayload(CamelModel):
    nodes: list[CanvasNodePayload] = Field(default_factory=list, max_length=200)
    edges: list[CanvasEdgePayload] = Field(default_factory=list, max_length=500)


class CanvasCreateRequest(CamelModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)


class CanvasUpdateRequest(CamelModel):
    expected_version: int | None = Field(default=None, ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    cover_key: str | None = Field(default=None, max_length=512)
    cover_url: str | None = Field(default=None, max_length=4000)
    viewport: CanvasViewportPayload | None = None
    graph_data: CanvasGraphPayload | None = None

    @field_validator("cover_url")
    @classmethod
    def check_cover_url(cls, value: str | None) -> str | None:
        return _validate_persisted_url(value)


class CanvasSummaryOut(CamelModel):
    id: UUID
    name: str
    description: str
    cover_url: str | None = None
    source_project_id: UUID | None = None
    source_episode_number: int | None = None
    source_project_name: str | None = None
    status: str
    version: int
    node_count: int
    created_at: datetime
    updated_at: datetime


class CanvasListOut(CamelModel):
    items: list[CanvasSummaryOut]


class CanvasDetailOut(CamelModel):
    id: UUID
    name: str
    description: str
    cover_key: str | None = None
    cover_url: str | None = None
    source_project_id: UUID | None = None
    source_episode_number: int | None = None
    source_project_name: str | None = None
    status: str
    schema_version: int
    version: int
    node_count: int
    viewport: CanvasViewportPayload | None = None
    graph_data: CanvasGraphPayload
    active_jobs: list[JobOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class StudioImportTargetCanvasOut(CamelModel):
    id: UUID
    name: str
    node_count: int
    updated_at: datetime
    imported_clip_ids: list[str] = Field(default_factory=list)


class StudioCanvasImportPreviewOut(CamelModel):
    project_id: UUID
    project_name: str
    episode_number: int
    episode_title: str
    total_clips: int
    target_clip_ids: list[str] = Field(default_factory=list)
    default_canvas_name: str
    existing_canvases: list[StudioImportTargetCanvasOut] = Field(default_factory=list)


class StudioCanvasImportRequest(CamelModel):
    scope: Literal["episode", "clip"]
    project_id: UUID
    episode_number: int = Field(ge=1)
    clip_id: UUID | None = None
    target_mode: Literal["existing", "new"] = "existing"
    target_canvas_id: UUID | None = None
    canvas_name: str | None = Field(default=None, max_length=120)
    existing_clip_action: Literal["skip", "update", "append"] = "skip"


class StudioCanvasImportOut(CamelModel):
    canvas: CanvasSummaryOut
    created_canvas: bool
    added_clips: int = 0
    updated_clips: int = 0
    skipped_clips: int = 0
    added_assets: int = 0
    merged_asset_histories: int = 0


class CanvasGenerateReference(CamelModel):
    node_id: str = Field(min_length=1, max_length=64)
    kind: UserAssetKind
    title: str = Field(default="", max_length=120)
    text: str | None = Field(default=None, max_length=20000)
    media_url: str | None = Field(default=None, max_length=4000)

    @field_validator("media_url")
    @classmethod
    def check_media_url(cls, value: str | None) -> str | None:
        return _validate_persisted_url(value)


class CanvasGenerateRequest(CamelModel):
    kind: Literal["text", "image", "video"]
    prompt: str = Field(default="", max_length=20000)
    current_text: str | None = Field(default=None, max_length=50000)
    model_id: str | None = Field(default=None, max_length=48)
    ratio: str | None = Field(default=None, max_length=16)
    tier: Literal["web", "1k", "2k", "4k"] | None = None
    resolution: str | None = Field(default=None, max_length=16)
    duration_seconds: int | None = Field(default=None, ge=1, le=60)
    references: list[CanvasGenerateReference] = Field(default_factory=list, max_length=24)


class CanvasJobAcceptedOut(CamelModel):
    canvas_id: UUID
    node_id: str
    job: JobOut


class CanvasDirectorStageRequest(CamelModel):
    prompt: str = Field(min_length=1, max_length=4000)
    mode: Literal["edit", "replace"] = "edit"
    model_id: str | None = Field(default=None, max_length=48)
    current_scene: dict[str, Any] | None = None
    reference_image_urls: list[str] = Field(default_factory=list, max_length=3)

    @field_validator("prompt")
    @classmethod
    def check_prompt(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("搭景描述不能为空")
        return cleaned

    @field_validator("current_scene")
    @classmethod
    def check_current_scene(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > _MAX_DIRECTOR_SCENE_BYTES:
            raise ValueError("导演台场景数据超出大小限制（最大 128KB）")
        return value

    @field_validator("reference_image_urls")
    @classmethod
    def check_reference_image_urls(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in values:
            url = _validate_persisted_url(raw)
            if not url:
                continue
            if not url.lower().startswith(("http://", "https://")):
                raise ValueError("参考图链接仅支持 http(s) 地址")
            cleaned.append(url)
        return cleaned


class CanvasDirectorStageOut(CamelModel):
    scene: dict[str, Any]
    summary: str
    model_id: str
    token_usage: dict[str, Any] | None = None


class UserAssetCreateRequest(CamelModel):
    kind: UserAssetKind
    title: str = Field(min_length=1, max_length=120)
    text_content: str | None = Field(default=None, max_length=50000)
    media_key: str | None = Field(default=None, max_length=512)
    media_url: str | None = Field(default=None, max_length=4000)
    media_name: str | None = Field(default=None, max_length=255)
    source_type: UserAssetSource = "canvas"
    source_id: UUID | None = None

    @field_validator("media_url")
    @classmethod
    def check_media_url(cls, value: str | None) -> str | None:
        return _validate_persisted_url(value)


class UserAssetOut(CamelModel):
    id: UUID
    kind: UserAssetKind
    title: str
    text_content: str | None = None
    media_key: str | None = None
    media_url: str | None = None
    media_name: str | None = None
    source_type: UserAssetSource
    source_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class UserAssetListOut(CamelModel):
    items: list[UserAssetOut]

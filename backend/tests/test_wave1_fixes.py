from uuid import uuid4

import pytest

from app.modules.studio.models import Project, ProjectAsset
from app.modules.studio.schemas import AssetUpdateRequest
from app.modules.studio.service import (
    append_asset_image_history,
    serialize_asset_out,
    update_project_asset,
)


class _SingleAssetSession:
    def __init__(self, asset: ProjectAsset) -> None:
        self._asset = asset

    async def scalar(self, _stmt):
        return self._asset

    async def flush(self) -> None:
        return None


@pytest.mark.asyncio
async def test_update_project_asset_preserves_image_key_and_ai_history_when_url_unchanged():
    project_id = uuid4()
    asset_id = uuid4()
    project = Project(id=project_id, user_id=1, name="Demo", mode="story")
    asset = ProjectAsset(
        id=asset_id,
        project_id=project_id,
        asset_code="C01",
        kind="character",
        name="林晚",
        description="原描述",
        prompt="原提示词",
        voice="冷淡女声",
        image_url="https://cdn.example.com/assets/c01-ai.png",
        image_key="framedrama/assets/c01-ai.png",
        image_model_id="gpt-image-2",
        image_tier="2k",
        image_status="ready",
    )
    append_asset_image_history(
        asset,
        url=asset.image_url,
        key=asset.image_key,
        source="ai",
        job_id=uuid4(),
        model_id="gpt-image-2",
        tier="2k",
        ratio="16:9",
        created_at="2026-12-01T10:00:00Z",
    )

    out_before = serialize_asset_out(asset)
    assert out_before.image_key == "framedrama/assets/c01-ai.png"

    session = _SingleAssetSession(asset)
    updated = await update_project_asset(
        session,  # type: ignore[arg-type]
        project=project,
        asset_id=asset_id,
        body=AssetUpdateRequest(
            name="林晚（改名）",
            description="新描述",
            prompt="新提示词",
            image_url="https://cdn.example.com/assets/c01-ai.png",
            image_key=None,
            clear_image=False,
        ),
    )

    assert updated.name == "林晚（改名）"
    assert updated.image_key == "framedrama/assets/c01-ai.png"
    assert len(updated.image_history) == 1
    assert updated.image_history[0]["source"] == "ai"
    assert updated.image_history[0]["key"] == "framedrama/assets/c01-ai.png"
    assert updated.image_history[0]["modelId"] == "gpt-image-2"
    assert updated.image_history[0]["createdAt"] == "2026-12-01T10:00:00Z"


@pytest.mark.asyncio
async def test_update_project_asset_updates_key_and_appends_upload_when_url_changes():
    project_id = uuid4()
    asset_id = uuid4()
    project = Project(id=project_id, user_id=1, name="Demo", mode="story")
    asset = ProjectAsset(
        id=asset_id,
        project_id=project_id,
        asset_code="C01",
        kind="character",
        name="林晚",
        description="原描述",
        prompt="原提示词",
        voice="",
        image_url="https://cdn.example.com/assets/c01-ai.png",
        image_key="framedrama/assets/c01-ai.png",
        image_status="ready",
    )
    append_asset_image_history(
        asset,
        url=asset.image_url,
        key=asset.image_key,
        source="ai",
        model_id="gpt-image-2",
    )

    session = _SingleAssetSession(asset)
    updated = await update_project_asset(
        session,  # type: ignore[arg-type]
        project=project,
        asset_id=asset_id,
        body=AssetUpdateRequest(
            image_url="https://cdn.example.com/assets/c01-upload.webp",
            image_key="framedrama/assets/c01-upload.webp",
            clear_image=False,
        ),
    )

    assert updated.image_url == "https://cdn.example.com/assets/c01-upload.webp"
    assert updated.image_key == "framedrama/assets/c01-upload.webp"
    assert len(updated.image_history) == 2
    assert updated.image_history[0]["source"] == "ai"
    assert updated.image_history[1]["source"] == "upload"
    assert updated.image_history[1]["key"] == "framedrama/assets/c01-upload.webp"


async def test_oss_upload_policy_rejects_svg_and_unknown_mime():
    from types import SimpleNamespace

    import pytest

    from app.api.v1.uploads import OssUploadPolicyRequest, create_oss_upload_policy
    from app.core.errors import AppError

    user = SimpleNamespace(id=1, role="user")
    with pytest.raises(AppError) as exc_info:
        await create_oss_upload_policy(
            body=OssUploadPolicyRequest(
                kind="image",
                file_name="payload.svg",
                mime_type="image/svg+xml",
                size=1024,
            ),
            user=user,  # type: ignore[arg-type]
            session=None,  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_mime_type"

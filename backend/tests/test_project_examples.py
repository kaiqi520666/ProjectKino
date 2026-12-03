from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api.v1.admin import projects as admin_projects_api
from app.api.v1.projects import core as projects_core
from app.core.errors import AppError
from app.modules.admin.schemas import AdminProjectExampleUpdateRequest
from app.modules.studio.models import Episode, Project, ProjectAsset, StoryboardClip
from app.modules.studio.service import (
    _strip_storage_keys,
    clone_example_project,
    get_project_detail,
)


def test_strip_storage_keys_recursively_nulls_all_oss_keys() -> None:
    raw = {
        "sourceImageUrl": "https://cdn.example.com/main.png",
        "sheetUrl": "https://cdn.example.com/sheet.png",
        "sheetKey": "framedrama/1/images/sheet.png",
        "views": {
            "reverse": {
                "url": "https://cdn.example.com/rev.png",
                "key": "framedrama/1/images/rev.png",
                "imageKey": "framedrama/1/images/rev2.png",
            }
        },
        "history": [
            {"url": "https://cdn.example.com/h1.png", "key": "framedrama/1/images/h1.png"},
        ],
    }
    cleaned = _strip_storage_keys(raw)
    assert cleaned["sourceImageUrl"] == "https://cdn.example.com/main.png"
    assert cleaned["sheetUrl"] == "https://cdn.example.com/sheet.png"
    assert cleaned["sheetKey"] is None
    assert cleaned["views"]["reverse"]["url"] == "https://cdn.example.com/rev.png"
    assert cleaned["views"]["reverse"]["key"] is None
    assert cleaned["views"]["reverse"]["imageKey"] is None
    assert cleaned["history"][0]["url"] == "https://cdn.example.com/h1.png"
    assert cleaned["history"][0]["key"] is None


@pytest.mark.asyncio
async def test_clone_example_project_deep_copies_without_shared_oss_keys() -> None:
    now = datetime.now(UTC)
    src_project_id = uuid4()
    src_ep_id = uuid4()
    src_root_asset_id = uuid4()
    src_variant_asset_id = uuid4()

    source_project = Project(
        id=src_project_id,
        user_id=1,
        name="雨夜旧剑",
        mode="story",
        source_text="雨夜断桥与荒庙对峙",
        settings={"name": "雨夜旧剑", "ratio": "16:9", "episodeCount": 1},
        outline={"world": {"era": "架空武侠"}},
        cover_key="framedrama/1/images/poster.jpg",
        cover_url="https://cdn.example.com/poster.jpg",
        script_confirmed=True,
        status="active",
        is_example=True,
        example_sort=1,
        created_at=now,
        updated_at=now,
    )
    source_ep = Episode(
        id=src_ep_id,
        project_id=src_project_id,
        number=1,
        title="断桥旧怨",
        summary="summary",
        target_seconds=60,
        seconds=60.0,
        hook="hook",
        cliff="cliff",
        hook_beat=[1, 1],
        scenes=[{"sceneId": "S01", "flow": []}],
        script="script",
        warnings=[],
        composed_video_key="framedrama/1/videos/ep1.mp4",
        composed_video_url="https://cdn.example.com/ep1.mp4",
        composed_duration=60.1,
    )
    source_root_asset = ProjectAsset(
        id=src_root_asset_id,
        project_id=src_project_id,
        parent_asset_id=None,
        variant_label="",
        asset_code="S01",
        kind="scene",
        name="暴雨古石桥",
        description="desc",
        prompt="prompt",
        voice="",
        episode_numbers=[1],
        image_key="framedrama/1/images/s01.png",
        image_url="https://cdn.example.com/s01.png",
        image_model_id="nano-banana-2.1",
        image_tier="2k",
        image_status="ready",
        image_history=[{"url": "https://cdn.example.com/s01.png", "key": "framedrama/1/images/s01.png"}],
        scene_views={
            "sourceImageUrl": "https://cdn.example.com/s01.png",
            "sheetKey": "framedrama/1/images/s01_sheet.png",
            "views": {"reverse": {"url": "https://cdn.example.com/s01_rev.png", "key": "k_rev"}},
        },
        last_job_id=uuid4(),
    )
    source_variant_asset = ProjectAsset(
        id=src_variant_asset_id,
        project_id=src_project_id,
        parent_asset_id=src_root_asset_id,
        variant_label="雨后",
        asset_code="S01_v1",
        kind="scene",
        name="暴雨古石桥",
        description="vdesc",
        prompt="vprompt",
        voice="",
        episode_numbers=[1],
        image_key="framedrama/1/images/s01_v1.png",
        image_url="https://cdn.example.com/s01_v1.png",
        image_status="generating",
        image_history=[],
        scene_views=None,
        last_job_id=uuid4(),
    )
    source_clip = StoryboardClip(
        id=uuid4(),
        project_id=src_project_id,
        episode_id=src_ep_id,
        clip_index=1,
        duration_seconds=30,
        prompt="clip prompt",
        prompt_customized=True,
        references=[{"assetId": "S01"}],
        grid_plan={"imageUrl": "https://cdn.example.com/grid.png", "imageKey": "framedrama/1/grid.png"},
        beats=[1, 2],
        blocking="blocking",
        cuts=[],
        preview_key="framedrama/1/preview.png",
        preview_url="https://cdn.example.com/preview.png",
        video_key="framedrama/1/clip1.mp4",
        video_url="https://cdn.example.com/clip1.mp4",
        video_model_id="cc-sd2.5-1080",
        video_status="ready",
        video_history=[{"url": "https://cdn.example.com/clip1.mp4", "key": "framedrama/1/clip1.mp4"}],
        last_job_id=uuid4(),
    )

    class _CloneStubSession:
        def __init__(self) -> None:
            self.added: list[object] = []
            self._scalars_queue = [
                [source_ep],
                [source_variant_asset, source_root_asset],
                [source_clip],
            ]

        async def scalar(self, _stmt):
            return source_project

        async def scalars(self, _stmt):
            return self._scalars_queue.pop(0)

        def add(self, obj: object) -> None:
            self.added.append(obj)

        async def flush(self) -> None:
            pass

    session = _CloneStubSession()
    cloned = await clone_example_project(session, project_id=src_project_id, user_id=99)  # type: ignore[arg-type]

    assert cloned.id != src_project_id
    assert cloned.user_id == 99
    assert cloned.name == "雨夜旧剑（副本）"
    assert cloned.settings["name"] == "雨夜旧剑（副本）"
    assert cloned.is_example is False
    assert cloned.cover_url == "https://cdn.example.com/poster.jpg"
    assert cloned.cover_key is None

    cloned_eps = [o for o in session.added if isinstance(o, Episode)]
    cloned_assets = [o for o in session.added if isinstance(o, ProjectAsset)]
    cloned_clips = [o for o in session.added if isinstance(o, StoryboardClip)]

    assert len(cloned_eps) == 1
    assert cloned_eps[0].composed_video_url == "https://cdn.example.com/ep1.mp4"
    assert cloned_eps[0].composed_video_key is None

    assert len(cloned_assets) == 2
    # 主资产优先插入，变体 parent_asset_id 指向新主资产 ID
    root_clone = next(a for a in cloned_assets if a.asset_code == "S01")
    variant_clone = next(a for a in cloned_assets if a.asset_code == "S01_v1")
    assert cloned_assets[0].id == root_clone.id
    assert variant_clone.parent_asset_id == root_clone.id
    assert root_clone.image_key is None
    assert root_clone.image_url == "https://cdn.example.com/s01.png"
    assert root_clone.image_history[0]["key"] is None
    assert root_clone.scene_views is not None
    assert root_clone.scene_views["sheetKey"] is None
    assert root_clone.scene_views["views"]["reverse"]["key"] is None
    assert variant_clone.image_status == "ready"
    assert variant_clone.last_job_id is None

    assert len(cloned_clips) == 1
    assert cloned_clips[0].episode_id == cloned_eps[0].id
    assert cloned_clips[0].preview_key is None
    assert cloned_clips[0].video_key is None
    assert cloned_clips[0].video_url == "https://cdn.example.com/clip1.mp4"
    assert cloned_clips[0].grid_plan is not None
    assert cloned_clips[0].grid_plan["imageKey"] is None
    assert cloned_clips[0].video_history[0]["key"] is None


@pytest.mark.asyncio
async def test_get_project_detail_marks_example_readonly_for_non_owner() -> None:
    now = datetime.now(UTC)
    pid = uuid4()
    example_project = Project(
        id=pid,
        user_id=1,
        name="雨夜旧剑",
        mode="story",
        source_text="故事",
        settings={"name": "雨夜旧剑", "ratio": "16:9", "episodeCount": 1},
        outline=None,
        cover_key="framedrama/1/poster.jpg",
        cover_url="https://cdn.example.com/poster.jpg",
        script_confirmed=True,
        status="active",
        is_example=True,
        example_sort=0,
        created_at=now,
        updated_at=now,
    )

    class _DetailStubSession:
        def __init__(self) -> None:
            self._scalars_queue = [[], [], []]

        async def scalar(self, _stmt):
            return example_project

        async def scalars(self, _stmt):
            return self._scalars_queue.pop(0) if self._scalars_queue else []

    detail = await get_project_detail(_DetailStubSession(), project_id=pid, user_id=2)  # type: ignore[arg-type]
    assert detail.is_example is True
    assert detail.read_only is True
    assert detail.cover_key is None
    assert detail.active_jobs == []


@pytest.mark.asyncio
async def test_admin_toggle_example_and_archive_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    pid = uuid4()
    project = Project(
        id=pid,
        user_id=1,
        name="雨夜旧剑",
        mode="story",
        source_text="",
        settings={},
        outline=None,
        cover_key=None,
        cover_url=None,
        script_confirmed=True,
        status="active",
        is_example=False,
        example_sort=0,
        created_at=now,
        updated_at=now,
    )

    class _SimpleSession:
        def __init__(self) -> None:
            self.committed = False

        async def scalar(self, _stmt):
            return project

        async def commit(self) -> None:
            self.committed = True

    session = _SimpleSession()
    admin = SimpleNamespace(id=1, role="admin")
    res = await admin_projects_api.admin_set_project_example(
        project_id=pid,
        body=AdminProjectExampleUpdateRequest(isExample=True, exampleSort=2),
        _admin=admin,  # type: ignore[arg-type]
        session=session,  # type: ignore[arg-type]
    )
    assert res.data["isExample"] is True
    assert res.data["exampleSort"] == 2
    assert project.is_example is True
    assert session.committed is True

    # 已被设为官方示例的项目禁止直接删除
    async def fake_owned(_session, *, project_id, user_id):
        assert project_id == pid and user_id == 1
        return project

    monkeypatch.setattr(projects_core, "get_owned_project", fake_owned)
    with pytest.raises(AppError) as exc_info:
        await projects_core.archive_project(project_id=pid, user=admin, session=session)  # type: ignore[arg-type]
    assert exc_info.value.code == "project_is_example"

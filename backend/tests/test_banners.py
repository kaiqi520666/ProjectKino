from datetime import UTC, datetime

import pytest

from app.core.errors import AppError
from app.modules.banners.models import PromoBanner
from app.modules.banners.schemas import PromoBannerCreateRequest, PromoBannerUpdateRequest
from app.modules.banners.service import (
    WORKSPACE_ENTRY_CANVAS_FALLBACK,
    WORKSPACE_ENTRY_STUDIO_FALLBACK,
    create_banner,
    delete_banner,
    resolve_banner_url,
    resolve_workspace_entry_images,
    update_banner,
)
from app.modules.storage.oss import OssConfig, OssStorage


class InMemoryBannerSession:
    def __init__(self) -> None:
        self.rows: list[PromoBanner] = []
        self._seq = 0

    def add(self, obj: PromoBanner) -> None:
        self._seq += 1
        obj.id = self._seq
        now = datetime.now(UTC)
        obj.created_at = now
        obj.updated_at = now
        self.rows.append(obj)

    async def delete(self, obj: PromoBanner) -> None:
        self.rows = [row for row in self.rows if row.id != obj.id]

    async def flush(self) -> None:
        return None

    async def scalar(self, stmt):
        params = stmt.compile().params
        target_id = next(iter(params.values()), None)
        return next((r for r in self.rows if r.id == target_id), None)


def test_banner_schema_validates_internal_and_external_links():
    ok_internal = PromoBannerCreateRequest(
        title="画布推广",
        image_key="framedrama/system/banners/b1.webp",
        image_url="https://cdn.example.com/b1.webp",
        link_url="/canvas",
    )
    assert ok_internal.link_url == "/canvas"

    ok_external = PromoBannerCreateRequest(
        title="外链推广",
        image_key="framedrama/system/banners/b2.webp",
        image_url="https://cdn.example.com/b2.webp",
        link_url="https://framedrama.example.com/docs",
    )
    assert ok_external.link_url == "https://framedrama.example.com/docs"

    ok_empty = PromoBannerCreateRequest(
        title="纯展示",
        image_key="framedrama/system/banners/b3.webp",
        image_url="https://cdn.example.com/b3.webp",
        link_url="   ",
    )
    assert ok_empty.link_url == ""

    with pytest.raises(ValueError):
        PromoBannerCreateRequest(
            title="非法跳转",
            image_key="framedrama/system/banners/b4.webp",
            image_url="https://cdn.example.com/b4.webp",
            link_url="javascript:alert(1)",
        )


def test_banner_url_resolves_against_current_oss_domain():
    storage = OssStorage(
        OssConfig(
            endpoint="https://oss-cn-hangzhou.aliyuncs.com",
            bucket="demo-bucket",
            access_key_id="ak",
            access_key_secret="sk",
            public_domain="https://cdn.framedrama.example",
            prefix="framedrama",
        )
    )
    row = PromoBanner(
        title="首图",
        image_key="framedrama/system/banners/banner-1.webp",
        image_url="https://old.example.com/banner-1.webp",
        link_url="/workspace",
        is_enabled=True,
        sort_order=10,
    )
    assert resolve_banner_url(row, storage) == "https://cdn.framedrama.example/framedrama/system/banners/banner-1.webp"
    assert resolve_banner_url(row, None) == "https://old.example.com/banner-1.webp"

    entry_with_oss = resolve_workspace_entry_images(storage)
    assert entry_with_oss.studio == "https://cdn.framedrama.example/framedrama/system/workspace/entry-studio-0b2b4a1124.webp"
    assert entry_with_oss.canvas == "https://cdn.framedrama.example/framedrama/system/workspace/entry-canvas-d35700de7e.webp"

    entry_fallback = resolve_workspace_entry_images(None)
    assert entry_fallback.studio == WORKSPACE_ENTRY_STUDIO_FALLBACK
    assert entry_fallback.canvas == WORKSPACE_ENTRY_CANVAS_FALLBACK


async def test_banner_crud_and_image_replace_returns_old_key():
    session = InMemoryBannerSession()
    b1 = await create_banner(
        session,  # type: ignore[arg-type]
        PromoBannerCreateRequest(
            title="短剧工坊",
            image_key="framedrama/system/banners/s1.webp",
            image_url="https://cdn.example.com/s1.webp",
            link_url="/workspace",
            sort_order=10,
        ),
    )
    assert b1.id == 1

    updated, old_key = await update_banner(
        session,  # type: ignore[arg-type]
        banner_id=b1.id,
        body=PromoBannerUpdateRequest(
            title="短剧工坊 v2",
            image_key="framedrama/system/banners/s2.webp",
            image_url="https://cdn.example.com/s2.webp",
            is_enabled=False,
        ),
    )
    assert updated.title == "短剧工坊 v2"
    assert updated.is_enabled is False
    assert old_key == "framedrama/system/banners/s1.webp"

    deleted_key = await delete_banner(session, banner_id=b1.id)  # type: ignore[arg-type]
    assert deleted_key == "framedrama/system/banners/s2.webp"
    assert session.rows == []

    with pytest.raises(AppError) as not_found:
        await delete_banner(session, banner_id=999)  # type: ignore[arg-type]
    assert not_found.value.code == "banner_not_found"

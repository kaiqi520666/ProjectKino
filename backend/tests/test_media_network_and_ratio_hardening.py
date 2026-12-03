import inspect
from types import SimpleNamespace

import httpx
import pytest

from app.modules.jobs.error_sanitizer import sanitize_user_job_error
from app.modules.media_providers.cangyuan_image import CangyuanImageAdapter, MediaProviderError
from app.modules.media_providers.cc_video import CcVideoAdapter
from app.modules.storage.media import download_public_media, download_to_file
from app.workers.image_tasks import _resolve_recorded_image_ratio


@pytest.mark.asyncio
async def test_cangyuan_image_pre_send_connect_error_is_rejected_not_uncertain() -> None:
    def connect_fail(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with httpx.AsyncClient(transport=httpx.MockTransport(connect_fail)) as client:
        adapter = CangyuanImageAdapter(http_client=client)
        with pytest.raises(MediaProviderError) as exc_info:
            await adapter.submit(
                base_url="https://example.test/v1",
                api_key="test-key",
                auth_type="bearer",
                auth_header=None,
                endpoint="edits",
                payload={"model": "gpt-image-2.6-x", "prompt": "test"},
            )
    err = exc_info.value
    assert err.code == "providerConnectFailed"
    assert err.rejected is True
    assert err.uncertain is False

    def read_timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out waiting for response")

    async with httpx.AsyncClient(transport=httpx.MockTransport(read_timeout)) as client:
        adapter = CangyuanImageAdapter(http_client=client)
        with pytest.raises(MediaProviderError) as exc_info2:
            await adapter.submit(
                base_url="https://example.test/v1",
                api_key="test-key",
                auth_type="bearer",
                auth_header=None,
                endpoint="edits",
                payload={"model": "gpt-image-2.6-x", "prompt": "test"},
            )
    err2 = exc_info2.value
    assert err2.code == "submissionUnknown"
    assert err2.rejected is False
    assert err2.uncertain is True


@pytest.mark.asyncio
async def test_cc_video_pre_send_timeout_is_rejected_not_uncertain() -> None:
    def connect_timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("connect timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(connect_timeout)) as client:
        adapter = CcVideoAdapter(http_client=client)
        with pytest.raises(MediaProviderError) as exc_info:
            await adapter.submit(
                base_url="https://example.test/v1",
                api_key="test-key",
                auth_type="bearer",
                auth_header=None,
                payload={"model": "cc-sd2-fast-720", "prompt": "test"},
            )
    err = exc_info.value
    assert err.code == "providerConnectFailed"
    assert err.rejected is True
    assert err.uncertain is False


def test_sanitize_user_job_error_handles_provider_connect_failed() -> None:
    msg = sanitize_user_job_error(
        "providerConnectFailed",
        "无法连接图片供应商（ConnectError），请求未提交",
        job_type="asset_image",
    )
    assert msg == "图片生成服务网络连接失败，已自动退回积分，请稍后重试"


def test_resolve_recorded_image_ratio_prefers_latest_matching_history() -> None:
    url = "https://image.nodepass.net/framedrama/3/images/sample.png"
    asset = SimpleNamespace(
        image_history=[
            {"url": url, "ratio": "9:16"},
            {"url": "https://other.test/a.png", "ratio": "1:1"},
            {"url": url, "ratio": "16:9"},
        ]
    )
    assert (
        _resolve_recorded_image_ratio(asset, url, ["16:9", "9:16", "1:1"]) == "16:9"  # type: ignore[arg-type]
    )
    assert (
        _resolve_recorded_image_ratio(asset, "https://missing.test/x.png", ["16:9"]) is None  # type: ignore[arg-type]
    )

    auto_asset = SimpleNamespace(image_history=[{"url": url, "ratio": "auto"}])
    assert _resolve_recorded_image_ratio(auto_asset, url, ["16:9", "auto"]) is None  # type: ignore[arg-type]


def test_media_download_defaults_support_slow_networks() -> None:
    assert inspect.signature(download_public_media).parameters["timeout_seconds"].default == 300.0
    assert inspect.signature(download_to_file).parameters["timeout_seconds"].default == 360.0

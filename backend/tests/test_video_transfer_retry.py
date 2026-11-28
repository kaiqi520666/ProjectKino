import asyncio
import socket
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.modules.auth.models import User
from app.modules.catalog.models import AiModel, AiProvider
from app.modules.credits.models import CreditReservation
from app.modules.jobs.models import Job
from app.modules.media_providers.cc_video import CcVideoAdapter, VideoProviderResult
from app.modules.storage import media as storage_media
from app.modules.storage.media import (
    IncompleteMediaDownloadError,
    download_and_probe_video,
    download_to_file,
    is_retryable_video_transfer_error,
)
from app.modules.studio.models import StoryboardClip
from app.workers.video_tasks import run_clip_video_job_core
from tests.test_media_pipeline import (
    FakeOssStorage,
    FakePubSubRedis,
    InMemoryMediaDB,
    _async_return,
)


async def test_download_to_file_retries_on_content_length_truncation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setattr(
        storage_media.socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", port))],
    )

    calls = 0

    class _FakeClient:
        @asynccontextmanager
        async def stream(self, _method: str, _url: str, **_kwargs):
            nonlocal calls
            calls += 1

            async def _iter():
                if calls == 1:
                    yield b"short"
                else:
                    yield b"0123456789"

            yield SimpleNamespace(
                status_code=200,
                headers={"content-length": "10"},
                aiter_bytes=_iter,
            )

    dest = tmp_path / "out.mp4"
    size = await download_to_file(
        "https://public.example/video.mp4",
        dest,
        retries=2,
        http_client=_FakeClient(),  # type: ignore[arg-type]
    )
    assert calls == 2
    assert size == 10
    assert dest.read_bytes() == b"0123456789"


async def test_download_and_probe_video_retries_moov_truncation_and_stops_on_non_retryable(
    tmp_path: Path,
):
    attempts = 0
    dest = tmp_path / "clip.mp4"

    async def flaky_download(_url: str, target: Path) -> int:
        nonlocal attempts
        attempts += 1
        data = b"truncated-chunk" if attempts < 3 else b"complete-mp4-with-moov"
        await asyncio.to_thread(target.write_bytes, data)
        return len(data)

    async def strict_probe(target: Path, **_kwargs) -> float:
        if await asyncio.to_thread(target.read_bytes) != b"complete-mp4-with-moov":
            raise ValueError("视频文件元数据校验失败：[mov,mp4] moov atom not found")
        return 13.03

    size, dur = await download_and_probe_video(
        "https://proxy.example/down_video?token=abc",
        dest,
        file_downloader=flaky_download,
        duration_prober=strict_probe,
        attempts=4,
        retry_delay_seconds=0.0,
    )
    assert attempts == 3
    assert size == len(b"complete-mp4-with-moov")
    assert dur == 13.03

    # Non-retryable 404 or SSRF error must fail immediately on first attempt.
    non_retry_calls = 0

    async def fail_404(_url: str, _target: Path) -> int:
        nonlocal non_retry_calls
        non_retry_calls += 1
        raise ValueError("媒体下载失败（HTTP 404）")

    with pytest.raises(ValueError, match="HTTP 404"):
        await download_and_probe_video(
            "https://proxy.example/missing.mp4",
            dest,
            file_downloader=fail_404,
            duration_prober=strict_probe,
            attempts=4,
            retry_delay_seconds=0.0,
        )
    assert non_retry_calls == 1
    assert is_retryable_video_transfer_error(IncompleteMediaDownloadError("truncated")) is True
    assert is_retryable_video_transfer_error(ValueError("拒绝访问非公网媒体地址")) is False


async def test_clip_video_worker_recovers_from_truncated_proxy_stream():
    db = InMemoryMediaDB()
    storage = FakeOssStorage()
    redis = FakePubSubRedis()
    project_id = uuid4()
    clip_id = uuid4()
    job_id = uuid4()
    res_id = uuid4()

    db.users[1] = User(
        id=1,
        email="u@test.local",
        password_hash="scrypt:a:b",
        nickname="tester",
        role="user",
        status="active",
        balance=Decimal("60.0000"),
        frozen=Decimal("40.0000"),
        usage_multiplier=Decimal("1.0000"),
    )
    db.providers[20] = AiProvider(
        id=20,
        key="cc",
        display_name="CC API",
        base_url="https://api.meaicc.com/v1",
        api_key="secret-cc",
        adapter="ccVideoV1",
        auth_type="bearer",
        enabled=True,
        configuration={"timeoutMs": 15000},
    )
    db.models["w3-p-c1"] = AiModel(
        id="w3-p-c1",
        provider_id=20,
        media_type="video",
        display_name="Wan 3.0 1080",
        upstream_model_id="w3-p-c1",
        enabled=True,
        is_default=True,
        sort=10,
        capabilities={"maxDuration": 15, "resolutions": ["1080p"]},
        defaults={"resolution": "1080p"},
        parameter_bindings={},
        configuration={},
    )
    db.clips[clip_id] = StoryboardClip(
        id=clip_id,
        project_id=project_id,
        episode_id=uuid4(),
        clip_index=1,
        duration_seconds=15,
        prompt="雪山攀登镜头",
        references=[],
        video_status="generating",
    )
    db.jobs[job_id] = Job(
        id=job_id,
        user_id=1,
        project_id=project_id,
        job_type="clip_video",
        target_id=str(clip_id),
        status="queued",
        step_index=0,
        step_total=4,
        step_label="排队中",
        progress=0,
        input_payload={
            "clipId": str(clip_id),
            "modelId": "w3-p-c1",
            "resolution": "1080p",
            "ratio": "16:9",
            "durationSeconds": 15,
            "prompt": "雪山攀登镜头",
        },
    )
    db.reservations[res_id] = CreditReservation(
        id=res_id,
        user_id=1,
        business_type="video",
        business_id=job_id,
        model_id="w3-p-c1",
        amount=Decimal("40.0000"),
        consumed=None,
        status="frozen",
        rate_snapshot={"resolution": "1080p"},
    )

    class StubCcAdapter(CcVideoAdapter):
        async def submit(self, **kwargs) -> VideoProviderResult:
            return VideoProviderResult(
                task_id="task_123",
                status="completed",
                url="https://ddw.ty8888.xyz/proxy/down_video?token=abc",
            )

    dl_calls = 0

    async def flaky_download(_url: str, target: Path) -> int:
        nonlocal dl_calls
        dl_calls += 1
        data = b"partial" if dl_calls == 1 else b"valid-mp4-data"
        await asyncio.to_thread(target.write_bytes, data)
        return len(data)

    async def strict_probe(target: Path, **_kwargs) -> float:
        if await asyncio.to_thread(target.read_bytes) == b"partial":
            raise ValueError("视频文件元数据校验失败：[mov,mp4] moov atom not found")
        return 15.02

    await run_clip_video_job_core(
        sessions=db.session_factory,
        redis=redis,
        settings=Settings(environment="test"),
        job_id=job_id,
        adapter=StubCcAdapter(),
        storage_loader=lambda _s: _async_return(storage),
        file_downloader=flaky_download,
        duration_prober=strict_probe,
        poll_interval_seconds=0.0,
        enforce_min_interval=False,
        transfer_attempts=3,
        transfer_retry_delay_seconds=0.0,
    )

    assert dl_calls == 2
    assert db.jobs[job_id].status == "succeeded"
    assert db.clips[clip_id].video_status == "ready"
    assert db.clips[clip_id].video_url == f"https://cdn.example.com/framedrama/1/videos/{job_id}.mp4"
    assert db.reservations[res_id].status == "settled"
    assert db.users[1].frozen == Decimal("0.0000")

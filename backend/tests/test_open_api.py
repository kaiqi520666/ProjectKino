import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.db.session import get_session
from app.main import create_app
from app.modules.auth.models import User
from app.modules.catalog.models import AiModel, AiProvider, ImageModelPrice, VideoModelPrice
from app.modules.credits.models import CreditReservation
from app.modules.jobs.models import Job
from app.modules.media_providers.cangyuan_image import ImageProviderResult
from app.modules.media_providers.cc_video import VideoProviderResult
from app.modules.open_api.schemas import (
    OpenAiImageGenerateRequest,
    OpenAiVideoCreateRequest,
    OpenAiVideoMediaItem,
)
from app.modules.open_api.service import (
    cleanup_expired_api_media_once,
    format_task_id,
    generate_api_key,
    normalize_image_request_params,
    normalize_video_request_params,
    parse_task_id,
    serialize_openai_image_task,
    serialize_openai_video_task,
    validate_external_reference_urls,
)
from app.modules.settings.models import SystemSetting
from app.modules.storage.oss import OssConfig, OssStorage
from app.workers.image_tasks import run_asset_image_job_core
from app.workers.task_utils import (
    _get_api_image_semaphore,
    _get_api_video_download_semaphore,
    _get_api_video_semaphore,
    _get_image_semaphore,
    _get_video_download_semaphore,
    _get_video_semaphore,
)
from app.workers.video_tasks import run_clip_video_job_core


class _FakeRedis:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.published: list[tuple[str, str]] = []

    async def incr(self, key: str) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, _key: str, _ttl: int) -> bool:
        return True

    async def ttl(self, _key: str) -> int:
        return 60

    async def get(self, key: str) -> str | None:
        val = self.counts.get(key)
        return str(val) if val is not None else None

    async def delete(self, key: str) -> int:
        return 1 if self.counts.pop(key, None) is not None else 0

    async def publish(self, channel: str, payload: str) -> int:
        self.published.append((channel, payload))
        return 1


class _FakeOssStorage(OssStorage):
    def __init__(self) -> None:
        super().__init__(
            OssConfig(
                endpoint="https://oss-cn-hangzhou.aliyuncs.com",
                bucket="test-bucket",
                access_key_id="ak",
                access_key_secret="sk",
                public_domain="https://cdn.example.com",
                prefix="framedrama",
            )
        )
        self.objects: dict[str, bytes] = {}
        self.deleted_keys: list[str] = []

    def put_bytes(self, key: str, body: bytes, mime_type: str) -> None:
        self.objects[key] = body

    def put_file(self, key: str, path: str, mime_type: str) -> None:
        self.objects[key] = Path(path).read_bytes()

    def delete_objects(self, keys: list[str], *, required_prefix: str | None = None) -> int:
        prefix = (required_prefix or f"{self.config.prefix}/").lstrip("/")
        valid = [k for k in dict.fromkeys(keys) if isinstance(k, str) and k.startswith(prefix)]
        for k in valid:
            self.objects.pop(k, None)
            self.deleted_keys.append(k)
        return len(valid)


# ---------------------------------------------------------------------------
# 1. Pure unit tests (no DB required)
# ---------------------------------------------------------------------------


def test_api_key_generation_and_task_id_parsing():
    raw, preview = generate_api_key()
    assert raw.startswith("sk-fd-")
    assert len(raw) == 46
    assert preview.startswith("sk-fd-")
    assert "..." in preview

    uid = uuid4()
    img_tid = format_task_id("api_image", uid)
    vid_tid = format_task_id("api_video", uid)
    assert img_tid == f"img_{uid}"
    assert vid_tid == f"vid_{uid}"
    assert parse_task_id(img_tid, expected_prefix="img") == uid
    assert parse_task_id(str(uid), expected_prefix="img") == uid
    assert parse_task_id(vid_tid, expected_prefix="vid") == uid

    with pytest.raises(AppError) as wrong_prefix:
        parse_task_id(vid_tid, expected_prefix="img")
    assert wrong_prefix.value.status_code == 404

    with pytest.raises(AppError) as invalid_uuid:
        parse_task_id("img_not-a-uuid", expected_prefix="img")
    assert invalid_uuid.value.status_code == 404


def test_normalize_image_and_video_request_params():
    req = OpenAiImageGenerateRequest(
        model="gpt-image-2",
        prompt="a cyberpunk alley",
        size="1024x1024",
        quality="high",
        images=["https://cdn.example.com/a.png"],
        image="https://cdn.example.com/b.png",
    )
    ratio, tier, refs = normalize_image_request_params(req)
    assert ratio == "1:1"
    assert tier == "4k"
    assert refs == ["https://cdn.example.com/a.png", "https://cdn.example.com/b.png"]

    with pytest.raises(AppError) as bad_n:
        normalize_image_request_params(OpenAiImageGenerateRequest(prompt="hi", n=2))
    assert bad_n.value.code == "invalid_n"

    with pytest.raises(AppError) as bad_fmt:
        normalize_image_request_params(
            OpenAiImageGenerateRequest(prompt="hi", response_format="b64_json")
        )
    assert bad_fmt.value.code == "invalid_response_format"

    vreq = OpenAiVideoCreateRequest(
        model="cc-sd2-fast-720",
        prompt="camera push in on @[图片1]",
        size="1280x720",
        seconds=6,
        reference_images=["https://cdn.example.com/1.png"],
        media=[
            OpenAiVideoMediaItem(type="reference_video", url="https://cdn.example.com/v.mp4"),
            OpenAiVideoMediaItem(type="reference_audio", url="https://cdn.example.com/a.mp3"),
        ],
    )
    vratio, vres, vdur, vimgs, vvids, vauds = normalize_video_request_params(vreq)
    assert vratio == "16:9"
    assert vres == "720p"
    assert vdur == 6
    assert vimgs == ["https://cdn.example.com/1.png"]
    assert vvids == ["https://cdn.example.com/v.mp4"]
    assert vauds == ["https://cdn.example.com/a.mp3"]


async def test_validate_external_reference_urls_blocks_ssrf_and_dns_timeout():
    with pytest.raises(AppError) as bad_scheme:
        await validate_external_reference_urls(
            ["file:///etc/passwd"], label="参考图", param_name="images"
        )
    assert bad_scheme.value.code == "invalid_reference_url"

    with pytest.raises(AppError) as private_ip:
        await validate_external_reference_urls(
            ["http://127.0.0.1/secret.png"], label="参考图", param_name="images"
        )
    assert private_ip.value.code == "invalid_reference_url"

    with pytest.raises(AppError) as too_long:
        await validate_external_reference_urls(
            ["https://example.com/" + "a" * 2050], label="参考图", param_name="images"
        )
    assert too_long.value.code == "invalid_reference_url"

    async def slow_dns(_url: str) -> str:
        await asyncio.sleep(0.5)
        return _url

    with pytest.raises(AppError) as timeout_err:
        await validate_external_reference_urls(
            ["https://slow.example.com/img.png"],
            label="参考图",
            param_name="images",
            validator=slow_dns,
            dns_timeout_seconds=0.05,
        )
    assert timeout_err.value.code == "reference_url_dns_timeout"

    async def allow_public(url: str) -> str:
        return url

    ok = await validate_external_reference_urls(
        ["https://cdn.example.com/ok.png"],
        label="参考图",
        param_name="images",
        validator=allow_public,
    )
    assert ok == ["https://cdn.example.com/ok.png"]


def test_openai_task_serialization_covers_review_sanitization_and_24h_expiry():
    now = datetime.now(UTC)
    jid = uuid4()

    # Active completed image -> returns url
    img_job = Job(
        id=jid,
        user_id=1,
        job_type="api_image",
        status="succeeded",
        progress=100,
        input_payload={"modelId": "gpt-image-2", "tier": "1k", "ratio": "16:9"},
        result_payload={"imageUrl": "https://cdn.example.com/framedrama/api-temp/1/images/x.png"},
        created_at=now - timedelta(minutes=2),
        finished_at=now - timedelta(minutes=1),
        media_expires_at=now + timedelta(hours=23),
    )
    res = CreditReservation(
        id=uuid4(),
        user_id=1,
        business_type="image",
        business_id=jid,
        model_id="gpt-image-2",
        amount=Decimal("2.0000"),
        consumed=Decimal("2.0000"),
        status="settled",
    )
    out = serialize_openai_image_task(img_job, reservation=res, now=now)
    assert out["status"] == "completed"
    assert out["expired"] is False
    assert out["data"] == [{"url": "https://cdn.example.com/framedrama/api-temp/1/images/x.png"}]
    assert out["usage"] == {"credits": "2.0000"}

    # After 24h expiry -> data is empty, expired is True
    expired_out = serialize_openai_image_task(
        img_job, reservation=res, now=now + timedelta(hours=25)
    )
    assert expired_out["expired"] is True
    assert expired_out["data"] == []

    # Review job -> mapped to failed with pending_manual_review
    review_job = Job(
        id=uuid4(),
        user_id=1,
        job_type="api_video",
        status="review",
        progress=60,
        input_payload={
            "modelId": "cc-sd2-fast-720",
            "resolution": "720p",
            "ratio": "16:9",
            "durationSeconds": 5,
        },
        error_code="poll_timeout",
        error_message="CC 视频供应商超时 http://internal.cc/v1",
        created_at=now,
    )
    review_out = serialize_openai_video_task(review_job, now=now)
    assert review_out["status"] == "failed"
    assert review_out["error"]["code"] == "pending_manual_review"
    assert "CC" not in review_out["error"]["message"]

    # Failed job with upstream provider name -> sanitized
    failed_job = Job(
        id=uuid4(),
        user_id=1,
        job_type="api_image",
        status="failed",
        progress=20,
        input_payload={"modelId": "gpt-image-2"},
        error_code="provider_failed",
        error_message="沧元供应商返回 NSFW safety violation",
        created_at=now,
    )
    failed_out = serialize_openai_image_task(failed_job, now=now)
    assert failed_out["status"] == "failed"
    assert "沧元" not in failed_out["error"]["message"]
    assert "安全审核" in failed_out["error"]["message"]


async def test_api_semaphores_are_isolated_from_studio_semaphores():
    assert _get_api_image_semaphore(4) is not _get_image_semaphore(4)
    assert _get_api_video_semaphore(3) is not _get_video_semaphore(3)
    assert _get_api_video_download_semaphore(1) is not _get_video_download_semaphore(1)


async def test_openai_v1_error_format_middleware_and_handlers():
    app = create_app(Settings(environment="test", max_request_body_bytes=2048))
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Missing auth -> 401 OpenAI error format
        r_auth = await client.get("/v1/models")
        assert r_auth.status_code == 401
        body = r_auth.json()
        assert "error" in body
        assert body["error"]["type"] == "authentication_error"
        assert body["error"]["code"] == "missing_api_key"

        # Unknown route under /v1 -> 404 OpenAI error format
        r_404 = await client.get("/v1/does-not-exist")
        assert r_404.status_code == 404
        assert r_404.json()["error"]["type"] == "not_found_error"

        # Payload too large under /v1 -> 413 OpenAI error format
        r_413 = await client.post(
            "/v1/images/generations",
            content=b"x" * 3000,
            headers={"Content-Type": "application/json"},
        )
        assert r_413.status_code == 413
        assert r_413.json()["error"]["code"] == "payload_too_large"


def test_oss_api_temp_key_prefix_isolation():
    storage = _FakeOssStorage()
    key = storage.make_api_temp_key(42, "images", "abc.png")
    assert key == "framedrama/api-temp/42/images/abc.png"
    assert key.startswith(storage.api_temp_prefix)
    perm_key = storage.make_key(42, "images", "perm.png")
    storage.objects[key] = b"temp"
    storage.objects[perm_key] = b"perm"
    deleted = storage.delete_objects([key, perm_key], required_prefix=storage.api_temp_prefix)
    assert deleted == 1
    assert key not in storage.objects
    assert perm_key in storage.objects


async def test_cleanup_expired_api_media_once_deletes_only_api_temp_keys():
    now = datetime.now(UTC)
    storage = _FakeOssStorage()
    temp_img_key = storage.make_api_temp_key(7, "images", "temp.png")
    temp_vid_key = storage.make_api_temp_key(7, "videos", "temp.mp4")
    perm_key = storage.make_key(7, "images", "permanent.png")
    storage.objects[temp_img_key] = b"img"
    storage.objects[temp_vid_key] = b"vid"
    storage.objects[perm_key] = b"perm"

    due_img = Job(
        id=uuid4(),
        user_id=7,
        job_type="api_image",
        status="succeeded",
        result_payload={"imageKey": temp_img_key},
        media_expires_at=now - timedelta(minutes=5),
    )
    due_vid = Job(
        id=uuid4(),
        user_id=7,
        job_type="api_video",
        status="succeeded",
        result_payload={"videoKey": temp_vid_key},
        media_expires_at=now - timedelta(minutes=1),
    )
    # Malicious/misconfigured non-temp key should be ignored by prefix guard
    weird_job = Job(
        id=uuid4(),
        user_id=7,
        job_type="api_image",
        status="succeeded",
        result_payload={"imageKey": perm_key},
        media_expires_at=now - timedelta(minutes=2),
    )

    class _FakeSession:
        def __init__(self, rows: list[Job]) -> None:
            self._rows = rows
            self.committed = False

        async def __aenter__(self) -> "_FakeSession":
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def scalars(self, _stmt: Any) -> list[Job]:
            return list(self._rows)

        async def commit(self) -> None:
            self.committed = True

    fake_session = _FakeSession([due_img, due_vid, weird_job])
    counts = await cleanup_expired_api_media_once(
        sessions=lambda: fake_session,  # type: ignore[arg-type]
        storage_loader=lambda _s: asyncio.sleep(0, result=storage),
        now=now,
    )
    assert fake_session.committed is True
    assert counts == {"checked": 3, "deleted_objects": 2, "marked_jobs": 3}
    assert temp_img_key not in storage.objects
    assert temp_vid_key not in storage.objects
    assert perm_key in storage.objects
    assert due_img.media_cleaned_at == now
    assert due_vid.media_cleaned_at == now


# ---------------------------------------------------------------------------
# 2. PostgreSQL end-to-end integration tests (auto-skipped if PG unavailable)
# ---------------------------------------------------------------------------


@pytest.mark.integration
async def test_open_api_end_to_end_keys_image_video_cleanup_and_admin(
    pg_sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
):
    fake_redis = _FakeRedis()
    fake_oss = _FakeOssStorage()
    dispatched: list[tuple[str, str]] = []

    async def fake_enqueue_api_image(job_id: UUID | str) -> None:
        dispatched.append(("api_image", str(job_id)))

    async def fake_enqueue_api_video(job_id: UUID | str) -> None:
        dispatched.append(("api_video", str(job_id)))

    async def fake_validate_public_url(url: str) -> str:
        if "127.0.0.1" in url or "localhost" in url:
            raise ValueError("拒绝访问非公网媒体地址")
        return url

    monkeypatch.setattr("app.api.open_v1.routes.enqueue_api_image_job", fake_enqueue_api_image)
    monkeypatch.setattr("app.api.open_v1.routes.enqueue_api_video_job", fake_enqueue_api_video)
    monkeypatch.setattr("app.modules.open_api.service.validate_public_media_url", fake_validate_public_url)
    monkeypatch.setattr(
        "app.modules.catalog.validation.load_storage",
        lambda _s: asyncio.sleep(0, result=fake_oss),
    )

    # Seed user, admin, providers, models, prices, OSS setting
    async with pg_sessions() as session:
        user = User(
            email="dev@example.com",
            password_hash=hash_password("secret123"),
            nickname="API Developer",
            role="user",
            status="active",
            balance=Decimal("100.0000"),
            frozen=Decimal("0.0000"),
            usage_multiplier=Decimal("1.0000"),
        )
        admin = User(
            email="admin@example.com",
            password_hash=hash_password("admin123"),
            nickname="Admin",
            role="admin",
            status="active",
            balance=Decimal("0.0000"),
            frozen=Decimal("0.0000"),
        )
        session.add_all([user, admin])
        await session.flush()

        cy_provider = AiProvider(
            key="cangyuan",
            display_name="Cangyuan",
            base_url="https://cy.example.com/v1",
            api_key="cy-secret",
            adapter="cangyuan_image",
            enabled=True,
        )
        cc_provider = AiProvider(
            key="cc",
            display_name="CC Video",
            base_url="https://cc.example.com/v1",
            api_key="cc-secret",
            adapter="cc_video",
            enabled=True,
        )
        session.add_all([cy_provider, cc_provider])
        await session.flush()

        img_model = AiModel(
            id="gpt-image-2",
            provider_id=cy_provider.id,
            media_type="image",
            category="GPT Image 2",
            display_name="GPT Image 2",
            upstream_model_id="gpt-image-2-x",
            enabled=True,
            upstream_available=True,
            is_default=True,
            capabilities={
                "tiers": ["1k", "2k"],
                "ratios": ["16:9", "1:1"],
                "maxReferenceImages": 4,
            },
            defaults={"tier": "1k"},
        )
        vid_model = AiModel(
            id="cc-sd2-fast-720",
            provider_id=cc_provider.id,
            media_type="video",
            category="Seedance 2.0",
            display_name="Seedance 2.0 Fast 720p",
            upstream_model_id="cc-sd2-fast-720",
            enabled=True,
            upstream_available=True,
            is_default=True,
            capabilities={
                "resolutions": ["720p"],
                "ratios": ["16:9", "9:16"],
                "minDuration": 4,
                "maxDuration": 15,
                "maxReferenceImages": 4,
                "maxReferenceVideos": 2,
                "maxReferenceAudios": 2,
                "maxPromptChars": 5000,
            },
            defaults={"resolution": "720p", "duration": 5},
        )
        session.add_all([img_model, vid_model])
        await session.flush()

        session.add_all(
            [
                ImageModelPrice(model_id="gpt-image-2", tier="1k", credit_price=Decimal("3.0000")),
                ImageModelPrice(model_id="gpt-image-2", tier="2k", credit_price=Decimal("6.0000")),
                VideoModelPrice(
                    model_id="cc-sd2-fast-720",
                    rule_key="default",
                    unit="call",
                    credit_price=Decimal("10.0000"),
                ),
                SystemSetting(
                    key="storage.oss",
                    value={
                        "endpoint": "https://oss-cn-hangzhou.aliyuncs.com",
                        "bucket": "test-bucket",
                        "access_key_id": "ak",
                        "access_key_secret": "sk",
                        "public_base_url": "https://cdn.example.com",
                        "prefix": "framedrama",
                    },
                ),
            ]
        )
        await session.commit()
        user_id = user.id
        admin_id = admin.id

    cfg = Settings(
        environment="test",
        api_user_max_inflight_images=2,
        api_user_max_inflight_videos=1,
        api_max_keys_per_user=2,
    )
    app = create_app(cfg)
    app.state.settings = cfg
    app.state.sessions = pg_sessions
    app.state.redis = fake_redis
    app.state.http = None

    async def override_session():
        async with pg_sessions() as s:
            yield s

    app.dependency_overrides[get_session] = override_session

    # Wire session auth for web endpoints
    async def fake_resolve_session(_redis: Any, _settings: Any, token: str) -> int | None:
        if token == "user-token":
            return user_id
        if token == "admin-token":
            return admin_id
        return None

    monkeypatch.setattr("app.modules.auth.deps.resolve_session_user_id", fake_resolve_session)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Public catalog works without login
        pub_resp = await client.get("/api/v1/public/api-models")
        assert pub_resp.status_code == 200
        pub_data = pub_resp.json()["data"]
        assert len(pub_data["image"]) == 1
        assert len(pub_data["video"]) == 1
        assert pub_data["limits"]["mediaRetentionHours"] == 24

        # 2. Web API Key CRUD + max keys limit (2)
        user_headers = {"Authorization": "Bearer user-token"}
        k1_resp = await client.post("/api/v1/api-keys", json={"name": "主密钥"}, headers=user_headers)
        k1 = k1_resp.json()["data"]
        k2_resp = await client.post("/api/v1/api-keys", json={"name": "备用密钥"}, headers=user_headers)
        k2 = k2_resp.json()["data"]
        k3_resp = await client.post("/api/v1/api-keys", json={"name": "超限密钥"}, headers=user_headers)
        assert k3_resp.status_code == 400
        assert k3_resp.json()["code"] == "api_key_limit_reached"

        # Plaintext key is repeatedly readable from list
        listed = (await client.get("/api/v1/api-keys", headers=user_headers)).json()["data"]
        assert listed["total"] == 2
        assert any(item["apiKey"] == k1["apiKey"] for item in listed["items"])

        # Disable key -> /v1 returns 401 immediately
        await client.patch(f"/api/v1/api-keys/{k1['id']}", json={"status": "disabled"}, headers=user_headers)
        api_headers = {"Authorization": f"Bearer {k1['apiKey']}"}
        assert (await client.get("/v1/models", headers=api_headers)).status_code == 401

        # Re-enable key -> /v1/models & /v1/credits/balance succeed
        await client.patch(f"/api/v1/api-keys/{k1['id']}", json={"status": "active"}, headers=user_headers)
        models_resp = await client.get("/v1/models", headers=api_headers)
        assert models_resp.status_code == 200
        assert models_resp.json()["object"] == "list"
        assert {m["id"] for m in models_resp.json()["data"]} == {"gpt-image-2", "cc-sd2-fast-720"}

        bal_resp = await client.get("/v1/credits/balance", headers=api_headers)
        assert bal_resp.status_code == 200
        assert bal_resp.json()["balance"] == "100.0000"

        # 3. Validate /v1/images/edits requires at least one reference image
        edit_missing_ref = await client.post(
            "/v1/images/edits",
            json={
                "model": "gpt-image-2",
                "prompt": "make it night time",
                "size": "16:9",
                "tier": "1k",
            },
            headers=api_headers,
        )
        assert edit_missing_ref.status_code == 400
        assert edit_missing_ref.json()["error"]["code"] == "reference_images_required"

        # 4. Submit image with Idempotency-Key (second call reuses same task & does not double freeze)
        img_submit_1 = await client.post(
            "/v1/images/generations",
            json={
                "model": "gpt-image-2",
                "prompt": "bamboo forest heroine",
                "size": "16:9",
                "tier": "1k",
                "images": ["https://cdn.example.com/ref.png"],
            },
            headers={**api_headers, "Idempotency-Key": "idem-img-001"},
        )
        assert img_submit_1.status_code == 200
        assert img_submit_1.headers.get("retry-after") == "5"
        img_task_id = img_submit_1.json()["id"]
        assert img_task_id.startswith("img_")

        img_submit_2 = await client.post(
            "/v1/images/generations",
            json={
                "model": "gpt-image-2",
                "prompt": "bamboo forest heroine",
                "size": "16:9",
                "tier": "1k",
            },
            headers={**api_headers, "Idempotency-Key": "idem-img-001"},
        )
        assert img_submit_2.status_code == 200
        assert img_submit_2.json()["id"] == img_task_id
        assert len(dispatched) == 1

        # Execute image worker with stub adapter -> writes under api-temp/ and sets 24h expiry
        class StubImgAdapter:
            def build_payload(self, **kwargs: Any) -> tuple[dict[str, Any], str]:
                return dict(kwargs), "edits" if kwargs.get("reference_urls") else "generations"

            async def submit(self, **_kwargs: Any) -> ImageProviderResult:
                return ImageProviderResult(
                    task_id="up-img-1",
                    url="https://upstream.example.com/out.png",
                    status="completed",
                )

            async def query(self, **_kwargs: Any) -> ImageProviderResult:
                return ImageProviderResult(
                    task_id="up-img-1",
                    url="https://upstream.example.com/out.png",
                    status="completed",
                )

        png_header = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        img_job_uuid = parse_task_id(img_task_id, expected_prefix="img")
        await run_asset_image_job_core(
            sessions=pg_sessions,
            redis=fake_redis,
            settings=cfg,
            job_id=img_job_uuid,
            adapter=StubImgAdapter(),  # type: ignore[arg-type]
            storage_loader=lambda _s: asyncio.sleep(0, result=fake_oss),
            downloader=lambda _u: asyncio.sleep(0, result=png_header),
            poll_interval_seconds=0.0,
        )

        # Poll completed image via /v1/images/generations/{task_id}
        img_poll = await client.get(f"/v1/images/generations/{img_task_id}", headers=api_headers)
        assert img_poll.status_code == 200
        img_body = img_poll.json()
        assert img_body["status"] == "completed"
        assert img_body["expired"] is False
        assert "/api-temp/" in img_body["data"][0]["url"]
        assert img_body["usage"] == {"credits": "3.0000"}

        # 4. Submit video + verify inflight limit (limit=1 -> second returns 429)
        vid_submit_1 = await client.post(
            "/v1/videos",
            json={
                "model": "cc-sd2-fast-720",
                "prompt": "@[图片1] 缓缓拔剑",
                "ratio": "16:9",
                "resolution": "720p",
                "duration": 5,
                "reference_images": ["https://cdn.example.com/char.png"],
                "reference_videos": ["https://cdn.example.com/motion.mp4"],
                "reference_audios": ["https://cdn.example.com/bgm.mp3"],
            },
            headers=api_headers,
        )
        assert vid_submit_1.status_code == 200
        assert vid_submit_1.headers.get("retry-after") == "20"
        vid_task_id = vid_submit_1.json()["id"]

        vid_submit_over = await client.post(
            "/v1/videos",
            json={"model": "cc-sd2-fast-720", "prompt": "second concurrent video", "duration": 5},
            headers=api_headers,
        )
        assert vid_submit_over.status_code == 429
        assert vid_submit_over.json()["error"]["code"] == "api_concurrency_limit_exceeded"

        # Execute video worker -> persists to api-temp/ and settles credits
        class StubVidAdapter:
            minimum_poll_interval = 0

            def build_payload(self, **kwargs: Any) -> dict[str, Any]:
                return dict(kwargs)

            async def submit(self, **_kwargs: Any) -> VideoProviderResult:
                return VideoProviderResult(
                    task_id="up-vid-1",
                    url="https://upstream.example.com/out.mp4",
                    status="completed",
                    progress=100,
                )

            async def query(self, **_kwargs: Any) -> VideoProviderResult:
                return VideoProviderResult(
                    task_id="up-vid-1",
                    url="https://upstream.example.com/out.mp4",
                    status="completed",
                    progress=100,
                )

        async def fake_download_mp4(_url: str, dest: Path) -> int:
            await asyncio.to_thread(dest.write_bytes, b"fake-mp4-bytes")
            return 14

        vid_job_uuid = parse_task_id(vid_task_id, expected_prefix="vid")
        await run_clip_video_job_core(
            sessions=pg_sessions,
            redis=fake_redis,
            settings=cfg,
            job_id=vid_job_uuid,
            adapter=StubVidAdapter(),  # type: ignore[arg-type]
            storage_loader=lambda _s: asyncio.sleep(0, result=fake_oss),
            file_downloader=fake_download_mp4,
            duration_prober=lambda *_a, **_kw: asyncio.sleep(0, result=5.0),
            poll_interval_seconds=0.0,
            enforce_min_interval=False,
        )

        vid_poll = await client.get(f"/v1/videos/{vid_task_id}", headers=api_headers)
        assert vid_poll.status_code == 200
        assert vid_poll.json()["status"] == "completed"
        assert "/api-temp/" in vid_poll.json()["video_url"]
        assert vid_poll.json()["usage"] == {"credits": "10.0000"}

        # 5. Simulate 24h expiration -> cleanup_expired_api_media_once deletes OSS objects
        future_time = datetime.now(UTC) + timedelta(hours=25)
        cleanup = await cleanup_expired_api_media_once(
            sessions=pg_sessions,
            storage_loader=lambda _s: asyncio.sleep(0, result=fake_oss),
            now=future_time,
        )
        assert cleanup["deleted_objects"] == 2
        assert cleanup["marked_jobs"] == 2

        img_poll_expired = await client.get(f"/v1/images/generations/{img_task_id}", headers=api_headers)
        assert img_poll_expired.json()["expired"] is True
        assert img_poll_expired.json()["data"] == []

        # 6. Delete key -> historical task logs still preserve key name snapshot
        await client.delete(f"/api/v1/api-keys/{k1['id']}", headers=user_headers)
        tasks_resp = await client.get("/api/v1/api-keys/tasks", headers=user_headers)
        assert tasks_resp.status_code == 200
        task_items = tasks_resp.json()["data"]["items"]
        assert len(task_items) == 2
        assert all(item["apiKeyName"] == "主密钥" for item in task_items)

        # 7. Admin rescue & refund work on api_image review job
        api_headers_2 = {"Authorization": f"Bearer {k2['apiKey']}"}
        rev_submit = await client.post(
            "/v1/images/generations",
            json={"model": "gpt-image-2", "prompt": "review test", "tier": "1k"},
            headers=api_headers_2,
        )
        rev_uuid = parse_task_id(rev_submit.json()["id"], expected_prefix="img")
        async with pg_sessions() as s:
            j = await s.scalar(select(Job).where(Job.id == rev_uuid))
            assert j is not None
            j.status = "review"
            await s.commit()

        admin_headers = {"Authorization": "Bearer admin-token"}
        refund_resp = await client.post(
            f"/api/v1/admin/jobs/{rev_uuid}/refund",
            json={"reason": "核实上游未扣费"},
            headers=admin_headers,
        )
        assert refund_resp.status_code == 200
        assert refund_resp.json()["data"]["status"] == "failed"

        # Balance should be 100 - 3 (image) - 10 (video) = 87.0000
        final_bal = await client.get("/v1/credits/balance", headers=api_headers_2)
        assert final_bal.json()["balance"] == "87.0000"
        assert final_bal.json()["frozen"] == "0.0000"

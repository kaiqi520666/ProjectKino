import inspect
import io
import socket
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, Request
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1 import canvases as canvases_api
from app.api.v1 import projects as projects_api
from app.api.v1.projects import assets as projects_assets
from app.api.v1.projects import core as projects_core
from app.api.v1.projects import storyboard as projects_storyboard
from app.core.body_limit import RequestBodyLimitMiddleware
from app.core.errors import AppError, register_errors
from app.core.logging import _redact_sensitive
from app.modules.canvas.schemas import CanvasGenerateRequest
from app.modules.catalog.service import quote_video_price
from app.modules.jobs.service import ACTIVE_JOB_STATUSES
from app.modules.storage import media as storage_media
from app.modules.studio.schemas import (
    GenerateAssetImageRequest,
    GenerateClipGridRequest,
    GenerateClipVideoRequest,
    GenerateProjectRequest,
    ProjectSettingsIn,
)
from app.workers import ai_tasks
from scripts.create_admin import resolve_admin_password


def _make_fake_job(**overrides):
    now = datetime.now(UTC)
    defaults = {
        "id": uuid4(),
        "user_id": 7,
        "project_id": uuid4(),
        "canvas_id": None,
        "job_type": "script_generate",
        "target_id": None,
        "status": "queued",
        "step_index": 0,
        "step_total": 3,
        "step_label": "任务已排队",
        "progress": 0,
        "input_payload": {},
        "result_payload": None,
        "usage_summary": None,
        "error_code": None,
        "error_message": None,
        "created_at": now,
        "started_at": None,
        "finished_at": None,
        "updated_at": now,
        "lease_token": None,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class _DummySession:
    def __init__(self, scalar_results: list | None = None, scalars_results: list | None = None) -> None:
        self._scalar_results = list(scalar_results or [])
        self._scalars_results = list(scalars_results or [])
        self.added: list = []
        self.commits = 0
        self.flushes = 0
        self.statements: list = []

    def add(self, obj) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        self.flushes += 1

    async def commit(self) -> None:
        self.commits += 1

    async def refresh(self, _obj) -> None:
        return None

    async def scalar(self, stmt):
        self.statements.append(stmt)
        if self._scalar_results:
            return self._scalar_results.pop(0)
        return None

    async def scalars(self, stmt):
        self.statements.append(stmt)
        if self._scalars_results:
            return self._scalars_results.pop(0)
        return []


async def test_canvas_video_generation_passes_rule_key_to_quote_video_price(monkeypatch):
    """P0-1: 画布生视频必须传入 rule_key=resolution，避免 TypeError 500。"""
    canvas_id = uuid4()
    job_id = uuid4()
    user = SimpleNamespace(id=7, usage_multiplier=Decimal("1.0000"))
    canvas = SimpleNamespace(id=canvas_id, name="测试画布")
    model = SimpleNamespace(id="seedance-2", display_name="Seedance 2.0", capabilities={})
    limits = {
        "minDuration": 4,
        "maxDuration": 12,
        "maxPromptChars": 2000,
        "maxReferenceImages": 4,
        "maxReferenceVideos": 1,
        "maxReferenceAudios": 1,
    }

    async def fake_get_user_canvas(_session, *, canvas_id, user_id, for_update=False):
        return canvas

    async def fake_validate_video(_session, *, model_id, resolution, ratio):
        return model, limits

    real_sig = inspect.signature(quote_video_price)
    captured_quote_kwargs: dict = {}

    async def checked_quote_video_price(session, **kwargs):
        # 用真实 quote_video_price 签名校验，确保形参名完全匹配。
        real_sig.bind(session, **kwargs)
        captured_quote_kwargs.update(kwargs)
        return Decimal("15.0000"), {"ruleKey": kwargs.get("rule_key")}

    created_job = _make_fake_job(
        id=job_id,
        project_id=None,
        canvas_id=canvas_id,
        job_type="canvas_video",
        target_id="node-v1",
    )

    async def fake_create_job(_session, **_kwargs):
        return created_job, True

    frozen_calls: list[dict] = []

    async def fake_freeze(_session, **kwargs):
        frozen_calls.append(kwargs)

    enqueued: list[str] = []

    async def fake_kiq(jid):
        enqueued.append(str(jid))

    monkeypatch.setattr(canvases_api, "get_user_canvas", fake_get_user_canvas)
    monkeypatch.setattr(canvases_api, "validate_video_model_and_infra", fake_validate_video)
    monkeypatch.setattr(canvases_api, "quote_video_price", checked_quote_video_price)
    monkeypatch.setattr(canvases_api, "create_job_with_status", fake_create_job)
    monkeypatch.setattr(canvases_api, "freeze_media_credits", fake_freeze)
    monkeypatch.setattr(canvases_api, "enqueue_clip_video_job", fake_kiq)

    session = _DummySession(scalar_results=[None])
    resp = await canvases_api.generate_canvas_node_endpoint(
        canvas_id=canvas_id,
        node_id="node-v1",
        body=CanvasGenerateRequest(
            kind="video",
            prompt="海边日落镜头推进",
            model_id="seedance-2",
            resolution="720p",
            ratio="16:9",
            duration_seconds=5,
        ),
        idempotency_key=None,
        user=user,  # type: ignore[arg-type]
        session=session,  # type: ignore[arg-type]
    )

    assert captured_quote_kwargs["rule_key"] == "720p"
    assert captured_quote_kwargs["duration_seconds"] == 5
    assert len(frozen_calls) == 1
    assert session.commits == 1
    assert enqueued == [str(job_id)]
    assert resp.data.job.id == job_id


async def test_create_and_generate_project_idempotency_hit_skips_orphan_project(monkeypatch):
    """P0-2: /projects/generate 命中幂等键时不得创建孤儿 Project 或重复入队。"""
    existing_project_id = uuid4()
    existing_job = _make_fake_job(project_id=existing_project_id, job_type="script_generate")
    user = SimpleNamespace(id=7)

    async def fake_find_idem(_session, *, user_id, idempotency_key):
        assert user_id == 7
        assert idempotency_key == "script_gen:7:retry-key-1"
        return existing_job

    kiq_called = False

    async def fake_kiq(_jid: str):
        nonlocal kiq_called
        kiq_called = True

    monkeypatch.setattr(projects_core, "find_job_by_idempotency_key", fake_find_idem)
    monkeypatch.setattr(projects_core, "enqueue_llm_job", fake_kiq)

    session = _DummySession()
    req = GenerateProjectRequest(
        mode="story",
        text="一个关于时间循环的短剧创意",
        settings=ProjectSettingsIn(name="时间循环", episode_count=1, visual_style="cinematic"),
    )
    resp = await projects_api.create_and_generate_project(
        body=req,
        idempotency_key="retry-key-1",
        user=user,  # type: ignore[arg-type]
        session=session,  # type: ignore[arg-type]
    )

    assert resp.data.project_id == existing_project_id
    assert resp.data.job.id == existing_job.id
    assert session.added == []
    assert session.commits == 0
    assert kiq_called is False


async def test_media_endpoints_idempotency_hit_precedes_active_job_409(monkeypatch):
    """P0-3: 生图/生视频/分镜宫格/画布生成命中幂等键时，必须先返回原任务而非 409。"""
    project_id = uuid4()
    asset_id = uuid4()
    clip_id = uuid4()
    canvas_id = uuid4()
    user = SimpleNamespace(id=7, usage_multiplier=Decimal("1.0000"))
    project = SimpleNamespace(id=project_id, settings={"ratio": "16:9"})
    asset = SimpleNamespace(id=asset_id, name="女主", prompt="古装少女特写")
    clip = SimpleNamespace(id=clip_id, clip_index=1, prompt="雨水滑落剑锋", cuts=[{"shot": 1}])
    canvas = SimpleNamespace(id=canvas_id, name="测试画布")

    async def fake_get_owned_project(_session, *, project_id, user_id):
        return project

    async def fake_get_user_canvas(_session, *, canvas_id, user_id, for_update=False):
        return canvas

    monkeypatch.setattr(projects_assets, "get_owned_project", fake_get_owned_project)
    monkeypatch.setattr(projects_storyboard, "get_owned_project", fake_get_owned_project)
    monkeypatch.setattr(canvases_api, "get_user_canvas", fake_get_user_canvas)

    # 1) generate_asset_image
    existing_img_job = _make_fake_job(project_id=project_id, job_type="asset_image", target_id=str(asset_id))

    async def fake_find_img(_session, *, user_id, idempotency_key):
        assert idempotency_key == "asset_img:7:k1"
        return existing_img_job

    monkeypatch.setattr(projects_assets, "find_job_by_idempotency_key", fake_find_img)
    # 即使数据库里存在活跃任务（第二条 scalar 返回非 None），幂等命中也应直接返回而非 409。
    sess1 = _DummySession(scalar_results=[asset, uuid4()])
    res1 = await projects_api.generate_asset_image(
        project_id=project_id,
        asset_id=asset_id,
        body=GenerateAssetImageRequest(model_id="img-1", tier="1k"),
        idempotency_key="k1",
        user=user,  # type: ignore[arg-type]
        session=sess1,  # type: ignore[arg-type]
    )
    assert res1.data.job.id == existing_img_job.id
    assert sess1.commits == 0

    # 2) generate_clip_video
    existing_vid_job = _make_fake_job(project_id=project_id, job_type="clip_video", target_id=str(clip_id))

    async def fake_find_vid(_session, *, user_id, idempotency_key):
        assert idempotency_key == "clip_vid:7:k2"
        return existing_vid_job

    monkeypatch.setattr(projects_storyboard, "find_job_by_idempotency_key", fake_find_vid)
    sess2 = _DummySession(scalar_results=[clip, uuid4()])
    res2 = await projects_api.generate_clip_video(
        project_id=project_id,
        clip_id=clip_id,
        body=GenerateClipVideoRequest(model_id="vid-1", resolution="720p"),
        idempotency_key="k2",
        user=user,  # type: ignore[arg-type]
        session=sess2,  # type: ignore[arg-type]
    )
    assert res2.data.job.id == existing_vid_job.id
    assert sess2.commits == 0

    # 3) generate_clip_storyboard_grid
    existing_grid_job = _make_fake_job(project_id=project_id, job_type="asset_image", target_id=str(clip_id))

    async def fake_find_grid(_session, *, user_id, idempotency_key):
        assert idempotency_key == "clip_grid:7:k3"
        return existing_grid_job

    monkeypatch.setattr(projects_storyboard, "find_job_by_idempotency_key", fake_find_grid)
    sess3 = _DummySession(scalar_results=[clip, uuid4()])
    res3 = await projects_api.generate_clip_storyboard_grid(
        project_id=project_id,
        clip_id=clip_id,
        body=GenerateClipGridRequest(model_id="img-1", tier="1k"),
        idempotency_key="k3",
        user=user,  # type: ignore[arg-type]
        session=sess3,  # type: ignore[arg-type]
    )
    assert res3.data.job.id == existing_grid_job.id
    assert sess3.commits == 0

    # 4) generate_canvas_node_endpoint
    existing_canvas_job = _make_fake_job(
        project_id=None, canvas_id=canvas_id, job_type="canvas_image", target_id="node-1"
    )

    async def fake_find_canvas(_session, *, user_id, idempotency_key):
        assert idempotency_key == "canvas_img:7:k4"
        return existing_canvas_job

    monkeypatch.setattr(canvases_api, "find_job_by_idempotency_key", fake_find_canvas)
    sess4 = _DummySession(scalar_results=[uuid4()])
    res4 = await canvases_api.generate_canvas_node_endpoint(
        canvas_id=canvas_id,
        node_id="node-1",
        body=CanvasGenerateRequest(kind="image", prompt="赛博夜景"),
        idempotency_key="k4",
        user=user,  # type: ignore[arg-type]
        session=sess4,  # type: ignore[arg-type]
    )
    assert res4.data.job.id == existing_canvas_job.id
    assert sess4.commits == 0


async def test_llm_worker_releases_db_session_during_canvas_text_and_rewrite(monkeypatch):
    """P0-4: canvas_text / episode_rewrite 在等待 LLM 生成期间不得持有 DB 会话。"""
    active_sessions = 0
    sessions_during_llm: list[int] = []

    class _TrackedSession(_DummySession):
        def __init__(self, scalar_results=None) -> None:
            super().__init__(scalar_results=scalar_results)

        async def __aenter__(self):
            nonlocal active_sessions
            active_sessions += 1
            return self

        async def __aexit__(self, exc_type, exc, tb):
            nonlocal active_sessions
            active_sessions -= 1
            return False

    @asynccontextmanager
    async def fake_llm_slot(_redis, _settings, _model_id):
        assert active_sessions == 0
        yield

    async def fake_publish(_redis, _settings, _job):
        return None

    async def fake_heartbeat(_sessions, _job_id, _token):
        return None

    monkeypatch.setattr(ai_tasks, "acquire_llm_slot", fake_llm_slot)
    monkeypatch.setattr(ai_tasks, "publish_job_event", fake_publish)
    monkeypatch.setattr(ai_tasks, "heartbeat_job_lease", fake_heartbeat)

    # Case 1: canvas_text
    canvas_job = _make_fake_job(
        project_id=None,
        canvas_id=uuid4(),
        job_type="canvas_text",
        target_id="node-t1",
        input_payload={"prompt": "扩写旁白"},
    )

    async def fake_claim_canvas(_sessions, _job_id):
        return canvas_job, "lease-tok"

    async def fake_generate_canvas_text(_model, **_kwargs):
        sessions_during_llm.append(active_sessions)
        return "扩写后的旁白文本"

    patched: list[str] = []

    async def fake_patch_node(_session, *, text, **_kwargs):
        assert active_sessions == 1
        patched.append(text)

    monkeypatch.setattr(ai_tasks, "claim_job_lease", fake_claim_canvas)
    monkeypatch.setattr(ai_tasks, "generate_canvas_text", fake_generate_canvas_text)
    monkeypatch.setattr(ai_tasks, "patch_canvas_node_text", fake_patch_node)

    phase_c_session = _TrackedSession(scalar_results=[canvas_job])
    await ai_tasks.run_llm_job_core(
        sessions=lambda: phase_c_session,  # type: ignore[arg-type]
        redis=None,
        settings=SimpleNamespace(),
        job_id=canvas_job.id,
        model_override=(object(), "deepseek-chat"),
    )
    assert sessions_during_llm == [0]
    assert patched == ["扩写后的旁白文本"]
    assert canvas_job.status == "succeeded"
    assert active_sessions == 0

    # Case 2: episode_rewrite
    sessions_during_llm.clear()
    project = SimpleNamespace(id=uuid4(), mode="idea", source_text="")
    rewrite_job = _make_fake_job(
        project_id=project.id,
        job_type="episode_rewrite",
        input_payload={"episodeNumber": 2, "feedback": "加强冲突"},
    )

    async def fake_claim_rewrite(_sessions, _job_id):
        return rewrite_job, "lease-tok-2"

    async def fake_build_script(_session, _project):
        assert active_sessions == 1
        return SimpleNamespace(episodes=[])

    async def fake_regenerate_episode(_model, _script, ep_num, **_kwargs):
        sessions_during_llm.append(active_sessions)
        return SimpleNamespace(number=ep_num)

    persisted_ep: list[int] = []

    async def fake_persist_rewrite(_session, _project, rewritten):
        assert active_sessions == 1
        persisted_ep.append(rewritten.number)

    monkeypatch.setattr(ai_tasks, "claim_job_lease", fake_claim_rewrite)
    monkeypatch.setattr(ai_tasks, "build_script_result_from_db", fake_build_script)
    monkeypatch.setattr(ai_tasks, "regenerate_episode", fake_regenerate_episode)
    monkeypatch.setattr(ai_tasks, "persist_rewritten_episode", fake_persist_rewrite)

    rewrite_sessions = [
        _TrackedSession(scalar_results=[project]),  # Phase A 读
        _TrackedSession(scalar_results=[project, rewrite_job]),  # Phase C 写
    ]
    await ai_tasks.run_llm_job_core(
        sessions=lambda: rewrite_sessions.pop(0),  # type: ignore[arg-type]
        redis=None,
        settings=SimpleNamespace(),
        job_id=rewrite_job.id,
        model_override=(object(), "deepseek-chat"),
    )
    assert sessions_during_llm == [0]
    assert persisted_ep == [2]
    assert rewrite_job.status == "succeeded"
    assert active_sessions == 0


async def test_episode_guard_includes_polling_status():
    """P0-5: ACTIVE_JOB_STATUSES 统一包含 polling，且分镜/合成互斥校验覆盖 polling。"""
    assert ACTIVE_JOB_STATUSES == ("queued", "running", "polling")
    project_id = uuid4()
    episode = SimpleNamespace(id=uuid4(), number=3)
    polling_job = _make_fake_job(
        project_id=project_id,
        job_type="episode_compose",
        status="polling",
        target_id=str(episode.id),
        input_payload={"episodeId": str(episode.id), "episodeNumber": 3},
    )
    session = _DummySession(scalars_results=[[polling_job]])

    with pytest.raises(AppError) as exc_info:
        await projects_api._assert_no_active_episode_board_or_compose_job(
            session,  # type: ignore[arg-type]
            project_id=project_id,
            episode=episode,  # type: ignore[arg-type]
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "episode_compose_in_progress"
    compiled = session.statements[0].compile()
    assert "polling" in str(compiled.params)


async def test_request_body_limit_middleware_rejects_oversized_content_length_and_stream():
    """P1-2: 全局请求体大小上限对 Content-Length 和流式 chunked 请求均返回 413。"""
    app = FastAPI()
    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=128)

    @app.post("/echo")
    async def echo(request: Request):
        body = await request.body()
        return {"size": len(body)}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        ok_resp = await client.post("/echo", content=b"a" * 64)
        assert ok_resp.status_code == 200
        assert ok_resp.json() == {"size": 64}

        too_big_cl = await client.post("/echo", content=b"b" * 200)
        assert too_big_cl.status_code == 413
        assert too_big_cl.json()["code"] == "payload_too_large"

        async def chunked_body():
            yield b"c" * 80
            yield b"c" * 80

        too_big_stream = await client.post("/echo", content=chunked_body())
        assert too_big_stream.status_code == 413
        assert too_big_stream.json()["code"] == "payload_too_large"


async def test_validate_public_media_url_blocks_ssrf_and_redirects(monkeypatch):
    """P1-3: 媒体下载禁止内网/环回/云元数据 IP、非 HTTP 协议以及跳转至内网的重定向。"""
    for bad_url in (
        "file:///etc/passwd",
        "http://localhost/secret",
        "http://127.0.0.1/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.100.100.200/latest/meta-data/",
        "http://10.0.0.5/a.png",
        "http://[::1]/a.png",
        "http://[::ffff:127.0.0.1]/a.png",
    ):
        with pytest.raises(ValueError):
            await storage_media.validate_public_media_url(bad_url)

    def fake_getaddrinfo(host, port, type=0):
        if host == "public.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", port))]
        if host == "169.254.169.254":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(storage_media.socket, "getaddrinfo", fake_getaddrinfo)
    assert await storage_media.validate_public_media_url("https://public.example/a.png") == "https://public.example/a.png"

    class _RedirectClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        @asynccontextmanager
        async def stream(self, _method: str, url: str, **_kwargs):
            assert url == "https://public.example/redirect"
            yield SimpleNamespace(
                status_code=302,
                headers={"location": "http://169.254.169.254/latest/meta-data/"},
            )

    monkeypatch.setattr(storage_media.httpx, "AsyncClient", _RedirectClient)
    with pytest.raises(ValueError, match="非公网"):
        await storage_media.download_public_media("https://public.example/redirect", retries=1)


def test_create_admin_password_resolution(monkeypatch):
    """P1-4: create_admin 支持 --password-stdin 与交互输入，并校验最短密码长度。"""
    monkeypatch.setattr("sys.stdin", io.StringIO("strongpass123\n"))
    assert resolve_admin_password(password=None, password_stdin=True) == "strongpass123"

    prompts = iter(["secret88", "secret88"])
    monkeypatch.setattr("scripts.create_admin.getpass.getpass", lambda _msg: next(prompts))
    assert resolve_admin_password(password=None, password_stdin=False) == "secret88"

    with pytest.raises(ValueError, match="不能少于 6 位"):
        resolve_admin_password(password="12345", password_stdin=False)


async def test_http_exception_preserves_headers_and_logging_redacts_nested():
    """errors.py 透传 HTTPException.headers；logging.py 递归脱敏嵌套敏感字段。"""
    app = FastAPI()
    register_errors(app)

    @app.get("/need-auth")
    async def need_auth():
        raise StarletteHTTPException(
            status_code=401,
            detail="未认证",
            headers={"WWW-Authenticate": "Bearer"},
        )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/need-auth")
        assert resp.status_code == 401
        assert resp.headers.get("www-authenticate") == "Bearer"

    redacted = _redact_sensitive(
        None,
        "info",
        {
            "event": "upstream_error",
            "password": "plain",
            "nested": {
                "api_key": "sk-secret",
                "headers": {"Authorization": "Bearer abc", "Content-Type": "application/json"},
                "items": [{"access_key_secret": "oss-sec", "ok": 1}],
                "pair": ({"token": "tok-1"}, "keep"),
            },
        },
    )
    assert redacted["password"] == "***"
    assert redacted["nested"]["api_key"] == "***"
    assert redacted["nested"]["headers"]["Authorization"] == "***"
    assert redacted["nested"]["headers"]["Content-Type"] == "application/json"
    assert redacted["nested"]["items"][0]["access_key_secret"] == "***"
    assert redacted["nested"]["items"][0]["ok"] == 1
    assert redacted["nested"]["pair"][0]["token"] == "***"
    assert redacted["nested"]["pair"][1] == "keep"

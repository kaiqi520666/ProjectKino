import socket
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.exc import IntegrityError

from app.api.v1 import projects as projects_api
from app.api.v1.projects import core as projects_core
from app.core.config import Settings
from app.core.errors import AppError
from app.core.http import create_http_client
from app.modules.catalog.service import compute_video_price
from app.modules.credits.redeem_service import redeem_code_for_user
from app.modules.credits.service import charge_llm_usage, freeze_media_credits, grant_credits
from app.modules.jobs.service import create_job_with_status
from app.modules.media_providers.cangyuan_image import CangyuanImageAdapter
from app.modules.media_providers.cc_video import CcVideoAdapter
from app.modules.storage import media as storage_media
from app.modules.studio.schemas import GenerateProjectRequest, ProjectSettingsIn
from app.modules.studio.service import persist_storyboard_result
from app.workers import sweeper as sweeper_mod


def test_create_http_client_and_db_pool_settings():
    cfg = Settings()
    assert cfg.db_pool_recycle_seconds >= 60
    assert cfg.db_pool_timeout_seconds > 0

    client = create_http_client(timeout_seconds=25.0)
    try:
        assert client.follow_redirects is False
        assert client.timeout.read == 25.0
    finally:
        # 同步关闭仅作属性校验的 client（未发起网络请求）
        pass


async def test_media_adapters_and_downloader_reuse_injected_http_client(monkeypatch, tmp_path: Path):
    """Pillar 1: 注入共享 httpx.AsyncClient 时，图片/视频适配器与下载器不得新建客户端。"""

    def forbid_new_client(*_args, **_kwargs):
        raise AssertionError("should reuse injected http_client instead of creating AsyncClient")

    monkeypatch.setattr(httpx, "AsyncClient", forbid_new_client)

    class _FakeHttpClient:
        def __init__(self) -> None:
            self.requests: list[tuple[str, str]] = []
            self.streams: list[str] = []

        async def request(self, method: str, url: str, **_kwargs):
            self.requests.append((method, url))
            if "/videos/" in url:
                return SimpleNamespace(
                    status_code=200,
                    content=b'{"id":"task-1","status":"SUCCEEDED","object":"https://cdn.example/out.mp4"}',
                    json=lambda: {
                        "id": "task-1",
                        "status": "SUCCEEDED",
                        "object": "https://cdn.example/out.mp4",
                    },
                )
            return SimpleNamespace(
                status_code=200,
                content=b'{"id":"task-1","status":"completed","url":"https://cdn.example/out.png"}',
                json=lambda: {
                    "id": "task-1",
                    "status": "completed",
                    "url": "https://cdn.example/out.png",
                },
            )

        @asynccontextmanager
        async def stream(self, _method: str, url: str, **_kwargs):
            self.streams.append(url)

            async def _iter():
                yield b"hello-media-bytes"

            yield SimpleNamespace(status_code=200, headers={}, aiter_bytes=_iter)

    fake_http = _FakeHttpClient()
    img_adapter = CangyuanImageAdapter(http_client=fake_http)  # type: ignore[arg-type]
    img_res = await img_adapter.query(
        base_url="https://api.example/v1",
        api_key="k",
        auth_type="bearer",
        auth_header=None,
        task_id="task-1",
    )
    assert img_res.status == "completed"

    vid_adapter = CcVideoAdapter(http_client=fake_http)  # type: ignore[arg-type]
    vid_res = await vid_adapter.query(
        base_url="https://api.example/v1",
        api_key="k",
        auth_type="bearer",
        auth_header=None,
        task_id="task-1",
    )
    assert vid_res.status == "completed"
    assert len(fake_http.requests) == 2

    monkeypatch.setattr(
        storage_media.socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", port))],
    )
    data = await storage_media.download_public_media(
        "https://public.example/a.png",
        retries=1,
        http_client=fake_http,  # type: ignore[arg-type]
    )
    assert data == b"hello-media-bytes"

    dest = tmp_path / "clip.mp4"
    size = await storage_media.download_to_file(
        "https://public.example/a.mp4",
        dest,
        retries=1,
        http_client=fake_http,  # type: ignore[arg-type]
    )
    assert size == len(b"hello-media-bytes")
    assert dest.read_bytes() == b"hello-media-bytes"
    assert len(fake_http.streams) == 2


async def test_sweeper_batches_asset_and_clip_lookups_without_n_plus_1(monkeypatch):
    """Pillar 2: Sweeper 回收租约过期媒体任务时必须批量预取资产与片段，循环内零单条查询。"""
    now = datetime.now(UTC)
    a1_id, a2_id, c1_id = uuid4(), uuid4(), uuid4()
    asset1 = SimpleNamespace(id=a1_id, image_url=None, image_status="generating")
    asset2 = SimpleNamespace(id=a2_id, image_url="https://cdn.example/old.png", image_status="generating")
    clip1 = SimpleNamespace(id=c1_id, video_url=None, video_status="generating")

    expired_jobs = [
        SimpleNamespace(
            id=uuid4(),
            job_type="asset_image",
            status="running",
            provider_task_id=None,
            target_id=str(a1_id),
            canvas_id=None,
            input_payload={},
            lease_token="t1",
            lease_until=now - timedelta(minutes=10),
        ),
        SimpleNamespace(
            id=uuid4(),
            job_type="asset_image",
            status="running",
            provider_task_id=None,
            target_id=str(a2_id),
            canvas_id=None,
            input_payload={},
            lease_token="t2",
            lease_until=now - timedelta(minutes=10),
        ),
        SimpleNamespace(
            id=uuid4(),
            job_type="clip_video",
            status="running",
            provider_task_id=None,
            target_id=str(c1_id),
            canvas_id=None,
            input_payload={},
            lease_token="t3",
            lease_until=now - timedelta(minutes=10),
        ),
    ]

    class _SweepSession:
        def __init__(self) -> None:
            self.scalar_calls = 0
            self.scalars_queue = [
                expired_jobs,
                [asset1, asset2],
                [clip1],
                [],  # stale queued jobs
            ]

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def scalar(self, _stmt):
            self.scalar_calls += 1
            return None

        async def scalars(self, _stmt):
            return self.scalars_queue.pop(0)

        async def commit(self) -> None:
            return None

    class _FakeRedis:
        async def set(self, *_args, **_kwargs):
            return True

    async def fake_publish(_redis, _settings, _job):
        return None

    monkeypatch.setattr(sweeper_mod, "publish_job_event", fake_publish)
    session = _SweepSession()
    counts = await sweeper_mod.sweep_stale_jobs_once(
        sessions=lambda: session,  # type: ignore[arg-type]
        redis=_FakeRedis(),
        settings=SimpleNamespace(redis_key_prefix="test:", script_crash_max_recoveries=2),
        now=now,
    )

    assert session.scalar_calls == 0
    assert counts["reviewed"] == 3
    assert asset1.image_status == "failed"
    assert asset2.image_status == "ready"
    assert clip1.video_status == "failed"


async def test_persist_storyboard_result_uses_single_batch_delete():
    """Pillar 2: persist_storyboard_result 多集保存只发 1 次批量 DELETE 与 1 次 add_all。"""
    project = SimpleNamespace(id=uuid4())
    ep1 = SimpleNamespace(id=uuid4(), number=1)
    ep2 = SimpleNamespace(id=uuid4(), number=2)
    ep3 = SimpleNamespace(id=uuid4(), number=3)

    class _Session:
        def __init__(self) -> None:
            self.scalars_queue = [[ep1, ep2, ep3], []]
            self.execute_calls = 0
            self.add_all_calls = 0
            self.added_rows: list = []

        async def scalars(self, _stmt):
            return self.scalars_queue.pop(0)

        async def execute(self, _stmt):
            self.execute_calls += 1

        def add_all(self, rows) -> None:
            self.add_all_calls += 1
            self.added_rows.extend(rows)

        async def flush(self) -> None:
            return None

    def _clip(idx: int):
        return SimpleNamespace(
            id=idx,
            durationSeconds=5,
            beats=[],
            blocking="",
            cuts=[],
            references=[],
            prompt=f"clip-{idx}",
        )

    result = SimpleNamespace(
        episodes=[
            SimpleNamespace(number=1, clips=[_clip(1), _clip(2)]),
            SimpleNamespace(number=2, clips=[_clip(1)]),
            SimpleNamespace(number=3, clips=[_clip(1)]),
        ]
    )
    session = _Session()
    await persist_storyboard_result(session, project, result)  # type: ignore[arg-type]

    assert session.execute_calls == 1
    assert session.add_all_calls == 1
    assert len(session.added_rows) == 4


async def test_compute_video_price_and_freeze_reusing_locked_user():
    """Pillar 2: 批量视频计价纯内存计算零 DB 查询；批量预冻结复用 locked_user 零额外 SELECT。"""
    rule = SimpleNamespace(
        model_id="seedance-2",
        rule_key="720p",
        unit="second",
        credit_price=Decimal("2.5000"),
    )
    amount, snap = compute_video_price(
        rule,  # type: ignore[arg-type]
        duration_seconds=6,
        usage_multiplier=Decimal("1.2000"),
    )
    assert amount == Decimal("18.0000")
    assert snap["durationSeconds"] == 6

    class _WriteOnlySession:
        def __init__(self) -> None:
            self.scalar_calls = 0
            self.added: list = []

        async def scalar(self, _stmt):
            self.scalar_calls += 1
            raise AssertionError("batch freeze should not execute redundant SELECTs")

        def add(self, obj) -> None:
            if getattr(obj, "id", None) is None:
                obj.id = uuid4()
            self.added.append(obj)

        async def flush(self) -> None:
            return None

    locked_user = SimpleNamespace(id=7, balance=Decimal("100.0000"), frozen=Decimal("0.0000"))
    session = _WriteOnlySession()
    res = await freeze_media_credits(
        session,  # type: ignore[arg-type]
        user_id=7,
        business_type="video",
        business_id=uuid4(),
        model_id="seedance-2",
        amount=amount,
        rate_snapshot=snap,
        reason="批量测试",
        locked_user=locked_user,  # type: ignore[arg-type]
        skip_existing_check=True,
    )
    assert session.scalar_calls == 0
    assert locked_user.balance == Decimal("82.0000")
    assert locked_user.frozen == Decimal("18.0000")
    assert res.amount == Decimal("18.0000")


async def test_create_job_with_status_handles_concurrent_integrity_error_and_rolls_back_orphan(
    monkeypatch,
):
    """Pillar 3: 并发幂等唯一键冲突走 SAVEPOINT 返回 (existing, False) 并回滚孤儿项目。"""
    existing_job = SimpleNamespace(
        id=uuid4(),
        user_id=7,
        project_id=uuid4(),
        canvas_id=None,
        job_type="script_generate",
        target_id=None,
        status="queued",
        step_index=0,
        step_total=3,
        step_label="任务已排队",
        progress=0,
        input_payload={},
        result_payload=None,
        usage_summary=None,
        error_code=None,
        error_message=None,
        created_at=datetime.now(UTC),
        started_at=None,
        finished_at=None,
        updated_at=datetime.now(UTC),
    )

    class _RaceSession:
        def __init__(self) -> None:
            self._scalar_results = [None, existing_job]
            self.nested_entered = 0

        @asynccontextmanager
        async def begin_nested(self):
            self.nested_entered += 1
            yield

        def add(self, _obj) -> None:
            return None

        async def flush(self) -> None:
            raise IntegrityError("INSERT INTO jobs", {}, Exception("duplicate key"))

        async def scalar(self, _stmt):
            return self._scalar_results.pop(0)

    race_session = _RaceSession()
    job, created = await create_job_with_status(
        race_session,  # type: ignore[arg-type]
        user_id=7,
        project_id=uuid4(),
        job_type="script_generate",
        input_payload={},
        idempotency_key="script_gen:7:race-1",
    )
    assert race_session.nested_entered == 1
    assert created is False
    assert job is existing_job

    # 进一步验证 /projects/generate 在并发冲突 created=False 时执行 rollback 且不入队。
    class _EndpointRaceSession:
        def __init__(self) -> None:
            self.rolled_back = 0
            self.committed = 0

        def add(self, obj) -> None:
            if getattr(obj, "id", None) is None:
                obj.id = uuid4()

        async def flush(self) -> None:
            return None

        async def commit(self) -> None:
            self.committed += 1

        async def rollback(self) -> None:
            self.rolled_back += 1

    async def fake_find_none(_session, *, user_id, idempotency_key):
        return None

    async def fake_assert_balance(_session, _uid):
        return SimpleNamespace(id=7)

    async def fake_resolve_style(_session, _style):
        return ""

    async def fake_create_race(_session, **_kwargs):
        return existing_job, False

    kiq_called = False

    async def fake_kiq(_jid: str):
        nonlocal kiq_called
        kiq_called = True

    monkeypatch.setattr(projects_core, "find_job_by_idempotency_key", fake_find_none)
    monkeypatch.setattr(projects_core, "assert_llm_balance_positive", fake_assert_balance)
    monkeypatch.setattr(projects_core, "resolve_art_style_prompt", fake_resolve_style)
    monkeypatch.setattr(projects_core, "create_job_with_status", fake_create_race)
    monkeypatch.setattr(projects_core, "enqueue_llm_job", fake_kiq)

    ep_session = _EndpointRaceSession()
    resp = await projects_api.create_and_generate_project(
        body=GenerateProjectRequest(
            mode="story",
            text="并发幂等测试剧本",
            settings=ProjectSettingsIn(name="并发测试", episode_count=1, visual_style="cinematic"),
        ),
        idempotency_key="race-1",
        user=SimpleNamespace(id=7),  # type: ignore[arg-type]
        session=ep_session,  # type: ignore[arg-type]
    )
    assert ep_session.rolled_back == 1
    assert ep_session.committed == 0
    assert kiq_called is False
    assert resp.data.project_id == existing_job.project_id
    assert resp.data.job.id == existing_job.id


async def test_credits_double_checked_locking_prevents_concurrent_duplicate_mutation():
    """Pillar 3: grant / charge_llm / freeze 持行锁后二次校验幂等键，防止并发重复改余额。"""
    user = SimpleNamespace(
        id=7,
        balance=Decimal("50.0000"),
        frozen=Decimal("0.0000"),
        usage_multiplier=Decimal("1.0000"),
    )
    existing_ledger = SimpleNamespace(id=uuid4(), idempotency_key="dup-grant")
    existing_res = SimpleNamespace(id=uuid4(), status="frozen")
    price = SimpleNamespace(
        input_price_per_million=Decimal("1.0000"),
        cached_input_price_per_million=Decimal("0.1000"),
        output_price_per_million=Decimal("2.0000"),
    )

    class _DoubleCheckSession:
        def __init__(self, seq: list) -> None:
            self._seq = list(seq)
            self.added: list = []

        async def scalar(self, _stmt):
            return self._seq.pop(0)

        def add(self, obj) -> None:
            self.added.append(obj)

        async def flush(self) -> None:
            return None

    # 1) grant_credits: 前置读 None -> 锁用户 -> 锁后二次读命中 existing_ledger
    s1 = _DoubleCheckSession([None, user, existing_ledger])
    got1 = await grant_credits(
        s1,  # type: ignore[arg-type]
        user_id=7,
        amount=Decimal("10.0000"),
        reason="测试",
        idempotency_key="dup-grant",
    )
    assert got1 is existing_ledger
    assert user.balance == Decimal("50.0000")
    assert s1.added == []

    # 2) charge_llm_usage: 前置读 None -> 读价格 -> 锁用户 -> 锁后二次读命中 existing_ledger
    s2 = _DoubleCheckSession([None, price, user, existing_ledger])
    got2 = await charge_llm_usage(
        s2,  # type: ignore[arg-type]
        user_id=7,
        model_id="deepseek-chat",
        job_id=uuid4(),
        input_tokens=1000,
        cache_read_tokens=0,
        output_tokens=500,
        idempotency_key="dup-llm",
        reason="测试",
    )
    assert got2 is existing_ledger
    assert user.balance == Decimal("50.0000")
    assert s2.added == []

    # 3) freeze_media_credits: 前置读 None -> 锁用户 -> 锁后二次读命中 existing_res
    s3 = _DoubleCheckSession([None, user, existing_res])
    got3 = await freeze_media_credits(
        s3,  # type: ignore[arg-type]
        user_id=7,
        business_type="image",
        business_id=uuid4(),
        model_id="img-1",
        amount=Decimal("5.0000"),
        rate_snapshot={},
        reason="测试",
    )
    assert got3 is existing_res
    assert user.balance == Decimal("50.0000")
    assert user.frozen == Decimal("0.0000")
    assert s3.added == []


async def test_redeem_code_savepoint_translates_integrity_error_to_409(monkeypatch):
    """Pillar 3: RedeemCodeUse 并发唯一键冲突转为 409 redeem_code_already_used_by_user。"""
    code_row = SimpleNamespace(
        id=uuid4(),
        code="ABCD-EFGH-JKLM-NPQR-STUV",
        code_normalized="ABCDEFGHJKLMNPQRSTUV",
        batch_name="测试批次",
        credits=Decimal("100.0000"),
        max_uses=5,
        used_count=0,
        status="active",
        expires_at=None,
    )

    class _RedeemRaceSession:
        def __init__(self) -> None:
            self._scalars = [code_row, None]

        async def scalar(self, _stmt):
            return self._scalars.pop(0)

        @asynccontextmanager
        async def begin_nested(self):
            yield

        def add(self, _obj) -> None:
            return None

        async def flush(self) -> None:
            raise IntegrityError("INSERT INTO redeem_code_uses", {}, Exception("duplicate key"))

    async def fake_grant(_session, **_kwargs):
        return SimpleNamespace(id=uuid4())

    monkeypatch.setattr("app.modules.credits.redeem_service.grant_credits", fake_grant)

    with pytest.raises(AppError) as exc_info:
        await redeem_code_for_user(
            _RedeemRaceSession(),  # type: ignore[arg-type]
            user_id=7,
            raw_code="ABCD-EFGH-JKLM-NPQR-STUV",
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "redeem_code_already_used_by_user"

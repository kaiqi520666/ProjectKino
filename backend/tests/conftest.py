import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.db import models as _models  # noqa: F401
from app.db.base import Base

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _resolve_test_db_urls() -> tuple[str, str, str]:
    """返回 (sqlalchemy_async_url, admin_asyncpg_url, test_db_name)，严格隔离开发库。"""
    explicit = (os.getenv("FRAMEDRAMA_TEST_DATABASE_URL") or "").strip()
    if explicit:
        sa_url = explicit
    else:
        base_url = Settings().database_url.get_secret_value()
        parts = urlsplit(base_url)
        base_db = parts.path.lstrip("/") or "framedrama"
        test_db = base_db if base_db.endswith("_test") else f"{base_db}_test"
        sa_url = urlunsplit((parts.scheme, parts.netloc, f"/{test_db}", parts.query, parts.fragment))

    parsed = urlsplit(sa_url)
    db_name = parsed.path.lstrip("/")
    if not db_name or "test" not in db_name.lower():
        raise RuntimeError(f"拒绝在非测试数据库上运行集成测试：{db_name!r}")

    admin_url = urlunsplit(("postgresql", parsed.netloc, "/postgres", "", ""))
    return sa_url, admin_url, db_name


async def _ensure_test_database(admin_url: str, db_name: str) -> None:
    conn = await asyncio.wait_for(asyncpg.connect(admin_url), timeout=3.0)
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", db_name)
        if not exists:
            safe_ident = db_name.replace('"', '""')
            await conn.execute(f'CREATE DATABASE "{safe_ident}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def pg_test_db_url() -> str:
    sa_url, admin_url, db_name = _resolve_test_db_urls()
    try:
        asyncio.run(_ensure_test_database(admin_url, db_name))
    except Exception as exc:
        pytest.skip(f"PostgreSQL 集成测试库不可达，已跳过：{type(exc).__name__}")

    env = os.environ.copy()
    env["FRAMEDRAMA_DATABASE_URL"] = sa_url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        pytest.fail(f"Alembic upgrade head failed on {db_name}:\n{proc.stderr}\n{proc.stdout}")
    return sa_url


@pytest_asyncio.fixture
async def pg_sessions(pg_test_db_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """为每个集成测试提供独立清空后的真实 PostgreSQL AsyncSession 工厂。"""
    engine = create_async_engine(pg_test_db_url, poolclass=NullPool)
    table_names = [f'"{table.name}"' for table in Base.metadata.sorted_tables]
    if table_names:
        async with engine.begin() as conn:
            await conn.execute(
                text(f"TRUNCATE TABLE {', '.join(table_names)} RESTART IDENTITY CASCADE")
            )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield sessions
    finally:
        await engine.dispose()

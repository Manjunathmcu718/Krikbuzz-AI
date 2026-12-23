import asyncio
import os
from uuid import uuid4

import asyncpg
import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def test_database(monkeypatch):
    """Each integration test runs in a private, short-lived schema."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL")
    schema = "test_" + uuid4().hex

    async def execute(sql):
        conn = await asyncpg.connect(url)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    separator = "&" if "?" in url else "?"
    dsn = f"{url}{separator}search_path={schema}"
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("JWT_SECRET", uuid4().hex)
    monkeypatch.setenv("ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin")
    monkeypatch.setenv("DEMO_BALL_INTERVAL_SEC", "3")
    asyncio.run(execute(f"CREATE SCHEMA {schema}"))
    try:
        yield dsn
    finally:
        asyncio.run(execute(f"DROP SCHEMA {schema} CASCADE"))

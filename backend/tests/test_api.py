"""Optional contract test using a fresh schema in a PostgreSQL test database."""

import asyncio
import os
from uuid import uuid4

import asyncpg
import httpx
import pytest

from app.main import app, lifespan


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Set TEST_DATABASE_URL")
def test_api(monkeypatch):
    asyncio.run(check_api(monkeypatch))


async def check_api(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    schema = "test_" + uuid4().hex
    conn = await asyncpg.connect(url)
    await conn.execute(f"CREATE SCHEMA {schema}")
    try:
        separator = "&" if "?" in url else "?"
        monkeypatch.setenv("DATABASE_URL", f"{url}{separator}search_path={schema}")
        monkeypatch.setenv("JWT_SECRET", uuid4().hex)
        monkeypatch.setenv("ADMIN_EMAIL", "admin@example.com")
        monkeypatch.setenv("ADMIN_PASSWORD", "test-admin")
        monkeypatch.setenv("DEMO_BALL_INTERVAL_SEC", "3")
        # Always bowl singles so both innings last exactly 30 legal balls.
        monkeypatch.setattr("app.simulator.random.choices", lambda *args, **kwargs: [1])

        async with lifespan(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/api/health")).json() == {"status": "ok"}
            fan = {"email": "Fan@example.com", "password": "test-fan", "name": "Fan", "role": "admin"}
            signup = (await client.post("/api/auth/signup", json=fan)).json()
            assert signup["user"]["role"] == "fan"
            assert set(signup["user"]) == {"id", "email", "name", "role"}
            fan["email"] = "fan@example.com"
            assert (await client.post("/api/auth/signup", json=fan)).status_code == 409
            assert (await client.post("/api/auth/login", json=fan)).status_code == 200
            fan["password"] = "wrong"
            assert (await client.post("/api/auth/login", json=fan)).status_code == 401

            route = "/api/matches/demo/simulate"
            assert (await client.post(route)).status_code == 401
            fan_auth = {"Authorization": "Bearer " + signup["token"]}
            assert (await client.post(route, headers=fan_auth)).status_code == 403
            admin = {"email": "admin@example.com", "password": "test-admin"}
            login = (await client.post("/api/auth/login", json=admin)).json()
            assert login["user"]["role"] == "admin"
            admin_auth = {"Authorization": "Bearer " + login["token"]}

            # Compete with the background writer and with other admin requests.
            responses = await asyncio.gather(
                *(client.post(route, headers=admin_auth) for _ in range(61))
            )
            assert all(response.status_code == 200 for response in responses)
            assert len({response.json()["seq"] for response in responses}) == 61
            history = (await client.get("/api/matches/demo/balls")).json()["balls"]
            assert [b["seq"] for b in history] == list(range(1, len(history) + 1))
            assert history[30]["innings"] == 2
            assert history[60]["cycle_id"] == 2
            assert history[60]["innings"] == history[60]["ball_in_over"] == 1
            replay = (await client.get("/api/matches/demo/balls?since=59")).json()["balls"]
            assert replay[:2] == history[59:61]
            demo = (await client.get("/api/matches")).json()[0]
            assert demo["id"] == "demo"
            assert demo["scoreboard"]["runs"] == demo["scoreboard"]["last_seq"] - 60

        # A second startup must preserve the admin, match and previous balls.
        async with lifespan(app):
            assert await app.state.pool.fetchval("SELECT count(*) FROM users") == 2
            assert await app.state.pool.fetchval("SELECT count(*) FROM matches") == 1
            assert await app.state.pool.fetchval("SELECT count(*) FROM balls") >= len(history)
    finally:
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
        await conn.close()

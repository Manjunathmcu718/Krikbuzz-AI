import asyncio
import json
from unittest.mock import AsyncMock

import asyncpg
import httpx
import pytest

from app import live, simulator
from app.database import MIGRATIONS
from app.main import app, lifespan
from app.predictions import bucket_for, points_for


@pytest.mark.parametrize(
    "runs,expected", [(0, "0-5"), (5, "0-5"), (6, "6-10"), (10, "6-10"), (11, "11+")]
)
def test_bucket_boundaries(runs, expected):
    assert bucket_for(runs) == expected


@pytest.mark.parametrize(
    "pick,actual,points",
    [
        ("0-5", "0-5", 10),
        ("6-10", "6-10", 10),
        ("11+", "11+", 10),
        ("0-5", "6-10", 3),
        ("6-10", "0-5", 3),
        ("6-10", "11+", 3),
        ("11+", "6-10", 3),
        ("0-5", "11+", 0),
        ("11+", "0-5", 0),
    ],
)
def test_points(pick, actual, points):
    assert points_for(pick, actual) == points


def test_prediction_migration_preserves_existing_scores(test_database):
    async def migrate():
        conn = await asyncpg.connect(test_database)
        try:
            await conn.execute((MIGRATIONS / "001_initial.sql").read_text())
            await conn.execute("""
                INSERT INTO matches (id, title, team_a, team_b, cycle_id)
                VALUES ('demo', 'Demo', 'A', 'B', 4);
                INSERT INTO users (email, password_hash, name) VALUES ('a@example.com', 'x', 'A');
                INSERT INTO predictions (user_id, match_id, innings, over_num, bucket, points, scored)
                SELECT id, 'demo', 1, 0, '0-5', 10, true FROM users;
            """)
            migration = (MIGRATIONS / "002_predictions.sql").read_text()
            await conn.execute(migration)
            await conn.execute("UPDATE matches SET cycle_id = 5")
            await conn.execute(migration)
            assert tuple(await conn.fetchrow("SELECT cycle_id, points FROM predictions")) == (4, 10)
            await conn.execute("""
                INSERT INTO predictions (user_id, match_id, cycle_id, innings, over_num, bucket)
                SELECT id, 'demo', 5, 1, 0, '11+' FROM users
            """)
        finally:
            await conn.close()

    asyncio.run(migrate())


def test_prediction_api_scoring_and_reset(monkeypatch, test_database):
    # Drive the real delivery writer manually so the test has no clock dependency.
    monkeypatch.setattr("app.main.run_simulator", AsyncMock())
    deliveries = iter(["wide", *([0] * 6), "wide", "noball", *([1] * 6)])
    monkeypatch.setattr(simulator.random, "choices", lambda *args, **kwargs: [next(deliveries, 1)])
    monkeypatch.setattr(simulator.random, "choice", lambda choices: 4)
    asyncio.run(check_prediction_api())


async def check_prediction_api():
    async with lifespan(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        pool = app.state.pool
        await pool.execute("UPDATE matches SET max_overs = 2 WHERE id = 'demo'")
        viewer = live.Viewer(None, 0)
        live.feeds["demo"].viewers.add(viewer)
        route = "/api/matches/demo/predictions"
        board_url = "/api/matches/demo/leaderboard"

        async def signup(name):
            response = await client.post("/api/auth/signup", json={
                "email": f"{name}@example.com", "name": name, "password": "pass",
            })
            return {"Authorization": "Bearer " + response.json()["token"]}

        async def bowl(count):
            for _ in range(count):
                await simulator.bowl(pool, live.feeds, "demo")
            if live.feeds["demo"].board_task:
                await live.feeds["demo"].board_task
            events = []
            while not viewer.queue.empty():
                events.append(json.loads(viewer.queue.get_nowait()[1]))
            return events

        async def match():
            return (await client.get("/api/matches")).json()[0]

        a, b, c = [await signup(name) for name in ("A", "B", "C")]
        pick = {"innings": 1, "over": 1, "bucket": "11+"}
        assert (await client.post(route, json=pick)).status_code == 401
        assert (await client.get(route + "/me")).status_code == 401
        for invalid in ({"bucket": "12+"}, {"over": 2}, {"innings": 0}):
            assert (await client.post(route, headers=a, json=pick | invalid)).status_code == 422

        initial = await match()
        assert initial["over_index_base"] == initial["next_predictable_over"] == 0
        assert initial["next_predictable_innings"] == 1
        await bowl(1)  # A wide alone locks over zero.
        assert (await match())["next_predictable_over"] == 1
        locked = await client.post(route, headers=a, json=pick | {"over": 0})
        assert locked.status_code == 409 and "locked" in locked.json()["detail"]

        attempts = await asyncio.gather(*(client.post(route, headers=a, json=pick) for _ in range(4)))
        assert sorted(r.status_code for r in attempts) == [200, 409, 409, 409]
        for headers, bucket in ((b, "6-10"), (c, "0-5")):
            response = await client.post(route, headers=headers, json=pick | {"bucket": bucket})
            assert response.status_code == 200

        await bowl(6)
        completed = await client.post(route, headers=b, json=pick | {"over": 0})
        assert completed.status_code == 409
        await bowl(7)  # Wide + no-ball hit for four + five singles.
        upcoming = await match()
        assert (upcoming["next_predictable_innings"], upcoming["next_predictable_over"]) == (2, 0)
        personal = (await client.get(route + "/me", headers=a)).json()["predictions"]
        assert len(personal) == 1 and not personal[0]["scored"]
        events = await bowl(1)
        assert [e["type"] for e in events] == ["ball", "over_scored", "leaderboard"]
        assert events[1]["runs"] == 12 and events[1]["bucket"] == "11+"
        board = (await client.get(board_url)).json()
        assert events[2] == {"type": "leaderboard", "matchId": "demo", "leaderboard": board}
        assert [(r["name"], r["points"], r["exact_hits"]) for r in board] == [
            ("A", 10, 1), ("B", 3, 0), ("C", 0, 0)
        ]
        assert all(r["predictions_count"] == 1 for r in board)

        await bowl(12)
        assert (await match())["next_predictable_over"] is None
        reset, first = await bowl(1)
        assert reset == {"type": "match_reset", "matchId": "demo", "cycle_id": 2, "first_seq": 28}
        assert first["seq"] == 28 and first["cycle_id"] == 2
        assert (await client.post(route, headers=a, json=pick)).status_code == 200
        history = (await client.get(route + "/me", headers=a)).json()["predictions"]
        assert [(p["cycle_id"], p["scored"], p["points"]) for p in history] == [
            (2, False, None), (1, True, 10)
        ]
        assert (await client.get(board_url)).json()[0]["points"] == 10

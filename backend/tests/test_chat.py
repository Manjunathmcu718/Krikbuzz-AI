import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.main import app, lifespan

pytestmark = pytest.mark.anyio
CHAT = "/api/matches/demo/chat"


@pytest.fixture
async def client(test_database, monkeypatch):
    monkeypatch.setattr("app.main.run_simulator", AsyncMock())
    for provider in ("GEMINI", "MISTRAL", "OPENROUTER"):
        monkeypatch.setenv(f"{provider}_API_KEY", "")
        monkeypatch.setenv(f"{provider}_MODEL", "")
    async with lifespan(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        yield http


async def signup(client, name):
    response = await client.post("/api/auth/signup", json={
        "email": f"{name}@example.com", "password": "test-pass", "name": name,
    })
    return {"Authorization": "Bearer " + response.json()["token"]}


@pytest.fixture
async def fan(client):
    return await signup(client, "Maya")


@pytest.fixture
async def socket(client):
    """Exercise the real /ws route with ASGI frames and no external server."""
    incoming, outgoing = asyncio.Queue(), asyncio.Queue()
    scope = {
        "type": "websocket", "path": "/ws", "headers": [],
        "scheme": "ws", "query_string": b"matchId=demo&since=0",
    }
    incoming.put_nowait({"type": "websocket.connect"})
    task = asyncio.create_task(app(scope, incoming.get, outgoing.put))
    try:
        assert (await asyncio.wait_for(outgoing.get(), 2))["type"] == "websocket.accept"
        yield outgoing
    finally:
        incoming.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(task, 2)


async def test_auth_validation_and_missing_match(client, fan):
    body = {"text": "Four!"}
    assert (await client.post(CHAT, json=body)).status_code == 401
    missing = "/api/matches/unknown/chat"
    assert (await client.get(missing)).status_code == 404
    assert (await client.post(missing, headers=fan, json=body)).status_code == 404
    for text in ("   ", "x" * 301, "invalid\x00text"):
        assert (await client.post(CHAT, headers=fan, json={"text": text})).status_code == 422
    assert (await client.get(CHAT)).json() == {"messages": []}


async def test_clean_message_persisted_and_broadcast(client, fan, socket):
    moderate = AsyncMock(return_value="ALLOW")
    app.state.llm.complete = moderate
    response = await client.post(CHAT, headers=fan, json={"text": "  Great catch!  "})
    assert response.status_code == 201
    message = response.json()
    assert set(message) == {"id", "user_id", "user_name", "text", "created_at"}
    assert message["text"] == "Great catch!" and message["user_name"] == "Maya"
    assert (await client.get(CHAT)).json()["messages"] == [message]
    frame = await asyncio.wait_for(socket.get(), 2)
    assert json.loads(frame["text"]) == {"type": "chat", "matchId": "demo", "message": message}
    assert moderate.await_args.kwargs["temperature"] == 0


async def test_sixth_request_rejected_while_five_calls_still_pending(client, fan):
    ready, release = asyncio.Event(), asyncio.Event()

    async def slow_verdict(*args, **kwargs):
        if moderate.await_count == 5:
            ready.set()
        await release.wait()
        return "ALLOW"

    moderate = AsyncMock(side_effect=slow_verdict)
    app.state.llm.complete = moderate
    waiting = asyncio.gather(*(
        client.post(CHAT, headers=fan, json={"text": f"Shot {i}"}) for i in range(5)
    ))
    try:
        await asyncio.wait_for(ready.wait(), 3)
        sixth = await asyncio.wait_for(client.post(CHAT, headers=fan, json={"text": "Six!"}), 2)
        assert sixth.status_code == 429
        assert 1 <= int(sixth.headers["Retry-After"]) <= 10
        assert moderate.await_count == 5
    finally:
        release.set()
        results = await waiting
    assert all(r.status_code == 201 for r in results)


async def test_local_and_ai_blocks_never_saved_or_broadcast(client, fan, socket):
    moderate = AsyncMock(side_effect=["BLOCK: harassment", "ALLOW"])
    app.state.llm.complete = moderate
    for text, reason in (("I will kill you!", "Threat"), ("Targeted taunt", "Harassment")):
        response = await client.post(CHAT, headers=fan, json={"text": text})
        assert response.status_code == 422
        assert response.json() == {
            "error": "Message blocked by moderation", "reason": reason,
            "detail": "Message blocked by moderation",
        }
    assert moderate.await_count == 1
    assert await app.state.pool.fetchval("SELECT COUNT(*) FROM chat_messages") == 0
    # The first WebSocket message must be the next approved post.
    allowed = await client.post(CHAT, headers=fan, json={"text": "Well played!"})
    frame = await asyncio.wait_for(socket.get(), 2)
    assert json.loads(frame["text"])["message"] == allowed.json()


async def test_rejections_count_and_sliding_window_is_per_user_and_match(client, fan, monkeypatch):
    now = 100
    monkeypatch.setattr("app.chat.monotonic", lambda: now)
    app.state.llm.complete = AsyncMock(return_value="ALLOW")
    for now in range(100, 105):
        assert (await client.post(CHAT, headers=fan, json={"text": "Go die!"})).status_code == 422
    clean = {"text": "Excellent shot"}
    limited = await client.post(CHAT, headers=fan, json=clean)
    assert limited.status_code == 429 and limited.headers["retry-after"] == "6"
    app.state.llm.complete.assert_not_awaited()
    other = await signup(client, "Raj")
    assert (await client.post(CHAT, headers=other, json=clean)).status_code == 201
    await app.state.pool.execute(
        "INSERT INTO matches (id, title, team_a, team_b) VALUES ('other', 'Other', 'A', 'B')"
    )
    assert (await client.post("/api/matches/other/chat", headers=fan, json=clean)).status_code == 201
    now = 110  # Only the attempt at t=100 has expired.
    assert (await client.post(CHAT, headers=fan, json=clean)).status_code == 201
    assert (await client.post(CHAT, headers=fan, json=clean)).status_code == 429


@pytest.mark.parametrize("outage", [False, True], ids=["unconfigured", "outage"])
async def test_local_fallback_and_word_boundaries(client, fan, outage):
    llm = app.state.llm
    if outage:
        llm.providers = [(name, "test-key", "test-model") for name, _, _ in llm.providers]
    llm.http.post = AsyncMock(side_effect=httpx.ReadTimeout("provider offline"))
    phrases = ["What a classic cover drive!", "Pass the strike"]
    for text in phrases:
        assert (await client.post(CHAT, headers=fan, json={"text": text})).status_code == 201
    blocked = await client.post(CHAT, headers=fan, json={"text": "You are an idiot!"})
    assert blocked.status_code == 422
    # One timeout per provider. The second message uses local moderation
    # during the cooldown instead of immediately hitting every provider again.
    assert llm.http.post.await_count == (len(llm.providers) if outage else 0)
    if outage:
        assert set(llm.cooldowns) == {name for name, _, _ in llm.providers}
    assert [m["text"] for m in (await client.get(CHAT)).json()["messages"]] == phrases


async def test_history_limit_and_order(client):
    await app.state.pool.execute("""
        INSERT INTO chat_messages (match_id, user_id, user_name, text)
        SELECT 'demo', u.id, u.name, s.n::text
        FROM users u CROSS JOIN generate_series(1, 105) AS s(n) ORDER BY s.n
    """)
    for query, start in (("", 56), ("?limit=0", 105), ("?limit=500", 6), ("?limit=2", 104)):
        messages = (await client.get(CHAT + query)).json()["messages"]
        assert [int(m["text"]) for m in messages] == list(range(start, 106))

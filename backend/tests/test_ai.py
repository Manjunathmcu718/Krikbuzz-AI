import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app import live, simulator
from app.ai import ball_description
from app.grounding import REFUSAL, numbers_grounded
from app.main import app, lifespan
from app.match_stats import match_snapshot

pytestmark = pytest.mark.anyio
BASE = "/api/matches/demo"


@pytest.fixture
async def client(test_database, monkeypatch):
    monkeypatch.setattr("app.main.run_simulator", AsyncMock())
    monkeypatch.setattr(simulator.random, "choices", lambda *args, **kwargs: [1])
    async with lifespan(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        yield http


@pytest.fixture
async def viewer(client):
    # Use the actual WebSocket writer, including cursor and deduplication checks.
    messages = asyncio.Queue()

    async def send(text):
        messages.put_nowait(json.loads(text))

    subscriber = live.Viewer(SimpleNamespace(app=app, send_text=send), 0)
    live.feeds["demo"].viewers.add(subscriber)
    task = asyncio.create_task(live.stream_balls(subscriber, "demo"))
    try:
        yield messages
    finally:
        live.feeds["demo"].viewers.discard(subscriber)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def bowl(count=1):
    for _ in range(count):
        ball = await simulator.bowl(app.state.pool, live.feeds, "demo", ai=app.state.ai)
    return ball


async def ask(client, question):
    response = await client.post(BASE + "/ask", json={"question": question})
    assert response.status_code == 200
    return response.json()["answer"]


async def next_event(queue, kind):
    async with asyncio.timeout(2):
        while True:
            event = await queue.get()
            if event["type"] == kind:
                return event


@pytest.mark.parametrize("failure", [TimeoutError, RuntimeError])
async def test_slow_failing_model_never_holds_up_balls(client, viewer, failure):
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow(*args, **kwargs):
        entered.set()
        await release.wait()
        raise failure("provider unavailable")

    app.state.llm.complete = slow
    try:
        first = await asyncio.wait_for(bowl(), 2)
        await asyncio.wait_for(entered.wait(), 2)
        assert (await next_event(viewer, "ball"))["seq"] == first["seq"]
        # Another write and broadcast must finish while the first model call is stuck.
        await asyncio.wait_for(bowl(), 2)
        assert (await next_event(viewer, "ball"))["seq"] == 2
    finally:
        release.set()
    await app.state.ai.drain()
    history = (await client.get(BASE + "/balls")).json()["balls"]
    assert [row["commentary"] for row in history] == [ball_description(row) for row in history]
    assert not app.state.ai.tasks


async def test_admin_delivery_without_viewers_skips_model_but_saves_line(client):
    app.state.llm.complete = AsyncMock()
    login = await client.post("/api/auth/login", json={"email": "admin@example.com", "password": "test-admin"})
    response = await client.post(BASE + "/simulate", headers={"Authorization": "Bearer " + login.json()["token"]})
    assert response.status_code == 200
    await app.state.ai.drain()
    app.state.llm.complete.assert_not_awaited()
    row = (await client.get(BASE + "/balls")).json()["balls"][0]
    assert row["commentary"] == ball_description(row)
    assert row["commentary_source"] == "no_viewers"


async def test_commentary_uses_one_delivery_and_keeps_the_ball_cursor(client, viewer):
    line = "Yashasvi Jaiswal takes a single off Josh Hazlewood."
    app.state.llm.complete = AsyncMock(return_value=line)
    ball = await bowl()
    assert (await next_event(viewer, "ball"))["seq"] == ball["seq"]
    event = await next_event(viewer, "commentary")
    assert event == {"type": "commentary", "matchId": "demo", "seq": ball["seq"], "text": line}
    assert await app.state.pool.fetchval("SELECT commentary FROM balls WHERE seq=1") == line
    call = app.state.llm.complete.await_args
    assert call.kwargs["temperature"] <= 0.3
    data = json.loads(call.args[1])
    assert data["score"] == {"runs": 1, "wickets": 0, "overs": "0.1"}
    assert "history" not in data


async def test_ungrounded_commentary_uses_template(client, viewer):
    app.state.llm.complete = AsyncMock(return_value="Jaiswal hits 99 runs at Eden Gardens.")
    ball = await bowl()
    assert (await next_event(viewer, "commentary"))["text"] == ball_description(ball)
    assert await app.state.pool.fetchval("SELECT commentary_source FROM balls WHERE seq=1") == "fallback"


async def test_public_answers_use_db_stats_and_handle_ties(client):
    await bowl(3)
    assert "Yashasvi Jaiswal leads with 2 runs" in await ask(client, "Who is the top scorer?")
    assert "3/0 after 0.3 overs" in await ask(client, "What is the score?")
    assert "6.00" in await ask(client, "What is the current run rate?")
    await bowl(3)
    tied = await ask(client, "Who has the most runs?")
    assert "Jaiswal" in tied and "Gill" in tied and "3 runs each" in tied
    assert "6 runs" in await ask(client, "Last over?")
    assert "1.0 overs" in await ask(client, "Overs?")


async def test_empty_state_validation_and_unavailable_questions(client):
    assert "0/0" in await ask(client, "score")
    assert "0.00" in await ask(client, "run rate")
    assert "No deliveries" in await ask(client, "top scorer")
    assert "No wickets" in await ask(client, "most wickets")
    assert (await client.get(BASE + "/summaries")).json() == {"summaries": []}
    for q in ("   ", "a" * 301):
        assert (await client.post(BASE + "/ask", json={"question": q})).status_code == 422
    assert (await client.post("/api/matches/missing/ask", json={"question": "Score?"})).status_code == 404
    assert (await client.get("/api/matches/missing/summaries")).status_code == 404
    await bowl()
    app.state.llm.complete = AsyncMock(return_value="Made up 2011")
    for q in ("What is the weather at the stadium?", "Who won the 2011 World Cup?",
              "Who will win this match?", "How old is Yashasvi Jaiswal?", "What is the pitch like?"):
        assert await ask(client, q) == REFUSAL
    app.state.llm.complete.assert_not_awaited()


async def test_numbers_caching_and_new_ball_invalidation(client):
    assert numbers_grounded("150.0 runs at 6.50", {"runs": 150, "rate": 6.5})
    assert not numbers_grounded("150/9", {"runs": 150, "overs": "0.9"})
    await bowl(3)
    model = AsyncMock(return_value="India are 999/0 after 0.3 overs.")
    app.state.llm.complete = model
    answers = await asyncio.gather(*(ask(client, q) for q in [" Score? ", "score?", "SCORE?"]))
    assert all(a == "India are 3/0 after 0.3 overs." for a in answers)
    assert model.await_count == 1 and model.await_args.kwargs["temperature"] == 0
    await bowl()
    # 6 exists in the snapshot as a run rate, but is not the run total.
    model.return_value = "India are 6/0 after 0.4 overs."
    assert await ask(client, "score?") == "India are 4/0 after 0.4 overs."
    assert model.await_count == 2


async def test_valid_ask_rewrite_is_used_with_or_without_token(client):
    await bowl(3)
    answer = "India currently have a run rate of 6.0."
    app.state.llm.complete = AsyncMock(return_value=answer)
    login = await client.post("/api/auth/login", json={"email": "admin@example.com", "password": "test-admin"})
    headers = {"Authorization": "Bearer " + login.json()["token"]}
    response = await client.post(BASE + "/ask", json={"question": "Run rate?"}, headers=headers)
    assert response.json() == {"answer": answer}
    assert await ask(client, "run rate?") == answer
    app.state.llm.complete.assert_awaited_once()


async def test_exact_snapshot_extras_wickets_and_zero_legal_balls(client, monkeypatch):
    outcomes = iter(["wide", "noball", "wicket"])
    monkeypatch.setattr(simulator.random, "choices", lambda *args, **kwargs: [next(outcomes)])
    monkeypatch.setattr(simulator.random, "choice", lambda choices: 4)
    await bowl(2)
    assert "0.00" in await ask(client, "run rate")
    await bowl()
    match = await app.state.pool.fetchrow("SELECT * FROM matches WHERE id='demo'")
    rows = await app.state.pool.fetch("SELECT * FROM balls ORDER BY seq")
    stats = match_snapshot(match, rows)
    assert stats["current"]["runs"] == 6 and stats["current"]["extras"] == 2
    assert stats["innings"][0]["batsmen"][0]["strike_rate"] == 200
    assert stats["innings"][0]["bowlers"][0]["economy"] == 36
    assert stats["last_ball"]["is_wicket"] and stats["last_completed_over"] is None
    assert "Hazlewood" in await ask(client, "Who is the top bowler?")
    assert "Jaiswal" in await ask(client, "Recent wicket?")


async def test_three_highlights_broadcast_and_cycle_isolation(client, viewer):
    await app.state.pool.execute("UPDATE matches SET max_overs=1")
    highlights = [
        "India ended on 6/0 after 1.0 overs.",
        "Yashasvi Jaiswal and Shubman Gill are tied with 3 runs each.",
        "The run rate is 6.00 with 0 extras.",
    ]

    async def model(system, prompt, **options):
        return json.dumps(highlights) if "highlights" in system else options["fallback"]()

    app.state.llm.complete = AsyncMock(side_effect=model)
    await bowl(6)
    summary = await next_event(viewer, "innings_summary")
    assert summary == {"type": "innings_summary", "matchId": "demo", "cycle_id": 1,
                       "innings": 1, "highlights": highlights}
    assert (await client.get(BASE + "/summaries")).json()["summaries"][0]["highlights"] == highlights
    assert "7 runs" in await ask(client, "What is the target?")
    await bowl(6)
    await app.state.ai.drain()
    summaries = (await client.get(BASE + "/summaries")).json()["summaries"]
    assert [s["innings"] for s in summaries] == [1, 2]
    assert all(len(s["highlights"]) == 3 for s in summaries)
    # The mock repeated India's first innings for Australia. The check must reject it.
    assert summaries[1]["highlights"][0].startswith("Australia finished")
    assert "tie" in await ask(client, "Who won?")
    await bowl()
    assert (await client.get(BASE + "/summaries")).json() == {"summaries": []}
    assert "1/0" in await ask(client, "score")
    assert await app.state.pool.fetchval("SELECT count(*) FROM innings_summaries") == 2


async def test_ten_wickets_get_three_fallback_highlights(client, monkeypatch):
    monkeypatch.setattr(simulator.random, "choices", lambda *args, **kwargs: ["wicket"])
    await bowl(10)
    await app.state.ai.drain()
    summary = (await client.get(BASE + "/summaries")).json()["summaries"][0]
    assert len(summary["highlights"]) == 3
    assert "0/10" in summary["highlights"][0]
    assert "Hazlewood" in await ask(client, "most wickets")


async def test_early_chase_summary_and_result_before_reset(client, monkeypatch):
    await app.state.pool.execute("UPDATE matches SET max_overs=1")
    outcomes = iter([0, 0, 0, 0, 0, 0, 4])
    monkeypatch.setattr(simulator.random, "choices", lambda *args, **kwargs: [next(outcomes)])
    await bowl(7)
    await app.state.ai.drain()
    summaries = (await client.get(BASE + "/summaries")).json()["summaries"]
    assert [s["innings"] for s in summaries] == [1, 2]
    assert "4/0 in 0.1 overs" in summaries[-1]["highlights"][0]
    assert "Australia won by 10 wickets" in await ask(client, "Who won?")


async def test_delayed_summary_stays_in_its_original_cycle(client, viewer):
    started, release = asyncio.Event(), asyncio.Event()
    await app.state.pool.execute("UPDATE matches SET max_overs=1")

    async def delayed(system, prompt, **options):
        if "highlights" in system and json.loads(prompt)["stats"]["innings"] == 1:
            started.set()
            await release.wait()
        return options["fallback"]()

    app.state.llm.complete = delayed
    try:
        await bowl(6)
        await asyncio.wait_for(started.wait(), 2)
        await bowl(7)
        assert (await next_event(viewer, "match_reset"))["cycle_id"] == 2
    finally:
        release.set()
    await app.state.ai.drain()
    saved = await app.state.pool.fetch(
        "SELECT cycle_id, innings FROM innings_summaries ORDER BY innings"
    )
    assert [tuple(r) for r in saved] == [(1, 1), (1, 2)]
    assert (await client.get(BASE + "/summaries")).json() == {"summaries": []}


async def test_ask_limit_counts_misses_and_expires(client, monkeypatch):
    now = 0
    monkeypatch.setattr("app.ask.monotonic", lambda: now)
    for i in range(15):
        await ask(client, f"Question {i}")
    assert await ask(client, " QUESTION 0 ") == REFUSAL
    limited = await client.post(BASE + "/ask", json={"question": "Another question"})
    assert limited.status_code == 429 and limited.headers["Retry-After"] == "60"
    now = 60
    assert "0/0" in await ask(client, "score")


async def test_failed_commentary_update_does_not_break_delivery(client, caplog):
    app.state.ai.pool = SimpleNamespace(execute=AsyncMock(side_effect=TimeoutError()))
    await bowl()
    await app.state.ai.drain()
    assert "Background match update failed (TimeoutError)" in caplog.text
    app.state.ai.pool = app.state.pool
    await bowl()
    await app.state.ai.drain()
    rows = (await client.get(BASE + "/balls")).json()["balls"]
    assert [b["seq"] for b in rows] == [1, 2]
    assert rows[0]["commentary"] is None and rows[1]["commentary"]


async def test_every_watched_ball_has_its_own_model_attempt(client, viewer):
    async def describe(system, prompt, **options):
        facts = json.loads(prompt)
        return f"{facts['batsman']} takes a single off {facts['bowler']}."

    app.state.llm.complete = AsyncMock(side_effect=describe)
    await bowl(5)
    await app.state.ai.drain()
    assert app.state.llm.complete.await_count == 5
    events = [await next_event(viewer, "commentary") for _ in range(5)]
    assert sorted(event["seq"] for event in events) == list(range(1, 6))
    history = (await client.get(BASE + "/balls")).json()["balls"]
    assert all(row["commentary_source"] == "model" for row in history)


async def test_unused_alternative_only_covers_same_result_once(client, viewer, monkeypatch):
    outcomes = iter([1, 0, 1, 1])
    monkeypatch.setattr(simulator.random, "choices", lambda *args, **kwargs: [next(outcomes)])
    first = "Yashasvi Jaiswal scores 1 off Josh Hazlewood."
    alternative = "Josh Hazlewood concedes 1 run to Yashasvi Jaiswal."
    wrong = "Yashasvi Jaiswal takes 2 runs off Josh Hazlewood."
    model = AsyncMock(side_effect=["\n".join((first, wrong, alternative, alternative)), "", "", ""])
    app.state.llm.complete = model
    for _ in range(4):
        await bowl()
        await app.state.ai.drain()
    history = (await client.get(BASE + "/balls")).json()["balls"]
    assert model.await_count == 4
    assert [b["commentary_source"] for b in history] == ["model", "fallback", "variant", "fallback"]
    assert history[0]["commentary"] == first
    assert history[2]["commentary"] == "Josh Hazlewood concedes 1 run to Shubman Gill."
    for ball in history:
        event = await next_event(viewer, "commentary")
        assert event["seq"] == ball["seq"] and event["text"] == ball["commentary"]


async def test_validity_is_independent_of_fallback_wording():
    from app.ai import valid_comment

    facts = dict(batsman="Travis Head", bowler="Axar Patel", extra_type=None, extra_runs=0,
                 runs_off_bat=2, is_wicket=False, total_runs=2)
    for seq in range(4):
        template = ball_description({**facts, "seq": seq})
        assert valid_comment("Travis Head scores 2 off Axar Patel.", facts, template)
        assert valid_comment("Axar Patel to Travis Head, two runs.", facts, template)
        assert not valid_comment("Travis Head to Axar Patel, 2 runs.", facts, template)
        assert not valid_comment("Axar Patel to Travis Head, 2 runs in 2 overs.", facts, template)
        assert not valid_comment("Travis Head takes a single off Axar Patel.", facts, template)


async def test_consecutive_dots_prefer_a_different_model_line(client, viewer, monkeypatch):
    monkeypatch.setattr(simulator.random, "choices", lambda *args, **kwargs: [0])
    first = "Josh Hazlewood bowls a dot ball to Yashasvi Jaiswal."
    second = "Dot ball from Josh Hazlewood to Yashasvi Jaiswal."
    app.state.llm.complete = AsyncMock(return_value=f"{first}\n{second}")
    for expected in (first, second):
        await bowl()
        assert (await next_event(viewer, "commentary"))["text"] == expected
    app.state.llm.complete = AsyncMock(return_value="")
    third = await bowl()
    assert (await next_event(viewer, "commentary"))["text"] == ball_description(third)


async def test_invalid_gemini_line_tries_next_provider_before_template(client, viewer):
    from app.llm import LLMClient

    accepted = "Yashasvi Jaiswal takes a single off Josh Hazlewood."
    llm = LLMClient(app.state.settings, None)
    llm.providers = (("gemini", "test", "model"), ("mistral", "test", "model"))
    llm._request = AsyncMock(side_effect=[
        "Josh Hazlewood scores 1 off Yashasvi Jaiswal.", accepted,
    ])
    app.state.ai.llm = llm
    await bowl()
    assert (await next_event(viewer, "commentary"))["text"] == accepted
    assert llm._request.await_count == 2


async def test_slow_leaderboard_does_not_block_next_ball(client, viewer, monkeypatch):
    started, release = asyncio.Event(), asyncio.Event()

    async def blocked(*args):
        started.set()
        await release.wait()
        return []

    monkeypatch.setattr(live, "leaderboard", blocked)
    try:
        await asyncio.wait_for(bowl(6), 2)
        await asyncio.wait_for(started.wait(), 2)
        assert (await asyncio.wait_for(bowl(), 2))["seq"] == 7
    finally:
        release.set()
    assert (await next_event(viewer, "leaderboard"))["leaderboard"] == []


@pytest.mark.parametrize("outcome,valid,invalid", [
    (0, "Dot ball from Bowler to Batter.", "Bowler to Batter, 1 run."),
    (4, "Batter hits 4 off Bowler.", "Bowler scores 4 off Batter."),
    ("wicket", "Bowler takes the wicket of Batter.", "Bowler takes the wicket of Batter for 0."),
    ("wide", "Bowler bowls a wide to Batter, 1 extra.", "Bowler bowls a wide to Batter, 2 extras."),
    ("noball", "No-ball from Bowler, Batter adds 4 plus 1 extra.", "No-ball from Bowler, Batter adds 5 plus 1 extra."),
])
async def test_commentary_keeps_roles_outcomes_and_extras(outcome, valid, invalid):
    from app.ai import valid_comment
    extra = outcome if outcome in ("wide", "noball") else None
    runs = 4 if outcome in (4, "noball") else 0
    facts = dict(batsman="Batter", bowler="Bowler", extra_type=extra, extra_runs=int(bool(extra)),
                 runs_off_bat=runs, is_wicket=outcome == "wicket", seq=1, total_runs=runs+int(bool(extra)))
    template = ball_description(facts)
    assert valid_comment(valid, facts, template)
    assert not valid_comment(invalid, facts, template)

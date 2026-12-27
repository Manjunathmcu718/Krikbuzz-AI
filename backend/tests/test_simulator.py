import asyncio
from contextlib import suppress
from types import SimpleNamespace

import pytest

from app import simulator


def test_chase_ends_early_and_next_cycle_starts_at_zero(monkeypatch):
    monkeypatch.setattr(simulator.random, "choices", lambda *args, **kwargs: [1])
    match = {"cycle_id": 7, "current_innings": 1, "max_overs": 1}
    balls = []
    for seq in range(1, 7):
        balls.append({"seq": seq, **simulator.next_delivery(match, balls)})

    chase = simulator.next_delivery(match, balls)
    assert chase["innings"] == 2
    assert chase["cycle_id"] == 7
    assert chase["ball_in_over"] == 1
    match["current_innings"] = 2
    # A six off a no-ball beats the first innings' six runs immediately.
    balls.append({
        **chase, "seq": 7, "total_runs": 7, "runs_off_bat": 6, "extra_runs": 1,
        "extra_type": "noball", "is_legal": False, "ball_in_over": 0,
    })
    first = simulator.next_delivery(match, balls)
    assert (first["cycle_id"], first["innings"]) == (8, 1)
    assert (first["over_num"], first["ball_in_over"]) == (0, 1)


def test_timer_retries_a_failed_delivery(monkeypatch):
    async def check_retry():
        attempts = 0
        recovered = asyncio.Event()

        async def flaky_bowl(pool, feeds, match_id):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ConnectionError("Temporary database outage")
            recovered.set()

        monkeypatch.setattr(simulator, "bowl", flaky_bowl)
        task = asyncio.create_task(simulator.run_simulator(None, {}, 0.01))
        try:
            await asyncio.wait_for(recovered.wait(), timeout=1)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(check_retry())


def test_deadline_compensates_for_delays_without_a_catch_up_burst(monkeypatch):
    now = 0.0
    starts = []
    durations = iter([0.6, 0.5, 5.0, 0.3])

    async def fake_bowl(*args):
        nonlocal now
        starts.append(now)
        if len(starts) == 5:
            raise asyncio.CancelledError
        now += next(durations)

    async def sleep(delay):
        nonlocal now
        now += delay
        if len(starts) == 1:
            now += 0.1  # Simulate waking late on the first tick.

    clock = SimpleNamespace(time=lambda: now)
    monkeypatch.setattr(simulator, "asyncio", SimpleNamespace(get_running_loop=lambda: clock, sleep=sleep))
    monkeypatch.setattr(simulator, "bowl", fake_bowl)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(simulator.run_simulator(None, {}, 2))
    assert starts == pytest.approx([0, 2.1, 4, 9, 11])

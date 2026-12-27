"""The timer and the admin route use the same transactional delivery writer."""

import asyncio
import logging
import random

import asyncpg

from .database import cycle_balls
from .predictions import score_over
from .scoreboard import calculate_scoreboard, innings_finished

logger = logging.getLogger("uvicorn.error")

# Batting order. The last five players in each XI take turns bowling.
INDIA = (
    "Yashasvi Jaiswal", "Shubman Gill", "Suryakumar Yadav", "Tilak Varma",
    "Rishabh Pant", "Rinku Singh", "Hardik Pandya", "Axar Patel",
    "Kuldeep Yadav", "Arshdeep Singh", "Jasprit Bumrah",
)
AUSTRALIA = (
    "Travis Head", "Mitchell Marsh", "Josh Inglis", "Glenn Maxwell",
    "Marcus Stoinis", "Tim David", "Pat Cummins", "Sean Abbott",
    "Adam Zampa", "Mitchell Starc", "Josh Hazlewood",
)


def striker_for(squad, balls):
    """Replay strike changes so a restart needs no saved player state."""
    striker, partner, next_in = 0, 1, 2
    for ball in balls:
        if ball["is_wicket"]:
            striker = next_in
            next_in += 1
        elif ball["runs_off_bat"] % 2:
            striker, partner = partner, striker
        if ball["ball_in_over"] == 6:
            striker, partner = partner, striker
    return squad[striker]


def next_delivery(match, balls) -> dict:
    cycle = match["cycle_id"]
    innings = match["current_innings"]
    score = calculate_scoreboard(balls, cycle_id=cycle, innings=innings)
    # Keep the final score visible until the first delivery of the next innings.
    if innings_finished(match, balls, score):
        if innings == 2:
            cycle += 1
            innings = 1
        else:
            innings = 2
        balls = []
        legal_balls = 0
    else:
        legal_balls = score["legal_balls"]

    batting, fielding = (INDIA, AUSTRALIA) if innings == 1 else (AUSTRALIA, INDIA)
    over, position = divmod(legal_balls, 6)
    outcome = random.choices(
        [0, 1, 2, 3, 4, 6, "wicket", "wide", "noball"],
        weights=[29, 33, 10, 1, 12, 5, 5, 3, 2],
    )[0]
    extra = outcome if outcome in ("wide", "noball") else None
    bat_runs = outcome if isinstance(outcome, int) else 0
    if extra == "noball":
        bat_runs = random.choice([0, 0, 1, 2, 4, 6])
    extra_runs = 1 if extra else 0

    return {
        "cycle_id": cycle,
        "innings": innings,
        "over_num": over,
        "ball_in_over": 0 if extra else position + 1,
        "is_legal": extra is None,
        "extra_type": extra,
        "runs_off_bat": bat_runs,
        "extra_runs": extra_runs,
        "total_runs": bat_runs + extra_runs,
        "is_wicket": outcome == "wicket",
        "batsman": striker_for(batting, (b for b in balls if b["innings"] == innings)),
        "bowler": fielding[-1 - (over % 5)],
    }


async def store_delivery(conn: asyncpg.Connection, match_id: str):
    async with conn.transaction():
        # Lock before reading the score and allocating seq. All writers take this lock.
        match = await conn.fetchrow("SELECT * FROM matches WHERE id = $1 FOR UPDATE", match_id)
        if match is None:
            return None
        balls = await cycle_balls(conn, match)
        ball = next_delivery(match, balls)
        # The ordered cycle includes the latest committed seq, even when
        # this delivery starts a new cycle. Only an empty cycle needs a lookup.
        last_seq = balls[-1]["seq"] if balls else await conn.fetchval(
            "SELECT COALESCE(MAX(seq), 0) FROM balls WHERE match_id = $1", match_id
        )
        row = await conn.fetchrow(
            """
            WITH transition AS (
                UPDATE matches SET cycle_id = $3, current_innings = $4
                WHERE id = $1 AND (cycle_id, current_innings) IS DISTINCT FROM ($3, $4)
            )
            INSERT INTO balls (
                match_id, seq, cycle_id, innings, over_num, ball_in_over, is_legal,
                extra_type, runs_off_bat, extra_runs, total_runs, is_wicket, batsman, bowler
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
            RETURNING *
            """,
            match_id, last_seq + 1, ball["cycle_id"], ball["innings"], ball["over_num"],
            ball["ball_in_over"], ball["is_legal"], ball["extra_type"], ball["runs_off_bat"],
            ball["extra_runs"], ball["total_runs"], ball["is_wicket"],
            ball["batsman"], ball["bowler"],
        )

        scored = None
        if row["is_legal"] and row["ball_in_over"] == 6:
            scored = await score_over(conn, row, balls)
        reset = row["cycle_id"] != match["cycle_id"]
        # Capture exactly this delivery's cycle. A later task must never read ahead.
        current = {**dict(match), "current_innings": row["innings"], "cycle_id": row["cycle_id"]}
        rows = [row] if reset else [*balls, row]
        return dict(row), reset, scored, current, rows


async def bowl(pool: asyncpg.Pool, feeds, match_id: str, *, ai=None, read_pool=None) -> dict | None:
    feed = feeds[match_id]
    clock = asyncio.get_running_loop().time
    started = clock()
    async with feed.write_lock, pool.acquire() as conn:
        acquired = clock()
        result = await store_delivery(conn, match_id)
        if result is None:
            return None
        created, reset, scored, match, rows = result
        # Commit first, then enqueue synchronously. No socket or API waits here.
        if reset:
            feed.publish({
                "type": "match_reset", "matchId": match_id,
                "cycle_id": created["cycle_id"], "first_seq": created["seq"],
            })
        feed.publish({"type": "ball", **created})
        published = clock()
        if published - started > 0.75:
            logger.warning("Slow ball seq=%s lock_and_pool_ms=%.0f write_and_publish_ms=%.0f",
                           created["seq"], (acquired - started) * 1000, (published - acquired) * 1000)
        if ai is not None:
            ai.start(ai.after_ball(feed, match, rows))
        if scored and feed.viewers:
            feed.publish(scored)
            feed.refresh_board(read_pool if read_pool is not None else pool, match_id, created["seq"])
        return created


async def run_simulator(pool: asyncpg.Pool, feeds, interval: float, **bowl_options) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time()
    while True:
        try:
            await bowl(pool, feeds, "demo", **bowl_options)
        except Exception:
            logger.exception("Demo delivery failed. Retrying on the next tick.")
        # Stay on a monotonic clock. Never emit a backlog after a long outage.
        now = loop.time()
        deadline = max(deadline + interval, now)
        await asyncio.sleep(deadline - now)

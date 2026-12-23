"""Zero-based over picks and cumulative, per-match leaderboards."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .auth import current_user
from .database import cycle_balls
from .scoreboard import calculate_scoreboard, innings_finished

router = APIRouter(prefix="/api/matches/{match_id}", tags=["predictions"])
BUCKETS = ("0-5", "6-10", "11+")


class Prediction(BaseModel):
    innings: int = Field(strict=True, ge=1, le=2)
    over: int = Field(strict=True, ge=0, description="Zero-based over number")
    bucket: Literal["0-5", "6-10", "11+"]


def next_open_over(match, balls, score) -> tuple[int, int] | None:
    """First unstarted (innings, over) in this cycle, including the next innings."""
    innings = match["current_innings"]
    # Even an illegal first delivery closes the over to predictions.
    last = max((b["over_num"] for b in balls if b["innings"] == innings), default=-1)
    if last + 1 < match["max_overs"] and not innings_finished(match, balls, score):
        return innings, last + 1
    return (2, 0) if innings == 1 else None


def bucket_for(runs: int) -> str:
    if runs <= 5:
        return "0-5"
    return "6-10" if runs <= 10 else "11+"


def points_for(pick: str, actual: str) -> int:
    distance = abs(BUCKETS.index(pick) - BUCKETS.index(actual))
    return (10, 3, 0)[distance]


async def score_over(conn, ball) -> dict:
    """Run inside the transaction that inserts legal ball six."""
    key = (ball["match_id"], ball["cycle_id"], ball["innings"], ball["over_num"])
    runs = await conn.fetchval(
        """
        SELECT SUM(total_runs) FROM balls
        WHERE match_id = $1 AND cycle_id = $2 AND innings = $3 AND over_num = $4
        """,
        *key,
    )
    actual = bucket_for(runs)
    # Compute the three awards once and score all pending picks in one statement.
    await conn.execute(
        """
        UPDATE predictions
        SET scored = true, points = CASE bucket
            WHEN '0-5' THEN $5::int WHEN '6-10' THEN $6::int ELSE $7::int END
        WHERE match_id = $1 AND cycle_id = $2 AND innings = $3 AND over_num = $4
          AND NOT scored
        """,
        *key, *(points_for(pick, actual) for pick in BUCKETS),
    )
    return {
        "type": "over_scored", "matchId": ball["match_id"], "cycle_id": ball["cycle_id"],
        "innings": ball["innings"], "over": ball["over_num"], "runs": runs, "bucket": actual,
    }


async def leaderboard(db, match_id: str) -> list[dict]:
    rows = await db.fetch(
        """
        SELECT p.user_id, u.name, COALESCE(SUM(p.points), 0) AS points,
               COUNT(*) FILTER (WHERE p.points = 10) AS exact_hits,
               COUNT(*) AS predictions_count
        FROM predictions p JOIN users u ON u.id = p.user_id
        WHERE p.match_id = $1
        GROUP BY p.user_id, u.name
        ORDER BY points DESC, exact_hits DESC, u.name, p.user_id
        """,
        match_id,
    )
    return [dict(row) for row in rows]


@router.post("/predictions")
async def predict(
    match_id: str, body: Prediction, request: Request, user: dict = Depends(current_user)
):
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        # The simulator locks this same row before inserting a delivery.
        match = await conn.fetchrow("SELECT * FROM matches WHERE id = $1 FOR UPDATE", match_id)
        if match is None:
            raise HTTPException(404, "Match not found")
        if body.over >= match["max_overs"]:
            raise HTTPException(422, f"Over must be between 0 and {match['max_overs'] - 1}")
        balls = await cycle_balls(conn, match)
        score = calculate_scoreboard(
            balls, cycle_id=match["cycle_id"], innings=match["current_innings"]
        )
        first = next_open_over(match, balls, score)
        if first is None or (body.innings, body.over) < first:
            raise HTTPException(409, "Predictions locked. This over has started or the innings ended.")

        row = await conn.fetchrow(
            """
            INSERT INTO predictions (user_id, match_id, cycle_id, innings, over_num, bucket)
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT ON CONSTRAINT predictions_user_cycle_over_key DO NOTHING
            RETURNING id, match_id, cycle_id, innings, over_num AS "over", bucket, points, scored
            """,
            user["id"], match_id, match["cycle_id"], body.innings, body.over, body.bucket,
        )
        if row is None:
            raise HTTPException(409, "You already predicted this over in this cycle.")
        return dict(row)


async def require_match(pool, match_id: str):
    if not await pool.fetchval("SELECT 1 FROM matches WHERE id = $1", match_id):
        raise HTTPException(404, "Match not found")


@router.get("/leaderboard")
async def get_leaderboard(match_id: str, request: Request):
    pool = request.app.state.pool
    await require_match(pool, match_id)
    return await leaderboard(pool, match_id)


@router.get("/predictions/me")
async def my_predictions(match_id: str, request: Request, user: dict = Depends(current_user)):
    pool = request.app.state.pool
    await require_match(pool, match_id)
    rows = await pool.fetch(
        """
        SELECT id, match_id, cycle_id, innings, over_num AS "over", bucket, points, scored
        FROM predictions WHERE user_id = $1 AND match_id = $2
        ORDER BY cycle_id DESC, innings, over_num
        """,
        user["id"], match_id,
    )
    return {"predictions": [dict(row) for row in rows]}

from pathlib import Path

import asyncpg
from fastapi import HTTPException

from .auth import hash_password
from .config import Settings

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


async def require_match(pool: asyncpg.Pool, match_id: str) -> None:
    if not await pool.fetchval("SELECT 1 FROM matches WHERE id = $1", match_id):
        raise HTTPException(404, "Match not found")


async def initialize(pool: asyncpg.Pool, settings: Settings) -> None:
    async with pool.acquire() as conn, conn.transaction():
        # Serialize startup if two processes happen to migrate at the same time.
        await conn.execute("SELECT pg_advisory_xact_lock(424201)")
        for path in sorted(MIGRATIONS.glob("*.sql")):
            await conn.execute(path.read_text(encoding="utf-8"))

        email = settings.admin_email.lower()
        if not await conn.fetchval("SELECT 1 FROM users WHERE email = $1", email):
            await conn.execute(
                """
                INSERT INTO users (email, password_hash, name, role)
                VALUES ($1, $2, 'Match Admin', 'admin')
                ON CONFLICT (email) DO NOTHING
                """,
                email, await hash_password(settings.admin_password),
            )

        await conn.execute(
            """
            INSERT INTO matches (id, title, team_a, team_b)
            VALUES ('demo', 'India vs Australia', 'India', 'Australia')
            ON CONFLICT (id) DO NOTHING
            """
        )


async def cycle_balls(conn: asyncpg.Connection, match: asyncpg.Record):
    return await conn.fetch(
        "SELECT * FROM balls WHERE match_id = $1 AND cycle_id = $2 ORDER BY seq",
        match["id"], match["cycle_id"],
    )


async def balls_since(pool: asyncpg.Pool, match_id: str, since: int, limit: int | None = None):
    rows = await pool.fetch(
        "SELECT * FROM balls WHERE match_id = $1 AND seq > $2 ORDER BY seq ASC LIMIT $3",
        match_id, since, limit,
    )
    return [dict(row) for row in rows]

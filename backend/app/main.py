import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import asyncpg
import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse

from . import ai, ask, auth, chat, live, predictions
from .config import Settings
from .database import balls_since, cycle_balls, initialize, require_match
from .llm import LLMClient
from .scoreboard import calculate_scoreboard
from .simulator import bowl, run_simulator


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings()
    app.state.settings = settings
    app.state.feeds = live.feeds
    app.state.chat_limiter = chat.ChatLimiter()
    # Reserve one of ten connections for timer writes. Reconnect storms, history
    # reads and AI updates can use the other nine without delaying the next tick.
    db = dict(dsn=settings.database_url, min_size=1, command_timeout=10)
    async with (
        httpx.AsyncClient() as http,
        asyncpg.create_pool(**db, max_size=9) as pool,
        asyncpg.create_pool(**db, max_size=1) as timer_pool,
    ):
        app.state.llm = LLMClient(settings, http)
        app.state.pool = pool
        app.state.ai = ai.MatchAI(pool, app.state.llm)
        app.state.answers = ask.AnswerCache()
        await initialize(pool, settings)
        simulator = asyncio.create_task(
            run_simulator(timer_pool, app.state.feeds, settings.demo_ball_interval_sec,
                          ai=app.state.ai, read_pool=pool),
            name="demo-simulator",
        )
        try:
            yield
        finally:
            simulator.cancel()
            with suppress(asyncio.CancelledError):
                await simulator
            await app.state.ai.drain()
            await asyncio.gather(*(feed.board_task for feed in live.feeds.values() if feed.board_task))
            live.feeds.clear()


app = FastAPI(title="Krikbuzz Live", lifespan=lifespan)
app.include_router(ai.router)
app.include_router(ask.router)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(live.router)
app.include_router(predictions.router)


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.get("/api/matches")
async def matches(request: Request):
    result = []
    async with request.app.state.pool.acquire() as conn:
        # Both reads must see the same innings even if the simulator rolls over.
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            for match in await conn.fetch("SELECT * FROM matches ORDER BY id"):
                balls = await cycle_balls(conn, match)
                score = calculate_scoreboard(
                    balls, cycle_id=match["cycle_id"], innings=match["current_innings"]
                )
                upcoming = predictions.next_open_over(match, balls, score)
                result.append({
                    **dict(match),
                    "scoreboard": score,
                    "first_seq": balls[0]["seq"] if balls else None,
                    "over_index_base": 0,
                    "next_predictable_innings": upcoming[0] if upcoming else None,
                    "next_predictable_over": upcoming[1] if upcoming else None,
                })
    return result


@app.get("/api/matches/{match_id}/balls")
async def history(
    match_id: str, request: Request, since: int = Query(default=0, ge=0, le=2147483647)
):
    pool = request.app.state.pool
    await require_match(pool, match_id)
    return {"balls": await balls_since(pool, match_id, since)}


@app.post("/api/matches/{match_id}/simulate", dependencies=[Depends(auth.require_admin)])
async def simulate(match_id: str, request: Request):
    state = request.app.state
    created = await bowl(state.pool, state.feeds, match_id, ai=state.ai)
    if created is None:
        raise HTTPException(404, "Match not found")
    return created


DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@app.get("/{path:path}", include_in_schema=False)
async def frontend(path: str):
    """Serve Vite files and client routes after the API and documentation routes."""
    if path.split("/", 1)[0] in {"api", "ws", "docs", "redoc", "openapi.json"}:
        raise HTTPException(404, "Not found")
    file = (DIST / path).resolve()
    if not file.is_relative_to(DIST.resolve()):
        raise HTTPException(404, "Not found")
    if not file.is_file() and not file.suffix and not path.startswith("assets/"):
        file = DIST / "index.html"
    if not file.is_file():
        raise HTTPException(404, "Not found")
    cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
    media = "application/manifest+json" if file.suffix == ".webmanifest" else None
    return FileResponse(file, media_type=media, headers={"Cache-Control": cache})

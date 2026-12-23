"""Keep just the newest ball in memory. PostgreSQL holds the replay history."""

import asyncio

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder

from .database import balls_since

router = APIRouter()
REPLAY_BATCH_SIZE = 250


class MatchFeed:
    def __init__(self):
        self.latest = None
        self.changed = asyncio.Condition()

    async def publish(self, ball: dict):
        async with self.changed:
            if self.latest is None or ball["seq"] > self.latest["seq"]:
                self.latest = ball
                self.changed.notify_all()

    async def after(self, seq: int) -> dict:
        async with self.changed:
            await self.changed.wait_for(
                lambda: self.latest is not None and self.latest["seq"] > seq
            )
            return self.latest


async def stream_balls(socket: WebSocket, match_id: str, since: int):
    pool = socket.app.state.pool
    feed = socket.app.state.feeds[match_id]
    replay = True
    while True:
        if replay:
            batch = await balls_since(pool, match_id, since, limit=REPLAY_BATCH_SIZE)
            replay = len(batch) == REPLAY_BATCH_SIZE
        else:
            latest = await feed.after(since)
            if latest["seq"] > since + 1:
                # Another ball arrived during replay or a slow socket write.
                # Resume from the database instead of skipping the gap.
                replay = True
                continue
            batch = [latest]

        for ball in batch:
            await socket.send_json({"type": "ball", **jsonable_encoder(ball)})
            since = ball["seq"]


@router.websocket("/ws")
async def websocket_feed(
    socket: WebSocket,
    match_id: str = Query(alias="matchId"),
    since: int = Query(default=0, ge=0, le=2147483647),
):
    if not await socket.app.state.pool.fetchval("SELECT 1 FROM matches WHERE id = $1", match_id):
        await socket.close(code=1008)
        return

    await socket.accept()
    # Listen for disconnects even when the feed is idle.
    try:
        async with asyncio.TaskGroup() as tasks:
            sender = tasks.create_task(stream_balls(socket, match_id, since))
            while (await socket.receive())["type"] != "websocket.disconnect":
                pass
            sender.cancel()
    except* WebSocketDisconnect:
        pass

"""One ordered queue and one writer per viewer. PostgreSQL holds the replay history."""

import asyncio
import json
import logging
from collections import defaultdict
from contextlib import suppress

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder

from .database import balls_since
from .predictions import leaderboard

router = APIRouter()
REPLAY_BATCH_SIZE = 250
QUEUE_CAPACITY = 512
SEND_TIMEOUT = 1.0


def encode(event: dict) -> str:
    return json.dumps(jsonable_encoder(event), separators=(",", ":"))


class Viewer:
    def __init__(self, socket: WebSocket, since: int):
        self.socket = socket
        self.last_sent_seq = since
        self.buffering = True
        self.first_buffered_seq = None
        self.queue = asyncio.Queue(maxsize=QUEUE_CAPACITY)
        self.overflowed = False

    async def send(self, seq: int | None, payload: str):
        if self.overflowed:
            raise TimeoutError("Viewer fell behind")
        # Only balls advance the reconnect cursor. Control events have no seq.
        if seq is not None and seq <= self.last_sent_seq:
            return
        async with asyncio.timeout(SEND_TIMEOUT):
            await self.socket.send_text(payload)
        if seq is not None:
            self.last_sent_seq = seq


class MatchFeed:
    def __init__(self):
        self.viewers = set()
        # Keep publication in commit order even when multiple admin calls race.
        self.write_lock = asyncio.Lock()
        self.board_task = None
        self.last_scored_seq = 0

    def refresh_board(self, pool, match_id, seq):
        """Coalesce overlapping refreshes so a stale ranking can't replace a newer one."""
        self.last_scored_seq = seq
        if self.board_task is None or self.board_task.done():
            self.board_task = asyncio.create_task(self._send_board(pool, match_id))

    async def _send_board(self, pool, match_id):
        while self.viewers:
            seq = self.last_scored_seq
            try:
                async with asyncio.timeout(5):
                    board = await leaderboard(pool, match_id)
                if seq == self.last_scored_seq:
                    self.publish({"type": "leaderboard", "matchId": match_id, "leaderboard": board})
            except Exception as error:
                logging.getLogger("uvicorn.error").warning("Leaderboard refresh failed (%s)", type(error).__name__)
            if seq == self.last_scored_seq:
                return

    def publish(self, event: dict):
        if not self.viewers:
            return
        # Commentary references a ball's seq but is not a second delivery.
        seq = event["seq"] if event["type"] == "ball" else None
        message = (seq, encode(event))
        for viewer in self.viewers:
            if viewer.buffering and viewer.first_buffered_seq is None and seq is not None:
                viewer.first_buffered_seq = seq
            try:
                viewer.queue.put_nowait(message)
            except asyncio.QueueFull:
                # The writer closes this socket. It can reconnect using its last seq.
                viewer.overflowed = True


feeds = defaultdict(MatchFeed)


def active_viewer_count(match_id: str) -> int:
    feed = feeds.get(match_id)
    return len(feed.viewers) if feed else 0


async def replay(viewer: Viewer, match_id: str):
    pool = viewer.socket.app.state.pool
    while True:
        batch = await balls_since(pool, match_id, viewer.last_sent_seq, limit=REPLAY_BATCH_SIZE)
        for ball in batch:
            # From here the queue already has the ball and any surrounding
            # events, e.g. a match_reset immediately before the first ball.
            if viewer.first_buffered_seq is not None and ball["seq"] >= viewer.first_buffered_seq:
                return
            await viewer.send(ball["seq"], encode({"type": "ball", **ball}))
        if len(batch) < REPLAY_BATCH_SIZE:
            return


async def stream_balls(viewer: Viewer, match_id: str):
    await replay(viewer, match_id)
    while not viewer.queue.empty():
        await viewer.send(*viewer.queue.get_nowait())
    # No await between the empty check and the switch. The same FIFO stays in use.
    viewer.buffering = False
    while True:
        seq, payload = await viewer.queue.get()
        await viewer.send(seq, payload)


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
    feed = feeds[match_id]
    viewer = Viewer(socket, since)
    feed.viewers.add(viewer)  # Register before issuing the first replay SELECT.
    try:
        async with asyncio.TaskGroup() as tasks:
            sender = tasks.create_task(stream_balls(viewer, match_id))
            # Uvicorn handles ping/pong and reports a disconnect on heartbeat timeout.
            while (await socket.receive())["type"] != "websocket.disconnect":
                pass
            sender.cancel()
    except* TimeoutError:
        with suppress(TimeoutError, WebSocketDisconnect, RuntimeError, OSError):
            async with asyncio.timeout(SEND_TIMEOUT):
                await socket.close(code=1013)
    except* WebSocketDisconnect:
        pass
    finally:
        feed.viewers.discard(viewer)

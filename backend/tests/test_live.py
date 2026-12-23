import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from app import live


class Socket:
    def __init__(self):
        pool = SimpleNamespace(fetchval=AsyncMock(return_value=1))
        self.app = SimpleNamespace(state=SimpleNamespace(pool=pool))
        self.accepted = asyncio.Event()
        self.disconnected = asyncio.Event()
        self.messages = asyncio.Queue()
        self.close_code = None

    async def accept(self):
        self.accepted.set()

    async def receive(self):
        await self.disconnected.wait()
        return {"type": "websocket.disconnect"}

    async def send_text(self, text):
        self.messages.put_nowait(json.loads(text))

    async def close(self, code):
        self.close_code = code
        self.disconnected.set()


def test_replay_buffers_balls_before_query_and_deduplicates_overlap(monkeypatch):
    async def check():
        socket = Socket()
        feed = live.feeds["replay"]
        querying = asyncio.Event()
        resume = asyncio.Event()

        async def delayed_query(pool, match_id, since, limit):
            assert since == 10
            querying.set()
            await resume.wait()
            # 12 was committed in time for the query, 13 arrived after the snapshot.
            return [{"seq": 11}, {"seq": 12}]

        monkeypatch.setattr(live, "balls_since", delayed_query)
        task = asyncio.create_task(live.websocket_feed(socket, "replay", 10))
        await querying.wait()
        assert live.active_viewer_count("replay") == 1
        viewer = next(iter(feed.viewers))
        assert viewer.buffering
        feed.publish({"type": "ball", "seq": 12})
        feed.publish({"type": "ball", "seq": 13})
        assert socket.messages.empty()
        resume.set()
        assert [(await socket.messages.get())["seq"] for _ in range(3)] == [11, 12, 13]
        assert not viewer.buffering
        feed.publish({"type": "ball", "seq": 13})
        feed.publish({"type": "ball", "seq": 14})
        assert (await socket.messages.get())["seq"] == 14
        assert viewer.last_sent_seq == 14
        socket.disconnected.set()
        await task
        assert live.active_viewer_count("replay") == 0

    asyncio.run(asyncio.wait_for(check(), 2))


def test_one_serialization_and_slow_socket_cleanup(monkeypatch):
    async def check():
        monkeypatch.setattr(live, "balls_since", AsyncMock(return_value=[]))
        monkeypatch.setattr(live, "SEND_TIMEOUT", 0.03)
        encode = Mock(wraps=live.encode)
        monkeypatch.setattr(live, "encode", encode)
        slow, fast = Socket(), Socket()

        async def stalled_send(text):
            await asyncio.Event().wait()

        slow.send_text = stalled_send
        slow_task = asyncio.create_task(live.websocket_feed(slow, "slow", 0))
        fast_task = asyncio.create_task(live.websocket_feed(fast, "slow", 0))
        await slow.accepted.wait()
        await fast.accepted.wait()
        assert live.active_viewer_count("slow") == 2
        live.feeds["slow"].publish({"type": "ball", "seq": 1})
        assert (await fast.messages.get())["seq"] == 1
        encode.assert_called_once()
        await slow_task
        assert slow.close_code == 1013
        assert live.active_viewer_count("slow") == 1
        live.feeds["slow"].publish({"type": "ball", "seq": 2})
        assert (await fast.messages.get())["seq"] == 2
        fast.disconnected.set()
        await fast_task
        assert live.active_viewer_count("slow") == 0

    asyncio.run(asyncio.wait_for(check(), 2))


def test_queue_overflow_closes_instead_of_silently_dropping_a_ball(monkeypatch):
    async def check():
        monkeypatch.setattr(live, "QUEUE_CAPACITY", 1)
        monkeypatch.setattr(live, "balls_since", AsyncMock(return_value=[]))
        socket = Socket()
        task = asyncio.create_task(live.websocket_feed(socket, "overflow", 0))
        await socket.accepted.wait()
        for seq in (1, 2):
            live.feeds["overflow"].publish({"type": "ball", "seq": seq})
        await task
        assert socket.close_code == 1013
        assert live.active_viewer_count("overflow") == 0

    asyncio.run(asyncio.wait_for(check(), 2))

"""Time live demo deliveries on 50 viewers and verify one viewer's reconnect."""

import argparse
import asyncio
import json
from statistics import median, quantiles
from time import perf_counter

import httpx
from websockets.asyncio.client import connect

from _checks import Failure, base_urls, demo_match, diagnostic, require

CLIENTS = 50
DELIVERIES = 3
LIMIT_MS = 1000
OFFLINE_SECONDS = 12


async def cursor(http):
    match = demo_match(await http.get("/api/matches"))
    return match["scoreboard"]["last_seq"]


class Viewer:
    """Read independently throughout the trial, including while another fan is offline."""

    def __init__(self, number, since):
        self.number = number
        self.last = since
        self.arrivals = {}
        self.ready = asyncio.Event()
        self.changed = asyncio.Event()
        self.closing = False

    async def listen(self, url):
        address = f"{url}?matchId=demo&since={self.last}"
        async with connect(address, open_timeout=20, close_timeout=3) as socket:
            self.socket = socket
            self.ready.set()
            async for frame in socket:
                received = perf_counter()
                ball = json.loads(frame)
                # Commentary repeats a delivery's seq. Resets do not reset the cursor.
                if ball.get("type") != "ball":
                    continue
                seq = ball.get("seq")
                require(ball.get("match_id") == "demo" and type(seq) is int,
                        f"Client {self.number} received an invalid demo ball")
                require(seq == self.last + 1,
                        f"Client {self.number} expected seq {self.last + 1}, received {seq}")
                self.arrivals[seq] = received
                self.last = seq
                self.changed.set()
        require(self.closing, f"Client {self.number} disconnected unexpectedly")

    async def wait_for(self, seq):
        while self.last < seq:
            self.changed.clear()
            await self.changed.wait()

    async def close(self):
        self.closing = True
        await self.socket.close()


async def wait_for_all(viewers, seq):
    try:
        async with asyncio.timeout(15):
            await asyncio.gather(*(v.wait_for(seq) for v in viewers))
    except TimeoutError:
        count = sum(v.last >= seq for v in viewers)
        raise Failure(f"Only {count}/{len(viewers)} viewers received seq {seq} within 15s") from None


def report_spread(viewers, seq):
    times = [v.arrivals[seq] for v in viewers]
    first = min(times)
    offsets = [(t - first) * 1000 for t in times]
    p50 = median(offsets)
    p95 = quantiles(offsets, n=100, method="inclusive")[94]
    passed = len(times) == CLIENTS and max(offsets) <= LIMIT_MS
    result = "PASS" if passed else "FAIL"
    print(f"| {seq} | {len(times)}/{CLIENTS} | {min(offsets):.2f} | {p50:.2f} | "
          f"{p95:.2f} | {max(offsets):.2f} | {result} |", flush=True)
    return passed


async def run(base, url):
    async with httpx.AsyncClient(base_url=base, timeout=15) as http, asyncio.TaskGroup() as group:
        start = await cursor(http)
        viewers = [Viewer(i, start) for i in range(1, CLIENTS + 1)]
        for viewer in viewers:
            group.create_task(viewer.listen(url))
        await asyncio.gather(*(v.ready.wait() for v in viewers))

        # Handshakes can span deliveries. Exclude all startup replay from timing.
        baseline = max(await cursor(http), max(v.last for v in viewers))
        print(f"Connected {CLIENTS}/{CLIENTS} viewers at since={start}. Live limit {LIMIT_MS} ms.\n")
        print("| Ball seq | Clients | Min ms | p50 ms | p95 ms | Max ms | Result |")
        print("| ---: | ---: | ---: | ---: | ---: | ---: | --- |", flush=True)
        passed = 0
        for seq in range(baseline + 1, baseline + DELIVERIES + 1):
            await wait_for_all(viewers, seq)
            passed += report_spread(viewers, seq)

        # Keep the other 49 readers running. Use the server's cursor as an
        # independent upper bound on what must be replayed before live traffic.
        old = viewers.pop()
        await old.close()
        await asyncio.sleep(OFFLINE_SECONDS)
        through = await cursor(http)
        require(through > old.last, "No deliveries were recorded during disconnection")

        resumed = Viewer(old.number, old.last)
        group.create_task(resumed.listen(url))
        await resumed.ready.wait()
        viewers.append(resumed)
        await wait_for_all(viewers, through)
        missed = [s for s in viewers[0].arrivals if old.last < s <= through]
        replayed = [s for s in resumed.arrivals if s <= through]
        require(replayed == missed == list(range(old.last + 1, through + 1)),
                "Replay differs from the uninterrupted viewer or server cursor")

        # A ball created after catch-up proves that the reader also returned to
        # live delivery. Its seq must immediately follow all previous events.
        live = max(await cursor(http), max(v.last for v in viewers)) + 1
        await wait_for_all(viewers, live)
        passed += report_spread(viewers, live)
        await asyncio.gather(*(v.close() for v in viewers))

    print("\n| Offline | Since | Missed seq | Replayed | Gaps | Duplicates | Live seq | Result |")
    print("| ---: | ---: | --- | ---: | ---: | ---: | ---: | --- |")
    print(f"| {OFFLINE_SECONDS}s | {old.last} | {missed[0]}..{through} | "
          f"{len(replayed)}/{len(missed)} | 0 | 0 | {live} | PASS |")
    total = DELIVERIES + 1  # Includes a fresh delivery after reconnect.
    require(passed == total, f"{total - passed} deliveries exceeded {LIMIT_MS} ms")
    print(f"\nPASS - {passed}/{total} live deliveries within {LIMIT_MS} ms and gap-free reconnect")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="ws:// or wss:// base URL, optionally ending in /ws")
    args = parser.parse_args()
    try:
        base, url = base_urls(args.url, websocket=True)
        asyncio.run(run(base, url))
    except Exception as error:
        print("\nFAIL -", diagnostic(error))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

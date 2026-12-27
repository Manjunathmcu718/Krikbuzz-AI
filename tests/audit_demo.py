"""Read-only audit of stored delivery cadence and commentary provenance."""

import argparse
from collections import Counter
from datetime import datetime
from statistics import median

import httpx

from _checks import MATCH, base_urls, demo_match, diagnostic, require


def audit(client, intervals):
    end = demo_match(client.get("/api/matches"))["scoreboard"]["last_seq"]
    # Leave time for up to four model attempts and a database update. A ball
    # that's still being written must not count as a completed fallback.
    since = max(0, end - intervals - 51)
    response = client.get(MATCH + "/balls", params={"since": since})
    response.raise_for_status()
    history = response.json()["balls"]
    require(history, "No deliveries yet")
    latest = datetime.fromisoformat(history[-1]["created_at"])
    rows = [b for b in history if (latest - datetime.fromisoformat(b["created_at"])).total_seconds() >= 20]
    rows = rows[-(intervals + 1):]
    require(len(rows) == intervals + 1, "Not enough settled deliveries. Try fewer intervals.")
    first, last = rows[0]["seq"], rows[-1]["seq"]
    require([b["seq"] for b in rows] == list(range(first, last + 1)), "Missing or repeated sequence")
    dates = [datetime.fromisoformat(b["created_at"]) for b in rows]
    gaps = [(b - a).total_seconds() for a, b in zip(dates, dates[1:])]
    slow = sum(g > 3 for g in gaps)
    filled = sum(bool((b.get("commentary") or "").strip()) for b in rows)
    counts = Counter(b.get("commentary_source") for b in rows)
    sources = ("model", "variant", "fallback", "no_viewers")
    unknown = len(rows) - sum(counts[key] for key in sources)
    print(f"Demo seq {first}..{last} | {intervals} intervals | {filled}/{len(rows)} with commentary")
    print(f"Median {median(gaps):.6f}s | max {max(gaps):.6f}s | over 3s {slow}")
    print(" | ".join(f"{key} {counts[key]}" for key in sources) + f" | unknown {unknown}")
    require(min(gaps) >= 0, "Database timestamps went backwards")
    require(slow == 0 and filled == len(rows), "Slow delivery or missing commentary")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--intervals", type=int, default=300)
    args = parser.parse_args()
    try:
        require(1 <= args.intervals <= 5000, "Choose between 1 and 5000 intervals")
        base, _ = base_urls(args.base_url)
        with httpx.Client(base_url=base, timeout=25) as client:
            audit(client, args.intervals)
    except Exception as error:
        print("FAIL -", diagnostic(error))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

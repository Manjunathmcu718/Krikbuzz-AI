"""Compute the score from deliveries, without a database or mutable match state."""

from collections.abc import Iterable, Mapping
from typing import Any


def format_overs(legal_balls: int) -> str:
    overs, balls = divmod(legal_balls, 6)
    return f"{overs}.{balls}"


def innings_finished(match, balls, score) -> bool:
    """Use the same innings boundary for the simulator and prediction window."""
    if score["legal_balls"] >= match["max_overs"] * 6 or score["wickets"] >= 10:
        return True
    if match["current_innings"] == 2:
        first_total = sum(b["total_runs"] for b in balls if b["innings"] == 1)
        return score["runs"] > first_total
    return False


def calculate_scoreboard(
    balls: Iterable[Mapping[str, Any]], *, cycle_id: int, innings: int
) -> dict:
    """Pass one match's deliveries. Only the replay cursor spans innings and cycles."""
    runs = wickets = legal_balls = last_seq = 0
    batsmen = {}
    bowlers = {}

    for ball in balls:
        last_seq = max(last_seq, ball["seq"])
        if ball["cycle_id"] != cycle_id or ball["innings"] != innings:
            continue

        legal = ball["is_legal"]
        runs += ball["total_runs"]
        wickets += ball["is_wicket"]
        legal_balls += legal

        batter = batsmen.setdefault(
            ball["batsman"], {"runs": 0, "balls": 0, "fours": 0, "sixes": 0, "out": False}
        )
        bat_runs = ball["runs_off_bat"]
        batter["runs"] += bat_runs
        # A no-ball is faced by the batter but does not count towards the over.
        batter["balls"] += ball["extra_type"] != "wide"
        batter["fours"] += bat_runs == 4
        batter["sixes"] += bat_runs == 6
        if ball["is_wicket"]:
            batter["out"] = True

        bowler = bowlers.setdefault(
            ball["bowler"], {"legal_balls": 0, "runs": 0, "wickets": 0}
        )
        bowler["legal_balls"] += legal
        bowler["runs"] += ball["total_runs"]
        bowler["wickets"] += ball["is_wicket"]

    for bowler in bowlers.values():
        bowler["overs"] = format_overs(bowler["legal_balls"])

    rate = round(runs * 6 / legal_balls, 2) if legal_balls else 0.0
    return {
        "innings": innings,
        "cycle_id": cycle_id,
        "runs": runs,
        "wickets": wickets,
        "overs": format_overs(legal_balls),
        "legal_balls": legal_balls,
        "current_over": legal_balls // 6,
        "run_rate": rate,
        "run_rate_display": f"{rate:.2f}",
        "batsmen": batsmen,
        "bowlers": bowlers,
        "last_seq": last_seq,
    }

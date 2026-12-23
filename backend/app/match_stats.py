"""Derive match facts from one consistent cycle of stored deliveries."""

from .scoreboard import calculate_scoreboard, format_overs, innings_finished


def leaders(players: list[dict], field: str) -> dict | None:
    best = max((player[field] for player in players), default=0)
    if not players or (field == "wickets" and not best):
        return None
    return {
        "names": [p["name"] for p in players if p[field] == best],
        field: best,
    }


def innings_stats(match, rows, innings: int) -> dict:
    score = calculate_scoreboard(rows, cycle_id=match["cycle_id"], innings=innings)
    batters = []
    for name, stats in score["batsmen"].items():
        faced = stats["balls"]
        batters.append({
            "name": name, "runs": stats["runs"], "balls": faced,
            "fours": stats["fours"], "sixes": stats["sixes"], "dismissed": stats["out"],
            "strike_rate": round(stats["runs"] * 100 / faced, 2) if faced else 0.0,
        })
    bowlers = []
    for name, stats in score["bowlers"].items():
        legal = stats["legal_balls"]
        economy = round(stats["runs"] * 6 / legal, 2) if legal else 0.0
        bowlers.append({"name": name, **stats, "economy": economy})

    legal = extras = 0
    overs = {}
    wickets = []
    for ball in rows:
        if ball["innings"] != innings or ball["cycle_id"] != match["cycle_id"]:
            continue
        extras += ball["extra_runs"]
        legal += ball["is_legal"]
        over = overs.setdefault(ball["over_num"], {
            "innings": innings, "over_num": ball["over_num"], "runs": 0, "legal_balls": 0,
            "wickets": 0, "bowler": ball["bowler"],
        })
        over["runs"] += ball["total_runs"]
        over["legal_balls"] += ball["is_legal"]
        over["wickets"] += ball["is_wicket"]
        if ball["is_wicket"]:
            wickets.append({
                "innings": innings, "overs": format_overs(legal), "seq": ball["seq"],
                "batsman": ball["batsman"], "bowler": ball["bowler"],
            })

    return {
        "innings": innings, "team": match["team_a" if innings == 1 else "team_b"],
        "runs": score["runs"], "wickets": score["wickets"], "overs": score["overs"],
        "legal_balls": legal, "run_rate": score["run_rate"], "extras": extras,
        "batsmen": batters, "bowlers": bowlers,
        "top_scorer": leaders(batters, "runs"),
        "top_wicket_taker": leaders(bowlers, "wickets"),
        "overs_breakdown": list(overs.values()), "recent_wickets": wickets[-3:],
    }


def match_snapshot(match, balls) -> dict:
    rows = [b for b in balls if b["cycle_id"] == match["cycle_id"]]
    innings = [innings_stats(match, rows, n) for n in range(1, match["current_innings"] + 1)]
    current = innings[-1]
    finished = innings_finished(match, rows, current)
    target = innings[0]["runs"] + 1 if len(innings) == 2 or finished else None
    result = None
    if len(innings) == 2 and finished:
        difference = current["runs"] - innings[0]["runs"]
        if difference > 0:
            result = {"winner": current["team"], "margin": 10 - current["wickets"], "unit": "wickets"}
        elif difference < 0:
            result = {"winner": innings[0]["team"], "margin": -difference, "unit": "runs"}
        else:
            result = {"winner": None}

    meta = ("id", "title", "team_a", "team_b", "status", "cycle_id", "max_overs", "current_innings")
    totals = ("team", "runs", "wickets", "overs", "legal_balls", "run_rate", "extras")
    fields = ("innings", "seq", "batsman", "bowler", "runs_off_bat", "extra_type",
              "extra_runs", "total_runs", "is_wicket")
    completed = [o for i in innings for o in i["overs_breakdown"] if o["legal_balls"] == 6]
    return {
        **{key: match[key] for key in meta},
        "last_seq": rows[-1]["seq"] if rows else 0,
        "current": {key: current[key] for key in totals},
        "innings": innings, "target": target, "result": result,
        "top_scorer": leaders([p for i in innings for p in i["batsmen"]], "runs"),
        "top_wicket_taker": leaders([p for i in innings for p in i["bowlers"]], "wickets"),
        "recent_wickets": [w for i in innings for w in i["recent_wickets"]][-3:],
        "last_ball": {key: rows[-1][key] for key in fields} if rows else None,
        "last_completed_over": completed[-1] if completed else None,
    }

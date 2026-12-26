"""Post-commit commentary and innings summaries. No provider runs in the ball writer."""

import asyncio
import json
import logging
import re

from fastapi import APIRouter, Request

from . import live
from .database import require_match
from .grounding import generate, numbers, numbers_grounded, preserves_fact, uses_known_words
from .match_stats import innings_stats
from .scoreboard import calculate_scoreboard, innings_finished

router = APIRouter(tags=["match AI"])
logger = logging.getLogger("uvicorn.error")
COMMENTARY_PROMPT = (
    "Write one cricket commentary sentence of at most 25 words about this delivery. "
    "Use only the JSON, the supplied player names and the exact ball outcome. "
    "Never infer fielders, dismissal method, shot, speed, pitch, venue or history. "
    "Describe the outcome only. Use digits for runs. No markdown."
)
SUMMARY_PROMPT = (
    "Write exactly three concise cricket highlights for this innings as a JSON array "
    "of three strings. Rephrase the three supplied facts in order, preserving each "
    "name and number in order. Use only the supplied innings stats. No markdown."
)


def ball_description(ball) -> str:
    batter, bowler = ball["batsman"], ball["bowler"]
    runs, extras = ball["runs_off_bat"], ball["extra_runs"]
    alternate = ball["seq"] % 2 == 0
    if ball["is_wicket"]:
        if alternate:
            return f"{batter} is out, a wicket for {bowler}."
        return f"{bowler} takes the wicket of {batter}."
    if ball["extra_type"] == "wide":
        return f"{bowler} bowls a wide to {batter}, adding {extras} extra."
    if ball["extra_type"] == "noball":
        return f"No-ball from {bowler}, {batter} adds {runs} off the bat plus {extras} extra."
    if runs == 0:
        if alternate:
            return f"{bowler} keeps {batter} scoreless on this delivery."
        return f"Dot ball from {bowler} to {batter}."
    if runs in (4, 6):
        if alternate:
            return f"{batter} scores {runs} off {bowler}."
        return f"{'Four' if runs == 4 else 'Six'} for {batter} off {bowler}."
    if alternate:
        return f"{bowler} to {batter}, {runs} {'run' if runs == 1 else 'runs'}."
    return f"{batter} takes {runs} {'run' if runs == 1 else 'runs'} off {bowler}."


def commentary_facts(ball, score):
    fields = ("batsman", "bowler", "runs_off_bat", "extra_type", "extra_runs", "is_wicket")
    return {
        **{key: ball[key] for key in fields},
        "total_runs": ball["total_runs"],
        "score": {key: score[key] for key in ("runs", "wickets", "overs")},
    }


def valid_comment(line: str, facts: dict, template: str) -> bool:
    if not (1 <= len(line.split()) <= 25) or len(line) > 240 or re.search(r"[\r\n]|[.!?]\s", line):
        return False
    text = line.casefold()
    if not any(facts[key].lower() in text for key in ("batsman", "bowler")):
        return False
    runs = facts["runs_off_bat"]
    outcome = {0: "dot", 1: "single", 2: "double", 3: "three", 4: "four", 6: "six"}.get(runs)
    source = template if facts["is_wicket"] or facts["extra_type"] else f"{template} {outcome}"
    if not numbers_grounded(line, facts) or not uses_known_words(line, source):
        return False
    values = numbers(line)
    if facts["is_wicket"]:
        return "wicket" in text and not values
    if "wicket" in text:
        return False
    if "boundary" in text and runs not in (4, 6):
        return False
    if facts["extra_type"]:
        return facts["extra_type"] in re.sub(r"[- ]", "", text) and values == numbers(template)
    return values == [runs] or (not values and outcome in re.findall(r"\w+", text))


def summary_facts(stats: dict) -> list[str]:
    score = f"{stats['team']} finished on {stats['runs']}/{stats['wickets']} in {stats['overs']} overs."
    leader = stats["top_scorer"]
    names = " and ".join(leader["names"])
    if len(leader["names"]) > 3:
        batting = f"The joint top score was {leader['runs']} runs."
    else:
        batting = f"{names} led the batting with {leader['runs']} runs"
        batting += " each." if len(leader["names"]) > 1 else "."
    best = stats["top_wicket_taker"]
    if best:
        bowlers = " and ".join(best["names"])
        bowling = f"{bowlers} took {best['wickets']} wicket{'s' if best['wickets'] != 1 else ''}"
        bowling += " each." if len(best["names"]) > 1 else "."
    else:
        bowling = f"The run rate was {stats['run_rate']:.2f}, with {stats['extras']} extras."
    return [score, batting, bowling]


def valid_highlights(text, stats, facts):
    try:
        lines = json.loads(text)
    except ValueError:
        return False
    names = [stats["team"]] + [p["name"] for p in stats["batsmen"] + stats["bowlers"]]
    return isinstance(lines, list) and len(lines) == 3 and all(
        isinstance(line, str) and 0 < len(line) <= 240 and "\n" not in line
        and numbers_grounded(line, stats) and preserves_fact(line, fact, names)
        for line, fact in zip(lines, facts)
    )


class MatchAI:
    def __init__(self, pool, llm):
        self.pool = pool
        self.llm = llm
        self.tasks = set()
        self.next_commentary_at = 0.0

    def start(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task):
        self.tasks.discard(task)
        if not task.cancelled() and (error := task.exception()):
            logger.warning("Background match update failed (%s)", type(error).__name__)

    async def drain(self):
        # A delivery job may start a separate summary job while we wait.
        while self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)

    async def after_ball(self, feed, match, rows):
        ball = rows[-1]
        match_id = ball["match_id"]
        score = calculate_scoreboard(rows, cycle_id=ball["cycle_id"], innings=ball["innings"])
        watching = live.active_viewer_count(match_id) > 0
        if innings_finished(match, rows, score):
            self.start(self.summarize(feed, match, rows, watching))

        template = ball_description(ball)
        line = template
        if watching and asyncio.get_running_loop().time() >= self.next_commentary_at:
            self.next_commentary_at = asyncio.get_running_loop().time() + 15.0
            facts = commentary_facts(ball, score)
            line = await generate(
                self.llm, COMMENTARY_PROMPT, facts, template, temperature=0.2,
                valid=lambda text: valid_comment(text, facts, template),
            )
            if line != template:
                logger.info("Accepted AI commentary for seq %s", ball["seq"])
        async with asyncio.timeout(3):
            await self.pool.execute(
                "UPDATE balls SET commentary = $1 WHERE match_id = $2 AND seq = $3",
                line, match_id, ball["seq"],
            )
        feed.publish({"type": "commentary", "matchId": match_id, "seq": ball["seq"], "text": line})

    async def summarize(self, feed, match, rows, watching):
        innings = match["current_innings"]
        stats = innings_stats(match, rows, innings)
        facts = summary_facts(stats)
        encoded = json.dumps(facts)
        if watching:
            encoded = await generate(
                self.llm, SUMMARY_PROMPT, {"stats": stats, "facts": facts}, encoded,
                temperature=0.2, valid=lambda text: valid_highlights(text, stats, facts),
            )
        async with asyncio.timeout(3):
            saved = await self.pool.fetchval(
                """
                INSERT INTO innings_summaries (match_id, cycle_id, innings, highlights)
                VALUES ($1, $2, $3, $4::jsonb)
                ON CONFLICT (match_id, cycle_id, innings) DO NOTHING RETURNING true
                """,
                match["id"], match["cycle_id"], innings, encoded,
            )
        if saved:
            feed.publish({
                "type": "innings_summary", "matchId": match["id"], "cycle_id": match["cycle_id"],
                "innings": innings, "highlights": json.loads(encoded),
            })


@router.get("/api/matches/{match_id}/summaries")
async def summaries(match_id: str, request: Request):
    pool = request.app.state.pool
    await require_match(pool, match_id)
    rows = await pool.fetch(
        """
        SELECT s.cycle_id, s.innings, s.highlights, s.created_at
        FROM innings_summaries s JOIN matches m ON m.id = s.match_id AND m.cycle_id = s.cycle_id
        WHERE m.id = $1 ORDER BY s.innings
        """,
        match_id,
    )
    return {"summaries": [{**dict(row), "highlights": json.loads(row["highlights"])} for row in rows]}

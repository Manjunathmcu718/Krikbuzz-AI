"""Post-commit commentary and innings summaries. No provider runs in the ball writer."""

import asyncio
import json
import logging
import re
from collections import deque

from fastapi import APIRouter, Request

from . import live
from .database import require_match
from .grounding import generate, numbers, numbers_grounded, preserves_fact, uses_known_words
from .match_stats import innings_stats
from .scoreboard import calculate_scoreboard, innings_finished

router = APIRouter(tags=["match AI"])
logger = logging.getLogger("uvicorn.error")
COMMENTARY_PROMPT = (
    "Give four alternative one-line cricket calls for this same delivery, one per line. "
    "No numbering, quotes or headings. Each is a standalone sentence under 18 words. "
    "Open with the batter, bowler or outcome. Use both full names exactly once per line. "
    "State only this delivery's result. Never infer shot, dismissal method, fielders, "
    "score, over, speed, venue or history. Say wicket for a wicket, dot ball for zero, "
    "otherwise use digits for runs. For a wide give only the extra. "
    "For a no-ball give bat runs then extras, both in digits."
)
SUMMARY_PROMPT = (
    "Write exactly three concise cricket highlights for this innings as a JSON array "
    "of three strings. Rephrase the three supplied facts in order, preserving each "
    "name and number in order. Use only the supplied innings stats. No markdown."
)


def ball_description(ball) -> str:
    batter, bowler = ball["batsman"], ball["bowler"]
    runs, extras = ball["runs_off_bat"], ball["extra_runs"]
    if ball["is_wicket"]:
        lines = (
            f"{batter} is out, a wicket for {bowler}.",
            f"{bowler} takes the wicket of {batter}.",
            f"Wicket for {bowler} as {batter} departs.",
        )
    elif ball["extra_type"] == "wide":
        lines = (
            f"{bowler} bowls a wide to {batter}, adding {extras} extra.",
            f"Wide from {bowler} to {batter}, {extras} extra on the board.",
        )
    elif ball["extra_type"] == "noball":
        lines = (
            f"No-ball from {bowler}, {batter} adds {runs} off the bat plus {extras} extra.",
            f"{bowler} bowls a no-ball, {batter} scores {runs} plus {extras} extra.",
        )
    elif runs == 0:
        lines = (
            f"{bowler} keeps {batter} scoreless on this delivery.",
            f"Dot ball from {bowler} to {batter}.",
            f"No run for {batter} off {bowler}.",
            f"{bowler} to {batter}, the score stays put.",
        )
    elif runs in (4, 6):
        outcome = "four" if runs == 4 else "six"
        lines = (
            f"{batter} scores {runs} off {bowler}.",
            f"{outcome.title()} for {batter} off {bowler}.",
            f"{bowler} to {batter}, and that goes for {outcome}!",
        )
    else:
        amount = f"{runs} {'run' if runs == 1 else 'runs'}"
        lines = (
            f"{bowler} to {batter}, {amount}.",
            f"{batter} takes {amount} off {bowler}.",
            f"{batter} picks up {amount} from {bowler}.",
            f"{bowler} concedes {amount} to {batter}.",
        )
    return lines[ball["seq"] % len(lines)]


def commentary_facts(ball, score):
    fields = ("batsman", "bowler", "runs_off_bat", "extra_type", "extra_runs", "is_wicket")
    return {
        **{key: ball[key] for key in fields},
        "total_runs": ball["total_runs"],
        "score": {key: score[key] for key in ("runs", "wickets", "overs")},
    }


RUN_WORDS = {0: "dot zero", 1: "one single", 2: "two double couple", 3: "three", 4: "four", 6: "six"}


def valid_comment(line: str, facts: dict, template: str) -> bool:
    if not (1 <= len(line.split()) <= 25) or len(line) > 240 or re.search(r"[\r\n]|[.!?]\s", line):
        return False
    text = line.casefold()
    batter, bowler = facts["batsman"].casefold(), facts["bowler"].casefold()
    if text.count(batter) != 1 or text.count(bowler) != 1:
        return False
    if re.search(re.escape(bowler) + r"\s+(?:scores|hits|picks|adds|gets a single|earns|collects|takes \d)\b", text):
        return False
    if re.search(re.escape(batter) + r"\s+(?:bowls|delivers|concedes|dismisses|takes the wicket)\b", text):
        return False
    if re.search(re.escape(batter) + r"\s+to\s+" + re.escape(bowler), text):
        return False
    if re.search(r"\b(?:off|against)\s+" + re.escape(batter), text):
        return False
    if re.search(r"\b(?:wicket (?:for|to)|wide from|no-ball from)\s+" + re.escape(batter), text):
        return False
    if re.search(r"\b(?:wicket of|runs? (?:for|by))\s+" + re.escape(bowler), text):
        return False
    if re.search(r"\b(?:overs?|innings|scorecard|target|lead|top|strike|rate|match|wickets)\b", text):
        return False
    if re.search(r"\d[A-Za-z]|[A-Za-z]\d", line):
        return False
    runs = facts["runs_off_bat"]
    outcomes = RUN_WORDS.get(runs, "").split()
    source = " ".join((batter, bowler, "concedes gives away"))
    if facts["is_wicket"]:
        source += " dismisses dismissal falls departs out claims"
    elif facts["extra_type"]:
        source += " extra extras plus bat adding scores"
        source += " wide" if facts["extra_type"] == "wide" else " no noball"
    elif runs == 0:
        source += " no dot zero keeps scoreless denies"
    else:
        source += " scores hits earns collects finds takes " + " ".join(outcomes)
    if not numbers_grounded(line, facts) or not uses_known_words(line, source):
        return False
    values = numbers(line)
    if facts["is_wicket"]:
        return "wicket" in text and not values and not re.search(r"\b(runs?|dot|boundary)\b", text)
    if "wicket" in text:
        return False
    if "boundary" in text and runs != 4:
        return False
    if facts["extra_type"]:
        return facts["extra_type"] in re.sub(r"[- ]", "", text) and values == numbers(template)
    if re.search(r"\b(extras?|overs?|wide|no-ball)\b", text):
        return False
    words = re.findall(r"\w+", text)
    return values == [runs] or (not values and bool(set(outcomes).intersection(words)))


def comment_options(text, facts, template):
    """Even if the provider returns multiple options, publish exactly one."""
    lines = (line.strip() for line in text.splitlines())
    return list(dict.fromkeys(line for line in lines if valid_comment(line, facts, template)))[:4]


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
        self.spares = {}
        self.recent = {}

    async def commentary(self, ball, score, watching):
        template = ball_description(ball)
        if not watching:
            return template, "no_viewers"

        facts = commentary_facts(ball, score)
        text = await generate(
            self.llm, COMMENTARY_PROMPT, facts, "", temperature=0.3,
            valid=lambda value: bool(comment_options(value, facts, template)),
        )
        choices = comment_options(text, facts, template)
        # Only unused alternatives for an identical outcome can cover a quota
        # gap. Strip player names before storing, then validate again after binding.
        key = (ball["match_id"], ball["is_wicket"], ball["extra_type"],
               ball["runs_off_bat"], ball["extra_runs"])
        spares = self.spares.setdefault(key, deque(maxlen=12))
        recent = self.recent.setdefault(key, deque(maxlen=4))
        if choices:
            # Models often put the same wording first for successive dot balls.
            options = {}
            for line in choices:
                phrase = re.sub(re.escape(ball["batsman"]), "{batter}", line, flags=re.I)
                phrase = re.sub(re.escape(ball["bowler"]), "{bowler}", phrase, flags=re.I)
                options[phrase] = line
            selected = min(options, key=lambda p: recent.index(p) if p in recent else -1)
            if selected in recent:
                recent.remove(selected)
            recent.append(selected)
            if selected in spares:
                spares.remove(selected)
            for phrase in options:
                if phrase not in recent and phrase not in spares:
                    spares.append(phrase)
            return options[selected], "model"
        while spares:
            phrase = spares.popleft()
            line = phrase.replace("{batter}", ball["batsman"]).replace("{bowler}", ball["bowler"])
            if valid_comment(line, facts, template):
                recent.append(phrase)
                return line, "variant"
        return template, "fallback"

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

        line, source = await self.commentary(ball, score, watching)
        async with asyncio.timeout(3):
            await self.pool.execute(
                "UPDATE balls SET commentary = $1, commentary_source = $2 WHERE match_id = $3 AND seq = $4",
                line, source, match_id, ball["seq"],
            )
        logger.info("Commentary seq=%s source=%s", ball["seq"], source)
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

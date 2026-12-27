"""Checks shared by commentary, innings highlights and match answers."""

import asyncio
import json
import logging
import re
from decimal import Decimal

logger = logging.getLogger(__name__)
REFUSAL = "I don't have that information in the current match record."
NUMBER = re.compile(r"(?<!\w)[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\w)")
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def numbers(text: str) -> list[Decimal]:
    # Decimal compares 6.50 and 6.5 equally without accepting near misses.
    return [Decimal(n.replace(",", "")) for n in NUMBER.findall(text)]


def numeric_values(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from numeric_values(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from numeric_values(item)
    elif type(value) in (int, float) or (isinstance(value, str) and NUMBER.fullmatch(value)):
        # Overs are strings, e.g. "2.5". Booleans are not match numbers.
        yield Decimal(str(value))


def numbers_grounded(text: str, snapshot: dict) -> bool:
    return set(numbers(text)).issubset(numeric_values(snapshot))


# Allow connective and cricket vocabulary alongside the actual names and facts.
# Unknown player names, venues and descriptive details fail closed.
CRICKET_WORDS = set("""
a an and as at by for from has have he in is it its of on off per s the their they
this to with was were are after so far now currently match current innings score
scored scoring total runs run wickets wicket over overs ball balls legal faced rate
strike leads lead leading top scorer scorers highest most tied level share shares
bowler bowlers batting batsman batter bowling taken takes took claimed conceded
stands finished ends ended reach reaches made added adds extra extras boundary
delivers delivery bowls bowled against gets goes brings up picks comes
""".split())


def uses_known_words(text: str, source: str) -> bool:
    allowed = CRICKET_WORDS.union(WORD.findall(source.casefold()))
    return all(word in allowed for word in WORD.findall(text.casefold()))


def preserves_fact(text: str, fact: str, names: list[str]) -> bool:
    """A rewrite must retain the relevant numbers in order and every named player."""
    return (
        numbers(text) == numbers(fact)
        and uses_known_words(text, fact)
        and all(name.casefold() in text.casefold() for name in names if name in fact)
    )


async def generate(llm, system: str, data: dict, fallback: str, *, temperature: float, valid) -> str:
    """Reject unsupported answers at each provider and again at the consumer."""
    try:
        async with asyncio.timeout(13):
            text = await llm.complete(
                system, json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                temperature=temperature, fallback=lambda: fallback, validate=valid,
            )
        if text == fallback or (isinstance(text, str) and valid(text)):
            return text
        logger.info("Rejected ungrounded model response")
    except Exception as exc:
        logger.warning("Match text unavailable (%s)", type(exc).__name__)
    return fallback

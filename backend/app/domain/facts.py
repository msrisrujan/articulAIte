"""Guards against invented facts about the user (spec 8, 9, 15 Phase 2). Pure.

The coach may only use what the user said or confirmed. The application cannot check
free text for every kind of invention, but it can check figures: a percentage, an
amount of money, a large count or a year in the coach's text that appears nowhere in
the answer, the question or the user's confirmed facts is replaced with a placeholder.
"""

from __future__ import annotations

import re

PLACEHOLDER = "[your figure]"
# A number with optional currency sign, separators, decimals and a unit or multiplier.
_FIGURE = re.compile(
    r"(?<![\w\[.])(?P<cur>[$€£])?(?P<num>\d[\d,]*(?:\.\d+)?)(?P<unit>\s?(?:%|percent\b|x\b|k\b|m\b|bn\b|million\b|billion\b))?",
    re.IGNORECASE,
)
# Small counts and stated answer lengths are coaching structure, not facts about the user.
_TIME_WORD = re.compile(r"\s?-?(?:seconds?|minutes?|mins?|secs?)\b", re.IGNORECASE)


def _norm(num: str) -> str:
    digits = num.replace(",", "")
    return digits.rstrip("0").rstrip(".") if "." in digits else digits


def figures(text: str) -> set[str]:
    """Every number written with digits in ``text``, normalized."""
    return {_norm(m.group("num")) for m in _FIGURE.finditer(text)}


def guard_figures(text: str, allowed: set[str]) -> tuple[str, int]:
    """Replace figures that are not in ``allowed``. Returns (text, how many were replaced)."""
    replaced = 0

    def swap(m: re.Match[str]) -> str:
        nonlocal replaced
        value = _norm(m.group("num"))
        if value in allowed:
            return m.group(0)
        plain = not m.group("cur") and not m.group("unit") and "." not in value
        if plain and (_TIME_WORD.match(text, m.end()) or (value.isdigit() and int(value) <= 10)):
            return m.group(0)
        replaced += 1
        return PLACEHOLDER

    return _FIGURE.sub(swap, text), replaced


def rank_facts(statements: list[tuple[str, str]], context: str, limit: int = 8) -> list[tuple[str, str]]:
    """The confirmed facts most related to ``context`` (word overlap), longest overlap first.

    ``statements`` are (id, text) pairs. Ties keep the given order, so the result is stable.
    """
    words = set(re.findall(r"[a-z0-9]{4,}", context.lower()))
    scored = []
    for index, (fact_id, text) in enumerate(statements):
        overlap = len(words & set(re.findall(r"[a-z0-9]{4,}", text.lower())))
        scored.append((-overlap, index, fact_id, text))
    return [(fact_id, text) for _, _, fact_id, text in sorted(scored)[:limit]]

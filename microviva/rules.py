"""Every decision the app makes, as plain functions of plain values.

The model reads and writes language. What counts as backed up, what gets asked, when to follow
up and how an answer went are decided here, where they can be read, tested and argued with.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

# ----------------------------------------------------------------------------------- claims

BACKED, PARTLY, CONFLICT, ABSENT, UNCHECKED = "backed", "partly", "conflict", "absent", "unchecked"


def verdict(said: str, quotes: int, missing_numbers: Sequence[str]) -> str:
    """The model's reading of the evidence, held to two conditions it cannot talk its way past:
    there is a real quote from the files, and the claim's numbers are in it."""
    if not quotes:
        return ABSENT
    if said == "contradicted":
        return CONFLICT
    if said == "supported":
        return PARTLY if missing_numbers else BACKED
    if said == "partly":
        return PARTLY
    return ABSENT


# -------------------------------------------------------------------------------- questions

_PRESSURE = {CONFLICT: 4.0, ABSENT: 2.0, PARTLY: 1.5, UNCHECKED: 0.5, BACKED: 0.0}


def choose(questions: Sequence[Mapping[str, Any]], claims: Sequence[Mapping[str, Any]], n: int,
           alike: Any) -> list[int]:  # fmt: skip
    """The n questions most worth rehearsing: the weakest claims first, then variety.

    Repeating an angle or a claim costs more each time, so one bad number cannot fill the list.
    """
    chosen: list[int] = []
    while len(chosen) < min(n, len(questions)):
        best, best_score = None, float("-inf")
        for i, q in enumerate(questions):
            if i in chosen or any(alike(q["text"], questions[c]["text"]) > 0.7 for c in chosen):
                continue
            claim = claims[q["claim"]] if q["claim"] is not None else None
            score = q["hard"] + (_PRESSURE[claim["verdict"]] + claim["weight"] / 2 if claim else 1)
            same = sum(questions[c]["angle"] == q["angle"] for c in chosen)
            # A document can leave out more than one thing, so a second question about a gap is free.
            score -= 1.5 * (same if claim else max(0, same - 1))
            score -= 3.5 * sum(questions[c]["claim"] == q["claim"] is not None for c in chosen)
            if score > best_score:
                best, best_score = i, score
        if best is None:
            break
        chosen.append(best)
    return chosen


# ---------------------------------------------------------------------------------- answers

COVERED, OWNED, HINTED, MISSED = "covered", "owned", "hinted", "missed"
_ORDER = [MISSED, HINTED, OWNED, COVERED]
STRONG, SHAKY, STUCK = "strong", "shaky", "stuck"
MAX_FOLLOW_UPS = 1


def best_of(rounds: Sequence[Sequence[str]], points: int) -> list[str]:
    """What has been said about each point by now, counting earlier answers too."""
    return [
        max((r[i] for r in rounds if i < len(r)), key=_ORDER.index, default=MISSED)
        for i in range(points)
    ]


def credit(state: str, has_evidence: bool) -> float:
    """Saying "I don't know, here is how I will find out" is the right answer when the files do
    not hold one, and half an answer when they do."""
    if state == COVERED:
        return 1.0
    if state == OWNED:
        return 0.5 if has_evidence else 1.0
    return 0.4 if state == HINTED else 0.0


def outcome(states: Sequence[str], evidence: Sequence[bool], mistakes: int) -> str:
    share = sum(map(credit, states, evidence)) / len(states) if states else 0.0
    if share >= 0.75:
        return SHAKY if mistakes else STRONG
    return SHAKY if share >= 0.3 and not (mistakes and share < 0.5) else STUCK


def follow_up(result: str, asked: int, gave_up: bool) -> bool:
    return result != STRONG and asked <= MAX_FOLLOW_UPS and not gave_up

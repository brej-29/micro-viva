"""Comparing the numbers in a claim with the numbers in its evidence.

Language models are weakest exactly here: they will call "up 34%" supported by a passage that says
31%. This is plain arithmetic instead, and it is deliberately forgiving about rounding, units and
simple sums, because a false alarm costs the reader more trust than a missed one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import permutations

_SCALES = {
    "k": 1e3, "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "m": 1e6, "mn": 1e6, "million": 1e6,
    "crore": 1e7, "crores": 1e7, "cr": 1e7, "bn": 1e9, "b": 1e9, "billion": 1e9, "trillion": 1e12,
}  # fmt: skip
_WORDS = {
    w: n
    for n, w in enumerate(
        ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
         "seventeen", "eighteen", "nineteen", "twenty"]
    )
} | {"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}  # fmt: skip
_LABEL = re.compile(
    r"\b(?:figures?|figs?\.?|tables?|sections?|chapters?|appendix|pages?|slides?|steps?|phases?|"
    r"version|v|no\.|rows?|q|h|fy)\s?\d+(?:\.\d+)*[a-z]?\b|\[\d+(?:[,\s–-]+\d+)*\]"
    r"|\b\d+(?:st|nd|rd|th)\b|\b\d{1,2}:\d{2}\b|\b[a-z]+-?\d+[a-z]*\b(?<!\d%)",
    re.I,
)
_NUMBER = re.compile(
    r"(?P<money>[$€£₹]|\b(?:usd|eur|gbp|inr|rs\.?)\s?)?\s?"
    r"(?<![\w.,])(?P<digits>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s?(?P<pct>%|per\s?cent\b|percent\b|percentage points?\b|pp\b)"
    r"|[\s-]?(?P<scale>thousand|lakhs?|million|crores?|billion|trillion|mn|bn|cr|k|m|b)\b)?",
    re.I,
)
MANY = 30  # pairs of figures, beyond which a match is as likely to be luck
_COLUMN = re.compile(r"(?:^|[;\n])([^;:\n]+):\s*$")
_LOOSE = re.compile(
    r"(?:about|around|nearly|almost|over|under|roughly|approximately|some|~|more than|less than|up to|at least)\s*$",
    re.I,
)


@dataclass(frozen=True)
class Number:
    text: str
    value: float
    kind: str  # percent | money | year | plain
    slack: float  # how far the true figure can be and still round to this one
    label: str = ""  # the column it stands under, when it comes from a table


def numbers(text: str) -> list[Number]:
    text = _LABEL.sub(lambda m: " " * len(m[0]), text)
    out: list[Number] = []
    for m in _NUMBER.finditer(text):
        raw = m["digits"].replace(",", "")
        scale = _SCALES[m["scale"].lower()] if m["scale"] else 1.0
        value = float(raw) * scale
        decimals = len(raw.partition(".")[2])
        slack = 0.5 * 10**-decimals * scale
        kind = "percent" if m["pct"] else "money" if m["money"] else "plain"
        year = kind == "plain" and scale == 1 and "," not in m["digits"]
        if year and re.fullmatch(r"(19|20)\d\d", raw):
            kind = "year"
        elif not decimals and raw.endswith("0") and _LOOSE.search(text[: m.start()]):
            slack = 0.5 * 10 ** (len(raw) - len(raw.rstrip("0"))) * scale
        column = _COLUMN.search(text[: m.start()])
        out.append(Number(m[0].strip(), value, kind, slack, column[1].strip() if column else ""))
    for m in re.finditer(r"[a-z]+", text, re.I):
        # "one" is usually not a number; the rest usually are.
        n = _WORDS.get(m[0].lower())
        if n is not None and n > 1:
            pct = re.match(r"\s*per\s?cent", text[m.end() :], re.I)
            out.append(Number(m[0], float(n), "percent" if pct else "plain", 0.5))
    return out


def _same(claimed: Number, seen: float) -> bool:
    return abs(claimed.value - seen) <= claimed.slack * 1.0001 + 1e-9


def _matches(claimed: Number, seen: Number) -> bool:
    if _same(claimed, seen.value):
        return True
    if claimed.kind == "percent" and seen.kind == "plain" and seen.value <= 1:
        return _same(claimed, seen.value * 100)
    if claimed.kind == "plain" and claimed.value <= 1 and seen.kind == "percent":
        return _same(claimed, seen.value / 100)
    # The evidence may be the rounder of the two: "1,187 customers" against "about 1,200".
    close = seen.slack < 0.05 * abs(seen.value)
    return close and abs(claimed.value - seen.value) <= seen.slack * 1.0001


def _worked_out(claimed: Number, seen: list[Number]) -> str | None:
    """Is it a difference, total, ratio or percentage change of two figures in the evidence?

    None if it is not. An empty string if it is, but among so many figures that it is probably
    luck, so it proves nothing either way.
    """
    pool = [s for s in seen if s.kind != "year"]
    # In a table, only figures from the same column belong together.
    pairs = [(a, b) for a, b in permutations(pool[:40], 2) if a.label == b.label or len(pool) <= 4]
    for a, b in pairs:
        x, y = a.value, b.value
        if claimed.kind == "percent":
            tries = [abs(x - y) / y * 100, x / y * 100] if y else []
            if a.kind == b.kind == "percent":
                tries.append(abs(x - y))
        else:
            tries = [abs(x - y), x + y, *([x / y] if y else [])]
        if any(_same(claimed, t) for t in tries):
            return "" if len(pairs) > MANY else f"worked out from {a.text} and {b.text}"
    if len(pool) > 2 and claimed.kind != "percent" and _same(claimed, sum(s.value for s in pool)):
        return "the total of the figures in the source"
    return None


def compare(claim: str, evidence: str, around: str = "") -> tuple[list[str], list[str]]:
    """Numbers in the claim that the evidence does not contain, and those it only implies.

    `around` is the rest of the passage the evidence was quoted from: a figure may stand there, but
    is never worked out from it.
    """
    seen = numbers(evidence)
    near = seen + numbers(around)
    missing, derived = [], []
    for n in numbers(claim):
        if n.kind == "year" or any(_matches(n, s) for s in near):
            continue
        how = _worked_out(n, seen)
        if how is None:
            missing.append(n.text)
        elif how:
            derived.append(f"{n.text}: {how}")
    return list(dict.fromkeys(missing)), list(dict.fromkeys(derived))

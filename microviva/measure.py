"""How much a set of answers tells us, and what to ask next.

This is ordinary adaptive testing. A person has an ability `t`; a question has a difficulty `b`
and a chance `c` of being guessed; the probability of a right answer is

    P(right) = c + (1 - c) * sigmoid(t - b)

We keep a probability for every plausible `t` on a grid and update it after each answer. The
score is the share of this code's questions a person at that level would *know*, guessing
excluded, and the range is where that share lies with 90% probability.

Pure functions only: no clock, no I/O, no model. tests/test_boundaries.py enforces it.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from .questions import Item

GRID = [i / 10 for i in range(-45, 46)]
PRIOR_SD = 1.5
LEVEL = 0.90

CLOSE_ENOUGH = 0.25  # stop early once the range is this narrow
MIN_ASKED = 6


@dataclass(frozen=True)
class Answered:
    difficulty: float
    guess: float
    correct: bool


@dataclass(frozen=True)
class Estimate:
    score: float
    low: float
    high: float
    asked: int
    ability: float

    @property
    def width(self) -> float:
        return self.high - self.low


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x)) if x > -500 else 0.0


def p_right(t: float, difficulty: float, guess: float) -> float:
    return guess + (1 - guess) * sigmoid(t - difficulty)


def posterior(answers: list[Answered]) -> list[float]:
    logs = []
    for t in GRID:
        total = -0.5 * (t / PRIOR_SD) ** 2
        for a in answers:
            p = p_right(t, a.difficulty, a.guess)
            total += math.log(p if a.correct else 1 - p)
        logs.append(total)
    top = max(logs)
    weights = [math.exp(v - top) for v in logs]
    s = sum(weights)
    return [w / s for w in weights]


def knows(t: float, difficulties: list[float]) -> float:
    """Expected share of these questions someone at ability `t` knows the answer to."""
    return sum(sigmoid(t - b) for b in difficulties) / len(difficulties)


@lru_cache(maxsize=256)
def _shares(pool: tuple[float, ...]) -> tuple[float, ...]:
    return tuple(knows(t, list(pool)) for t in GRID)


def estimate(answers: list[Answered], pool: list[float]) -> Estimate:
    post = posterior(answers)
    shares = _shares(tuple(pool))
    tail = (1 - LEVEL) / 2
    return Estimate(
        score=sum(p * s for p, s in zip(post, shares, strict=True)),
        low=_quantile(post, shares, tail),
        high=_quantile(post, shares, 1 - tail),
        asked=len(answers),
        ability=sum(p * t for p, t in zip(post, GRID, strict=True)),
    )


def _quantile(post: list[float], shares: tuple[float, ...], q: float) -> float:
    """Shares rise with ability, so a quantile of one is a quantile of the other."""
    total = 0.0
    for i, p in enumerate(post):
        if total + p >= q:
            if i == 0 or p == 0:
                return shares[i]
            return shares[i - 1] + (shares[i] - shares[i - 1]) * (q - total) / p
        total += p
    return shares[-1]


def information(t: float, difficulty: float, guess: float) -> float:
    """How sharply this question separates people near ability `t`."""
    p = p_right(t, difficulty, guess)
    return (1 - p) / p * ((p - guess) / (1 - guess)) ** 2


def choose(pool: list[Item], asked: list[Item], ability: float, rng: random.Random) -> Item | None:
    """The next question: informative at this level, in a part of the code not yet covered.

    Picks at random among the best few so two people sitting the same exam see different ones.
    """
    used = {i.id for i in asked}
    left = [i for i in pool if i.id not in used and not any(a.reveals(i) for a in asked)]
    if not left:
        return None
    areas, kinds = Counter(i.area for i in asked), Counter(i.kind for i in asked)
    last = asked[-1].kind if asked else None

    def value(i: Item) -> float:
        repeat = 0.5 if i.kind == last else 1.0
        spread = 1 / (1 + areas[i.area]) / (1 + 0.5 * kinds[i.kind])
        return information(ability, i.difficulty, i.guess) * spread * repeat

    ranked = sorted(left, key=lambda i: (-value(i), i.id))
    return rng.choice(ranked[:4])


def finished(est: Estimate, limit: int) -> bool:
    return est.asked >= limit or (est.asked >= MIN_ASKED and est.width <= CLOSE_ENOUGH)


VERDICTS = {
    "strong": "Knows this code",
    "partial": "Knows parts of this code",
    "weak": "Does not know this code yet",
    "unclear": "Too early to say",
}


def verdict(est: Estimate) -> str:
    """Read from the range and not the score, so a lucky or unlucky run cannot decide it."""
    if est.asked < MIN_ASKED:
        return "unclear"
    if est.low >= 0.55:
        return "strong"
    if est.high <= 0.50:
        return "weak"
    if est.width > 0.60:
        return "unclear"
    return "partial"

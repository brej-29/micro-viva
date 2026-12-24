"""How well does this person know this code, and how sure are we?

Each area of the codebase gets a latent understanding, theta. Areas share a common component, so
one strong answer about the parser says a little about the serialiser, but not much:

    overall     g ~ Normal(0, 1)
    per area    theta_a = g + d_a,   d_a ~ Normal(0, 0.8)
    knows it    s = sigmoid(1.4 * (theta_a - difficulty))

A person who knows the answer gives it. A person who does not either says so or guesses among the
k options, so P(right) = s + (1 - s)/k, and both a wrong answer and "not sure" carry the same
evidence, (1 - s). Admitting you do not know therefore never costs more than guessing wrong.

The posterior is computed exactly on a grid. No sampling, no fitting, no dependencies: with g
fixed the areas are independent, so it is a two-dimensional sum per area.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

SLOPE = 1.4
SPREAD = 0.8
GRID = [i * 0.25 for i in range(-14, 15)]          # -3.5 .. 3.5
AREA_GRID = [i * 0.25 for i in range(-10, 11)]     # -2.5 .. 2.5
NORMAL_80 = 1.2816


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x)) if x >= 0 else math.exp(x) / (1 + math.exp(x))


def knows(theta: float, difficulty: float) -> float:
    return sigmoid(SLOPE * (theta - difficulty))


@dataclass(frozen=True)
class Answer:
    area: str
    difficulty: float
    guess: float         # 1 / number of options
    correct: bool


@dataclass(frozen=True)
class Estimate:
    """Understanding on a 0-1 scale: the chance of *knowing* a typical question in this area."""

    mean: float
    low: float           # 80% credible interval
    high: float
    theta: float
    sd: float
    answers: int


def _likelihood(theta: float, a: Answer) -> float:
    s = knows(theta, a.difficulty)
    return s + (1 - s) * a.guess if a.correct else 1 - s


def _normal(xs: list[float], sd: float) -> list[float]:
    w = [math.exp(-0.5 * (x / sd) ** 2) for x in xs]
    total = sum(w)
    return [v / total for v in w]


_PRIOR_G, _PRIOR_D = _normal(GRID, 1.0), _normal(AREA_GRID, SPREAD)


class Posterior:
    """Joint posterior over the overall level and every area, given the answers so far."""

    def __init__(self, areas: Iterable[str], answers: Iterable[Answer]) -> None:
        self.answers = list(answers)
        self.areas = sorted({*areas, *(a.area for a in self.answers)})
        by_area: dict[str, list[Answer]] = {a: [] for a in self.areas}
        for a in self.answers:
            by_area[a.area].append(a)
        self.counts = {a: len(v) for a, v in by_area.items()}
        # joint[area][i][j]: weight of (g_i, d_j) from this area's answers alone
        joint: dict[str, list[list[float]]] = {}
        evidence: dict[str, list[float]] = {}
        for area, given in by_area.items():
            rows = []
            for g in GRID:
                row = []
                for d, prior in zip(AREA_GRID, _PRIOR_D):
                    w = prior
                    for a in given:
                        w *= _likelihood(g + d, a)
                    row.append(w)
                rows.append(row)
            joint[area] = rows
            evidence[area] = [sum(r) for r in rows]
        g_weights = list(_PRIOR_G)
        for area in self.areas:
            g_weights = [w * e for w, e in zip(g_weights, evidence[area])]
        total = sum(g_weights)
        self.g = [w / total for w in g_weights]
        self._marginal: dict[str, dict[float, float]] = {}
        for area in self.areas:
            dist: dict[float, float] = {}
            for i, g in enumerate(GRID):
                scale = self.g[i] / evidence[area][i]
                for j, d in enumerate(AREA_GRID):
                    dist[g + d] = dist.get(g + d, 0.0) + scale * joint[area][i][j]
            self._marginal[area] = dist

    def theta(self, area: str | None = None) -> tuple[float, float]:
        dist = self._marginal[area] if area else dict(zip(GRID, self.g))
        mean = sum(t * p for t, p in dist.items())
        return mean, math.sqrt(sum(p * (t - mean) ** 2 for t, p in dist.items()))

    def estimate(self, area: str | None = None, difficulties: list[float] | None = None
                 ) -> Estimate:
        """Expected share of the given questions this person knows, with an 80% interval.

        `difficulties` should be every question available for the area, so that the number means
        "how much of what could be asked here do they know", whichever ones were actually asked.
        """
        dist = self._marginal[area] if area else dict(zip(GRID, self.g))
        levels = difficulties or [0.0]
        share = {t: sum(knows(t, b) for b in levels) / len(levels) for t in dist}
        mean = sum(p * share[t] for t, p in dist.items())
        # `share` rises with theta, so quantiles of theta are quantiles of share.
        low = high = None
        seen = 0.0
        for t in sorted(dist):
            seen += dist[t]
            if low is None and seen >= 0.10:
                low = share[t]
            if high is None and seen >= 0.90:
                high = share[t]
        theta, sd = self.theta(area)
        count = self.counts[area] if area else len(self.answers)
        return Estimate(mean, low if low is not None else 0.0, high if high is not None else 1.0,
                        theta, sd, count)

    def value_of(self, area: str, difficulty: float, guess: float) -> float:
        """Expected drop in this area's variance from asking one more question."""
        dist = self._marginal[area]
        a = Answer(area, difficulty, guess, True)
        right = {t: p * _likelihood(t, a) for t, p in dist.items()}
        p_right = sum(right.values())
        before = self.theta(area)[1] ** 2
        after = 0.0
        for weights, mass in ((right, p_right),
                              ({t: dist[t] - w for t, w in right.items()}, 1 - p_right)):
            if mass > 1e-9:
                mean = sum(t * w for t, w in weights.items()) / mass
                after += sum(w * (t - mean) ** 2 for t, w in weights.items())
        return before - after


def overall(posterior: Posterior, bank: Mapping[str, list[float]], weights: Mapping[str, float]
            ) -> float:
    """One number for the codebase: areas averaged by how much rests on each."""
    total = sum(weights.get(a, 0) for a in bank) or 1.0
    return sum(weights.get(a, 0) * posterior.estimate(a, d).mean for a, d in bank.items()) / total

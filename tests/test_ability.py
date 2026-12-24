import math

import pytest

from microviva.ability import Answer, Posterior


def answers(area, *outcomes, difficulty=0.0):
    return [Answer(area, difficulty, 0.25, o) for o in outcomes]


def test_nothing_known_means_a_wide_interval():
    e = Posterior(["a"], []).estimate("a")
    assert e.answers == 0 and e.high - e.low > 0.6 and e.mean == pytest.approx(0.5, abs=0.01)


def test_right_raises_wrong_lowers_and_both_narrow():
    prior = Posterior(["a"], []).estimate("a")
    good = Posterior(["a"], answers("a", *[True] * 6)).estimate("a")
    bad = Posterior(["a"], answers("a", *[False] * 6)).estimate("a")
    assert bad.mean < prior.mean < good.mean
    assert bad.sd < prior.sd and good.sd < prior.sd


def test_a_wrong_answer_says_more_than_a_right_one():
    """A right answer may be a guess. A wrong one cannot be."""
    base = Posterior(["a"], []).theta("a")[0]
    up = Posterior(["a"], answers("a", True)).theta("a")[0] - base
    down = base - Posterior(["a"], answers("a", False)).theta("a")[0]
    assert down > up > 0


def test_areas_share_some_evidence_but_not_all():
    p = Posterior(["a", "b"], answers("a", *[True] * 6))
    assert p.theta("a")[0] > p.theta("b")[0] > 0


def test_posterior_is_normalised_and_order_free():
    given = [*answers("a", True, False), *answers("b", True)]
    p, q = Posterior(["a", "b"], given), Posterior(["b", "a"], given[::-1])
    assert math.isclose(sum(p.g), 1) and p.theta("a") == pytest.approx(q.theta("a"))


def test_best_question_is_near_the_persons_level():
    p = Posterior(["a"], answers("a", *[True] * 8))
    assert p.value_of("a", 1.0, 0.25) > p.value_of("a", -2.0, 0.25) > 0

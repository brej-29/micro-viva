import itertools
import random

import pytest

from microviva import measure
from microviva.measure import Answered, estimate, verdict

POOL = [0.8, 0.5, 0.4, -0.5, -0.8, 0.2]


def answers(right, wrong, difficulty=0.3, guess=0.2):
    return [Answered(difficulty, guess, True)] * right + [
        Answered(difficulty, guess, False)
    ] * wrong


def test_more_right_answers_raise_the_whole_range():
    results = [estimate(answers(n, 10 - n), POOL) for n in range(11)]
    for a, b in itertools.pairwise(results):
        assert a.score < b.score and a.low < b.low and a.high < b.high
    assert all(0 <= r.low <= r.score <= r.high <= 1 for r in results)


def test_more_questions_narrow_the_range():
    assert estimate(answers(12, 3), POOL).width < estimate(answers(4, 1), POOL).width


def test_nothing_asked_means_nothing_known():
    est = estimate([], POOL)
    assert est.width > 0.6 and verdict(est) == "unclear"


def test_a_likely_guess_counts_for_less():
    lucky = estimate([Answered(0, 0.5, True)] * 8, POOL)
    earned = estimate([Answered(0, 0.05, True)] * 8, POOL)
    assert lucky.score < earned.score


def test_admitting_ignorance_costs_the_same_as_a_wrong_guess():
    """ "I don't know" is recorded as wrong. The guess rate cancels out for wrong answers."""
    a = estimate([Answered(0, 0.25, False)] * 5, POOL)
    b = estimate([Answered(0, 0.0, False)] * 5, POOL)
    assert a.score == pytest.approx(b.score)


@pytest.mark.parametrize(
    ("right", "wrong", "expected"),
    [(10, 0, "strong"), (0, 10, "weak"), (6, 4, "partial"), (5, 0, "unclear")],
)
def test_verdicts(right, wrong, expected):
    assert verdict(estimate(answers(right, wrong), POOL)) == expected


def test_choose_never_repeats_or_gives_away(pool):
    rng = random.Random(1)
    asked = []
    while (item := measure.choose(pool, asked, 0.0, rng)) and len(asked) < 20:
        assert not any(a.reveals(item) for a in asked)
        asked.append(item)
    assert len({i.id for i in asked}) == len(asked) == 20
    assert len({i.area for i in asked[:10]}) >= 4
    assert len({i.kind for i in asked[:10]}) >= 4


def test_choose_adapts(pool):
    def hardness(ability):
        return sum(
            measure.choose(pool, [], ability, random.Random(s)).difficulty for s in range(40)
        )

    assert hardness(2.5) > hardness(-2.5)


def test_guessers_never_pass(pool):
    rng = random.Random(3)
    for _ in range(60):
        asked, got = [], []
        est = estimate([], [i.difficulty for i in pool])
        while not measure.finished(est, 10):
            item = measure.choose(pool, asked, est.ability, rng)
            asked.append(item)
            got.append(Answered(item.difficulty, item.guess, rng.random() < item.guess))
            est = estimate(got, [i.difficulty for i in pool])
        assert verdict(est) != "strong"

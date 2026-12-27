import pytest

from microviva import rules as r
from microviva.text import similar


@pytest.mark.parametrize(
    ("said", "quotes", "missing", "expected"),
    [
        ("supported", 1, [], r.BACKED),
        ("supported", 0, [], r.ABSENT),  # no real quote, no credit
        ("supported", 2, ["34%"], r.PARTLY),
        ("contradicted", 1, [], r.CONFLICT),
        ("contradicted", 0, [], r.ABSENT),  # nor any accusation
        ("partly", 1, [], r.PARTLY),
        ("absent", 3, [], r.ABSENT),
    ],
)
def test_verdict(said, quotes, missing, expected):
    assert r.verdict(said, quotes, missing) == expected


def q(text, angle="evidence", claim=None, hard=2):
    return {"text": text, "angle": angle, "claim": claim, "hard": hard}


def test_the_weakest_claim_is_asked_about_first():
    claims = [{"verdict": r.BACKED, "weight": 3}, {"verdict": r.CONFLICT, "weight": 3}]
    qs = [q("How was the total counted?", claim=0), q("Where is the 62% from?", claim=1)]
    assert r.choose(qs, claims, 1, similar) == [1]


def test_one_bad_claim_cannot_fill_the_list():
    claims = [{"verdict": r.CONFLICT, "weight": 3}]
    same = ["Where is 62% from?", "Who measured the drop?", "Which weeks did you use?"]
    qs = [q(t, claim=0) for t in same] + [q("What if the supplier folds?", "risk")]
    assert 3 in r.choose(qs, claims, 2, similar)


def test_the_same_question_is_not_asked_twice():
    qs = [q("Where does the 62% come from?"), q("Where did that 62% figure come from?")]
    assert len(r.choose(qs, [], 5, similar)) == 1


@pytest.mark.parametrize(
    ("states", "evidence", "mistakes", "expected"),
    [
        ([r.COVERED, r.COVERED], [True, True], 0, r.STRONG),
        ([r.COVERED, r.OWNED], [True, False], 0, r.STRONG),  # honest about a real gap
        ([r.OWNED, r.OWNED], [True, True], 0, r.SHAKY),  # the files did hold the answer
        ([r.COVERED, r.COVERED], [True, True], 1, r.SHAKY),
        ([r.COVERED, r.MISSED], [True, True], 0, r.SHAKY),
        ([r.HINTED, r.HINTED], [True, True], 1, r.STUCK),
        ([r.MISSED, r.MISSED], [True, False], 0, r.STUCK),
        ([], [], 0, r.STUCK),
    ],
)
def test_outcome(states, evidence, mistakes, expected):
    assert r.outcome(states, evidence, mistakes) == expected


def test_a_follow_up_adds_to_the_first_answer():
    assert r.best_of([[r.COVERED, r.MISSED], [r.MISSED, r.HINTED]], 2) == [r.COVERED, r.HINTED]


def test_one_follow_up_at_most_and_none_after_giving_up():
    assert r.follow_up(r.SHAKY, 1, gave_up=False)
    assert not r.follow_up(r.SHAKY, 2, gave_up=False)
    assert not r.follow_up(r.STUCK, 1, gave_up=True)
    assert not r.follow_up(r.STRONG, 1, gave_up=False)

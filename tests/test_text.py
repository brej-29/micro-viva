import pytest

from microviva.numbers import compare, numbers
from microviva.reading import Passage
from microviva.text import Search, locate, sentences, similar


def p(*texts):
    return [Passage("f", str(i), t) for i, t in enumerate(texts)]


def test_sentences_survive_abbreviations_and_decimals():
    assert sentences("Dr. Rao saw 3.5 hours. Then, e.g. Monday, it fell. Why?") == [
        "Dr. Rao saw 3.5 hours.",
        "Then, e.g. Monday, it fell.",
        "Why?",
    ]


@pytest.mark.parametrize(
    ("quote", "found"),
    [
        ("average reply took 9.4 hours", "average reply took 9.4 hours"),
        ("The Average  reply took", "The average reply took"),
        ("“the team’s target”", "the team's target"),
        ("average reply … the team's target is four", "the team's target is four."),
        ("The averge reply took 9.4 hours last quarter.", "The average reply took 9.4 hours last quarter."),
    ],
)  # fmt: skip
def test_a_quote_becomes_the_words_in_the_file(quote, found):
    files = p(
        "Unrelated.",
        "The average reply took 9.4 hours last quarter. But the team's target is four.",
    )
    at = locate(quote, files)
    assert at is not None
    assert (at.index, at.text) == (1, found)


@pytest.mark.parametrize(
    "quote",
    [
        "The average reply took 9.6 hours last quarter.",  # one digit away is another fact
        "Customers were delighted with the change.",
        "the",
        "",
    ],
)
def test_an_invented_quote_is_not_found(quote):
    assert locate(quote, p("The average reply took 9.4 hours last quarter.")) is None


def test_search_puts_the_right_passage_first():
    files = p("Parking is free.", "Complaints rose in week four.", "We saved 58 hours a week.")
    s = Search(files)
    assert s.top("how many hours were saved", 1) == [2]
    assert s.top("complaint numbers rising", 1) == [1]
    assert s.top("zebra", 3) == []


def test_similar():
    assert similar("Where does the 62% come from?", "Where did the 62% figure come from?") > 0.9
    assert similar("What does it cost?", "Who will run it?") < 0.5


TABLE = "\n".join(f"Week: {w}; Reply hours: {h}; Passed on: {s}%" for w, h, s in [
    ("Before", 9.4, 18), ("Week 1", 8.9, 17), ("Week 2", 7.6, 15), ("Week 3", 6.1, 13),
    ("Week 4", 5.5, 12), ("Week 5", 5.2, 11), ("Average", 5.8, 11)])  # fmt: skip


@pytest.mark.parametrize(
    ("claim", "evidence", "missing"),
    [
        ("up 34%", "rose by 31%", ["34%"]),
        ("up 31%", "rose by 31 per cent", []),
        ("about 1,200 people", "1,187 people", []),
        ("57.55%", "57.6 per cent", []),
        ("a rate of 3.1%", "a rate of 0.031", []),
        ("a rate of 0.031", "a rate of 3.1%", []),
        ("₹2 crore", "20,000,000 rupees", []),
        ("three offices", "3 offices", []),
        ("COVID-19 in 2021, see table 3", "nothing", []),
        ("it took 40 days", "it took 14 days", ["40"]),
    ],
)
def test_numbers_are_compared_as_values(claim, evidence, missing):
    assert compare(claim, evidence)[0] == missing


def test_a_figure_can_be_worked_out():
    missing, derived = compare("revenue grew 25%", "revenue was $4.0m, up from $3.2m")
    assert not missing
    assert derived == ["25%: worked out from $4.0m and $3.2m"]


def test_a_big_table_neither_proves_nor_disproves_a_figure():
    # Some pair of cells gives 62%. That is luck, so nothing may be said about it.
    assert compare("cut by 62%", TABLE) == ([], [])


def test_a_figure_elsewhere_in_the_passage_counts_but_is_never_worked_out_from():
    assert compare("58 hours", "It saved time.", "It saved time: 58 hours.") == ([], [])
    assert compare("116 hours", "It saved time.", "58 hours, then 58 hours.") == (["116"], [])


def test_numbers_know_their_kind():
    assert [(n.value, n.kind) for n in numbers("£1.5m in 2024, or 12%")] == [
        (1.5e6, "money"),
        (2024, "year"),
        (12, "percent"),
    ]

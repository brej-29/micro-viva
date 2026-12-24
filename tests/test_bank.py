"""Properties every question must have, checked on a real bank."""

import random

import pytest

from microviva import bank
from microviva.bank import NOTHING_FAILS, Option


def test_every_kind_is_represented(demo):
    assert {i.kind for i in demo[1].items} == {"predict", "trace", "break", "connect"}


def test_one_right_answer_and_no_duplicates(demo):
    for item in demo[1].items:
        assert sum(o.correct for o in item.options) == 1, item.id
        texts = [o.text for o in item.options]
        assert len(set(texts)) == len(texts) >= 3, item.id
        assert all(o.why for o in item.options)
    ids = [i.id for i in demo[1].items]
    assert len(set(ids)) == len(ids)


def test_predictions_hold_when_the_call_is_typed_in(demo, monkeypatch):
    """The key must follow from what is on the screen, by a route that shares no code."""
    project, made = demo
    monkeypatch.syspath_prepend(str(project.root))
    checked = 0
    for item in made.items:
        if item.kind != "predict" or item.receiver or "self" in item.call:
            continue
        module = __import__(item.function.split("::")[0][:-3].replace("/", "."), fromlist=["_"])
        try:
            got = repr(eval(item.call, vars(module)))
        except Exception as exc:
            got = f"raises {type(exc).__name__}"
        assert got == item.options[item.answer].text, item.id
        checked += 1
    assert checked >= 5


def test_wrong_connect_options_really_have_no_path(demo):
    project, made = demo
    for item in made.items:
        if item.kind == "connect":
            for o in item.options:
                name, path = o.text.split("  (")
                reached = item.function in project.static_reach(f"{path[:-1]}::{name}")
                assert reached or not o.correct


def test_demo_has_a_gap_to_show(demo):
    assert demo[1].gaps


def test_break_questions_always_offer_no_test_fails(demo):
    broken = [i for i in demo[1].items if i.kind == "break"]
    assert broken and all(i.options[-1].text == NOTHING_FAILS for i in broken)


def test_ledger_leaves_guessers_at_chance():
    """Wrong answers that are all near copies of the truth, which is what mutation produces."""
    features = {bank.longness: 1.0, bank.centrality: 1.0}
    ledger, naive = bank.Ledger(features), bank.Ledger(features)
    trials = 200
    lead: dict = {}
    for n in range(trials):
        rng = random.Random(n)
        key = "".join(rng.choices("abcdef", k=8))
        near = {key[:i] + c + key[i + drop:]
                for i in range(8) for drop in (0, 1) for c in ("", "z")}
        far = {w[:3] + "yy" + w[5:] for w in near}
        pool = [Option(w, False, "x") for w in (*sorted(near - {key})[:7], *sorted(far)[:5])]
        ledger.settle(ledger.propose(key, pool, rng))
        for account, won in naive._winnings([key, *(o.text for o in pool[:3])]).items():
            lead[account] = lead.get(account, 0) + won
    assert max(lead.values()) / trials > 0.15                      # the leak is real
    assert max(map(abs, ledger.ahead.values())) / trials < 0.05    # and closed


def test_ledger_needs_enough_options():
    with pytest.raises(ValueError):
        bank.Ledger({bank.longness: 1.0}).propose("a", [Option("b", False, "")], random.Random(0))

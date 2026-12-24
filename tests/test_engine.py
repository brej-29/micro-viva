"""Running somebody else's code: what is believed, what is refused, and what must not happen."""

import sys
from pathlib import Path

import iniconfig
import pytest

from microviva import bank, engine, source
from microviva.engine import EngineError

UNSTEADY = """
import itertools, random, time

_ids = itertools.count()

def double(x):
    if x > 100:
        return 0
    return x * 2

def order(names):
    return list({n for n in names})

def now(x):
    return time.time() + x

def pick(xs):
    return random.choice(xs)

def ident(x):
    return x + next(_ids)
"""
UNSTEADY_TESTS = """
from m import double, ident, now, order, pick

def test_all():
    assert double(4) == 8
    assert double(101) == 0
    assert len(order(["a", "b", "c", "d", "e", "f"])) == 6
    assert now(1) > 0
    assert pick(list(range(1000))) >= 0
    assert ident(1) >= 1
"""


def run(root, mode="record", **kw):
    return engine.Engine(source.load(root), sys.executable, **kw)


def test_only_reproducible_results_become_answers(examine):
    _, made = examine({"m.py": UNSTEADY, "test_m.py": UNSTEADY_TESTS})
    predicted = {i.function for i in made.items if i.kind == "predict"}
    assert not predicted & {"m.py::order", "m.py::now", "m.py::pick", "m.py::ident"}
    assert made.stats["calls_confirmed"] == 2


def test_record_sees_tests_callers_and_calls(write):
    root = write({"m.py": "def a(x): return b(x) + 1\ndef b(x): return x * 2\n",
                  "test_m.py": "from m import a\ndef test_a():\n    assert a(2) == 5\n"})
    with run(root) as eng:
        seen = eng.record()
    assert seen["tests"]["m.py::b"] == ["test_m.py::test_a"]
    assert seen["callers"]["m.py::b"] == {"m.py::a": ["m.py::a", "m.py::b"]}
    assert seen["calls"]["m.py::b"][0]["outcome"] == "4"


def test_check_runs_the_edit_without_touching_the_file(write):
    text = "def a(x):\n    return x + 1\n"
    root = write({"m.py": text,
                  "test_m.py": "from m import a\ndef test_a():\n    assert a(2) == 3\n"})
    from microviva import mutate
    project = source.load(root)
    mutant = next(m for m in mutate.for_functions(list(project.functions.values()), text)
                  ["m.py::a"] if m.summary == "`+` became `-`")
    with engine.Engine(project, sys.executable) as eng:
        eng.record()
        assert eng.check(None, ["test_m.py::test_a"], 30) == {"test_m.py::test_a": "passed"}
        assert eng.check(mutant, ["test_m.py::test_a"], 30) == {"test_m.py::test_a": "failed"}
    assert (root / "m.py").read_text() == text


def test_an_edited_function_cannot_delete_files(examine, tmp_path):
    """The edit `path if clean else keep` -> the wrong branch must not reach the disk."""
    keep = tmp_path / "precious.txt"
    examine({
        "m.py": ("import os\ndef tidy(path, really):\n    if really:\n        os.remove(path)\n"
                 "        return 'gone'\n    return 'kept'\n"),
        "test_m.py": ("from m import tidy\ndef test_tidy():\n"
                      f"    open({str(keep)!r}, 'w').close()\n"
                      f"    assert tidy({str(keep)!r}, False) == 'kept'\n")})
    assert keep.exists()


def test_endless_loops_are_abandoned(examine):
    _, made = examine({
        "m.py": ("def count(n):\n    i = 0\n    while i < n:\n        i += 1\n"
                 "    return i\n"),
        "test_m.py": "from m import count\ndef test_count():\n    assert count(5) == 5\n"})
    assert made.stats["calls_confirmed"] == 1   # `i += 1` removed never returns


@pytest.mark.parametrize("files,message", [
    ({"m.py": "def a(): return 1\n"}, "No passing tests"),
    ({"m.py": "def a(): return 1\n", "test_m.py": "def test_x(): pass\n"}, "never ran any"),
])
def test_unusable_projects_get_an_explanation(write, files, message):
    with run(write(files)) as eng, pytest.raises(EngineError, match=message):
        eng.record()


def test_missing_interpreter(tmp_path):
    with pytest.raises(EngineError, match="No Python"):
        engine.find_python(tmp_path, "/no/such/python")


def test_gap_is_found_with_a_witness(examine):
    _, made = examine({
        "m.py": "def grade(x):\n    if x >= 50:\n        return 'pass'\n    return 'fail'\n",
        "test_m.py": ("from m import grade\ndef test_grade():\n    assert grade(90) == 'pass'\n"
                      "    assert grade(10) == 'fail'\n    grade(50)\n")})
    gap = next(g for g in made.gaps if g.after.strip() == "if x > 50:")
    assert (gap.call, gap.was, gap.now) == ("grade(50)", "'pass'", "'fail'")


def test_no_gap_is_claimed_for_code_that_runs_at_import(examine):
    """A test can depend on such a function without ever being seen to call it."""
    _, made = examine({
        "m.py": ("def make(n):\n    return n + 1\nLIMIT = make(3)\n"
                 "def small(x):\n    return x < LIMIT\n"),
        "test_m.py": ("from m import make, small\ndef test_small():\n    assert small(3)\n"
                      "def test_make():\n    make(1)\n")})
    assert "m.py::make" not in {g.function for g in made.gaps}


def test_nothing_is_claimed_if_the_edit_was_never_loaded(examine):
    """The project under test may be one that pytest has already imported for itself."""
    _, made = examine({
        "iniconfig/__init__.py": Path(iniconfig.__file__).read_text() + (
            "\ndef bump(x):\n    return x + 1\n"),
        **{f"iniconfig/{p.name}": p.read_text()
           for p in Path(iniconfig.__file__).parent.glob("*.py") if p.name != "__init__.py"},
        "test_m.py": ("from iniconfig import bump\ndef test_bump():\n"
                      "    assert bump(1) == 2\n    assert bump(5) == 6\n")})
    assert made.stats["calls_confirmed"] >= 2
    assert made.gaps == [] and not [i for i in made.items if i.kind == "break"]


def test_every_test_named_does_the_same_alone(examine):
    """`test_b` only passes after an edit because `test_a` filled a cache first."""
    _, made = examine({
        "m.py": ("CACHE = {}\ndef price(x):\n    return x + 1\n"
                 "def cached(x):\n    if x not in CACHE:\n        CACHE[x] = price(x)\n"
                 "    return CACHE[x]\n"),
        "test_m.py": ("from m import cached, price\ndef test_a():\n    assert cached(1) == 2\n"
                      "def test_b():\n    assert cached(1) == 2\n"
                      "def test_c():\n    assert price(5) == 6\n"
                      "def test_d():\n    pass\ndef test_e():\n    pass\n")})
    for item in made.items:
        if item.id.startswith("break:m.py::price"):
            assert "test_m.py :: test_b" not in [o.text for o in item.options if not o.correct]


def test_bank_survives_json(demo):
    _, made = demo
    assert bank.Bank.from_json(made.to_json()) == made

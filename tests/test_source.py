import subprocess

import pytest

from microviva import source


def only(text):
    return source.functions_in("m.py", text)[0]


def test_finds_functions_and_methods_but_not_tests(write):
    root = write({
        "shop/cart.py": "def a(): return 1\nclass C:\n    def b(self): return 2\n",
        "tests/helpers.py": "def no(): return 1\n",
        "shop/test_cart.py": "def test_no(): pass\n",
        "broken.py": "def (:\n",
    })
    assert set(source.load(root).functions) == {"shop/cart.py::a", "shop/cart.py::C.b"}


def test_last_definition_wins():
    fns = source.functions_in("m.py", "def f(): return 1\ndef f(): return 2\n")
    assert len(fns) == 1 and "2" in fns[0].source


@pytest.mark.parametrize("edited", [
    "def f(x):\n    # why\n    return x+1\n",
    'def f(x):\n    """Docs."""\n    return (x + 1)\n',
])
def test_fingerprint_ignores_formatting(edited):
    assert only("def f(x):\n    return x + 1\n").fingerprint == only(edited).fingerprint


def test_fingerprint_notices_logic():
    assert only("def f(x):\n    return x + 1\n").fingerprint \
        != only("def f(x):\n    return x - 1\n").fingerprint


def test_exits_skip_nested_functions():
    fn = only("def f(x):\n    def g():\n        return 0\n"
              "    if x:\n        raise E\n    return g\n")
    assert [first for first, _ in fn.exits] == [5, 6]


@pytest.mark.parametrize("text,replayable", [
    ("def f(): return 1", True), ("async def f(): return 1", False),
    ("def f():\n    yield 1", False), ("@app.route('/')\ndef f(): return 1", False),
    ("@staticmethod\ndef f(): return 1", True),
])
def test_replayable(text, replayable):
    assert only(text).replayable is replayable


REACH = """
class Money:
    def __init__(self, n): self.n = n
    def __add__(self, other): return Money(self.n + other.n)
    def __str__(self): return "x"
class Coin(Money): pass
def helper(): return 1
TABLE = {"h": helper}
def by_name(): return helper()
def by_operator(a, b): return a + b
def by_format(a): return f"{a}"
def by_table(k): return TABLE[k]()
def by_inherited_init(): return Coin(3)
def by_getattr(o, n): return getattr(o, n)()
def nothing(): return 1
"""


@pytest.mark.parametrize("start,reached", [
    ("by_name", "helper"), ("by_operator", "Money.__add__"), ("by_format", "Money.__str__"),
    ("by_table", "helper"), ("by_inherited_init", "Money.__init__"), ("by_getattr", "helper"),
])
def test_static_reach_sees_calls_that_syntax_hides(write, start, reached):
    project = source.load(write({"m.py": REACH}))
    assert f"m.py::{reached}" in project.static_reach(f"m.py::{start}")
    assert project.static_reach("m.py::nothing") == {"m.py::nothing"}


def test_context_shows_constants_and_unambiguous_helpers(write):
    project = source.load(write({
        "a.py": "LIMIT = 3\ndef helper(): return 1\ndef f(): return helper() + LIMIT\n"}))
    context = project.context("a.py::f")
    assert context["constants"] == [{"path": "a.py", "source": "LIMIT = 3"}]
    assert [h["name"] for h in context["helpers"]] == ["helper"]


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


def test_changed_since_covers_commits_edits_and_new_files(write):
    root = write({"m.py": "def a():\n    return 1\n\n\ndef b():\n    return 2\n"})
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "one")
    write({"m.py": "def a():\n    return 1\n\n\ndef b():\n    return 3\n",
           "new.py": "def c():\n    return 4\n"})
    project = source.load(root)
    assert source.touched(project, source.changed_since(root, "HEAD")) == {"m.py::b", "new.py::c"}
    with pytest.raises(ValueError):
        source.changed_since(root, "no-such-branch")

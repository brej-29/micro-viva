"""The code that runs inside other people's interpreters."""

import dataclasses
import enum
import subprocess
import sys
from pathlib import Path

import pytest

import microviva

PAYLOAD = Path(microviva.__file__).parent / "payload"
sys.path.insert(0, str(PAYLOAD))
from mv_replay import nearby  # noqa: E402
from mv_show import Unshowable, show  # noqa: E402

ROOT = str(Path(__file__).parent)


@dataclasses.dataclass
class Point:
    x: int
    tags: set


class Colour(enum.Enum):
    RED = 1


@pytest.mark.parametrize("value,text", [
    ([1, (2,), {"a": None}], "[1, (2,), {'a': None}]"),
    ({3, 1, 2}, "{1, 2, 3}"), (set(), "set()"), (frozenset({1}), "frozenset({1})"),
    (Point(1, {"b"}), "Point(x=1, tags={'b'})"), (Colour.RED, "Colour.RED"), (int, "int"),
])
def test_show(value, text):
    assert show(value, ROOT) == text


LOOP: list = []
LOOP.append(LOOP)


@pytest.mark.parametrize("value", [object(), lambda: 1, float("nan"), "x" * 500, LOOP, iter([])])
def test_refuses_what_it_cannot_show_in_full(value):
    with pytest.raises(Unshowable):
        show(value, ROOT)


def test_nearby_changes_one_argument_at_a_time():
    values = {"a": 5, "b": "xy", "c": None}
    for new in nearby(values):
        assert sum(new[k] != values[k] for k in values) == 1


GUARDED = """
import os, sys
sys.path.insert(0, {payload!r})
import mv_guard
mv_guard.install({scratch!r})
try:
    {action}
except mv_guard.Blocked:
    print("blocked")
else:
    print("allowed")
"""


@pytest.mark.parametrize("action,expected", [
    ("open({outside!r}, 'w')", "blocked"),
    ("open({outside!r}, 'a')", "blocked"),
    ("os.open({outside!r}, os.O_RDWR)", "blocked"),
    ("os.remove({outside!r})", "blocked"),
    ("os.rename({outside!r}, {inside!r})", "blocked"),
    ("__import__('shutil').rmtree({parent!r})", "blocked"),
    ("os.system('true')", "blocked"),
    ("__import__('subprocess').run(['true'])", "blocked"),
    ("__import__('socket').create_connection(('example.com', 80))", "blocked"),
    ("open({outside!r}).read()", "allowed"),
    ("open({inside!r}, 'w').close()", "allowed"),
])
def test_guard(tmp_path, action, expected):
    scratch, precious = tmp_path / "scratch", tmp_path / "home"
    scratch.mkdir()
    precious.mkdir()
    file = precious / "file.txt"
    file.write_text("keep me")
    code = GUARDED.format(payload=str(PAYLOAD), scratch=str(scratch), action=action.format(
        outside=str(file), inside=str(scratch / "ok"), parent=str(precious)))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.stdout.strip() == expected, out.stderr
    assert file.read_text() == "keep me"

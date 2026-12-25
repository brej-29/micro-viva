"""Turning a code map into questions whose answers are facts about the code.

Six kinds. Each one computes its answer from the source, so marking is a comparison and never a
judgement:

    altered_line   one line of your function was changed: which one?
    missing_line   which of these four lines belongs here?
    who_calls      which of these functions calls `f`?
    name_it        here is a function with its name hidden: which is it?
    where_defined  which file defines `f`?
    who_imports    which file uses this package?
"""

from __future__ import annotations

import random
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from . import languages, mutate
from .codemap import CodeMap, Unit

KINDS = ("altered_line", "missing_line", "who_calls", "name_it", "where_defined", "who_imports")

MIN_LINES, MAX_LINES = 5, 45
MIN_QUESTIONS = 6  # fewer than this and there is nothing worth measuring
MIN_FUNCTIONS = 4
MAX_UNITS = 70  # enough for any sitting; keeps a huge repository quick to prepare

# Starting difficulty for each kind, in logits. These are informed guesses, not calibrated
# values. docs/measurement.md says what that means for the score.
BASE_DIFFICULTY = {
    "altered_line": 0.6,
    "missing_line": 0.4,
    "who_calls": 0.2,
    "who_imports": -0.3,
    "where_defined": -0.5,
    "name_it": -0.8,
}


@dataclass
class Item:
    id: str
    kind: str
    prompt: str
    area: str
    path: str  # where the subject of the question lives
    start: int
    end: int
    subject: str  # the function or package the question is about
    difficulty: float
    guess: float  # chance of being right without knowing anything
    answer: int  # index into `choices`, or a line number for altered_line
    explanation: str
    language: str = ""
    code: list[str] | None = None  # what to show, indentation trimmed
    code_start: int = 1
    selectable: list[int] = field(default_factory=list)  # altered_line: clickable line numbers
    blank: int | None = None  # missing_line: the hidden line number
    choices: list[str] = field(default_factory=list)
    original_line: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Item:
        return cls(**data)

    def reveals(self, other: Item) -> bool:
        """Would having seen this item give away, or repeat, the other one?"""
        if self.subject == other.subject and self.path == other.path:
            return True
        both_show_code = self.code is not None and other.code is not None
        return (
            both_show_code
            and self.path == other.path
            and self.start <= other.end
            and other.start <= self.end
        )


class NotEnoughCode(ValueError):
    pass


def generate(code: CodeMap, seed: int | None = None) -> list[Item]:
    """Every question this code can support, or NotEnoughCode with a reason."""
    rng = random.Random(seed if seed is not None else int(code.source.digest[:12], 16))
    subjects = _pick_units(code)
    items: list[Item] = []
    for unit in subjects:
        available = [e for e in mutate.edits(code, unit) if _is_code_line(code, unit, e.line)]
        items += filter(None, [
            _altered_line(code, unit, available, rng),
            _missing_line(code, unit, available, rng),
            _name_it(code, unit, rng),
            _who_calls(code, unit, rng),
            _where_defined(code, unit, rng),
        ])  # fmt: skip
    if code.source.changed is None:
        items += _who_imports(code, rng)
    functions = len({(i.path, i.start) for i in items})
    if len(items) < MIN_QUESTIONS or functions < MIN_FUNCTIONS:
        what = "change" if code.source.changed is not None else "code"
        raise NotEnoughCode(
            f"There is not enough here to examine. This {what} supports {len(items)} "
            f"question{'' if len(items) == 1 else 's'} about {functions} "
            f"function{'' if functions == 1 else 's'}, and a score from that would not mean "
            f"anything. It needs at least {MIN_QUESTIONS} questions about {MIN_FUNCTIONS} "
            "functions."
        )
    for n, item in enumerate(items):
        item.id = f"q{n:03d}"
    return items


def _pick_units(code: CodeMap) -> list[Unit]:
    """The functions most worth asking about, spread across the project's areas."""
    changed = code.source.changed
    by_area: dict[str, list[Unit]] = defaultdict(list)
    for u in code.units:
        if changed is not None:
            touched = changed.get(u.path, set())
            if not any(u.start <= n <= u.end for n in touched):
                continue
        by_area[code.area(u)].append(u)
    for units in by_area.values():
        units.sort(key=lambda u: (-_interest(code, u), u.path, u.start))
    picked: list[Unit] = []
    queues = [by_area[a] for a in sorted(by_area)]
    while queues and len(picked) < MAX_UNITS:
        for q in queues:
            if q and len(picked) < MAX_UNITS:
                picked.append(q.pop(0))
        queues = [q for q in queues if q]
    return picked


def _interest(code: CodeMap, u: Unit) -> float:
    if u.lines > MAX_LINES:
        return 0.0  # still usable for who_calls and where_defined
    return u.branches + 2 * min(5, len(code.callers.get(u.name, []))) + min(u.lines, 30) / 10


# ------------------------------------------------------------------------------- helpers

_FILLER = re.compile(r"^[\s(){}\[\];,:]*$|^\s*(else|try|finally|do|end|return)\s*[:{]?\s*;?$")


def _is_code_line(code: CodeMap, unit: Unit, line: int) -> bool:
    row = code.code(unit)[line - unit.start]
    return not _FILLER.match(row) and len(row) <= 200


def _dedent(rows: list[str]) -> list[str]:
    rows = [r.expandtabs(4).rstrip() for r in rows]
    # The first row may start mid-line, so its own indentation is still the margin.
    margin = min((len(r) - len(r.lstrip()) for r in rows if r.strip()), default=0)
    return [r[margin:] for r in rows]


def _shows_well(unit: Unit) -> bool:
    return MIN_LINES <= unit.lines <= MAX_LINES


def _shuffled(correct: str, wrong: list[str], rng: random.Random) -> tuple[list[str], int]:
    choices = [correct, *wrong]
    rng.shuffle(choices)
    return choices, choices.index(correct)


def _item(project: CodeMap, unit: Unit, kind: str, **kw: Any) -> Item:
    return Item(
        id="",
        kind=kind,
        area=project.area(unit),
        path=unit.path,
        start=unit.start,
        end=unit.end,
        subject=kw.pop("subject", unit.qualname),
        language=unit.language,
        **kw,
    )


def _is_name_worth_asking(unit: Unit) -> bool:
    n = unit.name
    return len(n) >= 4 and not (n.startswith("__") and n.endswith("__")) and n not in (
        "main", "constructor", "init", "render", "setup", "wrapper", "inner", "func", "decorator",
        "callback", "handler", "helper",
    )  # fmt: skip


# ----------------------------------------------------------------------------- questions


def _altered_line(
    code: CodeMap, unit: Unit, edits: list[mutate.Edit], rng: random.Random
) -> Item | None:
    if not _shows_well(unit):
        return None
    lines = sorted({e.line for e in edits})
    # Someone who knows how this works will only consider lines that could have been edited, so
    # the guess rate is set from those and not from the length of the function.
    if len(lines) < 3:
        return None
    pool = edits[:]
    rng.shuffle(pool)
    for edit in pool[:12]:
        if not mutate.still_parses(code, unit, edit):
            continue
        changed = mutate.apply(code.source.files[unit.path], edit).split("\n")
        shown = changed[unit.start - 1 : unit.end]
        original = code.code(unit)
        if len(shown) != len(original):
            continue
        selectable = [n for n in range(unit.start, unit.end + 1) if _is_code_line(code, unit, n)]
        before = original[edit.line - unit.start].strip()
        after = shown[edit.line - unit.start].strip()
        return _item(
            code,
            unit,
            "altered_line",
            prompt="One line of this function has been changed. Which one?",
            difficulty=BASE_DIFFICULTY["altered_line"]
            + 0.8 * (edit.subtlety - 0.5)
            + 0.025 * (unit.lines - 15),
            guess=1 / len(lines),
            answer=edit.line,
            code=_dedent(shown),
            code_start=unit.start,
            selectable=selectable,
            original_line=before,
            explanation=f"Line {edit.line} reads `{before}` in your code. "
            f"It was shown as `{after}`.",
        )
    return None


def _missing_line(
    code: CodeMap, unit: Unit, edits: list[mutate.Edit], rng: random.Random
) -> Item | None:
    if not _shows_well(unit):
        return None
    by_line: dict[int, list[mutate.Edit]] = defaultdict(list)
    for e in edits:
        by_line[e.line].append(e)
    lines = [n for n in by_line if n != unit.start]
    rng.shuffle(lines)
    rows = code.code(unit)
    for n in lines[:8]:
        truth = rows[n - unit.start].strip()
        if sum(1 for r in rows if r.strip() == truth) > 1:
            continue
        wrong = _balanced_options(code, unit, by_line[n], rng)
        if wrong is None or len({truth, *wrong}) != 4:
            continue
        shown = _dedent(rows)
        shown[n - unit.start] = ""
        choices, answer = _shuffled(truth, wrong, rng)
        return _item(
            code,
            unit,
            "missing_line",
            prompt=f"Line {n} is missing. Which of these is the line in your code?",
            difficulty=BASE_DIFFICULTY["missing_line"] + 0.02 * (unit.lines - 15),
            guess=0.25,
            answer=answer,
            code=shown,
            code_start=unit.start,
            blank=n,
            choices=choices,
            original_line=truth,
            explanation=f"Line {n} of {unit.path} is `{truth}`.",
        )
    return None


def _balanced_options(
    code: CodeMap, unit: Unit, edits: list[mutate.Edit], rng: random.Random
) -> list[str] | None:
    """Three wrong versions of a line that do not give the right one away by comparison.

    If every wrong option were the true line with one edit, the true line would be the one most
    like the others, and anyone could pick it without reading the code. So the four options are
    either one operator taking four values, or two independent edits in every combination.
    Either way each option differs from the rest in exactly the same pattern.
    """
    source = code.source.files[unit.path]
    line = edits[0].line

    def row(*chosen: mutate.Edit) -> str | None:
        text = source
        for e in sorted(chosen, key=lambda e: -e.start_byte):
            if not mutate.still_parses(code, unit, e):
                return None
            text = mutate.apply(text, e)
        return text.split("\n")[line - 1].strip()

    sites: dict[int, list[mutate.Edit]] = defaultdict(list)
    for e in edits:
        sites[e.start_byte].append(e)

    pairs = [
        (a, b)
        for x, first in sites.items()
        for y, second in sites.items()
        if x < y
        for a in first
        for b in second
        if a.end_byte <= b.start_byte
    ]
    rng.shuffle(pairs)
    for a, b in pairs[:4]:
        options = [row(a), row(b), row(a, b)]
        if all(options):
            return [o for o in options if o]
    for same_site in sites.values():
        if len(same_site) >= 3:
            options = [row(e) for e in same_site[:3]]
            if all(options):
                return [o for o in options if o]
    return None


def _without_comments(code: CodeMap, unit: Unit) -> list[str]:
    """The unit's rows with comments and docstrings blanked. Those often say the name outright."""
    rows = [r.encode("utf-8") for r in code.code(unit)]
    for node in languages.walk(code.tree(unit.path).root_node):
        first, last = node.start_point[0], node.end_point[0]
        if last < unit.start - 1 or first > unit.end - 1:
            continue
        docstring = (
            node.type == "string"
            and node.parent is not None
            and node.parent.type == "expression_statement"
        )
        if "comment" not in node.type and not docstring:
            continue
        for row in range(max(first, unit.start - 1), min(last, unit.end - 1) + 1):
            at = row - (unit.start - 1)
            left = node.start_point[1] if row == first else 0
            right = node.end_point[1] if row == last else len(rows[at])
            rows[at] = rows[at][:left] + b" " * (right - left) + rows[at][right:]
    return [r.decode("utf-8", "replace").rstrip() for r in rows]


_WORD = re.compile(r"[A-Z]?[a-z]{3,}|[A-Z]{3,}")


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text)}


def _name_it(code: CodeMap, unit: Unit, rng: random.Random) -> Item | None:
    if not _shows_well(unit) or not _is_name_worth_asking(unit):
        return None
    if len(code.defined[unit.name]) != 1:
        return None
    body = "\n".join(_without_comments(code, unit))
    mask = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(unit.name)}(?![A-Za-z0-9_])")
    body = mask.sub("▒▒▒▒▒▒", body)
    said = _words(body)
    # A wrong name is tempting when the body talks about the same things. One that appears in
    # the body as it stands is ruled out at a glance, so it is no use.
    mentioned = set(re.findall(r"[A-Za-z_$][\w$]*", body))
    pull = {
        u.name: len(_words(u.name) & said) + (0.5 if u.path == unit.path else 0.0)
        for u in code.units
        if u.name != unit.name
        and u.name not in mentioned
        and _is_name_worth_asking(u)
        and not u.overlaps(unit)
    }
    if len(pull) < 3:
        return None
    names = sorted(pull)
    rng.shuffle(names)
    wrong = sorted(names, key=lambda n: -pull[n])[:3]
    choices, answer = _shuffled(unit.name, wrong, rng)
    return _item(
        code,
        unit,
        "name_it",
        prompt="The name of this function is hidden, and so are any comments. Which one is it?",
        difficulty=BASE_DIFFICULTY["name_it"],
        guess=0.25,
        answer=answer,
        code=_dedent(body.split("\n")),
        code_start=unit.start,
        choices=choices,
        explanation=f"This is `{unit.qualname}`, at {unit.path} line {unit.start}.",
    )


def _who_calls(code: CodeMap, unit: Unit, rng: random.Random) -> Item | None:
    """Phrased as "contains a call to", because that is exactly what was checked."""
    name = unit.name
    if len(code.defined[name]) != 1 or not _is_name_worth_asking(unit):
        return None
    callers = [u for u in code.callers.get(name, []) if not u.overlaps(unit)]
    if not callers:
        return None
    caller = rng.choice(callers)
    mention = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])")
    seen = {caller.qualname, unit.qualname}
    wrong: list[str] = []
    candidates = [u for u in code.units if u.name != name]
    rng.shuffle(candidates)
    candidates.sort(key=lambda u: u.path not in (caller.path, unit.path))
    for u in candidates:
        if u.qualname in seen or len(code.defined[u.name]) > 1:
            continue
        if mention.search("\n".join(code.code(u))):
            continue
        seen.add(u.qualname)
        wrong.append(u.qualname)
        if len(wrong) == 3:
            break
    if len(wrong) < 3 or len(code.defined[caller.name]) > 1:
        return None
    choices, answer = _shuffled(caller.qualname, wrong, rng)
    n = len(callers)
    return _item(
        code,
        unit,
        "who_calls",
        prompt=f"You are about to change what `{unit.qualname}` returns. "
        "Which of these contains a call to it?",
        difficulty=BASE_DIFFICULTY["who_calls"] + (0.2 if caller.path != unit.path else 0.0),
        guess=0.25,
        answer=answer,
        choices=choices,
        explanation=f"`{caller.qualname}` ({caller.path} line {caller.start}) calls it. "
        + (f"{n} functions do in total." if n > 1 else "It is the only function that does."),
    )


def _where_defined(code: CodeMap, unit: Unit, rng: random.Random) -> Item | None:
    if len(code.defined[unit.name]) != 1 or not _is_name_worth_asking(unit):
        return None
    folder = unit.path.rpartition("/")[0]
    others = sorted({u.path for u in code.units if u.path != unit.path})
    if len(others) < 3:
        return None
    rng.shuffle(others)
    others.sort(key=lambda p: p.rpartition("/")[0] != folder)
    choices, answer = _shuffled(unit.path, others[:3], rng)
    return _item(
        code,
        unit,
        "where_defined",
        prompt=f"Which file defines `{unit.qualname}`?",
        difficulty=BASE_DIFFICULTY["where_defined"],
        guess=0.25,
        answer=answer,
        choices=choices,
        explanation=f"`{unit.qualname}` is defined in {unit.path} at line {unit.start}.",
    )


def _who_imports(code: CodeMap, rng: random.Random) -> list[Item]:
    users: dict[str, list[str]] = defaultdict(list)
    for path, packages in code.imports.items():
        for p in packages:
            users[p].append(path)
    with_code = sorted({u.path for u in code.units})
    out: list[Item] = []
    for package in sorted(users):
        paths = [p for p in users[package] if p in code.areas]
        others = [p for p in with_code if p not in users[package]]
        # A package used everywhere is not interesting; one used in a few places is a decision.
        if not paths or len(paths) > 3 or len(others) < 3:
            continue
        path = rng.choice(paths)
        folder = path.rpartition("/")[0]
        rng.shuffle(others)
        others.sort(key=lambda p: p.rpartition("/")[0] != folder)
        choices, answer = _shuffled(path, others[:3], rng)
        lang = languages.for_path(path)
        out.append(
            Item(
                id="",
                kind="who_imports",
                area=code.areas[path],
                path=path,
                start=1,
                end=1,
                subject=package,
                language=lang.name if lang else "",
                prompt=f"Which of these files imports `{package}`?",
                difficulty=BASE_DIFFICULTY["who_imports"],
                guess=0.25,
                answer=answer,
                choices=choices,
                explanation=f"{path} imports `{package}`."
                + (
                    {2: " So does one other file.", 3: " So do two other files."}.get(
                        len(paths), ""
                    )
                ),
            )
        )
    rng.shuffle(out)
    return out[:10]

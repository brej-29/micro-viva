"""One sitting, from first question to report.

A `Viva` is plain data plus the rules for moving it forward. Nothing here touches the network,
the database or the clock: the caller passes `now` in and saves the result.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from . import measure
from .questions import Item

GRACE_S = 4.0  # network delay allowed on top of the visible timer
MAX_WRITTEN = 4000


class OutOfStep(RuntimeError):
    """The request does not match where this viva is up to."""


@dataclass
class Turn:
    item_id: str
    shown_at: float
    answered_at: float | None = None
    choice: int | None = None
    correct: bool | None = None
    timed_out: bool = False


@dataclass
class Written:
    item_id: str
    answer: str | None = None
    skipped: bool = False
    found: list[str] = field(default_factory=list)  # names in the answer that are in the code
    missing: list[str] = field(default_factory=list)  # names in the answer that are not
    feedback: dict[str, Any] | None = None


@dataclass
class Viva:
    seed: int
    limit: int = 10
    seconds: int = 0  # per question; 0 means untimed
    reveal: bool = True  # show the right answer after each question
    ask_written: bool = False
    status: str = "active"  # active -> written -> done
    turns: list[Turn] = field(default_factory=list)
    written: Written | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Viva:
        d = dict(d)
        d["turns"] = [Turn(**t) for t in d["turns"]]
        d["written"] = Written(**d["written"]) if d["written"] else None
        return cls(**d)

    # ------------------------------------------------------------------------- scoring

    def estimate(self, pool: list[Item]) -> measure.Estimate:
        by_id = {i.id: i for i in pool}
        answers = [
            measure.Answered(by_id[t.item_id].difficulty, by_id[t.item_id].guess, bool(t.correct))
            for t in self.turns
            if t.correct is not None
        ]
        return measure.estimate(answers, [i.difficulty for i in pool])

    # ------------------------------------------------------------------------ progress

    @property
    def waiting(self) -> Turn | None:
        """The question that has been shown and not yet answered."""
        return self.turns[-1] if self.turns and self.turns[-1].correct is None else None

    def advance(self, pool: list[Item], now: float) -> None:
        """Show the next question, or move on. Safe to repeat: it never skips a question."""
        if self.status != "active" or self.waiting:
            return
        by_id = {i.id: i for i in pool}
        asked = [by_id[t.item_id] for t in self.turns]
        est = self.estimate(pool)
        rng = random.Random(f"{self.seed}:{len(asked)}")
        item = None
        if not measure.finished(est, self.limit):
            item = measure.choose(pool, asked, est.ability, rng)
        if item is not None:
            self.turns.append(Turn(item.id, shown_at=now))
            return
        subject = _written_subject(pool, asked, rng) if self.ask_written else None
        if subject is not None:
            self.written = Written(subject.id)
            self.status = "written"
        else:
            self.status = "done"

    def answer(self, pool: list[Item], number: int, choice: int | None, now: float) -> Turn:
        """Mark an answer. `choice` is None for "I don't know".

        `number` counts from 1 and says which question the person was looking at. A repeated
        request for an answered question returns the first result and changes nothing.
        """
        if not 1 <= number <= len(self.turns):
            raise OutOfStep("That question has not been asked yet.")
        turn = self.turns[number - 1]
        if turn.correct is not None:
            return turn
        item = next(i for i in pool if i.id == turn.item_id)
        turn.answered_at = now
        # An empty answer sent as the clock ran out is the page giving up, not "I don't know".
        allowed = self.seconds if choice is None else self.seconds + GRACE_S
        turn.timed_out = bool(self.seconds) and now - turn.shown_at > allowed
        turn.choice = choice
        turn.correct = choice == item.answer and not turn.timed_out
        return turn

    def write(self, text: str | None) -> Written:
        if self.status != "written" or self.written is None:
            raise OutOfStep("There is no written question waiting.")
        text = (text or "").strip()[:MAX_WRITTEN]
        self.written.answer = text or None
        self.written.skipped = not text
        self.status = "done"
        return self.written


def _written_subject(pool: list[Item], asked: list[Item], rng: random.Random) -> Item | None:
    options = [i for i in pool if i.kind == "altered_line" and not any(a.reveals(i) for a in asked)]
    return rng.choice(sorted(options, key=lambda i: i.id)) if options else None


# ------------------------------------------------------------------------------- views


def public_item(item: Item, number: int, turn: Turn, viva: Viva, now: float) -> dict[str, Any]:
    """What the person sees. Built field by field so an answer cannot slip out."""
    out: dict[str, Any] = {
        "number": number,
        "limit": viva.limit,
        "kind": item.kind,
        "prompt": item.prompt,
        "language": item.language,
        # For "which file?" questions the path is the answer.
        "path": item.path if item.code is not None else None,
        "code": item.code,
        "code_start": item.code_start,
        "selectable": item.selectable,
        "blank": item.blank,
        "choices": item.choices,
        "seconds": viva.seconds,
    }
    if viva.seconds:
        out["seconds_left"] = max(0.0, viva.seconds - (now - turn.shown_at))
    return out


def marked(item: Item, turn: Turn) -> dict[str, Any]:
    return {
        "correct": bool(turn.correct),
        "timed_out": turn.timed_out,
        "choice": turn.choice,
        "answer": item.answer,
        "explanation": item.explanation,
        "original_line": item.original_line,
    }


def written_question(item: Item) -> dict[str, Any]:
    changed = (item.code or [])[item.answer - item.code_start].strip()
    return {
        "prompt": f"Someone sends you this change to `{item.subject}`. "
        "What would it do, and would you accept it?",
        "path": item.path,
        "language": item.language,
        "code": item.code,
        "code_start": item.code_start,
        "line": item.answer,
        "before": item.original_line,
        "after": changed,
    }


def report(viva: Viva, pool: list[Item], url: str | None, commit: str | None) -> dict[str, Any]:
    by_id = {i.id: i for i in pool}
    est = viva.estimate(pool)
    marks: dict[str, dict[str, list[int]]] = {
        "area": defaultdict(lambda: [0, 0]),
        "kind": defaultdict(lambda: [0, 0]),
    }
    turns = []
    for n, t in enumerate(viva.turns, 1):
        if t.correct is None:
            continue
        item = by_id[t.item_id]
        for group, key in (("area", item.area), ("kind", item.kind)):
            marks[group][key][0] += int(t.correct)
            marks[group][key][1] += 1
        turns.append(
            {
                **public_item(item, n, t, viva, t.answered_at or t.shown_at),
                **marked(item, t),
                "path": item.path,
                "start": item.start,
                "subject": item.subject,
                "area": item.area,
                "took": round((t.answered_at or t.shown_at) - t.shown_at, 1),
                "link": _link(url, commit, item),
            }
        )
    verdict = measure.verdict(est)
    out: dict[str, Any] = {
        "score": round(est.score, 3),
        "low": round(est.low, 3),
        "high": round(est.high, 3),
        "verdict": verdict,
        "headline": measure.VERDICTS[verdict],
        "asked": est.asked,
        "right": sum(1 for t in viva.turns if t.correct),
        "seconds": viva.seconds,
        "took": round(sum(t["took"] for t in turns), 1),
        "areas": _rows(marks["area"], sorted({i.area for i in pool})),
        "kinds": _rows(marks["kind"], None),
        "turns": turns,
        "written": None,
    }
    if viva.written:
        w = viva.written
        out["written"] = {
            **written_question(by_id[w.item_id]),
            "answer": w.answer,
            "skipped": w.skipped,
            "found": w.found,
            "missing": w.missing,
            "feedback": w.feedback,
        }
    return out


def _rows(marks: dict[str, list[int]], every: list[str] | None) -> list[dict[str, Any]]:
    names = every if every is not None else sorted(marks)
    rows = [
        {"name": n, "right": marks[n][0], "asked": marks[n][1]}
        if n in marks
        else {"name": n, "right": 0, "asked": 0}
        for n in names
    ]
    return sorted(rows, key=lambda r: (r["asked"] == 0, r["name"]))


def _link(url: str | None, commit: str | None, item: Item) -> str | None:
    if not url or not commit:
        return None
    return f"{url}/blob/{commit}/{item.path}#L{item.start}-L{item.end}"

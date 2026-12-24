"""One sitting: choose the next question, take the answer, say what it means."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import history
from .ability import Answer, Estimate, Posterior, overall
from .bank import Bank, Item
from .source import Project

ALREADY_ASKED_FUNCTION = 0.3
SAME_KIND_AGAIN = 0.55


@dataclass
class Response:
    item: Item
    choice: int | None       # None is "I'm not sure"

    @property
    def correct(self) -> bool:
        return self.choice == self.item.answer


@dataclass
class Exam:
    project: Project
    bank: Bank
    past: list[history.Record] = field(default_factory=list)    # still current
    length: int = 10
    remember: bool = True
    responses: list[Response] = field(default_factory=list)
    ended: bool = False

    def __post_init__(self) -> None:
        self.items = {i.id: i for i in self.bank.items}
        self.difficulties: dict[str, list[float]] = {}
        for item in self.bank.items:
            self.difficulties.setdefault(item.area, []).append(item.difficulty)
        seen = {r.item for r in self.past}
        self.unseen = [i for i in self.bank.items if i.id not in seen]
        self.length = min(self.length, len(self.unseen))
        self._posterior = self._update()
        self.current = self._choose()

    # ------------------------------------------------------------------ measurement

    def _update(self) -> Posterior:
        # Past answers keep the area their function has today, which may have been renamed.
        given = [Answer(self.bank.areas[r.function], r.difficulty, r.guess, r.correct)
                 for r in self.past if self.bank.areas.get(r.function) in self.difficulties]
        given += [Answer(r.item.area, r.item.difficulty, r.item.guess, r.correct)
                  for r in self.responses]
        return Posterior(self.difficulties, given)

    def _choose(self) -> Item | None:
        """The question expected to teach us most about the code that matters most."""
        if self.finished:
            return None
        asked = [r.item for r in self.responses]
        done = {i.id for i in asked}
        functions = [i.function for i in asked]
        kinds = [i.kind for i in asked]
        top = max(self.bank.weights.values(), default=1.0)

        def worth(item: Item) -> float:
            value = self._posterior.value_of(item.area, item.difficulty, item.guess)
            value *= self.bank.weights.get(item.area, 0.0) / top
            value *= ALREADY_ASKED_FUNCTION ** functions.count(item.function)
            value *= 0.85 ** kinds.count(item.kind)
            if kinds and kinds[-1] == item.kind:
                value *= SAME_KIND_AGAIN
            return value

        open_items = [i for i in self.unseen if i.id not in done]
        return max(open_items, key=lambda i: (worth(i), i.id), default=None)

    # ------------------------------------------------------------------ taking it

    @property
    def finished(self) -> bool:
        return self.ended or len(self.responses) >= self.length

    def answer(self, item_id: str, choice: int | None) -> dict[str, Any]:
        item = self.current
        if item is None or item.id != item_id:
            raise ValueError("that is not the question being asked")
        if choice is not None and not 0 <= choice < len(item.options):
            raise ValueError("no such option")
        before = self._posterior.estimate(item.area, self.difficulties[item.area])
        response = Response(item, choice)
        self.responses.append(response)
        if self.remember:
            history.append(self.project.root, history.Record(
                history.now(), item.id, item.kind, item.function,
                self.project.functions[item.function].fingerprint, item.difficulty, item.guess,
                response.correct, choice is None))
        self._posterior = self._update()
        self.current = self._choose()
        after = self._posterior.estimate(item.area, self.difficulties[item.area])
        return self.reveal(response, before, after)

    def finish(self) -> None:
        self.ended = True
        self.current = None

    # ------------------------------------------------------------------ views

    def question(self) -> dict[str, Any] | None:
        """The current question, without anything that would give the answer away."""
        item = self.current
        if item is None:
            return None
        return {
            "id": item.id, "kind": item.kind, "area": item.area, "prompt": item.prompt,
            "call": item.call, "receiver": item.receiver, "edit": item.edit, "mark": item.mark,
            "options": [o.text for o in item.options], "difficulty": item.difficulty,
            "number": len(self.responses) + 1, "of": self.length,
            "code": self.code(item.function),
            # For "connect" the reader has to know the structure, so nothing is spelled out.
            "context": self.project.context(item.function) if item.kind != "connect"
            else {"constants": [], "helpers": []},
        }

    def code(self, key: str) -> dict[str, Any]:
        fn = self.project.functions[key]
        return {"path": fn.path, "name": fn.qualname, "first_line": fn.first_line,
                "source": fn.source}

    def reveal(self, response: Response, before: Estimate, after: Estimate) -> dict[str, Any]:
        item = response.item
        return {
            "id": item.id, "correct": response.correct, "choice": response.choice,
            "answer": item.answer, "path": item.path, "chain": item.chain,
            "options": [{"text": o.text, "correct": o.correct, "why": o.why, "edit": o.edit}
                        for o in item.options],
            "area": item.area, "before": band(before), "after": band(after),
        }

    def areas(self) -> list[dict[str, Any]]:
        total = sum(self.bank.weights.get(a, 0) for a in self.difficulties) or 1.0
        rows = [{"area": area, "weight": self.bank.weights.get(area, 0) / total,
                 "questions": len(levels),
                 **band(self._posterior.estimate(area, levels))}
                for area, levels in self.difficulties.items()]
        return sorted(rows, key=lambda r: -r["weight"])

    def report(self) -> dict[str, Any]:
        missed = [r for r in self.responses if not r.correct]
        missed.sort(key=lambda r: -self.bank.rests.get(r.item.function, 0))
        read, seen = [], set()
        for r in missed:
            if r.item.function not in seen:
                seen.add(r.item.function)
                read.append({**self.code(r.item.function), "kind": r.item.kind,
                             "unsure": r.choice is None,
                             "asked": asked(r.item),
                             "said": r.item.options[r.choice].text if r.choice is not None else "",
                             "truth": r.item.options[r.item.answer].text})
        return {
            "overall": overall(self._posterior, self.difficulties, self.bank.weights),
            "asked": len(self.responses), "correct": sum(r.correct for r in self.responses),
            "unsure": sum(r.choice is None for r in self.responses),
            "carried_over": len(self.past), "areas": self.areas(), "read_next": read,
            "gaps": [g.__dict__ for g in self.bank.gaps], "stats": self.bank.stats,
            "answers": [{"kind": r.item.kind, "function": r.item.function, "correct": r.correct,
                         "unsure": r.choice is None} for r in self.responses],
        }


def asked(item: Item) -> str:
    """The question in a few words, for a list read long after the question has gone."""
    if item.edit:
        return f"Which test fails if, on line {item.edit['line']}, {item.edit['summary']}?"
    if item.kind == "connect":
        return item.prompt
    on = f" on `{item.receiver}`" if item.receiver else ""
    return f"`{item.call}`{on}: {item.prompt[0].lower()}{item.prompt[1:]}"


def band(e: Estimate) -> dict[str, Any]:
    return {"mean": round(e.mean, 3), "low": round(e.low, 3), "high": round(e.high, 3),
            "answers": e.answers}

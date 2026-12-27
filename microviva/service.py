"""Everything the API and the command line can do, free of HTTP."""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import answers, claims, questions, rules
from .config import Settings
from .model import Model, ModelError
from .reading import Passage, Unreadable, read
from .store import Conflict, Store

log = logging.getLogger("microviva")

EXAMPLE = Path(__file__).parent / "example" / "example.json"
MAX_ANSWER = 4_000


class NotFound(LookupError):
    pass


class NotReady(RuntimeError):
    pass


class UsedUp(RuntimeError):
    pass


def study(
    model: Model, document: Sequence[Passage], sources: Sequence[Passage], reader: str, note: str,
    settings: Settings, progress: claims.Progress = lambda _: None, count: int = questions.COUNT,
) -> dict[str, Any]:  # fmt: skip
    """The whole preparation, start to finish: claims, checks, questions, good answers."""
    window, parallel = settings.model_window, settings.model_parallel
    progress("Reading your document")
    found = claims.find(model, document, reader, window)
    if not found["claims"]:
        raise Unreadable(
            "No checkable claims were found. This works best on a report, proposal, deck or paper "
            "that argues for something."
        )
    if sources:
        progress("Checking claims against your files")
    checked = claims.check(model, found["claims"], sources, progress, parallel)
    progress("Thinking like your reader")
    asked = questions.write(model, document, checked, reader, note, window, count)
    if not asked:
        raise ModelError("The AI model did not come up with any questions. Try again.")
    progress("Working out good answers")
    everything = [*document, *sources]
    ready = questions.prepare(model, asked, checked, everything, progress, parallel)
    return {"about": found["about"], "claims": checked, "questions": ready}


class Service:
    def __init__(
        self,
        settings: Settings,
        *,
        model: Model | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.settings = settings
        self.store = Store(settings.db_path)
        self.model = model or Model(settings)
        self.now = clock
        self._work = ThreadPoolExecutor(2, thread_name_prefix="study")
        self._judging: set[str] = set()
        self._lock = threading.Lock()
        self.store.fail_unfinished("The server restarted before this was finished.")
        self.example_id = self._load_example()

    def close(self) -> None:
        self._work.shutdown(wait=False, cancel_futures=True)

    def _load_example(self) -> str | None:
        """A finished run, prepared in advance, so there is something to look at right away."""
        if not EXAMPLE.is_file():
            return None
        e = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        if self.store.brief("example") is None:
            self.store.add_brief(
                id="example", now=self.now(), about=e["about"], passages=tuple(e["passages"]),
                status="ready", result=e["result"], example=True,
            )  # fmt: skip
        if self.store.rehearsal("example") is None:
            self.store.add_rehearsal("example", "example", 9e12, e["rehearsal"])
        return "example"

    # ------------------------------------------------------------------------ briefs

    def start(
        self, document: tuple[str, bytes], sources: list[tuple[str, bytes]], *, reader: str,
        other_reader: str = "", note: str = "",
    ) -> str:  # fmt: skip
        if not self.model.ready:
            raise NotReady("No AI model is connected to this server yet. See the setup guide.")
        doc = read(*document)
        size = sum(len(p.text) for p in doc)
        if size < 300:
            raise Unreadable("That is too short to question. Add at least a few paragraphs.")
        if size > self.settings.max_document_chars:
            raise Unreadable(
                f"The document is too long: {size:,} characters, and the limit is "
                f"{self.settings.max_document_chars:,}. Upload the part you will be asked about."
            )
        files = _distinct_names(doc[0].file, [read(*f) for f in sources])
        if not self.store.spend(int(self.now() // 86_400), self.settings.documents_per_day):
            raise UsedUp("This server has reached its limit for today. Try again tomorrow.")
        id = secrets.token_urlsafe(16)
        about = {
            "title": document[0].rsplit("/", 1)[-1],
            "reader": reader,
            "reader_name": other_reader.strip() or questions.READERS[reader][0],
            "note": note.strip(),
            "files": [f[0].file for f in files],
        }
        self.store.add_brief(
            id=id, now=self.now(), about=about, stage="Reading your document",
            passages=([p.to_dict() for p in doc], [p.to_dict() for f in files for p in f]),
        )  # fmt: skip
        self._work.submit(self._study, id)
        return id

    def retry(self, id: str) -> None:
        self._brief(id)
        if self.store.restart(id):
            self._work.submit(self._study, id)

    def _study(self, id: str) -> None:
        try:
            brief = self._brief(id)
            document, sources = self._passages(id)
            result = study(
                self.model, document, sources, self._reader(brief), brief["about"]["note"],
                self.settings, lambda stage: self.store.progress(id, "working", stage),
            )  # fmt: skip
            self.store.progress(id, "ready", "", result)
        except NotFound:
            pass  # deleted while it was being worked on
        except (ModelError, Unreadable) as e:
            self.store.progress(id, "failed", str(e))
        except Exception:
            log.exception("preparing a document failed")
            self.store.progress(id, "failed", "Something went wrong on the server. Try again.")

    def _brief(self, id: str) -> dict[str, Any]:
        b = self.store.brief(id)
        if b is None:
            raise NotFound("There is nothing here. It may have been deleted.")
        return b

    def _passages(self, id: str) -> tuple[list[Passage], list[Passage]]:
        doc, src = self.store.passages(id)
        return [Passage(**p) for p in doc], [Passage(**p) for p in src]

    @staticmethod
    def _reader(brief: dict[str, Any]) -> str:
        about = brief["about"]
        known = questions.READERS.get(about["reader"])
        return known[1] if known else f"this person: {about['reader_name']}"

    def brief(self, id: str) -> dict[str, Any]:
        b = self._brief(id)
        out = {
            "id": b["id"],
            "status": b["status"],
            "stage": b["stage"],
            "example": bool(b["example"]),
            **b["about"],
            "summary": "",
            "claims": [],
            "questions": 0,
            "rehearsals": [],
        }
        if b["result"]:
            out |= {
                "summary": b["result"]["about"],
                "claims": b["result"]["claims"],
                "questions": len(b["result"]["questions"]),
                "rehearsals": [
                    {"id": r["id"], "done": _finished(r["state"]), "tally": _tally(r["state"])}
                    for r in self.store.rehearsals_of(id)
                    if not (b["example"] and r["id"] != "example")
                ],
            }
        return out

    def delete(self, id: str) -> None:
        self.store.delete_brief(id)

    # -------------------------------------------------------------------- rehearsals

    def rehearse(self, brief_id: str, count: int, only: list[int] | None = None) -> str:
        """A run through the questions: the first `count`, or just the ones asked for."""
        b = self._brief(brief_id)
        if b["status"] != "ready":
            raise NotReady("This document is still being prepared.")
        if not self.model.ready:
            raise NotReady("No AI model is connected to this server, so answers cannot be judged.")
        total = len(b["result"]["questions"])
        chosen = [i for i in dict.fromkeys(only or range(count)) if 0 <= i < total]
        if not chosen:
            raise NotFound("Those questions are not part of this document.")
        id = secrets.token_urlsafe(16)
        turns: list[dict[str, Any]] = [
            {"question": i, "rounds": [], "result": None} for i in chosen
        ]
        self.store.add_rehearsal(id, brief_id, self.now(), {"turns": turns})
        return id

    def _open(self, id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        r = self.store.rehearsal(id)
        if r is None:
            raise NotFound("There is no rehearsal here. It may have been deleted.")
        return r, self._brief(r["brief_id"])

    def rehearsal(self, id: str) -> dict[str, Any]:
        r, b = self._open(id)
        turns = r["state"]["turns"]
        now = _current(r["state"])
        view = {
            "id": id,
            "brief": b["id"],
            "title": b["about"]["title"],
            "reader": b["about"]["reader_name"],
            "total": len(turns),
            "at": now if now is not None else len(turns),
            "done": now is None,
            "results": [t["result"] for t in turns],
            "question": None,
        }
        if now is not None:
            turn, q = turns[now], b["result"]["questions"][turns[now]["question"]]
            view["question"] = {
                "ask": _asking(turn, q),
                "main": q["text"],
                "round": len(turn["rounds"]) + 1,
                "earlier": [{"asked": x["asked"], "said": x["said"]} for x in turn["rounds"]],
            }
        return view

    def answer(self, id: str, turn: int, round_: int, text: str | None) -> dict[str, Any]:
        """Judge one answer. No text means the person does not know."""
        r, b = self._open(id)
        now = _current(r["state"])
        if now is None or turn != now or round_ != len(r["state"]["turns"][now]["rounds"]) + 1:
            raise Conflict("This answer was already sent. Reload the page to carry on.")
        with self._lock:
            if id in self._judging:
                raise Conflict("Your last answer is still being read. Give it a moment.")
            self._judging.add(id)
        try:
            return self._answer(r, b, now, (text or "").strip()[:MAX_ANSWER])
        finally:
            with self._lock:
                self._judging.discard(id)

    def _answer(self, r: dict, b: dict, now: int, text: str) -> dict[str, Any]:
        state = r["state"]
        turn = state["turns"][now]
        q = b["result"]["questions"][turn["question"]]
        asked = _asking(turn, q)
        if text:
            document, sources = self._passages(b["id"])
            everything = [*document, *sources]
            heard = answers.judge(
                self.model,
                q,
                [*((x["asked"], x["said"]) for x in turn["rounds"]), (asked, text)],
                [everything[i] for i in q["passages"] if i < len(everything)],
                self._reader(b),
                in_doubt=document[0].file if sources else "",
            )
        else:
            heard = {"points": [rules.MISSED] * len(q["points"]), "mistakes": [], "comment": "",
                     "follow_up": ""}  # fmt: skip
        turn["rounds"].append({"asked": asked, "said": text, **heard})
        rounds = turn["rounds"]
        states = rules.best_of([x["points"] for x in rounds], len(q["points"]))
        result = rules.outcome(
            states, [p["evidence"] is not None for p in q["points"]], len(heard["mistakes"])
        )
        if rules.follow_up(result, len(rounds), gave_up=not text):
            turn["next"] = heard["follow_up"] or f"What about this: {_missed(q, states)}"
        else:
            turn["result"], turn["points"] = result, states
        self.store.save_rehearsal(r["id"], state, r["version"])
        closed = turn["result"] is not None
        return {
            "closed": closed,
            "follow_up": None if closed else turn["next"],
            "turn": _review(turn, q, b["result"]["claims"]) if closed else None,
            "done": _finished(state),
        }

    # ------------------------------------------------------------------------- sheet

    def sheet(self, id: str) -> dict[str, Any]:
        """What to take into the room."""
        r, b = self._open(id)
        result = b["result"]
        return {
            "id": id,
            "brief": b["id"],
            "example": bool(b["example"]),
            "title": b["about"]["title"],
            "reader": b["about"]["reader_name"],
            "files": b["about"]["files"],
            "summary": result["about"],
            "done": _finished(r["state"]),
            "tally": _tally(r["state"]),
            "claims": result["claims"],
            "turns": [
                _review(t, result["questions"][t["question"]], result["claims"])
                for t in r["state"]["turns"]
                if t["result"]
            ],
            "unasked": [
                {"question": q["text"], "why": q["why"]}
                for i, q in enumerate(result["questions"])
                if i not in {t["question"] for t in r["state"]["turns"] if t["result"]}
            ],
        }

    def purge(self) -> int:
        days = self.settings.retention_days
        return self.store.purge(self.now() - days * 86_400) if days > 0 else 0


def _distinct_names(document: str, files: list[list[Passage]]) -> list[list[Passage]]:
    """Two uploads can share a name; evidence must still say which one it means."""
    seen: dict[str, int] = {document: 1}
    out = []
    for passages in files:
        name = passages[0].file
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1:
            name = f"{name} ({seen[name]})"
        out.append([Passage(name, p.where, p.text) for p in passages])
    return out


def _current(state: dict) -> int | None:
    return next((i for i, t in enumerate(state["turns"]) if t["result"] is None), None)


def _finished(state: dict) -> bool:
    return _current(state) is None


def _tally(state: dict) -> dict[str, int]:
    got = [t["result"] for t in state["turns"]]
    return {k: got.count(k) for k in (rules.STRONG, rules.SHAKY, rules.STUCK)}


def _asking(turn: dict, q: dict) -> str:
    return turn["next"] if turn["rounds"] else q["text"]


def _missed(q: dict, states: list[str]) -> str:
    return next(
        (p["text"] for p, s in zip(q["points"], states, strict=True) if s != rules.COVERED), ""
    )


def _review(turn: dict, q: dict, all_claims: list[dict]) -> dict[str, Any]:
    return {
        "index": turn["question"],
        "question": q["text"],
        "why": q["why"],
        "claim": all_claims[q["claim"]] if q["claim"] is not None else None,
        "result": turn["result"],
        "rounds": [
            {k: x[k] for k in ("asked", "said", "mistakes", "comment")} for x in turn["rounds"]
        ],
        "points": [{**p, "said": s} for p, s in zip(q["points"], turn["points"], strict=True)],
        "answer": q["answer"],
    }

"""Everything the API and the command line can do, free of HTTP."""

from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import codemap, ingest, measure, questions, viva, written
from .config import Settings
from .ingest import Source
from .questions import Item
from .store import Conflict, Store
from .viva import OutOfStep, Viva

log = logging.getLogger("microviva")

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L to misread


class NotFound(LookupError):
    pass


class Forbidden(PermissionError):
    pass


class Busy(RuntimeError):
    pass


def profile(code: codemap.CodeMap, items: list[Item]) -> dict[str, Any]:
    source = code.source
    counts: dict[str, int] = {}
    kinds: dict[str, int] = {}
    for i in items:
        counts[i.area] = counts.get(i.area, 0) + 1
        kinds[i.kind] = kinds.get(i.kind, 0) + 1
    return {
        "files": len(source.files),
        "skipped": source.skipped,
        "functions": len(code.units),
        "lines": sum(code.languages.values()),
        "languages": [name for name, _ in code.languages.most_common()],
        "questions": len(items),
        "areas": [{"name": a, "questions": n} for a, n in sorted(counts.items())],
        "kinds": kinds,
        "pull_request": source.changed is not None,
    }


class Service:
    def __init__(
        self,
        settings: Settings,
        *,
        github: ingest.GitHub | None = None,
        commenter: written.Commenter | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.settings = settings
        self.store = Store(settings.db_path)
        self.github = github or ingest.GitHub(settings)
        self.commenter = commenter or written.Commenter(settings)
        self.now = clock
        self._importing = threading.BoundedSemaphore(settings.max_concurrent_imports)
        self.sample_id = self._make_sample()

    # ------------------------------------------------------------------------ imports

    def _make_sample(self) -> str:
        """The sample is this program's own source, so it is always real and always there."""
        source = ingest.from_directory(
            Path(__file__).resolve().parent, self.settings, label="micro-viva"
        )
        id = f"sample-{source.digest[:10]}"
        if self.store.snapshot(id) is None:
            self._save(source, id=id, kind="sample", seed=None)
        return id

    def _save(self, source: Source, *, id: str, kind: str, seed: int | None) -> dict[str, Any]:
        code = codemap.build(source)
        items = questions.generate(code, seed)
        self.store.add_snapshot(
            id=id,
            now=self.now(),
            label=source.label,
            url=source.url,
            commit=source.commit,
            kind=kind,
            profile=profile(code, items),
            items=[i.to_dict() for i in items],
            names=sorted(code.identifiers)[:50_000],
        )
        return self.snapshot(id)

    def _import(self, load: Callable[[], Source]) -> dict[str, Any]:
        if not self._importing.acquire(timeout=20):
            raise Busy("The server is busy reading other projects. Try again in a moment.")
        try:
            # A fresh seed every time: importing a project twice gives two different sets of
            # questions, so practising does not hand out the answers to an exam.
            return self._save(
                load(), id=secrets.token_urlsafe(12), kind="import", seed=secrets.randbits(63)
            )
        finally:
            self._importing.release()

    def import_github(self, url: str) -> dict[str, Any]:
        ref = ingest.parse_github(url)
        return self._import(lambda: self.github.fetch(ref))

    def import_zip(self, data: bytes, filename: str) -> dict[str, Any]:
        label = (filename.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".zip") or "project")[
            :80
        ]
        return self._import(lambda: ingest.from_zip(data, label, self.settings))

    def snapshot(self, id: str) -> dict[str, Any]:
        s = self.store.snapshot(id)
        if s is None:
            raise NotFound("That import does not exist, or has been deleted.")
        return s

    # -------------------------------------------------------------------------- vivas

    def start_practice(self, snapshot_id: str, *, limit: int, seconds: int) -> str:
        s = self.snapshot(snapshot_id)
        if s["locked"]:
            raise Forbidden("This import belongs to an exam, so it cannot be practised on.")
        return self._start(
            snapshot_id,
            Viva(
                seed=secrets.randbits(48),
                limit=limit,
                seconds=seconds,
                reveal=True,
                ask_written=self.commenter.enabled,
            ),
        )

    def _start(self, snapshot_id: str, v: Viva, **who: Any) -> str:
        id = secrets.token_urlsafe(16)
        self.store.add_viva(
            id=id, now=self.now(), snapshot_id=snapshot_id, state=v.to_dict(), **who
        )
        return id

    def _load(self, id: str) -> tuple[dict[str, Any], Viva, list[Item]]:
        row = self.store.viva(id)
        if row is None:
            raise NotFound("That viva does not exist, or has been deleted.")
        pool = [Item.from_dict(d) for d in self.store.items(row["snapshot_id"])]
        return row, Viva.from_dict(row["state"]), pool

    def _update(self, id: str, change: Callable[[Viva, list[Item]], Any]) -> dict[str, Any]:
        """Read, change, save. A clash means another request got there first: look again."""
        for _ in range(5):
            row, v, pool = self._load(id)
            before = v.to_dict()
            result = change(v, pool)
            after = v.to_dict()
            if after == before:
                return self._view(row, v, pool, result)
            try:
                self.store.save_viva(id, after, row["version"], self.now())
            except Conflict:
                continue
            return self._view(row, v, pool, result)
        raise Busy("Too many requests for this viva at once. Try again.")

    def _view(self, row: dict, v: Viva, pool: list[Item], marked: Any = None) -> dict[str, Any]:
        by_id = {i.id: i for i in pool}
        waiting = v.waiting
        out: dict[str, Any] = {
            "id": row["id"],
            "status": v.status,
            "reveal": v.reveal,
            "exam": row["exam_code"],
            "answered": sum(1 for t in v.turns if t.correct is not None),
            "limit": v.limit,
            "question": None,
            "marked": marked,
            "written": None,
        }
        if waiting:
            out["question"] = viva.public_item(
                by_id[waiting.item_id], len(v.turns), waiting, v, self.now()
            )
        if v.status == "written" and v.written:
            out["written"] = viva.written_question(by_id[v.written.item_id])
        return out

    def viva(self, id: str) -> dict[str, Any]:
        row, v, pool = self._load(id)
        view = self._view(row, v, pool)
        s = self.snapshot(row["snapshot_id"])
        view["label"] = s["label"]
        return view

    def next(self, id: str) -> dict[str, Any]:
        return self._update(id, lambda v, pool: v.advance(pool, self.now()))

    def answer(self, id: str, number: int, choice: int | None) -> dict[str, Any]:
        def change(v: Viva, pool: list[Item]) -> dict[str, Any] | None:
            turn = v.answer(pool, number, choice, self.now())
            if not v.reveal:
                return None
            return viva.marked(next(i for i in pool if i.id == turn.item_id), turn)

        return self._update(id, change)

    def write(self, id: str, text: str | None) -> dict[str, Any]:
        row, v, pool = self._load(id)
        w = v.write(text)
        if w.answer:
            w.found, w.missing = written.check_names(w.answer, self.store.names(row["snapshot_id"]))
        # Save before asking for comments: the answer must survive a slow or failing model.
        self.store.save_viva(id, v.to_dict(), row["version"], self.now())
        if w.answer and self.commenter.enabled:
            item = next(i for i in pool if i.id == w.item_id)
            w.feedback = self.commenter.comment(viva.written_question(item), w.answer)
            self.store.save_viva(id, v.to_dict(), row["version"] + 1, self.now())
        return self._view(row, v, pool)

    def report(self, id: str, *, examiner: bool = False) -> dict[str, Any]:
        row, v, pool = self._load(id)
        if row["exam_code"] and not examiner:
            exam = self.store.exam(row["exam_code"])
            if not (exam and exam["settings"]["show_report"]):
                raise Forbidden("Your examiner has the report for this exam.")
        if v.status != "done" and not examiner:
            raise OutOfStep("This viva is not finished yet.")
        s = self.snapshot(row["snapshot_id"])
        return {
            "id": id,
            "label": s["label"],
            "url": s["url"],
            "commit": s["commit_sha"],
            "candidate": row["candidate"],
            "exam": row["exam_code"],
            "status": v.status,
            "created": row["created"],
            "pool": len(pool),
            **viva.report(v, pool, s["url"], s["commit_sha"]),
        }

    def delete_viva(self, id: str) -> None:
        row = self.store.viva(id)
        if row is None:
            raise NotFound("That viva has already been deleted.")
        if row["exam_code"]:
            raise Forbidden("This sitting belongs to an exam. Ask your examiner to delete it.")
        self.store.delete_viva(id)

    # -------------------------------------------------------------------------- exams

    def create_exam(
        self, *, title: str, snapshot_id: str | None, limit: int, seconds: int,
        written: bool, show_report: bool,
    ) -> dict[str, str]:  # fmt: skip
        if snapshot_id:
            self.snapshot(snapshot_id)
            if not self.store.claim_for_exam(snapshot_id):
                raise Forbidden(
                    "Someone has already practised on that import. Import the project again "
                    "to get fresh questions for the exam."
                )
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        key = secrets.token_urlsafe(24)
        self.store.add_exam(
            code=code,
            now=self.now(),
            key_hash=_hash(key),
            title=title.strip(),
            snapshot_id=snapshot_id,
            settings={
                "limit": limit,
                "seconds": seconds,
                "written": written,
                "show_report": show_report,
            },
        )
        return {"code": code, "key": key}

    def exam(self, code: str) -> dict[str, Any]:
        """What a candidate may know about an exam before sitting it."""
        e = self.store.exam(code.upper())
        if e is None:
            raise NotFound("There is no exam with that code. Check the link you were given.")
        label = self.snapshot(e["snapshot_id"])["label"] if e["snapshot_id"] else None
        return {"code": e["code"], "title": e["title"], "project": label, **e["settings"]}

    def join(self, code: str, name: str, snapshot_id: str | None) -> str:
        exam = self.exam(code)
        row = self.store.exam(code.upper())
        assert row is not None
        if row["snapshot_id"]:
            snapshot_id = row["snapshot_id"]
        else:
            if not snapshot_id:
                raise ValueError("Import the project you want to be examined on first.")
            self.snapshot(snapshot_id)
            if not self.store.claim_for_exam(snapshot_id):
                raise Forbidden("That import has been used already. Import your project again.")
        return self._start(
            snapshot_id,
            Viva(
                seed=secrets.randbits(48),
                limit=exam["limit"],
                seconds=exam["seconds"],
                reveal=False,
                ask_written=exam["written"],
            ),
            exam_code=row["code"],
            candidate=name.strip(),
        )

    def _authorise(self, code: str, key: str) -> dict[str, Any]:
        e = self.store.exam(code.upper())
        # Same answer for a wrong code and a wrong key.
        if e is None or not secrets.compare_digest(_hash(key), e["key_hash"]):
            raise Forbidden("That results link is not valid.")
        return e

    def results(self, code: str, key: str) -> dict[str, Any]:
        self._authorise(code, key)
        rows = []
        pools: dict[str, list[Item]] = {}
        for r in self.store.vivas_in(code.upper()):
            sid = r["snapshot_id"]
            if sid not in pools:
                pools[sid] = [Item.from_dict(d) for d in self.store.items(sid)]
            v = Viva.from_dict(r["state"])
            est = v.estimate(pools[sid])
            verdict = measure.verdict(est)
            s = self.snapshot(sid)
            rows.append(
                {
                    "id": r["id"],
                    "candidate": r["candidate"],
                    "created": r["created"],
                    "status": v.status,
                    "label": s["label"],
                    "url": s["url"],
                    "asked": est.asked,
                    "right": sum(1 for t in v.turns if t.correct),
                    "score": round(est.score, 3),
                    "low": round(est.low, 3),
                    "high": round(est.high, 3),
                    "verdict": verdict,
                    "headline": measure.VERDICTS[verdict],
                }
            )
        return {**self.exam(code), "vivas": rows}

    def result(self, code: str, key: str, viva_id: str) -> dict[str, Any]:
        e = self._authorise(code, key)
        row = self.store.viva(viva_id)
        if row is None or row["exam_code"] != e["code"]:
            raise NotFound("That sitting is not part of this exam.")
        return self.report(viva_id, examiner=True)

    def delete_exam(self, code: str, key: str) -> None:
        self.store.delete_exam(self._authorise(code, key)["code"])

    # ---------------------------------------------------------------------- retention

    def purge(self) -> int:
        days = self.settings.retention_days
        return self.store.purge(self.now() - days * 86_400) if days > 0 else 0


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()

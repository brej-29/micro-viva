"""SQLite storage. One short-lived connection per operation, so any thread can call it."""

from __future__ import annotations

import json
import sqlite3
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS briefs (
    id       TEXT PRIMARY KEY,
    created  REAL NOT NULL,
    status   TEXT NOT NULL,          -- working | ready | failed
    stage    TEXT NOT NULL DEFAULT '',
    example  INTEGER NOT NULL DEFAULT 0,
    about    TEXT NOT NULL,          -- title, reader, note, files
    passages BLOB NOT NULL,          -- [document, sources]
    result   TEXT                    -- claims and questions, once ready
);
CREATE TABLE IF NOT EXISTS rehearsals (
    id       TEXT PRIMARY KEY,
    created  REAL NOT NULL,
    brief_id TEXT NOT NULL REFERENCES briefs(id) ON DELETE CASCADE,
    version  INTEGER NOT NULL DEFAULT 0,
    state    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS rehearsals_by_brief ON rehearsals(brief_id);
CREATE TABLE IF NOT EXISTS usage (day INTEGER PRIMARY KEY, briefs INTEGER NOT NULL);
"""


class Conflict(RuntimeError):
    """Someone else saved this rehearsal first."""


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = str(path)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    # ------------------------------------------------------------------------- briefs

    def add_brief(
        self, *, id: str, now: float, about: dict, passages: tuple[list[dict], list[dict]],
        status: str = "working", stage: str = "", result: dict | None = None, example: bool = False,
    ) -> None:  # fmt: skip
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO briefs (id,created,status,stage,example,about,passages,result)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    id, now, status, stage, int(example), json.dumps(about),
                    zlib.compress(json.dumps(passages).encode()),
                    json.dumps(result) if result else None,
                ),
            )  # fmt: skip

    def brief(self, id: str) -> dict[str, Any] | None:
        """Everything except the text of the files."""
        with self._db() as db:
            r = db.execute(
                "SELECT id,created,status,stage,example,about,result FROM briefs WHERE id=?", (id,)
            ).fetchone()
        if r is None:
            return None
        return {
            **dict(r),
            "about": json.loads(r["about"]),
            "result": json.loads(r["result"]) if r["result"] else None,
        }

    def passages(self, id: str) -> tuple[list[dict], list[dict]]:
        with self._db() as db:
            r = db.execute("SELECT passages FROM briefs WHERE id=?", (id,)).fetchone()
        return tuple(json.loads(zlib.decompress(r["passages"]))) if r else ([], [])  # type: ignore[return-value]

    def progress(self, id: str, status: str, stage: str, result: dict | None = None) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE briefs SET status=?, stage=?, result=COALESCE(?, result) WHERE id=?",
                (status, stage, json.dumps(result) if result else None, id),
            )

    def restart(self, id: str) -> bool:
        """Claim a failed brief for another try. False if someone else already did."""
        with self._db() as db:
            return bool(
                db.execute(
                    "UPDATE briefs SET status='working', stage='' WHERE id=? AND status='failed'",
                    (id,),
                ).rowcount
            )

    def fail_unfinished(self, stage: str) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE briefs SET status='failed', stage=? WHERE status='working'", (stage,)
            )

    def delete_brief(self, id: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM briefs WHERE id=? AND example=0", (id,))

    def spend(self, day: int, limit: int) -> bool:
        """Count one document against today's limit. False once it is used up."""
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO usage VALUES (?,0)", (day,))
            return bool(
                db.execute(
                    "UPDATE usage SET briefs=briefs+1 WHERE day=? AND briefs<?", (day, limit)
                ).rowcount
            )

    # --------------------------------------------------------------------- rehearsals

    def add_rehearsal(self, id: str, brief_id: str, now: float, state: dict) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO rehearsals (id,created,brief_id,state) VALUES (?,?,?,?)",
                (id, now, brief_id, json.dumps(state)),
            )

    def rehearsal(self, id: str) -> dict[str, Any] | None:
        with self._db() as db:
            r = db.execute("SELECT * FROM rehearsals WHERE id=?", (id,)).fetchone()
        return {**dict(r), "state": json.loads(r["state"])} if r else None

    def rehearsals_of(self, brief_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM rehearsals WHERE brief_id=? ORDER BY created", (brief_id,)
            ).fetchall()
        return [{**dict(r), "state": json.loads(r["state"])} for r in rows]

    def save_rehearsal(self, id: str, state: dict, version: int) -> None:
        """Save only if nobody saved since `version` was read."""
        with self._db() as db:
            r = db.execute(
                "UPDATE rehearsals SET state=?, version=version+1 WHERE id=? AND version=?",
                (json.dumps(state), id, version),
            )
        if r.rowcount != 1:
            raise Conflict("This answer was already sent. Reload the page to carry on.")

    # ---------------------------------------------------------------------- retention

    def purge(self, before: float) -> int:
        with self._db() as db:
            n = db.execute("DELETE FROM briefs WHERE created<? AND example=0", (before,)).rowcount
            n += db.execute("DELETE FROM rehearsals WHERE created<?", (before,)).rowcount
            db.execute("DELETE FROM usage WHERE day<?", (int(before // 86_400),))
        return n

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
CREATE TABLE IF NOT EXISTS snapshots (
    id       TEXT PRIMARY KEY,
    created  REAL NOT NULL,
    label    TEXT NOT NULL,
    url      TEXT,
    commit_sha TEXT,
    kind     TEXT NOT NULL,              -- import | sample
    locked   INTEGER NOT NULL DEFAULT 0, -- 1 once an exam uses it: no practising on it
    profile  TEXT NOT NULL,
    items    BLOB NOT NULL,
    names    BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS exams (
    code     TEXT PRIMARY KEY,
    created  REAL NOT NULL,
    key_hash TEXT NOT NULL,
    title    TEXT NOT NULL,
    snapshot_id TEXT REFERENCES snapshots(id),
    settings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vivas (
    id       TEXT PRIMARY KEY,
    created  REAL NOT NULL,
    updated  REAL NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES snapshots(id),
    exam_code TEXT REFERENCES exams(code),
    candidate TEXT,
    version  INTEGER NOT NULL DEFAULT 0,
    state    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS vivas_by_exam ON vivas(exam_code);
CREATE INDEX IF NOT EXISTS vivas_by_snapshot ON vivas(snapshot_id);
"""


class Conflict(RuntimeError):
    """Someone else saved this viva first."""


def _pack(value: Any) -> bytes:
    return zlib.compress(json.dumps(value, separators=(",", ":")).encode())


def _unpack(blob: bytes) -> Any:
    return json.loads(zlib.decompress(blob))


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
        try:
            with db:
                yield db
        finally:
            db.close()

    # ---------------------------------------------------------------------- snapshots

    def add_snapshot(
        self, *, id: str, now: float, label: str, url: str | None, commit: str | None, kind: str,
        profile: dict, items: list[dict], names: list[str],
    ) -> None:  # fmt: skip
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO snapshots "
                "(id,created,label,url,commit_sha,kind,profile,items,names) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    id,
                    now,
                    label,
                    url,
                    commit,
                    kind,
                    json.dumps(profile),
                    _pack(items),
                    _pack(names),
                ),
            )

    def snapshot(self, id: str) -> dict[str, Any] | None:
        """Everything except the large columns."""
        with self._db() as db:
            r = db.execute(
                "SELECT id,created,label,url,commit_sha,kind,locked,profile "
                "FROM snapshots WHERE id=?",
                (id,),
            ).fetchone()
        return {**dict(r), "profile": json.loads(r["profile"])} if r else None

    def items(self, snapshot_id: str) -> list[dict]:
        with self._db() as db:
            r = db.execute("SELECT items FROM snapshots WHERE id=?", (snapshot_id,)).fetchone()
        return _unpack(r["items"]) if r else []

    def names(self, snapshot_id: str) -> set[str]:
        with self._db() as db:
            r = db.execute("SELECT names FROM snapshots WHERE id=?", (snapshot_id,)).fetchone()
        return set(_unpack(r["names"])) if r else set()

    def claim_for_exam(self, snapshot_id: str) -> bool:
        """Reserve an import for an exam. False if anyone has already been asked about it."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            used = db.execute(
                "SELECT 1 FROM vivas WHERE snapshot_id=? LIMIT 1", (snapshot_id,)
            ).fetchone()
            r = db.execute(
                "UPDATE snapshots SET locked=1 WHERE id=? AND locked=0 AND kind='import'",
                (snapshot_id,),
            )
            if used or r.rowcount != 1:
                db.rollback()
                return False
            return True

    # -------------------------------------------------------------------------- exams

    def add_exam(
        self, *, code: str, now: float, key_hash: str, title: str, snapshot_id: str | None,
        settings: dict,
    ) -> None:  # fmt: skip
        with self._db() as db:
            db.execute(
                "INSERT INTO exams (code,created,key_hash,title,snapshot_id,settings) "
                "VALUES (?,?,?,?,?,?)",
                (code, now, key_hash, title, snapshot_id, json.dumps(settings)),
            )

    def exam(self, code: str) -> dict[str, Any] | None:
        with self._db() as db:
            r = db.execute("SELECT * FROM exams WHERE code=?", (code,)).fetchone()
        return {**dict(r), "settings": json.loads(r["settings"])} if r else None

    def delete_exam(self, code: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM vivas WHERE exam_code=?", (code,))
            db.execute("DELETE FROM exams WHERE code=?", (code,))
            _drop_unused(db, locked_only=True)

    # -------------------------------------------------------------------------- vivas

    def add_viva(
        self, *, id: str, now: float, snapshot_id: str, state: dict,
        exam_code: str | None = None, candidate: str | None = None,
    ) -> None:  # fmt: skip
        with self._db() as db:
            db.execute(
                "INSERT INTO vivas (id,created,updated,snapshot_id,exam_code,candidate,state) "
                "VALUES (?,?,?,?,?,?,?)",
                (id, now, now, snapshot_id, exam_code, candidate, json.dumps(state)),
            )

    def viva(self, id: str) -> dict[str, Any] | None:
        with self._db() as db:
            r = db.execute("SELECT * FROM vivas WHERE id=?", (id,)).fetchone()
        return {**dict(r), "state": json.loads(r["state"])} if r else None

    def save_viva(self, id: str, state: dict, version: int, now: float) -> None:
        """Save only if nobody saved since `version` was read."""
        with self._db() as db:
            r = db.execute(
                "UPDATE vivas SET state=?, updated=?, version=version+1 WHERE id=? AND version=?",
                (json.dumps(state), now, id, version),
            )
        if r.rowcount != 1:
            raise Conflict(id)

    def vivas_in(self, code: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM vivas WHERE exam_code=? ORDER BY created", (code,)
            ).fetchall()
        return [{**dict(r), "state": json.loads(r["state"])} for r in rows]

    def delete_viva(self, id: str) -> None:
        """Remove a sitting, and the imported code behind it if nothing else uses it."""
        with self._db() as db:
            r = db.execute("SELECT snapshot_id FROM vivas WHERE id=?", (id,)).fetchone()
            if r is None:
                return
            db.execute("DELETE FROM vivas WHERE id=?", (id,))
            _drop_unused(db, only=r["snapshot_id"])

    # ---------------------------------------------------------------------- retention

    def purge(self, before: float) -> int:
        """Delete everything older than the retention period."""
        with self._db() as db:
            n = db.execute(
                "DELETE FROM vivas WHERE created<? "
                "OR exam_code IN (SELECT code FROM exams WHERE created<?)",
                (before, before),
            ).rowcount
            n += db.execute("DELETE FROM exams WHERE created<?", (before,)).rowcount
            n += _drop_unused(db, before=before)
        return n


def _drop_unused(
    db: sqlite3.Connection, *, only: str | None = None, before: float | None = None,
    locked_only: bool = False,
) -> int:  # fmt: skip
    sql = (
        "DELETE FROM snapshots WHERE kind='import' "
        "AND id NOT IN (SELECT snapshot_id FROM vivas) "
        "AND id NOT IN (SELECT snapshot_id FROM exams WHERE snapshot_id IS NOT NULL)"
    )
    args: list[Any] = []
    if only is not None:
        sql += " AND id=?"
        args.append(only)
    if before is not None:
        sql += " AND created<?"
        args.append(before)
    if locked_only:
        sql += " AND locked=1"
    return db.execute(sql, args).rowcount

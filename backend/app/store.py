"""SQLite persistence (D5).

Division of labour with LangGraph (see PLANNING/RESOLUTIONS.md R1):

  * LangGraph's SqliteSaver owns *in-flight* graph state — the paused continuation of a viva
    that is waiting for a human answer.
  * This module owns the *durable domain records* — artifacts, session metadata and completed
    verification results. Those need to be queryable by something other than a thread id.

Both live in the same SQLite file, which keeps setup to zero. In production the first would move
to Redis (ephemeral, TTL) and the second to Postgres (durable, queryable) — a connection-string
change, not a rewrite.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from . import settings
from .models import Artifact, VivaResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS artifacts (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    description   TEXT NOT NULL,
    skills        TEXT NOT NULL,          -- json array
    repository_url TEXT,
    files         TEXT NOT NULL,          -- json array
    ai_usage_mode TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id             TEXT PRIMARY KEY,
    artifact_id    TEXT NOT NULL REFERENCES artifacts(id),
    status         TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    completed_at   TEXT,
    questions_asked INTEGER NOT NULL DEFAULT 0,
    difficulty     INTEGER NOT NULL DEFAULT 2,
    model_version  TEXT NOT NULL,
    transcript     TEXT NOT NULL DEFAULT '[]'   -- json: turns, for inspection/debugging
);

CREATE TABLE IF NOT EXISTS results (
    session_id     TEXT PRIMARY KEY REFERENCES sessions(id),
    score          REAL NOT NULL,
    confidence     REAL NOT NULL,
    alignment      TEXT NOT NULL,
    max_difficulty INTEGER NOT NULL,
    recommendation TEXT NOT NULL,
    payload        TEXT NOT NULL,          -- json: full VivaResult
    created_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_artifact ON sessions(artifact_id);
CREATE INDEX IF NOT EXISTS idx_results_reco ON results(recommendation);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    settings.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


# --------------------------------------------------------------------------- artifacts


def upsert_artifact(conn: sqlite3.Connection, a: Artifact) -> None:
    conn.execute(
        """INSERT INTO artifacts (id,title,description,skills,repository_url,files,ai_usage_mode)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET
             title=excluded.title, description=excluded.description, skills=excluded.skills,
             repository_url=excluded.repository_url, files=excluded.files,
             ai_usage_mode=excluded.ai_usage_mode""",
        (
            a.id, a.title, a.description, json.dumps(a.skills),
            a.repository_url, json.dumps(a.files), a.ai_usage_mode.value,
        ),
    )
    conn.commit()


def _row_to_artifact(r: sqlite3.Row) -> Artifact:
    return Artifact(
        id=r["id"], title=r["title"], description=r["description"],
        skills=json.loads(r["skills"]), repository_url=r["repository_url"],
        files=json.loads(r["files"]), ai_usage_mode=r["ai_usage_mode"],
    )


def get_artifact(conn: sqlite3.Connection, artifact_id: str) -> Artifact | None:
    r = conn.execute("SELECT * FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
    return _row_to_artifact(r) if r else None


def list_artifacts(conn: sqlite3.Connection) -> list[Artifact]:
    return [_row_to_artifact(r) for r in conn.execute("SELECT * FROM artifacts ORDER BY id")]


# --------------------------------------------------------------------------- sessions


def create_session(conn: sqlite3.Connection, session_id: str, artifact_id: str,
                   model_version: str) -> None:
    conn.execute(
        """INSERT INTO sessions (id,artifact_id,status,created_at,model_version)
           VALUES (?,?,?,?,?)""",
        (session_id, artifact_id, "active", _now(), model_version),
    )
    conn.commit()


def update_session(conn: sqlite3.Connection, session_id: str, *, status: str | None = None,
                   questions_asked: int | None = None, difficulty: int | None = None,
                   transcript: list[dict[str, Any]] | None = None) -> None:
    sets, vals = [], []
    if status is not None:
        sets.append("status=?"); vals.append(status)
        if status in ("complete", "terminated_early"):
            sets.append("completed_at=?"); vals.append(_now())
    if questions_asked is not None:
        sets.append("questions_asked=?"); vals.append(questions_asked)
    if difficulty is not None:
        sets.append("difficulty=?"); vals.append(difficulty)
    if transcript is not None:
        sets.append("transcript=?"); vals.append(json.dumps(transcript, default=str))
    if not sets:
        return
    vals.append(session_id)
    conn.execute(f"UPDATE sessions SET {','.join(sets)} WHERE id=?", vals)
    conn.commit()


def get_session(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    return dict(r) if r else None


# --------------------------------------------------------------------------- results


def save_result(conn: sqlite3.Connection, result: VivaResult) -> None:
    conn.execute(
        """INSERT INTO results
             (session_id,score,confidence,alignment,max_difficulty,recommendation,payload,created_at)
           VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT(session_id) DO UPDATE SET
             score=excluded.score, confidence=excluded.confidence, alignment=excluded.alignment,
             max_difficulty=excluded.max_difficulty, recommendation=excluded.recommendation,
             payload=excluded.payload""",
        (
            result.session_id, result.score, result.confidence, result.evidence_alignment.value,
            result.max_difficulty_reached, result.recommendation.value,
            result.model_dump_json(), _now(),
        ),
    )
    conn.commit()


def get_result(conn: sqlite3.Connection, session_id: str) -> VivaResult | None:
    r = conn.execute("SELECT payload FROM results WHERE session_id=?", (session_id,)).fetchone()
    return VivaResult.model_validate_json(r["payload"]) if r else None

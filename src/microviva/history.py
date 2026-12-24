"""What you have already shown you understand, tied to the exact code you showed it on.

An answer about a function is evidence only for as long as that function stays the same. Records
carry the function's fingerprint, so editing its logic makes them stale, while reformatting it or
editing its neighbours does not.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from .source import Project

FOLDER = ".microviva"


@dataclass(frozen=True)
class Record:
    at: str
    item: str
    kind: str
    function: str
    fingerprint: str
    difficulty: float
    guess: float
    correct: bool
    unsure: bool = False


def folder(root: Path) -> Path:
    path = root / FOLDER
    path.mkdir(exist_ok=True)
    ignore = path / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")   # yours, not your team's
    return path


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def append(root: Path, record: Record) -> None:
    with (folder(root) / "history.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(record)) + "\n")


def load(root: Path) -> list[Record]:
    path = root / FOLDER / "history.jsonl"
    if not path.exists():
        return []
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            records.append(Record(**json.loads(line)))
        except (ValueError, TypeError):
            continue   # a truncated last line, or a newer version's format
    return records


def split(records: list[Record], project: Project) -> tuple[list[Record], list[Record]]:
    """(still true of the code as it is now, stale). The latest answer to an item wins."""
    latest = {r.item: r for r in records}
    current: list[Record] = []
    stale: list[Record] = []
    for r in latest.values():
        fn = project.functions.get(r.function)
        (current if fn and fn.fingerprint == r.fingerprint else stale).append(r)
    return current, stale

"""Every setting the server reads from its environment, in one place."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


def _text(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


@dataclass(frozen=True)
class Settings:
    db_path: Path = field(default_factory=lambda: Path(_text("DB_PATH", "data/microviva.db")))
    retention_days: int = field(default_factory=lambda: _int("RETENTION_DAYS", 7))

    # Any OpenAI-compatible chat endpoint. A Gemini key on its own is enough.
    model_url: str = field(
        default_factory=lambda: _text(
            "MODEL_URL", GEMINI if _text("GEMINI_API_KEY") else ""
        ).rstrip("/")
    )
    model_key: str = field(default_factory=lambda: _text("MODEL_KEY", _text("GEMINI_API_KEY")))
    model: str = field(
        default_factory=lambda: _text(
            "MODEL", "gemini-flash-latest" if _text("GEMINI_API_KEY") else ""
        )
    )
    model_timeout_s: int = field(default_factory=lambda: _int("MODEL_TIMEOUT_S", 120))
    model_parallel: int = field(default_factory=lambda: _int("MODEL_PARALLEL", 3))
    # Characters of document sent in one request. Four characters are about one token.
    model_window: int = field(default_factory=lambda: _int("MODEL_WINDOW", 60_000))

    max_file_mb: int = field(default_factory=lambda: _int("MAX_FILE_MB", 15))
    max_files: int = field(default_factory=lambda: _int("MAX_FILES", 10))
    max_document_chars: int = field(default_factory=lambda: _int("MAX_DOCUMENT_CHARS", 200_000))

    # What visitors may spend. The daily figure covers everyone together.
    documents_per_hour: int = field(default_factory=lambda: _int("DOCUMENTS_PER_HOUR", 6))
    answers_per_hour: int = field(default_factory=lambda: _int("ANSWERS_PER_HOUR", 120))
    documents_per_day: int = field(default_factory=lambda: _int("DOCUMENTS_PER_DAY", 200))

    web_dist: Path = field(
        default_factory=lambda: Path(
            _text("WEB_DIST", str(Path(__file__).resolve().parents[1] / "web" / "dist"))
        )
    )

    @property
    def model_ready(self) -> bool:
        return bool(self.model_url and self.model)

    @property
    def model_host(self) -> str:
        """Where documents are sent, to tell people before they upload one."""
        return urlsplit(self.model_url).hostname or ""

    @property
    def model_is_local(self) -> bool:
        host = self.model_host
        return host in ("localhost", "127.0.0.1", "::1", "host.docker.internal") or (
            "." not in host and bool(host)
        )

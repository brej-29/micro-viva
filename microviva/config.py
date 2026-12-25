"""Every setting the server reads from its environment, in one place."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    return raw in ("1", "true", "yes", "on") if raw else default


@dataclass(frozen=True)
class Settings:
    db_path: Path = field(default_factory=lambda: Path(os.getenv("DB_PATH", "data/microviva.db")))
    retention_days: int = field(default_factory=lambda: _int("RETENTION_DAYS", 30))

    # Import limits. These bound memory and CPU for a single untrusted archive.
    max_archive_mb: int = field(default_factory=lambda: _int("MAX_ARCHIVE_MB", 30))
    max_source_mb: int = field(default_factory=lambda: _int("MAX_SOURCE_MB", 25))
    max_files: int = field(default_factory=lambda: _int("MAX_FILES", 1500))
    imports_per_hour: int = field(default_factory=lambda: _int("IMPORTS_PER_HOUR", 20))
    max_concurrent_imports: int = field(default_factory=lambda: _int("MAX_CONCURRENT_IMPORTS", 2))

    # Optional. Raises GitHub's anonymous API limit, which pull request imports use.
    github_token: str = field(default_factory=lambda: os.getenv("GITHUB_TOKEN", "").strip())
    allow_private_repos: bool = field(default_factory=lambda: _bool("ALLOW_PRIVATE_REPOS"))

    # Optional. Any OpenAI-compatible chat endpoint. Only ever comments on written answers.
    llm_base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", "").rstrip("/"))
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", "").strip())
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "").strip())
    llm_timeout_s: int = field(default_factory=lambda: _int("LLM_TIMEOUT_S", 30))

    web_dist: Path = field(
        default_factory=lambda: Path(
            os.getenv("WEB_DIST", str(Path(__file__).resolve().parents[1] / "web" / "dist"))
        )
    )

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)

"""Test fixtures.

Every test runs against FakeLLM: no API key, no network, no cost, no flake. That is the whole
point of D13 tier 1 — the mandated failure cases (malformed output, timeout) cannot be provoked
reliably from a real provider, and a test suite that needs a key is a test suite nobody runs.
"""

import contextlib
import os
import tempfile
import uuid
from pathlib import Path

import pytest

# Must be set before anything under backend.app is imported — settings reads env at import time.
os.environ["DB_PATH"] = str(
    Path(tempfile.gettempdir()) / f"microviva_import_{uuid.uuid4().hex[:8]}.sqlite"
)
os.environ["LLM_PROVIDER"] = "fake"
# Exercise the transient-retry path without paying its wall-clock cost.
os.environ["LLM_RETRY_BACKOFF_S"] = "0.01"


@pytest.fixture
def engine():
    """A fresh Engine on its own database file, so sessions never leak between tests."""
    from backend.app import seed, settings
    from backend.app.llm.fake import FakeLLM
    from backend.app.orchestrator import Engine

    path = Path(tempfile.gettempdir()) / f"microviva_{uuid.uuid4().hex[:8]}.sqlite"
    settings.DB_PATH = path
    eng = Engine(client=FakeLLM())
    seed.seed(eng.conn)
    yield eng
    eng.conn.close()
    # Windows keeps a handle on the SQLite file briefly after close. A leftover temp file is
    # not a test failure.
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)


@pytest.fixture
def artifact():
    from backend.app.seed import ARTIFACTS

    return next(a for a in ARTIFACTS if a.id == "expense_tracker")


@pytest.fixture
def thin_artifact():
    from backend.app.seed import ARTIFACTS

    return next(a for a in ARTIFACTS if a.id == "thin_portfolio")


STRONG_ANSWER = (
    "I validated the JWT in a FastAPI dependency because every protected route needs it. "
    "When an expired token reaches it the decode raises and I return 401, and the frontend "
    "uses that to hit the refresh endpoint which checks a rotation table in PostgreSQL."
)
WEAK_ANSWER = "I just used best practices, it is the usual standard stuff for this kind of thing."
MISMATCH_ANSWER = "I used Kafka for asynchronous processing of the summary rebuilds."

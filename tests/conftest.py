from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from microviva import codemap, ingest, questions
from microviva.api import create_app
from microviva.config import Settings
from microviva.service import Service

ROOT = Path(__file__).resolve().parents[1]


def make_zip(files: dict[str, str | bytes], comment: bytes = b"") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
        z.comment = comment
    return buffer.getvalue()


@pytest.fixture(scope="session")
def own_source() -> ingest.Source:
    return ingest.from_directory(ROOT / "microviva", Settings())


@pytest.fixture(scope="session")
def own_code(own_source) -> codemap.CodeMap:
    return codemap.build(own_source)


@pytest.fixture(scope="session")
def pool(own_code) -> list[questions.Item]:
    return questions.generate(own_code, seed=7)


@pytest.fixture(scope="session")
def project_zip() -> bytes:
    return make_zip({f"app/{p.name}": p.read_text() for p in (ROOT / "microviva").glob("*.py")})


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def svc(tmp_path, clock) -> Service:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>app</html>")
    (dist / "assets" / "a.js").write_text("1")
    (tmp_path / "secret.txt").write_text("secret")
    settings = Settings(db_path=tmp_path / "t.db", web_dist=dist, github_token="", llm_base_url="")
    return Service(settings, clock=clock)


@pytest.fixture
def client(svc) -> TestClient:
    return TestClient(create_app(svc=svc))

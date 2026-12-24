from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

import microviva
from microviva import bank, engine, source

DEMO = Path(microviva.__file__).parent / "demo"


@pytest.fixture
def write(tmp_path):
    """Create a project from {path: text} and return its root."""
    def make(files: dict[str, str]) -> Path:
        for name, text in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return tmp_path
    return make


@pytest.fixture(scope="session")
def demo(tmp_path_factory):
    """The bundled project and a question bank built from it, once for the whole run."""
    root = tmp_path_factory.mktemp("demo") / "parking"
    shutil.copytree(DEMO, root, ignore=shutil.ignore_patterns("__pycache__"))
    project = source.load(root)
    with engine.Engine(project, sys.executable) as eng:
        made = bank.build(project, eng, seconds=45)
    return project, made


@pytest.fixture
def examine(write):
    """Build a bank from {path: text}."""
    def make(files: dict[str, str], **options):
        project = source.load(write(files))
        with engine.Engine(project, sys.executable) as eng:
            return project, bank.build(project, eng, seconds=20, **options)
    return make

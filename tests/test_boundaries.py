"""The promise that no model decides a mark, held by the build instead of by good intentions."""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "microviva"
FORBIDDEN = {"httpx", "written", "time", "datetime", "store", "api", "service", "sqlite3", "config"}


def imports(path: Path) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            out |= {(node.module or "").split(".")[0], *(a.name for a in node.names)}
    return out


@pytest.mark.parametrize("module", ["questions.py", "mutate.py", "measure.py", "viva.py"])
def test_questions_and_marks_cannot_reach_a_model_or_a_clock(module):
    assert not imports(APP / module) & FORBIDDEN


def test_only_two_modules_use_the_network():
    users = {p.name for p in APP.glob("*.py") if "httpx" in imports(p)}
    assert users == {"ingest.py", "written.py"}


def test_imported_code_is_never_run():
    for p in APP.glob("*.py"):
        for node in ast.walk(ast.parse(p.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec", "compile"}, p.name
        assert not imports(p) & {"subprocess", "runpy", "pickle"}, p.name

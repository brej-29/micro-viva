"""The promise that plain code makes the decisions, held by the build."""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "microviva"
FORBIDDEN = {"httpx", "model", "time", "datetime", "random", "store", "api", "service", "config"}


def imports(path: Path) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            out |= {(node.module or "").split(".")[0], *(a.name for a in node.names)}
    return out


@pytest.mark.parametrize("module", ["rules.py", "numbers.py", "text.py"])
def test_decisions_cannot_reach_a_model_or_a_clock(module):
    assert not imports(APP / module) & FORBIDDEN


def test_only_one_module_uses_the_network():
    assert {p.name for p in APP.glob("*.py") if "httpx" in imports(p)} == {"model.py"}


def test_nothing_from_a_file_is_run():
    for p in APP.glob("*.py"):
        for node in ast.walk(ast.parse(p.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec", "compile"}, p.name
        assert not imports(p) & {"subprocess", "runpy", "pickle"}, p.name

"""Architectural boundaries, enforced by tests rather than by convention.

The central claim of this project is that the model does language and the code makes decisions.
That claim is only worth anything if something stops it from quietly eroding — the easiest way
for a system like this to rot is for one `if` that needs an LLM opinion to sneak into the policy.

So the separation is a test. If someone imports an LLM into `policy.py`, CI says no.
"""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "backend" / "app"

# The decision layer. These three files compute every number and every branch in the system.
PURE_MODULES = ["policy.py", "scoring.py", "alignment.py"]

FORBIDDEN = ("llm", "langgraph", "langchain", "google", "openai", "anthropic", "httpx",
             "requests", "sqlite3")


def imported_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module.split(".")[0])
            names.update(a.name.split(".")[0] for a in node.names)
    return names


@pytest.mark.parametrize("module", PURE_MODULES)
def test_decision_layer_imports_no_model_and_no_framework(module):
    """policy / scoring / alignment must not reach the LLM, the graph, or the database."""
    offending = imported_names(APP / module) & set(FORBIDDEN)
    assert not offending, (
        f"{module} imports {sorted(offending)}. The decision layer must stay pure — "
        "if it needs a model's opinion, that opinion is an input, not a dependency."
    )


@pytest.mark.parametrize("module", PURE_MODULES)
def test_decision_layer_does_no_io(module):
    """No file, network or clock access — these functions must be reproducible."""
    source = (APP / module).read_text(encoding="utf-8")
    tree = ast.parse(source)
    called = {
        node.func.id for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert not (called & {"open", "print", "input"}), f"{module} performs I/O"
    assert "import time" not in source and "datetime" not in source, (
        f"{module} depends on the clock, so its output is not reproducible"
    )


def test_the_model_never_authors_a_score():
    """`scoring.compute_score` takes turn data only — there is no seam for a model to supply one."""
    import inspect

    from backend.app import scoring

    params = set(inspect.signature(scoring.compute_score).parameters)
    assert params == {"turns"}


def test_the_evaluator_role_cannot_set_artifact_support():
    """The model extracts claims; alignment.py decides whether the artifact supports them.

    The schema the model fills in has no `artifact_support` field at all, so it cannot volunteer
    one even if the prompt drifts.
    """
    from backend.app.llm.roles import _RawClaim

    assert set(_RawClaim.model_fields) == {"text", "entities"}


def test_the_policy_is_the_only_thing_that_picks_a_question_spec():
    """The generator receives a QuestionSpec and returns wording. It cannot change the subject."""
    import inspect

    from backend.app.llm import roles

    source = inspect.getsource(roles.generate_question)
    assert "topic=spec.topic" in source and "difficulty=spec.difficulty" in source, (
        "generate_question must take topic and difficulty from the spec, not from the model"
    )


def test_graph_routing_delegates_to_the_policy():
    """The conditional edge reads a verdict the policy already produced; it does not re-decide."""
    source = (APP / "graph.py").read_text(encoding="utf-8")
    assert "policy.next_action(" in source

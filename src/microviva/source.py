"""Find the functions in a project, and what we can know about them without running anything."""

from __future__ import annotations

import ast
import hashlib
import os
import re
import subprocess
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {
    "tests", "test", "testing", "docs", "doc", "examples", "example", "benchmarks", "node_modules",
    "build", "dist", "site-packages", "venv", "env", "__pycache__", "scripts", "tools",
}
SKIP_FILES = {"setup.py", "conftest.py", "noxfile.py", "tasks.py", "__main__.py"}

#: Decorators that leave "what does this call return?" a question about the body alone.
TRANSPARENT_DECORATORS = {"staticmethod", "classmethod", "property", "cache", "lru_cache",
                          "cached_property", "override", "final"}


#: Marks a function that picks what to call at run time, so it could reach anything.
ANYTHING = "*"

#: Syntax that calls a method without naming it.
IMPLICIT: dict[type[ast.AST], tuple[str, ...]] = {
    ast.Add: ("__add__", "__radd__", "__iadd__"), ast.Sub: ("__sub__", "__rsub__", "__isub__"),
    ast.Mult: ("__mul__", "__rmul__"), ast.Div: ("__truediv__", "__rtruediv__"),
    ast.FloorDiv: ("__floordiv__",), ast.Mod: ("__mod__",), ast.BitAnd: ("__and__", "__rand__"),
    ast.BitOr: ("__or__", "__ror__", "__ior__"), ast.BitXor: ("__xor__",),
    ast.Invert: ("__invert__",), ast.USub: ("__neg__",),
    ast.Eq: ("__eq__", "__hash__"), ast.NotEq: ("__ne__", "__eq__"),
    ast.Lt: ("__lt__", "__gt__"), ast.Gt: ("__gt__", "__lt__"),
    ast.LtE: ("__le__", "__ge__"), ast.GtE: ("__ge__", "__le__"),
    ast.In: ("__contains__", "__iter__", "__eq__", "__hash__"),
    ast.NotIn: ("__contains__", "__iter__", "__eq__", "__hash__"),
    ast.Subscript: ("__getitem__", "__setitem__", "__delitem__", "__missing__", "__hash__"),
    ast.For: ("__iter__", "__next__", "__getitem__"),
    ast.comprehension: ("__iter__", "__next__", "__getitem__"),
    ast.With: ("__enter__", "__exit__"), ast.FormattedValue: ("__str__", "__format__", "__repr__"),
    ast.If: ("__bool__", "__len__"), ast.IfExp: ("__bool__", "__len__"),
    ast.While: ("__bool__", "__len__"), ast.BoolOp: ("__bool__", "__len__"),
    ast.Not: ("__bool__", "__len__"), ast.Attribute: ("__getattr__", "__getattribute__"),
}
BUILTINS = {
    "str": ("__str__", "__repr__"), "repr": ("__repr__",), "print": ("__str__", "__repr__"),
    "format": ("__format__", "__str__"), "join": ("__iter__",), "hash": ("__hash__",),
    "set": ("__iter__", "__hash__", "__eq__"), "dict": ("__iter__", "__hash__"),
    "sorted": ("__iter__", "__lt__"), "sort": ("__lt__",), "min": ("__iter__", "__lt__"),
    "max": ("__iter__", "__gt__", "__lt__"), "sum": ("__iter__", "__add__", "__radd__"),
    "list": ("__iter__", "__len__"), "tuple": ("__iter__", "__len__"), "len": ("__len__",),
    "iter": ("__iter__",), "next": ("__next__",), "bool": ("__bool__", "__len__"),
    "int": ("__int__", "__index__"), "float": ("__float__",), "map": ("__iter__",),
    "filter": ("__iter__",), "zip": ("__iter__",), "enumerate": ("__iter__",),
    "any": ("__iter__",), "all": ("__iter__",), "reversed": ("__reversed__",),
}


def mentions(node: ast.AST) -> frozenset[str]:
    """Every name through which this code might end up calling something."""
    names: set[str] = set()
    for n in ast.walk(node):
        names.update(IMPLICIT.get(type(n), ()))
        if isinstance(n, ast.Call):
            called = getattr(n.func, "id", getattr(n.func, "attr", ""))
            if called in ("eval", "exec", "globals", "import_module") or (
                    called == "getattr" and len(n.args) > 1
                    and not isinstance(n.args[1], ast.Constant)):
                names.add(ANYTHING)
            elif called == "getattr" and len(n.args) > 1:
                names.add(str(n.args[1].value))   # type: ignore[attr-defined]
            if called[:1].isupper() or called in ("cls", "super", "type", "__class__"):
                names |= {"__init__", "__new__", "__post_init__"}   # possibly an inherited one
            names |= {"__call__", *BUILTINS.get(called, ())}
        elif isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.Attribute):
            names.add(n.attr)
    return frozenset(names)


@dataclass(frozen=True)
class Function:
    """One top-level function or method. `key` is stable across edits to the rest of the file."""

    path: str            # relative to the project root, posix separators
    qualname: str        # "Cart.total"
    first_line: int      # first decorator line, which is what code objects report
    def_line: int
    end_line: int
    source: str          # exact text, first_line..end_line
    fingerprint: str     # changes when the logic changes, not when it is reformatted
    branches: int
    exits: tuple[tuple[int, int], ...]  # (first, last) line of every `return` and `raise`
    loop_lines: tuple[int, ...]       # first body line of every loop
    calls: frozenset[str]             # names this body refers to, or calls through syntax
    replayable: bool                  # a plain call we can run again in isolation
    cached: bool                      # one test's call can answer for another's

    @property
    def key(self) -> str:
        return f"{self.path}::{self.qualname}"

    @property
    def name(self) -> str:
        return self.qualname.rsplit(".", 1)[-1]


@dataclass
class Project:
    root: Path
    functions: dict[str, Function] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)
    constants: dict[str, dict[str, str]] = field(default_factory=dict)   # path -> name -> source

    def __post_init__(self) -> None:
        self._by_name: dict[str, list[str]] = {}
        for f in self.functions.values():
            self._by_name.setdefault(f.name, []).append(f.key)
            if f.name == "__init__":
                self._by_name.setdefault(f.qualname.split(".")[-2], []).append(f.key)
        self._tables: dict[str, set[str]] = {}
        for names in self.constants.values():
            for name, text in names.items():
                self._tables.setdefault(name, set()).update(re.findall(r"[A-Za-z_]\w*", text))

    def context(self, key: str) -> dict[str, list[dict[str, object]]]:
        """What else a reader needs on screen: the constants and helpers this function uses."""
        fn = self.functions[key]
        constants: list[dict[str, object]] = []
        helpers: list[dict[str, object]] = []
        for name in sorted(fn.calls):
            here = self.constants.get(fn.path, {})
            home = fn.path if name in here else next(
                (p for p, names in self.constants.items() if name.isupper() and name in names),
                None)
            if home:
                constants.append({"path": home, "source": self.constants[home][name]})
            found = [k for k in self._by_name.get(name, ()) if k != key]
            # An ambiguous name would show the reader the wrong code.
            if len(found) == 1 and not name.startswith("__"):
                f = self.functions[found[0]]
                helpers.append({"path": f.path, "name": f.qualname, "first_line": f.first_line,
                                "source": f.source})
        return {"constants": constants, "helpers": helpers[:6]}

    def static_reach(self, start: str) -> set[str]:
        """Everything `start` could conceivably lead to, matching callees by bare name.

        Deliberately over-approximates: it is only used to rule wrong answers out, and offering a
        "wrong" answer that is secretly right is the one mistake a question must not make.
        """
        seen, queue = {start}, deque([start])
        while queue:
            fn = self.functions[queue.popleft()]
            if ANYTHING in fn.calls:
                return set(self.functions)
            names = set(fn.calls)
            for name in fn.calls & self._tables.keys():
                names |= self._tables[name]   # `HANDLERS[kind](x)` reaches whatever is in HANDLERS
            for name in names:
                for key in self._by_name.get(name, ()):
                    if key not in seen:
                        seen.add(key)
                        queue.append(key)
        return seen


class _Body(ast.NodeVisitor):
    """Walks one function without wandering into the functions nested inside it."""

    def __init__(self) -> None:
        self.branches = 0
        self.exits: list[tuple[int, int]] = []
        self.loops: list[int] = []
        self.is_generator = False

    def _skip(self, node: ast.AST) -> None:
        return

    visit_FunctionDef = visit_AsyncFunctionDef = visit_Lambda = visit_ClassDef = _skip

    def visit_Return(self, node: ast.Return) -> None:
        self.exits.append((node.lineno, node.end_lineno or node.lineno))
        self.generic_visit(node)

    def visit_Raise(self, node: ast.Raise) -> None:
        self.exits.append((node.lineno, node.end_lineno or node.lineno))
        self.generic_visit(node)

    def visit_Yield(self, node: ast.AST) -> None:
        self.is_generator = True

    visit_YieldFrom = visit_Await = visit_Yield

    def _branch(self, node: ast.AST) -> None:
        self.branches += 1
        self.generic_visit(node)

    visit_If = visit_IfExp = visit_ExceptHandler = visit_comprehension = visit_match_case = _branch

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.branches += len(node.values) - 1
        self.generic_visit(node)

    def _loop(self, node: ast.For | ast.While) -> None:
        self.branches += 1
        self.loops.append(node.body[0].lineno)
        self.generic_visit(node)

    visit_For = visit_While = _loop


def _decorator_name(node: ast.expr) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def fingerprint(node: ast.AST) -> str:
    """Hash of the logic: comments, formatting and docstrings do not count as a change."""
    clone = ast.parse(ast.unparse(node)).body[0]
    body = getattr(clone, "body", [])
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body[:] = body[1:] or [ast.Pass()]
    return hashlib.sha256(ast.dump(clone).encode()).hexdigest()[:16]


def _function(path: str, node: ast.FunctionDef | ast.AsyncFunctionDef, prefix: str,
              lines: list[str]) -> Function:
    first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
    end = node.end_lineno or node.lineno
    body = _Body()
    for stmt in node.body:
        body.visit(stmt)
    decorators = {_decorator_name(d) for d in node.decorator_list}
    return Function(
        path=path, qualname=prefix + node.name, first_line=first, def_line=node.lineno,
        end_line=end, source="\n".join(lines[first - 1:end]), fingerprint=fingerprint(node),
        branches=body.branches, exits=tuple(sorted(set(body.exits))),
        loop_lines=tuple(sorted(set(body.loops))), calls=mentions(node),
        replayable=(isinstance(node, ast.FunctionDef) and not body.is_generator
                    and decorators <= TRANSPARENT_DECORATORS),
        cached=bool(decorators & {"cache", "lru_cache", "cached_property"}),
    )


def functions_in(path: str, text: str) -> list[Function]:
    lines = text.split("\n")   # not splitlines(): `ast` does not count form feeds as newlines
    found: list[Function] = []

    def visit(nodes: list[ast.stmt], prefix: str) -> None:
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.append(_function(path, node, prefix, lines))
            elif isinstance(node, ast.ClassDef):
                visit(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, (ast.If, ast.Try)):
                visit(node.body, prefix)   # version checks and optional imports
                visit(node.orelse, prefix)

    visit(ast.parse(text).body, "")
    # Redefinitions (overloads, version branches) share a qualname. The last one wins at runtime.
    return list({f.qualname: f for f in found}.values())


def constants_in(text: str) -> dict[str, str]:
    """Short module-level assignments, which functions often lean on without showing."""
    lines, found = text.split("\n"), {}
    for node in ast.parse(text).body:
        targets = node.targets if isinstance(node, ast.Assign) else \
            [node.target] if isinstance(node, ast.AnnAssign) and node.value else []
        end = getattr(node, "end_lineno", None) or 0
        for target in targets:
            if isinstance(target, ast.Name) and end - node.lineno < 25:
                found[target.id] = "\n".join(lines[node.lineno - 1:end])
    return found


def _git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                             timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def _is_test(name: str) -> bool:
    return name.startswith("test_") or name.endswith("_test.py") or name == "tests.py"


def python_files(root: Path) -> list[str]:
    """Source files worth asking about: no tests, vendored environments or build output."""
    listed = _git(root, "ls-files", "-co", "--exclude-standard", "*.py")
    if listed:
        candidates = [c for c in listed.splitlines() if (root / c).is_file()]
    else:
        candidates = []
        for here, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            candidates += [(Path(here) / f).relative_to(root).as_posix()
                           for f in files if f.endswith(".py")]
    keep = []
    for rel in candidates:
        parts = rel.split("/")
        if any(p in SKIP_DIRS or p.startswith(".") for p in parts[:-1]):
            continue
        if parts[-1] in SKIP_FILES or _is_test(parts[-1]):
            continue
        keep.append(rel)
    return sorted(keep)


def load(root: Path) -> Project:
    functions: dict[str, Function] = {}
    texts: dict[str, str] = {}
    constants: dict[str, dict[str, str]] = {}
    for rel in python_files(root):
        try:
            text = (root / rel).read_text(encoding="utf-8")
            found = functions_in(rel, text)
        except (SyntaxError, UnicodeDecodeError, ValueError, RecursionError):
            continue   # a template or another Python version's syntax; nothing to ask about
        texts[rel] = text
        constants[rel] = constants_in(text)
        functions.update({f.key: f for f in found})
    return Project(root=root, functions=functions, texts=texts, constants=constants)


def changed_since(root: Path, ref: str) -> dict[str, set[int]]:
    """Lines added or modified since `ref`, including uncommitted work, by file."""
    if _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}") is None:
        raise ValueError(f"{ref!r} is not a commit in {root}")
    # Compare with the merge base, so a branch is not asked about work merged after it forked.
    base = (_git(root, "merge-base", ref, "HEAD") or ref).strip()
    diff = _git(root, "diff", "--unified=0", "--no-color", "--no-ext-diff", "--relative", base,
                "--", "*.py") or ""
    changed: dict[str, set[int]] = {}
    current: set[int] = set()
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = line[4:].strip()
            current = changed.setdefault(name[2:], set()) if name.startswith("b/") else set()
        elif line.startswith("@@"):
            start, _, count = line.split("+", 1)[1].split(" ", 1)[0].partition(",")
            # A pure deletion has count 0: attribute it to the line it was removed after.
            current.update(range(int(start), int(start) + max(1, int(count or 1))))
    for rel in (_git(root, "ls-files", "-o", "--exclude-standard", "*.py") or "").splitlines():
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        changed[rel] = set(range(1, len(text.splitlines()) + 1))
    return changed


def touched(project: Project, changed: dict[str, set[int]]) -> set[str]:
    return {f.key for f in project.functions.values()
            if changed.get(f.path, set()) & set(range(f.first_line, f.end_line + 1))}

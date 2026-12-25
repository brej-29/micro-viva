"""A map of the code: every function, what it calls, what each file imports.

Built from syntax trees alone. No code is run and no types are resolved, so anything the map
cannot be certain of is left out instead of guessed.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from tree_sitter import Node, Tree

from . import languages
from .ingest import Source
from .languages import Language, text, walk

_BRANCHES = {
    "if_statement", "elif_clause", "for_statement", "while_statement", "except_clause",
    "conditional_expression", "ternary_expression", "switch_case", "catch_clause", "match_arm",
    "for_in_statement", "boolean_operator", "enhanced_for_statement", "if_expression",
    "match_expression", "for_expression", "while_expression", "expression_case", "case_clause",
    "communication_case", "switch_block_statement_group",
}  # fmt: skip


@dataclass
class Unit:
    """One function or method."""

    path: str
    name: str
    qualname: str
    language: str
    start: int  # first line, counted from 1
    end: int
    start_byte: int
    end_byte: int
    calls: frozenset[str]
    branches: int

    @property
    def lines(self) -> int:
        return self.end - self.start + 1

    @property
    def key(self) -> str:
        return f"{self.path}:{self.start}"

    def overlaps(self, other: Unit) -> bool:
        return self.path == other.path and self.start <= other.end and other.start <= self.end


@dataclass
class CodeMap:
    source: Source
    units: list[Unit]
    imports: dict[str, set[str]]  # path -> external packages
    identifiers: set[str]
    languages: Counter = field(default_factory=Counter)

    def __post_init__(self) -> None:
        self._trees: dict[str, Tree] = {}
        self._lines = {p: t.split("\n") for p, t in self.source.files.items()}
        self.defined: dict[str, list[Unit]] = defaultdict(list)
        for u in self.units:
            self.defined[u.name].append(u)
        self.callers: dict[str, list[Unit]] = defaultdict(list)
        for u in self.units:
            for name in u.calls:
                if name != u.name:
                    self.callers[name].append(u)
        self.areas = _areas(self.units)

    def tree(self, path: str) -> Tree:
        """The syntax tree of one file. Keeps the last few, as questions come file by file."""
        if path not in self._trees:
            lang = languages.for_path(path)
            assert lang is not None
            if len(self._trees) >= 32:
                self._trees.pop(next(iter(self._trees)))
            self._trees[path] = lang.parse(self.source.files[path].encode("utf-8"))
        return self._trees[path]

    def code(self, unit: Unit) -> list[str]:
        return self._lines[unit.path][unit.start - 1 : unit.end]

    def area(self, unit: Unit) -> str:
        return self.areas[unit.path]


def build(source: Source) -> CodeMap:
    units: list[Unit] = []
    imports: dict[str, set[str]] = {}
    identifiers: set[str] = set()
    langs: Counter = Counter()
    for path, content in source.files.items():
        lang = languages.for_path(path)
        if lang is None:
            continue
        tree = lang.parse(content.encode("utf-8"))
        langs[lang.name] += content.count("\n") + 1
        found, imported, idents = _read_file(path, lang, tree.root_node)
        units.extend(found)
        imports[path] = imported
        identifiers |= idents
    # `from myproject.db import x` is not third party.
    own = {part.rsplit(".", 1)[0] for path in source.files for part in path.split("/")}
    imports = {path: {p for p in pkgs if p not in own} for path, pkgs in imports.items()}
    return CodeMap(
        source=source, units=units, imports=imports, identifiers=identifiers, languages=langs
    )


def _read_file(path: str, lang: Language, root: Node) -> tuple[list[Unit], set[str], set[str]]:
    units: list[Unit] = []
    imported: set[str] = set()
    idents: set[str] = set()
    for node in walk(root):
        if node.type in _IDENTIFIERS:
            idents.add(text(node))
        if node.type in lang.imports:
            imported |= _packages(lang, node)
        if node.type in lang.functions and (unit := _unit(path, lang, node)):
            units.append(unit)
    return units, imported, idents


_IDENTIFIERS = {
    "identifier", "property_identifier", "field_identifier", "type_identifier",
    "shorthand_property_identifier", "package_identifier",
}  # fmt: skip


_DECLARED_BY_VALUE = ("variable_declarator", "assignment_expression")


def _unit(path: str, lang: Language, node: Node) -> Unit | None:
    body = node
    if node.type == "assignment_expression":
        value, left = node.child_by_field_name("right"), node.child_by_field_name("left")
        if value is None or value.type != "function_expression" or left is None:
            return None
        name_node = left.child_by_field_name("property")
    elif node.type == "variable_declarator":
        value = node.child_by_field_name("value")
        if value is None or value.type not in ("arrow_function", "function_expression"):
            return None
        # Take the whole `const name = (...) => {...}` statement when it declares only this.
        parent = node.parent
        if parent and parent.type == "lexical_declaration" and parent.named_child_count == 1:
            node = parent
        name_node = body.child_by_field_name("name")
    else:
        name_node = node.child_by_field_name("name")
    if name_node is None or name_node.type not in _IDENTIFIERS:
        return None
    if body.type in _DECLARED_BY_VALUE:
        pass
    elif body.child_by_field_name("body") is None:
        return None  # an interface or trait signature: nothing to understand yet
    if body.has_error:
        return None

    calls: set[str] = set()
    branches = 0
    for n in walk(body):
        if n.type in lang.calls and (called := _called_name(n)):
            calls.add(called)
        if n.type in _BRANCHES:
            branches += 1
    name = text(name_node)
    owner = _owner(lang, body)
    return Unit(
        path=path,
        name=name,
        qualname=f"{owner}.{name}" if owner else name,
        language=lang.name,
        start=node.start_point[0] + 1,
        end=node.end_point[0] + 1,
        start_byte=node.start_byte,
        end_byte=node.end_byte,
        calls=frozenset(calls),
        branches=branches,
    )


def _owner(lang: Language, node: Node) -> str | None:
    receiver = node.child_by_field_name("receiver")  # Go methods
    if receiver is not None:
        for n in walk(receiver):
            if n.type == "type_identifier":
                return text(n)
    parent = node.parent
    while parent is not None:
        if parent.type in lang.containers:
            label = parent.child_by_field_name("name") or parent.child_by_field_name("type")
            return text(label).split("<")[0] if label else None
        if parent.type in lang.functions:
            return None
        parent = parent.parent
    return None


# Method names so common that `x.get()` says nothing about which `get` is meant.
_AMBIGUOUS = {
    "get", "set", "add", "pop", "run", "save", "load", "open", "close", "read", "write", "send",
    "start", "stop", "update", "delete", "remove", "clear", "copy", "items", "keys", "values",
    "append", "extend", "insert", "index", "count", "find", "filter", "map", "reduce", "join",
    "split", "strip", "format", "replace", "parse", "push", "shift", "slice", "sort", "then",
    "catch", "emit", "call", "apply", "bind", "next", "init", "reset", "execute", "commit",
    "create", "build", "render", "handle", "process", "print", "error", "warn", "info", "debug",
    "string", "equals", "size", "length", "contains", "submit", "connect", "query", "fetch",
}  # fmt: skip


def _called_name(node: Node) -> str | None:
    """The bare name a call uses, or None when the name cannot identify one function."""
    fn = node.child_by_field_name("function") or node.child_by_field_name("name")
    if fn is None:
        return None
    if fn.type == "identifier":
        name = text(fn)
        # Java's `obj.save()` keeps its receiver in a separate field.
        return None if node.child_by_field_name("object") and _vague(name) else name
    for key in ("attribute", "property", "field", "name"):
        member = fn.child_by_field_name(key)
        if member is not None:
            name = text(member)
            return None if _vague(name) else name
    return None


def _vague(name: str) -> bool:
    return len(name) < 5 or name.lower().strip("_#") in _AMBIGUOUS


# -------------------------------------------------------------------------------- imports

_STRING = re.compile(r"""["'`]([^"'`]+)["'`]""")
_PY_STDLIB: frozenset[str] = frozenset(getattr(__import__("sys"), "stdlib_module_names", ()))


def _packages(lang: Language, node: Node) -> set[str]:
    """Third-party packages an import pulls in. Relative and standard-library ones are dropped."""
    if node.type == "call_expression":  # JavaScript: only `require("x")` is an import
        fn = node.child_by_field_name("function")
        if fn is None or fn.end_byte - fn.start_byte != 7 or text(fn) != "require":
            return set()
    raw = text(node)
    if lang.name == "python":
        if m := re.match(r"from\s+([\w.]+)\s+import", raw):
            names = [m[1]]
        elif raw.startswith("import"):
            names = [p.strip().split(" ")[0] for p in raw[6:].split(",")]
        else:
            return set()
        roots = {n.split(".")[0] for n in names if n and not n.startswith(".")}
        return {r for r in roots if r not in _PY_STDLIB}
    if lang.name in ("javascript", "typescript", "tsx"):
        found = _STRING.findall(raw[-200:])
        if not found or found[-1].startswith((".", "/", "node:", "@/", "~", "#")):
            return set()
        parts = found[-1].split("/")
        return {"/".join(parts[:2]) if parts[0].startswith("@") else parts[0]}
    if lang.name == "go":
        found = _STRING.findall(raw)
        # Only module paths with a host are third party: github.com/..., golang.org/...
        return {found[0]} if found and "." in found[0].split("/")[0] else set()
    if lang.name == "java":
        m = re.match(r"import\s+(?:static\s+)?([\w.]+)", raw)
        if not m or m[1].startswith(("java.", "javax.")):
            return set()
        return {".".join(m[1].split(".")[:3])}
    if lang.name == "rust":
        m = re.match(r"(?:pub\s+)?use\s+([a-z_][\w]*)", raw)
        return (
            {m[1]}
            if m and m[1] not in ("std", "core", "alloc", "crate", "self", "super")
            else set()
        )
    return set()


# ---------------------------------------------------------------------------------- areas


def _areas(units: list[Unit]) -> dict[str, str]:
    """Group files into a handful of areas, by splitting the biggest folder until there are
    enough of them. A flat project ends up with one area per file, a large one with folders."""
    weight = Counter(u.path for u in units)
    if not weight:
        return {}
    groups: dict[str, list[str]] = {"": sorted(weight)}
    while len(groups) < 5:
        splittable = [g for g, paths in groups.items() if len(paths) > 1]
        if not splittable:
            break
        target = max(splittable, key=lambda g: (sum(weight[p] for p in groups[g]), g))
        paths = groups.pop(target)
        depth = target.count("/") + 1 if target else 0
        split: dict[str, list[str]] = defaultdict(list)
        for p in paths:
            split["/".join(p.split("/")[: depth + 1])].append(p)
        if len(groups) + len(split) > 12:
            # Too many pieces to be useful: keep the largest, pool the rest.
            ranked = sorted(split, key=lambda g: -sum(weight[p] for p in split[g]))
            keep = max(4, 9 - len(groups))
            rest = [p for g in ranked[keep:] for p in split[g]]
            split = {g: split[g] for g in ranked[:keep]}
            for g, ps in split.items():
                groups[g] = ps
            if rest:
                groups[f"{target}/ (other files)" if target else "other files"] = rest
            break
        groups.update(split)
    return {p: g for g, paths in groups.items() for p in paths}

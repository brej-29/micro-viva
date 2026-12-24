"""Small, readable edits to a function.

A mutant does two jobs here. Its output on a real input is a wrong answer somebody could actually
arrive at, because it is what the code would do if you misread one token. And running the tests
against it shows which test, if any, is guarding that token.

Edits are textual, not `ast.unparse`d, so the reader sees their own formatting with one thing
changed. Every edit stays on its line, which keeps line numbers and code objects aligned.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from .source import Function

COMPARE = {
    ast.Lt: ("<", "<="), ast.LtE: ("<=", "<"), ast.Gt: (">", ">="), ast.GtE: (">=", ">"),
    ast.Eq: ("==", "!="), ast.NotEq: ("!=", "=="), ast.Is: ("is", "is not"),
    ast.IsNot: ("is not", "is"), ast.In: ("in", "not in"), ast.NotIn: ("not in", "in"),
}
BINARY = {
    ast.Add: ("+", "-"), ast.Sub: ("-", "+"), ast.Mult: ("*", "+"), ast.Div: ("/", "*"),
    ast.FloorDiv: ("//", "/"), ast.Mod: ("%", "//"), ast.BitAnd: ("&", "|"),
    ast.BitOr: ("|", "&"), ast.LShift: ("<<", ">>"), ast.RShift: (">>", "<<"),
}
RENAME = {
    "min": "max", "max": "min", "any": "all", "all": "any", "startswith": "endswith",
    "endswith": "startswith", "lstrip": "rstrip", "rstrip": "lstrip", "upper": "lower",
    "lower": "upper", "find": "rfind", "rfind": "find", "split": "rsplit",
    "partition": "rpartition", "rpartition": "partition", "ceil": "floor", "floor": "ceil",
}


@dataclass(frozen=True)
class Mutant:
    function: str        # Function.key
    line: int
    before: str          # the whole line, as written
    after: str
    summary: str         # "`<` became `<=`"
    text: str            # the whole mutated file

    @property
    def id(self) -> str:
        return f"{self.function}@{self.line}:{self.summary}"


class _Lines:
    """Line/column edits. `ast` columns are utf-8 byte offsets, so all slicing is on bytes."""

    def __init__(self, text: str) -> None:
        self.lines = [line.encode() for line in text.split("\n")]

    def get(self, line: int, start: int, end: int) -> str:
        return self.lines[line - 1][start:end].decode()

    def replace(self, line: int, start: int, end: int, new: str) -> tuple[str, str, str]:
        raw = self.lines[line - 1]
        edited = raw[:start] + new.encode() + raw[end:]
        out = [*self.lines[:line - 1], edited, *self.lines[line:]]
        return b"\n".join(out).decode(), raw.decode().rstrip(), edited.decode().rstrip()


def _between(lines: _Lines, left: ast.expr, right: ast.expr, token: str
             ) -> tuple[int, int, int] | None:
    """Where the operator sits between two operands, if they are on the same line."""
    if left.end_lineno != right.lineno or left.end_col_offset is None:
        return None
    gap = lines.get(right.lineno, left.end_col_offset, right.col_offset)
    pattern = re.escape(token).replace(r"\ ", r"\s+")
    if token[0].isalpha():
        pattern = rf"\b{pattern}\b"
    m = re.search(pattern, gap)
    if not m:
        return None
    base = left.end_col_offset
    return right.lineno, base + len(gap[:m.start()].encode()), base + len(gap[:m.end()].encode())


def _inside_strings(root: ast.AST) -> set[int]:
    """Nodes in f-strings and annotations: their positions or meaning make them bad targets."""
    skip: set[int] = set()
    for node in ast.walk(root):
        parts: list[ast.AST] = []
        if isinstance(node, ast.JoinedStr):
            parts = [node]
        elif isinstance(node, ast.AnnAssign):
            parts = [node.annotation]
        elif isinstance(node, ast.Raise) and node.exc is not None:
            parts = [node.exc]   # the wording of an error is not behaviour worth asking about
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)) \
                and node is not root:
            parts = [node]
        for part in parts:
            skip.update(id(n) for n in ast.walk(part))
    return skip


def mutants(fn: Function, text: str, node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[Mutant]:
    lines = _Lines(text)
    skip = _inside_strings(node)
    out: list[Mutant] = []

    def add(line: int, start: int, end: int, new: str, summary: str) -> None:
        mutated, before, after = lines.replace(line, start, end, new)
        out.append(Mutant(fn.key, line, before, after, summary, mutated))

    def swap(where: tuple[int, int, int] | None, old: str, new: str) -> None:
        if where:
            add(*where, new, f"`{old}` became `{new}`")

    for stmt in node.body:
        for n in ast.walk(stmt):
            if id(n) in skip:
                continue
            one_line = getattr(n, "lineno", 0) == getattr(n, "end_lineno", -1)
            end = getattr(n, "end_col_offset", None) or 0

            if isinstance(n, ast.Compare):
                left = n.left
                for op, right in zip(n.ops, n.comparators):
                    old, new = COMPARE[type(op)]
                    swap(_between(lines, left, right, old), old, new)
                    left = right
            elif isinstance(n, ast.BinOp) and type(n.op) in BINARY:
                old, new = BINARY[type(n.op)]
                text_left = isinstance(n.left, ast.Constant) and isinstance(n.left.value,
                                                                            (str, bytes))
                if not text_left:   # `"%s" % x` is formatting, not arithmetic
                    swap(_between(lines, n.left, n.right, old), old, new)
            elif isinstance(n, ast.BoolOp):
                old, new = ("and", "or") if isinstance(n.op, ast.And) else ("or", "and")
                for a, b in zip(n.values, n.values[1:]):
                    swap(_between(lines, a, b, old), old, new)
            elif isinstance(n, ast.AugAssign) and type(n.op) in BINARY:
                old, new = BINARY[type(n.op)]
                swap(_between(lines, n.target, n.value, old + "="), old + "=", new + "=")
            elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not) and one_line:
                add(n.lineno, n.col_offset, n.operand.col_offset, "", "`not` was removed")
            elif isinstance(n, (ast.If, ast.While)) and n.test.lineno == n.test.end_lineno \
                    and not isinstance(n.test, (ast.Compare, ast.BoolOp, ast.UnaryOp,
                                                ast.Constant)):
                stop = n.test.end_col_offset or 0
                src = lines.get(n.test.lineno, n.test.col_offset, stop)
                add(n.test.lineno, n.test.col_offset, stop, f"not {src}"
                    if isinstance(n.test, (ast.Name, ast.Attribute, ast.Call, ast.Subscript))
                    else f"not ({src})", "the condition was inverted")
            elif isinstance(n, ast.Constant) and one_line:
                v = n.value
                if v is True or v is False:
                    swap((n.lineno, n.col_offset, end), str(v), str(not v))
                elif type(v) is int and abs(v) < 10_000:
                    shown = lines.get(n.lineno, n.col_offset, end)
                    if shown.isdigit():
                        swap((n.lineno, n.col_offset, end), shown, str(v + 1))
                        if v > 1:
                            swap((n.lineno, n.col_offset, end), shown, str(v - 1))
            elif isinstance(n, ast.Call) and one_line:
                if isinstance(n.func, ast.Name) and n.func.id in RENAME:
                    start = n.func.col_offset
                    swap((n.func.lineno, start, start + len(n.func.id.encode())), n.func.id,
                         RENAME[n.func.id])
                elif isinstance(n.func, ast.Attribute) and n.func.attr in RENAME:
                    stop = n.func.end_col_offset or 0
                    swap((n.lineno, stop - len(n.func.attr.encode()), stop), n.func.attr,
                         RENAME[n.func.attr])
            elif isinstance(n, ast.Continue):
                swap((n.lineno, n.col_offset, end), "continue", "break")
            elif isinstance(n, ast.Break):
                swap((n.lineno, n.col_offset, end), "break", "continue")
            if isinstance(n, (ast.AugAssign, ast.Expr)) and one_line \
                    and not isinstance(getattr(n, "value", None), (ast.Constant, ast.Yield,
                                                                   ast.YieldFrom, ast.Await)):
                src = lines.get(n.lineno, n.col_offset, end)
                add(n.lineno, n.col_offset, end, "pass", f"`{src}` was removed")

    unique: dict[str, Mutant] = {}
    for m in out:
        if m.before == m.after or m.text in unique:
            continue
        try:
            compile(m.text, fn.path, "exec", dont_inherit=True)
        except (SyntaxError, ValueError):
            continue
        unique[m.text] = m
    return list(unique.values())


def for_functions(functions: list[Function], text: str) -> dict[str, list[Mutant]]:
    """Mutants for several functions of one file, parsing it once."""
    wanted = {f.first_line: f for f in functions}
    out: dict[str, list[Mutant]] = {}
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            if first in wanted:
                out[wanted[first].key] = mutants(wanted[first], text, node)
    return out

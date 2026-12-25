"""Small, meaningful edits to a function.

These are the classic mutation-testing operators. Here they make exam questions: an edit that
changes what the code does, still parses, and sits on one known line.
"""

from __future__ import annotations

from dataclasses import dataclass

from tree_sitter import Node

from . import languages
from .codemap import CodeMap, Unit
from .languages import text, walk


@dataclass(frozen=True)
class Edit:
    line: int  # line number in the file, counted from 1
    start_byte: int  # position in the file
    end_byte: int
    before: str
    after: str
    # 0 is easy to spot, 1 is subtle. Feeds the question's difficulty.
    subtlety: float


# token -> [(replacement, subtlety)]. Applied only when the token is an operator in its tree.
_OPERATORS: dict[str, list[tuple[str, float]]] = {
    "<": [("<=", 1.0), (">", 0.4), (">=", 0.4)],
    ">": [(">=", 1.0), ("<", 0.4), ("<=", 0.4)],
    "<=": [("<", 1.0), (">=", 0.4), (">", 0.4)],
    ">=": [(">", 1.0), ("<=", 0.4), ("<", 0.4)],
    "==": [("!=", 0.4)],
    "!=": [("==", 0.4)],
    "===": [("!==", 0.4)],
    "!==": [("===", 0.4)],
    "&&": [("||", 0.6)],
    "||": [("&&", 0.6)],
    "and": [("or", 0.6)],
    "or": [("and", 0.6)],
    "in": [("not in", 0.2)],
    "not in": [("in", 0.4)],
    "is": [("is not", 0.2)],
    "is not": [("is", 0.4)],
    "+": [("-", 0.6)],
    "-": [("+", 0.6)],
    "*": [("/", 0.5)],
    "/": [("*", 0.5)],
    "%": [("*", 0.4)],
    "+=": [("-=", 0.6), ("=", 0.8)],
    "-=": [("+=", 0.6), ("=", 0.8)],
}
_OPERATOR_PARENTS = {
    "binary_expression", "binary_operator", "boolean_operator", "comparison_operator",
    "augmented_assignment", "augmented_assignment_expression", "assignment_statement",
    "assignment_expression", "compound_assignment_expr",
}  # fmt: skip
_KEYWORDS: dict[str, list[tuple[str, float]]] = {
    "True": [("False", 0.4)],
    "False": [("True", 0.4)],
    "true": [("false", 0.4)],
    "false": [("true", 0.4)],
    "break": [("continue", 0.5)],
    "continue": [("break", 0.5)],
}
_NAMES: dict[str, list[tuple[str, float]]] = {
    "min": [("max", 0.5)],
    "max": [("min", 0.5)],
    "any": [("all", 0.6)],
    "all": [("any", 0.6)],
    "startswith": [("endswith", 0.5)],
    "endswith": [("startswith", 0.5)],
    "startsWith": [("endsWith", 0.5)],
    "endsWith": [("startsWith", 0.5)],
    "floor": [("ceil", 0.6)],
    "ceil": [("floor", 0.6)],
    "some": [("every", 0.6)],
    "every": [("some", 0.6)],
    "HasPrefix": [("HasSuffix", 0.5)],
    "HasSuffix": [("HasPrefix", 0.5)],
}
_INTEGERS = {"integer", "number", "int_literal", "integer_literal", "decimal_integer_literal"}
_NEGATIONS = {"not_operator", "unary_expression"}
_OPAQUE = {
    "string", "template_string", "comment", "line_comment", "block_comment", "string_literal",
    "interpreted_string_literal", "raw_string_literal", "char_literal", "character_literal",
    "regex", "type_annotation", "type_arguments", "type_parameters", "generic_type", "type",
    "type_identifier", "decorator", "annotation", "marker_annotation", "attribute_item",
    "macro_invocation", "jsx_text", "parameters", "formal_parameters", "parameter_list",
}  # fmt: skip


def edits(code: CodeMap, unit: Unit) -> list[Edit]:
    """Every edit available inside a function, in source order. Not yet checked for parsing."""
    return [e for e in _scan(code.tree(unit.path).root_node, unit) if e.before != e.after]


def _scan(root: Node, unit: Unit) -> list[Edit]:
    out: list[Edit] = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.end_byte <= unit.start_byte or node.start_byte >= unit.end_byte:
            continue
        if node.type in _OPAQUE:
            continue
        inside = node.start_byte >= unit.start_byte and node.end_byte <= unit.end_byte
        if inside:
            out.extend(_edits_at(node))
        stack.extend(reversed(node.children))
    return sorted(out, key=lambda e: (e.start_byte, e.after))


def _edits_at(node: Node) -> list[Edit]:
    kind = node.type
    parent = node.parent
    line = node.start_point[0] + 1

    def swap(options: list[tuple[str, float]]) -> list[Edit]:
        return [
            Edit(line, node.start_byte, node.end_byte, text(node), after, subtlety)
            for after, subtlety in options
        ]

    if kind in _NEGATIONS and node.start_point[0] == node.end_point[0]:
        # `not ready` -> `ready`
        arg = node.child_by_field_name("argument") or (
            node.named_children[-1] if node.named_children else None
        )
        if arg is not None and text(node)[:1] in ("!", "n"):
            return [Edit(line, node.start_byte, node.end_byte, text(node), text(arg), 0.5)]
        return []
    if kind in _OPERATORS and parent is not None and parent.type in _OPERATOR_PARENTS:
        if kind in ("+", "+=") and any("string" in c.type for c in parent.children):
            return []  # `"a" - b` gives itself away
        return swap(_OPERATORS[kind])
    if node.child_count == 0 and text(node) in _KEYWORDS:
        # Matched on text because grammars disagree: `true`, `True`, `boolean_literal`.
        return swap(_KEYWORDS[text(node)])
    if node.child_count == 0 and kind in _INTEGERS:
        return _integer(node, swap)
    if kind in ("identifier", "property_identifier", "field_identifier"):
        name = text(node)
        if name in _NAMES and _is_called(node):
            return swap(_NAMES[name])
    return []


def _integer(node: Node, swap) -> list[Edit]:
    """Only small numbers. Off-by-one in an index is logic; 1000 or 404 is a memory test."""
    raw = text(node)
    if raw not in ("0", "1", "2", "3"):
        return []
    n = int(raw)
    return swap([(str(n + 1), 0.9)] + ([(str(n - 1), 0.9)] if n else []))


def _is_called(node: Node) -> bool:
    parent = node.parent
    if parent is None:
        return False
    if parent.type in ("call", "call_expression", "method_invocation"):
        fn = parent.child_by_field_name("function") or parent.child_by_field_name("name")
        return fn is not None and fn.id == node.id
    outer = parent.parent
    if outer is not None and outer.type in ("call", "call_expression"):
        fn = outer.child_by_field_name("function")
        return fn is not None and fn.id == parent.id and node.end_byte == parent.end_byte
    return False


def apply(source: str, edit: Edit) -> str:
    raw = source.encode("utf-8")
    return (raw[: edit.start_byte] + edit.after.encode() + raw[edit.end_byte :]).decode("utf-8")


def still_parses(code: CodeMap, unit: Unit, edit: Edit) -> bool:
    """The edited file must introduce no new syntax error inside the function."""
    lang = languages.for_path(unit.path)
    assert lang is not None
    changed = apply(code.source.files[unit.path], edit).encode("utf-8")
    delta = len(edit.after.encode()) - (edit.end_byte - edit.start_byte)
    end = unit.end_byte + delta
    root = lang.parse(changed).root_node
    if not root.has_error:
        return True
    for node in walk(root):
        if (node.is_error or node.is_missing) and (
            node.start_byte <= end and node.end_byte >= unit.start_byte
        ):
            return False
    return True

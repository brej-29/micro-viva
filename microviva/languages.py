"""What each supported language's syntax tree looks like.

Everything language-specific lives here. The code map, the mutations and the question
generators work on any language described by a `Language`.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property, lru_cache
from importlib import import_module

from tree_sitter import Language as Grammar
from tree_sitter import Node, Parser, Tree


@dataclass(frozen=True)
class Language:
    name: str
    module: str
    extensions: tuple[str, ...]
    functions: frozenset[str]
    calls: frozenset[str]
    containers: frozenset[str]
    imports: frozenset[str]
    entry: str = "language"

    @cached_property
    def grammar(self) -> Grammar:
        return Grammar(getattr(import_module(self.module), self.entry)())

    def parse(self, source: bytes) -> Tree:
        # A Parser is cheap to create and not safe to share between request threads.
        return Parser(self.grammar).parse(source)


_JS_FUNCTIONS = frozenset(
    {
        "function_declaration",
        "generator_function_declaration",
        "method_definition",
        "variable_declarator",
        "assignment_expression",  # View.prototype.lookup = function lookup() {}
    }
)


def _ecmascript(name: str, module: str, extensions: tuple[str, ...], entry: str) -> Language:
    return Language(
        name=name,
        module=module,
        entry=entry,
        extensions=extensions,
        functions=_JS_FUNCTIONS,
        calls=frozenset({"call_expression"}),
        containers=frozenset({"class_declaration", "abstract_class_declaration"}),
        imports=frozenset({"import_statement", "call_expression"}),
    )


LANGUAGES: tuple[Language, ...] = (
    Language(
        name="python",
        module="tree_sitter_python",
        extensions=(".py",),
        functions=frozenset({"function_definition"}),
        calls=frozenset({"call"}),
        containers=frozenset({"class_definition"}),
        imports=frozenset({"import_statement", "import_from_statement"}),
    ),
    _ecmascript(
        "javascript", "tree_sitter_javascript", (".js", ".jsx", ".mjs", ".cjs"), "language"
    ),
    _ecmascript(
        "typescript", "tree_sitter_typescript", (".ts", ".mts", ".cts"), "language_typescript"
    ),
    _ecmascript("tsx", "tree_sitter_typescript", (".tsx",), "language_tsx"),
    Language(
        name="go",
        module="tree_sitter_go",
        extensions=(".go",),
        functions=frozenset({"function_declaration", "method_declaration"}),
        calls=frozenset({"call_expression"}),
        containers=frozenset(),
        imports=frozenset({"import_spec"}),
    ),
    Language(
        name="java",
        module="tree_sitter_java",
        extensions=(".java",),
        functions=frozenset({"method_declaration", "constructor_declaration"}),
        calls=frozenset({"method_invocation"}),
        containers=frozenset({"class_declaration", "record_declaration", "enum_declaration"}),
        imports=frozenset({"import_declaration"}),
    ),
    Language(
        name="rust",
        module="tree_sitter_rust",
        extensions=(".rs",),
        functions=frozenset({"function_item"}),
        calls=frozenset({"call_expression"}),
        containers=frozenset({"impl_item", "trait_item"}),
        imports=frozenset({"use_declaration"}),
    ),
)


@lru_cache(maxsize=1)
def _by_extension() -> dict[str, Language]:
    return {ext: lang for lang in LANGUAGES for ext in lang.extensions}


def for_path(path: str) -> Language | None:
    dot = path.rfind(".")
    return _by_extension().get(path[dot:].lower()) if dot != -1 else None


def walk(root: Node) -> Iterator[Node]:
    """Depth-first and iterative, so deeply nested input cannot exhaust the Python stack."""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


def text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", "replace")

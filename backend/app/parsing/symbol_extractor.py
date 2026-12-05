"""Roadmap 2.3 - the Symbol contract and the language-agnostic rules around it.

Everything here is plain data and pure functions. The tree-sitter adapter builds
`Symbol` values; this module owns what a symbol *means* - how it is named, when a
function counts as a method, when it counts as a test - so those rules stay
testable without a parser and identical across languages.

Line numbers are 1-indexed and inclusive, matching `CodeChunk`. That is not a
detail: every citation the system emits is only as good as these two integers,
and off-by-one here is the most likely silent bug in the whole project.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

#: Symbol kinds, aligned with the `chunk_type` vocabulary in CLAUDE.md so a
#: symbol's kind can become a chunk's type without translation.
KIND_CLASS = "class"
KIND_METHOD = "method"
KIND_FUNCTION = "function"
KIND_INTERFACE = "interface"
KIND_ENUM = "enum"
KIND_TEST = "test"

#: Kinds that own a body other definitions can nest inside. A function qualifies
#: too - a closure defined inside `outer` is `outer.inner`.
CONTAINER_KINDS = frozenset({KIND_CLASS, KIND_INTERFACE, KIND_ENUM, KIND_FUNCTION, KIND_METHOD})

#: Kinds whose *own* chunk is only the header - the declaration line, docstring
#: and any fields - because their members are chunked separately. Without this a
#: 400-line class would be indexed twice: once whole, once per method.
HEADER_ONLY_KINDS = frozenset({KIND_CLASS, KIND_INTERFACE})

_TEST_FILE_PATTERNS = (
    re.compile(r"(^|/)tests?/"),
    re.compile(r"(^|/)test_[^/]+\.py$"),
    re.compile(r"[^/]+_test\.py$"),
    re.compile(r"(^|/)conftest\.py$"),
    re.compile(r"\.(test|spec)\.[jt]sx?$"),
)

_TEST_NAME = re.compile(r"^(test|it_|should_)", re.IGNORECASE)

#: Leading `"""`, `'''`, `"` or `'` plus optional r/b/f prefixes.
_DOCSTRING_QUOTES = re.compile(r"^[rbuf]{0,2}(\"\"\"|'''|\"|')", re.IGNORECASE)

_JSDOC_LINE = re.compile(r"^\s*(/\*\*|\*/?|//)\s?")


@dataclass(frozen=True)
class Symbol:
    """One named definition found in a source file.

    `start_line` includes anything that decorates the definition - Python
    decorators, a TypeScript `export` - because a chunk that shows `def charge()`
    while hiding `@requires_auth` above it misleads the reader.
    """

    name: str
    qualified_name: str
    kind: str
    start_line: int  # 1-indexed, inclusive
    end_line: int  # 1-indexed, inclusive
    #: Qualified name of the enclosing symbol, or None at module level.
    parent: str | None = None
    docstring: str | None = None
    decorators: tuple[str, ...] = field(default_factory=tuple)

    @property
    def line_count(self) -> int:
        return self.end_line - self.start_line + 1

    def with_kind(self, kind: str) -> Symbol:
        return replace(self, kind=kind)


@dataclass(frozen=True)
class ImportRef:
    """One module reference with the span of its original import statement."""

    text: str
    start_line: int
    end_line: int
    #: Best-effort module path (`auth.password`, `./m`). None when unparseable.
    module: str | None = None


def qualify(name: str, parent: str | None) -> str:
    """Dotted path from the module root: `UserRepository.get_user`."""
    return f"{parent}.{name}" if parent else name


def is_test_path(file_path: str) -> bool:
    """Whether a path looks like test code, by convention rather than content."""
    posix = PurePosixPath(file_path).as_posix()
    return any(pattern.search(posix) for pattern in _TEST_FILE_PATTERNS)


def classify(kind: str, name: str, file_path: str) -> str:
    """Final kind for a symbol, promoting test functions to `test`.

    Both halves are required: a helper named `build_user` in a test file is not a
    test, and a function named `test_thing` in production code is a false
    positive. This is a naming heuristic by design (CLAUDE.md review rule 7).
    """
    if kind in (KIND_FUNCTION, KIND_METHOD) and is_test_path(file_path) and _TEST_NAME.match(name):
        return KIND_TEST
    return kind


def refine_nested_kind(kind: str, parent_kind: str | None) -> str:
    """A function directly inside a class or interface is a method.

    Python has one node type for both, so the distinction can only be made once
    containment is known.
    """
    if kind == KIND_FUNCTION and parent_kind in (KIND_CLASS, KIND_INTERFACE):
        return KIND_METHOD
    return kind


def clean_docstring(raw: str | None, *, limit: int = 400) -> str | None:
    """Strip quoting or comment syntax from a docstring and collapse whitespace."""
    if not raw:
        return None

    text = raw.strip()
    if _DOCSTRING_QUOTES.match(text):
        for quote in ('"""', "'''", '"', "'"):
            index = text.find(quote)
            if index != -1 and text[index:].startswith(quote):
                text = text[index + len(quote) :]
                if text.endswith(quote):
                    text = text[: -len(quote)]
                break
    elif text.startswith(("/*", "//")):
        if text.endswith("*/"):
            text = text[:-2]
        text = "\n".join(_JSDOC_LINE.sub("", line) for line in text.splitlines())

    collapsed = " ".join(text.split())
    if not collapsed:
        return None
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1] + "…"


def assign_parents(symbols: list[Symbol]) -> list[Symbol]:
    """Link symbols by containment and derive qualified names and final kinds.

    Input must carry unqualified `name` and raw `kind`; ordering is irrelevant.
    Containment is decided purely by line ranges, which is what lets one routine
    serve every language.
    """
    # Outermost first, and on a tie the wider span first, so a container is always
    # on the stack before the members it encloses.
    ordered = sorted(symbols, key=lambda s: (s.start_line, -s.end_line, s.name))

    resolved: list[Symbol] = []
    stack: list[Symbol] = []
    for symbol in ordered:
        while stack and symbol.start_line > stack[-1].end_line:
            stack.pop()

        parent = stack[-1] if stack else None
        kind = refine_nested_kind(symbol.kind, parent.kind if parent else None)
        parent_name = parent.qualified_name if parent else None
        linked = replace(
            symbol,
            kind=kind,
            parent=parent_name,
            qualified_name=qualify(symbol.name, parent_name),
        )
        resolved.append(linked)
        if kind in CONTAINER_KINDS:
            stack.append(linked)

    return resolved


def first_child_line(symbol: Symbol, symbols: list[Symbol]) -> int | None:
    """Line where `symbol`'s first nested definition starts, if it has one."""
    starts = [s.start_line for s in symbols if s.parent == symbol.qualified_name]
    return min(starts) if starts else None

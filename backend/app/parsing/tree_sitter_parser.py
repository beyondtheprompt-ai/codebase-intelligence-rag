"""Roadmap 2.2 - the tree-sitter adapter.

The only module in the codebase allowed to import tree_sitter. Everything else
depends on `CodeParser` (CLAUDE.md provider abstraction rule).

Design notes worth keeping in mind before editing:

* Queries live in `queries/*.scm`, not in Python string literals, so the grammar
  knowledge is readable on its own and a syntax error surfaces at startup.
* Parenting is decided by *line containment*, not by tree structure. One routine
  in `symbol_extractor` then serves every language, and it keeps working when a
  span is widened to swallow a decorator or an `export` keyword.
* Nothing here raises for bad source. tree-sitter's error recovery means a file
  that fails to compile still yields most of its symbols; a file that yields none
  falls back to line windows upstream. That is CLAUDE.md rule 5 in practice.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser, Query, QueryCursor, QueryError

from app.parsing.parser import CallSite, CodeParser, ParseError, ParseResult
from app.parsing.symbol_extractor import (
    ImportRef,
    Symbol,
    assign_parents,
    classify,
    clean_docstring,
)

logger = logging.getLogger(__name__)

_QUERY_DIR = Path(__file__).parent / "queries"

#: Capture name -> symbol kind. `function.name` and friends are name-only
#: captures and are handled separately, not as symbols.
_CAPTURE_KINDS = {
    "class": "class",
    "function": "function",
    "method": "method",
    "interface": "interface",
    "enum": "enum",
}

_IMPORT_CAPTURE = "import"
_CALL_CAPTURE = "call"

#: Nodes that wrap a definition without being one. A chunk must start at the
#: outermost of these or it silently drops `@requires_auth` / `export default`.
_WRAPPER_TYPES = frozenset({"decorated_definition", "export_statement"})

#: Fallback name lookup for nodes that do not expose a `name` field.
_NAME_NODE_TYPES = frozenset({"identifier", "type_identifier", "property_identifier"})


def _typescript_language() -> Language:
    return Language(tree_sitter_typescript.language_typescript())


def _tsx_language() -> Language:
    return Language(tree_sitter_typescript.language_tsx())


def _python_language() -> Language:
    return Language(tree_sitter_python.language())


#: language name -> (query file, default grammar factory)
_GRAMMARS: dict[str, tuple[str, Callable[[], Language]]] = {
    "Python": ("python.scm", _python_language),
    "TypeScript": ("typescript.scm", _typescript_language),
    # No JavaScript grammar wheel is installed, and none is needed: TypeScript is
    # a superset, and the tsx grammar accepts JSX. Parsing `.js` this way is
    # strictly better than dropping it back to line windows.
    "JavaScript": ("typescript.scm", _tsx_language),
}

#: Extensions that must use the tsx grammar. The plain typescript grammar rejects
#: JSX, and the tsx grammar misreads `<T>(x) => x` as a JSX tag - so the choice
#: has to be made per file, not per language.
_TSX_EXTENSIONS = frozenset({".tsx", ".jsx", ".js", ".mjs", ".cjs"})


class TreeSitterParser(CodeParser):
    def __init__(self) -> None:
        # tree_sitter.Parser is stateful, so ingestion running in a background
        # thread while a request parses something must not share one.
        self._lock = threading.Lock()
        self._languages: dict[str, Language] = {}
        self._queries: dict[str, Query] = {}
        # One Parser per grammar, reused. Building one per file is wasteful,
        # and every use is inside the lock above, so the reuse is safe.
        self._parsers: dict[str, Parser] = {}

    @property
    def supported_languages(self) -> frozenset[str]:
        return frozenset(_GRAMMARS)

    # -- grammar plumbing --------------------------------------------------
    def _grammar_key(self, file_path: str, language: str) -> str | None:
        if language not in _GRAMMARS:
            return None
        if language in ("TypeScript", "JavaScript"):
            suffix = PurePosixPath(file_path).suffix.lower()
            return "tsx" if suffix in _TSX_EXTENSIONS else "typescript"
        return "python"

    def _language(self, key: str) -> Language:
        if key not in self._languages:
            factory = {
                "python": _python_language,
                "typescript": _typescript_language,
                "tsx": _tsx_language,
            }[key]
            self._languages[key] = factory()
        return self._languages[key]

    def _parser(self, key: str) -> Parser:
        if key not in self._parsers:
            self._parsers[key] = Parser(self._language(key))
        return self._parsers[key]

    def _query(self, key: str, query_file: str) -> Query:
        if key not in self._queries:
            source = (_QUERY_DIR / query_file).read_text(encoding="utf-8")
            try:
                self._queries[key] = Query(self._language(key), source)
            except QueryError as exc:  # a broken .scm is our bug, not the input's
                raise ParseError(f"{query_file} is not valid for {key}: {exc}") from exc
        return self._queries[key]

    # -- parsing -----------------------------------------------------------
    def parse(self, source: str, *, file_path: str, language: str) -> ParseResult:
        key = self._grammar_key(file_path, language)
        if key is None:
            return ParseResult(file_path=file_path, language=language, unsupported=True)

        query_file = _GRAMMARS[language][0]
        source_bytes = source.encode("utf-8")

        # `tree` and `cursor` are bound to locals, not inlined into the call
        # below, so both outlive every Node taken from `captures`. Nodes borrow
        # from the tree, and an early collection would not raise - it would hand
        # back wrong line numbers.
        tree = None
        cursor = None
        try:
            with self._lock:
                query = self._query(key, query_file)
                tree = self._parser(key).parse(source_bytes)
                cursor = QueryCursor(query)
                captures = cursor.captures(tree.root_node)
        except ParseError:
            raise
        except Exception:  # noqa: BLE001 - one file must never stop a run
            logger.exception("tree-sitter failed on %s", file_path)
            return ParseResult(
                file_path=file_path, language=language, had_errors=True
            )

        name_nodes = [
            node
            for capture, nodes in captures.items()
            if capture.endswith(".name")
            for node in nodes
        ]

        raw_symbols: list[Symbol] = []
        for capture, kind in _CAPTURE_KINDS.items():
            for node in captures.get(capture, []):
                symbol = self._build_symbol(node, kind, name_nodes, source_bytes)
                if symbol is not None:
                    raw_symbols.append(symbol)

        symbols = assign_parents(raw_symbols)
        # Test classification runs last: it needs the final method/function kind.
        symbols = [s.with_kind(classify(s.kind, s.name, file_path)) for s in symbols]

        imports = tuple(
            ref
            for node in sorted(captures.get(_IMPORT_CAPTURE, []), key=lambda n: n.start_byte)
            for ref in self._build_imports(node, source_bytes)
        )

        call_sites: list[CallSite] = []
        for node in sorted(
            captures.get(_CALL_CAPTURE, []), key=lambda n: (n.start_byte, n.end_byte)
        ):
            callee = node.child_by_field_name("function")
            if callee is None or callee.is_missing or callee.has_error:
                continue
            end_line = node.end_point.row + int(node.end_point.column > 0)
            call_sites.append(
                CallSite(
                    callee=_text(callee, source_bytes),
                    start_line=node.start_point.row + 1,
                    end_line=max(end_line, node.start_point.row + 1),
                )
            )

        return ParseResult(
            file_path=file_path,
            language=language,
            symbols=tuple(symbols),
            imports=imports,
            call_sites=tuple(call_sites),
            had_errors=tree.root_node.has_error,
        )

    # -- node -> Symbol ----------------------------------------------------
    def _build_symbol(
        self, node: Node, kind: str, name_nodes: list[Node], src: bytes
    ) -> Symbol | None:
        name = _name_of(node, name_nodes, src)
        if not name:
            return None  # anonymous definitions are not addressable evidence

        outer = _outermost_wrapper(node)
        start_line = outer.start_point.row + 1
        end_line = max(node.end_point.row + 1, start_line)

        return Symbol(
            name=name,
            qualified_name=name,  # replaced by assign_parents
            kind=kind,
            start_line=start_line,
            end_line=end_line,
            docstring=clean_docstring(_docstring_of(node, outer, src)),
            decorators=_decorators_of(outer, src),
        )

    def _build_imports(self, node: Node, src: bytes) -> tuple[ImportRef, ...]:
        modules: list[str] = []
        if node.type == "import_statement":
            # Python permits multiple modules on one line. TypeScript's
            # identically named node has a `source` field, not `name` fields.
            for target in node.children_by_field_name("name"):
                if target.type == "aliased_import":
                    target = target.child_by_field_name("name")
                if target is not None and not target.has_error:
                    modules.append(_text(target, src))

        if not modules:
            if node.type == "future_import_statement":
                modules.append("__future__")
            else:
                for field_name in ("module_name", "source"):
                    target = node.child_by_field_name(field_name)
                    if target is not None and not target.has_error:
                        modules.append(_text(target, src).strip("\"'"))
                        break
        return tuple(
            ImportRef(
                text=_text(node, src),
                start_line=node.start_point.row + 1,
                end_line=node.end_point.row + 1,
                module=module,
            )
            for module in (modules or [None])
        )


# -- free helpers ----------------------------------------------------------
def _text(node: Node, src: bytes) -> str:
    """Slice the source we parsed rather than reading `node.text`.

    We already hold the exact bytes that were handed to the grammar, and byte
    offsets index straight into them, so this avoids a round-trip into C for
    every name, decorator and docstring in the repository.
    """
    return src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _outermost_wrapper(node: Node) -> Node:
    """Climb past decorators and `export`, so their lines land inside the chunk."""
    current = node
    while current.parent is not None and current.parent.type in _WRAPPER_TYPES:
        current = current.parent
    return current


def _name_of(node: Node, name_nodes: list[Node], src: bytes) -> str | None:
    named = node.child_by_field_name("name")
    if named is not None:
        return _text(named, src)

    # `const handler = () => {}` - the query captured the name separately.
    contained = [
        candidate
        for candidate in name_nodes
        if candidate.start_byte >= node.start_byte and candidate.end_byte <= node.end_byte
    ]
    if contained:
        return _text(min(contained, key=lambda n: n.start_byte), src)

    for child in node.named_children:
        if child.type in _NAME_NODE_TYPES:
            return _text(child, src)
    return None


def _decorators_of(outer: Node, src: bytes) -> tuple[str, ...]:
    if outer.type != "decorated_definition":
        return ()
    return tuple(
        _text(child, src) for child in outer.named_children if child.type == "decorator"
    )


def _docstring_of(node: Node, outer: Node, src: bytes) -> str | None:
    """Python docstring if there is one, else a JSDoc block immediately above."""
    body = node.child_by_field_name("body")
    if body is not None and body.named_child_count:
        first = body.named_children[0]
        if first.type == "expression_statement" and first.named_child_count:
            literal = first.named_children[0]
            if literal.type == "string":
                return _text(literal, src)

    previous = outer.prev_sibling
    if previous is not None and previous.type == "comment":
        comment = _text(previous, src)
        if comment.startswith("/**"):
            return comment
    return None

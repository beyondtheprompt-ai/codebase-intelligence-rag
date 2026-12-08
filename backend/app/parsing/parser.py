"""Roadmap 2.2 - the parser interface the rest of the system codes against.

Same rule as every other provider in this project (CLAUDE.md): callers depend on
`CodeParser`, never on tree-sitter. Only `tree_sitter_parser.py` imports the SDK,
so replacing or supplementing the parser later touches one file.

`parse()` never raises on malformed source. Repositories in the wild contain
half-finished files, templating syntax and files whose extension lies about their
contents; a parser failure must degrade to "no symbols found", never abort the
run (CLAUDE.md rule 5).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from functools import lru_cache

from app.parsing.symbol_extractor import ImportRef, Symbol


class ParseError(RuntimeError):
    """A parser could not be constructed - a missing grammar, a bad query.

    Raised at setup, not per file: a broken query is a bug in this repository,
    while a broken source file is expected input.
    """


@dataclass(frozen=True)
class CallSite:
    """A syntactic call target, not proof of what executes at runtime.

    Lines are one-based and inclusive. The callee is just its source
    expression, without the argument list.
    """

    callee: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class ParseResult:
    """What one file yielded.

    `had_errors` is true when the grammar hit syntax it could not accept. It is
    informational, not fatal - tree-sitter recovers from errors and usually still
    returns most of the file's symbols, which is exactly the behaviour ingestion
    resilience needs.
    """

    file_path: str
    language: str
    symbols: tuple[Symbol, ...] = field(default_factory=tuple)
    imports: tuple[ImportRef, ...] = field(default_factory=tuple)
    had_errors: bool = False
    #: True when no grammar is available for the language at all.
    unsupported: bool = False
    call_sites: tuple[CallSite, ...] = field(default_factory=tuple)

    @property
    def symbol_count(self) -> int:
        return len(self.symbols)

    def by_kind(self, kind: str) -> tuple[Symbol, ...]:
        return tuple(s for s in self.symbols if s.kind == kind)


class CodeParser(ABC):
    """Turns source text into symbols, imports and syntactic calls."""

    @property
    @abstractmethod
    def supported_languages(self) -> frozenset[str]:
        """Language names, as produced by `language_detector.detect_language`."""

    def supports(self, language: str | None) -> bool:
        return language is not None and language in self.supported_languages

    @abstractmethod
    def parse(self, source: str, *, file_path: str, language: str) -> ParseResult:
        """Parse one file. Must not raise for malformed input."""


@lru_cache
def get_parser() -> CodeParser:
    """Shared parser instance. Grammars and compiled queries are cached inside."""
    # Imported here rather than at module scope so the SDK loads only when a
    # parser is actually requested, and so this module stays importable if a
    # grammar wheel is missing.
    from app.parsing.tree_sitter_parser import TreeSitterParser

    return TreeSitterParser()

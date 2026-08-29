"""Roadmap 2.4/2.5 - semantic chunking. This is the point of Phase 2.

`naive_chunker` cut files every 40 lines and produced evidence that lied: asked
how `psf/requests` handles redirects, the system read a chunk that spliced the
tail of `head()` onto the signature of `post()` and answered confidently wrong.
The model was not hallucinating - the chunk was. Cutting on symbol boundaries is
the only fix (CLAUDE.md rule 1).

Two invariants hold everywhere below, and both exist to keep citations honest:

1. **Content is exact.** A chunk's text is the file's own lines, verbatim. No
   synthesised class headers, no injected context. `content` pasted back into the
   file at `start_line` reproduces the file.
2. **Every line is reachable.** Symbol chunks cover the definitions; residual
   chunks cover everything between them - module docstrings, imports, top-level
   constants, a trailing `if __name__ == "__main__":`. Nothing in an indexed file
   is invisible to retrieval.

Parent context is carried in metadata (`symbol` is qualified - `UserRepository.get_user`
- and `parent_symbol` names the container) rather than by prepending a fake
`class UserRepository:` line, which would break invariant 1.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from app.chunking.naive_chunker import (
    CHARS_PER_TOKEN,
    CodeChunk,
    build_chunk_id,
    line_windows,
    read_source,
)
from app.config import get_settings
from app.ingestion.language_detector import NON_CODE_LANGUAGES
from app.parsing.parser import ParseResult, get_parser
from app.parsing.symbol_extractor import HEADER_ONLY_KINDS, Symbol, first_child_line

logger = logging.getLogger(__name__)
settings = get_settings()

#: Structured data rather than prose. Chunked by line window, but typed so the
#: retriever and the UI can tell configuration from code.
CONFIG_LANGUAGES = NON_CODE_LANGUAGES - {"Markdown"}

CHUNK_TYPE_FILE = "file"
CHUNK_TYPE_DOC = "documentation_section"
CHUNK_TYPE_CONFIG = "configuration_section"

#: Kinds whose parent already contains them as one unit. A closure inside a
#: function is not indexed separately - it would duplicate its parent's text.
_NON_CONTAINER_PARENTS = frozenset({"function", "method", "test"})

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def max_chunk_chars() -> int:
    """Character budget standing in for the embedding model's token limit.

    Still a 4-chars-per-token approximation. Counting real tokens would mean
    loading the embedding model inside the chunker, coupling two layers that are
    deliberately independent; the approximation only has to be conservative.
    """
    return settings.max_chunk_tokens * CHARS_PER_TOKEN


# -- span plumbing ---------------------------------------------------------
class _Span:
    """A 1-indexed inclusive line range plus the metadata its chunks inherit."""

    __slots__ = ("start", "end", "chunk_type", "symbol", "parent_symbol")

    def __init__(
        self,
        start: int,
        end: int,
        chunk_type: str,
        symbol: str | None = None,
        parent_symbol: str | None = None,
    ) -> None:
        self.start = start
        self.end = end
        self.chunk_type = chunk_type
        self.symbol = symbol
        self.parent_symbol = parent_symbol


def _trim_blank_edges(lines: list[str], span: _Span) -> tuple[int, int] | None:
    """Shrink a span to its first and last non-blank line, or None if empty.

    Spans routinely arrive padded: a class header runs up to the line before its
    first method, a residual run starts right after the previous definition. A
    citation should point at code, not at the blank lines around it, so every
    chunk this module emits begins and ends on a line with content.
    """
    start, end = span.start, span.end
    while start <= end and not lines[start - 1].strip():
        start += 1
    while end >= start and not lines[end - 1].strip():
        end -= 1
    return (start, end) if start <= end else None


def _emit(
    span: _Span,
    lines: list[str],
    *,
    repository_id: str,
    file_path: str,
    language: str,
    commit_hash: str | None,
) -> Iterator[CodeChunk]:
    """Turn one span into chunks, sub-splitting if it exceeds the model's budget.

    Sub-chunks inherit the full symbol metadata and keep true line ranges, so a
    citation into part three of a long function still points at the right lines
    (CLAUDE.md review rule 4).
    """
    bounds = _trim_blank_edges(lines, span)
    if bounds is None:
        return  # whitespace is not evidence
    span_start, span_end = bounds

    slice_ = lines[span_start - 1 : span_end]
    budget = max_chunk_chars()
    joined = "\n".join(slice_)
    if len(joined) <= budget:
        ranges: Iterable[tuple[int, int]] = [(span_start, span_end)]
    else:
        ranges = [
            (span_start + start, span_start + end - 1)
            for start, end in line_windows(
                len(slice_),
                slice_,
                max(1, settings.chunk_max_lines),
                budget,
                max(0, min(settings.chunk_overlap_lines, settings.chunk_max_lines - 1)),
            )
        ]

    for start_line, end_line in ranges:
        content = "\n".join(lines[start_line - 1 : end_line])
        if not content.strip():
            continue
        yield CodeChunk(
            chunk_id=build_chunk_id(repository_id, file_path, start_line, end_line),
            repository_id=repository_id,
            file_path=file_path,
            language=language,
            content=content,
            start_line=start_line,
            end_line=end_line,
            chunk_type=span.chunk_type,
            symbol=span.symbol,
            parent_symbol=span.parent_symbol,
            commit_hash=commit_hash,
        )


def _is_substantive(lines: list[str], span: _Span) -> bool:
    """Whether a residual run is worth indexing on its own.

    A brace-language class leaves its closing `}` uncovered once the members are
    chunked separately. Storing that as a retrievable chunk is pure noise, so a
    run has to contain at least one alphanumeric character to survive.
    """
    return any(char.isalnum() for char in "".join(lines[span.start - 1 : span.end]))


def _residual_spans(covered: set[int], lines: list[str]) -> list[_Span]:
    """Maximal runs of lines no symbol chunk claimed."""
    spans: list[_Span] = []
    start: int | None = None
    total_lines = len(lines)
    for line in range(1, total_lines + 1):
        if line in covered:
            if start is not None:
                spans.append(_Span(start, line - 1, CHUNK_TYPE_FILE))
                start = None
        elif start is None:
            start = line
    if start is not None:
        spans.append(_Span(start, total_lines, CHUNK_TYPE_FILE))
    return [span for span in spans if _is_substantive(lines, span)]


# -- per-language strategies ----------------------------------------------
def _symbol_spans(symbols: list[Symbol]) -> list[_Span]:
    """One span per indexable symbol, with containers cut down to their header.

    A class is indexed as its declaration, docstring and fields only; its methods
    are separate chunks. Without that cut a 400-line class is stored twice.
    """
    by_name = {s.qualified_name: s for s in symbols}
    spans: list[_Span] = []

    for symbol in symbols:
        parent = by_name.get(symbol.parent) if symbol.parent else None
        if parent is not None and parent.kind in _NON_CONTAINER_PARENTS:
            continue  # a closure travels with the function that owns it

        end = symbol.end_line
        if symbol.kind in HEADER_ONLY_KINDS:
            child = first_child_line(symbol, symbols)
            if child is not None:
                end = child - 1
        if end < symbol.start_line:
            continue

        spans.append(
            _Span(
                symbol.start_line,
                end,
                symbol.kind,
                symbol=symbol.qualified_name,
                parent_symbol=symbol.parent,
            )
        )
    return spans


def _markdown_spans(lines: list[str]) -> list[_Span]:
    """Split documentation at ATX headings; the heading becomes the symbol."""
    starts: list[tuple[int, str]] = [
        (index + 1, match.group(2))
        for index, line in enumerate(lines)
        if (match := _HEADING.match(line))
    ]
    if not starts:
        return [_Span(1, len(lines), CHUNK_TYPE_DOC)]

    spans: list[_Span] = []
    if starts[0][0] > 1:
        spans.append(_Span(1, starts[0][0] - 1, CHUNK_TYPE_DOC))
    for position, (start, title) in enumerate(starts):
        end = starts[position + 1][0] - 1 if position + 1 < len(starts) else len(lines)
        spans.append(_Span(start, end, CHUNK_TYPE_DOC, symbol=title))
    return spans


def _whole_file_span(lines: list[str], chunk_type: str) -> list[_Span]:
    """Fallback: the file as one span, sub-split by `_emit` if it is too big."""
    return [_Span(1, len(lines), chunk_type)]


# -- entry points ----------------------------------------------------------
def chunk_text(
    text: str,
    *,
    repository_id: str,
    file_path: str,
    language: str,
    commit_hash: str | None = None,
) -> list[CodeChunk]:
    """Chunk one file's source. Never raises for malformed input."""
    chunks, _ = chunk_and_parse(
        text,
        repository_id=repository_id,
        file_path=file_path,
        language=language,
        commit_hash=commit_hash,
    )
    return chunks


def chunk_and_parse(
    text: str,
    *,
    repository_id: str,
    file_path: str,
    language: str,
    commit_hash: str | None = None,
) -> tuple[list[CodeChunk], ParseResult | None]:
    """Chunk one file *and* hand back the parse it was chunked from.

    Roadmap 5.0. Chunking already parses every file; the `ParseResult` it
    produces holds exactly the symbols and imports the code graph needs. Throwing
    it away and re-parsing in a second pass would double the parse cost of every
    ingest for no new information.

    `None` means no parse happened - Markdown, a configuration file, a language
    with no grammar, or a parser failure. Those files simply contribute no graph
    nodes; they still produce chunks.
    """
    lines = text.splitlines()
    if not lines:
        return [], None

    spans, parsed = _spans_for(text, lines, file_path=file_path, language=language)
    chunks = [
        chunk
        for span in spans
        for chunk in _emit(
            span,
            lines,
            repository_id=repository_id,
            file_path=file_path,
            language=language,
            commit_hash=commit_hash,
        )
    ]
    chunks.sort(key=lambda c: (c.start_line, c.end_line))
    return chunks, parsed


def _spans_for(
    text: str, lines: list[str], *, file_path: str, language: str
) -> tuple[list[_Span], ParseResult | None]:
    if language == "Markdown":
        return _markdown_spans(lines), None
    if language in CONFIG_LANGUAGES:
        return _whole_file_span(lines, CHUNK_TYPE_CONFIG), None

    parser = get_parser()
    if not parser.supports(language):
        return _whole_file_span(lines, CHUNK_TYPE_FILE), None

    try:
        result = parser.parse(text, file_path=file_path, language=language)
    except Exception:  # noqa: BLE001 - roadmap 2.6: log the failure, keep the run
        logger.exception("Parsing failed for %s; falling back to line windows", file_path)
        return _whole_file_span(lines, CHUNK_TYPE_FILE), None

    if result.had_errors:
        # Not fatal. tree-sitter recovers, so a file with a syntax error still
        # yields most of its symbols - and the rest is covered by residuals.
        logger.warning(
            "%s has syntax errors; indexed %d symbol(s) from the parseable parts",
            file_path,
            result.symbol_count,
        )

    if not result.symbols:
        # Still return the parse: a file with no definitions can still carry
        # imports, which are IMPORTS edges.
        return _whole_file_span(lines, CHUNK_TYPE_FILE), result

    spans = _symbol_spans(list(result.symbols))
    covered = {line for span in spans for line in range(span.start, span.end + 1)}
    return spans + _residual_spans(covered, lines), result


def chunk_file(
    absolute_path: Path,
    relative_path: Path | str,
    *,
    repository_id: str,
    language: str,
    commit_hash: str | None = None,
) -> list[CodeChunk]:
    """Chunk one file on disk. Returns [] when it cannot be read."""
    chunks, _ = chunk_file_and_parse(
        absolute_path,
        relative_path,
        repository_id=repository_id,
        language=language,
        commit_hash=commit_hash,
    )
    return chunks


def chunk_file_and_parse(
    absolute_path: Path,
    relative_path: Path | str,
    *,
    repository_id: str,
    language: str,
    commit_hash: str | None = None,
) -> tuple[list[CodeChunk], ParseResult | None]:
    """`chunk_file`, keeping the parse for the graph stage. See `chunk_and_parse`."""
    text = read_source(absolute_path)
    if text is None:
        return [], None
    return chunk_and_parse(
        text,
        repository_id=repository_id,
        file_path=Path(relative_path).as_posix(),
        language=language,
        commit_hash=commit_hash,
    )

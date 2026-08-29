"""Roadmap 1.4 - line-window chunking.

DELIBERATELY TEMPORARY. Splitting code on line counts cuts functions in half and
is exactly what CLAUDE.md rule 1 forbids as a primary strategy; Phase 2 replaces
it with tree-sitter symbol chunks. It exists only so the rest of the Phase 1
pipeline (embed -> index -> retrieve -> answer) can be built and tested end to
end before the parser lands.

What must survive into Phase 2 is the CodeChunk contract below, above all the
line numbering: start_line/end_line are 1-indexed and inclusive, and every
citation the system ever emits is only as trustworthy as these two integers.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from app.config import get_settings

settings = get_settings()

#: Fixed namespace so chunk ids are stable across ingestion runs: re-ingesting an
#: unchanged file produces identical ids, which makes re-indexing idempotent.
CHUNK_NAMESPACE = uuid.UUID("c0debabe-1a2b-4c3d-8e4f-5a6b7c8d9e0f")

#: Rough bytes-per-token for source code. Only used to keep a window inside the
#: embedding model's token limit; Phase 2 can afford to count tokens properly.
CHARS_PER_TOKEN = 4


@dataclass(frozen=True)
class CodeChunk:
    """One unit of retrievable evidence.

    Mirrors the chunk payload contract in CLAUDE.md. `symbol`, `parent_symbol`
    and the richer `chunk_type` values stay empty until Phase 2 can fill them.
    """

    chunk_id: str
    repository_id: str
    file_path: str  # posix-style, relative to the repository root
    language: str
    content: str
    start_line: int  # 1-indexed, inclusive
    end_line: int  # 1-indexed, inclusive
    chunk_type: str = "file"
    symbol: str | None = None
    parent_symbol: str | None = None
    commit_hash: str | None = None

    @property
    def line_count(self) -> int:
        return self.end_line - self.start_line + 1

    @property
    def citation(self) -> str:
        """The `path:start-end` form shown to users."""
        return f"{self.file_path}:{self.start_line}-{self.end_line}"

    def to_payload(self) -> dict:
        """Payload stored alongside the vector.

        `repository_id` is included because every query filters on it - that
        filter is what keeps repositories isolated (CLAUDE.md rule 2).
        """
        return {
            "chunk_id": self.chunk_id,
            "repository_id": self.repository_id,
            "file_path": self.file_path,
            "language": self.language,
            "symbol": self.symbol,
            "parent_symbol": self.parent_symbol,
            "chunk_type": self.chunk_type,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "commit_hash": self.commit_hash,
            "content": self.content,
        }


def build_chunk_id(repository_id: str, file_path: str, start_line: int, end_line: int) -> str:
    """Deterministic, and already in the UUID form Qdrant requires for point ids."""
    key = f"{repository_id}|{file_path}|{start_line}|{end_line}"
    return str(uuid.uuid5(CHUNK_NAMESPACE, key))


def read_source(path: Path) -> str | None:
    """Read a source file, or None if it cannot be read.

    Decodes as UTF-8 replacing bad bytes rather than raising: one undecodable
    file must not abort an ingestion run (CLAUDE.md rule 5).
    """
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def line_windows(
    line_total: int,
    lines: list[str],
    max_lines: int,
    max_chars: int,
    overlap: int,
) -> Iterator[tuple[int, int]]:
    """Yield half-open [start, end) line index ranges covering the file.

    Public because Phase 2 reuses it: a symbol too large for the embedding model
    is sub-split with exactly this windowing (CLAUDE.md review rule 4).

    A window closes on whichever limit hits first, lines or characters, so a file
    of very long lines still produces chunks the embedding model can accept.
    """
    start = 0
    while start < line_total:
        end = start
        chars = 0
        while end < line_total and (end - start) < max_lines:
            # +1 for the newline that rejoining will add back.
            width = len(lines[end]) + 1
            # `end > start` keeps a single over-long line from producing an
            # empty window - it is emitted alone and truncation is the
            # embedder's problem, not the chunker's.
            if end > start and chars + width > max_chars:
                break
            chars += width
            end += 1

        yield start, end

        if end >= line_total:
            return
        # max(start + 1, ...) guarantees forward progress even when overlap is
        # configured larger than the window itself.
        start = max(start + 1, end - overlap)


def chunk_text(
    text: str,
    *,
    repository_id: str,
    file_path: str,
    language: str,
    commit_hash: str | None = None,
    max_lines: int | None = None,
    overlap_lines: int | None = None,
) -> list[CodeChunk]:
    """Split source text into overlapping line windows.

    Line endings are normalised to LF in the stored content; line *numbers* are
    unaffected, so citations still line up with the file on disk.
    """
    lines = text.splitlines()
    if not lines:
        return []

    window = max_lines if max_lines is not None else settings.chunk_max_lines
    overlap = overlap_lines if overlap_lines is not None else settings.chunk_overlap_lines
    window = max(1, window)
    overlap = max(0, min(overlap, window - 1))
    max_chars = settings.max_chunk_tokens * CHARS_PER_TOKEN

    chunks: list[CodeChunk] = []
    for start, end in line_windows(len(lines), lines, window, max_chars, overlap):
        content = "\n".join(lines[start:end])
        if not content.strip():
            continue  # windows of pure whitespace are not evidence
        start_line = start + 1  # to 1-indexed, inclusive
        end_line = end
        chunks.append(
            CodeChunk(
                chunk_id=build_chunk_id(repository_id, file_path, start_line, end_line),
                repository_id=repository_id,
                file_path=file_path,
                language=language,
                content=content,
                start_line=start_line,
                end_line=end_line,
                commit_hash=commit_hash,
            )
        )
    return chunks


def chunk_file(
    absolute_path: Path,
    relative_path: Path | str,
    *,
    repository_id: str,
    language: str,
    commit_hash: str | None = None,
) -> list[CodeChunk]:
    """Chunk one file on disk. Returns [] when it cannot be read."""
    text = read_source(absolute_path)
    if text is None:
        return []
    return chunk_text(
        text,
        repository_id=repository_id,
        file_path=Path(relative_path).as_posix(),
        language=language,
        commit_hash=commit_hash,
    )

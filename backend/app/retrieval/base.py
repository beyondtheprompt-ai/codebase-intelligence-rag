"""Roadmap 1.6 - the vector store contract.

Nothing outside app/retrieval may import a vector database SDK (CLAUDE.md
provider abstraction rule).

The isolation rule is enforced structurally here: `repository_id` is a REQUIRED
keyword-only argument on every read. It is not possible to call search() without
naming a repository, so a cross-repository leak has to be a deliberate act rather
than a forgotten filter.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.chunking.naive_chunker import CodeChunk
from app.retrieval.sparse_encoder import SparseVector


@dataclass(frozen=True)
class SearchResult:
    """A retrieved chunk and its relevance score.

    Carries the full payload so the context builder and citation service can work
    without a second round-trip to the database.
    """

    chunk_id: str
    score: float
    payload: dict[str, Any]

    @property
    def file_path(self) -> str:
        return self.payload.get("file_path", "")

    @property
    def start_line(self) -> int:
        return int(self.payload.get("start_line", 0))

    @property
    def end_line(self) -> int:
        return int(self.payload.get("end_line", 0))

    @property
    def content(self) -> str:
        return self.payload.get("content", "")

    @property
    def language(self) -> str:
        return self.payload.get("language", "")

    @property
    def symbol(self) -> str | None:
        return self.payload.get("symbol")

    @property
    def commit_hash(self) -> str | None:
        return self.payload.get("commit_hash")

    @property
    def citation(self) -> str:
        return f"{self.file_path}:{self.start_line}-{self.end_line}"


class VectorStore(ABC):
    """Stores chunk vectors and searches them, always scoped to one repository."""

    @abstractmethod
    def ensure_collection(self, *, dimension: int, embedding_model: str) -> None:
        """Create the collection, or verify an existing one still matches.

        Implementations must refuse to proceed when the stored dimension or
        embedding model differs from what is being asked for: changing the model
        is a re-embed migration, never just a config flip.
        """

    @abstractmethod
    def upsert_chunks(
        self,
        chunks: Sequence[CodeChunk],
        vectors: Sequence[list[float]],
        sparse_vectors: Sequence[SparseVector] | None = None,
    ) -> int:
        """Index chunks with their vectors. Returns the number written.

        `sparse_vectors` is optional so a caller that only has dense vectors
        still works, but omitting it makes those chunks invisible to lexical
        search - they simply never match a sparse query.
        """

    @abstractmethod
    def search(
        self,
        query_vector: list[float],
        *,
        repository_id: str,
        limit: int | None = None,
        language: str | None = None,
        chunk_type: str | None = None,
    ) -> list[SearchResult]:
        """Nearest neighbours within one repository, best first."""

    @abstractmethod
    def hybrid_search(
        self,
        *,
        repository_id: str,
        query_vector: list[float] | None = None,
        sparse_vector: SparseVector | None = None,
        limit: int | None = None,
        language: str | None = None,
        chunk_type: str | None = None,
    ) -> list[SearchResult]:
        """Dense and lexical retrieval fused into one ranking, best first.

        Either vector may be omitted, in which case this degrades to whichever
        one was supplied. Passing neither is a programming error, not an empty
        query, and raises.
        """

    @abstractmethod
    def delete_repository(self, repository_id: str) -> None:
        """Remove every point for a repository (part of the DELETE cascade)."""

    @abstractmethod
    def count(self, repository_id: str | None = None) -> int:
        """Number of indexed chunks, for one repository or the whole collection."""

"""Roadmap 1.5 - the embedding contract.

Nothing outside this package may import an embedding SDK (CLAUDE.md provider
abstraction rule). Callers depend on EmbeddingProvider; swapping models or moving
to a hosted API means adding an implementation here and changing config, nothing
else.

Documents and queries get separate methods on purpose. Retrieval-tuned models are
asymmetric: BGE wants an instruction prefix on the query and none on the passage.
Collapsing these into one embed() is a quiet accuracy loss that no test would
obviously catch.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence


class EmbeddingProvider(ABC):
    """Turns text into vectors for indexing and search."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Recorded on the vector collection. Changing it is a re-embed migration."""

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Vector width. Must match what the collection was created with."""

    @abstractmethod
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed passages for indexing. Order of the result matches the input."""

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Embed a search query, applying any query-side instruction prefix."""

    def warm(self) -> None:
        """Load the model ahead of first use. Optional; default does nothing."""
        return None

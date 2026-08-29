"""Roadmap 1.5 - local sentence-transformers embedding provider.

The only module in the codebase allowed to import sentence_transformers.

Runs on CPU by default: the GPU has ~6 GB of VRAM and Ollama needs ~4.7 GB of it
for qwen2.5-coder:7b, so keeping embeddings off the GPU avoids evicting the LLM
and paying its ~37s cold start again.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from functools import lru_cache
from typing import TYPE_CHECKING

from app.config import get_settings
from app.embeddings.base import EmbeddingProvider

if TYPE_CHECKING:  # heavy import, only needed for type checking
    from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)
settings = get_settings()


class DimensionMismatchError(RuntimeError):
    """The loaded model does not produce the vector width the config promises.

    Raised loudly rather than tolerated: the collection is created with the
    configured dimension, so a mismatch would fail later, further from the cause.
    """


class SentenceTransformerEmbedder(EmbeddingProvider):
    """Local embedding model, loaded lazily and shared across calls.

    Loading costs seconds and hundreds of MB, so the model is loaded once on
    first use (or explicitly via warm()) and reused, never per call.
    """

    def __init__(
        self,
        model_name: str | None = None,
        *,
        device: str | None = None,
        batch_size: int | None = None,
        query_prefix: str | None = None,
        trust_remote_code: bool | None = None,
        expected_dimension: int | None = None,
    ) -> None:
        self._model_name = model_name or settings.embedding_model
        self._device = device or settings.embedding_device
        self._batch_size = batch_size or settings.embedding_batch_size
        self._query_prefix = (
            settings.embedding_query_prefix if query_prefix is None else query_prefix
        )
        self._trust_remote_code = (
            settings.embedding_trust_remote_code
            if trust_remote_code is None
            else trust_remote_code
        )
        self._expected_dimension = (
            settings.embedding_dimension if expected_dimension is None else expected_dimension
        )
        self._model: SentenceTransformer | None = None
        self._lock = threading.Lock()

    # -- lifecycle ---------------------------------------------------------
    def _ensure_model(self) -> SentenceTransformer:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:  # another thread won the race
                return self._model

            from sentence_transformers import SentenceTransformer

            logger.info("Loading embedding model %s on %s", self._model_name, self._device)
            model = SentenceTransformer(
                self._model_name,
                device=self._device,
                trust_remote_code=self._trust_remote_code,
            )

            # Renamed in sentence-transformers 6.x; keep working on both.
            read_dimension = getattr(
                model, "get_embedding_dimension", None
            ) or model.get_sentence_embedding_dimension
            actual = read_dimension()
            if actual != self._expected_dimension:
                raise DimensionMismatchError(
                    f"{self._model_name} produces {actual}-dim vectors but config "
                    f"declares {self._expected_dimension}. Update embedding_dimension "
                    "and re-embed - the collection stores the dimension it was built with."
                )

            self._model = model
            return model

    def warm(self) -> None:
        """Load the model now so the first request does not pay for it."""
        self._ensure_model()

    # -- contract ----------------------------------------------------------
    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._expected_dimension

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._ensure_model()
        vectors = model.encode(
            list(texts),
            batch_size=self._batch_size,
            # Unit-length vectors mean cosine similarity is a plain dot product,
            # and they are what BGE expects.
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [vector.tolist() for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        """Embed a query, prefixed with the model's retrieval instruction."""
        return self.embed_documents([f"{self._query_prefix}{text}"])[0]


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    """Shared provider instance. Import this rather than constructing directly."""
    return SentenceTransformerEmbedder()

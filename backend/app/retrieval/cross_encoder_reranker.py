"""Roadmap 4.1 - local cross-encoder reranker.

The only module allowed to import `sentence_transformers.CrossEncoder`.

Runs on CPU for the same reason the embedder does: the GPU has ~6 GB of VRAM and
Ollama holds ~4.7 GB of it for qwen2.5-coder:7b. Evicting the LLM to rerank would
trade a few hundred milliseconds here for its ~37s cold start on the next answer.

Cost is why this is a second stage and not the retriever. Every candidate needs
its own forward pass, so the work is linear in candidates - fine for 40, absurd
for an index. That also makes `candidate_k` the latency dial for the whole query
path, which is worth remembering before raising it.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from typing import TYPE_CHECKING

from app.config import get_settings
from app.retrieval.base import SearchResult
from app.retrieval.reranker import RerankerProvider, rerank_text

if TYPE_CHECKING:  # heavy import, only needed for type checking
    from sentence_transformers import CrossEncoder

logger = logging.getLogger(__name__)
settings = get_settings()


class CrossEncoderReranker(RerankerProvider):
    """Scores (query, chunk) pairs with a local cross-encoder, loaded lazily."""

    def __init__(
        self,
        model_name: str | None = None,
        *,
        device: str | None = None,
        batch_size: int | None = None,
        max_length: int | None = None,
    ) -> None:
        self._model_name = model_name or settings.reranker_model
        self._device = device or settings.reranker_device
        self._batch_size = batch_size or settings.reranker_batch_size
        self._max_length = max_length or settings.reranker_max_length
        self._model: CrossEncoder | None = None
        # Loading costs seconds and gigabytes, and ingestion runs on a background
        # thread while requests are served - so guard it rather than risk two
        # concurrent loads.
        self._lock = threading.Lock()

    @property
    def model_name(self) -> str:
        return self._model_name

    def _load(self) -> CrossEncoder:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import CrossEncoder

                    logger.info(
                        "Loading reranker %s on %s", self._model_name, self._device
                    )
                    self._model = CrossEncoder(
                        self._model_name,
                        device=self._device,
                        max_length=self._max_length,
                    )
        return self._model

    def warm(self) -> None:
        self._load()

    def rerank(
        self,
        query: str,
        results: Sequence[SearchResult],
        *,
        top_k: int | None = None,
    ) -> list[SearchResult]:
        wanted = top_k or len(results)
        if not results:
            return []
        if len(results) == 1:
            return list(results)

        pairs = [(query, rerank_text(result)) for result in results]
        scores = self._load().predict(pairs, batch_size=self._batch_size)

        rescored = [
            SearchResult(
                chunk_id=result.chunk_id,
                # The reranker's own score replaces retrieval's, so downstream can
                # tell which stage decided this ordering. These are logits and are
                # routinely negative.
                score=float(score),
                payload=result.payload,
            )
            for result, score in zip(results, scores, strict=True)
        ]
        # chunk_id breaks ties deterministically - two identical scores must not
        # reorder between runs, or an ablation measures noise.
        rescored.sort(key=lambda result: (-result.score, result.chunk_id))
        return rescored[:wanted]

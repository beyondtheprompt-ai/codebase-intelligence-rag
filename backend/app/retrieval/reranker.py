"""Roadmap 4.1 - the reranking contract.

Retrieval optimises for recall: fetch 40 candidates cheaply and accept that some
are wrong. Reranking optimises for precision: read each candidate *against the
question* and keep the best 8. The two stages want different models, which is why
this is a stage rather than a better retriever.

The difference is architectural, not just a matter of degree. A bi-encoder embeds
the question and the chunk separately, so it never gets to compare them - it can
only measure whether they land in the same neighbourhood. A cross-encoder reads
the pair together and can tell that a chunk *mentioning* redirects is not a chunk
that *implements* them. That costs a full forward pass per candidate, which is
precisely why it runs on 40 chunks and never on the whole index.

Same provider rule as everywhere else (CLAUDE.md): callers depend on
`RerankerProvider`, and only the adapter imports a model SDK.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from functools import lru_cache

from app.config import get_settings
from app.retrieval.base import SearchResult

settings = get_settings()


def rerank_text(result: SearchResult) -> str:
    """The passage shown to the reranker.

    Path and symbol are prepended for the same reason they are prepended for the
    embedder: `auth/login.py` and `UserRepository.get_user` carry real signal that
    a function body alone may not. Keeping the two representations aligned means
    the reranker judges the same thing retrieval matched.
    """
    header = result.file_path
    if result.symbol:
        header = f"{header} :: {result.symbol}"
    return f"{header}\n\n{result.content}"


class RerankerProvider(ABC):
    """Reorders retrieved candidates by reading each one against the query."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Recorded in timings and logs so an ablation can name what it measured."""

    @abstractmethod
    def rerank(
        self,
        query: str,
        results: Sequence[SearchResult],
        *,
        top_k: int | None = None,
    ) -> list[SearchResult]:
        """Return candidates reordered, best first.

        `top_k` of None means "rescore everything and truncate nothing". That is
        the normal call: cutting here would drop a candidate before the
        exact-symbol promotion downstream had a chance to lift it.

        Implementations must return `SearchResult`s carrying the *reranker's*
        score, not the retrieval score, so a caller can tell which stage produced
        the ordering. Scores from a cross-encoder are logits and may be negative;
        nothing downstream may assume otherwise.
        """

    def warm(self) -> None:
        """Load the model ahead of first use. Optional; default does nothing."""
        return None


class PassthroughReranker(RerankerProvider):
    """Keeps retrieval's order. The 'off' arm of the Phase 9 ablation.

    A real implementation rather than a None check, so the pipeline has one code
    path and reranking cannot be accidentally skipped in a way a test would miss.
    """

    @property
    def model_name(self) -> str:
        return "passthrough"

    def rerank(
        self,
        query: str,
        results: Sequence[SearchResult],
        *,
        top_k: int | None = None,
    ) -> list[SearchResult]:
        return list(results[: top_k] if top_k else results)


@lru_cache
def get_reranker() -> RerankerProvider:
    """Shared reranker. Returns the passthrough when reranking is switched off.

    The cross-encoder is imported lazily: it pulls in a model of a couple of
    gigabytes, and a run with reranking disabled should never pay for that.
    """
    if not settings.reranker_enabled:
        return PassthroughReranker()

    from app.retrieval.cross_encoder_reranker import CrossEncoderReranker

    return CrossEncoderReranker()

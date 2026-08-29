"""Roadmap 3.4 - one search entry point for the whole application.

Everything that retrieves evidence goes through `search()`: the chat endpoint,
the search endpoint, and later the graph expansion in Phase 6. Keeping it in one
function is what makes the repository filter unmissable and lets the fusion
strategy be swapped for the Phase 9 ablation by changing a config value.

**Why hybrid.** Dense retrieval answers "how does login work" and fails on
`authenticate_user`, because an embedding blurs exact identifiers into the region
of similar-looking code. Lexical retrieval is the mirror image: it finds the
identifier and understands nothing. Code search needs both, which is why Phase 1's
dense-only ranking put `HISTORY.md` in half the sources for a question about JWTs.

**Two fusion strategies**, because Phase 9 has to be able to measure the
difference:

* `rrf` (default) - Qdrant fuses by *rank* inside a single query. Robust, because
  it never has to compare a cosine similarity against a BM25 score, two numbers
  with no common scale. Ignores the configured weights by construction.
* `weighted` - two queries, each score list normalised to 0-1, then blended using
  `dense_weight` / `sparse_weight`. Tunable, but the normalisation is only as
  stable as the candidate set it saw.
"""

from __future__ import annotations

import logging
import time
from collections.abc import MutableMapping, Sequence

from app.config import get_settings
from app.embeddings.base import EmbeddingProvider
from app.embeddings.sentence_transformer import get_embedding_provider
from app.retrieval.base import SearchResult, VectorStore
from app.retrieval.qdrant_store import get_vector_store
from app.retrieval.reranker import PassthroughReranker, RerankerProvider, get_reranker
from app.retrieval.sparse_encoder import encode_query, tokenize

logger = logging.getLogger(__name__)
settings = get_settings()

STRATEGY_RRF = "rrf"
STRATEGY_WEIGHTED = "weighted"
STRATEGIES = frozenset({STRATEGY_RRF, STRATEGY_WEIGHTED})


def _normalise(results: Sequence[SearchResult]) -> dict[str, float]:
    """Min-max each score list onto 0-1 so the two can be added at all.

    A single result, or a set of identical scores, maps to 1.0 rather than
    dividing by zero - it is the best of what that branch found.
    """
    if not results:
        return {}
    scores = [result.score for result in results]
    low, high = min(scores), max(scores)
    if high - low < 1e-9:
        return {result.chunk_id: 1.0 for result in results}
    return {
        result.chunk_id: (result.score - low) / (high - low) for result in results
    }


def _fuse_weighted(
    dense: Sequence[SearchResult],
    sparse: Sequence[SearchResult],
    limit: int,
) -> list[SearchResult]:
    dense_scores = _normalise(dense)
    sparse_scores = _normalise(sparse)

    # Payloads are identical for a given chunk id, so either branch can supply it.
    by_id = {result.chunk_id: result for result in [*sparse, *dense]}
    blended = [
        SearchResult(
            chunk_id=chunk_id,
            score=(
                settings.dense_weight * dense_scores.get(chunk_id, 0.0)
                + settings.sparse_weight * sparse_scores.get(chunk_id, 0.0)
            ),
            payload=result.payload,
        )
        for chunk_id, result in by_id.items()
    ]
    blended.sort(key=lambda result: (-result.score, result.chunk_id))
    return blended[:limit]


def _exact_symbol_matches(results: Sequence[SearchResult], query: str) -> set[str]:
    """Chunk ids whose own symbol is a name the user actually typed."""
    typed = set(tokenize(query))
    matched = set()
    for result in results:
        symbol = (result.symbol or "").lower()
        if not symbol:
            continue
        # Both forms, so `UserRepository.save_user` answers to the qualified name
        # and to `save_user` on its own.
        if symbol in typed or symbol.rsplit(".", 1)[-1] in typed:
            matched.add(result.chunk_id)
    return matched


def _promote_definitions(
    results: list[SearchResult], query: str
) -> list[SearchResult]:
    """Float chunks that *define* a typed name above ones that merely mention it.

    Fusion alone cannot do this. RRF combines *ranks*, so it throws away how
    certain the lexical side was, and a caller that is both semantically similar
    and contains the identifier can edge out the definition itself - which makes
    *"where is verify_password implemented?"* answer with `authenticate_user`,
    the function that calls it.

    The rule is the one an IDE's "go to symbol" applies, and it is narrow: it
    fires only on an exact match against a chunk's own symbol name, so
    conceptual questions are untouched - "how does a user log in" promotes
    nothing, because no symbol is named `log` or `in`.

    The bonus is the current top score, which guarantees any exact match
    outranks any non-match while keeping the list ordered by score. Doing it as a
    score adjustment rather than a re-sort keeps "best first" literally true.
    """
    if not settings.exact_symbol_priority or not results:
        return results

    matched = _exact_symbol_matches(results, query)
    if not matched or len(matched) == len(results):
        return results

    # The bonus has to be the score *span*, not the maximum. Cross-encoder
    # scores are logits and are routinely negative, and a negative maximum would
    # turn this promotion into a demotion. Span + epsilon guarantees any match
    # outranks any non-match whatever the sign or scale of the scores.
    scores = [result.score for result in results]
    bonus = (max(scores) - min(scores)) + 1e-9
    promoted = [
        SearchResult(
            chunk_id=result.chunk_id,
            score=result.score + bonus if result.chunk_id in matched else result.score,
            payload=result.payload,
        )
        for result in results
    ]
    promoted.sort(key=lambda result: (-result.score, result.chunk_id))
    return promoted


def search(
    query: str,
    *,
    repository_id: str,
    limit: int | None = None,
    language: str | None = None,
    chunk_type: str | None = None,
    strategy: str | None = None,
    embedder: EmbeddingProvider | None = None,
    store: VectorStore | None = None,
    reranker: RerankerProvider | None = None,
    timings: MutableMapping[str, float] | None = None,
) -> list[SearchResult]:
    """Retrieve evidence for one query within one repository, best first.

    `repository_id` is keyword-only and required at every layer beneath this, so
    a cross-repository leak cannot happen by forgetting an argument.

    The stages run widest-first: retrieve `candidate_k` candidates cheaply,
    rerank them by reading each against the question, apply the exact-symbol
    promotion, and only then cut to what the caller asked for. Truncating earlier
    would throw away candidates before the stage that can recognise them.

    Pass `timings` to collect per-stage milliseconds - Phase 9's ablation needs
    the cost of each stage, not just its benefit.
    """
    if not query.strip():
        return []

    started = time.perf_counter()
    embedder = embedder or get_embedding_provider()
    store = store or get_vector_store()
    reranker = reranker or get_reranker()

    # How many results the caller wants, and how deep the search goes to find
    # them. These are deliberately different numbers: fusing - and reranking -
    # only as many candidates as the caller asked for throws away the evidence
    # those stages exist to weigh. Asking for the top 3 still considers
    # `candidate_k` per branch.
    wanted = limit or settings.candidate_k
    depth = max(wanted, settings.candidate_k)

    mark = time.perf_counter()
    dense_vector = embedder.embed_query(query)
    # No sparse vector means either hybrid is off, or the question held no
    # indexable terms at all (punctuation, a single letter). Dense alone answers.
    sparse_vector = encode_query(query) if settings.hybrid_enabled else None
    encode_ms = (time.perf_counter() - mark) * 1000

    chosen = strategy or settings.fusion_strategy
    if sparse_vector and chosen not in STRATEGIES:
        logger.warning("Unknown fusion strategy %r; falling back to %s", chosen, STRATEGY_RRF)
        chosen = STRATEGY_RRF

    common = {
        "repository_id": repository_id,
        "limit": depth,
        "language": language,
        "chunk_type": chunk_type,
    }

    mark = time.perf_counter()
    if not sparse_vector:
        candidates = store.hybrid_search(query_vector=dense_vector, **common)
    elif chosen == STRATEGY_RRF:
        candidates = store.hybrid_search(
            query_vector=dense_vector, sparse_vector=sparse_vector, **common
        )
    else:
        # Weighted: each branch is asked separately so its scores can be
        # normalised on their own scale before being combined.
        candidates = _fuse_weighted(
            store.hybrid_search(query_vector=dense_vector, **common),
            store.hybrid_search(sparse_vector=sparse_vector, **common),
            depth,
        )
    retrieve_ms = (time.perf_counter() - mark) * 1000

    mark = time.perf_counter()
    reranked = reranker.rerank(query, candidates)
    rerank_ms = (time.perf_counter() - mark) * 1000

    results = _promote_definitions(reranked, query)[:wanted]

    total_ms = (time.perf_counter() - started) * 1000
    measured = {
        "encode_ms": encode_ms,
        "retrieve_ms": retrieve_ms,
        "rerank_ms": rerank_ms,
        "total_ms": total_ms,
        "candidates": float(len(candidates)),
        "returned": float(len(results)),
    }
    if timings is not None:
        timings.update(measured)
    logger.info(
        "search[%s%s] %d->%d in %.0fms (encode %.0f, retrieve %.0f, rerank %.0f)",
        chosen if sparse_vector else "dense",
        f"+{reranker.model_name}" if not isinstance(reranker, PassthroughReranker) else "",
        len(candidates), len(results), total_ms, encode_ms, retrieve_ms, rerank_ms,
    )
    return results

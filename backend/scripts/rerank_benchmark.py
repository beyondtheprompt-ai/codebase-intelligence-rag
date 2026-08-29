"""Roadmap 4.3 - A/B the reranker on a fixed query set, and time every stage.

    .venv\\Scripts\\python.exe scripts\\rerank_benchmark.py

Phase 4's DoD is a *measurable* precision gain, which means a benchmark rather
than an opinion. This is the smallest honest version of one: a fixed set of
questions over `psf/requests` with hand-verified expected symbols, run twice -
once with reranking off, once on - reporting the retrieval metrics from spec §32.

It is deliberately a script and not a test. It needs a real embedding model, a
real cross-encoder and a real repository; a test suite that pulled three
gigabytes of models would stop being run. Phase 9 grows this into the full
evaluation harness with the ablation table.

The index is cached under `data/benchmark_qdrant`, so only the first run pays for
embedding. Delete that directory after changing chunking or embeddings.
"""

from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.chunking.code_chunker import chunk_file  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.embeddings.sentence_transformer import get_embedding_provider  # noqa: E402
from app.ingestion.file_filter import discover_files  # noqa: E402
from app.retrieval.hybrid_search import search  # noqa: E402
from app.retrieval.qdrant_store import QdrantVectorStore  # noqa: E402
from app.retrieval.reranker import PassthroughReranker  # noqa: E402
from app.retrieval.sparse_encoder import encode_document  # noqa: E402

settings = get_settings()

REPOSITORY = Path("../data/repos/repo_psf-requests_a3d1696c5c")
INDEX_PATH = Path("../data/benchmark_qdrant")
REPOSITORY_ID = "psf_requests"

#: (question, expected qualified symbol). Every target was verified to exist at
#: the indexed commit before being written down - a benchmark whose ground truth
#: is guessed measures nothing.
QUERIES: list[tuple[str, str]] = [
    # Conceptual questions: the wording shares few or no tokens with the answer,
    # so these are where a cross-encoder should earn its keep.
    ("how are redirects followed after a response", "SessionRedirectMixin.resolve_redirects"),
    ("how is a proxy chosen for a request", "resolve_proxies"),
    ("how does the adapter actually send a request", "HTTPAdapter.send"),
    ("how is the character encoding of a response decided", "get_encoding_from_headers"),
    ("how are cookies turned into a plain dictionary", "dict_from_cookiejar"),
    ("how is basic authentication encoded", "_basic_auth_str"),
    ("how is the request body prepared", "PreparedRequest.prepare_body"),
    ("how is the length of an upload determined", "super_len"),
    ("how is the encoding of a json payload guessed", "guess_json_utf"),
    ("how is response content streamed in pieces", "Response.iter_content"),
    (
        "what happens to authentication when a request is redirected",
        "SessionRedirectMixin.rebuild_auth",
    ),
    ("how are invalid header values rejected", "check_header_validity"),
    # Exact identifiers: already handled by hybrid retrieval, included to prove
    # reranking does not regress them.
    ("cookiejar_from_dict", "cookiejar_from_dict"),
    ("HTTPBasicAuth", "HTTPBasicAuth"),
    ("Session.prepare_request", "Session.prepare_request"),
]

K = 8


def build_index():
    embedder = get_embedding_provider()
    fresh = not INDEX_PATH.exists()
    store = QdrantVectorStore(path=INDEX_PATH, collection_name="benchmark")
    store.ensure_collection(dimension=embedder.dimension, embedding_model=embedder.model_name)

    if not fresh and store.count(REPOSITORY_ID):
        print(f"reusing cached index: {store.count(REPOSITORY_ID)} chunks")
        return store, embedder

    chunks = [
        chunk
        for found in discover_files(REPOSITORY).files
        for chunk in chunk_file(
            REPOSITORY / found.path,
            found.path,
            repository_id=REPOSITORY_ID,
            language=found.language,
        )
    ]
    texts = [f"{c.file_path}\n\n{c.content}" for c in chunks]
    started = time.time()
    for i in range(0, len(chunks), 64):
        batch, batch_texts = chunks[i : i + 64], texts[i : i + 64]
        store.upsert_chunks(
            batch,
            embedder.embed_documents(batch_texts),
            [
                encode_document(text, symbol=chunk.symbol)
                for chunk, text in zip(batch, batch_texts, strict=True)
            ],
        )
    print(f"indexed {len(chunks)} chunks in {time.time() - started:.0f}s")
    return store, embedder


def rank_of(results, expected: str) -> int | None:
    """1-based rank of the expected symbol, or None if it never appears."""
    for position, result in enumerate(results, start=1):
        if result.symbol == expected:
            return position
    return None


def evaluate(label, store, embedder, reranker):
    ranks: list[int | None] = []
    stage_times: list[dict[str, float]] = []

    print(f"\n{'=' * 78}\n{label}\n{'=' * 78}")
    for question, expected in QUERIES:
        timings: dict[str, float] = {}
        results = search(
            question,
            repository_id=REPOSITORY_ID,
            store=store,
            embedder=embedder,
            reranker=reranker,
            limit=K,
            timings=timings,
        )
        rank = rank_of(results, expected)
        ranks.append(rank)
        stage_times.append(timings)
        marker = f"#{rank}" if rank else "--"
        print(f"  {marker:>3}  {question[:52]:52s} -> {expected}")
        if rank != 1 and results:
            print(f"       got: {results[0].symbol} ({results[0].file_path})")

    found = [r for r in ranks if r]
    hit_at_1 = sum(1 for r in ranks if r == 1)
    mrr = sum(1 / r for r in found) / len(ranks)
    latency = statistics.median(t["total_ms"] for t in stage_times)
    rerank_ms = statistics.median(t["rerank_ms"] for t in stage_times)

    print(
        f"\n  Hit@1 {hit_at_1}/{len(ranks)}   Recall@{K} {len(found)}/{len(ranks)}   "
        f"MRR {mrr:.3f}   median {latency:.0f}ms (rerank {rerank_ms:.0f}ms)"
    )
    return {"hit1": hit_at_1, "recall": len(found), "mrr": mrr, "ms": latency}


def main() -> int:
    if not REPOSITORY.exists():
        print(f"missing clone: {REPOSITORY}", file=sys.stderr)
        return 1

    store, embedder = build_index()
    embedder.warm()

    off = evaluate("RERANKING OFF (hybrid retrieval only)", store, embedder, PassthroughReranker())

    from app.retrieval.cross_encoder_reranker import CrossEncoderReranker

    cross_encoder = CrossEncoderReranker()
    started = time.time()
    cross_encoder.warm()
    print(f"\nloaded {cross_encoder.model_name} in {time.time() - started:.0f}s")
    on = evaluate(f"RERANKING ON ({cross_encoder.model_name})", store, embedder, cross_encoder)

    print(f"\n{'=' * 78}\nRESULT\n{'=' * 78}")
    print(f"  Hit@1     {off['hit1']:>2} -> {on['hit1']:<2}  ({on['hit1'] - off['hit1']:+d})")
    delta = on["recall"] - off["recall"]
    print(f"  Recall@{K}  {off['recall']:>2} -> {on['recall']:<2}  ({delta:+d})")
    print(f"  MRR       {off['mrr']:.3f} -> {on['mrr']:.3f}  ({on['mrr'] - off['mrr']:+.3f})")
    print(f"  Latency   {off['ms']:.0f}ms -> {on['ms']:.0f}ms  ({on['ms'] - off['ms']:+.0f}ms)")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

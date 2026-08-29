"""Roadmap step 0.4 - environment spike.

Proves every load-bearing library actually works on this machine BEFORE any real
code depends on it. This box has no C compiler, so a package that needs to build
from source fails here rather than three phases later.

The critical unknown it answers: does embedded Qdrant (local mode, no server)
support SPARSE VECTORS and FUSION QUERIES? Phase 3's hybrid retrieval design
depends on the answer. If it does not, the fallback is rank_bm25 + manual RRF.

Run:
    cd backend
    .venv\\Scripts\\python.exe scripts\\spike_environment.py

Deliberately kept in the repo rather than thrown away: it doubles as an
environment doctor when something breaks later.
"""

from __future__ import annotations

import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402

settings = get_settings()
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str):
    """Decorator: run a check, record pass/fail, never let one failure stop the rest."""

    def wrapper(fn):
        print(f"\n>>> {name}")
        try:
            detail = fn() or ""
            RESULTS.append((name, True, detail))
            print(f"    [PASS] {detail}")
        except Exception as exc:  # noqa: BLE001 - the point is to catch everything
            detail = f"{type(exc).__name__}: {exc}"
            RESULTS.append((name, False, detail))
            print(f"    [FAIL] {detail}")
            traceback.print_exc(limit=3)
        return fn

    return wrapper


# --------------------------------------------------------------------------
# 1. tree-sitter (Phase 2). Version-skew between the core bindings and the
#    per-language wheels is a real ABI risk worth catching now.
# --------------------------------------------------------------------------
@check("tree-sitter: Python grammar")
def _ts_python() -> str:
    import tree_sitter_python
    from tree_sitter import Language, Parser

    parser = Parser(Language(tree_sitter_python.language()))
    source = b"class A:\n    def method(self):\n        helper()\n"
    tree = parser.parse(source)
    root = tree.root_node
    assert not root.has_error, "fixture source should parse cleanly"
    kinds = [c.type for c in root.children]
    return f"root={root.type}, children={kinds}"


@check("tree-sitter: TypeScript grammar")
def _ts_typescript() -> str:
    import tree_sitter_typescript
    from tree_sitter import Language, Parser

    parser = Parser(Language(tree_sitter_typescript.language_typescript()))
    tree = parser.parse(b"export function add(a: number, b: number): number { return a + b; }\n")
    assert not tree.root_node.has_error
    return f"root={tree.root_node.type}"


@check("tree-sitter: error recovery on broken source")
def _ts_broken() -> str:
    """Ingestion resilience depends on tree-sitter flagging, not crashing on, bad input."""
    import tree_sitter_python
    from tree_sitter import Language, Parser

    parser = Parser(Language(tree_sitter_python.language()))
    tree = parser.parse(b"def never_closes(\n    a,\n    b\n")
    assert tree.root_node.has_error, "broken source should report has_error"
    return "broken source reports has_error (no crash)"


# --------------------------------------------------------------------------
# 2. Embedded Qdrant - dense, sparse, and fusion. THE decisive check.
# --------------------------------------------------------------------------
@check("Qdrant: embedded local mode, dense + sparse + RRF fusion")
def _qdrant() -> str:
    from qdrant_client import QdrantClient, models

    with tempfile.TemporaryDirectory() as tmp:
        client = QdrantClient(path=tmp)
        try:
            client.create_collection(
                collection_name="spike",
                vectors_config={
                    "dense": models.VectorParams(size=4, distance=models.Distance.COSINE)
                },
                sparse_vectors_config={"sparse": models.SparseVectorParams()},
            )
            client.upsert(
                collection_name="spike",
                points=[
                    models.PointStruct(
                        id=1,
                        vector={
                            "dense": [0.9, 0.1, 0.0, 0.0],
                            "sparse": models.SparseVector(indices=[10, 20], values=[0.8, 0.4]),
                        },
                        payload={"repository_id": "repo_a", "symbol": "authenticate_user"},
                    ),
                    models.PointStruct(
                        id=2,
                        vector={
                            "dense": [0.0, 0.0, 0.9, 0.1],
                            "sparse": models.SparseVector(indices=[30], values=[0.9]),
                        },
                        payload={"repository_id": "repo_b", "symbol": "unrelated"},
                    ),
                ],
            )

            # Hybrid query with Reciprocal Rank Fusion, scoped by repository_id -
            # exactly the shape Phase 3 needs.
            hits = client.query_points(
                collection_name="spike",
                prefetch=[
                    models.Prefetch(query=[0.9, 0.1, 0.0, 0.0], using="dense", limit=10),
                    models.Prefetch(
                        query=models.SparseVector(indices=[10], values=[1.0]),
                        using="sparse",
                        limit=10,
                    ),
                ],
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                query_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="repository_id", match=models.MatchValue(value="repo_a")
                        )
                    ]
                ),
                limit=5,
            ).points

            assert hits, "fusion query returned nothing"
            assert hits[0].payload["repository_id"] == "repo_a", "repository_id filter leaked"
            return f"fusion OK, top hit id={hits[0].id} symbol={hits[0].payload['symbol']}"
        finally:
            client.close()


# --------------------------------------------------------------------------
# 3. Embeddings
# --------------------------------------------------------------------------
@check(f"sentence-transformers: {settings.embedding_model}")
def _embeddings() -> str:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(
        settings.embedding_model,
        device=settings.embedding_device,
        trust_remote_code=settings.embedding_trust_remote_code,
    )
    vectors = model.encode(["def add(a, b): return a + b", "how do I sum two numbers"])
    dim = len(vectors[0])
    note = ""
    if dim != settings.embedding_dimension:
        note = f"  <-- CONFIG MISMATCH: settings say {settings.embedding_dimension}"
    return f"dim={dim}{note}"


# --------------------------------------------------------------------------
# 4. LLM
# --------------------------------------------------------------------------
@check(f"Ollama: {settings.llm_model}")
def _ollama() -> str:
    import time

    import ollama

    # Generous timeout on purpose: the first request after a cold start pages
    # ~4.7 GB into VRAM and takes ~40s on this machine. Subsequent calls are
    # fast while the model stays resident (Ollama unloads it after ~5 min idle).
    client = ollama.Client(host=settings.ollama_host, timeout=settings.llm_timeout_seconds)
    available = [m.model for m in client.list().models]
    if settings.llm_model not in available:
        raise RuntimeError(f"model not pulled. Run: ollama pull {settings.llm_model}")

    start = time.time()
    reply = client.generate(
        model=settings.llm_model,
        prompt="Reply with exactly one word: ready",
        options={"temperature": 0, "num_predict": 10},
    )
    elapsed = time.time() - start
    return f"responded {reply.response.strip()[:30]!r} in {elapsed:.1f}s"


# --------------------------------------------------------------------------
# 5. Database
# --------------------------------------------------------------------------
@check("SQLAlchemy + SQLite: create tables")
def _database() -> str:
    from sqlalchemy import inspect

    from app.database.connection import engine, init_db

    init_db()
    tables = sorted(inspect(engine).get_table_names())
    assert {"repositories", "ingestion_jobs", "chunks"} <= set(tables)
    return f"tables={tables}"


# --------------------------------------------------------------------------
def main() -> int:
    print("\n" + "=" * 72)
    print("SPIKE SUMMARY")
    print("=" * 72)
    for name, ok, detail in RESULTS:
        print(f"{'[PASS]' if ok else '[FAIL]':7} {name}")
        if not ok:
            print(f"        {detail}")
    failed = [n for n, ok, _ in RESULTS if not ok]
    print("=" * 72)
    if failed:
        print(f"{len(failed)} of {len(RESULTS)} checks FAILED: {', '.join(failed)}")
        return 1
    print(f"All {len(RESULTS)} checks passed. Phase 0 DoD satisfied.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Shared pytest fixtures.

The provider fakes here exist so the suite stays fast. Loading the real
embedding model costs ~42s and the real LLM ~8s, which would make running tests
something you avoid. The fakes honour the same interfaces, so they exercise the
same call paths.

`FakeEmbedder` is a hashing vectorizer rather than random noise: texts sharing
words land near each other, so ranking assertions are meaningful instead of
arbitrary.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.chunking.code_chunker import chunk_file
from app.database import models  # noqa: F401  (registers models on Base)
from app.database.connection import Base
from app.embeddings.base import EmbeddingProvider
from app.generation.base import LLMProvider
from app.ingestion.file_filter import discover_files
from app.retrieval.base import SearchResult
from app.retrieval.qdrant_store import QdrantVectorStore
from app.retrieval.reranker import RerankerProvider
from app.retrieval.sparse_encoder import encode_document

#: The deterministic fixture repository. Tests assert against its exact contents,
#: so it must never be reformatted casually.
TINY_REPO = Path(__file__).parent / "fixtures" / "tiny_repo"

#: The TypeScript counterpart, added in Phase 2 so parser tests cover both
#: MVP languages. Same rule: exact line numbers are asserted against it.
TINY_TS = Path(__file__).parent / "fixtures" / "tiny_ts"

_WORD = re.compile(r"[a-z_]+")


@pytest.fixture
def tiny_repo() -> Path:
    return TINY_REPO


@pytest.fixture
def tiny_ts() -> Path:
    return TINY_TS


@pytest.fixture
def db_session():
    """An isolated in-memory database per test."""
    # StaticPool matters: "sqlite:///:memory:" otherwise gives each
    # connection its own empty database, and FastAPI runs endpoints in a
    # threadpool worker - so the request would not see these tables.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


class FakeEmbedder(EmbeddingProvider):
    """Deterministic hashing vectorizer. Similar text produces similar vectors."""

    def __init__(self, dimension: int = 64) -> None:
        self._dimension = dimension
        self.query_calls: list[str] = []

    @property
    def model_name(self) -> str:
        return "fake/test-embedder"

    @property
    def dimension(self) -> int:
        return self._dimension

    def _vector(self, text: str) -> list[float]:
        buckets = [0.0] * self._dimension
        for word in _WORD.findall(text.lower()):
            digest = hashlib.md5(word.encode()).hexdigest()  # noqa: S324 - not security
            buckets[int(digest, 16) % self._dimension] += 1.0
        norm = math.sqrt(sum(value * value for value in buckets))
        if norm == 0:
            # A zero vector is undefined under cosine distance.
            return [1.0] + [0.0] * (self._dimension - 1)
        return [value / norm for value in buckets]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        self.query_calls.append(text)
        return self._vector(text)


class FakeReranker(RerankerProvider):
    """Reorders by a scripted preference, and records what it was asked.

    Deliberately not a real model: the cross-encoder is ~2 GB and several
    seconds per load. Its scores are negative on purpose, because a real
    cross-encoder returns logits and anything downstream that assumes positive
    scores must fail here rather than in production.
    """

    def __init__(self, prefer: str | None = None) -> None:
        self.prefer = prefer
        self.calls: list[tuple[str, int]] = []

    @property
    def model_name(self) -> str:
        return "fake/test-reranker"

    def rerank(self, query, results, *, top_k=None):
        self.calls.append((query, len(results)))
        ranked = sorted(
            results,
            key=lambda result: (
                0 if self.prefer and self.prefer in (result.symbol or "") else 1,
                result.chunk_id,
            ),
        )
        rescored = [
            SearchResult(chunk_id=r.chunk_id, score=-1.0 - n, payload=r.payload)
            for n, r in enumerate(ranked)
        ]
        return rescored[:top_k] if top_k else rescored


class FakeLLM(LLMProvider):
    """Returns a scripted answer and records what it was asked."""

    def __init__(self, answer: str = "Handled in [Source 1].") -> None:
        self.answer = answer
        self.prompts: list[str] = []
        self.systems: list[str | None] = []

    @property
    def model_name(self) -> str:
        return "fake/test-llm"

    def generate(self, prompt: str, *, system=None, temperature=None, max_tokens=None) -> str:
        self.prompts.append(prompt)
        self.systems.append(system)
        return self.answer


@pytest.fixture
def fake_embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def vector_store(tmp_path, fake_embedder):
    """A throwaway embedded Qdrant store, isolated per test."""
    from app.retrieval.qdrant_store import QdrantVectorStore

    store = QdrantVectorStore(path=tmp_path / "qdrant", collection_name="test_chunks")
    store.ensure_collection(
        dimension=fake_embedder.dimension, embedding_model=fake_embedder.model_name
    )
    try:
        yield store
    finally:
        store.close()

@pytest.fixture(autouse=True)
def _never_load_the_real_reranker(monkeypatch):
    """Reranking is off unless a test opts in by passing its own reranker.

    Without this a single forgotten flag downloads a ~2 GB model in the middle
    of a test run.
    """
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "reranker_enabled", False)


@pytest.fixture
def fake_reranker() -> FakeReranker:
    return FakeReranker()


#: Repository ids used by the retrieval tests. Two of them, so every search can
#: prove it did not cross the boundary (CLAUDE.md rule 2).
SEARCH_REPO = "repo_main"
OTHER_REPO = "repo_other"


def _index(store, embedder, root, repository_id):
    chunks = [
        chunk
        for found in discover_files(root).files
        for chunk in chunk_file(
            root / found.path,
            found.path,
            repository_id=repository_id,
            language=found.language,
        )
    ]
    texts = [f"{c.file_path}\n\n{c.content}" for c in chunks]
    store.upsert_chunks(
        chunks,
        embedder.embed_documents(texts),
        [
            encode_document(text, symbol=chunk.symbol)
            for chunk, text in zip(chunks, texts, strict=True)
        ],
    )
    return chunks


@pytest.fixture(scope="module")
def indexed(tmp_path_factory):
    """tiny_repo indexed for real, plus a second repository to leak into.

    Module-scoped and shared by every retrieval test: building it costs a real
    Qdrant collection over both fixture repositories.
    """
    embedder = FakeEmbedder()
    store = QdrantVectorStore(
        path=tmp_path_factory.mktemp("qdrant"), collection_name="hybrid_test"
    )
    store.ensure_collection(
        dimension=embedder.dimension, embedding_model=embedder.model_name
    )
    _index(store, embedder, TINY_REPO, SEARCH_REPO)
    _index(store, embedder, TINY_TS, OTHER_REPO)
    yield store, embedder
    store.close()



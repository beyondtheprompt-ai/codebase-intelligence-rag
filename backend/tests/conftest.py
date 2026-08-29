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

from app.database import models  # noqa: F401  (registers models on Base)
from app.database.connection import Base
from app.embeddings.base import EmbeddingProvider
from app.generation.base import LLMProvider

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

"""Vector storage, and above all repository isolation.

CLAUDE.md rule 2 says every query is scoped by repository_id with no exceptions.
That is the rule most likely to be violated silently - nothing crashes when one
repository's chunks leak into another's answer, the answer is just quietly wrong
about which codebase it is describing. So it is tested directly and from both
directions.
"""

import pytest

from app.chunking.naive_chunker import chunk_text
from app.retrieval.qdrant_store import (
    CollectionMismatchError,
    QdrantVectorStore,
)

ALPHA = "def authenticate_user(name, password):\n    return verify_password(password)"
BETA = "def render_invoice(order):\n    return template.render(order=order)"


def _index(store, embedder, repository_id, source, path):
    chunks = chunk_text(
        source, repository_id=repository_id, file_path=path,
        language="Python", commit_hash="c0ffee",
    )
    store.upsert_chunks(chunks, embedder.embed_documents([c.content for c in chunks]))
    return chunks


def test_search_never_returns_another_repositorys_chunks(vector_store, fake_embedder):
    _index(vector_store, fake_embedder, "alpha", ALPHA, "auth/service.py")
    _index(vector_store, fake_embedder, "beta", BETA, "billing/invoice.py")

    query = fake_embedder.embed_query("authenticate user password")

    alpha_hits = vector_store.search(query, repository_id="alpha", limit=50)
    beta_hits = vector_store.search(query, repository_id="beta", limit=50)

    assert alpha_hits, "the matching repository must still return results"
    assert all(h.payload["repository_id"] == "alpha" for h in alpha_hits)
    assert all(h.payload["repository_id"] == "beta" for h in beta_hits)
    # Both directions: the strong match must not bleed into the other repository.
    assert all("authenticate" not in h.content for h in beta_hits)


def test_unknown_repository_returns_nothing(vector_store, fake_embedder):
    _index(vector_store, fake_embedder, "alpha", ALPHA, "auth/service.py")
    query = fake_embedder.embed_query("authenticate")
    assert vector_store.search(query, repository_id="does-not-exist") == []


def test_collection_metadata_point_is_never_a_search_result(vector_store, fake_embedder):
    _index(vector_store, fake_embedder, "alpha", ALPHA, "auth/service.py")
    hits = vector_store.search(
        fake_embedder.embed_query("anything at all"), repository_id="alpha", limit=50
    )
    assert all(h.payload.get("embedding_model") is None for h in hits)


def test_counts_are_per_repository_and_exclude_metadata(vector_store, fake_embedder):
    _index(vector_store, fake_embedder, "alpha", ALPHA, "a.py")
    _index(vector_store, fake_embedder, "beta", BETA, "b.py")

    assert vector_store.count("alpha") == 1
    assert vector_store.count("beta") == 1
    assert vector_store.count() == 2, "the reserved meta point must not be counted"


def test_delete_removes_one_repository_and_leaves_the_other(vector_store, fake_embedder):
    _index(vector_store, fake_embedder, "alpha", ALPHA, "a.py")
    _index(vector_store, fake_embedder, "beta", BETA, "b.py")

    vector_store.delete_repository("alpha")

    assert vector_store.count("alpha") == 0
    assert vector_store.count("beta") == 1


def test_delete_refuses_to_remove_the_metadata_point(vector_store):
    with pytest.raises(ValueError):
        vector_store.delete_repository("__collection_meta__")


def test_reindexing_the_same_content_does_not_duplicate(vector_store, fake_embedder):
    """Deterministic chunk ids make re-ingestion replace rather than accumulate."""
    _index(vector_store, fake_embedder, "alpha", ALPHA, "a.py")
    _index(vector_store, fake_embedder, "alpha", ALPHA, "a.py")
    assert vector_store.count("alpha") == 1


def test_results_carry_the_fields_citations_need(vector_store, fake_embedder):
    _index(vector_store, fake_embedder, "alpha", ALPHA, "auth/service.py")
    hit = vector_store.search(
        fake_embedder.embed_query("authenticate"), repository_id="alpha"
    )[0]

    assert hit.file_path == "auth/service.py"
    assert hit.start_line == 1
    assert hit.end_line == 2
    assert hit.commit_hash == "c0ffee"
    assert hit.citation == "auth/service.py:1-2"
    assert hit.content


def test_language_filter_narrows_results(vector_store, fake_embedder):
    _index(vector_store, fake_embedder, "alpha", ALPHA, "a.py")
    query = fake_embedder.embed_query("authenticate")

    assert vector_store.search(query, repository_id="alpha", language="Python")
    assert vector_store.search(query, repository_id="alpha", language="Rust") == []


def test_upsert_rejects_mismatched_chunk_and_vector_counts(vector_store, fake_embedder):
    chunks = chunk_text(ALPHA, repository_id="alpha", file_path="a.py", language="Python")
    with pytest.raises(ValueError):
        vector_store.upsert_chunks(chunks, [])


def test_upsert_of_nothing_is_a_no_op(vector_store):
    assert vector_store.upsert_chunks([], []) == 0


def test_changing_the_embedding_model_is_refused(tmp_path, fake_embedder):
    """A model swap is a re-embed migration, never a config flip."""
    path = tmp_path / "q"
    first = QdrantVectorStore(path=path, collection_name="c")
    first.ensure_collection(dimension=fake_embedder.dimension, embedding_model="model/a")
    first.close()

    second = QdrantVectorStore(path=path, collection_name="c")
    try:
        with pytest.raises(CollectionMismatchError, match="re-embed"):
            second.ensure_collection(
                dimension=fake_embedder.dimension, embedding_model="model/b"
            )
    finally:
        second.close()


def test_changing_the_dimension_is_refused(tmp_path, fake_embedder):
    path = tmp_path / "q"
    first = QdrantVectorStore(path=path, collection_name="c")
    first.ensure_collection(dimension=fake_embedder.dimension, embedding_model="model/a")
    first.close()

    second = QdrantVectorStore(path=path, collection_name="c")
    try:
        with pytest.raises(CollectionMismatchError):
            second.ensure_collection(dimension=fake_embedder.dimension + 1,
                                     embedding_model="model/a")
    finally:
        second.close()


def test_reopening_with_the_same_model_is_accepted(tmp_path, fake_embedder):
    path = tmp_path / "q"
    for _ in range(2):
        store = QdrantVectorStore(path=path, collection_name="c")
        store.ensure_collection(
            dimension=fake_embedder.dimension, embedding_model=fake_embedder.model_name
        )
        store.close()


def test_operations_on_a_missing_collection_behave_as_empty(tmp_path, fake_embedder):
    """Removing everything for a never-indexed repository is already satisfied."""
    store = QdrantVectorStore(path=tmp_path / "q", collection_name="absent")
    try:
        assert store.count() == 0
        assert store.count("alpha") == 0
        assert store.search([0.0] * fake_embedder.dimension, repository_id="alpha") == []
        store.delete_repository("alpha")  # must not raise
    finally:
        store.close()


def test_ranking_puts_the_better_match_first(vector_store, fake_embedder):
    _index(vector_store, fake_embedder, "alpha", ALPHA, "auth/service.py")
    _index(vector_store, fake_embedder, "alpha", BETA, "billing/invoice.py")

    hits = vector_store.search(
        fake_embedder.embed_query("authenticate user password"),
        repository_id="alpha", limit=5,
    )
    assert hits[0].file_path == "auth/service.py"

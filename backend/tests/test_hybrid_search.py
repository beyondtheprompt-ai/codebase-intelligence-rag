"""Roadmap 3.6 - hybrid retrieval, against a real index.

These tests run a genuine Qdrant collection over the real fixture repository.
The embedder is fake - a hashing vectorizer - which is not a limitation here but
the point: it makes the dense side deliberately weak, so a test that finds the
right definition is proving the lexical half works rather than riding on a good
embedding model.

The Phase 3 DoD lives in `test_exact_identifier_query_ranks_its_definition_first`.
"""

import pytest

from app.chunking.code_chunker import chunk_file
from app.config import get_settings
from app.ingestion.file_filter import discover_files
from app.retrieval import hybrid_search
from app.retrieval.hybrid_search import search
from app.retrieval.qdrant_store import QdrantVectorStore
from app.retrieval.sparse_encoder import encode_document, encode_query

REPO = "repo_main"
OTHER = "repo_other"
settings = get_settings()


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
    """tiny_repo indexed for real, plus a second repository to leak into."""
    from tests.conftest import TINY_REPO, TINY_TS, FakeEmbedder

    embedder = FakeEmbedder()
    store = QdrantVectorStore(
        path=tmp_path_factory.mktemp("qdrant"), collection_name="hybrid_test"
    )
    store.ensure_collection(
        dimension=embedder.dimension, embedding_model=embedder.model_name
    )
    _index(store, embedder, TINY_REPO, REPO)
    _index(store, embedder, TINY_TS, OTHER)
    yield store, embedder
    store.close()


def find(store, embedder, query, **kwargs):
    return search(query, store=store, embedder=embedder, repository_id=REPO, **kwargs)


def top(results):
    return (results[0].file_path, results[0].symbol) if results else (None, None)


def _result(chunk_id, score):
    from app.retrieval.base import SearchResult

    return SearchResult(chunk_id=chunk_id, score=score, payload={"symbol": None})


# -- the Phase 3 DoD -------------------------------------------------------
@pytest.mark.parametrize(
    ("identifier", "expected_file", "expected_symbol"),
    [
        ("authenticate_user", "auth/service.py", "authenticate_user"),
        ("verify_password", "auth/password.py", "verify_password"),
        ("hash_password", "auth/password.py", "hash_password"),
        ("generate_token", "auth/jwt_utils.py", "generate_token"),
        ("decode_token", "auth/jwt_utils.py", "decode_token"),
        ("save_user", "users/repository.py", "UserRepository.save_user"),
    ],
)
def test_exact_identifier_query_ranks_its_definition_first(
    indexed, identifier, expected_file, expected_symbol
):
    """*"Where is X implemented?"* must put the definition of X at rank 1.

    This is what dense-only retrieval could not do, and the whole reason the
    sparse half exists.
    """
    store, embedder = indexed
    assert top(find(store, embedder, identifier)) == (expected_file, expected_symbol)


def test_natural_language_question_still_returns_sensible_results(indexed):
    """Adding lexical search must not cost the conceptual queries."""
    store, embedder = indexed
    results = find(store, embedder, "how does a user log in with a password")

    files = {result.file_path for result in results[:5]}
    assert files & {"auth/login.py", "auth/service.py", "auth/password.py"}


def test_question_phrased_around_an_identifier_finds_it(indexed):
    store, embedder = indexed
    results = find(store, embedder, "where is authenticate_user implemented?")
    assert top(results) == ("auth/service.py", "authenticate_user")


# -- why hybrid, demonstrated ---------------------------------------------
def test_lexical_half_is_what_finds_the_identifier(indexed):
    """Pin the justification: dense alone does not rank this definition first.

    If a future embedding model makes dense-only succeed here, this test failing
    is good news - but it should be read, not deleted.
    """
    store, embedder = indexed
    dense_only = store.hybrid_search(
        repository_id=REPO, query_vector=embedder.embed_query("authenticate_user")
    )
    sparse_only = store.hybrid_search(
        repository_id=REPO, sparse_vector=encode_query("authenticate_user")
    )

    assert top(sparse_only) == ("auth/service.py", "authenticate_user")
    assert top(dense_only) != ("auth/service.py", "authenticate_user")


# -- repository isolation (CLAUDE.md rule 2) ------------------------------
def test_results_never_cross_repository_boundaries(indexed):
    store, embedder = indexed
    for query in ("session", "authenticate_user", "export class", "token"):
        results = find(store, embedder, query)
        assert results
        assert {r.payload["repository_id"] for r in results} == {REPO}


def test_the_other_repository_is_searchable_on_its_own(indexed):
    """Proves the isolation test above is not just an empty second index."""
    store, embedder = indexed
    results = search(
        "SessionStore", store=store, embedder=embedder, repository_id=OTHER
    )
    assert top(results) == ("src/session.ts", "SessionStore")


# -- fusion strategies -----------------------------------------------------
def test_weighted_fusion_also_ranks_the_definition_first(indexed):
    store, embedder = indexed
    results = find(store, embedder, "verify_password", strategy="weighted")
    assert top(results) == ("auth/password.py", "verify_password")


def test_weighted_fusion_scores_are_bounded_by_the_configured_weights():
    """Tested on the fusion step itself - `search` adds a promotion bonus on top."""
    dense = [_result("a", 10.0), _result("b", 5.0)]
    sparse = [_result("b", 2.0), _result("c", 1.0)]

    fused = hybrid_search._fuse_weighted(dense, sparse, limit=10)
    ceiling = settings.dense_weight + settings.sparse_weight
    assert all(0.0 <= result.score <= ceiling + 1e-9 for result in fused)
    assert [result.chunk_id for result in fused] == ["a", "b", "c"]


def test_weighted_fusion_returns_no_duplicates(indexed):
    """The two branches overlap heavily; a chunk must appear once."""
    store, embedder = indexed
    ids = [result.chunk_id for result in find(store, embedder, "user", strategy="weighted")]
    assert len(ids) == len(set(ids))


def test_unknown_strategy_falls_back_to_rrf_with_a_warning(indexed, caplog):
    store, embedder = indexed
    with caplog.at_level("WARNING"):
        results = find(store, embedder, "authenticate_user", strategy="nonsense")
    assert results
    assert "nonsense" in caplog.text


def test_strategies_agree_on_an_exact_identifier(indexed):
    store, embedder = indexed
    rrf = find(store, embedder, "generate_token", strategy="rrf")
    weighted = find(store, embedder, "generate_token", strategy="weighted")
    assert top(rrf) == top(weighted)


# -- degradation and edges -------------------------------------------------
def test_ablation_switches_actually_change_the_ranking(indexed, monkeypatch):
    """Phase 9 measures each component, so each knob has to genuinely bite."""
    store, embedder = indexed
    assert top(find(store, embedder, "authenticate_user")) == (
        "auth/service.py",
        "authenticate_user",
    )

    monkeypatch.setattr(hybrid_search.settings, "hybrid_enabled", False)
    monkeypatch.setattr(hybrid_search.settings, "exact_symbol_priority", False)

    degraded = find(store, embedder, "authenticate_user")
    assert degraded
    assert top(degraded) != ("auth/service.py", "authenticate_user")


def test_definition_outranks_the_function_that_calls_it(indexed):
    """The case fusion alone gets wrong.

    `authenticate_user` calls `verify_password` and is both longer and
    semantically close, so rank-based fusion floats the caller above the
    definition. Asking where something is *implemented* must answer with the
    implementation.
    """
    store, embedder = indexed
    results = find(store, embedder, "verify_password")

    assert top(results) == ("auth/password.py", "verify_password")
    callers = [r for r in results if r.symbol == "authenticate_user"]
    assert callers, "the caller should still be retrieved, just not first"
    assert results.index(callers[0]) > 0


def test_conceptual_queries_are_untouched_by_symbol_promotion(indexed, monkeypatch):
    """The promotion is narrow by design; it must not reshuffle prose questions."""
    store, embedder = indexed
    question = "how does a user log in with a password"

    with_promotion = [r.chunk_id for r in find(store, embedder, question)]
    monkeypatch.setattr(hybrid_search.settings, "exact_symbol_priority", False)
    without = [r.chunk_id for r in find(store, embedder, question)]

    assert with_promotion == without


def test_query_with_no_indexable_terms_still_searches_densely(indexed):
    """`?????` has no BM25 terms; that must degrade, not fail."""
    store, embedder = indexed
    assert find(store, embedder, "?????") != []


def test_blank_query_returns_nothing(indexed):
    store, embedder = indexed
    assert find(store, embedder, "   ") == []


def test_limit_is_respected(indexed):
    store, embedder = indexed
    assert len(find(store, embedder, "user", limit=3)) <= 3


def test_language_filter_is_applied(indexed):
    store, embedder = indexed
    results = find(store, embedder, "user login token", language="Python")
    assert results
    assert {result.language for result in results} == {"Python"}


def test_results_are_ordered_best_first(indexed):
    store, embedder = indexed
    scores = [result.score for result in find(store, embedder, "password")]
    assert scores == sorted(scores, reverse=True)


def test_hits_carry_the_symbol_metadata_phase_2_produced(indexed):
    """Retrieval must surface the semantic chunk fields, not just text."""
    store, embedder = indexed
    hit = find(store, embedder, "save_user")[0]
    assert hit.symbol == "UserRepository.save_user"
    assert hit.payload["parent_symbol"] == "UserRepository"
    assert hit.payload["chunk_type"] == "method"
    assert hit.start_line == 15
    assert hit.end_line == 17


# -- store-level contract --------------------------------------------------
def test_hybrid_search_needs_at_least_one_vector(indexed):
    store, _ = indexed
    with pytest.raises(ValueError, match="dense vector"):
        store.hybrid_search(repository_id=REPO)


def test_upsert_rejects_mismatched_sparse_vector_counts(indexed):
    store, embedder = indexed
    from app.chunking.code_chunker import chunk_text

    chunks = chunk_text(
        "def a():\n    return 1\n", repository_id=REPO, file_path="a.py", language="Python"
    )
    with pytest.raises(ValueError, match="sparse vectors"):
        store.upsert_chunks(chunks, embedder.embed_documents(["x"]), [])


def test_a_small_limit_still_searches_deeply(indexed, monkeypatch):
    """Asking for 3 results must not mean fusing only 3 candidates per branch.

    Found the hard way on psf/requests: `HTTPAdapter` returned a HISTORY.md
    section because a limit of 3 had also capped how much evidence fusion got
    to weigh.
    """
    store, embedder = indexed
    seen: list[int] = []
    original = store.hybrid_search

    def spy(**kwargs):
        seen.append(kwargs.get("limit"))
        return original(**kwargs)

    monkeypatch.setattr(store, "hybrid_search", spy)
    results = find(store, embedder, "authenticate_user", limit=3)

    assert len(results) <= 3
    assert seen and all(limit >= settings.candidate_k for limit in seen)


def test_limit_truncates_after_promotion_not_before(indexed):
    """Otherwise the definition can be cut before it is allowed to rise."""
    store, embedder = indexed
    assert top(find(store, embedder, "verify_password", limit=1)) == (
        "auth/password.py",
        "verify_password",
    )

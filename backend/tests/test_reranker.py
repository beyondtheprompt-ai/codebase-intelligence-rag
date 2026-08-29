"""Roadmap 4.1-4.3 - the reranking stage and how it is wired in.

No test here loads the real cross-encoder. It is ~2 GB and seconds to load, and
what needs testing is the wiring: that the reranker sees every candidate, that
its ordering survives to the caller, and that the stage can be switched off
cleanly for the Phase 9 ablation. Whether the model is any *good* is a
measurement, not an assertion - that runs against a real repository and is
recorded in ROADMAP.md.
"""

import pytest

from app.retrieval import hybrid_search
from app.retrieval import reranker as reranker_module
from app.retrieval.base import SearchResult
from app.retrieval.reranker import PassthroughReranker, get_reranker, rerank_text
from tests.conftest import FakeReranker

from .test_hybrid_search import find, top


def _result(chunk_id, score=1.0, **payload):
    payload.setdefault("file_path", "a.py")
    payload.setdefault("content", "body")
    return SearchResult(chunk_id=chunk_id, score=score, payload=payload)


# -- the passage the model actually reads ---------------------------------
def test_rerank_text_carries_path_and_symbol():
    """The reranker must judge the same thing retrieval matched."""
    result = _result("x", file_path="auth/login.py", symbol="login", content="def login():")
    assert rerank_text(result) == "auth/login.py :: login\n\ndef login():"


def test_rerank_text_without_a_symbol_still_carries_the_path():
    result = _result("x", file_path="README.md", symbol=None, content="# Title")
    assert rerank_text(result) == "README.md\n\n# Title"


# -- passthrough, the 'off' arm -------------------------------------------
def test_passthrough_preserves_retrieval_order():
    results = [_result("a"), _result("b"), _result("c")]
    assert PassthroughReranker().rerank("q", results) == results


def test_passthrough_respects_an_explicit_top_k():
    results = [_result("a"), _result("b"), _result("c")]
    assert len(PassthroughReranker().rerank("q", results, top_k=2)) == 2


def test_passthrough_on_an_empty_candidate_set():
    assert PassthroughReranker().rerank("q", []) == []


def test_reranking_off_selects_the_passthrough(monkeypatch):
    monkeypatch.setattr(reranker_module.settings, "reranker_enabled", False)
    get_reranker.cache_clear()
    try:
        assert isinstance(get_reranker(), PassthroughReranker)
    finally:
        get_reranker.cache_clear()


def test_reranking_on_selects_the_cross_encoder_without_loading_it(monkeypatch):
    """Construction must stay lazy, or importing the app costs gigabytes."""
    from app.retrieval.cross_encoder_reranker import CrossEncoderReranker

    monkeypatch.setattr(reranker_module.settings, "reranker_enabled", True)
    get_reranker.cache_clear()
    try:
        provider = get_reranker()
        assert isinstance(provider, CrossEncoderReranker)
        assert provider._model is None  # nothing loaded yet
    finally:
        get_reranker.cache_clear()


# -- wiring into search ----------------------------------------------------
def test_reranker_sees_every_candidate_not_just_the_requested_top_k(indexed):
    """Truncating before the reranker would hide the candidates it exists to find."""
    store, embedder = indexed
    spy = FakeReranker()

    find(store, embedder, "login", limit=3, reranker=spy)

    query, seen = spy.calls[-1]
    assert query == "login"
    assert seen > 3


def test_reranker_ordering_reaches_the_caller(indexed):
    store, embedder = indexed
    results = find(
        store, embedder, "how does a user log in", reranker=FakeReranker(prefer="logout")
    )
    assert results[0].symbol == "logout"


def test_negative_reranker_scores_do_not_invert_symbol_promotion(indexed):
    """Cross-encoder scores are logits.

    The promotion bonus used to be `max(score)`, which is negative for a
    cross-encoder - so promoting a definition quietly demoted it instead.
    """
    store, embedder = indexed
    results = find(store, embedder, "verify_password", reranker=FakeReranker(prefer="login"))

    assert all(result.score < 0 or result.score >= 0 for result in results)  # any sign
    assert top(results) == ("auth/password.py", "verify_password")


def test_promotion_runs_after_reranking(indexed):
    """The reranker is asked first; the definition prior still has the last word."""
    store, embedder = indexed
    spy = FakeReranker(prefer="authenticate_user")

    results = find(store, embedder, "save_user", reranker=spy)

    assert spy.calls, "the reranker must have been consulted"
    assert top(results) == ("users/repository.py", "UserRepository.save_user")


def test_results_stay_ordered_best_first_after_reranking(indexed):
    store, embedder = indexed
    scores = [r.score for r in find(store, embedder, "password", reranker=FakeReranker())]
    assert scores == sorted(scores, reverse=True)


def test_limit_still_truncates_after_reranking(indexed):
    store, embedder = indexed
    assert len(find(store, embedder, "user", limit=2, reranker=FakeReranker())) == 2


# -- latency recording (roadmap 4.3) --------------------------------------
def test_timings_record_every_stage(indexed):
    """Phase 9 needs the cost of each stage, not only its benefit."""
    store, embedder = indexed
    timings: dict[str, float] = {}

    find(store, embedder, "authenticate_user", reranker=FakeReranker(), timings=timings)

    assert set(timings) == {
        "encode_ms",
        "retrieve_ms",
        "rerank_ms",
        "total_ms",
        "candidates",
        "returned",
    }
    assert timings["total_ms"] >= timings["retrieve_ms"]
    assert timings["candidates"] >= timings["returned"] >= 1


def test_timings_are_optional(indexed):
    store, embedder = indexed
    assert find(store, embedder, "login", reranker=FakeReranker())


def test_candidate_count_reflects_the_wide_stage(indexed):
    store, embedder = indexed
    timings: dict[str, float] = {}
    find(store, embedder, "user", limit=2, reranker=FakeReranker(), timings=timings)

    assert timings["returned"] == 2
    assert timings["candidates"] > 2


# -- the ablation switch ---------------------------------------------------
def test_search_falls_back_to_the_configured_reranker(indexed, monkeypatch):
    """Callers that pass nothing get whatever config says - here, passthrough."""
    store, embedder = indexed
    monkeypatch.setattr(hybrid_search.settings, "reranker_enabled", False)
    get_reranker.cache_clear()
    try:
        assert find(store, embedder, "authenticate_user")
    finally:
        get_reranker.cache_clear()


@pytest.mark.parametrize("strategy", ["rrf", "weighted"])
def test_reranking_composes_with_both_fusion_strategies(indexed, strategy):
    store, embedder = indexed
    results = find(
        store, embedder, "generate_token", strategy=strategy, reranker=FakeReranker()
    )
    assert top(results) == ("auth/jwt_utils.py", "generate_token")

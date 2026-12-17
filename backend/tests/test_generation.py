"""Evidence assembly and citation resolution.

The rule being protected: a citation that does not resolve is worse than no
citation, because it carries the authority of evidence while pointing nowhere.
So invented source ids must be dropped, and real ones must survive intact.
"""

import pytest

from app.generation.context_builder import build_context, evidence_budget_chars
from app.generation.prompt_builder import (
    SYSTEM_PROMPT,
    build_prompt,
    extract_cited_indices,
    resolve_citations,
)
from app.retrieval.base import SearchResult


def make_result(n: int, *, symbol: str | None = None, content: str | None = None):
    return SearchResult(
        chunk_id=f"chunk-{n}",
        score=1.0 / n,
        payload={
            "file_path": f"pkg/mod{n}.py",
            "start_line": n * 10,
            "end_line": n * 10 + 9,
            "symbol": symbol or f"func{n}",
            "content": content or f"def func{n}():\n    return {n}",
            "commit_hash": "abc123",
            "language": "Python",
        },
    )


# ---- context format ------------------------------------------------------
def test_context_follows_the_documented_evidence_format():
    context = build_context("How does login work?", "demo-repo", [make_result(1)])

    assert "REPOSITORY:\ndemo-repo" in context.text
    assert "USER QUESTION:\nHow does login work?" in context.text
    assert "RELEVANT CODE:" in context.text
    assert "[Source 1]" in context.text
    assert "File: pkg/mod1.py" in context.text
    assert "Symbol: func1" in context.text
    assert "Lines: 10-19" in context.text
    assert "def func1():" in context.text


def test_sources_are_numbered_from_one_in_rank_order():
    context = build_context("q", "r", [make_result(1), make_result(2), make_result(3)])
    assert [s.index for s in context.sources] == [1, 2, 3]
    assert context.sources[0].result.file_path == "pkg/mod1.py"


def test_symbol_line_is_omitted_when_unknown():
    """Phase 1 chunks have no symbol; the header must not print an empty field."""
    result = SearchResult(
        chunk_id="c", score=1.0,
        payload={"file_path": "a.py", "start_line": 1, "end_line": 2,
                 "symbol": None, "content": "x = 1"},
    )
    assert "Symbol:" not in build_context("q", "r", [result]).text


def test_empty_results_produce_a_context_that_says_so():
    context = build_context("q", "r", [])
    assert context.sources == []
    assert "no matching code" in context.text


def test_source_lookup_by_index():
    context = build_context("q", "r", [make_result(1), make_result(2)])
    assert context.source_by_index(2).result.file_path == "pkg/mod2.py"
    assert context.source_by_index(99) is None


# ---- budgeting -----------------------------------------------------------
def test_context_is_truncated_visibly_when_over_budget():
    results = [make_result(n) for n in range(1, 30)]
    context = build_context("q", "r", results, max_chars=250)

    assert context.truncated is True
    assert context.dropped > 0
    assert len(context.sources) + context.dropped == len(results)


def test_truncation_keeps_the_highest_ranked_sources():
    results = [make_result(n) for n in range(1, 30)]
    context = build_context("q", "r", results, max_chars=250)
    assert context.sources[0].result.file_path == "pkg/mod1.py"


def test_a_single_oversized_source_is_still_admitted():
    """An answer from one huge chunk beats an answer from nothing."""
    huge = make_result(1, content="x" * 50_000)
    context = build_context("q", "r", [huge], max_chars=100)
    assert len(context.sources) == 1


def test_untruncated_context_is_not_flagged():
    context = build_context("q", "r", [make_result(1)])
    assert context.truncated is False
    assert context.dropped == 0


def test_budget_is_derived_from_the_configured_context_window():
    assert evidence_budget_chars() > 0


# ---- prompt --------------------------------------------------------------
def test_prompt_contains_the_evidence_and_asks_for_citations():
    prompt = build_prompt(build_context("q", "r", [make_result(1)]))
    assert "[Source 1]" in prompt
    assert "[Source N]" in prompt


def test_prompt_warns_the_model_when_evidence_was_dropped():
    context = build_context("q", "r", [make_result(n) for n in range(1, 30)], max_chars=250)
    assert "omitted" in build_prompt(context)


def test_system_prompt_states_the_core_constraints():
    lowered = SYSTEM_PROMPT.lower()
    assert "never invent" in lowered
    assert "[source 1]" in lowered
    assert "insufficient" in lowered


# ---- citation extraction -------------------------------------------------
@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Handled in [Source 1].", [1]),
        ("See [Source 2] and [Source 3].", [2, 3]),
        ("Both [Source 1, 2] apply.", [1, 2]),
        ("Both [Source 1 and 2] apply.", [1, 2]),
        ("lowercase [source 4] works", [4]),
        ("[Source 4 AND 5] then [Source 1]", [4, 5, 1]),
        ("Repeated [Source 1] then [Source 1].", [1]),
        ("No markers here.", []),
        ("Not a citation: Source 9 or [Src 2].", []),
    ],
)
def test_citation_extraction(answer, expected):
    assert extract_cited_indices(answer) == expected


def test_citations_appear_in_order_of_first_mention():
    assert extract_cited_indices("[Source 3] then [Source 1] then [Source 2]") == [3, 1, 2]


# ---- citation resolution -------------------------------------------------
def test_valid_citation_resolves_to_the_exact_chunk():
    context = build_context("q", "r", [make_result(1), make_result(2)])
    citations = resolve_citations("Explained in [Source 2].", context)

    assert citations == [
        {"file": "pkg/mod2.py", "start_line": 20, "end_line": 29,
         "symbol": "func2", "commit_hash": "abc123", "provenance": "cited"}
    ]


def test_invented_source_ids_are_discarded():
    """The model citing sources that do not exist must not reach the user."""
    context = build_context("q", "r", [make_result(1), make_result(2)])
    citations = resolve_citations("As in [Source 47] and [Source 1].", context)

    assert [c["file"] for c in citations] == ["pkg/mod1.py"]


def test_all_invented_citations_fall_back_to_the_top_source():
    context = build_context("q", "r", [make_result(1)])
    citations = resolve_citations("See [Source 12] and [Source 99].", context)
    assert [c["file"] for c in citations] == ["pkg/mod1.py"]


def test_uncited_answer_falls_back_to_the_top_source():
    context = build_context("q", "r", [make_result(1), make_result(2)])
    citations = resolve_citations("A bare answer.", context)
    assert [(c["file"], c["provenance"]) for c in citations] == [
        ("pkg/mod1.py", "retrieved_context")
    ]


def test_no_sources_means_no_citations():
    assert resolve_citations("Anything at all.", build_context("q", "r", [])) == []


def test_citations_preserve_the_commit_hash():
    """Citations must pin to the indexed commit (CLAUDE.md rule 3)."""
    context = build_context("q", "r", [make_result(1)])
    assert resolve_citations("[Source 1]", context)[0]["commit_hash"] == "abc123"

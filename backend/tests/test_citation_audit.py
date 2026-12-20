"""Valid blobs and fallback sources must not hide bad model citations."""

import subprocess
from types import SimpleNamespace

import pytest

from app.generation.context_builder import BuiltContext, EvidenceSource
from app.retrieval.base import SearchResult
from scripts.citation_audit import _assert_clone, audit_citations, resolve_audit_citations


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def revisions(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Citation Audit Test")
    git(tmp_path, "config", "user.email", "audit@example.invalid")
    git(tmp_path, "config", "commit.gpgsign", "false")
    source = tmp_path / "sample.py"
    source.write_text("def before():\n    return 1\n", encoding="utf-8")
    git(tmp_path, "add", "sample.py")
    git(tmp_path, "commit", "-qm", "First")
    first = git(tmp_path, "rev-parse", "HEAD")
    source.write_text("def after():\n    return 2\n", encoding="utf-8")
    git(tmp_path, "add", "sample.py")
    git(tmp_path, "commit", "-qm", "Second")
    return tmp_path, first, git(tmp_path, "rev-parse", "HEAD")


def test_clone_rejects_head_that_is_not_the_indexed_revision(revisions):
    """Checking only the clone directory reports success on a different revision."""
    clone, first, second = revisions
    with pytest.raises(AssertionError, match="does not match indexed commit"):
        _assert_clone(clone, SimpleNamespace(commit_hash=first))
    assert _assert_clone(clone, SimpleNamespace(commit_hash=second)).endswith(second)


@pytest.mark.parametrize("missing", [False, True])
def test_plausible_span_cannot_hide_wrong_or_missing_revision(revisions, missing):
    """Equal-length files from different commits must not be interchangeable."""
    clone, first, second = revisions
    citation = {"file": "sample.py", "start_line": 1, "end_line": 2}
    if not missing:
        citation["commit_hash"] = first
    failures, warnings = audit_citations(clone, [citation], indexed_commit=second)
    assert len(failures) == 1
    assert "does not match indexed commit" in failures[0]
    assert warnings == []


def test_span_uses_committed_file_not_local_edits(revisions):
    """A local edit can't change what the linked revision says."""
    clone, _, second = revisions
    (clone / "sample.py").write_text("# locally replaced\n", encoding="utf-8")
    citation = {
        "file": "sample.py",
        "start_line": 1,
        "end_line": 2,
        "symbol": "after",
        "commit_hash": second,
    }
    assert audit_citations(clone, [citation], indexed_commit=second) == ([], [])


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ("No inline references.", "answer carries no citations"),
        ("Only [Source 9].", r"unknown source IDs: \[9\]"),
        ("Mixed [Source 1 AND 9].", r"unknown source IDs: \[9\]"),
    ],
)
def test_audit_cannot_pass_on_retrieved_fallback_or_filtered_reference(answer, message):
    """A real retrieved line must not make an invented or absent citation pass."""
    context = BuiltContext("", [EvidenceSource(1, SearchResult("chunk", 1.0, {}))])
    with pytest.raises(AssertionError, match=message):
        resolve_audit_citations(answer, context)


def test_valid_model_reference_is_checked_against_the_committed_blob(revisions):
    """Repeated valid references audit the exact committed span once."""
    clone, _, commit = revisions
    result = SearchResult(
        "chunk", 1.0,
        {"file_path": "sample.py", "start_line": 1, "end_line": 2, "commit_hash": commit},
    )
    context = BuiltContext("", [EvidenceSource(1, result)])
    citations = resolve_audit_citations("See [Source 1] and [Source 1].", context)
    assert len(citations) == 1
    assert audit_citations(clone, citations, indexed_commit=commit) == ([], [])

"""A valid line span can make a citation to the wrong revision look verified."""

import subprocess
from types import SimpleNamespace

import pytest

from scripts.citation_audit import _assert_clone, audit_citations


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

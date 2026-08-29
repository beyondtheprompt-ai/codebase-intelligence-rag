"""Chunk line numbers are the foundation every citation stands on.

CLAUDE.md calls off-by-one line offsets the most likely silent bug in this
system, so the central test here is a round-trip: for every chunk produced, the
text at `start_line..end_line` in the original file must equal the chunk content
exactly. If that holds, citations point where they claim to.
"""

import pytest

from app.chunking.naive_chunker import (
    CHUNK_NAMESPACE,
    CodeChunk,
    build_chunk_id,
    chunk_file,
    chunk_text,
    read_source,
)

SAMPLE = "\n".join(f"line {n}" for n in range(1, 26))  # 25 numbered lines


def _roundtrip_holds(text: str, chunks: list[CodeChunk]) -> bool:
    lines = text.splitlines()
    return all(
        chunk.content == "\n".join(lines[chunk.start_line - 1 : chunk.end_line])
        for chunk in chunks
    )


@pytest.mark.parametrize("window", [3, 5, 8, 40, 500])
@pytest.mark.parametrize("overlap", [0, 2, 10])
def test_every_chunk_roundtrips_to_its_own_line_range(window, overlap):
    """The property that makes citations trustworthy, across many configurations."""
    chunks = chunk_text(
        SAMPLE,
        repository_id="r",
        file_path="a.py",
        language="Python",
        max_lines=window,
        overlap_lines=overlap,
    )
    assert chunks
    assert _roundtrip_holds(SAMPLE, chunks)


def test_roundtrips_against_the_real_fixture_files(tiny_repo):
    for path in sorted(tiny_repo.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        chunks = chunk_text(
            text, repository_id="r", file_path=path.name, language="Python", max_lines=6
        )
        assert _roundtrip_holds(text, chunks), f"line drift in {path.name}"


def test_line_numbers_are_one_indexed_and_inclusive():
    chunks = chunk_text(
        SAMPLE, repository_id="r", file_path="a.py", language="Python",
        max_lines=5, overlap_lines=0,
    )
    assert chunks[0].start_line == 1, "first line is 1, not 0"
    assert chunks[0].end_line == 5
    assert chunks[0].content.splitlines()[0] == "line 1"
    assert chunks[0].content.splitlines()[-1] == "line 5"
    assert chunks[0].line_count == 5


def test_every_line_is_covered_by_some_chunk():
    chunks = chunk_text(
        SAMPLE, repository_id="r", file_path="a.py", language="Python",
        max_lines=7, overlap_lines=2,
    )
    covered = {n for c in chunks for n in range(c.start_line, c.end_line + 1)}
    assert covered == set(range(1, 26))


def test_last_chunk_ends_on_the_final_line():
    chunks = chunk_text(
        SAMPLE, repository_id="r", file_path="a.py", language="Python", max_lines=7
    )
    assert chunks[-1].end_line == 25


def test_overlap_makes_consecutive_chunks_share_lines():
    chunks = chunk_text(
        SAMPLE, repository_id="r", file_path="a.py", language="Python",
        max_lines=10, overlap_lines=3,
    )
    assert len(chunks) > 1
    assert chunks[1].start_line <= chunks[0].end_line


def test_overlap_larger_than_the_window_still_terminates():
    """Guards the infinite-loop case: progress must be forced."""
    chunks = chunk_text(
        SAMPLE, repository_id="r", file_path="a.py", language="Python",
        max_lines=4, overlap_lines=99,
    )
    assert chunks[-1].end_line == 25
    assert len(chunks) < 100


def test_empty_file_produces_no_chunks():
    assert chunk_text("", repository_id="r", file_path="e.py", language="Python") == []


def test_whitespace_only_file_produces_no_chunks():
    assert chunk_text("\n\n   \n\n", repository_id="r", file_path="b.py", language="Python") == []


def test_single_line_file():
    chunks = chunk_text("x = 1", repository_id="r", file_path="s.py", language="Python")
    assert len(chunks) == 1
    assert (chunks[0].start_line, chunks[0].end_line) == (1, 1)


def test_a_line_longer_than_the_character_budget_is_emitted_alone():
    """One oversized line must not produce an empty window or stall the walk."""
    text = "x" * 40_000 + "\ny = 2"
    chunks = chunk_text(text, repository_id="r", file_path="l.py", language="Python")
    assert chunks[0].start_line == chunks[0].end_line == 1
    assert chunks[-1].end_line == 2


def test_crlf_line_endings_do_not_shift_line_numbers():
    text = "a = 1\r\nb = 2\r\nc = 3"
    chunks = chunk_text(text, repository_id="r", file_path="w.py", language="Python")
    assert chunks[0].start_line == 1
    assert chunks[0].end_line == 3
    assert chunks[0].content == "a = 1\nb = 2\nc = 3"


def test_chunk_ids_are_deterministic_across_runs():
    """Re-ingesting an unchanged file must reuse ids, keeping indexing idempotent."""
    kwargs = dict(repository_id="r", file_path="a.py", language="Python", max_lines=5)
    first = chunk_text(SAMPLE, **kwargs)
    second = chunk_text(SAMPLE, **kwargs)
    assert [c.chunk_id for c in first] == [c.chunk_id for c in second]


def test_chunk_ids_differ_by_repository_file_and_range():
    base = build_chunk_id("r1", "a.py", 1, 10)
    assert base != build_chunk_id("r2", "a.py", 1, 10)
    assert base != build_chunk_id("r1", "b.py", 1, 10)
    assert base != build_chunk_id("r1", "a.py", 2, 10)


def test_chunk_id_is_a_uuid_qdrant_will_accept():
    import uuid

    parsed = uuid.UUID(build_chunk_id("r", "a.py", 1, 5))
    assert parsed.version == 5
    assert parsed == uuid.uuid5(CHUNK_NAMESPACE, "r|a.py|1|5")


def test_payload_carries_the_documented_contract():
    chunk = chunk_text(
        SAMPLE, repository_id="repo_1", file_path="pkg/mod.py",
        language="Python", commit_hash="abc123", max_lines=5,
    )[0]
    payload = chunk.to_payload()

    assert set(payload) == {
        "chunk_id", "repository_id", "file_path", "language", "symbol",
        "parent_symbol", "chunk_type", "start_line", "end_line",
        "commit_hash", "content",
    }
    assert payload["repository_id"] == "repo_1", "isolation depends on this being present"
    assert payload["commit_hash"] == "abc123", "citations pin to the indexed commit"
    assert payload["chunk_type"] == "file"


def test_citation_format():
    chunk = chunk_text(
        SAMPLE, repository_id="r", file_path="auth/login.py",
        language="Python", max_lines=5,
    )[0]
    assert chunk.citation == "auth/login.py:1-5"


def test_chunk_file_normalises_paths_to_posix(tiny_repo):
    chunks = chunk_file(
        tiny_repo / "auth" / "login.py", "auth/login.py",
        repository_id="r", language="Python",
    )
    assert chunks
    assert "\\" not in chunks[0].file_path


def test_chunk_file_returns_empty_for_an_unreadable_file(tmp_path):
    assert chunk_file(tmp_path / "missing.py", "missing.py",
                      repository_id="r", language="Python") == []


def test_read_source_returns_none_when_missing(tmp_path):
    assert read_source(tmp_path / "nope.py") is None


def test_read_source_survives_undecodable_bytes(tmp_path):
    """One bad file must not abort ingestion (CLAUDE.md rule 5)."""
    path = tmp_path / "weird.py"
    path.write_bytes(b"a = 1\n\xff\xfe invalid utf-8\n")
    assert read_source(path) is not None

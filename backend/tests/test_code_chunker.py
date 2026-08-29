"""Roadmap 2.7 - semantic chunking, boundaries and metadata.

The tests that matter most here are the boring ones: that a chunk's content is
the file's own lines and that its line numbers point at them. Everything the
system claims downstream rests on that.
"""

import pytest

from app.chunking import code_chunker
from app.chunking.code_chunker import chunk_file, chunk_text

PY = "Python"


def summarise(chunks):
    return [(c.chunk_type, c.start_line, c.end_line, c.symbol) for c in chunks]


def chunk(source, *, file_path="m.py", language=PY, repository_id="repo"):
    return chunk_text(
        source, repository_id=repository_id, file_path=file_path, language=language
    )


# -- the reason Phase 2 exists --------------------------------------------
REQUESTS_SHAPE = '''\
def get(url, params=None, **kwargs):
    """Sends a GET request."""
    return request("get", url, params=params, **kwargs)


def head(url, **kwargs):
    """Sends a HEAD request."""
    kwargs.setdefault("allow_redirects", False)
    return request("head", url, **kwargs)


def post(url, data=None, **kwargs):
    """Sends a POST request."""
    return request("post", url, data=data, **kwargs)


def put(url, data=None, **kwargs):
    """Sends a PUT request."""
    return request("put", url, data=data, **kwargs)
'''


def test_allow_redirects_never_leaks_out_of_head():
    """The Phase 1 failure, pinned as a regression test.

    A 40-line window over `requests/api.py` spliced the tail of `head()` onto the
    signatures of `post()` and `put()`, and the system answered - correctly, from
    that evidence - that POST defaults `allow_redirects` to False. It does not.
    """
    chunks = chunk(REQUESTS_SHAPE, file_path="api.py")
    carrying = [c for c in chunks if "allow_redirects" in c.content]

    assert len(carrying) == 1
    assert carrying[0].symbol == "head"
    assert "def post(" not in carrying[0].content
    assert "def put(" not in carrying[0].content


def test_every_function_becomes_its_own_chunk():
    chunks = chunk(REQUESTS_SHAPE, file_path="api.py")
    assert summarise(chunks) == [
        ("function", 1, 3, "get"),
        ("function", 6, 9, "head"),
        ("function", 12, 14, "post"),
        ("function", 17, 19, "put"),
    ]


# -- invariant 1: content is exactly what is on disk -----------------------
@pytest.mark.parametrize(
    "relative_path",
    [
        "auth/login.py",
        "auth/service.py",
        "auth/password.py",
        "auth/jwt_utils.py",
        "users/repository.py",
        "tests/test_login.py",
        "broken.py",
        "README.md",
    ],
)
def test_chunk_content_matches_the_source_lines(tiny_repo, relative_path):
    language = "Markdown" if relative_path.endswith(".md") else PY
    lines = (tiny_repo / relative_path).read_text(encoding="utf-8").splitlines()

    for item in chunk_file(
        tiny_repo / relative_path, relative_path, repository_id="repo", language=language
    ):
        assert item.content == "\n".join(lines[item.start_line - 1 : item.end_line])
        assert 1 <= item.start_line <= item.end_line <= len(lines)


# -- invariant 2: nothing in a file is invisible ---------------------------
@pytest.mark.parametrize(
    "relative_path",
    ["auth/login.py", "users/repository.py", "tests/test_login.py", "broken.py"],
)
def test_every_non_blank_line_is_covered_by_some_chunk(tiny_repo, relative_path):
    lines = (tiny_repo / relative_path).read_text(encoding="utf-8").splitlines()
    chunks = chunk_file(
        tiny_repo / relative_path, relative_path, repository_id="repo", language=PY
    )
    covered = {n for c in chunks for n in range(c.start_line, c.end_line + 1)}

    uncovered = [
        n for n, text in enumerate(lines, start=1) if text.strip() and n not in covered
    ]
    assert uncovered == []


# -- structure -------------------------------------------------------------
def test_class_is_chunked_as_a_header_with_methods_alongside(tiny_repo):
    """A whole class plus its methods would store the same lines twice."""
    chunks = chunk_file(
        tiny_repo / "users/repository.py",
        "users/repository.py",
        repository_id="repo",
        language=PY,
    )
    assert summarise(chunks) == [
        ("file", 1, 5, None),
        ("class", 8, 9, "UserRepository"),
        ("method", 11, 13, "UserRepository.get_user"),
        ("method", 15, 17, "UserRepository.save_user"),
    ]


def test_methods_carry_their_parent_symbol(tiny_repo):
    chunks = chunk_file(
        tiny_repo / "users/repository.py",
        "users/repository.py",
        repository_id="repo",
        language=PY,
    )
    methods = {c.symbol: c.parent_symbol for c in chunks if c.chunk_type == "method"}
    assert methods == {
        "UserRepository.get_user": "UserRepository",
        "UserRepository.save_user": "UserRepository",
    }


def test_module_docstring_and_imports_become_a_file_chunk(tiny_repo):
    chunks = chunk_file(
        tiny_repo / "auth/login.py", "auth/login.py", repository_id="repo", language=PY
    )
    header = chunks[0]
    assert (header.chunk_type, header.start_line, header.end_line) == ("file", 1, 4)
    assert "from auth.service import authenticate_user" in header.content


def test_trailing_top_level_code_is_not_lost():
    source = 'def main():\n    return 1\n\n\nif __name__ == "__main__":\n    main()\n'
    chunks = chunk(source)
    assert summarise(chunks) == [
        ("function", 1, 2, "main"),
        ("file", 5, 6, None),
    ]


def test_closing_braces_alone_are_not_indexed():
    """A brace language leaves `}` uncovered; storing it as evidence is noise."""
    source = "class A {\n  run() {\n    return 1;\n  }\n}\n"
    chunks = chunk(source, file_path="a.ts", language="TypeScript")
    assert all(c.content.strip() != "}" for c in chunks)


def test_closures_are_not_indexed_separately_from_their_function():
    source = "def outer():\n    def inner():\n        return 1\n    return inner\n"
    chunks = chunk(source)
    assert summarise(chunks) == [("function", 1, 4, "outer")]


def test_test_functions_are_typed_as_tests(tiny_repo):
    chunks = chunk_file(
        tiny_repo / "tests/test_login.py",
        "tests/test_login.py",
        repository_id="repo",
        language=PY,
    )
    assert {c.chunk_type for c in chunks if c.symbol} == {"test"}


# -- oversized symbols (CLAUDE.md review rule 4) ---------------------------
def test_oversized_symbol_is_sub_split_with_inherited_metadata(monkeypatch):
    monkeypatch.setattr(code_chunker, "max_chunk_chars", lambda: 120)

    body = "\n".join(f"        value_{n} = {n}" for n in range(40))
    source = f"class Big:\n    def run(self):\n{body}\n"
    chunks = [c for c in chunk(source) if c.chunk_type == "method"]

    assert len(chunks) > 1
    assert {c.symbol for c in chunks} == {"Big.run"}
    assert {c.parent_symbol for c in chunks} == {"Big"}
    # Sub-chunks stay inside the symbol and keep real line numbers.
    assert chunks[0].start_line == 2
    assert chunks[-1].end_line == 42


def test_sub_chunks_of_one_symbol_get_distinct_ids(monkeypatch):
    monkeypatch.setattr(code_chunker, "max_chunk_chars", lambda: 120)
    source = "def run():\n" + "\n".join(f"    value_{n} = {n}" for n in range(40)) + "\n"
    ids = [c.chunk_id for c in chunk(source)]
    assert len(ids) == len(set(ids))


def test_chunk_ids_are_stable_across_runs(tiny_repo):
    """Re-ingesting an unchanged file must overwrite, not duplicate."""
    args = ("users/repository.py",)
    first = chunk_file(
        tiny_repo / args[0], args[0], repository_id="repo", language=PY
    )
    second = chunk_file(
        tiny_repo / args[0], args[0], repository_id="repo", language=PY
    )
    assert [c.chunk_id for c in first] == [c.chunk_id for c in second]


def test_chunk_ids_differ_between_repositories(tiny_repo):
    """Repository isolation starts at the id (CLAUDE.md rule 2)."""
    path = "users/repository.py"
    one = chunk_file(tiny_repo / path, path, repository_id="a", language=PY)
    two = chunk_file(tiny_repo / path, path, repository_id="b", language=PY)
    assert {c.chunk_id for c in one}.isdisjoint({c.chunk_id for c in two})


# -- documentation and configuration --------------------------------------
def test_markdown_is_split_on_headings():
    source = "# Title\n\nIntro.\n\n## Install\n\nSteps.\n\n## Usage\n\nMore.\n"
    assert summarise(chunk(source, file_path="README.md", language="Markdown")) == [
        ("documentation_section", 1, 3, "Title"),
        ("documentation_section", 5, 7, "Install"),
        ("documentation_section", 9, 11, "Usage"),
    ]


def test_markdown_preamble_before_the_first_heading_is_kept():
    source = "A badge line.\n\n# Title\n\nBody.\n"
    chunks = chunk(source, file_path="README.md", language="Markdown")
    assert summarise(chunks)[0] == ("documentation_section", 1, 1, None)


def test_markdown_without_headings_is_one_section():
    chunks = chunk("Just prose.\n", file_path="NOTES.md", language="Markdown")
    assert summarise(chunks) == [("documentation_section", 1, 1, None)]


def test_configuration_files_are_typed_as_configuration():
    chunks = chunk('{\n  "name": "demo"\n}\n', file_path="package.json", language="JSON")
    assert [c.chunk_type for c in chunks] == ["configuration_section"]


# -- resilience (roadmap 2.6) ---------------------------------------------
def test_unparseable_file_still_produces_chunks(tiny_repo):
    """Falling back to line windows beats indexing nothing."""
    chunks = chunk_file(
        tiny_repo / "broken.py", "broken.py", repository_id="repo", language=PY
    )
    assert chunks
    assert {c.chunk_type for c in chunks} == {"file"}


def test_a_raising_parser_falls_back_instead_of_aborting(monkeypatch, caplog):
    class Exploding:
        def supports(self, language):
            return True

        def parse(self, *args, **kwargs):
            raise RuntimeError("grammar exploded")

    monkeypatch.setattr(code_chunker, "get_parser", Exploding)

    with caplog.at_level("ERROR"):
        chunks = chunk("def f():\n    return 1\n")

    assert chunks  # the run continues
    assert "grammar exploded" in caplog.text


def test_unsupported_language_falls_back_to_line_windows():
    chunks = chunk("fn main() {}\n", file_path="main.rs", language="Rust")
    assert [c.chunk_type for c in chunks] == ["file"]
    assert chunks[0].symbol is None


def test_empty_file_yields_no_chunks():
    assert chunk("") == []
    assert chunk("\n\n   \n") == []


def test_commit_hash_is_carried_onto_every_chunk(tiny_repo):
    chunks = chunk_file(
        tiny_repo / "auth/login.py",
        "auth/login.py",
        repository_id="repo",
        language=PY,
        commit_hash="abc123",
    )
    assert {c.commit_hash for c in chunks} == {"abc123"}


def test_missing_file_returns_no_chunks(tmp_path):
    assert chunk_file(
        tmp_path / "absent.py", "absent.py", repository_id="repo", language=PY
    ) == []


def test_chunks_are_returned_in_line_order(tiny_ts):
    chunks = chunk_file(
        tiny_ts / "src/session.ts",
        "src/session.ts",
        repository_id="repo",
        language="TypeScript",
    )
    starts = [c.start_line for c in chunks]
    assert starts == sorted(starts)


def test_typescript_chunk_types_reach_the_payload(tiny_ts):
    chunks = chunk_file(
        tiny_ts / "src/session.ts",
        "src/session.ts",
        repository_id="repo",
        language="TypeScript",
    )
    assert summarise(chunks) == [
        ("file", 1, 2, None),
        ("interface", 4, 7, "Session"),
        ("enum", 9, 12, "Role"),
        ("class", 14, 15, "SessionStore"),
        ("method", 17, 19, "SessionStore.add"),
        ("method", 21, 23, "SessionStore.find"),
        ("function", 26, 28, "createSession"),
        ("function", 30, 31, "describeSession"),
    ]


def test_payload_carries_the_symbol_metadata(tiny_repo):
    chunks = chunk_file(
        tiny_repo / "users/repository.py",
        "users/repository.py",
        repository_id="repo",
        language=PY,
    )
    payload = next(c for c in chunks if c.symbol == "UserRepository.get_user").to_payload()

    assert payload["symbol"] == "UserRepository.get_user"
    assert payload["parent_symbol"] == "UserRepository"
    assert payload["chunk_type"] == "method"
    assert payload["start_line"] == 11
    assert payload["end_line"] == 13

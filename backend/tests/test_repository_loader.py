"""Repository URLs are untrusted input, so validation is tested as a security
boundary rather than as input tidying. No test here touches the network."""

from pathlib import Path

import pytest

from app.ingestion.repository_loader import (
    RepositoryLoadError,
    build_repository_id,
    directory_size_mb,
    parse_repository_url,
    remove_repository,
    resolve_within,
)


@pytest.mark.parametrize(
    "raw",
    [
        "https://github.com/psf/requests",
        "https://github.com/psf/requests.git",
        "https://github.com/psf/requests/",
        "https://www.github.com/psf/requests",
        "https://github.com:443/psf/requests",
        "github.com/psf/requests",  # scheme-less shorthand
    ],
)
def test_accepted_url_forms_normalise_identically(raw):
    source = parse_repository_url(raw)
    assert source.url == "https://github.com/psf/requests"
    assert (source.owner, source.name) == ("psf", "requests")


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("http://github.com/a/b", "plain http is not accepted"),
        ("git://github.com/a/b", "git protocol is not accepted"),
        ("ssh://git@github.com/a/b", "ssh is not accepted"),
        ("file:///etc/passwd", "local files are not accepted"),
        ("https://user:token@github.com/a/b", "embedded credentials are rejected"),
        ("https://gitlab.com/a/b", "v1 is GitHub only"),
        ("https://evil.example/a/b", "arbitrary hosts are rejected"),
        ("https://[github.com/a/b", "unmatched authority bracket"),
        ("https://github.com：443/a/b", "invalid Unicode authority separator"),
        ("https://github.com:abc/a/b", "non-numeric port"),
        ("https://github.com:65536/a/b", "out-of-range port"),
        ("https://github.com:8443/a/b", "non-default HTTPS port"),
        ("https://github.com/onlyone", "owner/repo is required"),
        ("https://github.com/a/b/c/d", "deep paths are rejected"),
        ("", "empty is rejected"),
        ("   ", "whitespace is rejected"),
    ],
)
def test_rejected_urls(raw, reason):
    with pytest.raises(RepositoryLoadError):
        parse_repository_url(raw)


def test_relative_path_components_are_rejected():
    """`[A-Za-z0-9._-]+` matches ".." - it must be refused explicitly."""
    with pytest.raises(RepositoryLoadError):
        parse_repository_url("https://github.com/../..")


def test_repository_id_is_deterministic_and_filesystem_safe():
    first = parse_repository_url("https://github.com/psf/requests").repository_id
    second = parse_repository_url("https://github.com/psf/requests.git").repository_id
    assert first == second, "the same repository must reuse its id so re-ingest replaces"
    assert set(first) <= set("abcdefghijklmnopqrstuvwxyz0123456789_-")


def test_different_repositories_get_different_ids():
    assert build_repository_id("psf", "requests") != build_repository_id("psf", "requests2")
    assert build_repository_id("a", "b") != build_repository_id("b", "a")


def test_resolve_within_allows_paths_inside_the_root(tmp_path):
    assert resolve_within(tmp_path / "repo_x", tmp_path) == (tmp_path / "repo_x").resolve()


def test_resolve_within_blocks_traversal(tmp_path):
    with pytest.raises(RepositoryLoadError):
        resolve_within(tmp_path / ".." / "escaped", tmp_path)


def test_remove_repository_is_safe_when_absent(tmp_path):
    remove_repository(tmp_path / "never_existed")  # must not raise


def test_remove_repository_deletes_readonly_files(tmp_path):
    """Git marks objects under .git read-only; plain rmtree fails on Windows."""
    target = tmp_path / "clone" / ".git"
    target.mkdir(parents=True)
    locked = target / "object"
    locked.write_text("x")
    locked.chmod(0o444)

    remove_repository(tmp_path / "clone")
    assert not (tmp_path / "clone").exists()


def test_directory_size_reports_megabytes(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"x" * 512 * 1024)
    assert 0.4 < directory_size_mb(tmp_path) < 0.6


def test_directory_size_of_empty_directory_is_zero(tmp_path):
    assert directory_size_mb(tmp_path) == 0


def test_parse_returns_paths_that_never_escape_the_repos_root(tmp_path):
    """The derived id is the only thing used to build a path - prove it is inert."""
    source = parse_repository_url("https://github.com/psf/requests")
    assert resolve_within(tmp_path / source.repository_id, tmp_path)
    assert Path(source.repository_id).name == source.repository_id

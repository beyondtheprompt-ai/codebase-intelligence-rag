"""File discovery decides what the whole system can ever see, so both halves
matter: that wanted files are kept, and that unwanted trees are pruned."""

import pytest

from app.ingestion.file_filter import (
    discover_files,
    is_binary,
    is_ignored_filename,
    load_gitignore,
)


def test_discovers_every_source_file_in_the_fixture(tiny_repo):
    result = discover_files(tiny_repo)
    found = {item.path.as_posix() for item in result.files}

    assert found == {
        "README.md",
        "broken.py",
        "auth/__init__.py",
        "auth/jwt_utils.py",
        "auth/login.py",
        "auth/password.py",
        "auth/service.py",
        "tests/__init__.py",
        "tests/test_login.py",
        "users/__init__.py",
        "users/repository.py",
    }
    assert result.skipped_total == 0


def test_paths_are_relative_to_the_repository_root(tiny_repo):
    """Stored paths become citations, so they must not leak local directories."""
    for item in discover_files(tiny_repo).files:
        assert not item.path.is_absolute()


def test_language_is_attached_to_each_file(tiny_repo):
    by_path = {i.path.as_posix(): i.language for i in discover_files(tiny_repo).files}
    assert by_path["auth/login.py"] == "Python"
    assert by_path["README.md"] == "Markdown"


def test_ignored_directories_are_pruned(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1")
    for noise in ("node_modules", ".venv", "__pycache__", "dist", ".git"):
        (tmp_path / noise).mkdir()
        (tmp_path / noise / "junk.py").write_text("y = 2")

    result = discover_files(tmp_path)

    assert [i.path.as_posix() for i in result.files] == ["src/app.py"]
    assert result.pruned_directories == 5


def test_nested_ignored_directories_are_pruned(tmp_path):
    deep = tmp_path / "pkg" / "node_modules" / "dep"
    deep.mkdir(parents=True)
    (deep / "index.js").write_text("module.exports = 1")
    (tmp_path / "pkg" / "real.js").write_text("export const a = 1")

    assert [i.path.as_posix() for i in discover_files(tmp_path).files] == ["pkg/real.js"]


def test_gitignore_is_respected(tmp_path):
    (tmp_path / ".gitignore").write_text("secret.py\ngenerated/\n")
    (tmp_path / "keep.py").write_text("a = 1")
    (tmp_path / "secret.py").write_text("password = 1")
    (tmp_path / "generated").mkdir()
    (tmp_path / "generated" / "out.py").write_text("b = 2")

    result = discover_files(tmp_path)

    assert [i.path.as_posix() for i in result.files] == ["keep.py"]
    assert result.skipped_gitignored == 1
    assert result.pruned_directories == 1


def test_gitignore_can_be_disabled(tmp_path):
    (tmp_path / ".gitignore").write_text("skipped.py\n")
    (tmp_path / "skipped.py").write_text("a = 1")

    assert discover_files(tmp_path, respect_gitignore=False).file_count == 1


def test_unsupported_extensions_are_skipped(tmp_path):
    (tmp_path / "keep.py").write_text("a = 1")
    (tmp_path / "image.png").write_bytes(b"\x89PNG")
    (tmp_path / "notes.rtf").write_text("x")

    result = discover_files(tmp_path)
    assert result.file_count == 1
    assert result.skipped_unsupported == 2


def test_binary_files_are_skipped_despite_allowed_extension(tmp_path):
    (tmp_path / "real.py").write_text("a = 1")
    (tmp_path / "fake.py").write_bytes(b"\x00\x01\x02binary")

    result = discover_files(tmp_path)
    assert [i.path.as_posix() for i in result.files] == ["real.py"]
    assert result.skipped_binary == 1


def test_oversized_files_are_skipped(tmp_path):
    (tmp_path / "small.py").write_text("a = 1")
    (tmp_path / "huge.py").write_text("x" * 5000)

    result = discover_files(tmp_path, max_file_size_kb=1)
    assert [i.path.as_posix() for i in result.files] == ["small.py"]
    assert result.skipped_too_large == 1


def test_file_cap_reports_truncation_rather_than_silently_capping(tmp_path):
    for index in range(10):
        (tmp_path / f"mod{index}.py").write_text("a = 1")

    result = discover_files(tmp_path, max_files=4)

    assert result.file_count == 4
    assert result.truncated is True, "a capped run must be visibly capped"
    assert "TRUNCATED" in result.summary()


def test_exact_file_cap_with_only_filtered_files_left_is_complete(tmp_path):
    """A skipped file must not make a complete source index look partial."""
    (tmp_path / "a.py").write_text("a = 1")
    (tmp_path / "b.png").write_bytes(b"\x89PNG")
    (tmp_path / "c.py").write_bytes(b"\x00")
    (tmp_path / "d.py").write_text("x" * 2048)
    (tmp_path / "z.min.js").write_text("generated")

    result = discover_files(tmp_path, max_files=1, max_file_size_kb=1)

    assert [i.path.as_posix() for i in result.files] == ["a.py"]
    assert result.truncated is False
    assert result.skipped_unsupported == 1
    assert result.skipped_binary == 1
    assert result.skipped_too_large == 1
    assert result.skipped_generated == 1


def test_file_cap_is_truncated_when_another_eligible_file_is_found(tmp_path):
    """Noise after the cap must not hide another indexable source file."""
    (tmp_path / "a.py").write_text("a = 1")
    (tmp_path / "b.png").write_bytes(b"\x89PNG")
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "c.py").write_text("c = 1")

    result = discover_files(tmp_path, max_files=1)

    assert [i.path.as_posix() for i in result.files] == ["a.py"]
    assert result.truncated is True
    assert result.skipped_unsupported == 1


def test_uncapped_run_is_not_marked_truncated(tiny_repo):
    assert discover_files(tiny_repo).truncated is False


@pytest.mark.parametrize(
    "name",
    ["package-lock.json", "yarn.lock", "poetry.lock", "go.sum", "app.min.js", "b.bundle.js"],
)
def test_generated_manifests_are_recognised(name):
    assert is_ignored_filename(name)


@pytest.mark.parametrize("name", ["main.py", "index.ts", "README.md", "unlocked.py"])
def test_ordinary_files_are_not_treated_as_generated(name):
    assert not is_ignored_filename(name)


def test_lockfiles_are_skipped_even_with_an_allowed_extension(tmp_path):
    """package-lock.json ends in .json, so the allowlist alone would admit it."""
    (tmp_path / "package-lock.json").write_text("{}")
    (tmp_path / "config.json").write_text("{}")

    result = discover_files(tmp_path)
    assert [i.path.as_posix() for i in result.files] == ["config.json"]
    assert result.skipped_generated == 1


def test_is_binary_detects_nul_bytes(tmp_path):
    text = tmp_path / "a.py"
    text.write_text("def f():\n    return 1\n")
    binary = tmp_path / "b.bin"
    binary.write_bytes(b"\x7fELF\x00\x00")

    assert is_binary(text) is False
    assert is_binary(binary) is True


def test_unreadable_file_is_treated_as_binary(tmp_path):
    """Skipping beats raising: one bad file must not fail a run."""
    assert is_binary(tmp_path / "does_not_exist.py") is True


def test_load_gitignore_returns_none_when_absent(tmp_path):
    assert load_gitignore(tmp_path) is None


def test_discover_rejects_a_file_path(tmp_path):
    target = tmp_path / "a.py"
    target.write_text("a = 1")
    with pytest.raises(NotADirectoryError):
        discover_files(target)


def test_results_are_deterministic(tiny_repo):
    """Line-number assertions elsewhere depend on stable ordering."""
    first = [i.path for i in discover_files(tiny_repo).files]
    second = [i.path for i in discover_files(tiny_repo).files]
    assert first == second


def test_sized_files_feeds_language_statistics(tiny_repo):
    result = discover_files(tiny_repo)
    sized = result.sized_files()
    assert len(sized) == result.file_count
    assert all(isinstance(size, int) for _, size in sized)

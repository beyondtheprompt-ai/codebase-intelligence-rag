"""Language detection and the dashboard percentages derived from it."""

import pytest

from app.ingestion.language_detector import (
    SUPPORTED_EXTENSIONS,
    detect_language,
    is_code_language,
    is_supported,
    language_statistics,
)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("a/b/main.py", "Python"),
        ("app.js", "JavaScript"),
        ("component.jsx", "JavaScript"),
        ("service.ts", "TypeScript"),
        ("Page.tsx", "TypeScript"),
        ("Main.java", "Java"),
        ("core.c", "C"),
        ("core.cpp", "C++"),
        ("header.hpp", "C++"),
        ("server.go", "Go"),
        ("lib.rs", "Rust"),
        ("schema.sql", "SQL"),
        ("README.md", "Markdown"),
        ("config.yaml", "YAML"),
        ("pyproject.toml", "TOML"),
    ],
)
def test_detects_language_from_extension(path, expected):
    assert detect_language(path) == expected


def test_detection_is_case_insensitive():
    assert detect_language("Main.PY") == "Python"


@pytest.mark.parametrize("path", ["binary.exe", "photo.png", "Makefile", "noext", ".gitignore"])
def test_unsupported_paths_return_none(path):
    assert detect_language(path) is None
    assert is_supported(path) is False


def test_supported_extensions_are_all_lowercase_with_a_dot():
    assert all(ext.startswith(".") and ext.islower() for ext in SUPPORTED_EXTENSIONS)


def test_documentation_and_config_are_not_code():
    assert is_code_language("Python") is True
    assert is_code_language("Markdown") is False
    assert is_code_language("JSON") is False
    assert is_code_language(None) is False


def test_statistics_are_byte_weighted():
    stats = language_statistics([("a.py", 800), ("b.ts", 200)])
    assert stats == {"Python": 80, "TypeScript": 20}


def test_statistics_always_sum_to_one_hundred():
    """Largest-remainder apportionment: thirds must not report 33/33/33."""
    stats = language_statistics([("a.py", 1), ("b.ts", 1), ("c.go", 1)])
    assert sum(stats.values()) == 100


@pytest.mark.parametrize(
    "sizes",
    [
        [("a.py", 7), ("b.ts", 11), ("c.go", 13), ("d.rs", 17)],
        [("a.py", 1), ("b.ts", 1), ("c.go", 1), ("d.rs", 1), ("e.c", 1), ("f.java", 1)],
        [("a.py", 999983), ("b.ts", 7), ("c.go", 3)],
    ],
)
def test_statistics_sum_to_one_hundred_for_awkward_ratios(sizes):
    assert sum(language_statistics(sizes).values()) == 100


def test_documentation_is_excluded_from_the_code_breakdown():
    """A large README must not read as if the project were mostly Markdown."""
    stats = language_statistics([("app.py", 1000), ("README.md", 9000)])
    assert stats == {"Python": 100}
    assert "Markdown" not in stats


def test_docs_only_repository_still_reports_something():
    """Falling back beats showing an empty dashboard."""
    stats = language_statistics([("README.md", 500), ("guide.md", 500)])
    assert stats == {"Markdown": 100}


def test_unknown_extensions_are_ignored():
    assert language_statistics([("a.py", 100), ("b.exe", 900)]) == {"Python": 100}


def test_empty_input_returns_empty():
    assert language_statistics([]) == {}


def test_zero_byte_files_do_not_divide_by_zero():
    assert language_statistics([("a.py", 0), ("b.py", 0)]) == {}


def test_results_are_ordered_by_share_descending():
    stats = language_statistics([("a.py", 100), ("b.ts", 500), ("c.go", 300)])
    assert list(stats) == ["TypeScript", "Go", "Python"]

"""Roadmap 1.3 - map files to languages and compute repository statistics.

Detection is by file extension. That is approximate (a `.h` may be C or C++) but
it is cheap, dependency-free, and good enough for filtering and dashboard stats.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

#: Extension -> language name. The supported set from spec 6; adding a language
#: later means adding rows here plus a tree-sitter grammar in Phase 2.
EXTENSION_LANGUAGE: dict[str, str] = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".java": "Java",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".go": "Go",
    ".rs": "Rust",
    ".rb": "Ruby",
    ".php": "PHP",
    ".sql": "SQL",
    ".md": "Markdown",
    ".markdown": "Markdown",
    ".json": "JSON",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".toml": "TOML",
}

#: Languages that are documentation or configuration rather than program code.
#: Excluded from dashboard percentages so a large README does not read as if the
#: project were 40% Markdown.
NON_CODE_LANGUAGES = frozenset({"Markdown", "JSON", "YAML", "TOML"})

SUPPORTED_EXTENSIONS = frozenset(EXTENSION_LANGUAGE)


def detect_language(path: Path | str) -> str | None:
    """Return the language for a path, or None if the extension is unsupported."""
    return EXTENSION_LANGUAGE.get(Path(path).suffix.lower())


def is_supported(path: Path | str) -> bool:
    return detect_language(path) is not None


def is_code_language(language: str | None) -> bool:
    return language is not None and language not in NON_CODE_LANGUAGES


def language_statistics(
    sized_files: Iterable[tuple[Path | str, int]],
) -> dict[str, int]:
    """Percentage breakdown by language, weighted by bytes.

    Percentages cover code languages only, and are adjusted so they sum to
    exactly 100 (largest-remainder). Falls back to all detected languages when a
    repository contains no code at all - a docs-only repo should still report
    something rather than an empty dashboard.
    """
    totals: dict[str, int] = defaultdict(int)
    for path, size in sized_files:
        language = detect_language(path)
        if language:
            totals[language] += max(size, 0)

    code_totals = {name: n for name, n in totals.items() if is_code_language(name)}
    counted = code_totals or dict(totals)

    grand_total = sum(counted.values())
    if not grand_total:
        return {}

    # Largest-remainder apportionment, so the reported numbers actually sum to 100.
    exact = {name: value * 100 / grand_total for name, value in counted.items()}
    floors = {name: int(value) for name, value in exact.items()}
    remaining = 100 - sum(floors.values())
    by_remainder = sorted(
        exact,
        key=lambda name: (exact[name] - floors[name], counted[name]),
        reverse=True,
    )
    for name in by_remainder[:remaining]:
        floors[name] += 1

    return dict(sorted(floors.items(), key=lambda item: (-item[1], item[0])))

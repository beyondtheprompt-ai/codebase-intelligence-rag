"""Roadmap 1.2 - decide which files are worth ingesting.

Filtering runs before parsing (CLAUDE.md rule 9). Skipping generated and vendored
trees is what keeps ingestion fast and the index meaningful - a node_modules
directory routinely holds more files than the project itself.

Counters here are deliberately granular and `truncated` is explicit: a run that
hit the file cap must be visible as capped, never reported as if it had covered
the whole repository.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import pathspec

from app.config import get_settings
from app.ingestion.language_detector import detect_language

settings = get_settings()

#: Directory names pruned wholesale during the walk (spec 6). Pruning instead of
#: filtering per-file is what keeps discovery fast on large repositories.
IGNORED_DIRECTORIES = frozenset(
    {
        ".git", ".hg", ".svn",
        "node_modules", "bower_components", "jspm_packages",
        "venv", ".venv", "env", "virtualenv", "site-packages",
        "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
        "dist", "build", "out", "target", "coverage", "htmlcov",
        "vendor", "third_party",
        ".next", ".nuxt", ".svelte-kit", ".parcel-cache", ".turbo",
        ".idea", ".vscode", ".gradle", ".terraform",
        "__snapshots__",
    }
)

#: Generated manifests. Most carry an allowed extension (.json, .yaml), so the
#: extension allowlist alone would let them through.
IGNORED_FILENAMES = frozenset(
    {
        "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
        "poetry.lock", "Pipfile.lock", "pdm.lock", "uv.lock",
        "Cargo.lock", "composer.lock", "Gemfile.lock", "go.sum", "flake.lock",
    }
)

#: Matched with str.endswith, so multi-part suffixes like .min.js work
#: (Path.suffix would only ever report .js).
IGNORED_NAME_SUFFIXES = (".lock", ".min.js", ".min.css", ".map", ".bundle.js")

_BINARY_SNIFF_BYTES = 8192


@dataclass(frozen=True)
class DiscoveredFile:
    """A file that passed every filter. Path is relative to the repository root."""

    path: Path
    size_bytes: int
    language: str


@dataclass
class DiscoveryResult:
    """Files to ingest, plus an auditable account of everything skipped."""

    files: list[DiscoveredFile] = field(default_factory=list)
    pruned_directories: int = 0
    skipped_gitignored: int = 0
    skipped_generated: int = 0
    skipped_unsupported: int = 0
    skipped_too_large: int = 0
    skipped_binary: int = 0
    skipped_symlink: int = 0
    truncated: bool = False

    @property
    def file_count(self) -> int:
        return len(self.files)

    @property
    def total_bytes(self) -> int:
        return sum(item.size_bytes for item in self.files)

    @property
    def skipped_total(self) -> int:
        return (
            self.skipped_gitignored
            + self.skipped_generated
            + self.skipped_unsupported
            + self.skipped_too_large
            + self.skipped_binary
            + self.skipped_symlink
        )

    def sized_files(self) -> list[tuple[Path, int]]:
        """Shape expected by language_detector.language_statistics()."""
        return [(item.path, item.size_bytes) for item in self.files]

    def summary(self) -> str:
        parts = [f"{self.file_count} files kept", f"{self.skipped_total} skipped"]
        if self.pruned_directories:
            parts.append(f"{self.pruned_directories} directories pruned")
        if self.truncated:
            parts.append("TRUNCATED at the file cap")
        return ", ".join(parts)


def load_gitignore(root: Path) -> pathspec.PathSpec | None:
    """Compile the root .gitignore of a repository, or None when absent.

    Only the root file is read; nested .gitignore files are not honoured in v1.
    """
    gitignore = root / ".gitignore"
    if not gitignore.is_file():
        return None
    try:
        lines = gitignore.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    try:
        return pathspec.PathSpec.from_lines("gitignore", lines)
    except (KeyError, LookupError, ValueError):
        # pathspec < 0.13 only knows the older factory name.
        return pathspec.PathSpec.from_lines("gitwildmatch", lines)


def is_ignored_filename(name: str) -> bool:
    return name in IGNORED_FILENAMES or name.endswith(IGNORED_NAME_SUFFIXES)


def is_binary(path: Path, sniff_bytes: int = _BINARY_SNIFF_BYTES) -> bool:
    """NUL byte in the opening bytes - the usual text/binary heuristic.

    An unreadable file is reported as binary so callers skip it rather than
    failing the whole ingestion run.
    """
    try:
        with path.open("rb") as handle:
            return b"\x00" in handle.read(sniff_bytes)
    except OSError:
        return True


def discover_files(
    root: Path | str,
    *,
    respect_gitignore: bool = True,
    max_files: int | None = None,
    max_file_size_kb: int | None = None,
) -> DiscoveryResult:
    """Walk a repository and return the files worth ingesting.

    Names are sorted so results are deterministic across platforms - tests
    assert on them.
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"{root} is not a directory")

    file_limit = settings.max_files if max_files is None else max_files
    size_limit_bytes = (
        settings.max_file_size_kb if max_file_size_kb is None else max_file_size_kb
    ) * 1024
    spec = load_gitignore(root) if respect_gitignore else None
    result = DiscoveryResult()

    # followlinks=False (the default) keeps the walk from escaping the repository
    # through a symlinked directory.
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)

        kept_dirs = []
        for name in sorted(dirnames):
            if name in IGNORED_DIRECTORIES or name.endswith(".egg-info"):
                result.pruned_directories += 1
                continue
            if spec is not None:
                relative_dir = (current / name).relative_to(root).as_posix()
                # gitwildmatch needs the trailing slash to apply directory rules.
                if spec.match_file(f"{relative_dir}/"):
                    result.pruned_directories += 1
                    continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs  # in-place assignment is how os.walk prunes

        for name in sorted(filenames):
            absolute = current / name
            relative = absolute.relative_to(root)

            # A symlinked file can point outside the repository; repository
            # content is untrusted, so never follow one.
            if absolute.is_symlink():
                result.skipped_symlink += 1
                continue
            if spec is not None and spec.match_file(relative.as_posix()):
                result.skipped_gitignored += 1
                continue
            if is_ignored_filename(name):
                result.skipped_generated += 1
                continue

            language = detect_language(name)
            if language is None:
                result.skipped_unsupported += 1
                continue

            try:
                size_bytes = absolute.stat().st_size
            except OSError:
                result.skipped_unsupported += 1
                continue
            if size_bytes > size_limit_bytes:
                result.skipped_too_large += 1
                continue
            if is_binary(absolute):
                result.skipped_binary += 1
                continue

            # The cap truncates discovery only when an eligible file is omitted.
            # Continue past filtered files, but stop at the first eligible overflow.
            if result.file_count >= file_limit:
                result.truncated = True
                return result

            result.files.append(
                DiscoveredFile(path=relative, size_bytes=size_bytes, language=language)
            )

    return result

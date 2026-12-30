"""Roadmap 1.1 - validate and clone source repositories.

Repository URLs are untrusted input (CLAUDE.md rule 4). Everything here is built
so that a hostile URL cannot escape the repositories directory, reach a host we
did not intend, hang waiting for credentials, or run a shell.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from app.config import get_settings

settings = get_settings()

#: v1 supports public GitHub only (CLAUDE.md review-hardened rule 6).
ALLOWED_HOSTS = frozenset({"github.com", "www.github.com"})

_REPO_PATH = re.compile(r"^/(?P<owner>[A-Za-z0-9._-]+)/(?P<repo>[A-Za-z0-9._-]+?)(?:\.git)?/?$")
_UNSAFE_SLUG_CHARS = re.compile(r"[^a-z0-9-]+")


class RepositoryLoadError(Exception):
    """A repository could not be validated or cloned."""


@dataclass(frozen=True)
class RepositorySource:
    """A validated, normalized repository reference. Safe to use in paths."""

    url: str
    owner: str
    name: str
    repository_id: str


@dataclass(frozen=True)
class ClonedRepository:
    """A repository on disk, pinned to the commit that was indexed."""

    repository_id: str
    name: str
    url: str
    local_path: Path
    commit_hash: str
    default_branch: str


# ---------------------------------------------------------------------------
# URL validation
# ---------------------------------------------------------------------------
def parse_repository_url(raw: str) -> RepositorySource:
    """Validate a repository URL and derive a filesystem-safe identifier.

    Raises RepositoryLoadError for anything not a plain public GitHub HTTPS URL.
    """
    candidate = (raw or "").strip()
    if not candidate:
        raise RepositoryLoadError("Repository URL is required.")

    # Accept "github.com/owner/repo" as shorthand, but only after the scheme is
    # made explicit - never infer a scheme for something that already has one.
    if "://" not in candidate:
        candidate = f"https://{candidate}"

    try:
        parsed = urlparse(candidate)
        # Accessing port validates the authority; urlparse alone accepts invalid
        # port text. Do not let malformed input escape as an internal API error.
        port = parsed.port
    except ValueError as exc:
        raise RepositoryLoadError("Malformed repository URL authority.") from exc

    if parsed.scheme != "https":
        raise RepositoryLoadError(
            f"Only https:// URLs are supported, got {parsed.scheme!r}. "
            "git://, ssh:// and file:// are rejected deliberately."
        )
    if port not in {None, 443}:
        raise RepositoryLoadError("Only the default HTTPS port is supported.")
    if parsed.username or parsed.password:
        raise RepositoryLoadError("Credentials embedded in the URL are not accepted.")

    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise RepositoryLoadError(f"Unsupported host {host!r}. v1 supports public GitHub only.")

    match = _REPO_PATH.match(parsed.path)
    if not match:
        raise RepositoryLoadError(
            "Expected a URL of the form https://github.com/<owner>/<repository>."
        )

    owner, name = match["owner"], match["repo"]
    # `[A-Za-z0-9._-]+` would happily match "." or ".." - reject relative path
    # components explicitly rather than relying on the slug hash to contain them.
    for part in (owner, name):
        if part in {".", ".."}:
            raise RepositoryLoadError("Relative path components are not valid repository names.")

    return RepositorySource(
        url=f"https://github.com/{owner}/{name}",
        owner=owner,
        name=name,
        repository_id=build_repository_id(owner, name),
    )


def build_repository_id(owner: str, name: str) -> str:
    """Deterministic, filesystem-safe id.

    Deterministic on purpose: re-ingesting the same URL reuses the id and
    replaces the previous index rather than silently creating a duplicate.
    """
    digest = hashlib.sha256(f"{owner}/{name}".lower().encode("utf-8")).hexdigest()[:10]
    slug = _UNSAFE_SLUG_CHARS.sub("-", f"{owner}-{name}".lower()).strip("-")[:40]
    return f"repo_{slug}_{digest}" if slug else f"repo_{digest}"


# ---------------------------------------------------------------------------
# Filesystem helpers
# ---------------------------------------------------------------------------
def resolve_within(candidate: Path, root: Path) -> Path:
    """Return `candidate` resolved, guaranteeing it stays inside `root`."""
    root_resolved = root.resolve()
    candidate_resolved = candidate.resolve()
    if candidate_resolved != root_resolved and root_resolved not in candidate_resolved.parents:
        raise RepositoryLoadError(f"Path {candidate_resolved} escapes {root_resolved}.")
    return candidate_resolved


def _drop_readonly(func, path, _exc) -> None:
    """rmtree failure handler for Windows.

    Git marks objects under .git read-only; rmtree raises PermissionError on
    them unless the write bit is restored first.
    """
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_repository(path: Path) -> None:
    """Delete a cloned repository. Safe to call when it does not exist."""
    if path.exists():
        shutil.rmtree(path, onexc=_drop_readonly)


def directory_size_mb(path: Path) -> float:
    total = 0
    for entry in path.rglob("*"):
        if entry.is_file() and not entry.is_symlink():
            try:
                total += entry.stat().st_size
            except OSError:
                continue
    return total / (1024 * 1024)


# ---------------------------------------------------------------------------
# git
# ---------------------------------------------------------------------------
def _run_git(args: list[str], *, cwd: Path, timeout: int) -> str:
    """Run git with no shell and no interactive prompting."""
    env = {
        **os.environ,
        # Without this, cloning a private or non-existent repository blocks
        # forever on a credential prompt instead of failing fast.
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never",
    }
    try:
        result = subprocess.run(  # noqa: S603 - list args, shell=False
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=env,
        )
    except FileNotFoundError as exc:
        raise RepositoryLoadError("git executable not found on PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RepositoryLoadError(f"git {args[0]} timed out after {timeout}s.") from exc

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise RepositoryLoadError(
            f"git {args[0]} failed: {detail[-1] if detail else f'exit {result.returncode}'}"
        )
    return result.stdout


def clone_repository(
    source: RepositorySource,
    *,
    into: Path | None = None,
    depth: int | None = None,
    timeout: int | None = None,
) -> ClonedRepository:
    """Clone `source` and pin the commit that will be indexed.

    An existing clone for the same id is removed first, so ingestion always sees
    a clean tree rather than a partially-updated one.
    """
    root = into or settings.repos_dir
    root.mkdir(parents=True, exist_ok=True)
    target = resolve_within(root / source.repository_id, root)
    clone_timeout = timeout or settings.ingestion_timeout_seconds

    remove_repository(target)
    _run_git(
        [
            "clone",
            "--depth",
            str(depth or settings.clone_depth),
            "--single-branch",
            source.url,
            str(target),
        ],
        cwd=root,
        timeout=clone_timeout,
    )

    size_mb = directory_size_mb(target)
    if size_mb > settings.max_repo_size_mb:
        remove_repository(target)
        raise RepositoryLoadError(
            f"Repository is {size_mb:.0f} MB, above the {settings.max_repo_size_mb} MB limit."
        )

    commit_hash = _run_git(["rev-parse", "HEAD"], cwd=target, timeout=30).strip()
    branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=target, timeout=30).strip()

    return ClonedRepository(
        repository_id=source.repository_id,
        name=source.name,
        url=source.url,
        local_path=target,
        commit_hash=commit_hash,
        default_branch=branch,
    )

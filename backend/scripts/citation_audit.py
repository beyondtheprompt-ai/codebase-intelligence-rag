"""End-to-end citation audit - the check the unit suite cannot do.

The test suite proves chunk boundaries are right against a hand-built fixture
whose line numbers are known. It cannot prove that a real repository, cloned and
ingested today, produces answers whose citations point at real source. That gap
is where the two failures CLAUDE.md names as most likely both live: off-by-one
line offsets, and source ids the model invented.

So this ingests a real repository, asks it questions, and then goes back to the
indexed Git revision and checks that every citation matches it and has a valid range.

Run:
    cd backend
    .venv\\Scripts\\python.exe scripts\\citation_audit.py [repo-url]

Prerequisites, both reported rather than assumed:
  - Ollama running with the configured model pulled (~37s cold start)
  - the API server STOPPED - this opens the real data/qdrant, which embedded
    Qdrant locks to a single process

Follows the shape of spike_environment.py: checks self-register, one failure
never stops the rest, exit code 1 if any failed.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.database.connection import SessionLocal, init_db  # noqa: E402
from app.database.models import IngestionStatus, Repository  # noqa: E402
from app.generation.context_builder import BuiltContext, build_context  # noqa: E402
from app.generation.ollama_provider import get_llm_provider  # noqa: E402
from app.generation.prompt_builder import (  # noqa: E402
    SYSTEM_PROMPT,
    build_prompt,
    extract_cited_indices,
    resolve_citations,
)
from app.ingestion.pipeline import new_job_id, run_ingestion  # noqa: E402
from app.ingestion.repository_loader import parse_repository_url  # noqa: E402
from app.retrieval.hybrid_search import search as hybrid_search  # noqa: E402

settings = get_settings()

DEFAULT_URL = "https://github.com/psf/requests"

#: Deliberately generic, so the audit works against any repository. The point is
#: not whether the answer is good - it is whether the citations under it resolve.
QUESTIONS = (
    "What does this project do?",
    "How are errors handled?",
    "Where is the main entry point?",
)

#: Questions with a known-correct answer, added when the repository matches.
#: The redirects case is the step 1.9 failure that justified Phase 2.
REPO_QUESTIONS = {
    "requests": ("Does requests.post follow redirects by default?",),
}

RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"    [{'PASS' if ok else 'FAIL'}] {name}{f' - {detail}' if detail else ''}")


def check(name: str, fn) -> object | None:
    """Run one check. Returns its value, or None if it failed."""
    print(f"\n>>> {name}")
    try:
        value = fn()
    except Exception as exc:  # noqa: BLE001 - the point is to catch everything
        record(name, False, f"{type(exc).__name__}: {exc}")
        traceback.print_exc(limit=3)
        return None
    detail = value if isinstance(value, str) else ""
    record(name, True, detail)
    return value


# ---------------------------------------------------------------------------
# Citation verification - the actual subject of this script
# ---------------------------------------------------------------------------
def _git_bytes(clone: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(clone), *args],
        check=True,
        capture_output=True,
        timeout=10,
    ).stdout


def audit_citations(
    clone: Path, citations: list[dict], *, indexed_commit: str
) -> tuple[list[str], list[str]]:
    """Check every citation against the commit verified by the clone check.

    Returns (hard failures, soft warnings). A missing file or an out-of-range
    line span is a defect. A symbol name absent from its own span is only a
    warning: an oversized symbol is sub-split, and later sub-chunks legitimately
    inherit the name without repeating the declaration.
    """
    failures: list[str] = []
    warnings: list[str] = []

    for citation in citations:
        file_path = citation.get("file", "")
        start = int(citation.get("start_line", 0))
        end = int(citation.get("end_line", 0))
        symbol = citation.get("symbol")
        where = f"{file_path}:{start}-{end}"

        cited_commit = citation.get("commit_hash")
        if not cited_commit or cited_commit != indexed_commit:
            failures.append(
                f"{where} - citation commit {cited_commit!r} does not match "
                f"indexed commit {indexed_commit}"
            )
            continue
        try:
            blob = _git_bytes(clone, "cat-file", "blob", f"{indexed_commit}:{file_path}")
            lines = blob.decode("utf-8", errors="replace").splitlines()
        except (OSError, subprocess.SubprocessError) as exc:
            failures.append(f"{where} - cannot read the indexed blob ({type(exc).__name__})")
            continue

        if start < 1 or end < start:
            failures.append(f"{where} - impossible range")
            continue
        if end > len(lines):
            failures.append(f"{where} - runs past end of file ({len(lines)} lines)")
            continue

        if symbol:
            leaf = symbol.split(".")[-1]
            span = "\n".join(lines[start - 1 : end])
            if leaf not in span:
                warnings.append(f"{where} - symbol {symbol!r} not present in its own span")

    return failures, warnings


def resolve_audit_citations(answer: str, context: BuiltContext) -> list[dict]:
    """Audit what the model cited before the chat resolver drops or adds sources."""
    indices = extract_cited_indices(answer)
    if not indices:
        raise AssertionError(
            f"answer carries no citations (retrieved {len(context.sources)} sources)"
        )
    unknown = [index for index in indices if context.source_by_index(index) is None]
    if unknown:
        raise AssertionError(f"answer cites unknown source IDs: {unknown}")
    return resolve_citations(answer, context)


def ask_and_audit(
    repository: Repository, clone: Path, question: str, *, indexed_commit: str
) -> str:
    """Retrieve, generate, resolve citations, then verify them. Mirrors chat.py."""
    results = hybrid_search(
        question, repository_id=repository.id, limit=settings.top_k
    )
    if not results:
        raise AssertionError("retrieval returned nothing - the index is empty or unscoped")

    context = build_context(question, repository.name, results)
    answer = get_llm_provider().generate(build_prompt(context), system=SYSTEM_PROMPT)
    citations = resolve_audit_citations(answer, context)

    failures, warnings = audit_citations(clone, citations, indexed_commit=indexed_commit)
    for warning in warnings:
        print(f"      warn: {warning}")
    if failures:
        raise AssertionError("; ".join(failures))

    return f"{len(citations)} citations, all resolve"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default=DEFAULT_URL)
    parser.add_argument(
        "--keep",
        action="store_true",
        help="keep the ingested repository instead of leaving it as-is (default: keep)",
    )
    args = parser.parse_args()

    print(f"Auditing {args.url}")
    print(f"Model: {settings.llm_model} | store: {settings.qdrant_path}")

    if check("Ollama is reachable and the model is loaded", lambda: _warm_llm()) is None:
        print("\nCannot continue without the LLM.")
        return _summarise()

    source = check("Repository URL is valid", lambda: parse_repository_url(args.url))
    if source is None:
        return _summarise()

    init_db()
    session = SessionLocal()
    try:
        repository = session.get(Repository, source.repository_id)
        if repository is None:
            repository = Repository(
                id=source.repository_id,
                name=source.name,
                url=source.url,
                status=IngestionStatus.PENDING.value,
            )
            session.add(repository)
            session.commit()

        ingested = check(
            "Ingestion completes",
            lambda: _ingest(session, repository),
        )
        if ingested is None:
            return _summarise()

        clone = settings.repos_dir / repository.id
        indexed_commit = check(
            "Clone is on disk at the indexed commit",
            lambda: _assert_clone(clone, repository),
        )
        if not isinstance(indexed_commit, str):
            return _summarise()

        questions = list(QUESTIONS)
        for key, extra in REPO_QUESTIONS.items():
            if key in repository.name.lower():
                questions.extend(extra)

        for question in questions:
            check(
                f"Citations resolve: {question!r}",
                lambda q=question: ask_and_audit(
                    repository, clone, q, indexed_commit=indexed_commit
                ),
            )
    finally:
        session.close()

    return _summarise()


def _warm_llm() -> str:
    llm = get_llm_provider()
    llm.warm()
    return llm.model_name


def _ingest(session, repository: Repository) -> str:
    job_id = new_job_id()
    from app.database.models import IngestionJob

    session.add(
        IngestionJob(
            id=job_id,
            repository_id=repository.id,
            status=IngestionStatus.PENDING.value,
            current_step="Queued",
        )
    )
    session.commit()

    run_ingestion(repository.id, job_id)

    session.expire_all()
    refreshed = session.get(Repository, repository.id)
    if refreshed.status != IngestionStatus.READY.value:
        raise AssertionError(f"status is {refreshed.status}: {refreshed.error_message}")
    return f"{refreshed.file_count} files, {refreshed.chunk_count} chunks"


def _assert_clone(clone: Path, repository: Repository) -> str:
    if not clone.is_dir():
        raise AssertionError(f"no clone at {clone}")
    head = _git_bytes(clone, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
    if not repository.commit_hash or head != repository.commit_hash:
        raise AssertionError(
            f"clone HEAD {head} does not match indexed commit {repository.commit_hash!r}"
        )
    return head


def _summarise() -> int:
    print("\n" + "=" * 68)
    print("CITATION AUDIT SUMMARY")
    print("=" * 68)
    for name, ok, detail in RESULTS:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}{f' - {detail}' if detail else ''}")

    failed = [name for name, ok, _ in RESULTS if not ok]
    if failed:
        print(f"\n{len(failed)} of {len(RESULTS)} checks failed.")
        return 1
    print(f"\nAll {len(RESULTS)} checks passed. Every citation resolves to real source.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Compare ordinary code search and Concordance on ten pinned code-reading questions.

Run from any directory. See BENCHMARK_CODE_SEARCH.md for scoring and setup.
This uses only the Python standard library and an installed Git.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

COMMIT = "043b72f1d4eedc723e6012fa0f4dca2c1f225451"
REPOSITORY = "https://github.com/chaitanya24111-alt/codebase-intelligence-rag"
ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Case:
    question: str
    keywords: tuple[str, ...]
    expected: str
    evidence: tuple[tuple[str, int, int], ...]


CHAT = "backend/app/api/chat.py"
PROMPT = "backend/app/generation/prompt_builder.py"
CONTEXT = "backend/app/generation/context_builder.py"
INGEST = "backend/app/ingestion/pipeline.py"
REPOS = "backend/app/api/repositories.py"

CASES = (
    Case(
        "What does the chat endpoint return when retrieval finds no matching code?",
        ("chat", "retrieval", "results"),
        "A no-evidence answer with no citations and zero sources considered.",
        ((CHAT, 61, 68),),
    ),
    Case(
        "How does chat restrict retrieval to the repository that was asked about?",
        ("chat", "retrieval", "repository"),
        "The endpoint passes its path repository ID to hybrid search.",
        ((CHAT, 53, 60),),
    ),
    Case(
        "What happens to cited source IDs that were not present in the context?",
        ("cited", "source", "context"),
        "The citation resolver ignores any source ID it cannot find in context.",
        ((PROMPT, 79, 83),),
    ),
    Case(
        "If the answer has no valid citation IDs, is any fallback source shown?",
        ("answer", "citation", "fallback"),
        "If context contains evidence, the first source is returned as the fallback.",
        ((PROMPT, 94, 104),),
    ),
    Case(
        "Does the prompt keep the top-ranked source if it alone exceeds the evidence budget?",
        ("prompt", "evidence", "budget"),
        "Yes. The budget check only starts once the evidence list is nonempty.",
        ((CONTEXT, 92, 101),),
    ),
    Case(
        "What does registering the same repository URL a second time do?",
        ("registering", "repository", "URL"),
        "It returns the existing row with HTTP 200 instead of creating a duplicate.",
        ((REPOS, 47, 60),),
    ),
    Case(
        "What happens if ingestion is requested again while a job is already running?",
        ("ingestion", "job", "running"),
        "The API returns HTTP 409 and does not enqueue a second job.",
        ((REPOS, 107, 119),),
    ),
    Case(
        "What text is sent to the embedder besides the source code itself?",
        ("text", "embedder", "source"),
        "The repository-relative file path is prepended, followed by an empty line.",
        ((INGEST, 63, 70),),
    ),
    Case(
        "Do symlinked files get followed while discovering source files?",
        ("symlinked", "discovering", "files"),
        "No. The ingest discovery code skips symlinks rather than following their targets.",
        (("backend/app/ingestion/file_filter.py", 196, 203),),
    ),
    Case(
        "When hybrid search is enabled, what does retrieval do if a sparse vector is missing?",
        ("hybrid", "search", "sparse", "vector"),
        "It queries with the dense vector only; no sparse search or fusion is used.",
        (("backend/app/retrieval/hybrid_search.py", 210, 216),),
    ),
)


def git(checkout: Path, *args: str, allowed: tuple[int, ...] = (0,)) -> str:
    result = subprocess.run(
        ["git", "-C", str(checkout), *args],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
        timeout=30,
    )
    if result.returncode not in allowed:
        raise RuntimeError(result.stderr.strip() or f"git exited {result.returncode}")
    return result.stdout


def source_size(checkout: Path, file: str) -> int:
    return len(git(checkout, "show", f"{COMMIT}:{file}").splitlines())


def search(checkout: Path, case: Case, limit: int) -> dict:
    options = [arg for term in case.keywords for arg in ("-e", term)]
    start = time.perf_counter()
    raw = git(
        checkout,
        "grep",
        "--no-color",
        "-n",
        "-I",
        "-i",
        "-F",
        "-w",
        *options,
        COMMIT,
        "--",
        "backend/app",
        "frontend",
        allowed=(0, 1),
    )
    matches = []
    for row in raw.splitlines():
        _, file, line, snippet = row.split(":", 3)
        tokens = set(re.findall(r"\w+", snippet.lower()))
        matches.append(
            {
                "file": file,
                "line": int(line),
                "excerpt": snippet.strip(),
                "keyword_matches": sum(term.lower() in tokens for term in case.keywords),
            }
        )
    matches.sort(key=lambda hit: (-hit["keyword_matches"], hit["file"], hit["line"]))
    hits = matches[:limit]
    return {
        "latency_ms": (time.perf_counter() - start) * 1000,
        "hits": hits,
        "gold_hit_at_k": any(
            hit["file"] == path and first <= hit["line"] <= last
            for hit in hits
            for path, first, last in case.evidence
        ),
    }


def api_json(url: str, timeout: float, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        result = json.loads(response.read())
    if not isinstance(result, dict):
        raise ValueError("API response is not a JSON object")
    return result


def check_index(url: str, timeout: float) -> dict:
    result = api_json(url, timeout)
    if result.get("commit_hash") != COMMIT or result.get("status") != "ready":
        raise ValueError(f"API repository must be ready and indexed at exactly {COMMIT}")
    if str(result.get("url", "")).rstrip("/").removesuffix(".git").lower() != REPOSITORY.lower():
        raise ValueError(f"API repository must be {REPOSITORY}")
    return result


def inspect_citations(checkout: Path, case: Case, citations: list) -> dict:
    valid, overlaps = 0, False
    for citation in citations:
        if not isinstance(citation, dict) or citation.get("commit_hash") != COMMIT:
            continue
        file = citation.get("file")
        first, last = citation.get("start_line"), citation.get("end_line")
        if not isinstance(file, str) or type(first) is not int or type(last) is not int:
            continue
        try:
            size = source_size(checkout, file)
        except RuntimeError:
            continue
        if not 1 <= first <= last <= size:
            continue
        valid += 1
        overlaps |= any(
            file == gold_file and first <= gold_end and last >= gold_start
            for gold_file, gold_start, gold_end in case.evidence
        )
    return {
        "valid_pinned_citations": valid,
        "citation_count": len(citations),
        "gold_citation_overlap": overlaps,
    }


def ask(checkout: Path, url: str, case: Case, timeout: float, index_id: str) -> dict:
    start = time.perf_counter()
    try:
        result = api_json(url + "/chat", timeout, {"question": case.question})
        elapsed = (time.perf_counter() - start) * 1000
        if result.get("repository_id") != index_id:
            raise ValueError("Chat response repository does not match the benchmark index")
        answer, citations = result.get("answer"), result.get("citations")
        if not isinstance(answer, str) or not isinstance(citations, list):
            raise ValueError("Chat response has no valid answer/citations envelope")
        return {
            "status": "completed",
            "latency_ms": elapsed,
            "answer": answer,
            "model": result.get("model"),
            "citations": citations,
            **inspect_citations(checkout, case, citations),
        }
    except (URLError, OSError, ValueError) as exc:
        return {
            "status": "error",
            "latency_ms": (time.perf_counter() - start) * 1000,
            "error": str(exc),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--checkout", type=Path, default=ROOT, help="Git checkout with pinned commit"
    )
    parser.add_argument(
        "--api-url", default="http://localhost:8000", help="trusted Concordance API"
    )
    parser.add_argument(
        "--repository-id", help="already indexed pinned repository; omit for baseline"
    )
    parser.add_argument("--limit", type=int, default=10, help="baseline result lines to inspect")
    parser.add_argument("--timeout", type=float, default=120, help="timeout per HTTP request")
    parser.add_argument("--output", type=Path, help="write report here instead of stdout")
    args = parser.parse_args()
    if args.limit < 1 or not 0 < args.timeout <= 600:
        parser.error("--limit must be positive; --timeout must be greater than 0 and at most 600")
    checkout = args.checkout.resolve()
    api_url = args.api_url.rstrip("/") + "/repositories/" + quote(args.repository_id or "", safe="")
    index_error, index = None, None
    try:
        git(checkout, "cat-file", "-e", COMMIT + "^{commit}")
        for case in CASES:
            for file, first, last in case.evidence:
                if not 1 <= first <= last <= source_size(checkout, file):
                    raise ValueError(f"Invalid expected evidence: {file}:{first}-{last}")
        if args.repository_id:
            try:
                index = check_index(api_url, args.timeout)
            except (URLError, OSError, ValueError) as exc:
                index_error = str(exc)
        trials = []
        for number, case in enumerate(CASES, start=1):
            row = {
                "id": number,
                "question": case.question,
                "baseline_keywords": case.keywords,
                "expected_answer": case.expected,
                "expected_evidence": case.evidence,
                "git_grep": search(checkout, case, args.limit),
                "concordance": ask(checkout, api_url, case, args.timeout, args.repository_id)
                if index
                else {"status": "not_run"},
                "human_review": {"git_grep": None, "concordance": None},
            }
            trials.append(row)
        if index:
            try:
                check_index(api_url, args.timeout)
            except (URLError, OSError, ValueError) as exc:
                index_error = "Could not verify the same ready index at end of run: " + str(exc)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, f"Benchmark setup failed: {exc}\n")

    complete = [t["concordance"] for t in trials if t["concordance"]["status"] == "completed"]
    errors = sum(t["concordance"]["status"] == "error" for t in trials)
    report = {
        "repository": REPOSITORY,
        "commit": COMMIT,
        "evaluation": "Automated evidence checks only; no human answer/time scores collected.",
        "comparison_validity": "indexed snapshot verified"
        if index and not index_error
        else (
            "revision not verified; do not interpret API timings or scores"
            if index_error
            else "baseline only; Concordance not requested"
        ),
        "index_error": index_error,
        "summary": {
            "questions": len(trials),
            "git_grep_k": args.limit,
            "git_grep_gold_hit_at_k_count": sum(t["git_grep"]["gold_hit_at_k"] for t in trials),
            "git_grep_median_latency_ms": statistics.median(
                t["git_grep"]["latency_ms"] for t in trials
            ),
            "concordance_completed": len(complete),
            "concordance_errors": errors,
            "concordance_gold_overlap_count": (
                sum(t["gold_citation_overlap"] for t in complete)
                if complete and not index_error
                else None
            ),
            "concordance_median_response_ms": (
                statistics.median(t["latency_ms"] for t in complete)
                if complete and not index_error
                else None
            ),
        },
        "trials": trials,
    }
    serialized = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return int(bool(index_error or errors))


if __name__ == "__main__":
    sys.exit(main())

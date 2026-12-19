# Concordance — Codebase Intelligence RAG

**Ask questions about an unfamiliar codebase and get answers with the exact lines to check.**

Point it at a Git repository. It reads the code structurally, indexes it, and then answers
natural-language questions — every claim footnoted to a real file and line range in the
commit it indexed.

```text
Q: What happens when a user logs in?

Login starts at the POST /login endpoint¹, which calls authenticate_user².
That looks the user up³, verifies the password hash⁴, and issues a JWT⁵.

  ¹ api/routes.py:41–58        ² auth/service.py:20–45    ³ users/repository.py:12–28
  ⁴ auth/password.py:10–28     ⁵ auth/jwt.py:8–24
```

Everything runs **locally and free** — no API keys, no per-query cost, and source code never
leaves the machine.

---

## The problem

Joining a project means weeks of reading code to answer *"where does X happen?"*, *"what
breaks if I change this?"*, *"which tests cover it?"*. Grep finds the word `login`. It does
not explain how login works.

This answers that in seconds — and shows its work, so you can verify rather than trust.

## Why it is not just "ChatGPT for your repo"

Code is structured data with relationships, never plain text. Nearly all the engineering here
goes into making the evidence handed to the model honest.

A real failure from this project's own testing makes the point. Asked how `psf/requests`
handles redirects, an early build said `get`, `post` and `put` default `allow_redirects` to
`False`. **Only `head()` does.** The model had not hallucinated — the chunk it was given
spliced the *end of `head()`* onto the *start of `post()`*, because we were slicing files into
fixed 40-line windows:

```python
    kwargs.setdefault("allow_redirects", False)   # ← tail of head()
def post(...)                                     # ← a different function
def put(...)
```

**The model read the chunk correctly. The chunk was a lie.** No prompt engineering fixes
that. Cutting on function and class boundaries does — which is what Phase 2 built, and why
the architecture is shaped the way it is. Re-cut with the parser, `head()` is its own chunk
and `post()` is its own chunk; a regression test now keeps them apart.

---

## Status

**Phases 0–4 complete — 33 of 67 steps (49%). ✅ The MVP is done** (spec §36, all 12 items).

The whole pipeline runs end to end: clone → filter → parse → chunk → embed → index → hybrid
retrieve → answer with citations, behind an HTTP API and a web UI. Chunks are real functions,
classes and methods; search combines semantic similarity with BM25 over a code-aware
tokenizer. Phases 4–10 are quality, evidence and hardening on a system that already works.

Verified on [`psf/requests`](https://github.com/psf/requests): **63 files → 991 semantic
chunks**, 89% carrying a real symbol or documentation section. Asked where `HTTPAdapter`,
`resolve_redirects`, `cookiejar_from_dict` or `prepare_request` are implemented, it returns
each definition at rank 1.

See [ROADMAP.md](ROADMAP.md) for the step-by-step plan, current position, and known gaps.

## Start here

- [30-second recorded demo](https://www.linkedin.com/feed/update/urn:li:activity:7535068592782987265/): trace `requests.api.get` to the source. The 3D view shown is [in review](https://github.com/beyondtheprompt-ai/codebase-intelligence-rag/pull/3); it shows static analysis, not runtime execution.
- [Run and verify locally](#quick-start), or start with the [model-free checks](#run-the-checks).
- [Passing GitHub Actions run](https://github.com/beyondtheprompt-ai/codebase-intelligence-rag/actions/runs/49508634252): backend lint and tests, plus frontend types, tests, and build. This run did not evaluate a live model.

## Quick start

Requires Python 3.12, Node, Git, and [Ollama](https://ollama.com). No Docker until Phase 5.

```bash
ollama pull qwen2.5-coder:7b

# backend — API on :8000
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe scripts\spike_environment.py     # environment doctor, 7 checks
.venv\Scripts\python.exe -m uvicorn app.main:app --reload

# frontend — UI on :3000, in a second terminal
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>, paste a public GitHub URL, index it, then ask a question.
Interactive API docs are at <http://localhost:8000/docs>.

First run downloads the embedding model (~440 MB) and warms the LLM in the background.

## Run the checks

The backend tests use fake model providers, so they do not require Ollama, an
embedding model download, or a running server.

```bash
# From the repository root, with Python 3.12 and Node installed.
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python scripts/check.py
cd ../frontend
npm ci
npm run check
npm run build
```

On Windows use `.venv\Scripts\python.exe` instead of `.venv/bin/python`.
Use the full backend dependencies from the quick start to run the actual
application or the [live citation audit](#run-the-live-citation-audit).

After installing both test environments, run `git config core.hooksPath .githooks`
from the repository root to enable the pre-commit hook. On Linux and macOS, run
`chmod +x .githooks/pre-commit` locally as well. The hook checks the parts of
the project you staged.

### Run the live citation audit

Use a fresh Concordance checkout with the default local storage settings, so
the audit's reindex does not replace an index you want to keep. Install
`backend/requirements.txt` as in the quick start. Keep Ollama running with the
configured model pulled, but leave Concordance's API stopped: embedded Qdrant
can only be opened by one process at a time.

From `backend/`:

```bash
.venv/bin/python scripts/citation_audit.py
```

On Windows use `.venv\Scripts\python.exe scripts/citation_audit.py`. The audit
indexes [psf/requests](https://github.com/psf/requests) by default; to try another
public GitHub repository, pass its URL as the first argument.

Check the summary for the indexed Git commit and each question's result. The
script fails if an answer has no resolved citations, if a citation points to a
different commit, or if its file or line range cannot be read at that commit.
A symbol missing from an otherwise valid span is a warning, not a failure.
A pass verifies that citations resolve; it does not prove that they support
every claim in the answer.

## How it works

```text
INGESTION   repo URL → clone → filter → language detection → parse (tree-sitter)
            → semantic chunks → embeddings → Qdrant (dense + sparse)
            → relationship extraction → code graph

QUERY       question → intent analysis → hybrid retrieval (dense + sparse)
            → fusion → rerank → graph expansion → context builder
            → LLM → answer + file:line citations
```

Three ideas carry most of the weight:

- **Parse, don't split.** Functions, classes and methods are the unit of retrieval — never a
  fixed number of lines. A chunk's text is the file's own lines, verbatim, so a citation can
  always be checked against the source.
- **Search two ways at once.** Embeddings answer *"how does login work"* and lose exact
  names; BM25 finds `authenticate_user` and understands nothing. Both run, and their results
  are fused. A chunk that *defines* a name you typed outranks one that merely calls it.
- **The LLM is not the search engine.** Retrieval and the graph find the evidence; the model
  only explains what it was handed, and any citation it invents is discarded before display.

## Stack

| | |
|---|---|
| Backend | Python 3.12 · FastAPI · SQLAlchemy |
| Frontend | Next.js 15 · React 19 · TypeScript · Tailwind 4 |
| Parsing | tree-sitter — Python, TypeScript, JavaScript |
| Vector DB | Qdrant — embedded (no server) through Phase 4; dense + sparse in one collection |
| Embeddings | `BAAI/bge-base-en-v1.5`, 768-dim, local, CPU |
| LLM | Ollama · `qwen2.5-coder:7b`, local, GPU |
| Graph | SQLite edge tables → Neo4j at Phase 5 |
| Database | SQLite → PostgreSQL at Phase 10 |

Every provider sits behind an interface (`EmbeddingProvider`, `LLMProvider`, `VectorStore`,
`GraphStore`, `RerankerProvider`); no module outside an adapter imports a provider SDK.

## Layout

```text
backend/app/
  api/          HTTP endpoints          ingestion/  clone, filter, chunk, orchestrate
  embeddings/   EmbeddingProvider       retrieval/  VectorStore + search
  generation/   LLMProvider, prompts    chunking/   semantic code chunks
  parsing/      tree-sitter parser      graph/      code graph (Phase 5)
backend/tests/  Model-free tests and deterministic Python and TypeScript fixtures
frontend/       Next.js client
```

## Documentation

| File | Purpose |
|---|---|
| [CLAUDE.md](CLAUDE.md) | Pinned decisions, engineering rules, data contracts |
| [ROADMAP.md](ROADMAP.md) | Step-by-step plan, current position, health check, known gaps |
| [codebase_intelligence_rag_project_spec.md](codebase_intelligence_rag_project_spec.md) | Full specification |

## Limits

Deliberate, and worth stating plainly:

- It explains code; it does not write or modify it.
- Cross-file call detection is **heuristic, not compiler-accurate** — tree-sitter reads one
  file's syntax and cannot resolve which `save()` a call refers to. Every such edge carries a
  confidence score.
- v1 covers **public repositories**, Python and TypeScript, single-user, single-turn chat.
- Answers are only as good as retrieval. When the right code is not found, the system says so
  rather than inventing an answer.

## How this was built

Built with Claude Code, against a written specification and gated by tests. The process is
visible in the repository rather than hidden by it:

- **[CLAUDE.md](CLAUDE.md)** pins the architecture, engineering rules, and data contracts —
  decided once, then held. *"Parse, don't split"* and *"the LLM is not the search engine"* are
  constraints the implementation is not permitted to violate.
- **[.claude/skills/](.claude/skills/)** is ~1,200 lines of project-specific standards: how
  tests are written here, how a provider adapter is added, why
  `backend/tests/fixtures/tiny_repo/` must never be reformatted (tests assert its exact line
  numbers), what closing out a phase requires.
- **[ROADMAP.md](ROADMAP.md)** gates every phase behind a definition of done. Phase N+1 does
  not begin until Phase N's DoD passes.
- Verification uses the [model-free checks](#run-the-checks), Ruff, and a pre-commit hook.

The hard part was never typing the code. It was diagnosing why the answers were wrong — the
redirect bug above — and recognising that the fix was structural rather than a better prompt.

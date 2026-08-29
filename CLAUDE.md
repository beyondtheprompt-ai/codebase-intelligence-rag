# CLAUDE.md — Codebase Intelligence RAG

## What this project is

A production-style **Codebase Intelligence RAG** system: the user points it at a Git/GitHub repository; the system clones it, parses the code structurally (tree-sitter), creates semantic code chunks, embeds and indexes them, builds a knowledge graph of code relationships, and then answers natural-language questions about the codebase ("How does authentication work?", "What depends on `UserService`?", "Trace `process_payment()`") with evidence-backed answers and precise `file:line` citations.

This is **not** a generic document-RAG chatbot. The core design principle: **code is structured data with relationships, never plain text**. Structure (classes, functions, calls, imports) drives chunking, retrieval, and context building.

**Three docs, three jobs:**

| File | Answers |
|---|---|
| **CLAUDE.md** (this file) | The rules, contracts, and pinned decisions |
| **[ROADMAP.md](ROADMAP.md)** | *What to build next* — commit-sized steps, Phase 0→10, with DoD gates |
| **[codebase_intelligence_rag_project_spec.md](codebase_intelligence_rag_project_spec.md)** | Full detail on any subsystem — the source of truth |

## Current status

**▶ You are here: Phases 0–4 COMPLETE (33 of 67 steps, 49%). ✅ The MVP is done.
Phase 5 is IN PROGRESS.**

- **Next action: `backend/app/graph/base.py`** — the `GraphStore` ABC. Read the
  boxed "Resume here" note at the end of Phase 5 in [ROADMAP.md](ROADMAP.md) first;
  it records a gap in step 5.3 that is invisible in the step as written (the
  tree-sitter queries capture **no call expressions**, so CALLS resolution is two
  jobs, not one).
- **Phase 5 so far:** step 5.0 added and done — ingestion no longer discards the
  `ParseResult` it already computes. `GraphNode`/`GraphEdge` tables exist; nothing
  reads or writes them yet. 396 tests green, lint clean.
- Phase 5 is where **Docker Desktop gets installed** (Neo4j at 5.7); everything
  before it ran Docker-free, and `docker` is confirmed absent today.
- **⚠ Phase 4 shipped its reranker DISABLED, on evidence.** Measured over 15
  hand-verified questions on `psf/requests`: Hit@1 never moved (6/15 in every
  config), Recall@8 *dropped*, and MRR's +0.025 was within noise at n=15 — while
  latency went from **79ms to 7.1s (~90×)**. The full table is under the Phase 4
  DoD. The stage is built, tested and switchable; it is the "+rerank" arm of
  Phase 9's ablation, already measured.
  **Read that result narrowly:** it tested candidates hybrid retrieval had already
  ranked well (Recall@8 14/15 before reranking). **Step 6.3 must re-measure it** —
  graph-expanded nodes arrive with no retrieval score at all, which is the case a
  cross-encoder is actually good for.
- **`bge-reranker-v2-m3` is not usable here** — 22.4s/query on CPU. Config pins
  `bge-reranker-base` @ 512. The GPU is reserved for Ollama, so reranking is CPU-bound.
- **`tree-sitter` is pinned `>=0.25,<0.26`.** 0.26.0 crashes the interpreter outright
  on real files — see the boxed warning under the Phase 2 DoD before touching that pin.
- Housekeeping **H8–H10 are closed** (frontend vitest tests, `requirements.lock`,
  pre-commit hook standing in for CI).
- Build phases **in order**. Each phase's DoD is a hard gate — do not start phase N+1 until phase N's DoD passes.
- **Phases 0–4 run Docker-free** (embedded Qdrant + SQLite). Docker Desktop is installed at Phase 5, when Neo4j is genuinely needed.

**✅ The MVP is 12 of 12 (spec §36), as of 2026-08-29.** Repo URL input, cloning,
filtering, Python + TypeScript parsing, semantic chunks, embeddings, Qdrant, lexical
search, hybrid retrieval, LLM answering, file+line citations, chat UI — all shipped.
Phases 5–10 are quality, evidence and hardening on top of a system that already works
end to end.

**Commands:**

```bash
# backend/ — API on :8000
.venv\Scripts\python.exe -m pytest tests                    # 396 passing, ~3s
.venv\Scripts\python.exe -m ruff check app tests scripts     # must stay clean
.venv\Scripts\python.exe -m uvicorn app.main:app --reload
.venv\Scripts\python.exe scripts\spike_environment.py        # environment doctor, 7 checks

# frontend/ — UI on :3000 (backend must be running)
npm run dev
npm run build                                                # strict TS, must stay clean
```

Embedded Qdrant locks `data/qdrant` to **one process** — stop the server before running
anything else that opens the real store.

## Project skills (`.claude/skills/`)

This codebase's conventions are strong and largely undiscoverable from any single file, so they
live as skills rather than being re-derived each session. They load automatically when relevant.

**Backend — the rituals this project repeats:**

| Skill | Use it when |
|---|---|
| `test-authoring` | writing any test — what the module docstring must name, exact-integer assertions, faking at the ABC boundary, the `TestClient` rules |
| `phase-gate` | closing out a phase or step; the DoD check and the four places status must be synced |
| `retrieval-eval` | a DoD makes a claim about ranking or precision (Phases 3, 4, 6); building the benchmark set and the ablation table |
| `provider-adapter` | adding anything behind an interface — `RerankerProvider` (Phase 4), `GraphStore` (Phase 5), a second backend |
| `ingestion-stage` | adding a pipeline stage (Phase 5 graph, Phase 10 incremental) |
| `add-language` | adding tree-sitter support for a new language |

**Frontend — the UI identity is pinned:**

| Skill | Use it when |
|---|---|
| `concordance-ui` | building or changing anything under `frontend/` — palette (with measured contrast), type roles, surfaces, layout, component recipes, copy |
| `concordance-motion` | adding animation, hover/focus, loading, or streaming behaviour; ships `tokens.css` to append to `globals.css` |
| `ui-polish-pass` | before calling any frontend work done, and at the end of Phase 8 |

These *narrow* the generic `frontend-design` plugin skill: the aesthetic direction is already
decided (see the design memory), so don't re-open it.

**Commands:** `/phase-gate [N]` verifies a phase against its DoD and syncs the status docs ·
`/ingest-check [url]` ingests a real repository and proves every citation resolves to real source
(wraps `backend/scripts/citation_audit.py`).

**Hooks** (`.claude/settings.json`): `ruff check --fix` runs on every backend `.py` edit, and edits
to `backend/tests/fixtures/` are **blocked** — those files are contracts with asserted line numbers.

**Git pre-commit** (`.githooks/pre-commit`) runs ruff + pytest when backend Python is staged.
Enable once per clone with `git config core.hooksPath .githooks`; bypass with `--no-verify`.

## Architecture summary

Two pipelines (full diagrams in spec §2):

```text
INGESTION:  repo URL → clone → file discovery/filtering → language detection
            → tree-sitter parsing → semantic code chunks → embeddings
            → Qdrant (dense + sparse) → relationship extraction → Neo4j graph

QUERY:      question → query analyzer (intent) → hybrid retrieval (dense + sparse)
            → candidate fusion → reranker → graph expansion → context builder
            → LLM → answer + file:line citations
```

## Pinned tech stack (decided — do not re-litigate without the user)

| Component | Pinned choice | Notes |
|---|---|---|
| Backend | Python + FastAPI | |
| Frontend | Next.js + React + TypeScript + Tailwind CSS | |
| Parsing | tree-sitter, **pinned `>=0.25,<0.26`** | 0.26.0 access-violates on real files; see the Phase 2 DoD note. Grammars: Python, TypeScript, and `.js`/`.jsx` via the tsx grammar |
| Vector DB | **Qdrant** — embedded local (`QdrantClient(path=...)`) for Phases 0–4, server in Docker from Phase 5 | single collection, `repository_id` payload filter on every query |
| Lexical / BM25 role | **Qdrant sparse vectors** + our own code-aware BM25 tokenizer (`retrieval/sparse_encoder.py`) | no separate BM25 index. **IDF is computed by Qdrant** via `Modifier.IDF`, so no corpus statistics are stored anywhere |
| Embeddings | **Local sentence-transformers** — `BAAI/bge-base-en-v1.5` (768-dim, 512-token limit) | via `EmbeddingProvider`. See the note below on why not a code-specific model |
| LLM | **Local Ollama** — `qwen2.5-coder:7b`, fall back to `:3b` if slow | via `LLMProvider`. ~37s cold start — warm it at app startup |
| Reranker (Phase 4) | **`BAAI/bge-reranker-base` @ 512 — built but DISABLED by default** | via `RerankerProvider`. `v2-m3` costs **22.4s**/query on CPU (GPU is Ollama's), so the model changed; then the benchmark showed no Hit@1 gain for ~90× latency, so the stage is off. Re-measure at step 6.3 |
| Graph store | **SQLite edge tables + recursive CTEs** at Phase 5 → **Neo4j** (Docker) at 5.7 | via `GraphStore` — swapping with zero call-site changes proves the abstraction |
| Relational DB | **SQLite** for Phases 0–9 → PostgreSQL at Phase 10 | SQLAlchemy, so it's a connection-string change |
| Background jobs | FastAPI `BackgroundTasks` → Redis + RQ (in Docker) at Phase 10 | Celery/RQ rely on `fork` — they don't run natively on Windows |
| Infra | **None until Phase 5.** Then Docker Compose (Neo4j, later Postgres/Redis); Ollama runs natively on the host | dev machine is Windows 11 |

**The entire AI stack is local and free — zero API keys, zero per-call cost.** Default model names above are config values, not hard-wired: any of them may be swapped in config without code changes elsewhere.

**Why not a code-specific embedding model?** `jinaai/jina-embeddings-v2-base-code` was the first choice, but its `trust_remote_code` module imports `find_pruneable_heads_and_indices`, which `transformers` 5.x removed — it cannot load. `bge-base-en-v1.5` is a standard BERT retriever with the same 768 dimensions and no remote code. Whether a code-tuned model is worth the dependency pain is a question for Phase 9's evaluation harness to answer with numbers, not a decision to relitigate now. Note `embedding_trust_remote_code` defaults to **false** — that flag executes model-author code from the Hub, so opt in per-model only after reading it.

### Provider abstraction rule

All provider-specific code lives behind these interfaces — nothing outside the adapters may import a provider SDK:

```text
EmbeddingProvider   LLMProvider   RerankerProvider   VectorStore   GraphStore
```

## Repository layout (target)

Condensed from spec §28–29 (see spec for full trees):

```text
backend/app/
  api/          repositories, ingestion, chat, search, graph endpoints
  ingestion/    repository_loader, file_filter, language_detector, metadata
  parsing/      parser, tree_sitter_parser, symbol_extractor
  chunking/     code_chunker, metadata
  embeddings/   embedding_service (EmbeddingProvider impls)
  retrieval/    vector_search, hybrid_search, reranker
  graph/        graph_builder, relationship_extractor, graph_search
  generation/   context_builder, prompt_builder, llm_service
  citations/    citation_service
  database/     models, connection
  config.py, schemas.py, main.py
backend/tests/

frontend/
  app/
  components/   RepositorySelector, RepositoryDashboard, ChatInterface, Message,
                Citation, CodeViewer, FileTree, ArchitectureGraph, IngestionStatus
  lib/          api, types
```

## Development phases

**Step-by-step detail lives in [ROADMAP.md](ROADMAP.md).** This table is the index only — keep the two in sync when a phase completes.

| Phase | Adds | Status |
|---|---|---|
| 0 — Foundations | git, skeleton, **environment spike**, pytest + fixtures, SQLite models | **done** (spike 7/7) |
| 1 — Basic RAG | clone → filter → naive chunks → embeddings → Qdrant → LLM Q&A + thin UI | **done** (231 tests; verified on `psf/requests`) |
| 2 — Code-aware parsing | tree-sitter; functions/classes/methods/imports become the chunks | **done** (317 tests; 991 semantic chunks on `psf/requests`) |
| 3 — Hybrid retrieval | dense + sparse fusion | **done** (377 tests; definition ranks #1 on `psf/requests`) |
| 4 — Reranking | cross-encoder reranks 20–50 candidates → top 5–10 | **done** — built, benchmarked, **shipped disabled**: no measurable gain for ~90× latency |
| 5 — Code graph | CALLS/IMPORTS/DEFINES/USES/TESTS edges; SQLite → Neo4j | **▶ current** |
| 6 — Graph-enhanced RAG | query intent + graph expansion feed the context builder | not started |
| 7 — Citations | file/line/symbol/commit; hallucinated source IDs dropped | not started |
| 8 — Professional UI | dashboard, file tree, code viewer, architecture graph | not started |
| 9 — Evaluation | benchmark set + metrics + **ablation table** | not started |
| 10 — Hardening | Docker Compose, Postgres, RQ workers, incremental indexing | not started |

**MVP = spec §36, items 1–12** (delivered across Phases 1–3): repo URL input, cloning, filtering, Python+TypeScript parsing, semantic chunks, embeddings, Qdrant, lexical search, hybrid retrieval, LLM answering, file+line citations, basic chat UI.

**Frontend timing:** a thin UI (URL input + chat + citation list) ships in Phase 1 so the system is demoable early; it gets progressively upgraded and is polished in Phase 8.

## Core engineering rules (non-negotiable, from the spec)

1. **Parse, don't split.** Semantic code units (function/class/method/etc.) are the chunking primitive. Naive fixed-size token chunking is never the primary strategy (spec §9).
2. **Repository isolation.** Every vector, graph, and lexical query is scoped by `repository_id` — no exceptions (spec §33).
3. **Version awareness.** Track `commit_hash` + `branch`; citations correspond to the indexed commit (spec §33).
4. **Repository content is untrusted input.** Never execute cloned code, package/build/shell scripts, or binaries. Sanitize paths; prevent path traversal. Enforce limits: repo size, file size, file count, ingestion time, LLM context size (spec §35).
5. **Resilient ingestion.** One file's parser failure never aborts the run — log and continue (spec §34).
6. **The LLM is not the search engine.** Retrieval + graph find the evidence; the LLM explains it, distinguishes evidence from inference, cites sources, and says when evidence is insufficient (spec §21).
7. **Citations are mandatory and traceable.** Context builder preserves source IDs so every citation maps back to an exact chunk (`file_path`, `start_line`, `end_line`, `symbol`, `commit_hash`) (spec §20, §22).
8. **Secrets stay on the backend.** Nothing sensitive reaches the frontend (spec §35). (Currently there are no API keys at all — keep it that way unless the user switches providers.)
9. **File filtering before ingestion.** Skip `.git/`, `node_modules/`, venvs, caches, `dist/build/target/vendor`, lockfiles, binaries, large generated files; respect `.gitignore` (spec §6).

## Review-hardened rules (spec gaps resolved with the user, 2026-08-27)

1. **Cross-file `CALLS` edges are heuristics.** Tree-sitter parses one file's syntax; it does not resolve which definition a call refers to. Link calls via import-aware heuristics, store a `confidence` property on edges, and surface direct vs. inferred relationships distinctly (spec §40). Compiler-level resolution is an explicit non-goal.
2. **Lexical search = Qdrant sparse vectors.** There is no separate BM25 index; sparse + dense live in the same Qdrant collection, so they cannot drift out of sync on re-ingest.
3. **Embedding model ↔ dimension coupling.** Record `embedding_model` + `dimension` in each Qdrant collection's metadata. Changing the model is a re-embed migration, never just a config flip.
4. **Oversized symbols.** A symbol exceeding the embedding model's token limit is sub-split with overlap; sub-chunks inherit the full symbol metadata (`symbol`, `parent_symbol`, line ranges stay accurate).
5. **`DELETE /repositories/{id}` cascades everywhere:** clone on disk, Qdrant points, Neo4j nodes/edges, Postgres rows. Missing any one of these is a bug.
6. **v1 scope:** public repositories only; single user, no auth; single-turn chat. The chat request schema includes an *optional* `history` field (ignored in v1) so multi-turn can be added without a breaking change.
7. **Tests mapping (`TESTS` edges)** uses naming + import heuristics (`test_login` → `login`, test-file imports) — approximate by design.
8. **Language stats** (dashboard percentages) computed by file extension — good enough.

## Data contracts

**Chunk payload (Qdrant point + Postgres bookkeeping):**

```json
{
  "chunk_id": "chunk_001",
  "repository_id": "repo_123",
  "file_path": "services/payment.py",
  "language": "python",
  "symbol": "PaymentService.process_payment",
  "parent_symbol": "PaymentService",
  "chunk_type": "method",
  "start_line": 5,
  "end_line": 15,
  "commit_hash": "abc123",
  "content": "<source code>"
}
```

`chunk_type` values: `file, class, method, function, interface, struct, enum, documentation_section, configuration_section, api_endpoint, test`.

**Chat request / response (`POST /repositories/{id}/chat`):**

```json
{ "question": "How does authentication work?", "history": [] }
```

```json
{
  "answer": "...",
  "citations": [
    { "file": "auth/login.py", "start_line": 15, "end_line": 32, "symbol": "login" }
  ]
}
```

**Graph model (Phase 5):**

- Nodes: `Repository, Directory, File, Class, Function, Method, APIEndpoint, Test, Module`
- Edges: `CONTAINS, DEFINES, IMPORTS, CALLS, USES, EXTENDS, IMPLEMENTS, TESTS, REFERENCES` (+ `confidence` on resolved edges)

**Repository metadata (Postgres):** `repository_id, repository_name, repository_url, default_branch, commit_hash, ingestion_status, created_at, updated_at, languages, file_count, chunk_count` (spec §7).

## API surface (spec §27)

```text
POST   /repositories                              GET  /repositories
GET    /repositories/{id}                         DELETE /repositories/{id}
POST   /repositories/{id}/ingest                  GET  /repositories/{id}/ingestion-status
POST   /repositories/{id}/chat
GET    /repositories/{id}/files                   GET  /repositories/{id}/files/{path}
GET    /repositories/{id}/symbols/{symbol}        GET  /repositories/{id}/graph
POST   /repositories/{id}/search
```

Ingestion runs as a background job: `POST .../ingest` returns a job ID; the frontend polls `ingestion-status` for progress.

## Retrieval defaults

| Parameter | Default |
|---|---|
| Candidate set fetched and fused | 20–50 (`candidate_k` = 40) |
| Returned to the LLM | top 5–10 (`top_k` = 8) — delivered by **fusion + exact-symbol promotion**, not by reranking, which ships disabled (Phase 4 DoD) |
| Fusion strategy | `rrf` (default, rank-based, inside Qdrant) or `weighted` |
| Fusion weights (dense vs. sparse) | `0.6` / `0.4`, used by `weighted` only — RRF ignores weights by construction |
| Exact-symbol promotion | on (`exact_symbol_priority`) — a chunk that *defines* a typed name outranks one that mentions it |
| Graph expansion | `max_depth = 2`, `max_nodes = 20`, filterable by relationship type |

Query intents (start simple): `general_explanation, architecture, function_explanation, code_flow, dependency_analysis, impact_analysis, debugging, testing, implementation_guidance, file_lookup` (spec §15).

## Evaluation (Phase 9, but design for it early)

Benchmark set of `(question, expected_files, expected_symbols, expected_answer)` over known repos. Metrics: **Recall@K, Precision@K, MRR, NDCG** (retrieval); **correctness, faithfulness, citation correctness/completeness** (generation); **latency, token usage** (system). Don't judge the system by "the UI works" (spec §32).

## Non-goals for v1 (spec §42)

Autonomous coding agent · automatic code modification/execution/deployment · production debugging · full compiler-level semantic analysis · support for every language. v1 goal: **reliable repository understanding and evidence-backed question answering.**

## Testing conventions

- **pytest from Phase 1** — each phase ships with its tests; don't defer them.
- **`backend/tests/fixtures/tiny_repo/`** — a hand-built ~6-file Python repo with deliberately known symbols and line numbers. Unit tests assert those line numbers exactly, so **never casually reformat it**: a stray blank line breaks the parsing tests by design.
- **`backend/tests/fixtures/tiny_ts/`** — the TypeScript counterpart, added at Phase 2. Same rule: exact line numbers are asserted against it. Kept separate from `tiny_repo` so that fixture's exhaustive file-list guards stay intact.
- Integration + evaluation run against [`psf/requests`](https://github.com/psf/requests) **pinned at a fixed commit** (small, well-known, pure Python).
- Include a deliberately-broken source file in the fixtures — ingestion resilience (rule 5 above) must be tested, not assumed.
- Off-by-one line offsets are the most likely silent bug in this system. Test chunk boundaries and citation ranges directly.

## Dev environment (verified 2026-08-27)

| | |
|---|---|
| Installed | Python 3.12, Node + npm, Git, **Ollama** (`qwen2.5-coder:7b` pulled) |
| **Not installed** | **Docker** (needed from Phase 5) · **no C compiler** (`cl`/`gcc` absent) · pnpm |
| Hardware | i7-13650HX · 23.7 GB RAM · RTX 4050 Laptop (~6 GB VRAM) · 250 GB free on C: |
| Verified versions | torch 2.13 · transformers 5.16 · sentence-transformers 6.0 · qdrant-client 1.19 · tree-sitter 0.26 · fastapi 0.141 · SQLAlchemy 2.0 |

**Consequences to respect:**
- **Wheels only.** With no C compiler, every Python dependency must ship a prebuilt wheel. `tree-sitter`, `tree-sitter-python`, `tree-sitter-typescript`, `torch`, and `sentence-transformers` all do. If a dep wants to build from source, find an alternative rather than installing MSVC Build Tools.
- **VRAM budget ~6 GB.** `qwen2.5-coder:7b` Q4 (~4.7 GB) fits but leaves little room — don't hold the LLM and reranker on GPU simultaneously. Drop to `qwen2.5-coder:3b` if generation is slow; embeddings and reranking are fine on CPU.
- Windows host: any queue workers must run inside Docker (Phase 10), never natively.
- No build/run commands exist yet — add them here as Phase 0/1 land.

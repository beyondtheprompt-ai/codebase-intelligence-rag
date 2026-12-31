# ROADMAP — Codebase Intelligence RAG

Step-by-step build plan, Phase 0 → Phase 10. Each step is roughly one commit. Each phase ends with a **Definition of Done (DoD)** that is a **hard gate**: do not start phase N+1 until phase N's DoD passes.

- **What to build** → this file
- **Rules and contracts** → [CLAUDE.md](CLAUDE.md)
- **Full detail on any subsystem** → [codebase_intelligence_rag_project_spec.md](codebase_intelligence_rag_project_spec.md)

**Current position on `main`: Phases 0–4 complete (33 of the original 67 steps). The MVP is complete; Phase 5 is in progress, with the added parse-result step 5.0 complete.**

Next action: review the graph-store foundation in [draft PR #2](https://github.com/beyondtheprompt-ai/codebase-intelligence-rag/pull/2) and the dependent call-site work in [draft PR #4](https://github.com/beyondtheprompt-ai/codebase-intelligence-rag/pull/4). Neither is shipped on `main` as of this update. See the Phase 5 resume note below before extending the graph. The Phase 4 reranker remains disabled by default; the graph phase is not complete.

**Phase 1 DoD: MET.** A GitHub URL is registered, ingested with live progress, searched,
asked a natural-language question, and answered with `file:line` citations that resolve to
real source — end to end, through the UI. Verified against `psf/requests`: 63 files, 521
chunks, 120s. Guarded by 231 tests in 2.8s.

---

## Historical project health — Phase 1 audit, 2026-08-29

The results and milestone counts in this section describe the Phase 1 snapshot, not the current status. For the current model-free checks, see [the README](README.md#run-the-checks) and [repository workflow runs](https://github.com/beyondtheprompt-ai/codebase-intelligence-rag/actions). A passing model-free workflow does not establish live-model behaviour.

| Check | Command | Expected |
|---|---|---|
| Backend tests | `cd backend && .venv\Scripts\python.exe -m pytest tests` | **231 passed**, ~3s |
| Environment | `.venv\Scripts\python.exe scripts\spike_environment.py` | **7/7** |
| Frontend types | `cd frontend && npx tsc --noEmit` | silent |
| Frontend build | `npm run build` | passes |

**Verdict at the time of that audit: no defects found in application logic.** No TODO/FIXME/HACK anywhere in source, working
tree clean, 80 files tracked over 16 commits. What is thin is the scaffolding *around* the
code, itemised below.

**Progress at the Phase 1 audit: 18 of 67 steps (27%).** Phases 0 and 1 complete; step 3.1 retired early by the
Phase 0 spike.

**MVP at the Phase 1 audit: 8 of 12 (spec §36).** Missing items 4, 5, 8, 9 — parsing, semantic chunking, lexical
search, hybrid retrieval — which are exactly Phases 2 and 3. Finishing Phase 3 completes the
MVP. Do not describe the MVP as delivered before then. Phase 3 subsequently completed the MVP (see the progress log).

### Housekeeping backlog

Found by the 2026-08-29 audit. **H1–H7 cleared 2026-08-29** — `ruff check` now reports
*All checks passed* over `app`, `tests` and `scripts`, so Phase 2 code lands linted.
**H8–H10 cleared 2026-08-29** alongside the project skills — the backlog is empty.

- [x] **H1. `ruff` is configured but not installed** — `pyproject.toml` selects `E,F,I,UP,B`
      yet ruff is absent from `requirements.txt`, so the linter has never run. Add it.
- [x] **H2. Silence the FastAPI false positives** — 8× `B008` on `Depends()` in argument
      defaults, which is the correct FastAPI idiom. Without
      `[tool.ruff.lint.flake8-bugbear] extend-immutable-calls = ["fastapi.Depends"]`
      the noise buries real findings and the linter gets ignored.
- [x] **H3. Exclude the fixture repo from ruff** — it lints `tests/fixtures/tiny_repo/`,
      including `broken.py`, which is *deliberately* unparseable. pytest already excludes it
      via `norecursedirs`; ruff needs its own `exclude`.
- [x] **H4. `zip()` without `strict=`** in `app/retrieval/qdrant_store.py:187`. Not a live
      bug — an explicit length check raises three lines above — but the guard is free.
- [x] **H5. Write a root `README.md`** — what the project is, how to run both halves, what
      works today. The repo has none.
- [x] **H6. Add `.gitattributes`** (`* text=auto eol=lf`) — every `git add` currently warns
      about CRLF conversion.
- [x] **H7. Three lines over the 100-char limit**; `IngestionStatus` could be `StrEnum`
      (`UP042`). Cosmetic.
- [x] **H8. Frontend has no tests.** Cleared with `vitest`. The renumbering logic moved out of
      `components/Answer.tsx` into [`lib/citations.ts`](frontend/lib/citations.ts) — it is pure
      logic and belongs there anyway, and in its own module it tests without a JSX transform
      (tsconfig sets `jsx: "preserve"` for the Next build). **Verified: 10 tests in 0.5s covering
      first-mention ordering, repeated ids, invented ids that must render no amber, and grouped
      `[Source 4, 5]` forms.** Run with `npm test`.
- [x] **H9. No CI.** Cleared as far as it can be: there is no git remote, so a GitHub Actions
      workflow would be a file that never runs. [`.githooks/pre-commit`](.githooks/pre-commit)
      gives the same guarantee locally — ruff + pytest whenever backend Python is staged, skipped
      otherwise so it costs nothing on doc commits. Enable with
      `git config core.hooksPath .githooks`; bypass with `--no-verify`. After that audit, [PR #7](https://github.com/beyondtheprompt-ai/codebase-intelligence-rag/pull/7) added GitHub Actions checks for pull requests.
- [x] **H10. `requirements.txt` is unpinned.** [`requirements.lock`](backend/requirements.lock)
      records the 76 packages known to work; `requirements.txt` keeps the human-readable intent and
      the constraints behind it. **Regenerate with
      `.venv\Scripts\python.exe -m pip freeze > requirements.lock` after any dependency change.**
      This matters more since the `tree-sitter<0.26` pin: a transitive bump can now crash the
      interpreter rather than just fail a test.

### Known operational notes

- **Embedded Qdrant locks `data/qdrant` to one process.** Stop the API server before running
  anything else that opens the real store. Tests are unaffected — they use `tmp_path`.
- `data/` holds ~14 MB of live state: an indexed `psf/requests` clone and its vectors. It is
  gitignored, and leaving it means the UI has something to demo immediately.
- Ollama evicts the model after ~5 minutes idle, so the first question after a pause pays the
  cold start again. Startup warms it; a long gap un-warms it.

---

## Cross-cutting conventions

Apply to every step, in every phase:

1. **One commit per step.** Commit messages reference the step number (`phase-1.6: QdrantVectorStore`).
2. **The DoD is a gate**, not a suggestion. Half-finished phases compound.
3. **Every retrieval path filters by `repository_id`** — vector, lexical, and graph alike. No exceptions.
4. **New provider implementations go behind the existing interfaces**, never inlined into callers. If you find yourself importing `qdrant_client` or `ollama` outside an adapter, stop.
5. **The fixture repo is deterministic.** `backend/tests/fixtures/tiny_repo/` has asserted line numbers — never reformat it casually; a stray blank line breaks the parsing tests by design.
6. **Wheels only.** This machine has no C compiler. If a dependency needs to build from source, find an alternative.
7. **Docker is not required until Phase 5.** Nothing in Phases 0–4 may depend on it.

**Test fixtures:**
- Unit tests → `backend/tests/fixtures/tiny_repo/` (hand-built, ~6 files, known symbols/lines)
- Integration + evaluation → [`psf/requests`](https://github.com/psf/requests) pinned at a fixed commit (small, well-known, pure Python). Pick a small TypeScript repo at Phase 2 for the TS parser.

---

## Phase 0 — Foundations

*No RAG code yet. The goal is to prove the stack works on this machine before building on it.*

- [x] **0.1** `git init`; write `.gitignore` (Python, Node, `data/`, `repos/`, `.env`, model caches)
- [x] **0.2** Backend skeleton — venv, `requirements.txt`, FastAPI `app/main.py` with `/health`, `app/config.py` (pydantic-settings), full package tree from spec §28 with `__init__.py` files
- [x] **0.3** `ollama pull qwen2.5-coder:7b`; verify a generation round-trip from Python
- [x] **0.4** **Environment spike** → [`backend/scripts/spike_environment.py`](backend/scripts/spike_environment.py). Kept rather than thrown away: it doubles as an environment doctor. **All 7 checks pass.**
- [x] **0.5** pytest setup + `backend/tests/fixtures/tiny_repo/` — 11 hand-built files with known symbols, a call graph, and a deliberately broken file
- [x] **0.6** SQLAlchemy models on SQLite: `Repository`, `IngestionJob`, `Chunk`

**DoD: MET.** `uvicorn` serves `/health` (HTTP 200) · `pytest` 37 passed · spike 7/7 green.

### What the spike settled

| Question | Answer |
|---|---|
| **Does embedded Qdrant support sparse vectors + RRF fusion + payload filters?** | **Yes** — verified end-to-end. **Phase 3.1's `rank_bm25` fallback is not needed.** |
| Do the tree-sitter wheels work without a compiler? | Yes — Python and TypeScript grammars both parse; broken source sets `has_error` instead of crashing |
| Does the planned embedding model work? | **No.** `jinaai/jina-embeddings-v2-base-code` ships remote code importing `find_pruneable_heads_and_indices`, removed in transformers 5.x. **Switched to `BAAI/bge-base-en-v1.5`** — same 768 dims, standard BERT, no remote code, 512-token limit matching `max_chunk_tokens`. Revisit with data in Phase 9. |
| LLM latency? | **~37s cold** (4.7 GB into VRAM), fast once resident; Ollama evicts after ~5 min idle. Phase 1 should warm the model at startup so the first user question doesn't pay it. |

---

## Phase 1 — Basic RAG (MVP core)

*End-to-end thin slice: a URL goes in, a cited answer comes out.*

- [x] **1.1** [`ingestion/repository_loader.py`](backend/app/ingestion/repository_loader.py) — HTTPS-only public GitHub validation (rejects `git://`/`ssh://`/`file://`, embedded credentials, and `..` path components), `git clone --depth 1` with `shell=False` and `GIT_TERMINAL_PROMPT=0` (so a private repo fails fast instead of hanging on a credential prompt), deterministic `repository_id`, `resolve_within()` traversal guard, post-clone size limit, Windows-safe `rmtree`. Covered by 26 tests in step 1.11.
- [x] **1.2** [`ingestion/file_filter.py`](backend/app/ingestion/file_filter.py) — directory pruning (spec §6), root `.gitignore` via `pathspec`, generated-manifest list (lockfiles carry allowed extensions, so the allowlist alone misses them), extension allowlist, NUL-byte binary sniff, size cap, symlinks skipped (they can point outside the repo), and a `max_files` cap that sets `truncated` rather than silently capping. Granular skip counters via `DiscoveryResult`. **Measured: walks this project in 0.01s, pruning ~12,900 `.venv` files with zero leakage.**
- [x] **1.3** [`ingestion/language_detector.py`](backend/app/ingestion/language_detector.py) — extension→language map (spec §6 set), byte-weighted percentages using largest-remainder so they sum to exactly 100, docs/config languages excluded from the code breakdown. Covered by 34 tests in step 1.11.
- [x] **1.4** [`chunking/naive_chunker.py`](backend/app/chunking/naive_chunker.py) — **deliberately temporary, replaced in Phase 2.** Defines the lasting `CodeChunk` contract (CLAUDE.md payload shape, 1-indexed inclusive lines, deterministic uuid5 ids that double as Qdrant point ids). Windows close on a line *or* character budget, so long-line files stay inside the embedder's token limit; forward progress is guaranteed even if overlap ≥ window. **Verified: every chunk round-trips exactly against its source line range, full coverage, no gaps.**
- [x] **1.5** [`embeddings/base.py`](backend/app/embeddings/base.py) (`EmbeddingProvider` ABC) + [`sentence_transformer.py`](backend/app/embeddings/sentence_transformer.py) — lazy thread-safe single load with an explicit `warm()`, normalized vectors (cosine becomes a dot product), and a loud `DimensionMismatchError` if the model's width disagrees with config. **Documents and queries are separate methods**: BGE is asymmetric and wants an instruction prefix on the query only — collapsing them into one `embed()` is a silent accuracy loss. **Measured: ~42s first load, 1.7s for 8 chunks on CPU.**
- [x] **1.6** [`retrieval/base.py`](backend/app/retrieval/base.py) (`VectorStore` ABC + `SearchResult`) + [`qdrant_store.py`](backend/app/retrieval/qdrant_store.py) — embedded `QdrantClient(path=...)`, single collection, `repository_id` a **required keyword-only argument** on every read, so a cross-repo leak has to be deliberate rather than a forgotten filter. Collection provenance (`embedding_model` + `dimension`) is stored in a reserved point and verified on every open — a model swap raises `CollectionMismatchError` instead of silently returning plausible nonsense. Sparse vector slot declared now so Phase 3 needs no rebuild. **Verified: two repositories indexed side by side, zero leakage in either direction; delete removes one and leaves the other intact; both guards fire.**
- [x] **1.7** [`ingestion/pipeline.py`](backend/app/ingestion/pipeline.py) + [`api/repositories.py`](backend/app/api/repositories.py) + [`schemas.py`](backend/app/schemas.py) — full clone → filter → chunk → embed → index orchestration as a `BackgroundTasks` job, progress written to `IngestionJob` after every stage. Endpoints: `POST /repositories` (idempotent — deterministic ids mean re-posting a URL returns 200 with the existing row, not a duplicate), `GET`/`DELETE /{id}`, `POST /{id}/ingest` (409 if one is already running), `GET /{id}/ingestion-status`. `ensure_collection` runs **first** so a model mismatch fails in a second rather than after a minute of cloning. **Verified end-to-end against `psf/requests`: 63 files → 521 chunks in 120s, 0 failures; DELETE cascade removed vectors, clone, and rows completely.**
- [x] **1.8** [`generation/base.py`](backend/app/generation/base.py) (`LLMProvider` ABC) + [`ollama_provider.py`](backend/app/generation/ollama_provider.py) — chat-style generation with config-driven temperature and `num_ctx`, `is_available()` for health checks, and typed `LLMError` (a missing model returns the exact `ollama pull` command rather than a stack trace). Both models now warm in one background daemon thread at startup — sequential, not parallel, since loading a 4.7 GB LLM alongside the embedder competes for memory for no gain. **Measured: 7.7s cold load, then 1.2s for a code question.**
- [x] **1.9** [`generation/context_builder.py`](backend/app/generation/context_builder.py) + [`prompt_builder.py`](backend/app/generation/prompt_builder.py) + [`api/chat.py`](backend/app/api/chat.py) — spec §20 evidence format with numbered `[Source N]` blocks, a budgeted context (overflow is reported, never silently dropped), the spec §21 system prompt, and citation resolution that **discards any source id the model invents**. **Verified: cited `[Source 47]` when only 2 existed → dropped; answers on `psf/requests` cite real files with valid line ranges.**
- [x] **1.10** [`frontend/`](frontend/) — Next.js 15 + React 19 + Tailwind 4, built to the pinned **Concordance** identity: porcelain ground, graphite ink, Martian Mono display / Source Serif answer prose / IBM Plex Mono for all code and data. Repo URL input, live ingestion progress, repository stats, and the ask loop. **The citation thread is the signature**: `[Source N]` in an answer becomes an amber superscript renumbered to match the source chip below it (`path:start–end · symbol`); a marker the model invented renders as nothing, because amber means a real source backs it. Clickable citations and the dark code viewer are Phase 8.
- [x] **1.11** Test suite — **37 → 231 tests, 2.8s.** New: [`test_repository_loader.py`](backend/tests/test_repository_loader.py) 26 (URL validation as a security boundary), [`test_file_filter.py`](backend/tests/test_file_filter.py) 29, [`test_language_detector.py`](backend/tests/test_language_detector.py) 34, [`test_chunker.py`](backend/tests/test_chunker.py) 35 (**line-range round-trip property, parametrised over 15 window/overlap combinations**), [`test_vector_store.py`](backend/tests/test_vector_store.py) 16 (isolation proved in both directions), [`test_generation.py`](backend/tests/test_generation.py) 28, [`test_api.py`](backend/tests/test_api.py) 26. Fake embedder (a hashing vectorizer, so ranking assertions are meaningful) and fake LLM keep the suite fast — no test loads a real model or touches the network.

**DoD: MET.** Paste a GitHub URL → watch progress reach 100% → ask a question → receive an
answer carrying `file:line` citations that resolve to real source.

**Run it:**
```bash
cd backend  && .venv\Scripts\python.exe -m uvicorn app.main:app --reload   # :8000
cd frontend && npm run dev                                                  # :3000
```

---

## Phase 2 — Code-aware parsing

*Replace text windows with real code units. This is what separates the project from a document-RAG demo.*

- [x] **2.1** ~~Add `tree-sitter`, `tree-sitter-python`, `tree-sitter-typescript`~~ — wheels were already installed in Phase 0. **Now pinned `tree-sitter>=0.25,<0.26`;** see the boxed note below.
- [x] **2.2** `parsing/parser.py` (`CodeParser`, `ParseResult`) + `tree_sitter_parser.py` + `queries/python.scm`, `queries/typescript.scm`
- [x] **2.3** `parsing/symbol_extractor.py` → `Symbol` dataclass, plus the language-agnostic rules (qualified names, containment parenting, method/test classification, docstring cleanup)
- [x] **2.4** `chunking/code_chunker.py` — symbol chunks + residual chunks, oversized sub-splitting with overlap, markdown section chunking, configuration typing
- [x] **2.5** Pipeline swapped to the semantic chunker; `symbol`, `parent_symbol` and real `chunk_type` values now reach the payload
- [x] **2.6** Resilience — parser failure logs and falls back to line windows; the run continues
- [x] **2.7** 85 new tests (`test_parser.py`, `test_code_chunker.py`) asserting exact symbols and line numbers against `tiny_repo` and the new `tiny_ts` fixture

**DoD:** chunks are functions/classes/methods with accurate line numbers · a syntactically broken file logs an error and the run completes. — **met 2026-08-29.**

> **The regression is fixed, and pinned as a test.** Re-cut with the parser,
> `src/requests/api.py` yields one chunk per function: `head` is `102-114` and
> `post` is `117-134`, so `allow_redirects` can no longer appear under another
> function's signature. `test_allow_redirects_never_leaks_out_of_head` locks it in.
> Across `psf/requests`: **63 files → 991 semantic chunks** (was 521 naive), and
> **89% carry a real symbol or documentation section** rather than a line range.

> **Two design decisions worth knowing before Phase 3.**
> **(a) Content stays verbatim.** A chunk's text is the file's own lines, so
> `content` pasted back at `start_line` reproduces the file. Parent context is
> carried in metadata (`symbol` is qualified — `UserRepository.get_user`) rather
> than by prepending a synthetic `class ...:` header, which would break that.
> **(b) Every line stays reachable.** Symbol chunks cover the definitions and
> *residual* chunks cover everything between them — module docstrings, imports,
> top-level constants, a trailing `if __name__ == "__main__":`. Containers are cut
> down to their header so a class is not stored twice, once whole and once per method.

> **⚠ `tree-sitter` is pinned below 0.26 — do not loosen it casually.**
> 0.26.0 does not raise on the Phase 2 workload; it **access-violates and takes the
> interpreter down**. It is reproducible on `psf/requests`'
> `src/requests/adapters.py` and is a library regression, not a call-pattern
> problem — the identical code is stable across repeated runs on 0.25.2.
> `test_parser_does_not_crash_on_a_large_real_file` is the guard, and it was
> verified to actually kill the test run on 0.26.0 before being kept. Note the
> failure mode: on a bad version the pytest *process* dies, so the symptom is a
> crashed run rather than a red test.

> **Evidence this phase is necessary, captured during step 1.9.** Asked how `psf/requests`
> handles redirects, the model claimed `get`/`post`/`put` default `allow_redirects` to
> `False`. They do not — only `head()` does. The naive chunk `src/requests/api.py:105-144`
> straddles a function boundary, splicing the tail of `head()` (including its
> `kwargs.setdefault("allow_redirects", False)`) onto the signatures of `post()` and
> `put()`. The model read the chunk correctly; the chunk was a lie. **No prompt
> engineering fixes this — only chunking on symbol boundaries does.**

---

## Phase 3 — Hybrid retrieval

*Code is full of exact identifiers. Semantic search alone will not find `authenticate_user`.*

- [x] **3.1** ~~Confirm Qdrant sparse vectors + fusion in local mode~~ — **settled in step 0.4: supported.** No `rank_bm25` fallback needed. See `spike_environment.py` for the exact working query shape (prefetch × 2 + `FusionQuery(RRF)` + `query_filter`).
- [x] **3.2** `retrieval/sparse_encoder.py` — BM25 with a **code-aware tokenizer written here** rather than FastEmbed or `rank_bm25`. Both tokenize English: stopwords plus stemming, which turns `parses` into `pars` and treats `authenticate_user` as one opaque blob. Identifiers must survive whole *and* be split. It also avoids adding an ONNX runtime to a wheels-only dependency set.
- [x] **3.3** Named vectors `dense` + `sparse` on every point. **IDF is Qdrant's job**, via the collection's `Modifier.IDF` — verified to be genuinely applied in embedded mode, not merely accepted. So there are no corpus statistics to persist or let drift. Collections built in Phases 1–2 are upgraded in place.
- [x] **3.4** `retrieval/hybrid_search.py` — RRF (default) and weighted fusion, dedup, always `repository_id`-filtered, plus the definition-priority rule below
- [x] **3.5** `POST /{id}/search` extended to hybrid, and given a per-request `strategy` override so two rankings can be compared on the same question — raw material for the Phase 9 ablation
- [x] **3.6** 60 new tests (`test_sparse_encoder.py`, `test_hybrid_search.py`) over a real Qdrant index of both fixture repositories

**DoD:** *"Where is `X` implemented?"* ranks the definition first · conceptual queries still return sensible results. — **met 2026-08-29.**

> **Verified on `psf/requests` with the real embedding model**, not a fake. All six
> of `HTTPAdapter`, `resolve_redirects`, `get_encoding_from_headers`,
> `CaseInsensitiveDict`, `cookiejar_from_dict` and `prepare_request` return their
> own definition at rank 1 — `HTTPAdapter` lands on `adapters.py:158-199 [class]`.
> Conceptual queries still behave: *"how is a proxy configured"* returns
> `resolve_proxies`, *"how are redirects followed"* returns `Session.send` and
> `resolve_redirects`.

> **Two findings that shaped the design, neither of them in the plan.**
>
> **(a) BM25 cannot tell a definition from a call site.** Both contain the
> identifier, and length normalisation then favours whichever is shorter — usually
> the caller. Asking where `verify_password` is implemented answered with
> `authenticate_user`, the function that calls it. Fixed in two places: the
> chunk's own `symbol` is a **boosted field** in its sparse vector (added to term
> frequency, so it still passes through k1 saturation), and fusion output gets an
> **exact-symbol promotion** — the rule an IDE's "go to symbol" applies. The
> promotion is narrow by design and fires only on an exact match against a
> chunk's symbol, so prose questions are provably untouched. Phase 2's metadata is
> what made both possible; neither would have been available a phase ago.
>
> **(b) `limit` was capping candidate depth as well as output size.** Asking for
> the top 3 fused only 3 candidates per branch, so `HTTPAdapter` returned a
> `HISTORY.md` section. Candidate depth is now always at least `candidate_k`,
> with truncation after fusion and promotion — which is also the shape Phase 4's
> reranker needs (20–50 candidates in, 5–10 out).

---

## Phase 4 — Reranking

- [x] **4.1** `RerankerProvider` + `CrossEncoderReranker` + `PassthroughReranker`. **Model changed to `bge-reranker-base`** — see the latency note below; the original pin is unaffordable.
- [x] **4.2** Wired into `hybrid_search.search()`: retrieve `candidate_k` → rerank → promote exact symbols → truncate to `top_k`. Truncation happens **last**, so no stage cuts a candidate before the next one can rescue it.
- [x] **4.3** `reranker_enabled` flag + `scripts/rerank_benchmark.py` (A/B on a fixed query set) + per-stage timings via the `timings` argument on `search()`

**DoD:** measurable precision gain on a fixed query set · latency recorded for the Phase 9 ablation. — **investigated 2026-08-29; the gain was not there. Shipped disabled.**

> **The measurement.** 15 hand-verified questions over `psf/requests`
> (`scripts/rerank_benchmark.py`); every expected symbol was confirmed to exist at
> the indexed commit before being written down.
>
> | config | Hit@1 | Recall@8 | MRR | median latency |
> |---|---|---|---|---|
> | reranking off (hybrid only) | 6/15 | **14/15** | 0.532 | **79ms** |
> | `bge-reranker-base` @256 | 6/15 | 12/15 | 0.519 | 5,127ms |
> | `bge-reranker-base` @512 | 6/15 | 13/15 | **0.558** | 7,097ms |
>
> **Hit@1 never moves. Recall@8 drops.** MRR's +0.025 at 512 is roughly two
> candidates gaining one rank — within noise at n=15. The cost is the only
> unambiguous number: **~90×**. So the stage ships built, tested and switchable,
> with `reranker_enabled = False`.
>
> Read the negative result narrowly. It measured reranking of candidates that
> hybrid retrieval had **already ranked well** — Recall@8 was 14/15 before the
> reranker touched anything, so there was very little left to win.

> **Latency is why the model changed.** Measured over 40 real chunks on this CPU
> (the GPU is reserved for Ollama, so reranking is CPU-bound):
> `bge-reranker-v2-m3` **22.4s** at 512 tokens / 13.7s at 256;
> `bge-reranker-base` 5.9s / 3.7s. CLAUDE.md anticipated this fallback for VRAM
> pressure; the real constraint turned out to be CPU time, same conclusion.
> Truncating to 256 tokens to buy speed measurably *hurt* ranking (MRR 0.519 vs
> 0.558) — a reminder that the cheap knob is not free.

> **Two things this leaves for later phases.**
> **(a)** Nothing in the test suite loads the real cross-encoder — by design, an
> autouse fixture prevents it, or a stray flag would pull 2 GB into a test run.
> The wiring is covered by a `FakeReranker`; the *model-loading* path is exercised
> only by `scripts/rerank_benchmark.py`. Run it before trusting this stage again.
> **(b)** `get_reranker()` is `lru_cache`d, so `RERANKER_ENABLED` is read once per
> process and needs a restart to take effect.

---

## Phase 5 — Code graph

*Docker Desktop gets installed here. Everything before this point ran without it.*

**▶ IN PROGRESS.** 5.0 done, 5.1 half done — see the resume note at the end of this phase.

- [x] **5.0** *(added during Phase 5 — not in the original plan)* **Surface the parse result.** Ingestion was parsing every file and discarding the `ParseResult`, which is exactly the symbols and imports the graph needs; a second pass would have doubled the parse cost of every ingest. `chunk_and_parse()` and `chunk_file_and_parse()` in `chunking/code_chunker.py` now return `(chunks, ParseResult | None)`. `chunk_text`/`chunk_file` keep their old signatures, so nothing else changed. A file with no symbols still returns its parse — it can carry imports, which are IMPORTS edges.
- [ ] **5.1** `GraphStore` interface + `SqliteGraphStore` (nodes/edges tables, recursive CTEs)
  - [x] `GraphNode` / `GraphEdge` tables in `database/models.py`. Deterministic node ids (repository + path + qualified symbol) so re-ingesting rewrites rather than duplicates, the same property chunk ids have. **`confidence` is a required column** — cross-file CALLS are heuristics, and adding that field later would mean a migration plus a full re-ingest.
  - [ ] `graph/base.py` — the ABC. Mirror `retrieval/base.py`: `repository_id` keyword-only and required on every read, so a cross-repository leak cannot be written by accident.
  - [ ] `graph/sqlite_store.py` — recursive CTEs, bounded by `graph_max_depth` / `graph_max_nodes` (both already in `config.py`).
- [ ] **5.2** `graph/relationship_extractor.py` — CONTAINS / DEFINES / IMPORTS straight from the parse tree (high confidence)
- [ ] **5.3** **Cross-file CALLS resolution** — import-aware heuristic, `confidence` value stored on every edge, algorithm documented in-file. **This is the hardest part of the project:** tree-sitter gives per-file syntax only and cannot tell you which `authenticate_user` a call refers to. Expect to iterate.
- [ ] **5.4** TESTS edges via naming + import heuristics (`test_login` → `login`)
- [ ] **5.5** `graph/graph_search.py` — callers (incoming CALLS), callees, neighbors, bounded traversal (`max_depth`, `max_nodes`)
- [ ] **5.6** `GET /{id}/graph`, `GET /{id}/symbols/{symbol}`
- [ ] **5.7** Install Docker Desktop → `docker-compose.yml` with Neo4j → `Neo4jGraphStore` behind the same interface. **Swapping graph stores with zero call-site changes is the proof the abstraction was real.**

**DoD:** *"what calls X"* is answerable from the graph alone · every edge carries a confidence value.

> **Resume here.** Next action: `graph/base.py`, the `GraphStore` ABC. The tables
> exist; nothing reads or writes them yet.
>
> **The one thing to know before starting 5.3.** The `.scm` queries capture
> imports, classes, functions and methods — **no call expressions at all**. So
> CALLS resolution is two jobs, not one: first add call capture to
> `queries/python.scm` and `queries/typescript.scm` and surface it on
> `ParseResult` (`tree_sitter_parser.py`), then resolve those call sites
> import-aware. Budget for the first half; it is invisible in the step as written.
>
> **What is already available and should not be rebuilt:** `Symbol.parent` gives
> CONTAINS for free, `ImportRef.module` gives IMPORTS, and
> `symbol_extractor.is_test_path()` plus the `test` chunk type feed the TESTS
> edges. `tiny_repo`'s call graph is already asserted by
> `test_fixtures.py::test_cross_file_call_edges_are_present`, so the fixture is
> ready to test against: `login` → `authenticate_user` → `verify_password`.

---

## Phase 6 — Graph-enhanced RAG

*Where the graph starts paying for itself.*

- [ ] **6.1** `query_analyzer.py` — rule-based intent classification across the 10 intents (spec §15) + symbol/entity extraction
- [ ] **6.2** Intent-driven expansion policy — `code_flow` → outgoing CALLS · `impact_analysis` → incoming CALLS + TESTS · `dependency_analysis` → IMPORTS/USES
- [ ] **6.3** Graph expansion feeding the context builder — `max_depth=2`, `max_nodes=20`
  - **Re-evaluate the reranker here.** Phase 4 shipped it disabled because it added nothing to candidates hybrid retrieval had already ranked well. Graph-expanded nodes are the opposite case: they are reached by walking edges, so they arrive with **no retrieval score at all** and there is nothing to sort them against the retrieved set. A cross-encoder scores each candidate against the question directly, which is exactly the missing tool. Different input, different job — measure it rather than inheriting Phase 4's verdict. The flag, the provider and the benchmark are already there.
- [ ] **6.4** **Context budget enforcement** — token counting and an explicit truncation strategy
- [ ] **6.5** Relationships section rendered into the prompt (spec §20 format)

**DoD:** *"Trace the login flow"* yields a multi-hop answer citing functions that vector search alone would have missed.

---

## Phase 7 — Citations

- [ ] **7.1** `citations/citation_service.py` — source ID → chunk mapping, merge overlapping ranges
- [ ] **7.2** Prompt enforces `[Source N]` markers; parse them back out; **drop any ID the LLM invented**
- [ ] **7.3** Response schema: file, start_line, end_line, symbol, commit_hash
- [ ] **7.4** `GET /{id}/files`, `GET /{id}/files/{path}` — path-traversal-safe, for the code viewer
- [ ] **7.5** Tests — every citation resolves to a real chunk with a valid line range

**DoD:** no fabricated file paths survive · every citation resolves to real source.

---

## Phase 8 — Professional UI

- [ ] **8.1** Three-pane layout (spec §24)
- [ ] **8.2** Repository dashboard with stats (spec §25)
- [ ] **8.3** File tree
- [ ] **8.4** Code viewer — line numbers, syntax highlighting (Shiki), citation-range highlight, scroll-to
- [ ] **8.5** Clickable citations wired to the viewer
- [ ] **8.6** Ingestion progress UI
- [ ] **8.7** Architecture graph (React Flow) over `GET /{id}/graph`

**DoD:** clicking `auth/login.py:15-32` scrolls to and highlights exactly those lines.

---

## Phase 9 — Evaluation

*Do not judge the system by whether the UI works.*

- [ ] **9.1** Benchmark set — 20–30 questions pinned to one repo **at a fixed commit**, with expected files and symbols
- [ ] **9.2** Retrieval harness — Recall@K, Precision@K, MRR, NDCG
- [ ] **9.3** Generation metrics — citation correctness/completeness (automated); faithfulness via local LLM-as-judge; answer correctness by rubric
- [ ] **9.4** System metrics — per-stage latency, token usage
- [ ] **9.5** **Ablation table: vector-only → +hybrid → +rerank → +graph.** This is the headline result for a report or portfolio — it turns "I built a RAG system" into "here is what each component was worth."

**DoD:** `python -m eval.run` prints the ablation table.

---

## Phase 10 — Hardening (post-MVP)

- [ ] **10.1** Full `docker-compose.yml`; migrate SQLite → Postgres, `SqliteGraphStore` → `Neo4jGraphStore`
- [ ] **10.2** Redis + RQ workers **inside Docker** (they rely on `fork` and won't run natively on Windows)
- [ ] **10.3** Incremental indexing via git diff (spec §33)
- [ ] **10.4** Error-handling matrix (spec §34)
- [ ] **10.5** README + architecture docs

---

## Progress log

Append a line per completed phase — date, what shipped, anything that surprised you.

| Date | Phase | Notes |
|---|---|---|
| 2026-08-27 | **0 — Foundations** | 37 tests green, spike 7/7. Two surprises: the jina code-embedding model is incompatible with transformers 5.x (swapped to `bge-base-en-v1.5`), and Ollama's cold start costs ~37s. Good news: embedded Qdrant does full hybrid search, so Phase 3 loses its main risk. |
| 2026-08-29 | **1 — Basic RAG** | Complete, 11/11. 231 tests in 2.8s. Verified end to end on `psf/requests`: 63 files → 521 chunks in 120s, answers cite real files with valid line ranges. Two things worth carrying forward. **(a)** An answer was confidently wrong because a naive chunk straddled a function boundary — the model read it correctly and the chunk lied. That is the case Phase 2 must fix and the strongest entry for the Phase 9 ablation. **(b)** Dense-only retrieval ranked `login.py` above `jwt_utils.py` for "where is the JWT token created", and put `HISTORY.md` in 4 of 8 sources — the exact weakness Phases 3 and 4 address. Audit the same day found no logic defects but ten scaffolding gaps, now tracked as the Housekeeping backlog above. |
| 2026-08-29 | **2 — Code-aware parsing** | Complete, 7/7. 317 tests in 2.8s (85 new). The `allow_redirects` failure that justified this phase is fixed and pinned as a regression test. `psf/requests` now yields 991 semantic chunks from 63 files, 89% carrying a real symbol. Biggest surprise by far: **`tree-sitter` 0.26.0 segfaults the interpreter** on a mid-sized real file — hours went into proving it was the library and not our code (it reproduces with a plain `Parser`/`Query`/`QueryCursor` script, and 0.25.2 is stable across repeated runs). Pinned `<0.26` with a guard test that was verified to actually fire. Also added `tests/fixtures/tiny_ts/` so both MVP languages have exact-line-number coverage, and left `naive_chunker` in place — it is still the fallback for unsupported languages, and `line_windows` is reused for oversized-symbol sub-splitting. |
| 2026-08-29 | **3 — Hybrid retrieval** | Complete, 6/6. 377 tests in ~3s (60 new). **The MVP is now 12 of 12.** Writing the BM25 tokenizer instead of pulling one in was the right call — off-the-shelf encoders stem English and destroy identifiers. Two things were only discovered by running the DoD against a real repository rather than the fixtures: BM25 ranks a *caller* above the *definition* (fixed with a symbol field boost plus an exact-symbol promotion), and `limit` was silently capping how many candidates fusion got to see. Both are now regression-tested. Worth noting for Phase 9: RRF discards score magnitude by construction, so when one branch is confidently wrong it can outvote a correct one — the `exact_symbol_priority` and `hybrid_enabled` switches exist so that effect can be measured rather than argued about. |

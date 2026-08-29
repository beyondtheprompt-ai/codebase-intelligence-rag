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
that. Cutting on function and class boundaries does — which is what Phase 2 exists for, and
why the architecture is shaped the way it is.

---

## Status

**Phases 0 and 1 complete — 18 of 67 steps (27%). MVP is 8 of 12** (spec §36).

The full pipeline works end to end today: clone → filter → chunk → embed → index → retrieve →
answer with citations, behind an HTTP API and a web UI. What is still naive is the chunking,
which Phase 2 replaces with tree-sitter parsing. Finishing Phase 3 completes the MVP.

Verified on [`psf/requests`](https://github.com/psf/requests): **63 files → 521 chunks in
120s**, answers citing real files with valid line ranges. **231 tests, ~3s.**

See [ROADMAP.md](ROADMAP.md) for the step-by-step plan, current position, and known gaps.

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

## How it works

```text
INGESTION   repo URL → clone → filter → language detection → parse (tree-sitter)
            → semantic chunks → embeddings → Qdrant (dense + sparse)
            → relationship extraction → code graph

QUERY       question → intent analysis → hybrid retrieval (dense + sparse)
            → fusion → rerank → graph expansion → context builder
            → LLM → answer + file:line citations
```

Two ideas carry most of the weight:

- **Parse, don't split.** Functions, classes and methods are the unit of retrieval — never a
  fixed number of lines.
- **The LLM is not the search engine.** Retrieval and the graph find the evidence; the model
  only explains what it was handed, and any citation it invents is discarded before display.

## Stack

| | |
|---|---|
| Backend | Python 3.12 · FastAPI · SQLAlchemy |
| Frontend | Next.js 15 · React 19 · TypeScript · Tailwind 4 |
| Parsing | tree-sitter |
| Vector DB | Qdrant — embedded (no server) through Phase 4 |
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
  generation/   LLMProvider, prompts    chunking/   CodeChunk contract
  parsing/      tree-sitter (Phase 2)   graph/      code graph (Phase 5)
backend/tests/  231 tests + a deterministic fixture repository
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

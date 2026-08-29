---
name: provider-adapter
description: The recipe for adding or changing a provider behind one of this project's interfaces — EmbeddingProvider, LLMProvider, VectorStore, CodeParser, and the not-yet-built RerankerProvider (Phase 4) and GraphStore (Phase 5). Use when adding a reranker, a graph store, a second embedding or LLM backend, swapping Qdrant, or any time you are about to import a provider SDK. Covers "add a reranker", "wire up Neo4j", "support another model".
---

# Adding a provider adapter

The same shape is repeated identically four times already. Copy it exactly — the consistency is what
lets a subsystem be swapped without touching call sites, which is the whole claim this architecture
makes.

| Interface | Contract | Implementation | Factory |
|---|---|---|---|
| `EmbeddingProvider` | `app/embeddings/base.py` | `sentence_transformer.py` | `get_embedding_provider()` |
| `LLMProvider` | `app/generation/base.py` | `ollama_provider.py` | `get_llm_provider()` |
| `VectorStore` | `app/retrieval/base.py` | `qdrant_store.py` | `get_vector_store()` |
| `CodeParser` | `app/parsing/parser.py` | `tree_sitter_parser.py` | `get_parser()` |
| `RerankerProvider` | *Phase 4 — does not exist yet* | | |
| `GraphStore` | *Phase 5 — does not exist yet* | | |

## The seven parts

### 1. Contract in `base.py`

`ABC` + `@abstractmethod`. Identity is exposed as `@property @abstractmethod`; the docstring says
what depends on it. Optional lifecycle gets a **concrete no-op default** so implementations are not
forced to write it:

```python
class EmbeddingProvider(ABC):
    """Turns text into vectors for indexing and search."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Recorded on the vector collection. Changing it is a re-embed migration."""

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Embed a search query, applying any query-side instruction prefix."""

    def warm(self) -> None:
        """Load the model ahead of first use. Optional; default does nothing."""
        return None
```

Anything with load cost gets `warm()`; `app/main.py` calls it on a startup daemon thread.
The parsing package names its contract file `parser.py` rather than `base.py` — the one deviation.

### 2. `repository_id` is required and keyword-only on every read

This is how CLAUDE.md rule 2 is enforced *structurally* rather than by discipline —
`app/retrieval/base.py:84-92`:

```python
    @abstractmethod
    def search(
        self,
        query_vector: list[float],
        *,
        repository_id: str,          # required, keyword-only — cannot be forgotten
        limit: int | None = None,
    ) -> list[SearchResult]: ...
```

It is not possible to call `search()` without naming a repository, so a cross-repository leak has to
be a deliberate act rather than a forgotten filter. **`GraphStore` and any lexical interface must
copy this exactly** — no default value, always after the `*`.

Every store also owns a `delete_repository()`, because it participates in the DELETE cascade.

### 3. A package-local exception

Subclasses `RuntimeError`, and the docstring says *why it is raised loudly instead of tolerated*.
Existing: `LLMError`, `ParseError`, `DimensionMismatchError`, `CollectionMismatchError`.

The distinction that matters: input problems degrade (log and continue, CLAUDE.md rule 5), **our own
misconfiguration raises**. A broken `.scm` query raises `ParseError`; a syntactically broken source
file does not.

### 4. Config-overridable `__init__`

Every setting is an optional constructor argument falling back to module-level `settings`. This is
what lets tests construct an instance without touching global config:

```python
self._model_name = model_name or settings.embedding_model
self._query_prefix = (
    settings.embedding_query_prefix if query_prefix is None else query_prefix
)
```

Use `or` for values where falsy is meaningless; use `X if y is None else y` wherever `0`, `""` or
`False` is a legitimate value. Getting this backwards silently ignores a caller's `0`.

New settings go in `app/config.py` as flat `<subsystem>_<attribute>` fields under a
`# ---- Section ----` banner, with a comment explaining any non-obvious default, and a feature flag
defaulting off: `reranker_enabled: bool = False  # flipped on in Phase 4`.

### 5. An `@lru_cache` factory — and no registry

There is **no registry, no dispatch table, no `PROVIDER_MAP`**. Config parametrizes the
implementation; it does not choose it. One factory at the bottom of the impl module:

```python
@lru_cache
def get_vector_store() -> VectorStore:
    """Shared store instance. Import this rather than constructing directly."""
    return QdrantVectorStore()
```

The return type is annotated as the **ABC**, never the concrete class — 4 of 4 do this. If a second
implementation is ever genuinely needed, add the branch here; do not build a plugin system for it.

### 6. SDK isolation, and empty `__init__.py`

The adapter's module docstring states it: *"Nothing outside app/retrieval may import a vector
database SDK."* If you find yourself importing `qdrant_client`, `ollama`, `sentence_transformers` or
`neo4j` outside its adapter, stop.

**All 8 package `__init__.py` files are empty — no re-exports.** Callers deep-import
(`from app.retrieval.qdrant_store import get_vector_store`). Adding a re-export breaks the
`monkeypatch.setattr(module, "get_vector_store", ...)` pattern the whole API test suite depends on.

### 7. A `Fake*` in `conftest.py`, and call the factory *inside* handlers

Ship a fake subclassing the ABC in the same step (see the `test-authoring` skill). And never hoist a
provider to module scope or a `Depends` — handlers call `get_x()` in the function body:

```python
def ask(...):
    llm = get_llm_provider()          # inside the handler, every time
    results = get_vector_store().search(..., repository_id=repository_id)
```

`@lru_cache` already makes this cheap. Hoisting it breaks every API test.

## Skeletons for the two that don't exist yet

**`RerankerProvider`** (Phase 4, `app/retrieval/reranker.py`) — scores `(query, passage)` pairs and
reorders. Takes 20–50 candidates, returns top 5–10. Needs `warm()` (a cross-encoder has load cost),
`model_name`, and a `rerank(query, results) -> list[SearchResult]` that preserves payloads so
citations survive. Respect the VRAM budget: do not hold the LLM and the reranker on GPU at once —
`reranker_device` defaults to CPU.

**`GraphStore`** (Phase 5, `app/graph/base.py`) — the abstraction whose whole point is that SQLite
edge tables get swapped for Neo4j at step 5.7 with zero call-site changes. Every read takes
`*, repository_id: str`. Edges carry a `confidence` property, because cross-file `CALLS` edges are
import-aware heuristics, not compiler resolution (CLAUDE.md review-rule 1). Must implement
`delete_repository()` and be added to `purge_repository()` in the pipeline — see `ingestion-stage`.

## Checklist

- [ ] Contract in `base.py`, `ABC` + `@abstractmethod`, no-op default for optional lifecycle
- [ ] `*, repository_id: str` required on every read; `delete_repository()` present
- [ ] Package exception subclassing `RuntimeError`, docstring says why it is loud
- [ ] `__init__` overrides fall back to `settings`; `is None` where falsy is legal
- [ ] `@lru_cache` factory returning the ABC type; no registry
- [ ] SDK-isolation docstring; `__init__.py` still empty
- [ ] `Fake*` in `conftest.py`; factory called inside handlers
- [ ] Added to `purge_repository()` if it stores anything
- [ ] `ruff check app tests scripts` clean; suite still ~3 s

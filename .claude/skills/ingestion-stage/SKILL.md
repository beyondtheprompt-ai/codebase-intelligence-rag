---
name: ingestion-stage
description: How to add or change a stage in the ingestion pipeline — progress checkpoints, status transitions, the per-file resilience pattern, the re-ingest and DELETE cascade obligations. Use when adding graph building (Phase 5), incremental indexing (Phase 10), a new processing step, or when changing how ingestion reports progress or handles failures. Covers "add a pipeline stage", "wire the graph builder in", "ingestion is failing".
---

# Adding an ingestion stage

Everything happens in [`app/ingestion/pipeline.py`](../../../backend/app/ingestion/pipeline.py).
Current stages, each a `# -- name ----` block: ensure collection → clone → discover → chunk (after
clearing the previous index) → embed + index → persist bookkeeping → done.

## The six things a new stage must touch

**1. A progress checkpoint, and a rebalance.** Bands are named module constants, sized by
wall-clock share rather than by step count:

```python
#: Progress checkpoints. Embedding owns the widest band because it dominates
#: wall-clock time and is the phase a user actually watches.
_P_CLONED = 15
_P_DISCOVERED = 25
_P_CHUNKED = 40
_P_EMBEDDED = 80
_P_INDEXED = 95
```

Adding a stage means *rebalancing*, not appending — a bar that sits at 95% through the longest step
is a lie. Progress must never run backwards.

**2. An `IngestionStatus` member.** In `app/database/models.py`. `GRAPHING` is already reserved for
Phase 5. Statuses are `enum.StrEnum` stored as plain `String(32)` columns and always written as
`.value`.

**3. A `# -- stage ----` block with `_touch()` either side.** One helper writes and commits every
transition, because the UI polls that row while the run is in flight:

```python
def _touch(session, job, repository, *, status=None, progress=None, step=None) -> None:
    """Persist progress immediately - the UI polls this row while we work."""
```

Job and repository status move **together**. `current_step` is a short human sentence, not a
constant — `"Cloning repository"`, `"{n} files to index"`, `"Embedded {done}/{total} chunks"`.

**4. Per-item resilience.** CLAUDE.md rule 5: one file's failure never aborts the run. The canonical
form — count it, log it, continue:

```python
for discovered in discovery.files:
    try:
        ...
        job.files_processed += 1
    except Exception:  # noqa: BLE001 - one bad file must not stop the run
        job.files_failed += 1
        logger.exception("Chunking failed for %s", discovered.path)
```

The `# noqa: BLE001 - <justification>` comment is required; ruff will flag a bare `except Exception`
without it, and the justification is the point. Never `raise` from inside a per-item loop.

Distinguish the two failure classes: *input* problems degrade (a broken source file), *our own*
misconfiguration raises (a malformed tree-sitter query raises `ParseError`).

**5. Counters, if the stage can partially fail.** A `*_failed` column on `IngestionJob` plus the
matching field on `IngestionJobOut` in `app/schemas.py`, so the UI can show it.

**6. Both cleanup paths. This is the one that gets forgotten.**

- `_clear_previous_index()` — runs before writing, so **re-ingestion replaces rather than
  duplicates**. A new store that is written but not cleared silently doubles on every re-index.
- `purge_repository()` — the DELETE cascade. CLAUDE.md review-rule 5: `DELETE /repositories/{id}`
  must remove the clone on disk, Qdrant points, graph nodes/edges, and database rows. **Missing any
  one of these is a bug**, and it is invisible until storage fills or a deleted repo's chunks
  surface in another answer.

## Invariants that hold for the whole run

- **The pipeline owns its own session.** `SessionLocal()` at the top, `session.close()` in a
  `finally` — `BackgroundTasks` runs this outside the request lifecycle, so the request-scoped
  session is already gone. Never accept a session parameter here.
- **Providers are injectable with factory fallback**, which is how tests avoid real models:
  ```python
  def run_ingestion(repository_id, job_id, *, embedder=None, store=None) -> None:
      embedder = embedder or get_embedding_provider()
      store = store or get_vector_store()
  ```
  A new stage's dependency follows the same shape.
- **Run-level failure writes the message to both rows** (`repository.error_message` and
  `job.error_message`), sets `finished_at`, and rolls back first. The message is
  `f"{type(exc).__name__}: {exc}"` — the class name matters when the message is empty.
- **Batching:** `_EMBED_BATCH = 64`. Anything that calls a model or a store loops in batches and
  `_touch`es progress between them, so a long stage still moves the bar.
- **Limits are enforced, not assumed** (CLAUDE.md rule 4): repo size, file size, file count,
  ingestion time. Hitting a cap is a `logger.warning` and a truncated run, not a crash.
- **Repository content is untrusted.** Never execute it — no package scripts, no build steps, no
  binaries. Parsing and reading only.

## Ordering

Stages that produce input for another must precede it, but **each stage commits its own progress**,
so a run that dies mid-way leaves a truthful row rather than a half-written one. Prefer making a
stage idempotent over making it transactional; re-running ingestion is the recovery path.

## Checklist

- [ ] `_P_*` constant added and the whole band rebalanced
- [ ] `IngestionStatus` member exists and is written via `.value`
- [ ] `_touch()` before and after, with a human-readable `current_step`
- [ ] Per-item `try` / `except Exception:  # noqa: BLE001 - <why>` with a counter, never a raise
- [ ] New counter surfaced on `IngestionJob` **and** `IngestionJobOut`
- [ ] `_clear_previous_index()` handles the new store — re-ingest replaces, not duplicates
- [ ] `purge_repository()` handles it too — the DELETE cascade is complete
- [ ] Dependencies injectable with factory fallback
- [ ] A test that re-ingests twice and asserts the count did not double
- [ ] A test that a failing item increments `*_failed` and the run still completes

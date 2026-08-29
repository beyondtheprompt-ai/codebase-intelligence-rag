---
name: retrieval-eval
description: How to measure retrieval and generation quality in this project — the benchmark record shape, Recall@K/Precision@K/MRR/NDCG, faithfulness and citation metrics, and the ablation table each phase contributes a row to. Use when a phase DoD makes a claim about ranking or precision (Phases 3, 4, 6), when comparing two retrieval configurations, and when building the Phase 9 harness. Covers "did this improve retrieval", "measure precision", "build the eval set", "prove the reranker helps".
---

# Measuring retrieval

**Do not judge this system by whether the UI works.** The spec says so (§32), and the next three
phase gates are claims that can only be settled with numbers:

| Phase | DoD | What it demands |
|---|---|---|
| 3 — Hybrid | *"Where is `X` implemented?" ranks the definition first · conceptual queries still return sensible results* | rank position on a fixed query set, and a no-regression check |
| 4 — Reranking | *measurable precision gain on a fixed query set · latency recorded for the ablation* | before/after Precision@K **and** latency |
| 6 — Graph | *"Trace the login flow" yields a multi-hop answer citing functions vector search alone would have missed* | recall of symbols dense retrieval provably missed |

None of these is checkable by reading code. Build the query set once, early, and each phase gets
cheaper to justify rather than more expensive.

## The benchmark record

Per spec §32:

```text
question · expected_files · expected_symbols · expected_answer
```

Two corpora, both already in the repo:

- **`backend/tests/fixtures/tiny_repo/`** — exact answers are knowable because the fixture is
  hand-built. Its README documents the intended call graph
  (`login → authenticate_user → UserRepository.get_user / verify_password → generate_token`).
  Good for precision cases with a single unambiguous right answer.
- **[`psf/requests`](https://github.com/psf/requests) pinned at the indexed commit** — realistic
  scale. **Pin the commit in the benchmark file**: expected line numbers are meaningless against a
  moving target, and citations correspond to the indexed commit (CLAUDE.md rule 3).

### Seed rows that already exist

Three findings are recorded in the ROADMAP progress log and cost real time. They are the first rows,
because their expected answers are already known:

1. **`allow_redirects`** — *"Does `requests.post` follow redirects by default?"* The naive chunk
   spliced the tail of `head()` onto `post()`'s signature and the model answered confidently wrong.
   Expected: `head()` sets it `False`, the others do not. Already pinned as
   `test_allow_redirects_never_leaks_out_of_head`; as a benchmark row it measures whether retrieval
   surfaces the *right* chunk, which the unit test does not.
2. **JWT creation** — *"Where is the JWT token created?"* Dense-only ranked `login.py` above
   `jwt_utils.py`. Expected symbol: `generate_token`. This is the Phase 3 case.
3. **Documentation noise** — the same query put `HISTORY.md` in 4 of 8 sources. Expected: source
   files, not changelogs. Measures precision, and is the clearest reranking case.

## Metrics

**Retrieval** — over the candidate list, before generation:

- **Recall@K** — fraction of `expected_files`/`expected_symbols` present in the top K. The headline
  number for Phases 3 and 6.
- **Precision@K** — fraction of the top K that is relevant. The headline number for Phase 4.
- **MRR** — 1/rank of the first correct hit. This is the one that captures *"ranks the definition
  first"*, so it is Phase 3's DoD metric.
- **NDCG** — rank-weighted, for when several sources are relevant but unequally so.

Report at **K = 5 and K = 10** (the post-rerank window) and at the pre-rerank candidate size (20–50),
so a reranking gain is separable from a retrieval gain.

**Generation:**

- **Correctness** — does the answer match `expected_answer`?
- **Faithfulness** — is every claim supported by the retrieved context, or did the model fill gaps
  from its own weights? The `allow_redirects` case was retrieved-and-read correctly; the *chunk*
  lied. Faithfulness and correctness can disagree, and the disagreement is informative.
- **Citation correctness** — does each citation resolve to real source at the indexed commit, and
  does the cited range actually contain the claim? (`/ingest-check` covers the resolve half.)
- **Citation completeness** — does every evidence-backed claim carry one?

**System:** latency per stage (retrieve / rerank / graph / generate), token usage per answer.
Phase 4's DoD explicitly requires latency to be recorded, so instrument when the reranker lands, not
at Phase 9 — there is no per-stage timing in the codebase today.

## The ablation table

The deliverable Phase 9 owes, and the strongest single artifact this project can produce:

| Configuration | Recall@10 | Precision@5 | MRR | Faithfulness | p50 latency |
|---|---|---|---|---|---|
| Dense only (Phase 1) | | | | | |
| + sparse / hybrid (Phase 3) | | | | | |
| + reranking (Phase 4) | | | | | |
| + graph expansion (Phase 6) | | | | | |

**Each phase fills its own row as it lands.** Reconstructing the earlier rows at Phase 9 means
re-indexing under old configurations — expensive, and easy to get subtly wrong. Filling a row costs
one run at the moment the code is already in front of you.

## Running it

Keep the harness offline and deterministic where possible: retrieval metrics need no LLM, so they
run fast and can gate a phase on their own. Generation metrics cost an Ollama call per question —
run those deliberately, not on every change.

Design notes for when this becomes `backend/eval/` (Phase 9, `python -m eval.run` prints the table):

- Benchmark data as a plain file (JSON/YAML) under `backend/eval/`, not in code, so rows can be added
  without touching logic.
- Reuse `VectorStore.search()` directly — do **not** go through the chat endpoint for retrieval
  metrics; you want the ranked candidates, not the answer.
- Scope by `repository_id` like everything else.
- Configurations are switched by `settings` overrides, which is exactly why providers take config
  overrides in `__init__` (see `provider-adapter`).
- Print the table; also write it to a file so a row survives to Phase 9.

## Reporting a result

Give the numbers with the configuration and the corpus, and **state what regressed**. A retrieval
change that lifts Recall@10 while dropping MRR has made the system worse at *"where is X"* and better
at browsing — say that, rather than reporting the flattering number alone. If a phase's DoD metric
did not move, the phase is not done.

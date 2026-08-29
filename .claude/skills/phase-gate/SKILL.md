---
name: phase-gate
description: The ritual for closing out a roadmap phase or step — run the health checks, verify the DoD line by line, rewrite the completed steps into evidence prose, sync the status in CLAUDE.md and ROADMAP.md, append to the progress log, and commit with the right message shape. Use when finishing a phase or a numbered step, when asked "is phase N done", and before starting the next phase. Covers "close out phase 3", "update the roadmap", "am I done".
---

# Closing a phase

The DoD is a **hard gate**: do not start phase N+1 until phase N's DoD passes. Half-finished phases
compound. This skill is the checklist that makes the gate real.

## 1. Run the health checks

All four, from the repo root. These are the whole health check — re-run them rather than trusting
what any document claims.

```bash
cd backend && .venv\Scripts\python.exe -m pytest tests          # expect: all passed, ~3s
.venv\Scripts\python.exe -m ruff check app tests scripts        # expect: All checks passed
.venv\Scripts\python.exe scripts\spike_environment.py           # expect: 7/7
cd ../frontend && npx tsc --noEmit                              # expect: silent
npm run build                                                   # expect: passes
```

Stop the API server first if it is running — embedded Qdrant locks `data/qdrant` to one process.

**Record the real numbers.** Test count and wall-clock time go into the docs; a number you did not
just observe is a number that is already wrong.

## 2. Verify the DoD literally

Find the phase's `**DoD:**` line in [ROADMAP.md](../../../ROADMAP.md) and check each clause
separately — they are separated by ` · ` and each is an *observable behaviour*, not a code review.
Phase 3's, for example, is a claim about ranking: *"Where is `X` implemented?" ranks the definition
first · conceptual queries still return sensible results.* You cannot verify that by reading code —
run it. For retrieval and generation phases, use the `retrieval-eval` skill; for citations, use
`/ingest-check`.

If a clause does not pass, the phase is not done. Say so plainly and name the clause.

## 3. Rewrite the completed steps

A finished step is not just ticked — it is **rewritten in place into dense prose** with links to the
files it created and a bolded evidence sentence. This is what makes the ROADMAP a build log rather
than a wish list. The shape:

```markdown
- [x] **1.6** [`retrieval/base.py`](backend/app/retrieval/base.py) (`VectorStore` ABC +
  `SearchResult`) + [`qdrant_store.py`](backend/app/retrieval/qdrant_store.py) — embedded
  `QdrantClient(path=...)`, `repository_id` a **required keyword-only argument** on every read, so a
  cross-repo leak has to be deliberate rather than a forgotten filter. **Verified: two repositories
  indexed side by side, zero leakage in either direction.**
```

Rules for the evidence sentence: it begins **Verified:** or **Measured:**, and it **carries a real
number** — `63 files → 521 chunks in 120s`, `7.7s cold load, then 1.2s`, `317 tests in 2.8s`.
A claim without a number is not evidence.

Other states: `- [~]` for partially done (say what remains and why), and `~~strikethrough~~` with the
reason for a step retired rather than built.

## 4. Sync the four places status lives

They drift independently. Check all four, every time:

| Where | What to update |
|---|---|
| [CLAUDE.md](../../../CLAUDE.md) "Current status" | the "You are here" line, step count and %, next action, MVP count |
| [CLAUDE.md](../../../CLAUDE.md) phase table | the phase's Status cell — mark done, mark the next one ▶ current |
| [ROADMAP.md](../../../ROADMAP.md) header | "Current position", "Next action", and the new `**DoD: MET.**` paragraph |
| [ROADMAP.md](../../../ROADMAP.md) health table | the **expected test count**, if it changed |

Also update the `pytest` comment in CLAUDE.md's Commands block if the count moved.

**A met DoD is rewritten**, not deleted: `**DoD: MET.**` followed by the evidence, e.g.
*"Paste a GitHub URL → watch progress reach 100% → ask a question → receive an answer carrying
`file:line` citations that resolve to real source."*

Recount rather than incrementing — the 2026-08-29 audit found the step count wrong because Phase 0's
six steps had been omitted, and the MVP overclaimed at 12 of 12 when it was 8.

## 5. Append to the progress log

One row per completed phase in the ROADMAP's `## Progress log` table: date, phase, and **what
surprised you**. This is the highest-value part of the ritual and the easiest to skip. The existing
rows record the jina/transformers incompatibility, the Ollama cold start, the `allow_redirects`
chunk-boundary failure, and `tree-sitter` 0.26.0 segfaulting the interpreter — each cost real hours
and each is now a thing nobody has to rediscover.

Write failures as well as successes, labelled **(a)** / **(b)** when there are several.

## 6. Commit

One commit per step. Subject is `phase-N.M: short description` (or `docs:` / `chore:` for
non-step work). Body is **multi-paragraph prose explaining why**, not bullet lists. End with the
`Co-Authored-By:` trailer.

If several steps landed together, name the range: `phase-2.4-2.7: semantic chunking replaces line
windows`.

## Report format

State the outcome plainly:

- each DoD clause, met or not, with the evidence
- the four health-check results with real numbers
- every document you changed
- anything you found drifted

If the phase is not done, say which clause failed and stop — do not update the status docs to say a
phase passed when it did not. If tests fail, show the output.

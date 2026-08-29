---
description: Verify a roadmap phase against its DoD, run the health checks, and sync the status docs
argument-hint: "[phase number, e.g. 3]"
---

Close out or verify phase **$1** of this project.

Follow the `phase-gate` skill exactly. In short:

1. Run all health checks and record the **real** numbers — test count, wall-clock, ruff result,
   spike score, frontend type-check and build. Stop the API server first if it is running; embedded
   Qdrant locks `data/qdrant` to one process.
2. Find phase $1's `**DoD:**` line in @ROADMAP.md and verify each ` · `-separated clause
   *separately*. They are observable behaviours, not code review — for ranking or precision claims
   use the `retrieval-eval` skill, for citation claims use `/ingest-check`.
3. Report each clause as met or not met, with its evidence.

If every clause is met, complete the ritual: rewrite the finished steps into evidence prose with
**Verified:** / **Measured:** sentences carrying real numbers, sync the four status locations
(@CLAUDE.md status block, @CLAUDE.md phase table, @ROADMAP.md header and DoD, @ROADMAP.md health
table), append a progress-log row naming what surprised you, and commit as `phase-$1.N: ...`.

If any clause is not met, **stop and say which one**. Do not update the status docs to claim a phase
passed when it did not.

Either way, report any drift you find between the documents and reality.

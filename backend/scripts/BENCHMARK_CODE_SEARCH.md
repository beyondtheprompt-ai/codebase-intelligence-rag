# Concordance vs. ordinary code search

This benchmark uses ten hand-scored code-reading questions over Concordance commit
`043b72f1d4eedc723e6012fa0f4dca2c1f225451`. Use a developer who has not read the
repository for a genuine onboarding test. Do not show them the answer key first.

## Automated evidence and latency

From a checkout containing the pinned commit, with Git and Python installed:

```sh
python backend/scripts/benchmark_code_search.py --output /tmp/concordance-baseline.json
```

This offline run uses case-insensitive, fixed-string, whole-word `git grep` over
application source at the pinned commit, with prewritten question keywords,
ranking matching lines by keyword count and taking the top 10. It reports whether
any returned line lies inside the hand-checked evidence. It does not answer the
questions or measure how long a person took.

To also test Concordance, start its backend and models normally, index
`https://github.com/chaitanya24111-alt/codebase-intelligence-rag`, and confirm the
repository status is `ready` and the indexed commit is the pinned commit. The
benchmark deliberately refuses a different indexed revision; it does not clone
or change the API's index. Use a local benchmark instance aligned to this commit
if GitHub's default branch has advanced. Find the repository ID at
`http://localhost:8000/repositories`, then run:

```sh
python backend/scripts/benchmark_code_search.py --repository-id YOUR_REPOSITORY_ID \
  --api-url http://localhost:8000 --output /tmp/concordance-comparison.json
```

This makes ten real `/chat` calls and stores answers, citations, model names,
response latency, and evidence checks. Each citation is checked against the
actual file, commit, and line bounds. Gold-range overlap is a useful signal,
**not** proof that the cited code supports the wording. An unreachable backend,
wrong revision, or failed query is reported rather than replaced with a fixture.
The baseline and API latencies measure different work; do not compare them as
a user speedup, or compare the two evidence signals as if they were identical.

## Paired human experiment

1. Start with the same commit and warmed index. Give the participant the ten
   questions listed under `trials[].question` but withhold all other JSON fields.
2. Have one participant use ordinary editor/terminal code search for odd-numbered
   questions and Concordance for even-numbered ones. On the next participant,
   reverse the assignment. Nobody answers the same question twice. Keep ordinary
   navigation available in both conditions so citations can be checked.
3. Start the clock when the question appears. Stop when the participant submits
   an answer plus exact file and lines, or after five minutes. Record tool,
   seconds, answer, citations, and whether they timed out.
4. Review against `expected_answer` and `expected_evidence` without seeing tool or
   elapsed time. Answer: 0 incorrect, 1 partly correct, 2 correct. Evidence:
   0 missing/incorrect, 1 some material claims supported, 2 all material claims
   supported. Equivalent evidence is allowed if it really supports the claim.
5. Report both tools' fully correct count, fully supported count, timeout count,
   and median time for cases with both scores of 2. Include participant count,
   assignment, and setup. If a tool has no fully correct/supported cases, omit
   its median; do not present a faster wrong answer as a win.

No live model run or human speedup is claimed by running the offline baseline.

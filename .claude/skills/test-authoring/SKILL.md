---
name: test-authoring
description: How tests are written in this repo — what a test module's docstring must say, the naming style, asserting exact line numbers, faking providers at the ABC boundary, and the TestClient rules. Use whenever adding or changing anything under backend/tests/, when a roadmap step needs its tests, and before deciding a step is done. Covers "write tests for this", "add a test", "why is this test structured this way".
---

# Writing tests here

Every roadmap step ships its tests. The suite is ~3 s and 317 tests, and it stays that way because
of the rules below. None of them are enforced by tooling — they are enforced by review, which is
why they are written down.

## The one idea

**A test module protects against a specific silent failure, and its docstring names that failure.**

Not "tests the chunker" — *what goes wrong, and why nobody would notice*. This is the most
distinctive convention in the repo and the one most worth copying. Real examples:

- `tests/test_vector_store.py` — *"CLAUDE.md rule 2 says every query is scoped by repository_id with
  no exceptions. That is the rule most likely to be violated silently — nothing crashes when one
  repository's chunks leak into another's answer, the answer is just quietly wrong about which
  codebase it is describing. So it is tested directly and from both directions."*
- `tests/test_generation.py` — *"a citation that does not resolve is worse than no citation, because
  it carries the authority of evidence while pointing nowhere."*
- `tests/test_parser.py` — *"a parser that finds the right symbol at the wrong offset produces
  confident, verifiable-looking nonsense. These tests therefore assert literal integers."*

If you cannot name the silent failure, you do not yet know what the test is for.

Phase 2 onward, prefix the docstring with the step: `"""Roadmap 2.7 - semantic chunking, boundaries
and metadata."""`

## Layout and naming

- **One test module per source module**, named for the thing, not the phase:
  `tests/test_vector_store.py` ↔ `app/retrieval/qdrant_store.py`. Flat — no `unit/` or `integration/`
  subdirectories, no test classes, just module-level `def test_*`.
- **Long, sentence-shaped names.** `test_search_never_returns_another_repositorys_chunks`,
  `test_decorators_are_inside_the_symbol_span`, `test_a_raising_parser_falls_back_instead_of_aborting`.
  A name that reads as a sentence is a name you can scan in a failure report.
- **Per-test docstrings state the consequence**, not the mechanism:
  `"""A chunk showing `def charge()` but hiding `@requires_auth` misleads."""`
- **Section banners** in longer files: `# -- Python ----`, `# -- TypeScript ----`,
  `# -- resilience (roadmap 2.6) ----`, `# -- oversized symbols (CLAUDE.md review rule 4) ----`.
- **Local helper functions above the tests**, not more fixtures — `spans(result)`, `kinds(result)`,
  `summarise(chunks)`, `parse_fixture(...)`. Fixtures are for shared *state*; helpers are for shared
  *reading*.

## Assert literal integers

Off-by-one line offsets are the designated silent bug of this system. So line ranges are asserted as
literal numbers against the deterministic fixtures — never computed, never approximated:

```python
assert spans(result) == {"login": (7, 12), "logout": (15, 17)}
```

This is why `backend/tests/fixtures/tiny_repo/` and `tiny_ts/` must never be reformatted: a stray
blank line is a breaking change *by design*. There is a hook that blocks edits to them; if you
genuinely need to change a fixture, change the asserted numbers in the same commit.

Prefer a round-trip assertion where one exists — that chunk content is exactly the source lines it
claims — over spot-checking individual values.

## Faking providers

The suite contains **zero `unittest.mock`**. Fakes subclass the real ABC, so they exercise the same
call paths and break when the interface changes:

- `FakeEmbedder(EmbeddingProvider)` — `conftest.py:73`. A *hashing* vectorizer, not random noise, so
  texts sharing words land near each other and ranking assertions mean something.
- `FakeLLM(LLMProvider)` — `conftest.py:107`. Scripted answer, records `prompts` and `systems`.

Any new provider interface ships its `Fake*` in `conftest.py` in the same step. Real models are
loaded in exactly one place in the whole project — `scripts/spike_environment.py` — which is what
lets the suite stay fast.

Existing fixtures: `tiny_repo`, `tiny_ts`, `db_session`, `fake_embedder`, `fake_llm`, `vector_store`.

## The two rules that bite

**1. Qdrant is real, its location is not.** Tests use a genuine `QdrantVectorStore` rooted at
`tmp_path` (`conftest.py:135-147`), never `data/qdrant` — the embedded store locks its directory to
one process and would fight the dev server. Always `close()` it in teardown; Windows holds file locks.

**2. `TestClient` is deliberately NOT a context manager** in `test_api.py`. Entering it runs the
lifespan, which touches the real data directory and starts loading real models on a background
thread. Providers are swapped by monkeypatching the module-level factories instead:

```python
for module in (chat_module, repositories_module):
    monkeypatch.setattr(module, "get_vector_store", lambda: store, raising=False)
    monkeypatch.setattr(module, "get_embedding_provider", lambda: fake_embedder, raising=False)
monkeypatch.setattr(chat_module, "get_llm_provider", lambda: fake_llm)
monkeypatch.setattr(repositories_module, "run_ingestion", lambda *a, **k: None, raising=False)
app.dependency_overrides[get_session] = lambda: session
```

This works only because handlers call `get_x()` *inside* the function body. If you ever hoist a
provider to module scope or a `Depends`, you break every API test — see the `provider-adapter` skill.

`tests/test_health.py` is the documented exception: it *does* use the context manager, because
creating the data directories is the thing it checks.

`db_session` uses `StaticPool` — without it, `sqlite:///:memory:` gives each connection its own
empty database, and FastAPI runs endpoints in a threadpool worker, so the request would not see the
tables.

## Markers and speed

**There are no custom markers**, no slow/integration split, no `skipif`. There is nothing slow to
separate, and keeping it that way is a design goal — a suite you avoid running is a suite that stops
protecting you. Only `@pytest.mark.parametrize` is used.

If you are about to add something slow, fake it at the ABC boundary instead.

## Regression tests are pinned to the incident

When a real failure is found, the test reproduces *that* failure with the real shape that caused it,
and the name says so: `test_allow_redirects_never_leaks_out_of_head` carries the actual `psf/requests`
code that produced a confidently wrong answer in step 1.9. A regression test that has been
generalised into a tidy abstract case no longer proves the bug is gone.

## Fixture contracts

`tiny_repo/` is guarded by `tests/test_fixtures.py`, which is what makes it a contract rather than
just some files: an exhaustive `EXPECTED_FILES` list, every valid `.py` must `compile()`, and
`broken.py` must *still raise* `SyntaxError`. Any new fixture repo gets the same guard file —
otherwise it can drift while tests assert exact line numbers against it.

## Checklist

- [ ] Module docstring names the silent failure, prefixed with the roadmap step
- [ ] Test names read as sentences; docstrings state consequences
- [ ] Line numbers asserted as literals
- [ ] New provider interface → a `Fake*` in `conftest.py`
- [ ] No `unittest.mock`, no real model loads, no `data/qdrant`
- [ ] New fixture repo → a guard file like `test_fixtures.py`
- [ ] `.venv\Scripts\python.exe -m pytest tests` still finishes in ~3 s

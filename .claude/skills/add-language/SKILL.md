---
name: add-language
description: The ordered touchpoints for adding tree-sitter support for a new language (Go, Java, Rust, C#, …) — the grammar wheel and its version pin, the .scm query conventions, grammar registration, the capture vocabulary, test-file patterns, a fixture repo, and the tests. Use whenever adding or debugging language support in backend/app/parsing/. Covers "add Go support", "why isn't this language parsed", "write a tree-sitter query".
---

# Adding a language

Python and TypeScript are done. JavaScript rides on the TypeScript grammar. Everything lives in
[`backend/app/parsing/`](../../../backend/app/parsing/).

## Step 1 — fix `_grammar_key` first. It is currently wrong for a third language.

`tree_sitter_parser.py:106-112`:

```python
def _grammar_key(self, file_path: str, language: str) -> str | None:
    if language not in _GRAMMARS:
        return None
    if language in ("TypeScript", "JavaScript"):
        suffix = PurePosixPath(file_path).suffix.lower()
        return "tsx" if suffix in _TSX_EXTENSIONS else "typescript"
    return "python"          # <-- everything that is not TS/JS becomes Python
```

That final `return "python"` is a correct shortcut for exactly two languages and a **silent
corruption for three**. Add Go without touching it and every `.go` file is parsed with the Python
grammar: no exception, no `had_errors`, just wrong symbols at wrong line numbers — the confident,
verifiable-looking nonsense this whole subsystem exists to prevent.

Change it to `return language.lower()`, add the matching row to the factory dict in `_language()`
(`:114-122`), and add a test that a `.go` file does not parse as Python. Do this **before** anything
else, so the rest of the work is testable.

## Step 2 — the grammar wheel, and the pin

Add to `backend/requirements.txt` beside the existing rows:

```
tree-sitter>=0.25,<0.26
tree-sitter-python>=0.23
tree-sitter-typescript>=0.23
```

**`tree-sitter` is pinned below 0.26 deliberately.** 0.26.0 access-violates — a hard interpreter
crash, not an exception — on real files. Hours went into proving that was the library and not this
code. A new grammar wheel must be ABI-compatible with `>=0.25,<0.26`; if it demands 0.26+, stop and
raise it rather than lifting the pin.

Wheels only: this machine has no C compiler. If a grammar has no prebuilt Windows wheel, find an
alternative rather than installing MSVC Build Tools.

After installing, re-run `scripts/spike_environment.py` — checks 1–3 are the grammar ABI check.

## Step 3 — extension → language name

`app/ingestion/language_detector.py`. **Already done for Go and Java** (`.go` → `Go`, `.java` →
`Java`), so this is often a no-op. Verify before adding a duplicate row.

## Step 4 — the query file

`app/parsing/queries/<language>.scm`. The convention: **the capture name *is* the symbol kind**, and
`<kind>.name` captures are name-only helpers, not symbols.

Kinds come from `_CAPTURE_KINDS` in `tree_sitter_parser.py:44-50` — currently `class`, `function`,
`method`, `interface`, `enum`. Keep queries minimal; the parser widens spans upward rather than
matching every wrapper form, which is why `python.scm` is three lines:

```scheme
(import_statement) @import
(class_definition) @class
(function_definition) @function
```

Where a name lives on a different node than the definition, capture it separately and let
containment match it back — see the arrow-function pattern in `typescript.scm`.

A malformed `.scm` raises `ParseError` at first use. That is deliberate: a broken query is *our* bug,
not untrusted input, so it fails loudly rather than degrading.

## Step 5 — register the grammar

Two edits in `tree_sitter_parser.py`. The factory, beside `_python_language()`:

```python
def _go_language() -> Language:
    return Language(tree_sitter_go.language())
```

and the row in `_GRAMMARS` (`:75-82`), which alone drives `supported_languages`:

```python
"Go": ("go.scm", _go_language),
```

Plus the module-level `import tree_sitter_go`. No other registration exists — there is no plugin
system, and adding one would be out of character for this codebase.

## Step 6 — extend the shared vocabulary, only if needed

- `_CAPTURE_KINDS` (`:44-50`) — a new kind such as `struct` or `trait`. It must also be a valid
  `chunk_type` in CLAUDE.md's data contract; the kind vocabulary is aligned so a symbol's kind
  becomes a chunk's type without translation.
- `_WRAPPER_TYPES` (`:56`) — nodes that wrap a definition without being one. Python has
  `decorated_definition`, TypeScript `export_statement`; Java would want its annotation/modifier
  wrappers. Getting this wrong silently drops `@requires_auth` or `export default` out of the chunk.
- `_NAME_NODE_TYPES` (`:59`) — fallback name lookup for nodes with no `name` field.
- `CONTAINER_KINDS` / `HEADER_ONLY_KINDS` in `symbol_extractor.py:30,35` — whether a container is
  emitted header-only so a 400-line class is not indexed twice.

## Step 7 — test-file patterns

`_TEST_FILE_PATTERNS` in `symbol_extractor.py:37` is Python/JS-shaped. Go needs `_test\.go$`, Java
`src/test/`. This drives the `test` chunk kind and, later, Phase 5's `TESTS` edges.

## Step 8 — a fixture repo

`backend/tests/fixtures/tiny_<lang>/`, mirroring `tiny_ts/`: small, hand-built, never executed, with
deliberately known symbols and line numbers. Add the module constant and fixture to `conftest.py`
alongside `TINY_REPO` / `TINY_TS`.

**Give it a guard file** (see `test-authoring`) — an `EXPECTED_FILES` list and a syntax check, so the
fixture cannot drift while tests assert exact integers against it.

## Step 9 — tests

A `# -- Go ----` section in `tests/test_parser.py` asserting exact spans, kinds, parents, imports,
and docstrings — literal integers, per the `test-authoring` skill. Update
`test_supported_languages_are_the_documented_set`, which asserts the exact frozenset and will fail
until you do. Add a broken-source case: `had_errors is True`, `symbols == ()`, no exception.

## What does *not* change

`app/chunking/code_chunker.py` needs no edit — it is language-agnostic and dispatches on
`parser.supports(language)`. If you find yourself special-casing a language in the chunker, the
abstraction has been broken; fix the parser instead.

## Checklist

- [ ] `_grammar_key` no longer falls through to `"python"`, and a test proves it
- [ ] Wheel added, ABI-compatible with `tree-sitter>=0.25,<0.26`; spike still 7/7
- [ ] Extension row present in `language_detector.py`
- [ ] `queries/<lang>.scm` with capture-name-as-kind
- [ ] `_GRAMMARS` row + language factory + `_language()` dict row
- [ ] Vocabulary extended only where the language needs it
- [ ] `_TEST_FILE_PATTERNS` covers the language's test convention
- [ ] `tiny_<lang>/` fixture + conftest fixture + guard file
- [ ] Exact-integer parser tests, the frozenset test updated, a broken-source case
- [ ] `ruff check app tests scripts` clean; suite still ~3 s

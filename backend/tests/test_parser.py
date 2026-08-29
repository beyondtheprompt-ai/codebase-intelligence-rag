"""Roadmap 2.7 - the parser, held to exact symbols and exact line numbers.

Line numbers are the whole point. Every citation this system emits is a
(file, start_line, end_line) triple, so a parser that finds the right symbol at
the wrong offset produces confident, verifiable-looking nonsense. These tests
therefore assert literal integers against the fixture repositories rather than
"a function was found".
"""

import pytest

from app.parsing.parser import ParseResult, get_parser
from app.parsing.symbol_extractor import (
    Symbol,
    assign_parents,
    classify,
    clean_docstring,
    is_test_path,
    qualify,
)


@pytest.fixture(scope="module")
def parser():
    return get_parser()


def parse_fixture(parser, root, relative_path, language):
    text = (root / relative_path).read_text(encoding="utf-8")
    return parser.parse(text, file_path=relative_path, language=language)


def spans(result: ParseResult) -> dict[str, tuple[int, int]]:
    return {s.qualified_name: (s.start_line, s.end_line) for s in result.symbols}


def kinds(result: ParseResult) -> dict[str, str]:
    return {s.qualified_name: s.kind for s in result.symbols}


# -- Python ----------------------------------------------------------------
def test_python_functions_have_exact_line_ranges(parser, tiny_repo):
    result = parse_fixture(parser, tiny_repo, "auth/login.py", "Python")
    assert spans(result) == {"login": (7, 12), "logout": (15, 17)}


def test_python_class_and_methods_are_separate_symbols(parser, tiny_repo):
    result = parse_fixture(parser, tiny_repo, "users/repository.py", "Python")

    assert spans(result) == {
        "UserRepository": (8, 17),
        "UserRepository.get_user": (11, 13),
        "UserRepository.save_user": (15, 17),
    }
    assert kinds(result) == {
        "UserRepository": "class",
        "UserRepository.get_user": "method",
        "UserRepository.save_user": "method",
    }


def test_methods_are_linked_to_their_class(parser, tiny_repo):
    result = parse_fixture(parser, tiny_repo, "users/repository.py", "Python")
    parents = {s.name: s.parent for s in result.symbols}
    assert parents == {
        "UserRepository": None,
        "get_user": "UserRepository",
        "save_user": "UserRepository",
    }


def test_docstrings_are_captured(parser, tiny_repo):
    result = parse_fixture(parser, tiny_repo, "auth/service.py", "Python")
    symbol = result.symbols[0]
    assert symbol.qualified_name == "authenticate_user"
    assert symbol.docstring == "Verify credentials and return the user record, or None if invalid."


def test_imports_are_captured_with_their_module(parser, tiny_repo):
    result = parse_fixture(parser, tiny_repo, "auth/service.py", "Python")
    assert [(i.module, i.start_line) for i in result.imports] == [
        ("auth.password", 3),
        ("users.repository", 4),
    ]


def test_test_functions_are_classified_as_tests(parser, tiny_repo):
    result = parse_fixture(parser, tiny_repo, "tests/test_login.py", "Python")
    assert kinds(result) == {
        "test_login_success": "test",
        "test_login_rejects_bad_password": "test",
    }


def test_decorators_are_inside_the_symbol_span(parser):
    """A chunk showing `def charge()` but hiding `@requires_auth` misleads."""
    source = "@requires_auth\n@audited\ndef charge(amount):\n    return amount\n"
    result = parser.parse(source, file_path="billing.py", language="Python")

    symbol = result.symbols[0]
    assert (symbol.start_line, symbol.end_line) == (1, 4)
    assert symbol.decorators == ("@requires_auth", "@audited")


def test_nested_functions_are_qualified_by_their_enclosing_function(parser):
    source = "def outer():\n    def inner():\n        return 1\n    return inner\n"
    result = parser.parse(source, file_path="m.py", language="Python")
    assert spans(result) == {"outer": (1, 4), "outer.inner": (2, 3)}


def test_broken_source_yields_no_symbols_but_does_not_raise(parser, tiny_repo):
    """CLAUDE.md rule 5: a parser failure must never abort an ingestion run."""
    result = parse_fixture(parser, tiny_repo, "broken.py", "Python")
    assert result.had_errors is True
    assert result.symbols == ()


def test_partially_broken_file_still_yields_the_good_symbols(parser):
    """tree-sitter recovers, so one bad function must not cost the whole file."""
    source = "def good():\n    return 1\n\n\ndef bad(\n    a,\n"
    result = parser.parse(source, file_path="m.py", language="Python")
    assert result.had_errors is True
    assert "good" in spans(result)


def test_empty_source_is_handled(parser):
    result = parser.parse("", file_path="empty.py", language="Python")
    assert result.symbols == ()
    assert result.imports == ()


# -- TypeScript ------------------------------------------------------------
def test_typescript_symbols_have_exact_line_ranges(parser, tiny_ts):
    result = parse_fixture(parser, tiny_ts, "src/session.ts", "TypeScript")
    assert spans(result) == {
        "Session": (4, 7),
        "Role": (9, 12),
        "SessionStore": (14, 24),
        "SessionStore.add": (17, 19),
        "SessionStore.find": (21, 23),
        "createSession": (26, 28),
        "describeSession": (30, 31),
    }


def test_typescript_kinds_cover_interface_enum_class_and_function(parser, tiny_ts):
    result = parse_fixture(parser, tiny_ts, "src/session.ts", "TypeScript")
    assert kinds(result) == {
        "Session": "interface",
        "Role": "enum",
        "SessionStore": "class",
        "SessionStore.add": "method",
        "SessionStore.find": "method",
        "createSession": "function",
        "describeSession": "function",
    }


def test_export_keyword_is_inside_the_symbol_span(parser, tiny_ts):
    """`export` sits in a parent node, so the span must be widened to reach it."""
    result = parse_fixture(parser, tiny_ts, "src/session.ts", "TypeScript")
    text = (tiny_ts / "src/session.ts").read_text(encoding="utf-8").splitlines()
    start = spans(result)["SessionStore"][0]
    assert text[start - 1].startswith("export class SessionStore")


def test_arrow_function_bound_to_a_const_is_a_symbol(parser):
    source = "const handler = (req) => {\n  return req;\n};\n"
    result = parser.parse(source, file_path="h.ts", language="TypeScript")
    assert spans(result) == {"handler": (1, 3)}


def test_tsx_files_parse_jsx(parser, tiny_ts):
    """The plain TypeScript grammar rejects JSX, so .tsx must select tsx."""
    result = parse_fixture(parser, tiny_ts, "src/Badge.tsx", "TypeScript")
    assert result.had_errors is False
    assert spans(result) == {"Badge": (4, 6)}


def test_jsdoc_above_a_definition_becomes_its_docstring(parser, tiny_ts):
    result = parse_fixture(parser, tiny_ts, "src/Badge.tsx", "TypeScript")
    assert result.symbols[0].docstring == "Renders a short session badge."


def test_typescript_generics_are_not_read_as_jsx(parser):
    """`.ts` must use the typescript grammar, which accepts `<T>(x) => x`."""
    source = "export const identity = <T>(value: T): T => value;\n"
    result = parser.parse(source, file_path="util.ts", language="TypeScript")
    assert result.had_errors is False


def test_javascript_is_parsed_with_the_tsx_grammar(parser):
    source = "export function add(a, b) {\n  return a + b;\n}\n"
    result = parser.parse(source, file_path="math.js", language="JavaScript")
    assert spans(result) == {"add": (1, 3)}


# -- unsupported languages -------------------------------------------------
def test_unsupported_language_is_reported_not_raised(parser):
    result = parser.parse("fn main() {}", file_path="main.rs", language="Rust")
    assert result.unsupported is True
    assert result.symbols == ()


def test_supported_languages_are_the_documented_set(parser):
    assert parser.supported_languages == frozenset({"Python", "TypeScript", "JavaScript"})


def test_supports_rejects_none():
    assert get_parser().supports(None) is False


# -- symbol_extractor pure helpers ----------------------------------------
def test_qualify_builds_a_dotted_path():
    assert qualify("get_user", "UserRepository") == "UserRepository.get_user"
    assert qualify("login", None) == "login"


@pytest.mark.parametrize(
    "path",
    [
        "tests/test_login.py",
        "test_thing.py",
        "app/thing_test.py",
        "conftest.py",
        "src/Badge.test.tsx",
        "src/session.spec.ts",
    ],
)
def test_is_test_path_recognises_conventions(path):
    assert is_test_path(path) is True


@pytest.mark.parametrize("path", ["auth/login.py", "src/latest.py", "protest/main.py"])
def test_is_test_path_rejects_ordinary_source(path):
    assert is_test_path(path) is False


def test_classify_needs_both_a_test_path_and_a_test_name():
    assert classify("function", "test_login", "tests/test_login.py") == "test"
    # A helper in a test file is not itself a test.
    assert classify("function", "build_user", "tests/test_login.py") == "function"
    # Nor is a production function that happens to be named test_something.
    assert classify("function", "test_login", "app/login.py") == "function"
    # Classes are never promoted.
    assert classify("class", "TestCase", "tests/test_login.py") == "class"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('"""Doc."""', "Doc."),
        ("'''Doc.'''", "Doc."),
        ('"one line"', "one line"),
        ('"""Multi\n\n    line."""', "Multi line."),
        ("/** JSDoc. */", "JSDoc."),
        ("/**\n * Line one.\n * Line two.\n */", "Line one. Line two."),
        ("// Short.", "Short."),
        ('r"""Raw."""', "Raw."),
        ("", None),
        (None, None),
        ('"""   """', None),
    ],
)
def test_clean_docstring(raw, expected):
    assert clean_docstring(raw) == expected


def test_clean_docstring_truncates():
    cleaned = clean_docstring('"""' + "x" * 500 + '"""', limit=50)
    assert len(cleaned) == 50
    assert cleaned.endswith("…")


def test_assign_parents_uses_line_containment():
    raw = [
        Symbol(name="inner", qualified_name="inner", kind="function", start_line=3, end_line=4),
        Symbol(name="Outer", qualified_name="Outer", kind="class", start_line=1, end_line=6),
    ]
    resolved = {s.qualified_name: s for s in assign_parents(raw)}

    assert set(resolved) == {"Outer", "Outer.inner"}
    assert resolved["Outer.inner"].kind == "method"
    assert resolved["Outer.inner"].parent == "Outer"


def test_assign_parents_pops_the_stack_when_a_container_ends():
    raw = [
        Symbol(name="A", qualified_name="A", kind="class", start_line=1, end_line=3),
        Symbol(name="m", qualified_name="m", kind="function", start_line=2, end_line=3),
        Symbol(name="after", qualified_name="after", kind="function", start_line=5, end_line=6),
    ]
    resolved = {s.qualified_name: s for s in assign_parents(raw)}
    assert resolved["after"].parent is None
    assert resolved["after"].kind == "function"


# -- library stability guard ----------------------------------------------
def _large_module(classes: int = 4, methods: int = 24) -> str:
    """A file shaped like the real one that first exposed the crash below."""
    parts = ['"""Module docstring."""\n\nimport json\nfrom typing import Any\n\n']
    for c in range(classes):
        parts.append(f'\n\nclass Adapter{c}:\n    """Adapter number {c}."""\n')
        for m in range(methods):
            parts.append(
                f'\n    def method_{m}(self, value: Any) -> Any:\n'
                f'        """Do step {m} of the work.\n\n'
                f'        A longer paragraph so the docstring node is substantial\n'
                f'        rather than a single short string literal.\n'
                f'        """\n'
                f'        payload = json.dumps({{"step": {m}, "value": value}})\n'
                f'        return payload\n'
            )
    return "".join(parts)


def test_parser_does_not_crash_on_a_large_real_file(parser):
    """Guards the tree-sitter pin in requirements.txt.

    tree-sitter 0.26.0 does not raise here - it access-violates and takes the
    interpreter down, so this test does not "fail" on a bad version, the run
    dies. That is still the earliest warning available, and it is why the
    dependency is pinned below 0.26.
    """
    source = _large_module()
    assert len(source) > 25_000

    result = parser.parse(source, file_path="src/adapters.py", language="Python")

    assert result.had_errors is False
    assert len(result.symbols) == 4 + 4 * 24
    # Reading every span is the operation that faults on a bad version.
    assert all(s.end_line >= s.start_line >= 1 for s in result.symbols)
    assert all(s.docstring for s in result.symbols)

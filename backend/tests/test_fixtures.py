"""Guards on the deterministic fixture repositories.

Later phases assert exact symbols and line numbers against tiny_repo and
tiny_ts. These tests fail loudly if either is accidentally reformatted, moved,
or "fixed".

The line-count guards are the cheap early warning: when a fixture gains a blank
line, a dozen parser and chunker assertions fail with confusing off-by-one
diffs. These fail first, and say why.
"""

import pytest

from tests.conftest import TINY_REPO, TINY_TS

EXPECTED_FILES = [
    "README.md",
    "broken.py",
    "auth/__init__.py",
    "auth/jwt_utils.py",
    "auth/login.py",
    "auth/password.py",
    "auth/service.py",
    "users/__init__.py",
    "users/repository.py",
    "tests/__init__.py",
    "tests/test_login.py",
]


def test_fixture_repository_exists():
    assert TINY_REPO.is_dir()


@pytest.mark.parametrize("relative_path", EXPECTED_FILES)
def test_expected_file_is_present(relative_path):
    assert (TINY_REPO / relative_path).is_file()


def test_no_unexpected_files():
    """Keeps the fixture minimal and its expectations exhaustive."""
    found = sorted(
        p.relative_to(TINY_REPO).as_posix()
        for p in TINY_REPO.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    )
    assert found == sorted(EXPECTED_FILES)


@pytest.mark.parametrize(
    "relative_path", [p for p in EXPECTED_FILES if p.endswith(".py") and p != "broken.py"]
)
def test_valid_source_files_compile(relative_path):
    source = (TINY_REPO / relative_path).read_text(encoding="utf-8")
    compile(source, relative_path, "exec")


def test_broken_file_really_is_broken():
    """Ingestion resilience is tested against this file, so it must stay broken."""
    source = (TINY_REPO / "broken.py").read_text(encoding="utf-8")
    with pytest.raises(SyntaxError):
        compile(source, "broken.py", "exec")


def test_known_symbols_are_present():
    """The symbols later phases search for."""
    expectations = {
        "auth/login.py": ["def login(", "def logout("],
        "auth/service.py": ["def authenticate_user("],
        "auth/password.py": ["def hash_password(", "def verify_password("],
        "auth/jwt_utils.py": ["def generate_token(", "def decode_token("],
        "users/repository.py": ["class UserRepository:", "def get_user(", "def save_user("],
        "tests/test_login.py": ["def test_login_success("],
    }
    for relative_path, needles in expectations.items():
        source = (TINY_REPO / relative_path).read_text(encoding="utf-8")
        for needle in needles:
            assert needle in source, f"{relative_path} is missing {needle!r}"


def test_cross_file_call_edges_are_present():
    """Phase 5 resolves these CALLS edges; the fixture must actually contain them."""
    service = (TINY_REPO / "auth/service.py").read_text(encoding="utf-8")
    assert "from auth.password import verify_password" in service
    assert "from users.repository import UserRepository" in service
    assert "verify_password(" in service

    login = (TINY_REPO / "auth/login.py").read_text(encoding="utf-8")
    assert "authenticate_user(" in login
    assert "generate_token(" in login


def test_python_fixture_line_counts_are_unchanged():
    """test_parser and test_code_chunker assert literal line numbers against these."""
    expected = {"auth/login.py": 17, "users/repository.py": 17, "auth/service.py": 15}
    for relative_path, lines in expected.items():
        source = (TINY_REPO / relative_path).read_text(encoding="utf-8")
        assert len(source.splitlines()) == lines, (
            f"{relative_path} changed length - the asserted line numbers in "
            f"test_parser.py and test_code_chunker.py are now wrong"
        )


# -- TypeScript (tiny_ts) ---------------------------------------------------
# Added in Phase 2 so both MVP languages have exact-line-number coverage. It gets
# the same guards as tiny_repo: without them the TS fixture can drift silently
# while test_parser asserts literal integers against it.

EXPECTED_TS_FILES = [
    "src/Badge.tsx",
    "src/session.ts",
]


def test_typescript_fixture_exists():
    assert TINY_TS.is_dir()


@pytest.mark.parametrize("relative_path", EXPECTED_TS_FILES)
def test_expected_typescript_file_is_present(relative_path):
    assert (TINY_TS / relative_path).is_file()


def test_no_unexpected_typescript_files():
    found = sorted(
        p.relative_to(TINY_TS).as_posix()
        for p in TINY_TS.rglob("*")
        if p.is_file() and "node_modules" not in p.parts
    )
    assert found == sorted(EXPECTED_TS_FILES)


def test_typescript_fixture_line_counts_are_unchanged():
    """test_parser asserts spans up to (30, 31) in session.ts and (4, 6) in Badge.tsx."""
    expected = {"src/session.ts": 31, "src/Badge.tsx": 6}
    for relative_path, lines in expected.items():
        source = (TINY_TS / relative_path).read_text(encoding="utf-8")
        assert len(source.splitlines()) == lines, (
            f"{relative_path} changed length - the asserted line numbers in "
            f"test_parser.py are now wrong"
        )


def test_typescript_declaration_forms_are_all_covered():
    """Each form exists to exercise a different capture in typescript.scm."""
    source = (TINY_TS / "src/session.ts").read_text(encoding="utf-8")
    for needle in (
        "export interface Session",
        "export enum Role",
        "export class SessionStore",
        "export function createSession",
        "export const describeSession",
    ):
        assert needle in source, f"session.ts is missing {needle!r}"


def test_badge_still_contains_jsx():
    """The plain TypeScript grammar rejects JSX, so this file selects the tsx one."""
    source = (TINY_TS / "src/Badge.tsx").read_text(encoding="utf-8")
    assert "<span" in source


def test_unresolvable_import_stays_unresolvable():
    """`./format` does not exist, deliberately.

    The fixture is parsed, never executed or type-checked. Creating the missing
    module would quietly remove the proof that parsing needs no resolvable
    imports - which is the whole reason tree-sitter is used rather than a
    compiler front end.
    """
    source = (TINY_TS / "src/session.ts").read_text(encoding="utf-8")
    assert 'from "./format"' in source
    assert not (TINY_TS / "src/format.ts").exists()

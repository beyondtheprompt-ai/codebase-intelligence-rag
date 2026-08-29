"""Guards on the deterministic fixture repository.

Later phases assert exact symbols and line numbers against tiny_repo. These tests
fail loudly if it is accidentally reformatted, moved, or "fixed".
"""

import pytest

from tests.conftest import TINY_REPO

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

"""Tests for the login flow."""

from auth.login import login


def test_login_success():
    """A valid credential pair yields a token."""
    token = login("alice", "secret")
    assert token


def test_login_rejects_bad_password():
    """An invalid password raises."""
    try:
        login("alice", "wrong")
    except ValueError:
        return
    raise AssertionError("expected ValueError")

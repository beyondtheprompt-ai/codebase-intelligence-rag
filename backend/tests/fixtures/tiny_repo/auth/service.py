"""Authentication service."""

from auth.password import verify_password
from users.repository import UserRepository


def authenticate_user(username: str, password: str) -> dict | None:
    """Verify credentials and return the user record, or None if invalid."""
    repo = UserRepository()
    user = repo.get_user(username)
    if user is None:
        return None
    if not verify_password(password, user["password_hash"]):
        return None
    return user

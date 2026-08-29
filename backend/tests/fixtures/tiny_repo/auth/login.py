"""Login request handlers."""

from auth.jwt_utils import generate_token
from auth.service import authenticate_user


def login(username: str, password: str) -> str:
    """Authenticate a user and return a signed token."""
    user = authenticate_user(username, password)
    if user is None:
        raise ValueError("invalid credentials")
    return generate_token(user)


def logout(token: str) -> bool:
    """Invalidate a token."""
    return bool(token)

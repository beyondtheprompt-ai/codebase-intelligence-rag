"""Password hashing and verification."""

import hashlib


def hash_password(password: str) -> str:
    """Return a hash of the given password."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def verify_password(password: str, password_hash: str) -> bool:
    """Compare a plaintext password against a stored hash."""
    return hash_password(password) == password_hash

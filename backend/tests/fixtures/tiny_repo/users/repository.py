"""User storage."""

_USERS = {
    "alice": {"username": "alice", "password_hash": "2bb80d537b1d"},
}


class UserRepository:
    """Reads and writes user records."""

    def get_user(self, username: str) -> dict | None:
        """Look up a single user by name."""
        return _USERS.get(username)

    def save_user(self, user: dict) -> None:
        """Insert or update a user record."""
        _USERS[user["username"]] = user

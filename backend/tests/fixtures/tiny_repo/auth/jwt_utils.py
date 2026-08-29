"""Token encoding helpers."""

import base64
import json


def generate_token(user: dict) -> str:
    """Encode a user record as an opaque token."""
    payload = json.dumps({"sub": user["username"]})
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("utf-8")


def decode_token(token: str) -> dict:
    """Decode a token produced by generate_token."""
    raw = base64.urlsafe_b64decode(token.encode("utf-8"))
    return json.loads(raw)

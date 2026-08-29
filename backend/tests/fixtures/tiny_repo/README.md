# Tiny Fixture Repository

A miniature authentication service used as a deterministic test fixture. It mirrors
the example domain used throughout the project spec, so the spec's sample questions
("How does authentication work?", "What calls `authenticate_user`?") are directly
testable against it.

**This code is never executed — only parsed.** It exists so tests can assert exact
symbols, line numbers, and relationships.

## Structure

- `auth/login.py` — `login`, `logout`
- `auth/service.py` — `authenticate_user`
- `auth/password.py` — `hash_password`, `verify_password`
- `auth/jwt_utils.py` — `generate_token`, `decode_token`
- `users/repository.py` — `UserRepository` with `get_user`, `save_user`
- `tests/test_login.py` — exercises the login flow
- `broken.py` — intentionally unparseable

## Expected call graph

```text
login
  → authenticate_user
      → UserRepository.get_user
      → verify_password
          → hash_password
  → generate_token
```

## Warning

Do not reformat these files. Tests assert exact line numbers, so an added blank
line is a breaking change — by design.

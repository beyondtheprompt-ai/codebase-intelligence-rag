"""PreToolUse hook: refuse edits to the deterministic test fixtures.

backend/tests/fixtures/tiny_repo/ and tiny_ts/ are contracts, not sample code.
Tests assert exact line numbers against them, so adding a blank line is a
breaking change by design - and broken.py must stay broken, because ingestion
resilience is tested against it.

CLAUDE.md says "never casually reformat it". A comment cannot enforce that; this
can. Exit code 2 blocks the call and returns the reason to Claude.
"""

from __future__ import annotations

import json
import sys
from pathlib import PurePath

GUARDED = ("backend/tests/fixtures/tiny_repo", "backend/tests/fixtures/tiny_ts")


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0  # never block on a malformed payload

    file_path = (payload.get("tool_input") or {}).get("file_path")
    if not file_path:
        return 0

    normalised = PurePath(str(file_path)).as_posix().replace("\\", "/")
    if not any(marker in normalised for marker in GUARDED):
        return 0

    print(
        f"Blocked: {file_path} is a deterministic test fixture.\n\n"
        "Tests assert exact line numbers against these files, so any edit - even a "
        "blank line - breaks the parser and chunker suites by design. broken.py must "
        "also stay unparseable, since ingestion resilience is tested against it.\n\n"
        "If the fixture genuinely must change, update the asserted line numbers in "
        "tests/test_parser.py and tests/test_code_chunker.py in the same commit, and "
        "make the edit outside Claude Code.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

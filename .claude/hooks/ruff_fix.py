"""PostToolUse hook: keep backend Python lint-clean as it is written.

ruff was configured for the whole of Phase 1 without being installed, so nothing
was ever linted (housekeeping H1). It is installed and clean now; this keeps it
that way at the moment code is written rather than at the phase gate.

Lint only - `ruff format` is deliberately NOT run. This project has no formatter,
and introducing one here would reformat the entire codebase as a side effect of
an unrelated edit.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2] / "backend"
RUFF = BACKEND / ".venv" / "Scripts" / "ruff.exe"


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0

    raw = (payload.get("tool_input") or {}).get("file_path")
    if not raw:
        return 0

    target = Path(str(raw))
    if target.suffix != ".py":
        return 0

    try:
        target.relative_to(BACKEND)
    except ValueError:
        return 0  # not backend code

    # Fixtures are excluded in pyproject.toml, but skip them early anyway.
    if "fixtures" in target.parts:
        return 0

    if not RUFF.is_file() or not target.is_file():
        return 0

    result = subprocess.run(  # noqa: S603 - fixed executable, path from the harness
        [str(RUFF), "check", "--fix", "--quiet", str(target)],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=30,
    )

    # Anything ruff could not fix itself is surfaced to Claude as context, not as
    # a block: the edit already happened, and a lint finding is not a reason to
    # undo it.
    remaining = (result.stdout or "").strip()
    if remaining:
        print(f"ruff findings in {target.name} (not auto-fixable):\n{remaining}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

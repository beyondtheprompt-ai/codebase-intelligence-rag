"""Run the offline backend test suite and lint checks from any working directory."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def main() -> int:
    checks = (
        ("ruff", "check", "app", "tests", "scripts"),
        ("pytest", "tests"),
    )
    for check in checks:
        result = subprocess.run([sys.executable, "-m", *check], cwd=BACKEND, check=False)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

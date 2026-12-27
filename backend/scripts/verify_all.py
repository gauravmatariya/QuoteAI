"""Single-command local verification runner for QuoteAI backend, benchmark, and frontend."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
NPM = "npm.cmd" if sys.platform.startswith("win") else "npm"


def _run(cmd: list[str], *, cwd: Path = ROOT) -> None:
    print(f"\n==> {' '.join(cmd)}", flush=True)
    res = subprocess.run(cmd, cwd=cwd, check=False)
    if res.returncode != 0:
        raise SystemExit(res.returncode)


def main() -> None:
    _run([PY, "-m", "ruff", "check", "backend"])
    _run([PY, "-m", "mypy", "--follow-imports=silent", "backend"])
    _run([PY, "-m", "pytest", "backend/tests", "-v", "--tb=short"])
    _run([PY, "backend/scripts/eval_matching.py"])
    _run([NPM, "run", "lint"], cwd=ROOT / "frontend")
    _run([NPM, "test"], cwd=ROOT / "frontend")
    _run([NPM, "run", "build"], cwd=ROOT / "frontend")
    print("\nALL QUOTEAI VERIFICATION CHECKS PASSED.", flush=True)


if __name__ == "__main__":
    main()

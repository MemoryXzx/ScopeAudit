"""Isolated entry point. Load the action's copy, never the project's copy."""

import sys
from pathlib import Path

if sys.version_info < (3, 11):  # noqa: UP036 - isolated entry point
    raise SystemExit("ScopeAudit needs Python 3.11 or newer")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scopeaudit.ci import main

if __name__ == "__main__":
    raise SystemExit(main())

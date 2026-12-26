"""Run the exact same static demo from a source checkout without site packages."""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from scopeaudit.__main__ import main  # noqa: E402 - import only after selecting this checkout

if __name__ == "__main__":
    raise SystemExit(main(["demo", *sys.argv[1:]]))

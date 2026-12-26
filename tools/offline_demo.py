"""Use a temporary site directory to run a bundled demo without changing the user's environment."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def main():
    if sys.version_info < (3, 11):  # noqa: UP036 - entry point runs before installation
        raise SystemExit("Python 3.11 or newer is required")
    wheels = root / "wheelhouse"
    if not wheels.is_dir():
        raise SystemExit(
            "Missing wheelhouse. For a source checkout, install the plugin then run examples/demo.py."
        )
    with tempfile.TemporaryDirectory(prefix="scopeaudit-lib-") as d:
        # Explicit local wheels only. Do not reach the network, pip cache or global site.
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "pip",
                "--isolated",
                "--disable-pip-version-check",
                "install",
                "--no-cache-dir",
                "--no-index",
                "--only-binary=:all:",
                "--target",
                d,
                "--find-links",
                str(wheels),
                "pytest-scopeaudit==1.0.0rc1",
                "pytest==9.2.0",
            ],
            check=True,
            cwd=root,
        )
        env = {**os.environ, "PYTHONNOUSERSITE": "1", "PYTHONPATH": d}
        subprocess.run(
            [sys.executable, str(root / "examples" / "demo.py")], check=True, cwd=root, env=env
        )


if __name__ == "__main__":
    main()

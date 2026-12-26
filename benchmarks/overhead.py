"""End-to-end latency for otherwise identical runs, including Python startup."""

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest


def benchmark(cases=1000, rounds=10):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory(prefix="scopeaudit-bench-") as d:
        folder = Path(d)
        (folder / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        (folder / "test_perf.py").write_text(
            f'import pytest\n@pytest.mark.parametrize("n", range({cases}))\n'
            "def test_identity(n):\n    assert (n * 2) // 2 == n\n",
            encoding="utf-8",
        )

        def run(mode):
            cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
            if mode:
                cmd += ["-p", "scopeaudit.plugin", f"--scope-{mode}=bench"]
            start = time.perf_counter_ns()
            process = subprocess.run(
                cmd, env=env, cwd=folder, capture_output=True, encoding="utf-8", timeout=240
            )
            ms = (time.perf_counter_ns() - start) / 1e6
            if process.returncode or f"{cases} passed" not in process.stdout:
                raise RuntimeError(process.stdout + process.stderr)
            if mode == "check" and "ScopeAudit  VERIFIED" not in process.stdout:
                raise RuntimeError(process.stdout[-2000:])
            return round(ms, 3)

        run("save")
        run(None)
        run("check")
        timings = {"off": [], "on": []}
        for i in range(rounds):
            # Balance cold/second position within pairs.
            for label, mode in [("off", None), ("on", "check")][:: 1 if i % 2 == 0 else -1]:
                timings[label].append(run(mode))
        off, on = map(statistics.median, (timings["off"], timings["on"]))
        budget = max(200, off * 0.10)
        return {
            "python": sys.version.split()[0],
            "pytest": pytest.__version__,
            "platform": sys.platform,
            "cases": cases,
            "pairs": rounds,
            "off_ms": timings["off"],
            "on_ms": timings["on"],
            "median_off_ms": round(off, 3),
            "median_on_ms": round(on, 3),
            "median_difference_ms": round(on - off, 3),
            "relative_percent": round(100 * (on - off) / off, 2),
            "budget_ms": round(budget, 3),
            "within_budget": on - off <= budget,
        }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cases", type=int, default=1000)
    p.add_argument("--rounds", type=int, default=10)
    args = p.parse_args()
    if min(args.cases, args.rounds) < 1:
        p.error("Both numbers must be positive.")
    print(json.dumps(benchmark(args.cases, args.rounds), indent=2))

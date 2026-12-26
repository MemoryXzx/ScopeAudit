"""Compare v0.1, v0.2 and pytest under one interpreter. Use trusted wheels only."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from zipfile import ZipFile

import pytest


def workload(root: Path, layout: str, n: int):
    if layout == "parametrized":
        data = f"import pytest\n@pytest.mark.parametrize('n',range({n}))\ndef test_id(n): assert n>=0\n"
    else:
        data = "".join(f"def test_id_{i}():\n    assert {i} >= 0\n" for i in range(n))
    (root / "test_cases.py").write_text(data, encoding="utf-8")
    (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")


def compare(wheels, layout, n, rounds):
    env = {
        k: v for k, v in os.environ.items() if not k.startswith("PYTEST_") and k != "PYTHONPATH"
    }
    env.update(PYTHONUTF8="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory(prefix="scope-bench-") as folder:
        top = Path(folder)
        root = top / "run"
        root.mkdir()
        workload(root, layout, n)
        for name, path in wheels.items():
            with ZipFile(path) as z:
                z.extractall(top / name)

        def run(name, *, save=False):
            args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
            settings = env.copy()
            if name != "off":
                settings["PYTHONPATH"] = str(top / name)
                args += [
                    "-p",
                    "scopeaudit.plugin",
                    ("--scope-save=" if save else "--scope-check=") + name,
                ]
            start = perf_counter_ns()
            p = subprocess.run(
                args, cwd=root, env=settings, capture_output=True, encoding="utf-8", timeout=180
            )
            duration = round((perf_counter_ns() - start) / 1e6, 3)
            if p.returncode or f"{n} passed" not in p.stdout:
                raise RuntimeError(p.stdout[-500:] + p.stderr[-500:])
            if name != "off":
                if not save and "ScopeAudit  VERIFIED" not in p.stdout:
                    raise RuntimeError(p.stdout[-500:])
                if name == "v2" and not save and "AST  NO_SIGNAL" not in p.stdout:
                    raise RuntimeError("Missing AST result")
            return duration

        names = ["off", "v1", "v2"]
        for name in wheels:
            run(name, save=True)
        for name in names:
            run(name)
        results = {name: [] for name in names}
        for i in range(rounds):
            rotation = i % 3
            for name in names[rotation:] + names[:rotation]:
                results[name].append(run(name))
        median_ms = {name: round(median(runs), 3) for name, runs in results.items()}
        return {
            "layout": layout,
            "cases": n,
            "rounds": rounds,
            "ms": results,
            "median_ms": median_ms,
            "v2_minus_v1_ms": round(median_ms["v2"] - median_ms["v1"], 3),
        }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("v1", type=Path)
    p.add_argument("v2", type=Path)
    p.add_argument("--rounds", type=int, default=6)
    args = p.parse_args()
    data = {
        "python": sys.version.split()[0],
        "pytest": pytest.__version__,
        "platform": sys.platform,
        "cases": [
            compare({"v1": args.v1, "v2": args.v2}, name, 1000, args.rounds)
            for name in ["parametrized", "functions"]
        ],
    }
    print(json.dumps(data, indent=2))

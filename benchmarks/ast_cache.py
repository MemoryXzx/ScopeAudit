"""Isolated time for reading and summarizing one file. No pytest execution."""

import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from scopeaudit.model import Baseline, Context
from scopeaudit.snapshot import capture


def measure():
    with TemporaryDirectory() as temp:
        base = Path(temp)
        file = base / "test_discount.py"
        source = "".join(f"def test_id_{n}():\n    assert {n} >= 0\n" for n in range(1000))
        file.write_text(source, encoding="utf-8")
        c = Context("bench", "bench", "bench", "bench", "bench", (".",))
        baseline = Baseline("local", "demo", "", c, {}, capture(base, {file}))
        ms = {"fresh": [], "cached": []}
        for i in range(20):
            for key in ["fresh", "cached"] if i % 2 == 0 else ["cached", "fresh"]:
                start = perf_counter_ns()
                result = capture(base, {file}, baseline if key == "cached" else None)
                ms[key].append(round((perf_counter_ns() - start) / 1e6, 4))
                assert result["files"] == baseline.structure["files"]
                assert result["reused"] == int(key == "cached")
        file.write_text(source.replace("assert 60 >= 0", "assert 61 >= 0"), encoding="utf-8")
        changed = capture(base, {file}, baseline)
        assert changed["reused"] == 0 and changed["files"] != baseline.structure["files"]
        return {
            "rounds": 20,
            "functions": 1000,
            "ms": ms,
            "medians": {k: median(v) for k, v in ms.items()},
            "same_size_edit_reparsed": True,
        }


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))

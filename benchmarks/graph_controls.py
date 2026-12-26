"""Eight local order controls. Only runs bundled, synthetic example code."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from scopeaudit.prove import Plan, agreement, compare_mutants

MODES = ("full", "direct", "prefix", "graph", "graph-auto")
CASES = {
    "alias": """state = {{"sample": 60}}
def put(d,x): d["sample"]=x
def test_prepare(): put(state,{v})
def test_check(): assert ok(state["sample"])""",
    "fixture": """import pytest
@pytest.fixture(scope="module")
def data(): return {{"sample": 60}}
def test_prepare(data): data["sample"] = {v}
def test_check(data): assert ok(data["sample"])""",
    "relay": """primary = relay = 60
def test_prepare():
    global primary
    primary = {v}
{padding}
def test_relay():
    global relay
    relay = primary
def test_check(): assert ok(relay)""",
    "dynamic": """sample = 60
def test_prepare(): globals()["sample"] = {v}
def test_check(): assert ok(globals()["sample"])""",
    "indirect": """class Cell:
    def __init__(self):
        self.data = {{"sample": 60}}
box = Cell()
def put(d,x): d["sample"]=x
def test_prepare(): put(box.data,{v})
def test_check(): assert ok(box.data["sample"])""",
    "defaults": """state = {{"sample": 60}}
def test_prepare(d=state): d["sample"] = {v}
def test_check(d=state): assert ok(d["sample"])""",
    "ambient": """from decimal import Context, getcontext, setcontext
setcontext(Context(prec=60))
def test_prepare(): setcontext(Context(prec={v}))
def test_check(): assert ok(getcontext().prec)""",
    "declared": """import pytest
from decimal import Context, getcontext, setcontext
setcontext(Context(prec=60))
def test_prepare(): setcontext(Context(prec={v}))
@pytest.mark.scope_depends("test_declared.py::test_prepare")
def test_check(): assert ok(getcontext().prec)""",
}


def example(name: str, v: int) -> dict[str, bytes]:
    padding = "\n".join(f"def test_gap{i}(): pass" for i in range(17))
    code = "from m import ok\n" + CASES[name].format(v=v, padding=padding) + "\n"
    if name != "relay":
        code += "".join(f"def test_o{i}(): pass\n" for i in range(1, 5))
    return {"m.py": b"def ok(n):\n    return n >= 60\n", f"test_{name}.py": code.encode()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--case", action="append", choices=list(CASES))
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name in args.case or CASES:
        results = {}
        for mode in MODES:
            report = compare_mutants(
                example(name, 60),
                example(name, 61),
                Plan("m.py"),
                impact=False if mode == "full" else mode,
                audit=mode in ("direct", "graph"),
            )
            candidate = {
                **report,
                "status": report.get("audit", {}).get("candidate_status", report["status"]),
            }
            audit = agreement(candidate, results.get("full", report))
            report["match_reference"] = audit["state"]
            results[mode] = report
            print(
                name,
                mode,
                candidate["status"],
                audit["state"],
                report["status"],
                report["case_reports"],
                flush=True,
            )
        (args.out / (name + ".json")).write_text(json.dumps(results, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()

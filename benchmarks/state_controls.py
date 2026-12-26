"""Isolate the impact of state edges, fixtures and replay validation on bundled examples."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dynamic_study import configure

EXTRA = {
    "decimal_alias": """from decimal import Context, getcontext as current, setcontext as assign
assign(Context(prec=60))
def test_prepare(): assign(Context(prec={v}))
def test_check(): assert ok(current().prec)""",
    "random_state": """import random
random.seed(1)
def test_prepare(): random.seed(61-{v})
def test_check(): assert ok(60+random.randint(0,1))""",
    "projection": """import sys
sample=60
def test_prepare(): vars(sys.modules[__name__])["sample"]={v}
def test_check(): assert ok(sample)""",
    "opaque_library": """import csv
csv.field_size_limit(60)
def test_prepare(): csv.field_size_limit({v})
def test_check(): assert ok(csv.field_size_limit())""",
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("old", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument(
        "--method",
        choices=[
            "full",
            "graph",
            "v5-graph",
            "adaptive",
            "no-state",
            "no-fixture",
            "no-projection",
        ],
        required=True,
    )
    args = p.parse_args()
    version = configure(args.method, args.old)
    from graph_controls import CASES, example

    from scopeaudit.prove import Plan, compare_mutants

    CASES.update(EXTRA)
    args.out.mkdir(exist_ok=True, parents=True)
    mode = (
        False if args.method == "full" else "adaptive" if args.method == "adaptive" else "graph"
    )
    for name in CASES:
        d = compare_mutants(
            example(name, 60), example(name, 61), Plan("m.py", timeout=80), impact=mode
        )
        d.update(version=version, case=name, method=args.method)
        with (args.out / f"{name}.{args.method}.json").open("x", encoding="utf8") as f:
            json.dump(d, f, separators=(",", ":"))
        print(name, args.method, "recorded", flush=True)


if __name__ == "__main__":
    main()

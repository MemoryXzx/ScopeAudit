"""Deliberately order-dependent checks. They are not upstream commits."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as meta
import json
import sys
from pathlib import Path
from time import perf_counter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def main():
    from run_external import METHODS, extern, native

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=HERE.parents[1] / "src")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    source = args.source.resolve()
    sys.path[:0] = [str(source), str(source.parent / "benchmarks")]
    from graph_controls import CASES, example
    from state_controls import EXTRA

    import scopeaudit
    from scopeaudit.history import key_of, tree_signature
    from scopeaudit.mutations import generate
    from scopeaudit.prove import Plan

    CASES.update(EXTRA)
    args.out.mkdir(exist_ok=True, parents=True)
    for case in ("defaults", "fixture", "ambient", "opaque_library"):
        plan = Plan("m.py", operator="boundary", sites=(2,), timeout=120)
        versions = tuple(example(case, val) for val in (60, 61))
        raw = versions[0][plan.target]
        (m,) = generate(raw, operator=plan.operator)
        uid = key_of([plan.target, m.summary(), m.replacement.hex()])[:24]
        for method in METHODS:
            f = args.out / (case + "." + method + ".json")
            if f.exists():
                raise FileExistsError(f)
            start = perf_counter()
            if method in ("full", "adaptive"):
                states, records, details = native(versions, plan, method)
            else:
                states, records, details = extern(source, versions, plan, method, [(uid, m)])
            data = {
                "project": case,
                "inputs": {"source": "synthetic", "name": case},
                "seconds": round(perf_counter() - start, 6),
                "signatures": list(map(tree_signature, versions)),
                "mutants": {
                    uid: dict(m.summary(), sha256=hashlib.sha256(m.apply(raw)).hexdigest())
                },
                "versions": {
                    k: meta.version(k)
                    for k in ("pytest", "pytest-testmon", "coverage", "pretend")
                },
                "python": sys.version.split()[0],
                "platform": sys.platform,
                "scopeaudit": scopeaudit.__version__,
                "method": method,
                "states": states,
                "records": records,
                "details": details,
                "runs": len(records),
                "initial_s": round(sum(r["seconds"] for r in records[:2]), 6),
                "cases": sum(r["passed"] + r["failed"] + r["skipped"] for r in records),
            }
            with f.open("x", encoding="utf8") as out:
                json.dump(data, out, indent=2)
            print(case, method, list(states.values()), flush=True)


if __name__ == "__main__":
    main()

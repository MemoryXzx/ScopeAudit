"""Run one isolated strategy block on the fixed Git pairs. Outputs are never overwritten."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs/evidence/v5"
PRIMARY = ("graph", "graph-auto", "adaptive")
ABLATE = ("no-cost", "no-pool", "no-state", "no-projection", "no-fixture")
MODES = ("v5", "full", *PRIMARY, *ABLATE)


def configure(method, old):
    if method in ("full", "graph", "graph-auto", "v5"):
        sys.path.insert(0, str(old.resolve() / "src"))
        expected = "0.5.0"
    else:
        sys.path.insert(0, str(ROOT / "src"))
        expected = "0.6.0"
    import scopeaudit

    if scopeaudit.__version__ != expected:
        raise RuntimeError(f"Expected {expected}")
    if method in ABLATE:
        from scopeaudit import adaptive
        from scopeaudit.prove import Trial

        if method == "no-pool":
            adaptive.WINDOW = 1
        if method == "no-cost":
            adaptive.USE_BUDGET = False
        if method in ("no-state", "no-fixture"):
            original = Trial.launch

            def trimmed(*args, **kwargs):
                r = original(*args, **kwargs)
                prefix = "ambient:" if method == "no-state" else "fixture:"
                for record in r.get("resources", {}).values():
                    for key in ("reads", "writes", "unknown", "inputs"):
                        record[key] = [v for v in record[key] if not v.startswith(prefix)]
                return r

            Trial.launch = trimmed
        if method == "no-projection":
            Trial.projected = lambda *_: True
    return expected


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument("old", type=Path, help="unpacked 0.5.0 source tree")
    p.add_argument("--manifest", type=Path, default=DATA / "dynamic.json")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--method", choices=MODES, required=True)
    p.add_argument("--project", action="append")
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--trust", action="store_true")
    args = p.parse_args()
    if not args.trust:
        p.error("trusted Git repositories and installations required")
    version = configure(args.method, args.old)
    import pytest

    from scopeaudit.prove import Plan, prove

    jobs = json.loads(args.manifest.read_bytes())
    args.out.mkdir(exist_ok=True, parents=True)
    for name in args.project or list(jobs)[:: (-1 if args.reverse else 1)]:
        job = jobs[name]
        if not job.get("sites"):
            continue
        dest = args.out / f"{name}.{args.method}.json"
        if dest.exists():
            raise FileExistsError(dest)
        mode = (
            False
            if args.method == "full"
            else "adaptive"
            if args.method in ABLATE or args.method == "v5"
            else args.method
        )
        plan = Plan(
            job["target"],
            tests=tuple(job["tests"]),
            operator=job["operator"],
            sites=tuple(job["sites"]),
            timeout=100,
        )
        start = time.perf_counter()
        result = prove(
            args.repos / name, job["base"], job["head"], plan, trust=True, impact=mode
        )
        result.update(
            wall=round(time.perf_counter() - start, 5),
            project=name,
            method=args.method,
            version=version,
            python=sys.version.split()[0],
            pytest=pytest.__version__,
        )
        dest.write_text(json.dumps(result, separators=(",", ":")), encoding="utf8")
        print(name, args.method, "recorded", flush=True)


if __name__ == "__main__":
    main()

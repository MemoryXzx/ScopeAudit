"""Check supplemental paired outcomes against original full-scope replay evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def evaluate(pkg, results):
    out = {}
    env = set()
    for name in ("guid-limits", "scan-optimization", "stable-merge", "wider-merge"):
        cohort = "field_c" if "merge" in name else "field_a"
        earlier = json.loads(
            (pkg / "benchmarks" / cohort / "results" / (name + ".json")).read_bytes()
        )
        baseline = {r["id"]: [r["old"], r["new"]] for r in earlier["results"]}
        previous = {r["id"]: r for r in earlier["results"]}
        rows = {}
        for method in ("full", "testmon", "coverage", "adaptive"):
            file = results / f"{name}.{method}.json"
            row = json.loads(file.read_bytes())
            env.add(
                json.dumps(
                    {key: row[key] for key in ("versions", "python", "platform", "scopeaudit")},
                    sort_keys=True,
                )
            )
            require(row["project"] == name and row["method"] == method, str(file))
            if method == "full":
                ref = row
                require(row.get("states") == baseline, f"upstream mismatch {name}")
            for key in ("inputs", "signatures", "mutants"):
                require(row[key] == ref[key], f"input mismatch {name}")
            if "error" in row:
                rows[method] = {"error": row["error"]}
                continue
            records = row["records"]
            require(
                len(records) == row["runs"]
                and row["cases"]
                == sum(r["passed"] + r["failed"] + r["skipped"] for r in records),
                "accounting",
            )
            require(set(row["states"]) == set(baseline), "variant ids")
            for fresh, control in zip(records[:2], ref["records"][:2], strict=True):
                require(
                    fresh["valid"]
                    and not fresh["failed"]
                    and fresh["inventory"] == control["inventory"]
                    and fresh["skipped_digest"] == control["skipped_digest"],
                    "clean inventory",
                )
            for rec in records:
                if (
                    method in ("testmon", "coverage")
                    and rec["line"]
                    and "inconclusive" not in row["states"][rec["mutation"]]
                ):
                    require(rec["target_loaded"] and rec["valid"] and rec["hit"], "target")
            losses = [k for k, v in baseline.items() if v == ["killed", "survived"]]
            matched = [k for k in losses if row["states"][k] == baseline[k]]
            witness = [
                k
                for k in matched
                if any(
                    t["failed"] and t["failure_digest"] == previous[k]["old_witness_digest"]
                    for t in records
                )
            ]
            rows[method] = {
                "cases": row["cases"],
                "seconds": row["seconds"],
                "runs": row["runs"],
                "initial_s": row["initial_s"],
                "matches": sum(row["states"][k] == v for k, v in baseline.items()),
                "variants": len(baseline),
                "losses": len(losses),
                "found": len(matched),
                "same_failures": len(witness),
                "outcomes": row["states"],
                "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
            }
            if method in ("full", "adaptive"):
                require(
                    all(
                        decision.get("confirmed")
                        for decision in row["details"]["decisions"]
                        if decision["outcome"] == "loss"
                    ),
                    "missing confirmation",
                )
        out[name] = rows
    require(len(env) == 1, "mixed environments")
    require(
        set(out["stable-merge"]["full"]["outcomes"])
        == set(out["wider-merge"]["full"]["outcomes"]),
        "same fault expected",
    )
    return {"env": json.loads(env.pop()), "rows": out}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--package", type=Path, default=HERE.parents[1])
    p.add_argument("--results", type=Path, default=HERE / "results")
    p.add_argument("--save", type=Path)
    args = p.parse_args()
    d = evaluate(args.package, args.results)
    if args.save:
        with args.save.open("x", encoding="utf8") as f:
            json.dump(d, f, indent=2)
    else:
        require(d == json.loads((HERE / "summary.json").read_bytes()), "changed results")
    for name, methods in d["rows"].items():
        print(
            name,
            [
                (m, r.get("matches"), r.get("found"), r.get("same_failures"), r.get("cases"))
                for m, r in methods.items()
            ],
        )


if __name__ == "__main__":
    main()

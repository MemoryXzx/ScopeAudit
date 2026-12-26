"""Re-run four positive or expanded scope checks with the external study harness."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as meta
import json
import sys
from pathlib import Path
from time import perf_counter

HERE = Path(__file__).resolve().parent
CASES = ("guid-limits", "scan-optimization", "stable-merge", "wider-merge")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--package", type=Path, default=HERE.parents[1])
    p.add_argument("--repos", nargs="+", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--case", choices=CASES, action="append")
    p.add_argument("--trust", action="store_true")
    a = p.parse_args()
    if not a.trust:
        p.error("review both snapshots and packages before passing --trust")
    source = a.package.resolve() / "src"
    benches = source.parent / "benchmarks"
    sys.path[:0] = [str(source), str(benches / "external")]
    from run_external import METHODS, extern, native

    from scopeaudit import __version__, edits
    from scopeaudit.gitio import CONFIGS, read_tree, test_path, tree
    from scopeaudit.history import key_of, tree_signature
    from scopeaudit.mutations import generate
    from scopeaudit.prove import Plan

    a.out.mkdir(exist_ok=True, parents=True)
    manifest = {
        r["name"]: r
        for name in ("field_a", "field_c")
        for r in json.loads((benches / name / "cases.json").read_bytes())
    }
    for name in a.case or CASES:
        z = manifest[name]
        repo = next(x / z["project"] for x in a.repos if (x / z["project"] / ".git").is_dir())
        t, u = (tree(repo, z[key]) for key in ("base", "head"))
        if t.special or u.special or any(t.entries.get(k) != u.entries.get(k) for k in CONFIGS):
            raise ValueError(name)
        new = read_tree(repo, u, u.entries)
        old = {k: v for k, v in new.items() if not test_path(k)}
        old.update(read_tree(repo, t, [k for k in t.entries if test_path(k)]))
        plan = Plan(
            z["target"],
            operator=z["operator"],
            tests=tuple(z["tests"]),
            sites=(z["site"],),
            edit=None if z.get("standard") else z,
            timeout=160,
        )
        raw = new[plan.target]
        if hashlib.sha256(raw).hexdigest() != z["source_sha256"]:
            raise ValueError("digest mismatch")
        items = (
            [edits.mutation(plan.target, raw, z)]
            if plan.edit
            else [x for x in generate(raw, operator=plan.operator) if x.line == z["site"]]
        )
        mutants = [
            (key_of([plan.target, m.summary(), m.replacement.hex()])[:24], m) for m in items
        ]
        for method in METHODS:
            file = a.out / f"{name}.{method}.json"
            if file.exists():
                raise FileExistsError(file)
            data = {
                "project": name,
                "method": method,
                "inputs": {
                    k: z[k]
                    for k in (
                        "project",
                        "base",
                        "head",
                        "operator",
                        "tests",
                        "site",
                        "target",
                        "source_sha256",
                    )
                },
                "signatures": [tree_signature(old), tree_signature(new)],
                "mutants": {
                    uid: dict(m.summary(), sha256=hashlib.sha256(m.apply(raw)).hexdigest())
                    for uid, m in mutants
                },
                "versions": {
                    k: meta.version(k)
                    for k in ("pytest", "pytest-testmon", "coverage", "pretend")
                },
                "python": sys.version.split()[0],
                "platform": sys.platform,
                "scopeaudit": __version__,
            }
            start = perf_counter()
            try:
                if method in ("full", "adaptive"):
                    states, records, details = native((old, new), plan, method)
                else:
                    states, records, details = extern(source, (old, new), plan, method, mutants)
                data.update(
                    seconds=round(perf_counter() - start, 6),
                    states=states,
                    records=records,
                    details=details,
                    runs=len(records),
                    initial_s=round(sum(x["seconds"] for x in records[:2]), 6),
                    cases=sum(x["passed"] + x["failed"] + x["skipped"] for x in records),
                )
            except (ValueError, RuntimeError, OSError) as exc:
                data.update(error=type(exc).__name__, seconds=round(perf_counter() - start, 6))
            with file.open("x", encoding="utf8") as f:
                json.dump(data, f, indent=2)
            print(name, method, data.get("states", data.get("error")), flush=True)


if __name__ == "__main__":
    main()

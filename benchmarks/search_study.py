"""Fresh local runs versus bounded compensation search. Use only reviewed Git snapshots."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def execute(repo, row, plan):
    from scopeaudit.prove import compare_mutants, prove

    if not row.get("zoneinfo_data"):
        return prove(repo, row["base"], row["head"], plan, trust=True)
    if row["project"] != "dateutil":
        raise ValueError("Unexpected data dependency")
    from field_b.replay import digest, load

    (old, new), changes = load(repo, row["head"], row["base"])
    package = importlib.metadata.distribution("python-dateutil")
    name = "dateutil/zoneinfo/dateutil-zoneinfo.tar.gz"
    data = package.locate_file(name).read_bytes()
    if digest(data) != row["zoneinfo_data"]:
        raise ValueError("Wrong timezone database")
    old["src/" + name] = new["src/" + name] = data
    result = compare_mutants(old, new, plan)
    result.update(
        base=row["base"],
        head=row["head"],
        target=plan.target,
        operator=plan.operator,
        selector=list(plan.tests),
        sites=plan.sites,
        timeout=plan.timeout,
        plugins=list(plan.plugins),
        zoneinfo_data=digest(data),
        tests_changed=len(changes),
    )
    return result


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path, nargs="+")
    p.add_argument("--previous", type=Path, help="path to an unpacked v0.6 source tree")
    p.add_argument("--mode", choices=("v6", "ranked", "path", "local"), required=True)
    p.add_argument("--manifest", type=Path, default=ROOT / "benchmarks/field_d/search.json")
    p.add_argument("--case", action="append")
    p.add_argument("--budget", type=int, default=3)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--trust", action="store_true")
    args = p.parse_args()
    if not args.trust:
        p.error("review all tests and fault definitions before --trust")
    source = (
        args.previous.resolve()
        if args.mode == "v6" and args.previous
        else (None if args.mode == "v6" else ROOT)
    )
    if not source:
        p.error("--previous is required for v6")
    sys.path.insert(0, str(source / "src"))
    import pytest

    import scopeaudit
    from scopeaudit.prove import Plan

    if scopeaudit.__version__ != ("0.6.0" if args.mode == "v6" else "0.7.0"):
        raise ValueError("Wrong version")
    chosen = json.loads(args.manifest.read_bytes())
    if args.case and set(args.case) - {x["name"] for x in chosen}:
        raise ValueError("unknown case")
    args.out.mkdir(parents=True, exist_ok=True)
    for row in chosen:
        if args.case and row["name"] not in args.case:
            continue
        project = row["project"]
        repo = next(base / project for base in args.repos if (base / project / ".git").exists())
        if not row["name"].replace("-", "").isalnum():
            raise ValueError("Invalid name")
        dst = args.out / (row["name"] + "." + args.mode + ".json")
        if dst.exists():
            raise FileExistsError(dst)
        edit = row.get("edit")
        target = edit or row
        params = {}
        if args.mode in ("ranked", "path"):
            params.update(
                search_limit=args.budget,
                search_order=args.mode,
                search_roots=tuple(row.get("search_roots", [])),
            )
        plan = Plan(
            target["target"],
            operator=target["operator"],
            sites=(target["site"],),
            edit=edit,
            tests=tuple(row["tests"]),
            plugins=tuple(row.get("plugins", [])),
            timeout=row.get("timeout", 135),
            **params,
        )
        start = time.perf_counter()
        r = execute(repo, row, plan)
        r.update(
            wall_s=round(time.perf_counter() - start, 4),
            project=project,
            case=row["name"],
            mode=args.mode,
            version=scopeaudit.__version__,
            pytest=pytest.__version__,
            python=sys.version.split()[0],
        )
        dst.write_text(json.dumps(r, indent=2), encoding="utf8")
        print(
            row["name"],
            r["status"],
            [
                (c.get("status"), c.get("module"), c.get("rank"))
                for c in [z.get("compensation", {}) for z in r["results"]]
            ],
            flush=True,
        )


if __name__ == "__main__":
    run()

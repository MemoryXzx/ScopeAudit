"""Recheck a fixed selection of prior positive and negative examples on this RC."""

import argparse
import json
import sys
import time
from pathlib import Path

from search_study import execute

ROOT = Path(__file__).resolve().parents[1]
PANEL = {
    "search": (
        "double-warning",
        "cli-code",
        "factory-hook",
        "typing-overload",
        "cell-range",
        "extensionless",
        "stable-merge",
    ),
    "controls": ("factory-context", "comb-count", "awareness-file"),
}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("repos", type=Path, nargs="+")
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--environment", choices=("311", "314"), required=True)
    cli.add_argument("--case", choices=sum(PANEL.values(), ()), action="append")
    cli.add_argument(
        "--trust",
        action="store_true",
        help="permit executing reviewed project snapshots in a separate environment",
    )
    cli.add_argument(
        "--expanded", action="store_true", help="replay only the two historical wider selectors"
    )
    args = cli.parse_args()
    if not args.trust:
        cli.error("Running the historical project tests requires --trust")
    if args.environment != f"{sys.version_info.major}{sys.version_info.minor}":
        cli.error(
            "use the matching interpreter and benchmarks/field_d/environments requirements"
        )
    sys.path.insert(0, str(ROOT / "src"))
    import pytest

    import scopeaudit
    from scopeaudit.prove import Plan

    if scopeaudit.__version__ != "1.0.0rc1":
        cli.error("Expected 1.0.0rc1")
    args.out.mkdir(parents=True, exist_ok=True)
    tasks = []
    for group, cases in PANEL.items():
        rows = json.loads((ROOT / "benchmarks/field_d" / f"{group}.json").read_bytes())
        for name in cases:
            row = next(r for r in rows if r["name"] == name)
            if args.expanded:
                if name not in {"extensionless", "double-warning"}:
                    continue
                old = json.loads((ROOT / "docs/evidence/v7/cases.json").read_bytes())
                expansion = next(r for r in old if r["name"] == name)["widths"][0]
                row = {**row, "tests": expansion["selector"], "timeout": 200}
            if row["environment"] == args.environment and (not args.case or name in args.case):
                tasks.append((group, row))
    if not tasks or args.case and {x["name"] for _, x in tasks} != set(args.case):
        cli.error("No matching case in this environment")
    for group, row in tasks:
        start = time.perf_counter()
        name = row["name"]
        if args.expanded:
            group = "expanded"
        dst = args.out / (name + (".expanded" if args.expanded else "") + ".json")
        if dst.exists():
            raise FileExistsError(dst)
        repo = next(
            p / row["project"] for p in args.repos if (p / row["project"] / ".git").exists()
        )
        target = row.get("edit", row)
        plan = Plan(
            target["target"],
            operator=target["operator"],
            sites=(target["site"],),
            edit=row.get("edit"),
            tests=tuple(row["tests"]),
            plugins=tuple(row.get("plugins", [])),
            timeout=row.get("timeout", 135),
            search_limit=3 if group == "search" else 0,
            search_order="ranked",
            search_roots=tuple(row.get("search_roots", [])),
        )
        result = execute(repo, row, plan)
        result.update(
            case=name,
            group=group,
            version=scopeaudit.__version__,
            project=row["project"],
            pytest=pytest.__version__,
            python=sys.version.split()[0],
            wall_s=round(time.perf_counter() - start, 4),
        )
        with dst.open("x", encoding="utf8", newline="\n") as fp:
            json.dump(result, fp, indent=2)
        print(
            name,
            result["status"],
            [x.get("compensation", {}).get("status") for x in result["results"]],
            flush=True,
        )


if __name__ == "__main__":
    main()

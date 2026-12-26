"""Plan a one-module baseline. Prefer a matching test name, break ties by path.

The planner reads the target tree and local old witnesses only. To replay a
choice use search_study.py with this manifest, --mode ranked and --budget 1.
An explicit root selects only that file. An empty pool retains its initial roots.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
F = ROOT / "benchmarks/field_d"


def choose(repo, x):
    from scopeaudit.compensation import Index
    from scopeaudit.prove import Plan, read_tree, tree

    report = json.loads((F / "results" / (x["name"] + ".local.json")).read_bytes())
    (row,) = [v for v in report["results"] if v["outcome"] == "loss"]
    if report["head"] != x["head"] or report["selector"] != x["tests"]:
        raise ValueError("Mismatched local evidence")
    view = tree(repo, x["head"])
    files = read_tree(repo, view, [p for p in view.entries if p.endswith(".py")])
    plan = Plan(
        report["target"], tests=tuple(x["tests"]), search_roots=tuple(x.get("search_roots", []))
    )
    index = Index(files, plan)
    names = {v.partition("[")[0].split("::")[-1] for v in row["old_witnesses"]}
    # A partially selected file contains the original name by construction.
    # Treat it as an ordinary fallback, just like the production matcher.
    partial = {v.partition("::")[0] for v in x["tests"] if "::" in v}
    matched = sorted(
        p for p in index.candidates if p not in partial and index.units[p].tests & names
    )
    targets = matched or sorted(index.candidates)
    return dict(
        x,
        search_roots=targets[:1] or x.get("search_roots", []),
        baseline={
            "first": targets[0] if targets else None,
            "matching_modules": len(matched),
            "pool": len(index.candidates),
        },
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", nargs="+", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    sys.path.insert(0, str(ROOT / "src"))
    rows = []
    for part in ("search", "remainder", "followup"):
        for x in json.loads((F / (part + ".json")).read_bytes()):
            repo = next(
                d / x["project"] for d in args.repos if (d / x["project"] / ".git").is_dir()
            )
            rows.append(choose(repo, x))
    with args.out.open("x", encoding="utf8", newline="\n") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()

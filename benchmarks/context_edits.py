"""Secondary end-to-end file analysis with exact localization of findings."""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

from restore_edits import DATA, blobs, restore


def one(r, roots):
    from scopeaudit.facts import parse
    from scopeaudit.oracle import analyze, priority
    from scopeaudit.static import compare_sources

    a, b = blobs(roots, r)
    restore(r, a, b)
    name = r["path"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        old, new = parse(name, a), parse(name, b)
        result = compare_sources({name: old}, {name: new})
        points = [
            {"path": name, **x}
            for x in analyze(a, b)
            if x["test"] == r["test"]
            and x["previous_line"] == r["old"]
            and x["line"] == r["new"]
        ]
    hits = [
        x
        for x in result["findings"]
        if x["test"] == r["test"]
        and (
            x["previous_line"] == r["old"]
            or (r["bucket"] != "deleted" and x["line"] == r["new"])
        )
    ]
    return {
        "partial": result["status"] == "PARTIAL",
        "high": any(x["severity"] == "high" for x in hits),
        "directional": priority({"findings": hits}, points),
        "change": points[0]["relation"] if points else None,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", nargs="+", type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    sys.path.insert(0, str(DATA.parents[2] / "src"))
    rows = json.loads((DATA / "edits.json").read_bytes())
    results = {}
    for r in rows:
        if r["split"] == "holdout":
            results[r["id"]] = one(r, args.repos)
    with args.out.open("x", encoding="utf8") as f:
        json.dump(results, f, indent=2)
    print("Replayed", len(results), "pairs of full files")


if __name__ == "__main__":
    main()

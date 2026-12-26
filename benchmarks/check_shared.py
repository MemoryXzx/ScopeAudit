"""Check consistency of the fast review path against frozen, unshared AST predictions."""

import argparse
import json
import sys
import warnings
from collections import defaultdict
from pathlib import Path

from file_study import checked_sources, project


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", nargs="+", type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    base = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(base / "src"))
    from scopeaudit.file_review import FileCache
    from scopeaudit.oracle import priority
    from scopeaudit.static import compare_sources

    v = base / "docs/evidence/v9/final"
    truth = json.loads((v / "unseen-v9.json").read_bytes())["predictions"]
    queue = json.loads((v / "queue-v9.json").read_bytes())["files"]
    groups = defaultdict(list)
    for x in json.loads((v / "unseen.json").read_bytes()):
        groups[x["project"]].append(x)
    cache = FileCache()
    data = {}
    for name, rows in groups.items():
        for x, a, b in checked_sources(project(args.repos, name), rows):
            f = x["path"]
            k = x["id"]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                cold = cache.review(f, a, b, True)
                warm = cache.review(f, a, b, True)
            if cold != warm:
                raise ValueError("cache changed the file evidence: " + k)
            all_rows = [{"path": f, **z} for z in warm["predicate_changes"]]
            raw = compare_sources({f: warm["old"]}, {f: warm["new"]})
            hits = [
                t
                for t in raw["findings"]
                if t["test"] == x["test"]
                and (
                    t.get("previous_line") == x["old"]
                    or (x["bucket"] != "deleted" and t.get("line") == x["new"])
                )
            ]
            points = [
                z
                for z in all_rows
                if z["test"] == x["test"]
                and z["previous_line"] == x["old"]
                and z["line"] == x["new"]
            ]
            c = priority({"findings": hits}, points)
            all_decision = priority(raw, all_rows)
            if c != truth[k]["directional"] or all_decision != queue[k]["directional"]:
                raise ValueError("shared and unshared predictions differ: " + k)
            data[k] = [c, all_decision]
    with args.out.open("x", encoding="utf8") as out:
        json.dump(
            {"observations": data, "hits": cache.hits, "misses": cache.misses}, out, indent=2
        )
    print(len(data), cache.hits, cache.misses)


if __name__ == "__main__":
    main()

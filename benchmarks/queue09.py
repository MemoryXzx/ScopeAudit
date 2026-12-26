"""Count directional review flags anywhere in a file. Unlabelled edits are not false positives."""

import argparse
import json
import sys
import warnings
from collections import defaultdict
from pathlib import Path

from file_study import checked_sources, project


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path, nargs="+")
    p.add_argument("--source", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    opts = p.parse_args()
    d = Path(__file__).resolve().parents[1] / "docs/evidence/v9/final"
    root = (opts.source / "src").resolve()
    sys.path.insert(0, str(root))
    import scopeaudit
    from scopeaudit.facts import parse
    from scopeaudit.oracle import analyze, priority
    from scopeaudit.static import compare_sources

    if not Path(scopeaudit.__file__).is_relative_to(root):
        raise ValueError("wrong module")
    groups = defaultdict(list)
    for r in json.loads((d / "unseen.json").read_bytes()):
        groups[r["project"]].append(r)
    records = {}
    for name, rows in groups.items():
        for r, a, b in checked_sources(project(opts.repos, name), rows):
            f = r["path"]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                diff = compare_sources({f: parse(f, a)}, {f: parse(f, b)})
                changes = [dict(path=f, **v) for v in analyze(a, b)]
            records[r["id"]] = {
                "directional": priority(diff, changes),
                "high": bool(diff["counts"]["high"]),
                "findings": len(diff["findings"]),
            }
    with opts.out.open("x", encoding="utf8") as out:
        json.dump({"version": scopeaudit.__version__, "files": records}, out, indent=2)


if __name__ == "__main__":
    main()

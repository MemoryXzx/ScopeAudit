"""Secondary localization check. Only read Git blobs for already known dynamic witnesses."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path, nargs="+")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "src"))
    from scopeaudit.gitdiff import review

    cases = json.loads((root / "docs/evidence/v6/cases.json").read_bytes())
    out = []
    for c in cases:
        if c["status"] != "LOSS":
            continue
        repo = next(
            p / c["project"] for p in args.repos if (p / c["project"] / ".git").is_dir()
        )
        d = review(repo, c["base"], c["head"], witness=True)
        expected = {node.split("[", 1)[0] for node in c["witnesses"]}
        found = [r for r in d["findings"] if r["path"] + "::" + r["test"] in expected]
        keys = [r for r in d["predicate_changes"] if r["path"] + "::" + r["test"] in expected]
        out.append(
            {
                "id": c["id"],
                "status": d["status"],
                "all_findings": len(d["findings"]),
                "localized": [{"rule": r["rule"], "severity": r["severity"]} for r in found],
                "directions": [r["relation"] for r in keys],
            }
        )
    with args.out.open("x", encoding="utf8") as f:
        json.dump(out, f, indent=2)


if __name__ == "__main__":
    main()

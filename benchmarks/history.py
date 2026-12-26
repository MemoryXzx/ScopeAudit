"""Re-run a fixed, non-random sample of Git changes. Does not execute the projects."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from scopeaudit.gitdiff import review
from scopeaudit.gitio import git


def sample(root: Path, start: str, limit: int = 10):
    """At most limit non-merge commits with a parent that touched Python tests."""
    history = git(
        root,
        "log",
        f"-n{limit}",
        "--no-merges",
        "--format=%H %P",
        start,
        "--",
        "tests/*.py",
        "testing/*.py",
        "test_*.py",
        "*_test.py",
    ).decode()
    results = []
    for line in history.splitlines():
        if len(line.split()) != 2:
            continue
        current, parent = line.split()
        report = review(root, parent, current, witness=True)
        findings = report["findings"]
        results.append(
            {
                "base": parent,
                "head": current,
                "status": report["status"],
                "counts": report["counts"],
                "rules": dict(Counter(item["rule"] for item in findings)),
                "files": len(report["files"]),
                "bounded_priority": report["bounded_priority"],
                "witnesses": report["witnesses"],
                "local_checks": report["local_checks"],
            }
        )
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "repos", type=Path, help="folder containing local checkouts named after the projects"
    )
    p.add_argument(
        "--manifest",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "docs/evidence/refs.json",
    )
    args = p.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    reports = {}
    for name, info in manifest.items():
        reports[name] = sample(args.repos / name, info["tip"])
    print(json.dumps(reports, indent=2))


if __name__ == "__main__":
    main()

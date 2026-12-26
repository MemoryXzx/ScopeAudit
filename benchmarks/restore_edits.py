"""Rehydrate the two assertion lines from local Git objects; never import upstream code."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "docs/evidence/v5"


def project(roots, name):
    if not re.fullmatch(r"[\w.-]+", name) or name in (".", ".."):
        raise ValueError("invalid project")
    for root in roots:
        p = root / name
        if (p / ".git").is_dir():
            return p
    raise FileNotFoundError(name)


def blobs(roots, r):
    repo = project(roots, r["project"])
    if not re.fullmatch(r"[\w./-]+\.py", r["path"]) or ".." in Path(r["path"]).parts:
        raise ValueError("path")
    for name in ("base", "head"):
        rev = r[name]
        if not re.fullmatch(r"[0-9a-f]{40}", rev):
            raise ValueError("commit")
        yield subprocess.check_output(
            ["git", "-c", "core.fsmonitor=false", "cat-file", "blob", rev + ":" + r["path"]],
            cwd=repo,
            timeout=60,
        )


def restore(r, left, right):
    a = left.splitlines()[r["old"] - 1].decode().strip()
    b = "" if r["bucket"] == "deleted" else right.splitlines()[r["new"] - 1].decode().strip()
    key = hashlib.sha256(json.dumps([a, b]).encode()).hexdigest()
    if key != r["input_hash"]:
        raise ValueError(r["id"] + " changed input")
    return {"id": r["id"], "before": a, "after": b}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", nargs="+", type=Path)
    p.add_argument("--split", choices=["dev", "holdout"], required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    rows = [
        restore(r, *blobs(args.repos, r))
        for r in json.loads((DATA / "edits.json").read_bytes())
        if r["split"] == args.split
    ]
    with args.out.open("x", encoding="utf8") as f:
        json.dump(rows, f, indent=2)
    print(len(rows), "verified unlabeled pairs")


if __name__ == "__main__":
    main()

"""Replay case-specific product mutations against two authentic Git test snapshots."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def evaluate(root, info, strategy, audit):
    import pytest

    import scopeaudit
    from scopeaudit import prove
    from scopeaudit.gitio import git

    repo = root / info["project"]
    if not (repo / ".git").exists():
        repo = next(
            (
                root / p / info["project"]
                for p in ("v5repos", "upstream")
                if (root / p / info["project"] / ".git").exists()
            ),
            repo,
        )
    target = info["target"]
    content = git(repo, "show", info["head"] + ":" + target)
    if hashlib.sha256(content).hexdigest() != info["source_sha256"]:
        raise ValueError("target digest mismatch")
    plan = prove.Plan(
        target,
        operator=info["operator"],
        tests=tuple(info["tests"]),
        sites=(info["site"],),
        timeout=150,
        edit=None if info["standard"] else info,
    )
    report = prove.prove(
        repo,
        info["base"],
        info["head"],
        plan,
        trust=True,
        impact=strategy if strategy != "full" else False,
        audit=audit,
    )
    report.update(
        project=info["project"],
        case=info["name"],
        version=scopeaudit.__version__,
        pytest=pytest.__version__,
        python=sys.version.split()[0],
        source_sha256=info["source_sha256"],
    )
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument("--trust", action="store_true")
    p.add_argument("--manifest", type=Path, default=Path(__file__).with_name("cases.json"))
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--case", action="append")
    p.add_argument(
        "--strategy",
        choices=["full", "graph", "graph-auto", "adaptive"],
        default="full",
    )
    p.add_argument("--audit-full", action="store_true")
    args = p.parse_args()
    if not args.trust:
        p.error("Review both trusted snapshots before executing tests")
    if args.audit_full and args.strategy == "full":
        p.error("Choose a non-full strategy before using --audit-full")
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    rows = json.loads(args.manifest.read_bytes())
    args.out.mkdir(parents=True, exist_ok=True)
    if args.case and not set(args.case) <= {r["name"] for r in rows}:
        p.error("unknown case")
    for info in rows:
        if args.case and info["name"] not in args.case:
            continue
        if not info["name"].replace("-", "").isalnum():
            raise ValueError("Invalid case name")
        file = args.out / (info["name"] + ".json")
        if file.exists():
            raise FileExistsError(file)
        result = evaluate(args.repos, info, args.strategy, args.audit_full)
        with file.open("x", encoding="utf8") as f:
            json.dump(result, f, indent=2)
        print(
            info["name"],
            result["status"],
            result["counts"],
            [v["passed"] for v in result["clean"].values()],
            flush=True,
        )


if __name__ == "__main__":
    main()

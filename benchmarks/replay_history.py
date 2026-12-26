"""Run a preselected sequence of trusted upstream revisions against an uncached control."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from scopeaudit.prove import Plan, prove

MORE = [
    "dd6e15786a7a2e54a8b2086d0efc8487140e6de1",
    "4c42c04deca5fe4c5c023fad83713b2cec6b4a98",
    "e6c54e1da13799a3eb75298c2352f468a2ffcdd4",
    "75f207a98d8cdaa1f546fcd91588b18f8dc1ec5c",
]
IDNA = [
    "6204cbe343ef438df7c58bc80b94d0f960991d90",
    "b907913f854d26cc714f721c6c2cb626d41ac468",
    "ef30feeed3a758e96286fdab0315a551f7f5e7d6",
]
JOBS = [
    (
        "more-itertools",
        MORE,
        Plan(
            "more_itertools/more.py",
            (5107, 5107),
            "duplicate-items",
            timeout=120,
            tests=("tests/test_more.py::PowersetOfSetsTests",),
        ),
    ),
    (
        "idna",
        IDNA,
        Plan(
            "idna/core.py", (273, 273), "condition", timeout=120, tests=("tests/test_idna.py",)
        ),
    ),
]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path, help="directory containing the two Git clones")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument(
        "--trust", action="store_true", help="required: execute code in BOTH local repositories"
    )
    args = p.parse_args()
    if not args.trust:
        p.error("Review the pinned revisions and dependencies before using --trust.")
    args.out.mkdir(parents=True, exist_ok=True)
    for repo, history, plan in JOBS:
        with TemporaryDirectory() as directory:
            pairs = list(zip(history[:-1], history[1:], strict=True))
            for i, (a, b) in enumerate([*pairs, pairs[-1]]):
                kind = "cold" if not i else "repeat" if i == len(pairs) else "next"
                result = prove(
                    args.repos / repo,
                    a,
                    b,
                    plan,
                    trust=True,
                    incremental=True,
                    cache_dir=Path(directory),
                    audit=True,
                )
                row = {"repository": repo, "kind": kind, "index": i, "result": result}
                with (args.out / f"{repo}-{i}.json").open("x", encoding="utf-8") as f:
                    json.dump(row, f, ensure_ascii=False, indent=2)
                print(
                    repo,
                    kind,
                    b[:8],
                    result["status"],
                    result["audit"]["state"],
                    result["runs"],
                    "/",
                    result["audit"]["full_runs"],
                    flush=True,
                )


if __name__ == "__main__":
    main()

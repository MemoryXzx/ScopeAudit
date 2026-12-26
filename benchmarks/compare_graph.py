"""Fixed real Git snapshots. This runner executes tests; review them before --trust."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import pytest

from scopeaudit import __version__
from scopeaudit.prove import Plan, agreement, prove

MORE = (
    "more-itertools",
    "4c42c04deca5fe4c5c023fad83713b2cec6b4a98",
    "e6c54e1da13799a3eb75298c2352f468a2ffcdd4",
)
JOBS = {
    "iterators": (
        *MORE,
        Plan(
            "more_itertools/more.py",
            operator="condition",
            sites=(238, 4004, 4213, 4689),
            timeout=200,
        ),
    ),
    "idna": (
        "idna",
        "b907913f854d26cc714f721c6c2cb626d41ac468",
        "ef30feeed3a758e96286fdab0315a551f7f5e7d6",
        Plan(
            "idna/core.py",
            operator="condition",
            sites=(202, 273, 358, 411),
            tests=("tests/test_idna.py",),
            timeout=120,
        ),
    ),
    "six": (
        "six",
        "40d248e516ae9bb32221a417de49a3d2fd9e39c1",
        "ebd9b3af90247b8858d415a05e96e9ee61e48d07",
        Plan("six.py", operator="condition", sites=(869, 890, 971), timeout=120),
    ),
    "sensitivity": (
        *MORE,
        Plan(
            "more_itertools/more.py",
            operator="duplicate-items",
            sites=(5107,),
            tests=("tests/test_more.py::PowersetOfSetsTests",),
            timeout=120,
        ),
    ),
}
# The warm rows always follow a matching cold run in separate, clean caches.
GROUPS = [
    ("full",),
    ("direct",),
    ("prefix",),
    ("graph",),
    ("auto",),
    ("history-cold", "history-warm"),
    ("hybrid-cold", "hybrid-warm"),
]


def single(repo: Path, a: str, b: str, plan: Plan, mode: str, folder: Path):
    history = mode.startswith(("history", "hybrid"))
    selector = {
        "direct": "direct",
        "prefix": "prefix",
        "graph": "graph",
        "auto": "graph-auto",
    }.get(mode, False)
    if mode.startswith("hybrid"):
        selector = "graph"
    start = perf_counter()
    info = prove(
        repo,
        a,
        b,
        plan,
        trust=True,
        incremental=history,
        impact=selector,
        audit=mode == "direct",
        cache_dir=folder / mode.split("-")[0] if history else None,
    )
    end = perf_counter()
    if mode == "direct":
        # Keep the built-in mandatory reference and its timing separately.
        info["candidate_status"] = info["audit"]["candidate_status"]
    info["wall_with_extra_audit_s"] = round(end - start, 4)
    return info


def run(repo_root: Path, case: str, out: Path, reverse: bool):
    directory, a, b, plan = JOBS[case]
    path = out / (case + ("-reverse" if reverse else ""))
    path.mkdir(parents=True, exist_ok=False)
    groups = GROUPS[::-1] if reverse else GROUPS
    data = {}
    with TemporaryDirectory(prefix="scope-compare-") as temp:
        for group in groups:
            for variant in group:
                r = single(repo_root / directory, a, b, plan, variant, Path(temp))
                (path / (variant + ".json")).write_text(
                    json.dumps(r, indent=2), encoding="utf8"
                )
                data[variant] = r
                print(
                    case,
                    variant,
                    r["status"],
                    r["counts"],
                    r["case_reports"],
                    r["runs"],
                    r["elapsed_s"],
                    flush=True,
                )
    if "full" not in data:
        return None
    ref = data["full"]
    scores = {}
    for mode, r in data.items():
        candidate = {**r, "status": r.get("candidate_status", r["status"])}
        audit = agreement(candidate, ref)
        scores[mode] = {
            "time": r["elapsed_s"],
            "wall": r["wall_with_extra_audit_s"],
            "processes": r["runs"],
            "cases": r["case_reports"],
            "verdict": candidate["status"],
            "state": audit["state"],
            "different_controls": audit["different_controls"],
            "different_witnesses": audit["different_witnesses"],
            "differences": audit["differences"],
            "strategy": r["strategy"],
            "outcomes": {x["id"]: x["outcome"] for x in r["results"]},
        }
    facts = {
        "name": case,
        "project": directory,
        "base": a,
        "head": b,
        "scopeaudit": __version__,
        "python": sys.version.split()[0],
        "pytest": pytest.__version__,
        "platform": sys.platform,
        "n": ref["clean"]["old"]["passed"] + ref["clean"]["old"]["skipped"],
        "target": plan.target,
        "sites": list(plan.sites),
        "operator": plan.operator,
        "tests": plan.tests,
        "execution_order": list(data),
        "rows": scores,
    }
    (path / "matrix.json").write_text(json.dumps(facts, indent=2), encoding="utf8")
    return facts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repos", type=Path)
    p.add_argument("--trust", action="store_true")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--case", action="append", choices=list(JOBS))
    p.add_argument(
        "--reverse",
        action="store_true",
        help="reverse strategy blocks, keeping warm runs after cold ones",
    )
    p.add_argument(
        "--history-pair",
        action="store_true",
        help="rerun just the full-history cold/warm pair in a new directory",
    )
    args = p.parse_args()
    if args.history_pair:
        GROUPS[:] = [("history-cold", "history-warm")]
    if not args.trust:
        p.error("review both revisions and dependencies before passing --trust")
    for k in args.case or JOBS:
        run(args.repos, k, args.out, args.reverse)


if __name__ == "__main__":
    main()

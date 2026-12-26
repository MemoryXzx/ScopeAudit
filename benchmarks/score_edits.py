"""Blind predictions for isolated real test edits. Do not pass labels to the detector."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def fragment(check):
    if "\n" in check or "\r" in check:
        raise ValueError("Expected one assertion or context manager")
    return (
        "def test_change(self):\n    "
        + (check or "pass")
        + ("\n        pass" if check.startswith("with ") else "")
        + "\n"
    ).encode("utf-8")


def predict(row, legacy):
    from scopeaudit.facts import parse
    from scopeaudit.static import compare_sources

    left, right = fragment(row["before"]), fragment(row["after"])

    def facts(content):
        return {"test_case.py": parse("test_case.py", content)}

    report = compare_sources(facts(left), facts(right))
    if report["status"] == "PARTIAL":
        raise ValueError("Unparsable fragment")
    high = bool(report["counts"]["high"])
    if legacy:
        from scopeaudit.local import local_search
        from scopeaudit.witness import priority, search

        local = local_search(left, right)
        overall = search(left, right)
        return {
            "high": high,
            "high_or_example": high or any(r["lost"] for r in local + overall),
            "bounded_priority": priority(report, overall),
            "review": report["status"] == "REVIEW",
            "rules": [p["rule"] for p in report["findings"]],
        }
    from scopeaudit import oracle

    changes = oracle.analyze(left, right)
    return {
        "directional": oracle.priority(report, changes),
        "raw_high": high,
        "change": changes[0] if changes else None,
        **{
            "no_" + k: oracle.priority(report, changes, skip=k)
            for k in ("text", "message", "scalar", "exception", "identity")
        },
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--legacy", type=Path, help="local unpacked 0.4.0 release")
    args = p.parse_args()
    root = args.legacy if args.legacy else Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "src"))
    import scopeaudit

    if scopeaudit.__version__ != ("0.4.0" if args.legacy else "0.5.0"):
        raise ValueError("wrong source")
    data = json.loads(args.inputs.read_bytes())
    out = {}
    for row in data:
        if set(row) & {"label", "weakened", "gold", "reference"}:
            raise ValueError("use unlabeled inputs")
        if row["id"] in out:
            raise ValueError("duplicate id")
        out[row["id"]] = {
            "input_hash": hashlib.sha256(
                json.dumps([row["before"], row["after"]]).encode()
            ).hexdigest(),
            **predict(row, bool(args.legacy)),
        }
    with args.out.open("x", encoding="utf8") as f:
        json.dump(out, f, indent=2)
    print(scopeaudit.__version__, len(out), "predictions saved")


if __name__ == "__main__":
    main()

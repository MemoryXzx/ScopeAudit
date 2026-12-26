"""Produce predictions with an independently installed v0.2 wheel.

Run this under the legacy interpreter with only the label-free export as input.
"""

import json
import sys
from pathlib import Path

from scopeaudit import __version__
from scopeaudit.facts import parse
from scopeaudit.static import compare_sources


def legacy(item):
    name = "test_case.py"
    a = parse(name, item["before"].encode())
    b = parse(name, item["after"].encode())
    result = compare_sources({name: a}, {name: b})
    if result["status"] == "PARTIAL":
        raise ValueError("unscored example")
    return result["status"] == "REVIEW"


if __name__ == "__main__":
    if __version__ != "0.2.0":
        raise RuntimeError("Use v0.2.0 to obtain the legacy baseline")
    cases = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["cases"]
    if not all(set(c) == {"id", "before", "after"} for c in cases):
        raise ValueError("Expected unlabeled input")
    print(json.dumps({r["id"]: legacy(r) for r in cases}, sort_keys=True, indent=2))

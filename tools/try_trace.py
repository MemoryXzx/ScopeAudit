"""Demonstrate a removed check on a small self-contained pair. No Git checkout required."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scopeaudit.auto_report import lines, render
from scopeaudit.automatic import Options, verify_pair
from scopeaudit.gitdiff import compare_contents
from scopeaudit.prove import ReplayPair

PRODUCT = b"""def shipping(amount):
    return rates["local"](amount)


def local(amount):
    return amount + 2


rates = {"local": local}
"""
KEPT = b"""from billing import shipping


def test_positive():
    assert shipping(5) > 0
"""
REMOVED = b"""

def test_exact_fee():
    assert shipping(5) == 7
"""


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--lang", choices=("en", "zh"), default="en")
    cli.add_argument(
        "--trust-example", action="store_true", help="run only the bundled example tests"
    )
    args = cli.parse_args()
    if args.out.exists():
        cli.error("Pick a new directory")
    old, new = {"tests.py": KEPT + REMOVED}, {"tests.py": KEPT}
    pair = ReplayPair(
        "before",
        "after",
        {**old, "billing.py": PRODUCT},
        {**new, "billing.py": PRODUCT},
        1,
        set(),
    )
    rv = compare_contents(old, new, pair.base, pair.head, witness=True, lang=args.lang)
    with tempfile.TemporaryDirectory(prefix="scopeaudit-trace-") as tmp:
        result = verify_pair(
            Path(tmp),
            rv,
            pair,
            (),
            Options(trace=True, limit=4, stop_on_loss=True),
            args.trust_example,
            time.perf_counter(),
        )
    if args.trust_example:
        if result["status"] != "LOSS" or not result["auto"]["trace"].get("nested"):
            raise RuntimeError("Expected a recorded nested call and a reproduced local loss")
    elif result["runs"]:
        raise RuntimeError("The preview must run no tests")
    args.out.mkdir(parents=True, exist_ok=False)
    for name, source in [
        ("before.py", KEPT + REMOVED),
        ("after.py", KEPT),
        ("billing.py", PRODUCT),
    ]:
        (args.out / name).write_bytes(source)
    (args.out / "trace.html").write_text(render(result), encoding="utf8")
    (args.out / "trace.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print("\n".join(lines(result)))
    print(args.out / "trace.html")


if __name__ == "__main__":
    main()

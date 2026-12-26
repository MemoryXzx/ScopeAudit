"""A deliberate order-dependence counterexample. No external repositories."""

from __future__ import annotations

import json

from scopeaudit.prove import Plan, compare_mutants

RULE = b"def ok(x):\n    return x>=60\n"


def example(value: int) -> dict[str, bytes]:
    code = f"""from grade import ok
sample = 60

def test_prepare():
    global sample
    sample = {value}

def test_grade():
    assert ok(sample)

def test_aux1(): pass
def test_aux2(): pass
def test_aux3(): pass
def test_aux4(): pass
"""
    return {"grade.py": RULE, "test_grade.py": code.encode()}


def main():
    results = {}
    for mode in ("direct", "prefix"):
        report = compare_mutants(
            example(60), example(61), Plan("grade.py"), impact=mode, audit=True
        )
        results[mode] = report
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()

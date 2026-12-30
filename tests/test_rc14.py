"""RC1 contracts. Fixture code is generated here. No external checkouts."""

import ast
import hashlib
import json
from dataclasses import replace

import pytest

from scopeaudit import scheduling
from scopeaudit._effects import BITS, OPS, effects
from scopeaudit.automatic import Options, verify_pair
from scopeaudit.directed import drift
from scopeaudit.gitdiff import compare_contents
from scopeaudit.gitio import InputError
from scopeaudit.prove import Plan, ReplayPair, compare_mutants, validate


@pytest.mark.parametrize(
    "a,b,want",
    [
        ("assert 1 < f() <= 3", "assert 1 <= f() <= 3", "bound-offset"),
        ("assert 3.4 > y", "assert 4.1 > y", "bound-offset"),
        ("assert 2 <= len(x) <= 4", "assert 2 <= len(x) <= 5", "extend-length"),
        ("assert len(x)==3", "assert len(x)<=3", "truncate-sequence"),
        ("self.assertGreater(n,9)", "self.assertGreaterEqual(n,9)", "bound-offset"),
        ("assert a==9", "assert b>8", None),
        ("assert x!=9", "assert x!=10", None),
        ("assert x>=1", "assert x>1", None),
        ("assert x>=1", "assert x<=10", None),
        ("assert x==1", "assert x==1", None),
        ("assert x<1e130", "assert x<1e170", None),
        ("assert x<99", "assert x<obj()", None),
        ("assert 2<x<y", "assert 2<=x<y", None),
    ],
)
def test_symbolic_offset(a, b, want):
    hint = drift(ast.parse(a).body[0], ast.parse(b).body[0])
    assert (hint and hint[0]) == want
    if hint:
        assert "f()" not in hint[1] and "obj" not in hint[1]
        ast.parse(hint[1], mode="eval")


@pytest.mark.parametrize(
    "sample,inert,op",
    [
        ("a?v", "a", "drop-query"),
        ("a#x", "a", "drop-fragment"),
        ("a.txt", "a", "drop-extension"),
        ("a,b", "abc", "first-field"),
        ("a\\b", "a/b", "path-separator"),
        ("a-b", "a_b", "hyphen"),
        ("a//b", "a/b", "collapse-slash"),
        ("T1", "1", "drop-time"),
        (0.123456, 0.2, "whole-seconds"),
        (257, 255, "truncate-byte"),
        ((0, 2), (0,), "first-element"),
        (["x", 0], [], "first-element"),
        (("a", "a"), ("a", "b"), "unique-pairs"),
        (b"a ", b"abc", "bytes-strip"),
        ({"a": None}, {"a": False}, "omit-null"),
    ],
)
def test_exact_types(sample, inert, op):
    first = effects(sample)
    second = effects(inert)
    assert first[0] & second[0] & first[1] & ~second[1] & BITS[op]
    template = next(o.transform for o in OPS if o.name == op)
    assert template.count("$") == 1
    ast.parse(template.replace("$", "x"), mode="eval")


def model():
    return {
        "candidates": ["slow", "fast", "unique", "worker"],
        "legacy_order": ["slow", "fast", "unique", "worker"],
        "hit_lines": {"slow": {"s.py": [10]}, "fast": {"s.py": [10]}, "unique": {"s.py": [20]}},
        "deferred": ["unmeasured"],
        "untraced_workers": ["worker"],
        "schedule": {
            "cost_ms": {"slow": 700, "fast": 3, "unique": 3},
            "semantic": {},
            "group": {},
        },
    }


def test_adaptive_plan_and_bounded_retry():
    data = model()
    res = scheduling.plan(data, "adaptive", 4, 12, True)
    assert res["planned"] == ["unique", "fast"] and res["estimated_known_ms"] == 12
    assert res["unknown_costs"] == 2
    assert scheduling.plan(data, "adaptive", 1, 2)["planned"] == []
    assert scheduling.plan(data, "legacy", 1, None)["planned"] == ["slow"]
    assert scheduling.plan(data, "no-cost", 2, None)["planned"] == ["unique", "slow"]
    for key in scheduling.STRATEGIES:
        seq = scheduling.plan(data, key, 10, None, True)["planned"]
        assert sorted(seq) == sorted(data["candidates"] + data["deferred"])
        assert seq[-2:] == ["worker", "unmeasured"]


def test_legacy_or_unknown_times():
    with pytest.raises(InputError):
        scheduling.plan({"candidates": ["t"]}, "adaptive", 4, 10)
    with pytest.raises(InputError):
        scheduling.plan(model(), "wrong", 4, None)
    assert scheduling.plan({"candidates": ["t"]}, "adaptive", 4, None)["strategy"] == "legacy"


def sample(other=b"def test_more(): assert True\n"):
    product = b"def fee(x):\n    return float(x)\n"
    code = b"from app import fee\ndef test_price():\n    a=fee(5)\n    assert a == 5\n"
    left = {"app.py": product, "test_fee.py": code, "test_more.py": other}
    right = {**left, "test_fee.py": code.replace(b"a == 5", b"a >= 5")}
    edit = {
        "target": "app.py",
        "site": 2,
        "source_sha256": hashlib.sha256(product).hexdigest(),
        "before": "float(x)",
        "after": "float(x)+1",
        "operator": "increment",
    }
    return left, right, Plan("app.py", tests=("test_fee.py",), edit=edit, project_limit=1)


@pytest.mark.parametrize(
    "other,status",
    [
        (b"def test_more(): assert 2+2==4\n", "PROJECT_LOSS"),
        (b"from app import fee\ndef test_other(): assert fee(5)==5\n", "OTHER_TEST_CAUGHT"),
        (b"def unrelated(): pass\n", "NO_EXPANSION"),
        (b"def test_broken(): assert False\n", "INCONCLUSIVE"),
        (
            b"from app import fee\ndef test_raises():\n    if fee(5)>5: raise ValueError\n",
            "INCONCLUSIVE",
        ),
    ],
)
@pytest.mark.integration
def test_project_verdict(other, status):
    data = compare_mutants(*sample(other))
    assert data["status"] == "LOSS"
    proof = data["results"][0]["project"]
    assert proof["status"] == status and proof["runs"] + 8 == data["runs"]
    assert data["project"]["counts"] == {status: 1}


@pytest.mark.integration
def test_partial_is_distinct():
    a, b, p = sample()
    a["test_bad.py"] = b["test_bad.py"] = b"raise RuntimeError()\n"
    d = compare_mutants(a, b, p)
    assert d["project"]["counts"] == {"PARTIAL_LOSS": 1}
    assert d["runs"] == 18


def test_no_scope_or_invalid_budget():
    _, _, plan = sample()
    for bad in (
        replace(plan, tests=()),
        replace(plan, project_limit=9),
        replace(plan, project_limit=True),
    ):
        with pytest.raises(InputError):
            validate(bad)


def test_offline_advice_and_project_preview(tmp_path):
    from time import perf_counter

    a, b, _ = sample()
    s = compare_contents(a, b, "L", "R", lang="zh")
    tip = s["signals"][0]["repair"]
    assert "边界" in tip["advice"] and tip["line"] == 4 and not tip["automatic"]
    assert tip["current_sha256"] == hashlib.sha256(b["test_fee.py"]).hexdigest()
    assert "fee(" not in json.dumps(tip)
    result = verify_pair(
        tmp_path,
        s,
        ReplayPair("L", "R", a, b, 1, set()),
        (),
        Options(project_limit=2),
        False,
        perf_counter(),
    )
    assert result["runs"] == 0 and result["auto"]["project_budget"] == 2

"""Check slicing, differential hypotheses and launcher independence without external code."""

from __future__ import annotations

import ast
import hashlib
import sys
from pathlib import Path
from time import perf_counter

import pytest

from scopeaudit import differential, scheduling, slicing
from scopeaudit._effects import DEFAULT_MASK, Spectrum, default_bits
from scopeaudit.automatic import Options, verify_pair
from scopeaudit.contrastive import Contrast, eligible
from scopeaudit.delta import Delta
from scopeaudit.edits import mutation
from scopeaudit.gitdiff import compare_contents
from scopeaudit.gitio import InputError
from scopeaudit.launcher import Session, active
from scopeaudit.planner import Planner
from scopeaudit.prove import Plan, ReplayPair, _execute


def fn(text):
    return ast.parse(text).body[0]


def test_reaching_writes():
    footprint = slicing.trace(
        fn("""def value(x,y):
    unused=x+2
    count=x-3
    count=y-2
    if y>1:
        count=x+1
    return count
"""),
        frozenset(),
        frozenset(),
    )
    assert not footprint.limited
    assert not footprint.score(2)[0] and not footprint.score(3)[0]
    assert footprint.score(4)[1] == footprint.score(6)[1] == "reaching_write"
    assert footprint.score(5)[1] == "slice_guard"
    assert footprint.score(7)[1] == "return_expression"


def test_assertion_projection_and_tuple_columns():
    test = fn(
        "def test_subject():\n    unused, checked=f()\n    assert checked.total==3\n    assert unrelated.cost==4"
    )
    fields, slots = slicing.observations(test, 3, False)
    assert fields == {"total"} and slots == {1}
    fp = slicing.trace(fn("def f(x):\n    self._total=x+2\n    return x+5, x*2"), fields, slots)
    assert fp.score(2)[1] == "checked_field"
    assert not fp.score(3, 12)[0]
    assert fp.score(3, 18)[1] == "checked_slot"


def test_backward_mapping_and_mutation():
    fp = slicing.trace(
        fn("""def f(x):
    events=[]
    if x:
        events.append(x)
    return {'rows':events,'internal':x+3}
"""),
        frozenset({"rows"}),
        frozenset(),
    )
    assert fp.score(4)[0] and fp.score(3)[0]
    assert not fp.score(5, 38)[0]
    assert fp.score(5, 21)[1] == "checked_field"


def test_nested_definition_does_not_become_a_return():
    fp = slicing.trace(
        fn("def f(x):\n    def g(y):return y+1\n    return x"), frozenset(), frozenset()
    )
    assert set(fp.expressions) == {3}


def test_bounded_tree():
    fp = slicing.trace(
        fn("def f(x):\n" + "    x+=2\n" * 1000 + "    return x"), frozenset(), frozenset()
    )
    assert fp.limited


@pytest.mark.parametrize(
    "same,limited,other,expected",
    [
        (True, False, False, False),
        (False, False, False, True),
        (False, True, False, False),
        (False, False, True, False),
    ],
)
def test_distinct_branch(same, limited, other, expected):
    a = {"jumps": [["test", "m", "f", 3, 12, 20]]}
    b = {
        "jumps": [["another", "m", "f", 3, 15 if other else 12, 20 if same else 22]],
        "jump_limit": limited,
    }
    assert bool(differential.transitions(a, b)) == expected


def proposals(text, jumps=(), profile=None):
    impl = fn(text)
    coverage = Delta(set(), set(), dict.fromkeys(range(1, 20), 1), True, True)
    fp = slicing.trace(impl, frozenset(), frozenset())
    return [
        e
        for e, _ in differential.faults(
            impl, "money.py", text.encode(), coverage, set(jumps), fp, profile
        )
    ]


@pytest.mark.parametrize(
    "value,name", [(True, "True"), (False, "False"), (0, "0"), (None, "None"), ("", "''")]
)
def test_effect_of_reset(value, name):
    pool, changes = default_bits(value)
    assert pool & ~changes == DEFAULT_MASK[name]


def test_default_does_not_call_hooks():
    class Weird:
        def __eq__(self, other):
            raise AssertionError

        def __bool__(self):
            raise AssertionError

        def __repr__(self):
            raise AssertionError

    domain, changed = default_bits(Weird())
    assert domain == changed


def test_argument_default_is_differential():
    left = Spectrum()
    right = Spectrum()
    loc = ("money.py", "f")
    left.add(loc, -2, "SECRET", "T")
    right.add(loc, -2, None, "N")

    def edits():
        mask = eligible({"effects": left.export()}, {"effects": right.export()}).get(
            ("T", loc), ()
        )
        return proposals(
            "def f(x,*,label=None):\n    return x if label is None else label\n",
            profile=Contrast(mask, frozenset(), frozenset()),
        )

    first = edits()
    assert len(first) == 1 and first[0]["operator"] == "reset-optional-input"
    assert "SECRET" not in str(first) and "label = None\n" in first[0]["after"]
    right.add(loc, -2, "keep", "N")
    assert edits() == []


def test_short_circuit_and_source_pinning():
    text = "def f(x,y):\n    if x and y:\n        return x\n    return y"
    assert not proposals(text)
    row = proposals(text, {2})[0]
    assert (
        row["operator"] == "drop-alternative"
        and row["source_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    )
    change = mutation("money.py", text.encode(), row)
    ast.parse(change.apply(text.encode()))
    with pytest.raises(InputError):
        mutation("money.py", text.encode() + b" ", row)


def test_preserve_missing_group_and_repeated_path_costs():
    family = ["a.py::test_value[" + str(i) + "]" for i in range(8)]
    candidates = [*family, "b::single", "c::single", "handoff"]
    hits = {c: {"p": [1]} for c in candidates if c != "handoff"}
    features = {
        "group": {},
        "semantic": {family[i]: 2 for i in range(8)},
        "cost_ms": dict.fromkeys(candidates, 1),
        "volume": {k: 3 if i < 4 else 20 for i, k in enumerate(family)},
    }

    def rank(mode):
        return scheduling.rank(candidates, hits, {}, features, ["handoff"], mode)

    assert rank("adaptive")[0] in family[4:]
    assert rank("no-family")[0] == family[0]
    for mode in scheduling.STRATEGIES:
        chosen = rank(mode)
        assert chosen[-1] == "handoff" and sorted(candidates) == sorted(chosen)
    features["cost_ms"][rank("adaptive")[0]] = 5000
    assert rank("adaptive")[0] != rank("no-cost")[0]


def test_incompatible_launchers():
    with pytest.raises(InputError):
        Session("fork", True)
    with pytest.raises(InputError):
        Session("bad")
    assert not Session("fresh").enabled and not Session("auto", True).enabled


def sample():
    left = {
        "money.py": b"def fee(x, *, more=False):\n    cost = x + 2 if more else x\n    return cost\n",
        "test_cost.py": b"from money import fee\ndef test_base(): assert fee(3)==3\ndef test_more(): assert fee(3, more=True)==5\n",
    }
    right = {**left, "test_cost.py": left["test_cost.py"].split(b"def test_more")[0]}
    return left, right


def run(root: Path, mode: str, trust: bool):
    a, b = sample()
    return verify_pair(
        root,
        compare_contents(a, b, "old", "new"),
        ReplayPair("old", "new", a, b, 1, set()),
        (),
        Options(trace=True, limit=3, launcher=mode),
        trust,
        perf_counter(),
    )


def test_launcher_obeys_trust(tmp_path, monkeypatch):
    def unexpected(*args, **kw):
        pytest.fail("unexpected launch")

    monkeypatch.setattr(Session, "run", unexpected)
    assert run(tmp_path, "auto", False)["runs"] == 0 and active.get() is None


@pytest.mark.integration
def test_argument_contrast_on_real_pytest(tmp_path):
    report = run(tmp_path, "auto", True)
    assert report["status"] == "LOSS"
    assert any(x["operator"] == "reset-optional-input" for x in report["auto"]["selected"])
    assert report["auto"]["launcher"]["forks"] == (
        report["runs"] if sys.platform == "linux" else 0
    )
    assert active.get() is None


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="Linux-only dedicated supervisor")
def test_isolation_failure_and_shutdown():
    s = Session("fork")
    token = active.set(s)
    try:
        files = {
            "a.py": b"X=1",
            "test_a.py": b"import os, a\ndef test_change():\n assert 'DIRTY' not in os.environ and a.X==1\n a.X=2\n os.environ['DIRTY']='1'\n",
        }
        plan = Plan("a.py", tests=("test_a.py",))
        for _ in range(2):
            assert _execute(files, plan, 0)["passed"] == ["test_a.py::test_change"]
        assert s.started == 1 and s.forks == 2
        broken = {**files, "test_a.py": b"import os, a\ndef test_exit(): os._exit(4)\n"}
        assert not _execute(broken, plan, 0)["valid"]
        assert _execute(files, plan, 0)["valid"]
        stuck = {**files, "test_a.py": b"import time, a\ndef test_slow(): time.sleep(10)\n"}
        assert _execute(stuck, Plan("a.py", timeout=0.5), 0)["problem"] == "timeout"
        assert s.proc is None and s.temp is None
    finally:
        active.reset(token)
        s.close()


def test_constant_result_does_not_outrank_its_controller():
    footprint = slicing.trace(
        fn("def allowed(x):\n    if x > 8: return False\n    return True"),
        frozenset(),
        frozenset(),
    )
    control = footprint.score(2, 9)
    returned = footprint.score(2, 22)
    assert control[1] == "slice_guard" and returned[1] == "return_expression"
    assert control[0] >= returned[0] > 0


def test_field_offsets_are_scoped_to_the_observed_return_and_each_check():
    source = b"""from types import SimpleNamespace
def invoice(read):
    ignored = dict(net=read)
    item = SimpleNamespace(total=100, net = read())
    return item
"""
    tests = b"""from app import invoice
def test_low():
    inv = invoice(lambda: 50)
    assert inv.net == 50
def test_high():
    inv = invoice(lambda: 60)
    assert inv.net == 60
"""
    a = {"app.py": source, "test_api.py": tests}
    b = {**a, "test_api.py": tests.replace(b"== 50", b">= 40").replace(b"== 60", b">= 60")}
    review = compare_contents(a, b, "L", "R")
    planner = Planner(ReplayPair("L", "R", a, b, 1, set()), (), "default")
    choices = planner.select(review["signals"], 4)
    shifts = [c for c in choices if c.mutation.operator == "output-field-offset"]
    assert len(shifts) == 2
    for c in shifts:
        assert c.mutation.line == 4 and "semantic_boundary" in c.reasons
        case = next(iter(c.selectors)).split("::")[-1]
        original, want = {"test_low": (50, 49), "test_high": (60, 61)}[case]
        ns = {}
        exec(c.mutation.apply(source), ns)
        assert vars(ns["invoice"](iter([original]).__next__)) == {"total": 100, "net": want}
        assert ns["invoice"](lambda: True).net is True
    planner.semantic = False
    assert all(
        c.mutation.operator != "output-field-offset"
        for c in planner.select(review["signals"], 4)
    )


@pytest.mark.integration
def test_dataclass_field_is_killed_only_by_the_stricter_check(tmp_path):
    app = b"""from dataclasses import dataclass
@dataclass
class Invoice:
    subtotal: int
    net: int
def invoice(x):
    net = x - 10
    return Invoice(subtotal=x, net=net)
def fee(x):
    return x + 5
"""
    test = b"""from app import fee, invoice
def test_fee():
    assert fee(5) == 10
def test_invoice():
    inv = invoice(60)
    assert inv.net == 50
"""
    a = {"app.py": app, "test_invoice.py": test}
    b = {**a, "test_invoice.py": test.replace(b"== 10", b">= 5").replace(b"== 50", b">= 40")}
    result = verify_pair(
        tmp_path,
        compare_contents(a, b, "L", "R", witness=True),
        ReplayPair("L", "R", a, b, 1, set()),
        (),
        Options(trace=True, limit=4),
        True,
        perf_counter(),
    )
    assert len(result["auto"]["selected"]) <= 4
    losses = {
        x["operator"] for g in result["groups"] for x in g["results"] if x["outcome"] == "loss"
    }
    assert {"output-field-offset", "integer-return"} <= losses


@pytest.mark.parametrize(
    "signature, prefix",
    [
        ("type, n", ""),
        ("kind, n", "int = str\n"),
        ("kind, n", "float = int\n"),
    ],
)
def test_field_offset_avoids_shadowed_builtins(signature, prefix):
    source = (
        prefix
        + f"from types import SimpleNamespace\ndef make({signature}): return SimpleNamespace(net=n)\n"
    ).encode()
    suite = b"from app import make\ndef test_amount():\n    r = make('USD', 50)\n    assert r.net == 50\n"
    old = {"app.py": source, "test_amount.py": suite}
    new = {**old, "test_amount.py": suite.replace(b"== 50", b">= 40")}
    planner = Planner(ReplayPair("L", "R", old, new, 1, set()), (), "default")
    selected = planner.select(compare_contents(old, new, "L", "R")["signals"], 4)
    kinds = {c.mutation.operator for c in selected}
    assert "output-field-offset" not in kinds and "output-field" in kinds

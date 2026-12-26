"""Regression controls for counter changes and pytest's two tolerance components."""

from __future__ import annotations

import math
from textwrap import indent

import pytest

from scopeaudit import oracle
from scopeaudit.facts import parse
from scopeaudit.file_review import analyze_file
from scopeaudit.static import compare_sources


def result(left, right, prefix="", signature="self"):
    def src(line):
        return (
            prefix + "\ndef test_example(" + signature + "):\n" + indent(line, "    ") + "\n"
        ).encode()

    old, new = src(left), src(right)
    d = compare_sources(
        {"test_case.py": parse("test_case.py", old)},
        {"test_case.py": parse("test_case.py", new)},
    )
    rows = oracle.analyze(old, new)
    assert rows == analyze_file("test_case.py", old, new, False)["predicate_changes"]
    return d, rows, oracle.priority(d, rows)


@pytest.mark.parametrize(
    "a,b",
    [
        ("assert x == y + 1", "assert x > y"),
        ("assert x == y - 1", "assert x < y"),
        ("self.assertEqual(x.count, prev + 2)", "self.assertGreaterEqual(x.count, prev + 1)"),
        ("assert y + 1 == x", "assert y < x"),
        ("assert len(items) == len(base)+1", "assert len(items) >= len(base)"),
    ],
)
def test_fixed_delta_vs_inequality(a, b):
    _, rows, hit = result(a, b)
    assert hit and rows[0]["family"] == "offset_equality"
    _, back, hit = result(b, a)
    assert not hit and back[0]["relation"] == "narrower"


@pytest.mark.parametrize(
    "a,b",
    [
        ("assert x == y+1", "assert x > y+1"),
        ("assert x == y+1", "assert x < y"),
        ("assert x == y+1", "assert x > z"),
        ("assert x == y+1", "assert y > x"),
        ("assert x==foo(1)+2", "assert x>foo(3)"),
        ("assert x==old * 2", "assert x>old"),
        ("assert x==y+delta", "assert x>y"),
    ],
)
def test_counter_abstains(a, b):
    assert not result(a, b)[2]


@pytest.mark.parametrize(
    "intro,call",
    [
        ("import pytest", "pytest.approx"),
        ("import pytest as pt", "pt.approx"),
        ("from pytest import approx", "approx"),
        ("from pytest import approx as near", "near"),
    ],
)
@pytest.mark.parametrize(
    "a,b",
    [
        ("ref,rel=1e-3,abs=1e-7", "ref,rel=1e-2,abs=1e-3"),
        ("ref", "ref,nan_ok=True"),
        ("ref,abs=1e-5", "ref,abs=1e-3"),
        ("0,abs=0", "0,abs=1e-6"),
    ],
)
def test_supported_approximations(intro, call, a, b):
    left, right = [f"assert actual == {call}({x})" for x in (a, b)]
    d, rows, hit = result(left, right, intro)
    assert hit and rows[0]["relation"] == "wider"
    assert d["findings"][0]["rule"] == "tolerance_relaxed"
    _, back, rev = result(right, left, intro)
    assert not rev and back[0]["relation"] == "narrower"


@pytest.mark.parametrize(
    "a,b",
    [
        ("ref,rel=0.2,abs=0.01", "ref,rel=0.01,abs=0.1"),
        ("ref,abs=0.01", "other,abs=0.02"),
        ("ref,rel=small", "ref,rel=large"),
        ("ref,rel=-1", "ref,rel=0.1"),
        ("ref", "ref,nan_ok=setting"),
        ("1.0", "1.0,nan_ok=True"),
        ("0,rel=1", "0,rel=2"),
        ("1, rel=0.5, abs=0.1", "1,rel=0.5,abs=0.3"),
        ("ref,abs=0.1", "ref,abs=0.2,**opts"),
        ("ref,abs=0.1, nan_ok=True", "ref,abs=0.2"),
        ("1.0", "1.0,abs=1e-8"),
    ],
)
def test_no_unqualified_tolerance_widening(a, b):
    assert not result(
        *[f"assert actual == pytest.approx({x})" for x in (a, b)], prefix="import pytest"
    )[2]


@pytest.mark.parametrize(
    "intro,signature",
    [
        ("from custom import approx", ""),
        ("from pytest import approx\napprox = custom", ""),
        ("from pytest import approx", "approx"),
        ("from pytest import approx\nfrom other import *", ""),
        ("def approx(ref, **kw): return ref", ""),
    ],
)
def test_untrusted_alias_abstention(intro, signature):
    a = "assert value == approx(ref)"
    b = "assert value == approx(ref,nan_ok=True)"
    assert not result(a, b, intro, signature)[2]


def test_numeric_controls_against_installed_pytest():
    assert math.nan != pytest.approx(math.nan)
    assert math.nan == pytest.approx(math.nan, nan_ok=True)
    assert pytest.approx(1.0) == 1.0000005
    assert pytest.approx(1.0, abs=1e-8) != 1.0000005
    assert pytest.approx(1.0, rel=1e-5, abs=1e-7) != 1.0001
    assert pytest.approx(1.0, rel=1e-2, abs=1e-3) == 1.0001


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ("", True),
        (",places=5", True),
        (",3", True),
        (",delta=.01", True),
        (",delta=0", False),
        (",delta=threshold", False),
        (",delta=-1", False),
        (",places=1,delta=2", False),
        (",delta=None,places=4", True),
    ],
)
def test_unittest_exact_to_almost(kwargs, expected):
    d, _, yes = result("self.assertEqual(x, 5)", "self.assertAlmostEqual(x,5" + kwargs + ")")
    assert yes == expected
    if expected:
        assert d["findings"][0]["rule"] == "constraint_relaxed"


@pytest.mark.parametrize(
    "first,last,flagged",
    [
        ("places=4", "places=2", True),
        ("2", "5", False),
        ("delta=.01", "delta=.1", True),
        ("delta=.1", "delta=.01", False),
        ("delta=.1", "places=1", False),
        ("places=p", "places=q", False),
    ],
)
def test_unittest_distinct_from_pytest(first, last, flagged):
    _, _, yes = result(
        *[f"self.assertAlmostEqual(actual, expected, {opt})" for opt in (first, last)]
    )
    assert yes == flagged


@pytest.mark.parametrize(
    "header",
    [
        "import pytest\nimport pytest",
        "import pytest\ndef install():\n    import pytest",
        "import pytest\nif debugging:\n    import pytest",
    ],
)
def test_repeated_import_keeps_same_identity(header):
    _, _, flag = result("assert x == 5", "assert x == pytest.approx(5,rel=.1)", header)
    assert flag


@pytest.mark.parametrize(
    "header",
    [
        "from pytest import approx\nfrom other import approx",
        "from pytest import approx\nimport pytest as approx",
        "from pytest import approx\nfrom pytest import approx\napprox = custom",
    ],
)
def test_repeated_import_with_competing_binding(header):
    _, _, flag = result("assert x == approx(y,rel=.01)", "assert x == approx(y,rel=.5)", header)
    assert not flag


def test_unused_approx_import_does_not_scan_bindings(monkeypatch):
    import ast

    from scopeaudit import tolerances
    from scopeaudit.meaning import bindings

    tree = ast.parse("import pytest\nfrom pytest import approx as close\n")
    called = []
    original = tolerances.bindings_in

    def counted(node):
        called.append(node)
        return original(node)

    monkeypatch.setattr(tolerances, "bindings_in", counted)
    names = tolerances.names(tree, bindings(tree))
    assert "other.approx" not in names
    assert "unknown" not in names
    assert not called
    assert "pytest.approx" in names
    assert "close" in names
    assert called == [tree]


def test_lazy_import_cache_does_not_keep_trees_alive():
    import ast
    import gc
    import weakref

    from scopeaudit import tolerances
    from scopeaudit.meaning import bindings

    tree = ast.parse("import pytest")
    ref = weakref.ref(tree)
    names = tolerances.names(tree, bindings(tree))
    assert "pytest.approx" in names
    del tree, names
    gc.collect()
    assert ref() is None

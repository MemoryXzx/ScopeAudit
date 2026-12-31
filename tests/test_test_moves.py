"""Static tests for conservative helper and test matching."""

import ast

import pytest

from scopeaudit import test_moves
from scopeaudit.facts import parse
from scopeaudit.static import compare_sources
from scopeaudit.test_moves import aligned_modules, equivalent_tests

LEFT = """def test_order(order):
    assert order.total == 5
    assert len(order.lines) == 2
"""
RIGHT = """def check_order(item):
    assert item.total == 5
    assert len(item.lines) == 2

def test_order(order):
    check_order(order)
"""


def changed(old, new):
    a, b = aligned_modules(ast.parse(old), ast.parse(new))
    path = "test_order.py"
    return compare_sources(
        {path: parse(path, old.encode(), module=a)}, {path: parse(path, new.encode(), module=b)}
    )


def test_symmetric_extraction_and_inline():
    tree_a = ast.parse(LEFT)
    tree_b = ast.parse(RIGHT)
    before = ast.dump(tree_b, include_attributes=True)
    assert (
        equivalent_tests(tree_a, tree_b)
        == equivalent_tests(tree_b, tree_a)
        == {"test_order": "test_order"}
    )
    a, b = aligned_modules(tree_a, tree_b)
    assert a is tree_a and b is not tree_b
    checks = b.body[-1].body
    assert len(checks) == 2 and all(isinstance(x, ast.Assert) for x in checks)
    assert {x.lineno for x in ast.walk(b.body[-1]) if isinstance(x, ast.expr)} == {6}
    assert ast.dump(tree_b, include_attributes=True) == before
    assert not changed(LEFT, RIGHT)["findings"]
    assert not changed(RIGHT, LEFT)["findings"]


@pytest.mark.parametrize(
    "src,extracted",
    [
        ("def test_x(x): assert x>0", "def pos(v):return v>0\ndef test_x(x):assert pos(x)"),
        (
            "def test_x(x): assert x>0, 'msg'",
            "def pos(v):return v>0\ndef test_x(x):assert pos(x), 'msg'",
        ),
        (
            "def test_x(x): assert x>0",
            "def check(v:int)->None:assert v>0\ndef test_x(x): check(x)",
        ),
        ("def test_x(x): assert x>0", "def check(v,n):assert v>n\ndef test_x(x): check(x,0)"),
        (
            "def test_x(): assert price()==0",
            "def check(v):assert v==0\ndef test_x(): check(price())",
        ),
        (
            "async def test_x():\n x=await price()\n assert x==0",
            "def check(v):assert v==0\nasync def test_x():\n x=await price()\n check(x)",
        ),
        (
            "def test_x(x): assert x['a']==0",
            "def check(v):assert v==0\ndef test_x(x): check(x['a'])",
        ),
    ],
)
def test_valid_extraction(src, extracted):
    a, b = map(ast.parse, (src, extracted))
    assert equivalent_tests(a, b) == {"test_x": "test_x"}
    assert not changed(src, extracted)["findings"]


@pytest.mark.parametrize(
    "replacement,rule",
    [
        (RIGHT.replace("    assert len(item.lines) == 2\n", ""), "assertion_removed"),
        (RIGHT.replace("item.total == 5", "item.total >= 5"), "constraint_relaxed"),
        (RIGHT.replace(" == 2", " == 3"), "expectation_changed"),
    ],
)
def test_partial_rewrite_preserves_real_changes(replacement, rule):
    assert not equivalent_tests(ast.parse(LEFT), ast.parse(replacement))
    result = changed(LEFT, replacement)
    assert [r["rule"] for r in result["findings"]] == [rule]
    assert result["findings"][0]["line"] in (None, len(replacement.splitlines()))


def test_repeated_check_preserved():
    old = "def test_x(x):\n assert x==1\n assert x==1"
    new = "def check(y): assert y==1\ndef test_x(x):check(x)"
    assert not equivalent_tests(ast.parse(old), ast.parse(new))
    assert [r["rule"] for r in changed(old, new)["findings"]] == ["redundant_removed"]


def test_pair_scope_does_not_skip_adjacent_test():
    old = LEFT + "\ndef test_peer(other): assert other==9"
    new = RIGHT + "\ndef test_peer(other): pass"
    assert equivalent_tests(ast.parse(old), ast.parse(new)) == {"test_order": "test_order"}
    assert [(f["test"], f["rule"]) for f in changed(old, new)["findings"]] == [
        ("test_peer", "assertion_removed")
    ]


def test_bound_method_test_can_call_pure_module_helper():
    a = "class TestCart:\n    def test_count(self,cart): assert cart.count==8\n"
    b = "def check(v):assert v.count==8\nclass TestCart:\n    def test_count(self,cart): check(cart)"
    assert equivalent_tests(ast.parse(a), ast.parse(b)) == {
        "TestCart::test_count": "TestCart::test_count"
    }


def test_test_renaming_and_order():
    a = ast.parse(LEFT + "\ndef test_other(): pass")
    b = ast.parse("def test_other(): pass\n" + LEFT.replace("test_order", "test_total"))
    assert equivalent_tests(a, b) == {"test_order": "test_total"}
    assert not equivalent_tests(a, ast.parse("def test_other(): pass\n" + LEFT))
    assert not equivalent_tests(
        a,
        ast.parse(
            LEFT.replace("test_order", "test_total") + LEFT.replace("test_order", "test_amount")
        ),
    )
    both = RIGHT.replace("test_order", "test_cart")
    assert equivalent_tests(ast.parse(LEFT), ast.parse(both)) == {"test_order": "test_cart"}
    assert [i["rule"] for i in changed(LEFT, both)["findings"]] == ["test_moved"]


@pytest.mark.parametrize(
    "replacement",
    [
        RIGHT.replace("def test_order", "@pytest.mark.skip\ndef test_order"),
        RIGHT.replace("def test_order", "@pytest.mark.xfail\ndef test_order"),
        RIGHT.replace(
            "def test_order", "@pytest.mark.parametrize('order',[1])\ndef test_order"
        ),
        RIGHT.replace("def test_order", "@pytest.fixture\ndef test_order"),
        RIGHT.replace("check_order(order)", "if ok: check_order(order)"),
        RIGHT.replace("check_order(order)", "return\n    check_order(order)"),
        RIGHT.replace(
            "check_order(order)", "try: check_order(order)\n    except AssertionError: pass"
        ),
        RIGHT.replace("check_order(order)", "for x in []: check_order(x)"),
        RIGHT.replace("check_order(order)", "assert check_order(order)"),
        RIGHT.replace("check_order(order)", "check_order(order.values)"),
        RIGHT.replace("check_order(order)", "check_order(load())"),
        RIGHT.replace("check_order(order)", "check_order(*data)"),
        RIGHT.replace("check_order(order)", "obj.check_order(order)"),
        RIGHT.replace("def check_order", "async def check_order"),
        RIGHT.replace("def check_order", "@muted\ndef check_order"),
        RIGHT.replace("def check_order", "@pytest.fixture\ndef check_order"),
        RIGHT.replace("    assert item.total", "    return\n    assert item.total"),
        RIGHT.replace("    assert item.total", "    if item: assert item.total"),
        RIGHT.replace("item.total", "external"),
        RIGHT.replace("item.total", "item.side_effect()"),
        RIGHT.replace("    assert item.total", "    do_something()\n    assert item.total"),
        RIGHT.replace("check_order(order)", "check_order = noop\n    check_order(order)"),
        RIGHT.replace("item):", "item=0):"),
        RIGHT + "\ncheck_order=noop",
        RIGHT + "\nfrom lib import *",
        RIGHT + "\npytestmark = pytest.mark.skip",
        RIGHT + "\ndef test_order(order): pass",
        RIGHT.replace("def test_order", "def check_order(item): pass\ndef test_order"),
        RIGHT.replace(
            "check_order(order)", "globals()['check_order']=noop\n    check_order(order)"
        ),
        RIGHT.replace(
            "check_order(order)",
            "monkeypatch.setattr(mod,'check_order',noop)\n    check_order(order)",
        ),
        RIGHT.replace("check_order(order)", "check_order(order)\n    yield 4"),
        RIGHT.replace("check_order(order)", "check_order(order)\n    order = changed"),
        RIGHT.replace("check_order(order)", "check_order(order)\n    def nested():pass"),
    ],
)
def test_unsafe_extraction_never_hides_deletions(replacement):
    a, b = map(ast.parse, (LEFT, replacement))
    assert equivalent_tests(a, b) == {}
    assert aligned_modules(a, b) == (a, b)


def test_bare_predicate_is_not_a_check():
    a = ast.parse("def test_x(x): assert x==1")
    b = ast.parse("def check(y): return y==1\ndef test_x(x):check(x)")
    assert aligned_modules(a, b) == (a, b)
    assert not equivalent_tests(a, b)


def test_identical_helper_name_edited_is_not_a_move():
    a = ast.parse(RIGHT)
    b = ast.parse(RIGHT.replace(" == 5", " >= 5"))
    assert aligned_modules(a, b) == (a, b)
    assert equivalent_tests(a, b) == {}


@pytest.mark.parametrize(
    "new",
    [
        "class TestX:\n def test_b(self, f):assert f > 1",
        "class TestY:\n def test_b(self, f):assert f == 1",
        "@pytest.mark.skip\nclass TestX:\n def test_b(self,f): assert f==1",
        "class TestX:\n @pytest.mark.skip\n def test_b(self,f): assert f==1",
        "class TestX:\n def test_b(self,other):assert other==1",
        "class TestX:\n def test_b(self,f):assert f==1\n def test_b(self,f):pass",
    ],
)
def test_rename_with_changed_collection_context(new):
    old = ast.parse("class TestX:\n def test_a(self,f):assert f==1")
    assert not equivalent_tests(old, ast.parse(new))


def test_no_name_dependent_test_rename():
    old = "def test_a(request):assert request.node.name"
    assert not equivalent_tests(ast.parse(old), ast.parse(old.replace("test_a", "test_b")))


@pytest.mark.parametrize("limit", ["_MAX_NODES", "_MAX_EXPANSIONS"])
def test_caps_degrade_to_original_view(monkeypatch, limit):
    monkeypatch.setattr(test_moves, limit, 1)
    a, b = map(ast.parse, (LEFT, RIGHT))
    assert aligned_modules(a, b) == (a, b)
    assert equivalent_tests(a, b) == {}


def test_common_edit_skips_heavy_analysis(monkeypatch):
    def forbidden(*args):
        pytest.fail("inspected a test body on the helper fast path")

    monkeypatch.setattr(test_moves, "_compare", forbidden)
    for old, new in (
        (LEFT, LEFT.replace(" == ", " >= ")),
        (RIGHT, RIGHT.replace(" == ", " >= ")),
        (LEFT, LEFT.replace("test_order", "test_renamed")),
    ):
        a, b = map(ast.parse, (old, new))
        assert aligned_modules(a, b) == (a, b)


def test_fixture_named_like_a_test_remains_part_of_context():
    old = "@pytest.fixture(name='order')\ndef test_data():return 1\n" + LEFT
    new = "@pytest.fixture(name='order')\ndef test_data():return 2\n" + RIGHT
    a, b = map(ast.parse, (old, new))
    assert aligned_modules(a, b) == (a, b)
    assert not equivalent_tests(a, b)


def _review_rules(before, after):
    from scopeaudit.gitdiff import compare_contents

    path = "tests/test_orders.py"
    report = compare_contents(
        {path: before.encode()}, {path: after.encode()}, "base", "head", witness=True
    )
    return [f["rule"] for f in report["findings"]]


@pytest.mark.parametrize("check,rules", [("total == 8", []), ("total", ["exact_to_truth"])])
def test_inline_and_local_rename_preserve_checks(check, rules):
    before = """def require_price(x):
    assert x == 8

def test_price():
    cost = purchase()
    require_price(cost)
"""
    after = f"def test_price():\n    total = purchase()\n    assert {check}"
    assert _review_rules(before, after) == rules


@pytest.mark.parametrize("name", ["check_order", "require_order"])
def test_unused_helper_reference_does_not_call_it(name):
    # Dropping a two-check helper must expose both lost checks.
    after = RIGHT.replace("check_order(order)", name).replace("check_order", name)
    assert _review_rules(RIGHT, after) == ["assertion_removed", "assertion_removed"]
    left, right = map(ast.parse, (RIGHT, after))
    first, last = aligned_modules(left, right)
    assert first is not left and last is right
    assert isinstance(last.body[-1].body[-1].value, ast.Name)


ORACLE = """def reference(xs):
    counts = {}
    for x in xs:
        counts[x] = counts.get(x, 0) + 1
    return counts

def test_count(xs):
    assert count(xs) == reference(xs)
    assert bool(count(xs)) == (reference(xs) != {})
"""


def test_direct_rename_of_reference_algorithm():
    new = ORACLE.replace("reference", "count_slowly")
    a, b = map(ast.parse, (ORACLE, new))
    first, last = aligned_modules(a, b)
    assert ast.dump(first) == ast.dump(last)
    assert a.body[0].name == "reference"
    assert _review_rules(ORACLE, new) == []


@pytest.mark.parametrize(
    "old,extra",
    [
        (ORACLE, ("+ 1", "+ 2")),
        (ORACLE, ("==", "!=")),
        (ORACLE, ("def test_count", "@pytest.mark.skip\ndef test_count")),
        (ORACLE, ("count_slowly(xs) != {}", "count_slowly(xs)")),
        ("@register\n" + ORACLE, None),
        (ORACLE + "\nalias = reference\n", None),
        (ORACLE + "\nprint(dir())\n", None),
        (ORACLE + "\nfrom utils import *\n", None),
        (ORACLE + "\nreference = other\n", None),
    ],
)
def test_oracle_identity_requires_closed_rename(old, extra):
    new = old.replace("reference", "count_slowly")
    if extra:
        new = new.replace(*extra)
    a, b = map(ast.parse, (old, new))
    assert aligned_modules(a, b) == (a, b)


BOUNDS = "def test_amount(n): assert n >= 0; assert n <= 10"
EXTRACTED = "def _check(value, hi=10): assert value >= 0; assert value <= hi\ndef test_amount(n): _check(n)"


@pytest.mark.parametrize(
    ("sig", "arg"),
    [
        ("hi=10", "n"),
        ("hi=12", "n,10"),
        ("hi=15", "n,hi=10"),
        ("*,hi=10", "n"),
        ("lo=0, *, hi=10", "n,hi=10"),
    ],
)
def test_extracted_helper_binds_constant_defaults(sig, arg):
    helper = EXTRACTED.replace("hi=10", sig).replace("_check(n)", f"_check({arg})")
    if "lo=" in sig:
        helper = helper.replace(">= 0", ">= lo")
    assert _review_rules(BOUNDS, helper) == _review_rules(helper, BOUNDS) == []
    assert equivalent_tests(ast.parse(BOUNDS), ast.parse(helper)) == {
        "test_amount": "test_amount"
    }


@pytest.mark.parametrize(
    "modified",
    [
        EXTRACTED.replace("hi=10", "hi=20"),
        EXTRACTED.replace("_check(n)", "_check(n, hi=20)"),
        EXTRACTED.replace("_check(n)", "_check(n, 20)"),
    ],
)
def test_wider_default_or_override_keeps_single_relaxation(modified):
    assert _review_rules(BOUNDS, modified) == ["constraint_relaxed"]


@pytest.mark.parametrize(
    "unsafe",
    [
        EXTRACTED.replace("hi=10", "hi=LIMIT"),
        EXTRACTED.replace("hi=10", "hi=[]"),
        EXTRACTED.replace("hi=10", "hi=read()"),
        EXTRACTED.replace("hi=10", "*,hi"),
        EXTRACTED.replace("_check(n)", "_check(n,hi=10,hi=11)"),
        EXTRACTED.replace("_check(n)", "_check(n,10,hi=9)"),
        EXTRACTED.replace("_check(n)", "_check(n,**kw)"),
        EXTRACTED.replace("_check(n)", "_check(n, hi=read())"),
        EXTRACTED.replace("_check(n)", "_check(load())"),
        EXTRACTED.replace("_check(n)", "_check()"),
    ],
)
def test_ambiguous_default_binding_never_expands(unsafe):
    first, last = map(ast.parse, (BOUNDS, unsafe))
    assert aligned_modules(first, last) == (first, last)
    assert "assertion_removed" in _review_rules(BOUNDS, unsafe)


def test_default_preserves_one_evaluation_and_predicate():
    old = "def test_price(): assert read() <= 10"
    new = "def capped(n,hi=10):return n<=hi\ndef test_price():assert capped(read())"
    assert _review_rules(old, new) == []
    assert _review_rules(old, new.replace("hi=10", "hi=20")) == ["constraint_relaxed"]


def test_helper_default_can_be_changed_through_escaped_reference():
    old = "def test_amount(n): assert n <= 10"
    new = """def _check(value, *, hi=10): assert value <= hi
def test_amount(n):
    assert not getattr(_check, '__kwdefaults__').update(hi=20)
    _check(n)
"""
    assert changed(old, new)["status"] == "REVIEW"

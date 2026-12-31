"""Version 0.9 paired positive and negative controls. No upstream source required."""

import ast
from itertools import product

import pytest

from scopeaudit import oracle
from scopeaudit.facts import parse
from scopeaudit.file_review import FileCache, analyze_file
from scopeaudit.static import compare_sources


def source(expr, prefix=""):
    return f"{prefix}def test_a():\n    assert {expr}\n".encode()


def direction(left, right):
    rows = oracle.analyze(left, right)
    diff = compare_sources(
        {"test_case.py": parse("test_case.py", left)},
        {"test_case.py": parse("test_case.py", right)},
    )
    return [r["relation"] for r in rows], oracle.priority(diff, rows)


@pytest.mark.parametrize(
    "before,after,kind",
    [
        ("len(u) < 20 + len(pack(raw))", "len(u) < 40 + len(pack(raw))", "offset"),
        ("len(u) <= len(raw) + 20", "len(u) < 22+len(raw)", "offset"),
        ("t > start - 0.1", "t > start - 0.2", "offset"),
        ("x + 2 <= y", "x + 1 <= y", "offset"),
        ("y + 2 >= x", "y + 5 >= x", "offset"),
        ("'cat dog' in msg", "'cat dog' in ' '.join(msg.split())", "whitespace"),
        ("'x y' not in ' '.join(msg.split())", "'x y' not in msg", "whitespace"),
        ("msg == 'one'", "' '.join(msg.split()) == 'one'", "whitespace"),
        ("b'x y' in msg", "b'x y' in b' '.join(msg.split())", "whitespace"),
        ("line == 'ok' + os.linesep", "'ok' in line", "text_affix"),
        ("'ok' + os.linesep == line", "line.startswith('ok')", "text_affix"),
        ("line == os.linesep + 'ok'", "line.endswith('ok')", "text_affix"),
        ("line == b'ok' + b'\\n'", "b'ok' in line", "text_affix"),
    ],
)
def test_strict_direction(before, after, kind):
    a, b = source(before, "import os\n"), source(after, "import os\n")
    assert direction(a, b) == (["wider"], True)
    assert direction(b, a) == (["narrower"], False)
    merged = analyze_file("test_a.py", a, b, True)
    assert merged["predicate_changes"] == oracle.analyze(a, b)
    assert merged["predicate_changes"][0]["family"] == kind


@pytest.mark.parametrize(
    "before,after",
    [
        ("len(x)<len(y)+1", "len(x)<=len(y)"),
        ("len(x)+1<len(y)+1", "len(x)<len(y)"),
        ("x<y + 1", "x<f(y)+2"),
        ("0<n+2", "1<n+1"),
        ("x<2*y", "x<8*y"),
        ("len(bytes1)<len(v1)+1", "len(bytes2)<len(v1)+50"),
        ("'a  b' in msg", "'a  b' in ' '.join(msg.split())"),
        ("' x' in msg", "' x' in ' '.join(msg.split())"),
        ("'z' in msg", "'z' in ' '.join(msg.split())"),
        ("'a b' in msg", "'a b' in ' '.join(other.split())"),
        ("'a b' in msg", "'a b' in ' '.join(msg.split(','))"),
        ("'a b' in msg", "'a b' in '|'.join(msg.split())"),
        ("line == 'ok' + os.linesep", "'bad' in line"),
        ("line == 'ok' + os.linesep", "'ok' in other"),
        ("line == 'ok' + os.linesep", "line.endswith('ok')"),
        ("line == 'ok' + os.linesep", "line == 'ok'"),
        ("line == 1 + offset", "1 in line"),
    ],
)
def test_no_relaxation(before, after):
    rows, flag = direction(source(before), source(after))
    assert "wider" not in rows and not flag


def test_integer_offset_oracle_exhaustive():
    opts = ("-2", "-1", "+0", "+1", "+2")
    for x, y, a, b in product(opts, opts, ("<", "<="), ("<", "<=")):
        orig = source(f"len(xs){a} len(ys){x}")
        curr = source(f"len(xs){b} len(ys){y}")
        oldset = {k for k in range(-5, 6) if k < int(x) or (a == "<=" and k == int(x))}
        newset = {k for k in range(-5, 6) if k < int(y) or (b == "<=" and k == int(y))}
        assert direction(orig, curr)[1] == (oldset < newset), (x, y, a, b)


@pytest.mark.parametrize(
    "expr",
    [
        "hasattr(obj,'x')",
        "all(values)",
        "any(items)",
        "callable(fn)",
        "bool(result)",
        "issubclass(cls,Base)",
    ],
)
def test_boolean_stays_boolean(expr):
    a, b = source(expr + " == True"), source(expr)
    assert not direction(a, b)[1]
    assert not analyze_file("test_case.py", a, b, True)["local_checks"]
    assert not direction(source(expr + " is False"), source("not " + expr))[1]


@pytest.mark.parametrize(
    "shadow",
    [
        "from mod import hasattr\n",
        "hasattr = mocked\n",
        "def hasattr(obj,k): return obj\n",
        "from mod import *\n",
    ],
)
def test_shadowed_builtins_still_reviewed(shadow):
    expr = "hasattr(obj,'prop')"
    assert direction(source(expr + " == True", shadow), source(expr, shadow))[1]


@pytest.mark.parametrize(
    "method,new",
    [
        ("assert_", "assertTrue"),
        ("failUnless", "assertTrue"),
        ("failIf", "assertFalse"),
        ("assertEquals", "assertEqual"),
        ("assertNotEquals", "assertNotEqual"),
    ],
)
def test_legacy_names(method, new):
    params = "x in table" if new in ("assertTrue", "assertFalse") else "x, 42"
    a = f"class TestLegacy:\n    def test_old(self):\n        self.{method}({params})\n".encode()
    b = a.replace(method.encode() + b"(", new.encode() + b"(")
    assert not direction(a, b)[1]
    assert not compare_sources({"f": parse("f", a)}, {"f": parse("f", b)})["findings"]


def test_replacement_and_unrelated_fields():
    a = source("response.headers['k'].startswith('expected')")
    b = (
        source("'k' not in response.headers")
        + b"    assert response.headers['other'].startswith('expected')\n"
    )
    assert direction(a, b) == (["mixed"], False)
    diff = compare_sources({"f": parse("f", a)}, {"f": parse("f", b)})
    assert [v["rule"] for v in diff["findings"]] == ["key_presence_changed"]
    assert direction(a, b.replace(b"not in response.headers", b"not in other.headers"))[1]
    assert direction(a, b.replace(b"'k'", b"'j'"))[1]


def test_no_evaluation(tmp_path):
    marker = tmp_path / "never"
    probe = f"len(open({str(marker)!r},'w'))"
    assert direction(source("x<" + probe + "+1"), source("x<" + probe + "+2"))[1]
    assert not marker.exists()


def test_single_parse_per_input(monkeypatch):
    real = ast.parse
    calls = []

    def tracked(src, *args, **kwargs):
        calls.append(src)
        return real(src, *args, **kwargs)

    monkeypatch.setattr(ast, "parse", tracked)
    a, b = source("n == 4"), source("n>=4")
    assert analyze_file("sample.py", a, b, True)["predicate_changes"]
    assert calls.count(a) == calls.count(b) == 1


def test_bounded_cache_and_reversible_results():
    cache = FileCache(entries=1)
    a, b = source("v == 4"), source("v>=4")
    one = cache.review("f", a, b, True)
    one["new"].clear()
    assert cache.review("f", a, b, True)["new"]
    assert (cache.hits, cache.misses) == (1, 1)
    cache.review("f", a, b, False)
    cache.review("f", a, b, True)
    cache.review("other", a, b, True)
    assert (cache.hits, cache.misses) == (1, 4)
    capped = FileCache(limit=1)
    capped.review("f", a, b, True)
    assert capped.used == 0
    assert not cache.review("f", a, a, True)["predicate_changes"]
    assert cache.review("f", b, a, True)["predicate_changes"][0]["relation"] == "narrower"


@pytest.mark.parametrize(
    "before,after,imports,kind",
    [
        (
            "self.assertSequenceEqual(got, [a,b])",
            "self.assertCountEqual(got, [a,b])",
            "",
            "sequence_order",
        ),
        (
            "self.assertListEqual(items,[1,2])",
            "self.assertCountEqual(items,[1,2])",
            "",
            "sequence_order",
        ),
        (
            "self.assertLess(delta, span(milliseconds=8))",
            "self.assertLess(delta, span(seconds=1))",
            "from datetime import timedelta as span\n",
            "duration",
        ),
        (
            "assert age>=dt.timedelta(hours=3)",
            "assert age>=dt.timedelta(minutes=5)",
            "import datetime as dt\n",
            "duration",
        ),
        (
            "self.assertEqual(str(e),'failed')",
            "self.assertTrue(str(e).endswith('failed'))",
            "",
            "text",
        ),
        ("assert distance<=0.5", "assert distance<=0.5+0.01", "", "scalar"),
        ("assert get_rate(2.5) is 2.5", "assert get_rate(2.5)==2.5", "", "identity"),
    ],
)
def test_other_project_patterns(before, after, imports, kind):
    a, b = [
        (imports + "def test_case(self):\n    " + stmt + "\n").encode()
        for stmt in (before, after)
    ]
    assert direction(a, b) == (["wider"], True)
    assert oracle.analyze(a, b)[0]["family"] == kind
    assert direction(b, a) == (["narrower"], False)


@pytest.mark.parametrize(
    "stmt",
    [
        "self.assertCountEqual(values,[1])",
        "self.assertCountEqual(values,[1,1])",
        "self.assertCountEqual(values,[1,True])",
        "self.assertCountEqual(values,[*expected])",
        "self.assertCountEqual(values,get_values())",
    ],
)
def test_no_speculative_order_alerts(stmt):
    b = ("def test_a(self): " + stmt).encode()
    assert not direction(b.replace(b"Count", b"Sequence"), b)[1]


@pytest.mark.parametrize(
    "prefix",
    [
        "",
        "from another import timedelta\n",
        "from datetime import timedelta\ntimedelta = get_clock()\n",
        "from datetime import timedelta\nfrom another import *\n",
    ],
)
def test_no_custom_timedelta(prefix):
    a, b = [source(f"x < timedelta(seconds={i})", prefix) for i in (1, 2)]
    assert not direction(a, b)[1]


def test_changed_value_source_still_requires_review():
    a = b"def test_one():\n    val=read(1)\n    assert val is expected\n"
    b = a.replace(b"read(1)", b"read(2)").replace(b" is ", b" == ")
    assert not direction(a, b)[1]


def test_lowercase_class_and_alias_scope():
    a = b"from helpers import *\nclass test_timer:\n    def test_x(self):\n        self.assert_(flag)\n        assert ok\n"
    b = a.replace(b"assert_(", b"assertTrue(")
    assert not direction(a, b)[1]
    assert direction(a, b.replace(b"assert ok", b"pass"))[1]


def test_truth_wrapper_keeps_call_arguments():
    a = b"def test_a(self): self.assertEqual(get(2),'fail')"
    b = b"def test_a(self): self.assertTrue(get(3).endswith('fail'))"
    assert not direction(a, b)[1]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_changed_linear_form_is_mixed(lang):
    from scopeaudit.gitdiff import compare_contents

    path = "test_cost.py"
    old, new = source("a + b <= 10"), source("a + 2*b <= 15")
    report = compare_contents({path: old}, {path: new}, "base", "head", witness=True, lang=lang)
    assert report["status"] == "REVIEW" and not report["directional_priority"]
    (row,) = report["predicate_changes"]
    (item,) = report["signals"]
    assert row["family"] == "linear" and row["relation"] == "mixed"
    assert row["example"] == item["example"] and row["assumption"] == "independent_integers"
    for key, expected in (("new_only", (False, True)), ("old_only", (True, False))):
        a, b = (row["example"][key][k] for k in ("a", "b"))
        assert (a + b <= 10, a + 2 * b <= 15) == expected
        assert f"a={a}, b={b}" in item["message"]
    assert ("独立" if lang == "zh" else "independent") in item["message"]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("0 >= x+y", "0 >= 2*x+3*y"),
        ("-2*x + y < 20", "2*x-y < 1"),
        ("5*x+7*y > 500", "1+y*3 >= 8*x"),
    ],
)
def test_linear_crossings_have_two_integer_witnesses(before, after):
    (row,) = oracle.analyze(source(before), source(after))
    assert row["relation"] == "mixed"
    assert set(row["example"]) == {"type", "old_only", "new_only"}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("x+y <= 2", "2*(x+y) <= 8"),
        ("2*x+3*y <= 0", "4*x+6*y < 3"),
        ("1 > x-y", "-x + y >= -3"),
    ],
)
def test_parallel_integer_bounds_require_a_witness(before, after):
    for a, b, expected, key in (
        (before, after, "wider", "new_only"),
        (after, before, "narrower", "old_only"),
    ):
        (row,) = oracle.analyze(source(a), source(b))
        assert row["relation"] == expected
        assert set(row["example"]) == {"type", key}


@pytest.mark.parametrize(
    "after",
    [
        "2*x+2*y <= 21",
        "x*y<=20",
        "x+2.5*y<=10",
        "x+True*y<=10",
        "x+f(y)<=10",
        "x+2*z<=10",
        "x+y+z<=10",
        "x+2*y<=1000001",
        "x+2*y==15",
        "x+(y**2)<=15",
        "x+0*y <= 10",
        "x + y/2 <= 15",
    ],
)
def test_linear_abstention(after):
    assert not oracle.analyze(source("x+y<=10"), source(after))

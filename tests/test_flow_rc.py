"""Positive, reverse and abstention controls for conditional semantic analysis."""

from textwrap import indent

import pytest

from scopeaudit import oracle
from scopeaudit.facts import parse
from scopeaudit.file_review import analyze_file
from scopeaudit.static import compare_sources


def source(s, args="self"):
    return ("def test_x(" + args + "):\n" + indent(s, "    ") + "\n").encode()


def observed(a, b):
    direct = oracle.analyze(a, b)
    parsed = analyze_file("test_case.py", a, b, True)["predicate_changes"]
    assert parsed == direct
    return direct


@pytest.mark.parametrize(
    "before,after,family",
    [
        ("assert x == [1]", "assert 1 in x", "sequence_member"),
        ("self.assertEqual(v, ('a','b'))", "self.assertIn('b', v)", "sequence_member"),
        (
            "assert names == ['a','b']",
            "assert sorted(names)==sorted(['a','b'])",
            "sequence_order",
        ),
        ("assert x == [1,1]", "assert set(x)=={1}", "multiplicity"),
        ("assert sorted(x)==sorted([1,2])", "assert set(x)==set([1,2])", "multiplicity"),
        ("assert x == [1]", "assert set(x)==set([1])", "multiplicity"),
        ("self.assertCountEqual(x,[1,2])", "assert set(x)=={1,2}", "multiplicity"),
        (
            "expected = [x for x in data]\nself.assertEqual(actual,expected)",
            "expected = [x for x in data]\nself.assertCountEqual(actual,expected)",
            "sequence_order",
        ),
        (
            "expected: list[str] = values()\nassert actual == expected",
            "expected: list[str] = values()\nassert sorted(actual)==sorted(expected)",
            "sequence_order",
        ),
        ("assert x==y", "assert set(x)==set(y)", "multiplicity"),
        (
            "with pytest.raises(TypeError,match='invalid value.'): call()",
            "with pytest.raises(TypeError,match='invalid value'): call()",
            "message",
        ),
        (
            "with pytest.raises(ValueError,match='bad input'): run()",
            "with pytest.raises(ValueError,match='bad'): run()",
            "message",
        ),
    ],
)
def test_loss_is_directional(before, after, family):
    a, b = [source(x, "self,x:list[int],y:list[int]") for x in (before, after)]
    for p, q, rel in ((a, b, "wider"), (b, a, "narrower")):
        assert [(x["family"], x["relation"]) for x in observed(p, q)] == [(family, rel)]


@pytest.mark.parametrize(
    "before,after",
    [
        ("limit = 3\nassert count <= limit", "limit = 8\nassert count <= limit"),
        (
            "value = 3\nlimit = value\nassert count < limit",
            "value = 5\nlimit = value\nassert count < limit",
        ),
        ("threshold = 1+2\nassert count == threshold", "threshold = 1+2\nassert count >= 2"),
        ("alias = item\nassert alias == 7", "assert item >= 6"),
    ],
)
def test_bound_provenance(before, after):
    a, b = [source(x, "item") for x in (before, after)]
    for p, q, rel in ((a, b, "wider"), (b, a, "narrower")):
        rows = observed(p, q)
        assert len(rows) == 1
        assert rows[0]["origin"] == "local_assignment"
        assert rows[0]["relation"] == rel
        assert 1 <= rows[0]["hops"] <= 4


@pytest.mark.parametrize(
    "before,after",
    [
        ("assert x == [1]", "assert 2 in x"),
        ("assert x == [1]", "assert sorted(x)==sorted([1])"),
        ("assert x == [1,1]", "assert sorted(x)==sorted([1,1])"),
        ("assert x == [1,True]", "assert sorted(x)==sorted([1,True])"),
        ("assert x == [1,2]", "assert sorted(x)==sorted([2,3])"),
        ("assert x == [1,2]", "assert sorted(x,key=f)==sorted([1,2])"),
        ("assert x == []", "assert set(x)==set([])"),
        ("assert x == y", "assert sorted(x)==sorted(y)"),
        ("assert x == {1,2}", "assert set(x)==set({1,2})"),
        ("assert x == [1]", "assert set(y)=={1}"),
        ("assert x == [1]", "assert set(x)=={2}"),
        ("set = custom\nassert x == [1]", "set = custom\nassert set(x)=={1}"),
        (
            "limit = 3\nif ok: limit = 2\nassert x < limit",
            "limit = 9\nif ok: limit = 2\nassert x < limit",
        ),
        ("limit = f(3)\nassert x < limit", "limit = f(8)\nassert x < limit"),
        ("v = fetch(1)\nassert v == 4", "v = fetch(2)\nassert v >= 4"),
        (
            "expected=[1,2]\nself.assertEqual(x,expected)",
            "expected=[2,3]\nself.assertCountEqual(x,expected)",
        ),
        (
            "with pytest.raises(ValueError,match='^abc$'): f()",
            "with pytest.raises(ValueError,match='abc'): f()",
        ),
        (
            "with pytest.raises(ValueError,match='(a|b)*'): f()",
            "with pytest.raises(ValueError,match='a'): f()",
        ),
    ],
)
def test_abstain(before, after):
    a, b = source(before), source(after)
    assert not [x for x in observed(a, b) if x["relation"] == "wider"]


@pytest.mark.parametrize(
    "prefix,args",
    [
        ("", "x: bool"),
        ("x = bool(obj)\n", "obj"),
        ("x = isinstance(obj, int)\n", "obj"),
        ("x: bool = decision()\n", ""),
        ("x = valid\n", "valid:bool"),
    ],
)
def test_typed_boolean(prefix, args):
    a, b = [source(prefix + s, args) for s in ("assert x is True", "assert x")]
    (row,) = observed(a, b)
    assert row["relation"] == "no_difference_found"
    d = compare_sources({"a": parse("a", a)}, {"a": parse("a", b)})
    assert not oracle.priority(d, [row])


def test_changing_both_setup_and_bound_is_ambiguous():
    a = source("item=fetch(1)\ncap=3\nassert item <= cap")
    b = source("item=fetch(2)\ncap=8\nassert item <= cap")
    assert not observed(a, b)


def test_mutated_list_is_not_a_constant_sequence():
    a = source("expected=[1,2]\nexpected.clear()\nassert items == expected")
    b = source("expected=[1,2]\nexpected.clear()\nassert sorted(items)==sorted(expected)")
    assert not observed(a, b)


def test_helper_typed_container():
    a = b"def verify(x): assert 'abc' in x\ndef test_a(items:list[str]): verify(items)\n"
    b = a.replace(b"abc", b"ab")
    assert not observed(a, b)


def test_unknown_bool_stays_unknown():
    a, b = [source("x = read()\n" + s) for s in ("assert x is True", "assert x")]
    assert observed(a, b)[0]["relation"] == "wider"


def test_typed_list_member_is_not_text():
    a, b = [
        source("assert " + repr(text) + " in words", "words:list[str]")
        for text in ("alpha", "al")
    ]
    assert not any(r["relation"] == "wider" for r in observed(a, b))


@pytest.mark.parametrize(
    "check,caller",
    [
        ("assert x == 2", "verify(value)"),
        ("return x == 2", "assert verify(value)"),
    ],
)
def test_helper_only(check, caller):
    a = (
        "def verify(x):\n    " + check + "\n\ndef test_a(value):\n    " + caller + "\n"
    ).encode()
    b = a.replace(b"==", b">=")
    (row,) = observed(a, b)
    assert (row["helper"], row["line"], row["call_line"]) == ("verify", 2, 5)
    assert row["relation"] == "wider" and row["definition_changed"]
    assert observed(b, a)[0]["relation"] == "narrower"


def test_helper_change_at_call():
    a = b"def verify(x, bound):\n    assert x <= bound\ndef test_x(value):\n    verify(value, 3)\n"
    (row,) = observed(a, a.replace(b"3", b"8"))
    assert row["line"] == 4 and not row["definition_changed"]
    assert row["relation"] == "wider"


@pytest.mark.parametrize(
    "start,end",
    [
        ("@patch\n", "verify(v)"),
        ("", "pass"),
        ("", "verify = fake\n    verify(v)"),
        ("", "verify(v)\n    verify(v)"),
        ("", "verify(read())"),
        ("", "if ok: verify(v)"),
        ("def verify(x): pass\n", "verify(v)"),
        ("from plugin import *\n", "verify(v)"),
    ],
)
def test_helper_unsupported(start, end):
    a = (start + "def verify(x): assert x == 8\ndef test_a(v):\n    " + end + "\n").encode()
    assert observed(a, a.replace(b"==", b">=")) == []


def test_unrelated_duplicate_does_not_abort_file():
    a = b"def test_a(): pass\ndef test_a(): pass\ndef test_b(): assert x == 4\n"
    (row,) = observed(a, a.replace(b"==", b">="))
    assert row["test"] == "test_b" and row["relation"] == "wider"


def test_body_matched_prior_to_exception_kind():
    a = source("with pytest.raises(TypeError): a()\nwith pytest.raises(TypeError): b()")
    b = source("with pytest.raises(ValueError): b()")
    d = compare_sources({"a": parse("a", a)}, {"a": parse("a", b)})
    assert [
        (f["rule"], f["previous_line"]) for f in d["findings"] if f["severity"] == "high"
    ] == [("assertion_removed", 2)]


def test_ordered_phrase_edits():
    a = source("assert 'title: error' in log\nassert 'msg: invalid' in log")
    b = source("assert 'error' in log\nassert 'invalid' in log")
    assert len([x for x in observed(a, b) if x["relation"] == "wider"]) == 2


def test_never_execute(tmp_path):
    marker = tmp_path / "not-created"
    a = (
        f"def is_ok(x): return open({str(marker)!r}, 'w').write('bad') and x == 2\n"
        "def test_x(value): assert is_ok(value)\n"
    ).encode()
    assert observed(a, a.replace(b"==", b">=")) == []
    assert not marker.exists()


def report_changes(a, b):
    return compare_sources({"a": parse("a", a)}, {"a": parse("a", b)})


def test_consuming_generator_is_a_repair():
    a = source("assert (w in provider.words[pos] for w in words)")
    b = source(
        "assert words\nallowed=provider.words[pos]\nassert all(w in allowed for w in words)"
    )
    d = report_changes(a, b)
    assert d["status"] == "NO_SIGNAL"
    assert [(r["rule"], r["severity"]) for r in d["findings"]] == [
        ("generator_consumed", "info")
    ]
    assert not oracle.priority(d, observed(a, b))
    assert any(f["rule"] == "generator_assert" for f in report_changes(b, a)["findings"])


def test_repair_does_not_erase_other_removed_assert():
    a = source("assert (w in allowed for w in words)\nassert amount == 1")
    b = source("assert all(w in allowed for w in words)")
    d = report_changes(a, b)
    assert [
        (r["rule"], r["previous_line"]) for r in d["findings"] if r["severity"] == "high"
    ] == [("assertion_removed", 3)]


@pytest.mark.parametrize(
    "replacement",
    [
        "assert all(w in allowed for w in others)",
        "assert all(w in other for w in words)",
        "assert any(w in allowed for w in words)",
        "assert all(w in allowed for w in words if w)",
        "all=custom\nassert all(w in allowed for w in words)",
        "assert all(w not in allowed for w in words)",
        "assert (w in allowed for w in words)",
    ],
)
def test_repair_requires_same_membership(replacement):
    d = report_changes(source("assert (w in allowed for w in words)"), source(replacement))
    assert not any(r["rule"] == "generator_consumed" for r in d["findings"])

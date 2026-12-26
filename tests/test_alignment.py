"""Cross-file regression controls for the v0.8 directional queue."""

import json
import shutil

import pytest

from scopeaudit import oracle
from scopeaudit.__main__ import main
from scopeaudit.facts import parse
from scopeaudit.static import compare_sources

from .test_git_review import git


def case(body):
    return ("def test_a():\n    " + body.replace("\n", "\n    ") + "\n").encode()


def report(a, b):
    return compare_sources(
        {"test_case.py": parse("test_case.py", a)}, {"test_case.py": parse("test_case.py", b)}
    )


@pytest.mark.parametrize(
    "a,b",
    [
        ("assert obj.code is 'ok'", "assert obj.code == 'ok'"),
        ("assert query(7) is expected", "assert query(7) == expected"),
        ("assert dt == stamp(2)", "assert dt >= stamp(2)"),
        ("assert got == token", "assert token in got"),
        (
            "assert obj.payload == src.encode()+b'!'",
            "assert obj.payload.startswith(src.encode()+b'!')",
        ),
        ("assert result == head", "assert result.endswith(head)"),
        ("assert response == expected", "assert response in [expected, alternative]"),
        ("self.assertEqual(value, marker)", "self.assertLessEqual(value, marker)"),
        ("assert x > bound", "assert x >= bound"),
        ("assert size == width", "assert size == pytest.approx(width)"),
        (
            "with pytest.raises(ValueError): f()",
            "with pytest.raises((ValueError, KeyError)): f()",
        ),
        (
            "with self.assertRaises(TypeError): f()",
            "with self.assertRaises(Exception) as e: f()",
        ),
        (
            "with pytest.raises(LookupError,match='x'): f()",
            "with pytest.raises(LookupError,match=None): f()",
        ),
    ],
)
def test_reversible(a, b):
    p, q = case(a), case(b)
    changes = oracle.analyze(p, q)
    assert changes[0]["relation"] == "wider"
    assert oracle.priority(report(p, q), changes)
    inverse = oracle.analyze(q, p)
    assert inverse[0]["relation"] == "narrower"
    assert not oracle.priority(report(q, p), inverse)


@pytest.mark.parametrize(
    "a,b",
    [
        ("assert x is None", "assert x == None"),
        ("assert type(x) is str", "assert type(x) == str"),
        ("assert x is int", "assert x == int"),
        ("assert f(2) == bound", "assert f(5) >= bound"),
        ("assert a == token", "assert other in a"),
        ("assert a == token", "assert a.startswith(token, 2)"),
        ("with pytest.raises(ValueError): f()", "with pytest.raises(Exception): g()"),
        ("with pytest.raises(ValueError): f()", "with pytest.raises(Exception,match='x'): f()"),
        (
            "with pytest.raises(CustomError): f()",
            "with pytest.raises((CustomError, Other)): f()",
        ),
        (
            "with pytest.raises(ValueError): f()",
            "with pytest.raises((ValueError, UnicodeError)): f()",
        ),
        ("if a: assert value==3", "if b: assert value>=3"),
        ("while a: assert value==3", "if a: assert value>=3"),
        ("if a:\n    assert x==9", "if a:\n    pass\nelse:\n    assert x>=9"),
        ("assert n==3\nassert n==4", "assert n>0\nassert n>=2"),
        ("def helper(): assert a == 1", "def helper(): assert a >= 1"),
        ("val = read(1)\nassert val==2", "val = read(2)\nassert val>=2"),
    ],
)
def test_no_unqualified_wider(a, b):
    assert all(r["relation"] != "wider" for r in oracle.analyze(case(a), case(b)))


def test_nested_branches_reordering():
    a = case("if ok:\n    assert x == 2\n    assert y == 8\nelse:\n    assert x == 1")
    b = case("if ok:\n    assert y >= 8\n    assert x >= 2\nelse:\n    assert x == 2")
    assert {
        (r["previous_line"], r["line"])
        for r in oracle.analyze(a, b)
        if r["relation"] == "wider"
    } == {(3, 4), (4, 3)}


@pytest.mark.parametrize(
    "header", ["for x in data:", "while go:", "with lock():", "if enabled:"]
)
def test_scoped(header):
    a, b = [case(header + "\n    assert x " + op + " 5") for op in ("==", ">=")]
    assert oracle.analyze(a, b)[0]["line"] == 3


def test_raises_repeated_blocks():
    a = case(
        "with pytest.raises(KeyError, match='z'): read()\nassert x\nwith pytest.raises(KeyError, match='z'): read()"
    )
    b = a.replace(b", match='z'", b"")
    assert [r["line"] for r in oracle.analyze(a, b)] == [2, 4]


def test_constant_added_safely(tmp_path):
    a = b"EDGE = 5\n" + case("self.assertGreaterEqual(now() - t, EDGE)")
    b = b"DELTA = 0.5\n" + a.replace(b"t, EDGE)", b"t, EDGE - DELTA)")
    result = oracle.analyze(a, b)[0]
    assert result["relation"] == "wider" and result["assumption"] == "single_module_number"
    assert not oracle.analyze(a, b + b"DELTA = 7\n")
    assert not oracle.analyze(a, b.replace(b"test_a()", b"test_a(DELTA)"))
    side = tmp_path / "never"
    assert not oracle.analyze(a, b.replace(b"0.5", f"open({str(side)!r},'w')".encode()))
    assert not side.exists()


def test_collection_is_not_a_prefix():
    a = case(
        "def names(): return [item for item in source]\nassert 'abc' in names()\nassert x==3"
    )
    b = a.replace(b"abc", b"ab").replace(b"==3", b"==4")
    assert not oracle.priority(report(a, b), oracle.analyze(a, b))


@pytest.mark.parametrize(
    "statement,rule",
    [
        ("assert (ok(k) for k in items)", "generator_assert"),
        ("assert (ok, 'msg')", "tuple_assert"),
        ("assert m.assert_called_once", "uncalled_mock"),
        ("f(x)==2", "unused_comparison"),
    ],
)
def test_ineffective_check(statement, rule):
    q = case(statement)
    assert report(case("pass"), q)["findings"][0]["rule"] == rule
    assert not report(q, q)["findings"]


@pytest.mark.parametrize(
    "statement",
    [
        "assert all(ok(k) for k in items)",
        "with pytest.raises(TypeError): x < y",
        "with self.assertRaises(TypeError): x < y",
        "try:\n    x < y\nexcept TypeError: pass",
        "assert (*parts,)",
        "assert m.called",
    ],
)
def test_non_hazards(statement):
    assert not report(case("pass"), case(statement))["findings"]


@pytest.mark.skipif(not shutil.which("git"), reason="requires git")
def test_snapshot_and_directional_cli(tmp_path, capsys):
    git(tmp_path, "init", "-q")
    f = tmp_path / "test_widget.py"
    f.write_bytes(case("assert rate == bound\nf(x) == y"))
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    f.write_bytes(case("assert rate >= bound\nassert f(x) == y"))
    cmd = ["diff", "--repo", str(tmp_path), "--json"]
    assert main([*cmd, "--snapshot"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["snapshot"] and d["findings"][0]["rule"] == "unused_comparison"
    assert main([*cmd, "--fail-on-directional"]) == 1
    assert json.loads(capsys.readouterr().out)["directional_priority"]
    assert main([*cmd, "--snapshot", "--staged"]) == 2

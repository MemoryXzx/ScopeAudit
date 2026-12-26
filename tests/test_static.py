import json

import pytest

from scopeaudit.facts import parse
from scopeaudit.static import compare_sources


def compare(left, right):
    def src(body):
        return parse(
            "test_a.py", ("def test_a():\n    " + body.replace("\n", "\n    ") + "\n").encode()
        )

    return compare_sources({"test_a.py": src(left)}, {"test_a.py": src(right)})


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("assert result == 100", "assert result > 0", "constraint_relaxed"),
        ("assert result == 'foo'", "assert result != ''", "constraint_relaxed"),
        ("assert result == 0", "assert result is not None", "constraint_relaxed"),
        ("assert result == 100", "assert result in (100,101)", "constraint_relaxed"),
        ("assert result == 100", "assert result", "exact_to_truth"),
        ("assert passed(60) is True", "assert isinstance(passed(60),bool)", "exact_to_type"),
        ("assert passed(60)", "assert passed(61)", "input_changed"),
        ("assert x == 60", "assert x == 61", "expectation_changed"),
        ("assert x > 4", "assert x >= 4", "constraint_relaxed"),
        ("assert x >= 4", "assert x > 6", None),
        ("assert x < -10", "assert x < -1", "constraint_relaxed"),
        ("assert x < -10", "assert x < -14", None),
        ("assert x == 1", "assert x > 5", "expectation_changed"),
        ("assert x in {1,2}", "assert x in {1,2,3}", "constraint_relaxed"),
        (
            "assert x == pytest.approx(5, abs=0.01)",
            "assert x == pytest.approx(5, abs=0.5)",
            "tolerance_relaxed",
        ),
        ("assert ok", "assert True", "vacuous"),
        ("assert ok", "assert x is x", "vacuous"),
        ("assert ok", "pass", "assertion_removed"),
        ("assert ok\nassert ok", "assert ok", "redundant_removed"),
        ("assert x\nassert y", "assert y\nassert x", None),
        ("assert x == 5", "assert 5 == x # formatting", None),
        ("assert x == 5, 'one'", "assert x == 5, 'two'", None),
        ("assert x", "assert x\nassert y", None),
        (
            "with pytest.raises(ValueError): f()",
            "with pytest.raises(Exception): f()",
            "exception_broadened",
        ),
        (
            "with pytest.raises(KeyError, match='no'): f()",
            "with pytest.raises(KeyError): f()",
            "exception_match_removed",
        ),
        ("self.assertEqual(n,7)", "self.assertIn(n,{7,14})", "constraint_relaxed"),
        ("self.assertEqual(n,7)", "self.assertGreater(n,0)", "constraint_relaxed"),
        ("self.assertIs(f(5), True)", "self.assertTrue(f(5))", "exact_to_truth"),
        ("self.assertEqual(n,7)", "self.assertIsInstance(n,int)", "exact_to_type"),
        (
            "self.assertRaises(IndexError,f)",
            "self.assertRaises(Exception,f)",
            "exception_broadened",
        ),
        ("assert x", "pytest.skip('unavailable')\nassert x", "skip_call_added"),
        ("assert x", "def helper():\n    assert x\npass", "assertion_removed"),
    ],
)
def test_change(left, right, expected):
    result = compare(left, right)
    actual = [i["rule"] for i in result["findings"]]
    assert actual == ([expected] if expected else []), result


@pytest.mark.parametrize(
    ("decorator", "expected"),
    [
        ("@pytest.mark.skip", "skip_added"),
        ("@pytest.mark.skipif(windows)", "skipif_added"),
        ("@pytest.mark.skipif(False)", None),
        ("@pytest.mark.xfail", "xfail_added"),
        ("@unittest.skipUnless(ready,'reason')", "skipif_added"),
    ],
)
def test_marks(decorator, expected):
    src = "class TestItem:\n    async def test_data(self): assert ok\n"
    a = parse("test_a.py", src.encode())
    b = parse("test_a.py", (decorator + "\n" + src).encode())
    r = compare_sources({"a": a}, {"a": b})
    assert [f["rule"] for f in r["findings"]] == ([expected] if expected else [])


def test_removed_parameter_and_function():
    a = b"@pytest.mark.parametrize('x',[1,2,3])\ndef test_a(x): assert x\ndef test_b(): pass"
    b = a.split(b"\ndef test_b")[0].replace(b"1,2,3", b"1,2")
    r = compare_sources({"a": parse("a", a)}, {"a": parse("a", b)})
    assert {f["rule"] for f in r["findings"]} == {"parameter_removed", "test_removed"}


def test_move_and_duplicate():
    a = b"def test_a(): assert x"
    b = a.replace(b"test_a", b"test_b")
    r = compare_sources({"first": parse("first", a)}, {"second": parse("second", b)})
    assert r["matched_moves"] == 1
    assert r["findings"][0]["rule"] == "test_moved"
    duplicate = compare_sources({}, {"c": parse("c", b + b"\n" + b)})
    assert duplicate["findings"][0]["occurrences"] == [1, 2]


def test_invalid_syntax_does_not_create_deletions():
    result = compare_sources(
        {"a": parse("a", b"def test_1(): pass")}, {"a": parse("a", b"def :")}
    )
    assert result["status"] == "PARTIAL"
    assert [i["rule"] for i in result["findings"]] == ["parse_error"]


def test_fact_extraction_is_not_execution(tmp_path):
    text = f"open({str(tmp_path / 'unexpected')!r},'w')\ndef test_x(): assert result == 'sensitive-sample'"
    obj = parse("a", text.encode())
    assert not (tmp_path / "unexpected").exists()
    assert "sensitive-sample" not in json.dumps(obj)


def test_simple_local_binding():
    r = compare("answer=passed(60)\nassert answer", "answer=passed(61)\nassert answer")
    assert r["findings"][0]["rule"] == "input_changed"
    assert r["findings"][0]["via"] == "local_assignment"


def test_stronger_condition_not_reported_as_a_loss():
    assert not compare("assert amount > 0", "assert amount == 100")["findings"]


def test_harmless_decorator_move():
    src = b"@pytest.mark.skip\ndef test_old(): pass"
    r = compare_sources(
        {"a": parse("a", src)}, {"b": parse("b", src.replace(b"test_old", b"test_new"))}
    )
    assert [f["rule"] for f in r["findings"]] == ["test_moved"]


def test_redundant_check_keeps_section_location():
    result = compare(
        "assert start\nassert x\nassert x\nassert y\nassert x\nassert end",
        "assert start\nassert x\nassert y\nassert x\nassert end",
    )
    (item,) = result["findings"]
    assert item["rule"] == "redundant_removed"
    assert item["previous_line"] == 4 and item["line"] is None

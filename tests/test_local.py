import pytest

from scopeaudit.local import local_search


def body(check):
    return (
        "def test_check():\n    result = fetch()\n    assert ready()\n    " + check + "\n"
    ).encode()


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("self.assertEqual(result,7)", "self.assertIn(result,{7,14})", 14),
        ("assert request().code == 100", "assert request().code >= 100", 101),
        ("assert result[0] == 2", "assert result[0] in {2,3}", 3),
    ],
)
def test_local_condition(left, right, expected):
    (row,) = local_search(body(left), body(right))
    assert row["example"] == expected and row["line"] == 4 and row["previous_line"] == 4
    assert row["assumption"] == "same_scalar_at_this_assertion_only"


@pytest.mark.parametrize(
    "right",
    [
        "assert different==101",
        "assert result>=other_limit",
        "assert result == 7\n    assert another",
        "if result: return",
        "assert result == 100",
    ],
)
def test_ambiguous_pair_is_not_a_local_witness(right):
    assert local_search(body("assert result == 100"), body(right)) == []


def test_no_execution_of_shared_call(tmp_path):
    path = tmp_path / "marker"
    lhs = f"assert open({str(path)!r}, 'w') == 100"
    rhs = lhs.replace("== 100", "> 0")
    assert local_search(body(lhs), body(rhs))[0]["lost"] > 0
    assert not path.exists()


def test_string_literal_comparisons_do_not_use_an_integer_counterexample():
    (r,) = local_search(body("assert result == 'foo'"), body("assert result != ''"))
    assert r["string_only"] and r["example"]["string_length"] > 0

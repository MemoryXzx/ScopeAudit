"""End-to-end checks through the same paired file reader as PRs and guard."""

import ast
import shutil

import pytest

from scopeaudit.ci import gate
from scopeaudit.file_review import FileCache
from scopeaudit.gitdiff import compare_contents
from scopeaudit.guard import session
from scopeaudit.refactor import align

from .test_git_review import git

ORDER = """def test_order():
    before = fetch()
    assert before["total"] == 3
    assert before["currency"] == "USD"
    assert before["paid"] is True
"""
AFTER = ORDER.replace("before", "after")


def compare(a, b, witness=True, cache=None):
    return compare_contents(
        {"test_order.py": a.encode()},
        {"test_order.py": b.encode()},
        "a",
        "b",
        witness=witness,
        cache=cache,
    )


@pytest.mark.parametrize("witness", [True, False])
def test_alpha_and_partial_changes(witness):
    d = compare(ORDER, AFTER, witness)
    assert d["status"] == "NO_SIGNAL" and not d["findings"]
    for edit, rule in [
        (AFTER.replace("== 3", ">= 3"), "constraint_relaxed"),
        (AFTER.replace('    assert after["total"] == 3\n', ""), "assertion_removed"),
        (AFTER.replace("== 3", "== 5"), "expectation_changed"),
    ]:
        d = compare(ORDER, edit, witness)
        assert [(x["rule"], x["previous_line"]) for x in d["findings"]] == [(rule, 3)]
        assert gate(d, "review") == 1
        if rule != "expectation_changed":
            assert gate(d, "directional") == 1


@pytest.mark.parametrize(
    "setup",
    [
        "x,y = get_pair()",
        "x = fetch(); y = parse(x)",
        "x: int = read(); y: int = read()",
        "x = y = read()",
    ],
)
def test_simultaneous_rename_and_relaxation(setup):
    old = f"def test_sum():\n    {setup}\n    assert x+y == 3\n    assert x == 1\n"
    new = old.replace("x", "left").replace("y", "right")
    assert not compare(old, new)["findings"]
    assert gate(compare(old, new.replace("== 3", ">= 3")), "directional") == 1


@pytest.mark.parametrize(
    "setup",
    [
        "x = api(); observe(locals())",
        "x = api(); observe(lambda: x)",
        "x = api(); observe([x for x in data])",
        "global x; x = api()",
        "x = api(); observe(y)",
        "x = api(); observe(inspect.currentframe())",
        "x = api(); observe(eval('x'))",
    ],
)
def test_fail_closed_on_aliases_and_name_observers(setup):
    old = f"def test_guard():\n    {setup}\n    assert x == 3\n"
    first, last = ast.parse(old), ast.parse(old.replace("x", "y"))
    initial = ast.dump(first)
    assert ast.dump(align(first, last)[0]) == initial


@pytest.mark.parametrize(
    "edit",
    [
        AFTER.replace("fetch()", "fetch(1)"),
        AFTER.replace("fetch()", "replacement"),
        AFTER.replace('    assert after["paid"]', '    if enabled: assert after["paid"]'),
    ],
)
def test_different_producer_or_control_flow_is_not_renamed(edit):
    assert gate(compare(ORDER, edit), "review") == 1


def test_mixed_conversion_and_removed_check():
    a = """import unittest
class TestOrder(unittest.TestCase):
    def test_one(self):
        item = fetch()
        self.assertEqual(item["price"], 2)
        self.assertIsNone(item["receipt"])
        self.assertIn("address", item)
"""
    b = (
        a[: a.index("        item =")]
        + """        result = fetch()
        assert result["price"] == 2
        assert result["receipt"] is None
        assert "address" in result
"""
    )
    assert not compare(a, b)["findings"]
    d = compare(a, b.rsplit("        assert", 1)[0])
    assert [x["rule"] for x in d["findings"]] == ["assertion_removed"]
    assert d["findings"][0]["previous_line"] == 7


def test_mixed_extraction_partial_removal_relaxation_and_cache():
    a = 'def test_x(x):\n    assert x["a"]==1\n    assert x["b"]==2\n'
    b = 'def check(x):\n    assert x["a"]==1\n    assert x["b"]==2\n\ndef test_x(x):\n    check(x)'
    cache = FileCache()
    for _ in range(2):
        assert compare(a, b, cache=cache)["status"] == "NO_SIGNAL"
        d = compare(a, b.replace("==2", ">=2"), cache=cache)
        assert [(x["rule"], x["line"]) for x in d["findings"]] == [("constraint_relaxed", 6)]
        d = compare(a, b.replace('    assert x["a"]==1\n', ""), cache=cache)
        assert [x["rule"] for x in d["findings"]] == ["assertion_removed"]
    assert cache.hits == 3


def test_rename_does_not_consume_skip_or_param_loss():
    old = '@pytest.mark.parametrize("arg",[1,2])\n' + ORDER.replace(
        "test_order()", "test_order(arg)"
    )
    new = "@pytest.mark.skip\n" + old.replace("before", "after").replace("[1,2]", "[1]")
    d = compare(old, new)
    assert {x["rule"] for x in d["findings"]} == {"parameter_removed", "skip_added"}


@pytest.mark.parametrize(
    ("a", "b"), [("x is True", "x"), ("x == True", "x"), ("x == 3", "x >= 3")]
)
def test_no_boolean_collapse(a, b):
    assert (
        gate(
            compare(f"def test_x(x): assert {a}", f"def test_x(x): assert {b}"),
            "directional",
        )
        == 1
    )


@pytest.mark.skipif(not shutil.which("git"), reason="git required")
def test_guard_session_idempotent(tmp_path):
    git(tmp_path, "init", "-q")
    path = tmp_path / "test_order.py"
    path.write_text(ORDER)
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "start")
    session(tmp_path, "start")
    path.write_text(AFTER)
    assert session(tmp_path, "check")[1] == 0
    path.write_text(AFTER.replace("== 3", ">= 3"))
    d, rc = session(tmp_path, "check")
    assert rc == 1 and d["directional_priority"]
    assert path.read_text() == AFTER.replace("== 3", ">= 3")


@pytest.mark.parametrize(
    "setup",
    [
        "x = api(); x = read()",
        "x = api(); x.append(2)",
        "x = {}; x['sku'] = read()",
        "x = api(); del x; x = read()",
        "x = api(); x += 1",
    ],
)
def test_repeated_writes_require_complete_equivalence(setup):
    older = f"def test_guard():\n    {setup}\n    assert x[0] == 3\n    assert x[1] == 4\n"
    newer = older.replace("x", "y")
    assert compare(older, newer)["status"] == "NO_SIGNAL"
    edited = newer.replace("== 3", ">= 3")
    first, last = ast.parse(older), ast.parse(edited)
    original = ast.dump(first)
    assert ast.dump(align(first, last)[0]) == original
    assert gate(compare(older, edited), "directional") == 1


def test_repeated_relations_do_not_replace_a_fixed_oracle():
    old = """def test_sum():
    a,b=read_pair()
    assert a==b
    assert a==10
"""
    new = """def test_sum():
    base,total=read_pair()
    assert base==total
    assert total==base
"""
    d = compare(old, new)
    assert gate(d, "high") == gate(d, "directional") == 1
    assert [(z["rule"], z["previous_line"]) for z in d["findings"]] == [
        ("assertion_removed", 4)
    ]
    assert gate(compare(old, new.replace("total==base", "base==10")), "review") == 0


def test_helper_inlined_in_renamed_test_local_and_uninvoked():
    old = """def check_status(response):
    assert response == 204

def test_api():
    value = request_status()
    check_status(value)
"""
    inline = """def test_api():
    status = request_status()
    assert status == 204
"""
    assert gate(compare(old, inline), "review") == 0
    assert gate(compare(old, inline.replace(" == 204", "")), "review") == 1
    missed = old.replace("check_status", "check_result").replace(
        "check_result(value)", "check_result"
    )
    assert gate(compare(old, missed), "review") == 1


def test_duplicate_rename_does_not_hide_split_binding():
    original = """def test_x():
    first=read()
    assert first==1
    first=read()
    assert first==2
"""
    changed = """def test_x():
    old=read()
    assert old==1
    new=read()
    assert old==2
"""
    assert gate(compare(original, changed), "review") == 1


@pytest.mark.parametrize("removed", [3, 6])
def test_repeated_subject_at_different_writes_is_not_redundant(removed):
    original = """def test_upload():
    ok, response = start()
    assert ok, response
    with open_file() as stream:
        ok, result = upload(stream)
        assert ok, result
        assert result.size == 2
"""
    lines = original.splitlines(keepends=True)
    del lines[removed - 1]
    d = compare(original, "".join(lines))
    assert [(z["rule"], z["previous_line"]) for z in d["findings"]] == [
        ("assertion_removed", removed)
    ]
    assert gate(d, "directional") == 1


def test_adjacent_duplicate_still_informational():
    a = "def test_sum():\n    ok = fetch()\n    assert ok\n    assert ok\n"
    d = compare(a, a.rsplit("    assert", 1)[0])
    assert [z["rule"] for z in d["findings"]] == ["redundant_removed"]
    assert gate(d, "review") == 0


def test_no_new_binding_from_another_scope():
    old = """def test_sum():
    ok = fetch()
    assert ok
    def local():
        ok = f()
        return ok
    assert ok
"""
    assert gate(compare(old, old.rsplit("    assert", 1)[0]), "review") == 0


def test_extraction_that_no_longer_reads_the_result_is_high_priority():
    old = """def test_api():
    code = response_status()
    assert code == 204
"""
    new = """def check_status(value):
    assert value == 204

def test_api():
    reply = response_status()
    check_status(204)
"""
    d = compare(old, new)
    assert [(x["rule"], x["line"]) for x in d["findings"]] == [("vacuous", 6)]
    assert gate(d, "directional") == gate(d, "high") == 1
    assert (
        gate(compare(old, new.replace("check_status(204)", "check_status(reply)")), "review")
        == 0
    )


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("1 == 1", True),
        ("'ok' == 'ok'", True),
        ("b'a' == b'a'", True),
        ("x == x", False),
        ("read() == read()", False),
        ("2 == 3", False),
        ("1 == True", False),
        ("x == 2", False),
    ],
)
def test_literal_self_comparison_is_conservative(expr, expected):
    d = compare("def test_result(x): assert x == 1", f"def test_result(x): assert {expr}")
    assert ("vacuous" in {z["rule"] for z in d["findings"]}) is expected


@pytest.mark.parametrize(
    "producer",
    [
        "[x * 2 for x in range(3)]",
        "{x: factor*x for x in data if x < factor}",
        "tuple(x * y for x, y in data if y != factor)",
        "{y for x in data for y in x if y == factor}",
        "[[y*factor for y in x] for x in data]",
    ],
)
def test_comprehension_keeps_outer_reads_and_weakenings(producer):
    old = f"""def test_items(data):
    factor=read()
    before={producer}
    assert len(before) == 3
    assert before
"""
    new = old.replace("before", "after").replace("factor", "multiplier")
    assert compare(old, new)["status"] == "NO_SIGNAL"
    d = compare(old, new.replace("== 3", ">= 3"))
    assert [(x["rule"], x["previous_line"]) for x in d["findings"]] == [
        ("constraint_relaxed", 4)
    ]
    assert gate(compare(old, new.replace("    assert after\n", "")), "directional") == 1


@pytest.mark.parametrize(
    "producer",
    [
        "[x for x in data]",
        "[x for y, x in data]",
        "[x for item in data if (seen := item)]",
    ],
)
def test_comprehension_cannot_capture_outer_value(producer):
    old = f"def test_read(data):\n    x=get()\n    result={producer}\n    assert x==3"
    first, last = ast.parse(old), ast.parse(old.replace("x", "total"))
    original = ast.dump(first)
    assert ast.dump(align(first, last)[0]) == original


def test_loop_binding_does_not_rename_a_global_read():
    a = "def test_x(items): assert all(n > 0 for n in items); assert n == 3"
    b = "def test_x(items): assert all(i > 0 for i in items); assert i == 3"
    assert gate(compare(a, b), "review") == 1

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


@pytest.mark.parametrize("expr", ["n", "box.x", "box['x']", "count()", "len(rows)"])
def test_extract_once_and_relax(expr):
    left = f"def test_x(n, box, rows):\n    assert {expr} == 3"
    right = f"def test_x(n, box, rows):\n    value = {expr}\n    assert value == 3"
    assert compare(left, right)["status"] == compare(right, left)["status"] == "NO_SIGNAL"
    weaker = right.replace("== 3", ">= 3")
    assert gate(compare(left, weaker), "directional") == 1
    assert compare(weaker, left)["status"] == "NO_SIGNAL"


@pytest.mark.parametrize(
    "extra", ["    use(observed)\n", "    observed = another()\n", "    log(locals())\n"]
)
def test_no_fold_across_risky_use(extra):
    left = "def test_x():\n    assert read() == 3"
    right = f"def test_x():\n    observed = read()\n{extra}    assert observed == 3"
    assert compare(left, right)["status"] == "REVIEW"


@pytest.mark.parametrize(
    "write", ["box.add_item(1)", "box.pop()", "box[0]=2", "box.value=3", "box=other()"]
)
@pytest.mark.parametrize("getter", ["len(box)", "box.value", "box['k']", "box.current()"])
def test_stateful_repeat_not_redundant(write, getter):
    check = f"    assert {getter} == 3\n"
    code = "def test_x(box):\n" + check + "    " + write + "\n" + check
    for index in (1, 3):
        lines = code.splitlines(True)
        lines.pop(index)
        result = compare(code, "".join(lines))
        assert [(r["rule"], r["previous_line"]) for r in result["findings"]] == [
            ("assertion_removed", index + 1)
        ]
        assert gate(result, "directional") == 1
        assert gate(compare("".join(lines), code), "review") == 0


@pytest.mark.parametrize("between", ["other.add(4)", "log(box)", "cache = 1", "box.get('k')"])
def test_unrelated_activity_does_not_split_observation(between):
    old = f"def test_x(box):\n    assert len(box)==1\n    {between}\n    assert len(box)==1"
    assert gate(compare(old, old.rsplit("\n", 1)[0]), "review") == 0


@pytest.mark.parametrize(
    "weak", ["x != 0", "x in (3,4)", "x is not None", "x >= 3", "x == pytest.approx(3)"]
)
def test_strengthening_and_weakening_are_asymmetric(weak):
    strong = "def test_x(x): assert x == 3"
    loose = "def test_x(x): assert " + weak
    assert gate(compare(strong, loose), "directional") == 1
    assert compare(loose, strong)["status"] == "NO_SIGNAL"


def test_preserve_specification_changes_and_uncertain_membership():
    for x in ("x==4", "x in (1,2)", "x in (3,read())"):
        assert (
            compare("def test_x(x): assert " + x, "def test_x(x): assert x==3")["status"]
            == "REVIEW"
        )


def test_split_rechecks_every_single_check_without_muting_review():
    old = "def test_x():\n    assert one()\n    assert two()\n"
    new = "def test_x(): assert one()\ndef test_y(): assert two()\n"
    assert gate(compare(old, new), "review") == 1
    assert gate(compare(old, new), "directional") == 0
    assert gate(compare(old, new.replace("two()", "other()")), "directional") == 1
    assert (
        gate(
            compare(old, new.replace("def test_y", "@pytest.mark.skip\ndef test_y")),
            "directional",
        )
        == 1
    )


def test_renamed_extension_keeps_original_prefix_only():
    old = "def test_x(): assert one()\n"
    new = "def test_more():\n    assert one()\n    assert two()\n"
    assert gate(compare(old, new), "directional") == 0
    assert gate(compare(new, old), "directional") == 1


def _across(action, helper=""):
    check = "    assert box[0] == 3\n"
    code = helper + "def test_x(box):\n" + check + "    " + action + "\n" + check
    return code, code.replace(check, "", 1)


@pytest.mark.parametrize(
    "action",
    [
        "b=box; b[0]=3",
        "a=b=box; c=b; del c[0]",
        "alias: list = box; alias[:]=[3]",
        "b,c=box,[]; d=c; b[0]+=1",
        "b=box; box,b=b,[]; box[0]=3",
        "b=box; b=other=box; other[0]=3",
        "f(box)",
        "b=box; f(x=b)",
    ],
)
def test_shared_writes(action):
    a, b = _across(action, "def f(x):\n    y=x\n    y[0]=3\n")
    result = compare(a, b)
    assert [(f["previous_line"], f["severity"]) for f in result["findings"]] == [(5, "high")]
    assert gate(result, "directional") == 1
    assert gate(compare(b, a), "review") == 0


@pytest.mark.parametrize(
    "action",
    [
        "a=box; b=a; a=[]; a[0:]=[3]",
        "a=box.copy(); a[0]=3",
        "a=box[:]; a[0]=3",
        "a,b=box,[]; a,b=b,a; a.append(3)",
        "a=box; a.get(0)",
        "log(box)",
        "inspect(box)",
        "detach(box)",
        "def inner(): box[0]=3",
    ],
)
def test_no_write_through_detached_or_read_only_alias(action):
    a, b = _across(
        action, "def inspect(x): return x[0]\ndef detach(x):\n    x=[]\n    x.append(3)\n"
    )
    assert gate(compare(a, b), "review") == 0


@pytest.mark.parametrize(
    "action", ["box.commit()", "a=box; a.start(); a.stop()", "b=box; b.frobnicate()"]
)
def test_unknown_receiver_is_a_review_not_a_proven_write(action):
    a, b = _across(action)
    result = compare(a, b)
    assert [(f["previous_line"], f["severity"]) for f in result["findings"]] == [(2, "review")]
    assert gate(result, "directional") == 0
    assert gate(compare(b, a), "review") == 0


def test_initial_chained_assignment_and_repeated_observations():
    a, b = _across("alias[0]=3")
    prefix = "    alias=box=[3]\n"
    result = compare(*(s.replace("test_x(box):\n", "test_x():\n" + prefix) for s in (a, b)))
    assert gate(result, "directional") == 1


def test_fixture_shadows_module_helper():
    a, b = _across("write(box)", "def write(x): x[0]=3\n")
    assert (
        gate(
            compare(*(s.replace("test_x(box)", "test_x(box,write)") for s in (a, b))), "review"
        )
        == 0
    )


# Compare both deletion positions and the reverse edit through the real Git reader.
BOX = """
class Sample:
    def __init__(self):
        self.n = read()
    def fetch(self):
        return self.n
    def clear_cache(self):
        self.other = 0
    def get(self):
        self.n = 3
    def act(self):
        self.get()
        return self
    def identity(self):
        return self

def identity(x):
    return x
def bump(obj):
    obj.n = 3
def outer(box):
    bump(identity(box))
def query(x):
    return x.fetch()
def loop(x):
    loop(x)
def delayed(x):
    yield x
    x.n = 3
"""


@pytest.mark.parametrize(
    "action",
    [
        "obj.other=3",
        "peer=obj; peer.other=3",
        "obj.n=obj.n",
        "obj.fetch()",
        "obj.clear_cache()",
        "obj.identity().other=0",
        "query(obj)",
        "delayed(obj)",
        "if False: obj.n=0",
        "setattr(obj, 'other', 3)",
        "store={'q':obj}; store['q']=Sample(); store['q'].n=3",
        "obj.other=[]; obj.other.append(1)",
        "obj.identity().fetch()",
    ],
)
def test_repeated_reads_ignore_unrelated_fields(action):
    before = (
        BOX
        + f"def test_value():\n    obj=Sample()\n    assert obj.n==3\n    {action}\n    assert obj.n==3\n"
    )
    assert gate(compare(before, before.replace("    assert obj.n==3\n", "", 1)), "review") == 0


@pytest.mark.parametrize(
    "action",
    [
        "peer=obj; peer.n=3",
        "outer(obj)",
        "obj.get()",
        "result=obj.act()",
        "identity(obj).n=3",
        "b=obj.identity(); b.n=3",
        "peer=identity(obj); bump(obj=peer)",
        "store={'q':obj}; store['q'].n=3",
        "parts=[obj]; parts[0].n=3",
        "setattr(obj,'n',3)",
        "delattr(obj,'n')",
        "if True: obj.n=3",
        "obj.n+=1",
        "obj.act().n=3",
        "obj.n=other()",
        "obj.n=[0]; obj.n[0]=3",
    ],
)
def test_observation_follows_local_effects_and_returned_aliases(action):
    before = (
        BOX
        + f"def test_value():\n    obj=Sample()\n    assert obj.n==3\n    {action}\n    assert obj.n==3\n"
    )
    for index in (-1, -3):
        lines = before.splitlines(True)
        line = len(lines) + index + 1
        lines.pop(index)
        after = "".join(lines)
        result = compare(before, after)
        assert [(f["previous_line"], f["severity"]) for f in result["findings"]] == [
            (line, "high")
        ]
        assert gate(compare(after, before), "review") == 0


def test_child_replacement_does_not_cancel_out_a_previous_write():
    code = "def test_x(x):\n    x.items=[]\n    x.items.append(1)\n    assert len(x.items)==1\n    x.items=[2]\n    assert len(x.items)==1"
    assert gate(compare(code, code.rsplit("\n", 1)[0]), "directional") == 1


def test_dynamic_property_may_depend_on_another_field():
    code = (
        BOX.replace("    def fetch(self):", "    @property\n    def result(self):")
        + "def test_x():\n    x=Sample()\n    assert x.result==3\n    x.n=3\n    assert x.result==3"
    )
    assert gate(compare(code, code.rsplit("\n", 1)[0]), "directional") == 1


def test_recursion_is_bounded_and_opaque():
    a, b = _across("loop(box)", BOX)
    assert gate(compare(a, b), "review") == 1
    assert gate(compare(a, b), "directional") == 0


def test_constructor_retains_the_argument_and_mutates_through_it():
    before = """
class Wrapper:
    def __init__(self, source):
        self.child = source
    def replace(self):
        self.child.n = 4

def test_object(box):
    parent = Wrapper(box)
    assert box.n == 4
    parent.replace()
    assert box.n == 4
"""
    result = compare(before, before.replace("    assert box.n == 4\n", "", 1))
    assert gate(result, "directional") == 1


def test_returned_copy_detaches_and_self_cycle_is_bounded():
    a = (
        BOX
        + """
def clone(o):
    return Sample()

def test_model():
    x=Sample()
    x.self=x
    assert x.n == 3
    peer=clone(x)
    peer.n=3
    assert x.n == 3
"""
    )
    assert gate(compare(a, a.replace("    assert x.n == 3\n", "", 1)), "review") == 0


def test_constant_reflective_field_preserves_other_observations():
    a = "def test_box(box):\n    assert box.n==1\n    setattr(box, 'ignored', 4)\n    assert box.n==1"
    assert gate(compare(a, a.rsplit("\n", 1)[0]), "review") == 0
    b = a.replace("'ignored'", "getfield()")
    assert gate(compare(b, b.rsplit("\n", 1)[0]), "directional") == 1


@pytest.mark.parametrize(
    "between,warn",
    [
        ("client.backend.size += 1", True),
        ("child = client.backend; child.size = 42", True),
        ("client.backend.label = 42", False),
        ("client.label = 42", False),
        ("child = client.backend; child = other; child.size = 42", False),
    ],
)
def test_external_receiver_may_delegate_a_read(between, warn):
    a = f"def test_x(client):\n    assert client.size == 42\n    {between}\n    assert client.size == 42"
    b = a.replace("    assert client.size == 42\n", "", 1)
    result = compare(a, b)
    assert gate(result, "review") == int(warn)
    assert gate(result, "directional") == 0
    assert gate(compare(b, a), "review") == 0


def test_simple_local_owner_does_not_delegate_fields():
    a = (
        BOX
        + """
def test_local():
    obj = Sample()
    obj.child = Sample()
    assert obj.n == 3
    obj.child.n = 3
    assert obj.n == 3
"""
    )
    assert gate(compare(a, a.replace("    assert obj.n == 3\n", "", 1)), "review") == 0


@pytest.mark.parametrize("op", ["in", "not in"])
def test_explicit_contains_with_literal(op):
    a = f"def test_read(d):\n    assert 'x' {op} d['a']"
    b = (
        "def test_read(d):\n    assert "
        + ("not " if op == "not in" else "")
        + "d['a'].__contains__('x')"
    )
    assert compare(a, b)["status"] == compare(b, a)["status"] == "NO_SIGNAL"
    assert gate(compare(a, b.replace("'x'", "'y'")), "review") == 1


@pytest.mark.parametrize(
    "setup",
    ["    d.__contains__ = replacement\n", "    setattr(d, '__contains__', override)\n"],
)
def test_explicit_member_dispatch_not_assumed_after_patch(setup):
    a = "def test_read(d):\n" + setup + "    assert 'x' in d"
    assert gate(compare(a, a.replace("'x' in d", "d.__contains__('x')")), "review") == 1


def test_contains_does_not_move_an_effectful_operand():
    a = "def test_read(d):\n    assert key() in d"
    assert gate(compare(a, a.replace("key() in d", "d.__contains__(key())")), "review") == 1


def test_resource_extraction_keeps_the_full_oracle():
    a = "from tempfile import TemporaryFile\ndef test_export():\n    assert 3 == dump(TemporaryFile(), rows)"
    b = "from tempfile import TemporaryFile\ndef test_export():\n    with TemporaryFile() as out:\n        assert 3 == dump(out, rows)"
    assert compare(a, b)["status"] == compare(b, a)["status"] == "NO_SIGNAL"
    for changed in [
        b.replace("3 ==", "1 <="),
        b.replace("TemporaryFile()", "other()"),
        b.replace("rows", "different"),
    ]:
        assert gate(compare(a, changed), "review") == 1


def test_custom_context_manager_does_not_preserve_input():
    a = "def test_x():\n    assert drain(Manager())==2"
    b = "def test_x():\n    with Manager() as x:\n        assert drain(x)==2"
    assert gate(compare(a, b), "review") == 1


def test_mixed_accessor_polarity_and_unchanged_setup_required():
    pair = "def test_{0}(obj):\n    assert not obj.ready()\n    obj.start()\n    assert obj.ready()\n"
    a = pair.format("one") + pair.format("two")
    b = a.replace("ready()", "ready")
    assert compare(a, b)["status"] == "NO_SIGNAL"
    assert gate(compare(a, b.replace("obj.start()", "pass", 1)), "review") == 1
    assert gate(compare(a, b.replace("    assert obj.ready\n", "", 1)), "review") == 1
    single = "def test_ok(x): assert x.ready()"
    assert gate(compare(single, single.replace("ready()", "ready")), "review") == 1
    impl = "class A:\n    def ready(self): return self.state\n"
    assert gate(compare(impl + a, impl + b), "review") == 1


def test_existing_parameter_row_must_preserve_old_case():
    a = "def test_colors():\n    assert get() == LIGHT"
    b = """@pytest.mark.parametrize('dark', [False, True])
def test_colors(dark):
    if dark:
        enable()
    expected = DARK if dark else LIGHT
    assert get() == expected"""
    assert compare(a, b)["status"] == "NO_SIGNAL"
    for bad in (
        b.replace("False, ", ""),
        b.replace("LIGHT", "OTHER"),
        b.replace("==", "!="),
        b.replace("[False, True]", "[False, True], indirect=True"),
    ):
        assert gate(compare(a, bad), "review") == 1


def test_point_path_parameter_keeps_existing_invocation():
    a = "def test_store(folder: Path):\n    assert read(folder)==4"
    b = """@pytest.mark.parametrize('sub', ['.', 'new'])
def test_store(folder: Path,sub):
    dest = folder/sub
    assert read(dest)==4"""
    assert compare(a, b)["status"] == "NO_SIGNAL"
    assert gate(compare(a, b.replace("'.'", "'other'")), "review") == 1
    assert gate(compare(a, b.replace("==4", ">=4")), "review") == 1

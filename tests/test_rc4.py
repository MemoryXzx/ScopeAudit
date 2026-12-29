"""Coverage preservation, paired fault synthesis and repeated-line instrumentation."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

from scopeaudit import _effects, contrastive, discovery, edits
from scopeaudit.__main__ import main
from scopeaudit._effects import BITS, OPS, Spectrum, effects
from scopeaudit.automatic import Options, check_options, verify_pair
from scopeaudit.case_index import CaseIndex, LineMonitor
from scopeaudit.delta import Delta
from scopeaudit.evidence import Inputs
from scopeaudit.gitio import InputError
from scopeaudit.planner import Planner

from .runner import Project
from .test_rc3 import observed, project_pair


@pytest.mark.parametrize(
    ("operation", "left", "right"),
    [
        ("absolute", -13, 11),
        ("truncate", 3.5, 3.0),
        ("float-roundtrip", 2**53 + 1, 10),
        ("strip", " abc ", "x"),
        ("drop-escapes", r"z\t", "a"),
        ("first-line", "cat\nnew", "cat"),
        ("ascii", "Café", "cafe"),
        ("line-endings", "a\r\nb", "a\nb"),
        ("always-true", False, True),
        ("omit-empty", ["a", ""], [4, 3]),
        ("deduplicate", [3, 2, 3], [2, 3]),
        ("omit-empty-fields", {"k": 0}, {"k": 1}),
        ("empty-as-none", [], [0]),
        ("sort", [3, 1], [1, 3]),
    ],
)
def test_masks_predict_one_sided_effect(operation, left, right):
    old = Spectrum()
    new = Spectrum()
    loc = ("calc.py", "score")
    old.add(loc, 8, left, "tests.py::test_lost")
    new.add(loc, 8, right, "")
    masks = contrastive.eligible({"effects": old.export()}, {"effects": new.export()})
    slot, bits = masks["tests.py::test_lost", loc][0]
    assert slot == 8 and bits & BITS[operation]
    op = next(o for o in OPS if o.name == operation)
    expr = op.transform.replace("$", "value")
    # Execute only our own closed catalogue on synthetic primitive values.
    assert eval(expr, {"value": left}) != left
    assert eval(expr, {"value": right}) == right
    new.add(loc, 8, left, "")
    assert not contrastive.eligible({"effects": old.export()}, {"effects": new.export()})


def test_monitor_never_calls_user_data_hooks(monkeypatch):
    def trap(*args, **kwargs):
        pytest.fail("touched a user value")

    class Hook(type):
        __eq__ = __hash__ = trap

    class Custom(str, metaclass=Hook):
        __len__ = __str__ = __repr__ = __bool__ = __hash__ = __eq__ = __iter__ = trap

    data = Custom("sensitive content")
    assert effects(data) == (0, 0)
    effects([data])
    effects({"z": data})
    effects(["hello"] * 2000)
    assert not effects(" " * 4097)[0]
    x = Spectrum()
    loc = ("m.py", "parse")
    x.add(loc, -1, "sensitive content  ", "tests.py::test_red")
    assert "sensitive" not in json.dumps(x.export())
    x.add(loc, -1, data, "")
    assert not x.export()
    monkeypatch.setattr(_effects, "MAX_SAMPLES", 1)
    x.add(loc, 3, "a", "")
    assert x.limited and not x.export()
    assert not contrastive.eligible({"effects_limited": True}, {"effects": []})


def test_no_unknown_domain_and_no_id_leak():
    loc = ("impl.py", "code")
    old = Spectrum()
    old.add(loc, -1, -8, "test.py::test_unseen")
    later = Spectrum()
    later.add(loc, -1, "some text", "")

    def f(v):
        return {"effects": v.export()}

    assert not contrastive.eligible(f(old), f(later))
    assert not contrastive.eligible(f(old), {"effects": []})
    assert not contrastive.eligible(
        f(old), {"effects": later.export(), "effects_limited": True}
    )


def test_operators_are_local_and_evaluate_expression_once():
    content = b'''def mapper(amount):
    """Keep this docstring."""
    if amount < 0:
        return amount - 1
    return helper(amount)
'''
    node = ast.parse(content).body[0]
    proof = Delta(set(), {3}, {3: 1, 5: 1}, True, True)
    profile = contrastive.Contrast(
        ((-1, BITS["absolute"]), (5, BITS["absolute"])),
        frozenset({(3, 4)}),
        frozenset({(3, 5)}),
    )
    rows = list(contrastive.faults(node, "m.py", content, proof, profile))
    assert {item["operator"] for item, _ in rows} == {
        "input-absolute",
        "output-absolute",
        "pin-branch",
    }
    for item, _ in rows:
        fault = edits.mutation("m.py", content, item)
        code = fault.apply(content)
        assert code.count(b"helper(amount)") == 1
        assert contrastive.valid(code)
        assert ast.get_docstring(ast.parse(code).body[0]) == "Keep this docstring."
        assert item["site"] in (3, 5)
    assert not contrastive.valid(b"return )")


def test_static_slot_rules():
    check_options(Options(trace=True, static_slots=0))
    for x in [
        Options(static_slots=1),
        Options(trace=True, static_slots=-1),
        Options(trace=True, limit=2, static_slots=3),
    ]:
        with pytest.raises(InputError):
            check_options(x)
    assert main(["guard", "check", "--static-slots", "2"]) == 2


@pytest.mark.integration
def test_queue_keeps_preview_at_fixed_budget():
    code = """def twice(x):
    return x * 2

def assemble(x):
    return twice(x) + 3
"""
    body = "from maths import assemble\ndef test_other(): assert assemble(2)==7\n"
    old = body + "def test_negative(): assert assemble(-2)==-1\n"
    pair, review = project_pair(old, body, code)
    t, chosen, engine = observed(pair, review)
    assert t["effect_sites"] >= 1
    assert any("contrast_fault" in pick.reasons for pick in chosen)
    assert len(chosen) <= 4 and len({c.identity() for c in chosen}) == len(chosen)
    preview = Planner(pair, (), "default", 2).select(review["signals"], 4)
    assert engine.retention["kept"] >= 1
    assert {v.identity() for v in preview} & {v.identity() for v in chosen}
    engine.static_slots = 4
    largest = engine.select(review["signals"], 4)
    assert {v.identity() for v in preview} <= {v.identity() for v in largest}
    engine.static_slots = 0
    engine.select(review["signals"], 4)
    assert not engine.retention


@pytest.mark.integration
def test_actual_signed_result_repeats_without_test_specific_guards(tmp_path, monkeypatch):
    import time

    body = "from maths import value\ndef test_positive(): assert value(7)==7\n"
    old = body + "def test_negative(): assert value(-19452)==-19452\n"
    pair, review = project_pair(old, body, "def value(x):\n    return x\n")
    options = Options(trace=True, limit=1, timeout=110)
    with monkeypatch.context() as m:
        m.setattr(discovery, "discover", lambda *a: pytest.fail("preview executed"))
        trial = verify_pair(tmp_path, review, pair, (), options, False, time.perf_counter())
        assert trial["runs"] == 0
    result = verify_pair(tmp_path, review, pair, (), options, True, time.perf_counter())
    assert result["status"] == "LOSS" and result["tested"] == 1
    result0 = result["groups"][0]["results"][0]
    assert result0["confirmed"] and result0["old"] == "killed" and result0["new"] == "survived"
    choice = result["auto"]["selected"][0]
    assert choice["operator"] in {"output-absolute", "input-absolute"}
    assert "19452" not in json.dumps(choice)


def _hot_code(tmp_path: Path):
    fn = tmp_path / "loops.py"
    fn.write_text(
        "def f(n):\n    x=0\n    for j in range(n):\n        x += j\n        if j > 30:\n            x += 1\n    return x\n"
    )
    area = {}
    exec(compile(fn.read_text(), str(fn), "exec"), area)
    return area["f"]


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="PEP 669")
def test_local_rearming_avoids_repeated_events_and_leaves_other_tool_untouched(tmp_path):
    m = sys.monitoring
    fn = _hot_code(tmp_path)
    db = Inputs(tmp_path, [], False)
    db.start["loops.py"] = "test"
    idx = CaseIndex()
    db.index = idx
    seen = []

    class Count(LineMonitor):
        def line(self, code, line):
            seen.append(line)
            return super().line(code, line)

    monitor = Count(db)
    other = []
    free = [i for i in (3, 4) if m.get_tool(i) is None]
    if len(free) < 2:
        pytest.skip("needs two unused monitoring tool IDs")
    tool = free[0]
    m.use_tool_id(tool, "neighbor")

    def neighbor(code, line):
        other.append(line)
        return m.DISABLE

    m.register_callback(tool, m.events.LINE, neighbor)
    m.set_local_events(tool, fn.__code__, m.events.LINE)
    try:
        assert monitor.begin()
        for key, n in (("a", 20), ("b", 2000), ("c", 1000)):
            db.cases[key] = {"test.py"}
            db.running = key
            fn(n)
            monitor.rearm()
        db.running = ""
        assert len(seen) < 60
        assert idx.hits["loops.py"]["a"] == {2, 3, 4, 5, 7}
        assert idx.hits["loops.py"]["b"] == idx.hits["loops.py"]["c"] == {2, 3, 4, 5, 6, 7}
        assert 1 <= other.count(4) <= 1
    finally:
        monitor.close()
        m.set_local_events(tool, fn.__code__, 0)
        m.register_callback(tool, m.events.LINE, None)
        m.free_tool_id(tool)


@pytest.mark.integration
@pytest.mark.parametrize("flags", [(), ("--scope-trace",)])
def test_repeated_case_lines_and_shared_setup(tmp_path, flags):
    app = Project(tmp_path)
    _hot_code(tmp_path)
    app.source("""import pytest
from loops import f
@pytest.fixture(scope="module")
def setup():
    return f(20)
def test_one(setup):
    assert f(2)==1
def test_two(setup):
    assert f(100)>100
def test_three(setup):
    assert f(3)==3
""")
    app.save(*flags)
    index = json.loads(app.baseline.read_bytes())["structure"]["case_lines_v1"]
    visits = index["visits"]["loops.py"]
    assert (
        6 in visits["test_grade.py::test_two"] and 6 not in visits["test_grade.py::test_three"]
    )
    assert all(4 in lines for lines in visits.values())
    assert 4 in index["shared"]["loops.py"]


@pytest.mark.parametrize(
    ("body", "kind", "check"),
    [
        ("    return n or 3", "omit-fallback", False),
        ("    return int(n)", "omit-conversion", True),
        ("    return [0] * n", "array-default", False),
        ("    return ''.join(n)", "join-separator", False),
        ("    return Decimal(repr(n))", "omit-roundtrip", False),
        ("    if not n.ok:\n        return 2", "object-truth", False),
        ("    ranks = {'a':5,'b':2,'c':1}\n    return ranks", "priority-floor", False),
    ],
)
def test_syntax_operators_compile_with_no_copied_test_literal(body, kind, check):
    from scopeaudit.site_faults import Hints

    src = ("def f(n):\n" + body + "\n").encode()
    fn = ast.parse(src).body[0]
    proof = Delta(set(), set(), {2: 1}, True, True)
    contrast = contrastive.Contrast((), frozenset(), frozenset())
    hints = Hints(type_check=check, examples={"abc\nunrelated-value"})
    text = [
        e
        for e, _ in contrastive.faults(fn, "m.py", src, proof, contrast, hints)
        if e["operator"] == kind
    ]
    assert len(text) == 1
    assert "unrelated-value" not in text[0]["after"]
    assert contrastive.valid(edits.mutation("m.py", src, text[0]).apply(src))
    assert not list(
        contrastive.faults(
            fn, "m.py", src, Delta({2}, set(), {2: 0}, True, True), contrast, hints
        )
    )


def test_qualified_nested_resolution_is_bounded():
    from scopeaudit.planner import traced_function, unit

    src = b"""class One:
    class Two:
        def run(self):
            def convert():
                return 1
            return convert()
"""
    mod = unit(src, "m.py")
    assert traced_function(mod, "One.Two.run.<locals>.convert", {5}).name == "convert"
    assert traced_function(mod, "One.Two.run.<locals>.convert", {6}) is None
    assert traced_function(mod, "One.Two.run.convert", {5}) is None
    assert traced_function(mod, "Missing.run.<locals>.convert", {5}) is None


@pytest.mark.integration
def test_loop_input_and_operator_dispatch(tmp_path):
    code = "class Meter:\n    def __sub__(self, other):\n        return int(7.0)\n"
    test = """from maths import Meter
def test_prices():
    for n in range(3):
        difference=Meter()-Meter()
        assert difference==7
"""
    pair, review = project_pair(
        test + "        assert isinstance(difference,int)\n", test, code
    )
    trace, selected, _ = observed(pair, review)
    assert trace["state"] == "observed"
    assert any(
        c.function == "Meter.__sub__" and c.mutation.operator == "omit-conversion"
        for c in selected
    )


def test_worker_candidate_has_a_chance_in_short_file_queue(tmp_path):
    from scopeaudit.case_index import prioritize
    from scopeaudit.evidence import digest

    idx = CaseIndex()
    nodes = [f"tests.py::test_{i:02d}" for i in range(16)]
    path = "calc.py"
    file = tmp_path / path
    lines = b"def f():\n    return 1\n"
    file.write_bytes(lines)
    idx.observed.update(nodes)
    for node in nodes[:-2]:
        idx.note(node, path, 2)
    idx.handoffs.update(nodes[-2:])
    idx.seal(path, lines)
    changed = lines.replace(b"1", b"2")
    file.write_bytes(changed)
    result = prioritize(
        tmp_path,
        {},
        idx.export(),
        {path: digest(changed)},
        {path},
        set(nodes),
        dict.fromkeys(nodes, [path]),
    )
    assert result["untraced_workers"] == nodes[-2:]
    assert result["candidates"][3:8:4] == nodes[-2:]
    assert set(result["candidates"]) == set(nodes)
    assert not result["deferred"]


def test_operation_classes_are_bounded_and_distinguish_signed_zero():
    for name, raw in [("positive", 1), ("negative", -1), ("unknown", object())]:
        ok, changed = effects(raw)
        assert bool(changed & BITS["absolute"]) == (name == "negative")
        assert changed & ~ok == 0
    assert effects(float("nan")) == (0, 0)
    assert effects(1 << 2000) == (0, 0)
    assert effects(-0.0) == effects(0.0)
    assert {op.name for op in OPS} == set(BITS)
    assert all(op.transform.count("$") == 1 for op in OPS)

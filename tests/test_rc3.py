"""Cross-revision evidence, trusted replay and case-index compatibility."""

import ast
import json
import sys
import time
from importlib.util import find_spec

import pytest

from scopeaudit import auto_report, case_index, discovery, edits
from scopeaudit._call_probe import CallProbe
from scopeaudit.automatic import Options, verify_pair
from scopeaudit.case_index import CaseIndex, prioritize, replaced
from scopeaudit.delta import Delta, faults, literal_guards
from scopeaudit.evidence import digest
from scopeaudit.gitdiff import compare_contents
from scopeaudit.gitio import test_path as is_test
from scopeaudit.planner import Planner
from scopeaudit.prove import ReplayPair
from scopeaudit.site_faults import Hints

from .runner import Project
from .test_evidence13 import cli


def project_pair(before, after, code, name="tests.py", extra=None):
    modules = {"maths.py": code.encode(), **(extra or {})}
    old, new = {name: before.encode()}, {name: after.encode()}
    review = compare_contents(old, new, "left", "right", witness=True)
    pair = ReplayPair("left", "right", {**old, **modules}, {**new, **modules}, 1, set())
    return pair, review


def observed(pair, review):
    planner = Planner(pair, (), "default", 2)
    alerts = [s for s in review["signals"] if s["severity"] in {"high", "review"}]
    rec = discovery.discover(planner, pair, alerts, Options(trace=True, timeout=125))
    return rec, planner.select(alerts, 4), planner


CHAIN = """def entry(n):
    return indirect(n)
def indirect(n):
    return table[n > 0](n)
def positive(n):
    return middle(n)
def middle(n):
    return actual(n)
def actual(n):
    return n + 1
def negative(n):
    return n - 1
table = {True: positive, False: negative}
"""

KEPT = """import maths
def test_remaining():
    assert maths.entry(-1) == -2
"""
REMOVED = """def test_old():
    assert maths.entry(3) == 4
"""


def test_tests_module_default_and_custom_roots():
    for name in ("tests.py", "example/tests.py", "tests/extra.py", "nested/test_mod.py"):
        assert is_test(name)
    for name in ("competests.py", "tests.pyi", "app.py", "latest.py"):
        assert not is_test(name)


def test_static_preview_never_runs_discovery(tmp_path, monkeypatch):
    pair, review = project_pair(KEPT + REMOVED, KEPT, CHAIN)
    monkeypatch.setattr(discovery, "_execute", lambda *a: pytest.fail("unexpected test launch"))
    result = verify_pair(
        tmp_path, review, pair, (), Options(trace=True), False, time.perf_counter()
    )
    assert result["runs"] == 0 and result["auto"]["trace"]["state"] == "requires_trust"
    assert [s["rule"] for s in result["signals"]] == ["test_removed"]


@pytest.mark.integration
def test_trace_removed_dispatch_and_path_chain():
    pair, review = project_pair(KEPT + REMOVED, KEPT, CHAIN)
    trace, picks, engine = observed(pair, review)
    assert trace["observed"] == 5 and trace["scope"] == ["tests.py"]
    assert trace["runs"] == 2 and trace["single_side"] == 1
    assert trace["one_sided_locations"] == 5 and trace["uncovered_lines"] >= 3
    assert ["maths.py::middle", "maths.py::actual"] in trace["edges"]
    choice = next(c for c in engine.choices.values() if c.function == "actual")
    assert choice.selectors == {"tests.py"}
    assert choice.chain[0] == "tests.py::test_old" and choice.chain[-1] == "maths.py::actual"
    assert "lost_line" in choice.reasons and "observed_output" not in choice.reasons
    assert all(c.target == "maths.py" for c in picks)
    assert not any("negative" in s for edge in trace["edges"] for s in edge)


@pytest.mark.integration
def test_no_execution_in_weaker_test_is_not_a_confirmed_loss(tmp_path):
    old = "from maths import value\ndef test_old():assert value()==4\n"
    keep = "import maths\ndef test_other():pass\n"
    pair, review = project_pair(old + keep, keep, "def value():return 4")
    result = verify_pair(
        tmp_path,
        review,
        pair,
        (),
        Options(trace=True, limit=1, timeout=125),
        True,
        time.perf_counter(),
    )
    assert result["tested"] == 1 and result["status"] == "INCONCLUSIVE"
    obs = result["groups"][0]["results"][0]
    assert obs["old"] == "killed" and obs["new"] == "not_exercised"
    assert not result["counts"].get("loss")
    assert "Recorded call graph" in auto_report.render(result)
    assert "实测调用图" in auto_report.render({**result, "lang": "zh"})
    assert "coverage" in "\n".join(auto_report.lines(result)).lower()


@pytest.mark.integration
def test_removed_check_and_changed_line_transition_without_lost_line():
    code = """def sign(x):
    if x < 0:
        x *= -1
    return x
"""
    keep = "from maths import sign\ndef test_abs():\n    assert sign(-1)==1\n"
    pair, review = project_pair(keep + "    assert sign(2)==2\n", keep, code)
    trace, picks, _ = observed(pair, review)
    assert trace["single_side"] == 1 and trace["state"] == "observed"
    assert trace["scope"] == ["tests.py::test_abs"] and trace["uncovered_lines"] == 0
    assert trace["changed_transitions"] == 1
    assert any("lost_edge" in p.reasons for p in picks)
    assert not any("lost_line" in p.reasons for p in picks)


@pytest.mark.parametrize("state", ["limit", "failed", "changed"])
def test_reject_unreliable_discovery_controls(monkeypatch, state):
    pair, review = project_pair(KEPT + REMOVED, KEPT, CHAIN)
    sample = {
        "valid": True,
        "rc": 0,
        "passed": ["tests.py::test_old"],
        "routes": [["tests.py::test_old", 4, [["maths.py", "entry"]], [2], []]],
        "coverage": {},
        "arcs": [],
    }
    second = {**sample, "passed": ["tests.py::test_remaining"], "routes": []}
    if state == "limit":
        second["trace_capped"] = True
    elif state == "failed":
        second.update(valid=False, rc=1)
    else:
        pair.old["maths.py"] += b"\n"
    calls = iter([sample, second])
    monkeypatch.setattr(discovery, "_execute", lambda *a: next(calls))
    trace, _, planner = observed(pair, review)
    assert (
        trace["state"]
        == {"limit": "trace_limit", "failed": "failed_control", "changed": "no_observed_path"}[
            state
        ]
    )
    assert not planner.traces


def test_missing_whole_module_has_no_fake_passing_control(monkeypatch):
    pair, review = project_pair(KEPT + REMOVED, KEPT, CHAIN)
    del pair.new["tests.py"]

    def sample(files, plan, line):
        assert files is pair.old
        return {
            "valid": True,
            "rc": 0,
            "passed": ["tests.py::test_old"],
            "routes": [["tests.py::test_old", 5, [["maths.py", "entry"]], [2], []]],
        }

    monkeypatch.setattr(discovery, "_execute", sample)
    trace, picks, _ = observed(pair, review)
    assert trace["state"] == "no_comparable_suite" and trace["runs"] == 1
    assert trace["earlier_paths"][0]["chain"] == ["tests.py::test_old", "maths.py::entry"]
    assert not picks


def test_bounded_paths_discard_frame_values(tmp_path, monkeypatch):
    from scopeaudit import _call_probe

    sink = CallProbe(str(tmp_path), ["tests.py::test_name"])
    scope = {}
    exec(
        compile("def go(value):\n    return value\n", str(tmp_path / "task.py"), "exec"), scope
    )
    exec(
        compile(
            "def test_name():\n    return go('secret-argument')\n",
            str(tmp_path / "tests.py"),
            "exec",
        ),
        scope,
    )
    before = sys.gettrace()
    try:
        sink.start("tests.py::test_name[param-identifier]")
        sys.settrace(sink.trace)
        scope["test_name"]()
        sink.finish()
        sys.settrace(before)
        record = json.dumps(sink.export())
        assert "secret-argument" not in record and "param-identifier" not in record
        assert "task.py" in record and sink.export()["routes"]
        monkeypatch.setattr(_call_probe, "MAX_EVENTS", 1)
        sink.start("tests.py::test_name")
        sys.settrace(sink.trace)
        scope["test_name"]()
        assert sink.capped
    finally:
        sys.settrace(before)


def test_literal_support_is_local_and_delta_edits_compile():
    content = b"""def fn(x):
    if x == '/' and x: return x
    if x == 'alpha': return True
    rows = [n for n in x]
    for i in range(1,len(rows)):
        item = rows[0]
        s = item.strip()
    return bool(x)
"""
    fn = ast.parse(content).body[0]
    hints = Hints(examples={"alpha", "a/b"})
    assert literal_guards(fn, hints) == {3}
    lines = set(range(1, 9))
    delta = Delta(lines, set(), dict.fromkeys(lines, 0), True, True)
    proposals = list(faults(fn, "file.py", content, delta, hints))
    assert {
        "skip-element",
        "next-element",
        "omit-transform",
        "range-end",
        "negate-result",
        "omit-guard",
    } <= {edit["operator"] for edit, _ in proposals}
    for edit, _ in proposals:
        changed = edits.mutation("file.py", content, edit).apply(content)
        compile(changed, "file.py", "exec")
    assert not list(
        faults(fn, "file.py", content, Delta(set(), set(), {4: 1}, True, False), hints)
    )


@pytest.mark.parametrize("mode", ["default", "explicit", "optout", "xdist"])
@pytest.mark.integration
def test_case_ranking_and_selection_replay(tmp_path, mode):
    app = Project(tmp_path)
    prod = tmp_path / "grade.py"
    prod.write_text("def grade(x):\n    if x:\n        return 4\n    return 5\n")
    app.source(
        "import pytest\nfrom grade import grade\n@pytest.mark.parametrize('n',[0,1])\ndef test_param(n):assert grade(n)==5-n\n"
    )
    (tmp_path / "test_other.py").write_text("def test_other():pass\n")
    args = []
    if mode == "explicit":
        args = ["--scope-trace"]
    if mode == "optout":
        args = ["--scope-no-case-index"]
    if mode == "xdist":
        if not find_spec("xdist"):
            pytest.skip("optional xdist")
        args = ["-p", "xdist.plugin", "-n", "2", "--scope-xdist"]
    app.save(*args)
    prod.write_text("def grade(x):\n    if x:\n        return 7\n    return 5\n")
    result = app.check("-k", "test_other", "--scope-html")["selection"]
    nodes = [f"test_grade.py::test_param[{n}]" for n in (0, 1)]
    assert result["file_candidates"] == nodes
    if mode == "optout":
        assert result["candidates"] == nodes and result["ranking"] == "file"
        return
    assert result["candidates"] == nodes[1:] and result["deferred"] == nodes[:1]
    assert result["hit_lines"] == {nodes[1]: {"grade.py": [3]}}
    if mode == "default":
        assert cli(tmp_path, "verify", "--include-deferred", code=1)["planned"] == nodes[::-1]
        assert cli(tmp_path, "verify", "--test", nodes[0], code=1)["planned"] == nodes[:1]
        proof = cli(tmp_path, "verify", "--trust", code=1)
        assert proof["confirmed"] == nodes[1:] and proof["remaining"] == nodes[:1]


def test_case_records_limited_and_malformed_go_back_to_files(tmp_path, monkeypatch):
    body = b"def f(x):\n    return x * 2\n"
    after = b"def f(x):\n    return x * 3\n"
    path = "f.py"
    (tmp_path / path).write_bytes(after)
    cases = {"a", "b"}
    idx = CaseIndex()
    idx.observed.update(cases)
    idx.note("a", path, 2)
    idx.seal(path, body)

    def check(record):
        return prioritize(
            tmp_path,
            {},
            record,
            {path: digest(after)},
            {path},
            cases,
            {n: [path] for n in cases},
        )

    assert check(idx.export())["deferred"] == ["b"]
    for data in (
        None,
        [],
        {"state": "recorded"},
        {"state": "tracer_busy"},
        {**idx.export(), "lines": {path: "??"}},
        {**idx.export(), "visits": {path: {"a": [2], "b": [{}]}}},
    ):
        assert check(data)["candidates"] == ["a", "b"]
    monkeypatch.setattr(case_index, "MAX_VISITS", 1)
    idx.note("b", path, 1)
    assert check(idx.export())["ranking"] == "file"
    assert idx.export() == {"state": "case_index_limit"}


def test_line_coordinates_and_ambiguous_edits(tmp_path):
    name = "price.py"
    idx = CaseIndex()
    idx.note("a", name, 2)
    idx.observed.update(["a", "b"])
    idx.seal(name, b"a = 1\nb = 2\nc = 3\n")
    raw = idx.tokens[name]
    assert replaced(raw, b"a = 1\r\nb = 3\r\nc = 3\r\n") == ({2}, False, {2})
    shifted = b"a = 1\nb = 2\nx = 8\nc = 3\n"
    assert replaced(raw, shifted) == ({2, 3}, True, {3})
    (tmp_path / name).write_bytes(shifted)
    old = {"files": {name: "any"}, "cases": {"a": [name], "b": [name]}, "imports": {}}
    out = prioritize(
        tmp_path,
        old,
        idx.export(),
        {name: digest(shifted)},
        {name},
        {"a", "b"},
        {"a": [name], "b": [name]},
    )
    assert out["candidates"] == ["a", "b"] and not out["deferred"]


def test_ties_use_symbol_match_only_after_measured_hits(tmp_path):
    name = "ship.py"
    cases = ["tests.py::test_first[shipment]", "tests.py::test_shipment", "tests.py::test_use"]
    before = b"def shipment():\n    x = 1\n    return x\n"
    after = b"def shipment():\n    x = 2\n    return x + 3\n"
    idx = CaseIndex()
    for i, case in enumerate(cases):
        idx.observed.add(case)
        idx.note(case, name, 2)
        if i == 2:
            idx.note(case, name, 3)
    idx.seal(name, before)
    (tmp_path / name).write_bytes(after)
    out = prioritize(
        tmp_path,
        {},
        idx.export(),
        {name: digest(after)},
        {name},
        set(cases),
        dict.fromkeys(cases, []),
    )
    assert out["candidates"] == cases[::-1]
    assert out["name_matches"] == {cases[1]: 1}


@pytest.mark.skipif(not hasattr(sys, "monitoring"), reason="PEP 669")
def test_monitor_releases_only_its_slot(tmp_path):
    from scopeaudit.evidence import Inputs

    graph = Inputs(tmp_path, [], False)
    graph.index = CaseIndex()
    monitor = case_index.LineMonitor(graph)
    other = next((i for i in (3, 4) if sys.monitoring.get_tool(i) is None), None)
    if other is None:
        pytest.skip("no free interpreter tool")
    sys.monitoring.use_tool_id(other, "neighbor")
    try:
        try:
            monitor.begin()
            assert monitor.tool != other
        finally:
            monitor.close()
        assert sys.monitoring.get_tool(other) == "neighbor"
    finally:
        sys.monitoring.free_tool_id(other)


@pytest.mark.integration
@pytest.mark.parametrize("explicit", [False, True])
def test_shared_setup_preserves_scope(tmp_path, explicit):
    app = Project(tmp_path)
    code = tmp_path / "grade.py"
    code.write_text("def amount():\n    return 123\n")
    app.source("""import pytest
import grade
@pytest.fixture(scope="module")
def basket():return grade.amount()
def test_A(basket):assert basket
def test_B(basket):assert basket==123
""")
    (tmp_path / "test_control.py").write_text("def test_control():pass\n")
    app.save(*(["--scope-trace"] if explicit else []))
    code.write_text("def amount():\n    return 124\n")
    result = app.check("-k", "test_control")["selection"]
    assert (
        result["candidates"]
        == result["file_candidates"]
        == ["test_grade.py::test_A", "test_grade.py::test_B"]
    )
    assert result["ranking"] == "case_lines" and not result["deferred"]


@pytest.mark.integration
def test_removed_test_follows_its_function_fixture():
    old = """import pytest
import maths
@pytest.fixture
def price():
    return maths.entry(3)
def test_removed(price):
    assert price==4
"""
    keep = "def test_remains():pass\n"
    pair, review = project_pair(old + keep, keep, CHAIN)
    trace, picks, _ = observed(pair, review)
    assert trace["state"] == "observed"
    assert ["tests.py::price", "maths.py::entry"] in trace["edges"]
    assert any(c.function == "actual" or c.function == "entry" for c in picks)
    assert all(c.target == "maths.py" for c in picks)

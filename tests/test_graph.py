import json
import random
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from scopeaudit.__main__ import main
from scopeaudit._graph_probe import Observer, stamp
from scopeaudit.dependency import DependencyGraph, dot
from scopeaudit.gitio import InputError
from scopeaudit.graph_report import render
from scopeaudit.history import History
from scopeaudit.prove import Plan, _execute, compare_mutants

from .test_git_review import git

NODES = list("abcdefghij")


def row(reads="", writes="", **kw):
    return dict(reads=list(reads), writes=list(writes), **kw)


def graph(**entries):
    return DependencyGraph(NODES, {k: entries.get(k, row()) for k in NODES})


def test_diamond_distances_order_and_reasons():
    g = graph(a=row(writes="01"), c=row("0", "2"), d=row("1", "3"), i=row("23"))
    s = g.plan(["i"], NODES)
    assert s.members == tuple("acdi")
    assert s.plan["max_depth"] == 2 and s.plan["added"] == [0, 2, 3]
    assert g.parents[8] == {2: ["2"], 3: ["3"]}
    assert g.plan(["i", "d", "i"], NODES).plan["seeds"] == [3, 8]


@pytest.mark.parametrize("seed", range(10))
def test_sparse_graph_agrees_with_dense_prior_writers(seed):
    # Independent oracle: retain EVERY earlier writer for every dependent.
    rng = random.Random(seed)
    for _ in range(20):
        order = [str(i) for i in range(rng.randrange(4, 50))]
        rows = {
            n: row(
                rng.sample("abcdefgh", rng.randrange(4)),
                rng.sample("abcdefgh", rng.randrange(3)),
            )
            for n in order
        }
        roots = rng.sample(order, 2)
        needed = set(roots)
        for j in reversed(range(len(order))):
            if order[j] in needed:
                r = rows[order[j]]
                for k in order[:j]:
                    if set(rows[k]["writes"]).intersection(r["reads"] + r["writes"]):
                        needed.add(k)
        g = DependencyGraph(order, rows)
        got = g.plan(roots, order).plan["closure"]
        assert [order[i] for i in got] == [n for n in order if n in needed]
        assert g.edges <= sum(len(r["reads"]) + len(r["writes"]) for r in rows.values())


@pytest.mark.parametrize(
    "cause, expected",
    [
        ("shared", "shared_line"),
        ("skipped", "nonpassing_required"),
        ("missing", "no_observed_seed"),
        ("half", "dense_closure"),
        ("unknown", "uncertain_dependency"),
        ("invalid", "ambiguous_ids"),
        ("future", "uncertain_dependency"),
        ("self", "uncertain_dependency"),
    ],
)
def test_refusals(cause, expected):
    g = graph(
        a=row(writes="x", unknown=["io"] if cause == "unknown" else []),
        b=row("x", requires={"future": ["j"], "self": ["b"]}.get(cause, [])),
    )
    s = g.plan(
        {"missing": [], "invalid": ["z"], "half": list("bcde")}.get(cause, ["b"]),
        NODES[1:] if cause == "skipped" else NODES,
        shared=cause == "shared",
    )
    assert not s.members and s.plan["reason"] == expected and s.plan["scheduled"] == 10


def test_unrelated_unknown_and_incomplete_data():
    assert graph(a=row(unknown=["io"])).plan(["b"], NODES).members == ("b",)
    assert DependencyGraph(NODES, {}).plan(["b"], NODES).plan["unknown"] == [
        "missing_observation"
    ]
    assert (
        DependencyGraph(["a", "a"], {"a": row()}).plan(["a"], ["a"]).plan["reason"]
        == "ambiguous_ids"
    )


def test_linear_write_chain():
    n = [str(i) for i in range(3000)]
    g = DependencyGraph(n, {k: row(writes="a") for k in n})
    assert g.edges == 2999 and g.plan(n[-1:], n).plan["max_depth"] == 2999


def test_escaped_report_and_declared_prerequisite():
    nodes = ["<evil>", 'quoted"node', *NODES]
    facts = {k: row() for k in nodes}
    facts[nodes[1]]["requires"] = nodes[:1]
    g = DependencyGraph(nodes, facts)
    r = g.record()
    r["plans"]["7"] = g.plan(nodes[1:2], nodes).plan
    assert r["edges"] == [{"from": 0, "to": 1, "via": ["declared"]}]
    graphs = {"old": r, "new": r}
    assert "old_0 -> old_1" in dot(graphs) and r"\"node" in dot(graphs)
    assert "<evil>" not in render(graphs) and "#1 → #2" in render(graphs)


def test_stamps_are_bounded_and_never_call_descriptors():
    class Poison:
        def __repr__(self):
            raise AssertionError

    cycle = []
    cycle.append(cycle)
    for value in (cycle, Poison(), [Poison()], list(range(300)), "a" * 2049, 1 << 4097):
        assert stamp(value) is None
    assert stamp({1, 2}) == stamp({2, 1}) and stamp([1]) != stamp([True])
    assert stamp({"x": 4}) != stamp({"x": 5})


@pytest.mark.parametrize("instance", [False, True])
def test_alias_through_helper(instance, tmp_path):
    ns = {}
    exec("def before(): put(x)\ndef after(): return y\n", ns)
    obj = object() if instance else {}
    ns.update(x=obj, y=obj)
    obs = Observer(tmp_path)
    name = str(tmp_path / "demo.py")
    for n, fn in [("a", "before"), ("b", "after")]:
        obs.start(n)
        obs.enter(ns[fn].__code__, name, ns)
        if not instance and n == "a":
            obj["counter"] = 1
        obs.finish()
    g = graph(**obs.report())
    assert g.plan(["b"], NODES).members == ("a", "b")


PLAN = Plan("a.py", operator="boundary", timeout=180)
A = {"a.py": b"def check(x):\n    return x >= 60\n", "test_x.py": b"# a"}
B = {**A, "test_x.py": b"# b"}


@pytest.mark.parametrize(
    "plan",
    [
        replace(PLAN, sites=(0,)),
        replace(PLAN, sites=(1,)),
        replace(PLAN, sites=(2,), lines=(1, 2)),
        replace(PLAN, sites=(2, 9)),
    ],
)
def test_invalid_sites(plan):
    with pytest.raises(InputError):
        compare_mutants(A, B, plan)


def fake(files, plan, line, watch=(), subset=()):
    nodes = list(subset) or NODES.copy()
    failed = ["g"] if line else []
    return {
        "valid": True,
        "rc": int(bool(line)),
        "hit": True,
        "loaded": True,
        "skipped": [],
        "failed": failed,
        "passed": sorted(set(nodes) - set(failed)),
        "selected_order": nodes,
        "shared": [],
        "by_line": {"2": ["g"]},
        "resources": {k: row() for k in nodes},
        "profile": {"g": [2]},
        "durations": {},
    }


def test_cache_scopes_and_projected_recheck(tmp_path, monkeypatch):
    monkeypatch.setattr("scopeaudit.prove._execute", fake)
    monkeypatch.setattr("scopeaudit.history.environment", lambda x: x)
    h = History(tmp_path / "cache", "tag")
    r = compare_mutants(A, B, PLAN, history=h, impact="graph")
    assert r["runs"] == 6 and r["results"][0]["sources"] == ["impact", "impact"]
    warm = compare_mutants(A, B, PLAN, history=h, impact="graph", audit=True)
    assert (
        warm["runs"] == 4
        and warm["strategy"]["graph_history_reused"] == 2
        and warm["audit"]["state"] == "MATCH"
    )
    assert compare_mutants(A, B, PLAN, history=h)["runs"] == 4


@pytest.mark.parametrize("reason", ["order", "profile", "inputs", "survive", "red"])
def test_reject_changed_subset(monkeypatch, reason):
    def drift(files, p, line, watch, subset):
        r = fake(files, p, line, watch, subset)
        if subset:
            if reason == "order":
                r["selected_order"] = ["different"]
            if reason == "profile":
                r["profile"] = {}
            if reason == "inputs":
                r["resources"]["g"]["inputs"] = ["new"]
            if reason == "survive" and line:
                r.update(rc=0, passed=["g"], failed=[])
            if reason == "red":
                r["valid"] = False
        return r

    monkeypatch.setattr("scopeaudit.prove._execute", drift)
    r = compare_mutants(A, B, PLAN, impact="graph")
    assert r["results"][0]["sources"] == ["full", "full"]
    assert r["strategy"]["fallback_runs"] == 2


def test_startup_guard(monkeypatch):
    monkeypatch.setattr("scopeaudit.prove._execute", fake)
    r = compare_mutants(A, B, PLAN, impact="graph-auto")
    assert r["graphs"]["old"]["plans"]["2"]["reason"] == "cost_guard"
    assert r["runs"] == 4


@pytest.mark.integration
def test_fixture_scopes_and_shared_lines():
    code = b"""from a import check
import pytest
check(60)
@pytest.fixture(scope='module')
def config(): return [60]
def test_init(config): config[0] = 61
def test_call(config): assert check(config[0])
def test_default(x=[]): pass
def test_untouched(): pass
def test_extra(): pass
"""
    r = _execute({**A, "test_x.py": code}, replace(PLAN, observe_graph=True), 0, (2,))
    assert r["valid"] and r["shared"] == [2]
    g = DependencyGraph(r["selected_order"], r["resources"])
    assert any(s.startswith("fixture:") for s in g.parents[1][0])
    assert g.issues[2] == {"opaque_default"}


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("git"), reason="requires Git")
def test_real_cli_two_hops(tmp_path: Path):
    git(tmp_path, "init", "-q")
    code = """from a import check
first = second = 60
def test_init():
    global first
    first = 61
def test_relay():
    global second
    second = first
def test_check(): assert check(second)
""" + "".join(f"def test_more{i}(): pass\n" for i in range(5))
    (tmp_path / "a.py").write_bytes(A["a.py"])
    (tmp_path / "test_x.py").write_text(code)
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "one")
    (tmp_path / "test_x.py").write_text(code.replace("first = 61", "first = 60"))
    git(tmp_path, "commit", "-qam", "second")
    out = tmp_path / "reports"
    rc = main(
        [
            "prove",
            "--repo",
            str(tmp_path),
            "--base",
            "HEAD~1",
            "--target",
            "a.py",
            "--sites",
            "2",
            "--impact",
            "graph",
            "--trust",
            "--timeout",
            "180",
            "--audit-full",
            "--out",
            str(out),
        ]
    )
    assert rc == 0
    report = json.loads(next(out.glob("*.json")).read_bytes())
    assert report["audit"]["state"] == "MATCH"
    assert report["graphs"]["new"]["plans"]["2"]["added"] == [0, 1]
    assert "old_0 -> old_1" in next(out.glob("*.dot")).read_text(encoding="utf8")
    assert "Test dependency graph" in next(out.glob("*.html")).read_text(encoding="utf8")

import decimal
import itertools
import random
import shutil
from collections import Counter

import pytest

from scopeaudit import adaptive, oracle
from scopeaudit._graph_probe import Observer
from scopeaudit.ambient import classify
from scopeaudit.facts import parse
from scopeaudit.gitdiff import review
from scopeaudit.prove import Plan, compare_mutants
from scopeaudit.static import compare_sources

from .test_git_review import git


def clean_graph(costs, groups, overhead):
    order = [str(i) for i in range(len(costs))]
    clean = {
        "selected_order": order,
        "wall_s": overhead + sum(costs),
        "durations": dict(zip(order, costs, strict=True)),
    }
    report = {
        "plans": {str(i): {"reason": "closure", "closure": g} for i, g in enumerate(groups)}
    }
    return clean, report


def test_joint_break_even():
    c, g = clean_graph([0.01, 0.01, 0.01, 1.9, 0, 0, 0, 0], [[0], [1], [2]], 2)
    choices = adaptive.schedule(c, g, Counter([0, 1, 2]))
    assert set(choices.values()) == {("0", "1", "2")}
    assert g["plans"]["0"]["batch_added"] == [1, 2]
    assert len(g["scheduler"]["groups"]) == 1
    other, one = clean_graph([0.01, 0.01, 0.01, 1.9, 0, 0, 0, 0], [[0]], 2)
    assert adaptive.schedule(other, one, Counter([0]))[0] == ()


def test_repeated_site_shares_clean_control():
    c, g = clean_graph([0, 0, 0, 2], [[0]], 2)
    assert adaptive.schedule(c, g, Counter([0, 0, 0]))[0] == ("0",)


def test_no_crossing_unsafe_or_overdense():
    c, g = clean_graph([0, 0, 0, 1], [[0], [1], [2]], 0.01)
    g["plans"]["1"]["reason"] = "uncertain_dependency"
    assert adaptive.schedule(c, g, Counter([0, 1, 2])) == {0: ("0",), 1: (), 2: ("2",)}
    assert len(g["scheduler"]["groups"]) == 2


def test_planner_bounded_windows():
    c, g = clean_graph([0.001] * 40 + [8], [[i] for i in range(32)], 0.1)
    choices = adaptive.schedule(c, g, Counter(range(32)))
    assert set(choices) == set(range(32))
    assert max(map(len, choices.values())) <= 8
    assert all(str(i) in v for i, v in choices.items())


@pytest.mark.parametrize("seed", range(8))
def test_cost_optimum_vs_exhaustive_partitions(seed):
    rng = random.Random(seed)
    n = 4
    durations = [rng.random() for _ in range(11)]
    overhead = rng.random() * 4
    groups = [rng.sample(range(11), rng.randint(1, 4)) for _ in range(n)]
    c, g = clean_graph(durations, groups, overhead)
    adaptive.schedule(c, g, Counter(range(n)))
    observed = sum(
        r["full_s"] if r["strategy"] == "full" else r["estimate_s"]
        for r in g["scheduler"]["groups"]
    )
    total = c["wall_s"]

    def cost(placement):
        value = total * placement.count(0)
        for label in set(placement) - {0}:
            ids = [i for i, v in enumerate(placement) if v == label]
            nodes = set().union(*(groups[i] for i in ids))
            if 2 * len(nodes) >= len(durations):
                return float("inf")
            value += (1 + len(ids)) * (overhead + sum(durations[j] for j in nodes)) + len(
                ids
            ) * total * adaptive.RESERVE
        return value

    assert observed == pytest.approx(
        min(map(cost, itertools.product(range(n + 1), repeat=n))), abs=5e-6
    )


def test_decimal_hidden_read_alias_and_inert_output(tmp_path):
    ns = {"get": decimal.getcontext, "put": decimal.setcontext}
    exec("def store(): put(None)\ndef read(): return get().prec\n", ns)
    o = Observer(tmp_path)
    with decimal.localcontext() as ctx:
        o.start("writer")
        o.enter(ns["store"].__code__, str(tmp_path / "m.py"), ns)
        ctx.prec += 1
        o.finish()
        o.start("reader")
        o.enter(ns["read"].__code__, str(tmp_path / "m.py"), ns)
        o.finish()
    report = o.report()
    assert "ambient:decimal" in report["writer"]["writes"]
    assert "ambient:decimal" in report["reader"]["reads"]
    assert report["writer"]["inputs"] != report["reader"]["inputs"]
    assert classify(random.randint) == "random"


def test_projection_can_stop_invisible_alias():
    from scopeaudit.prove import Trial

    t = Trial({}, {}, Plan("m.py"), None, "adaptive")
    t.clean = [
        {
            "selected_order": ["a", "b"],
            "resources": {"b": {"inputs": ["changed"]}},
            "profile": {},
        }
    ]
    assert not t.projected(
        0, ("b",), {"selected_order": ["b"], "resources": {"b": {"inputs": []}}, "profile": {}}
    )


@pytest.mark.integration
def test_decimal_loss_is_visible_without_an_explicit_edge():
    def suite(v):
        code = f"""from m import check
from decimal import getcontext as read, setcontext as save, Context
save(Context(prec=60))
def test_before(): save(Context(prec={v}))
def test_main(): assert check(read().prec)
def test_1(): pass
def test_2(): pass
def test_3(): pass
"""
        return {"m.py": b"def check(v):\n    return v >= 60\n", "test_x.py": code.encode()}

    proof = compare_mutants(suite(60), suite(61), Plan("m.py", timeout=180), impact="graph")
    assert proof["status"] == "LOSS" and proof["results"][0]["confirmed"]
    assert proof["graphs"]["new"]["plans"]["2"]["added"] == [0]


def fragment(body):
    return ("def test_value():\n    " + body + "\n").encode()


@pytest.mark.parametrize(
    "a,b,rel",
    [
        ("x==1", "x in (1,2)", "wider"),
        ("x>1", "x>=1", "wider"),
        ("x>=1", "x>=2", "narrower"),
        ("x=='hi'", "'hi' in x", "wider"),
        ("x=='ok'", "x.startswith('ok')", "wider"),
        ("x=='ok'", "x.lower()=='ok'", "wider"),
        ("'abcdef' in x", "'bcd' in x", "wider"),
        ("b'xyz' not in x", "b'y' not in x", "narrower"),
        ("x is y", "x == y", "wider"),
        ("x==y", "x is y", "narrower"),
        ("x==2", "x==4", "mixed"),
        ("x is True", "x", "wider"),
        ("x > 0.02", "x > 0.01", "wider"),
        ("x", "x is True", "narrower"),
        ("x!=0", "x==0", "mixed"),
        ("x<3", "3>x", "no_difference_found"),
    ],
)
def test_predicate_directions(a, b, rel):
    old, new = fragment("assert " + a), fragment("assert " + b)
    result = oracle.analyze(old, new)
    assert result[0]["relation"] == rel
    if "example" in result[0] and result[0]["example"]:
        assert "hi" not in str(result[0]["example"])


@pytest.mark.parametrize(
    "a,b",
    [
        ("assert x==1", "assert y==2"),
        ("assert f(x) == 3", "assert f(z)==3"),
        ("assert x == y", "assert x == z"),
        ("assert x==1", "assert x==2\n    assert z"),
        ("assert x==1", "assert x=="),
        ("assert 0<=x<=3", "assert 0<=x<=4"),
        ("assert x.startswith('a')", "assert x.startswith(s)"),
        (
            "with pytest.raises(TypeError,match=pattern): pass",
            "with pytest.raises(TypeError): pass",
        ),
    ],
)
def test_abstains(a, b):
    assert not oracle.analyze(fragment(a), fragment(b))


@pytest.mark.parametrize(
    "a,b,relation",
    [
        ("TypeError", "Exception", "wider"),
        ("LookupError", "KeyError", "narrower"),
        ("KeyError", "TypeError", "mixed"),
        ("ValueError, match='missing'", "ValueError", "wider"),
    ],
)
def test_raises(a, b, relation):
    x, y = (fragment(f"with pytest.raises({s}): pass") for s in (a, b))
    assert oracle.analyze(x, y)[0]["relation"] == relation


def test_no_execution(tmp_path):
    path = tmp_path / "side-effect"
    code = f"__import__('pathlib').Path({str(path)!r}).touch()"
    left, right = fragment(f"assert {code} == 1"), fragment(f"assert {code} > 0")
    assert oracle.analyze(left, right)[0]["relation"] == "wider"
    assert not path.exists()


@pytest.mark.skipif(not shutil.which("git"), reason="requires Git")
def test_direction_is_separate_from_legacy_findings(tmp_path):
    git(tmp_path, "init", "-q")
    file = tmp_path / "test_case.py"
    old, new = fragment("assert 'abcde' in error"), fragment("assert 'abc' in error")
    file.write_bytes(old)
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "initial")
    file.write_bytes(new)
    r = review(tmp_path, "HEAD", None, witness=True)
    assert r["directional_priority"]
    assert r["predicate_changes"][0]["family"] == "text"
    raw = compare_sources(
        {file.name: parse(file.name, old)}, {file.name: parse(file.name, new)}
    )
    assert raw["findings"] == r["findings"]

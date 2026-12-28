"""Regression tests for import reuse, site selection and opt-in call paths."""

import ast
import json
import os
from types import SimpleNamespace

import pytest

from scopeaudit.automatic import Options, auto_prove
from scopeaudit.edits import mutation
from scopeaudit.evidence import Inputs
from scopeaudit.gitio import InputError
from scopeaudit.site_faults import Hints, faults
from scopeaudit.snapshot import review_snapshot
from scopeaudit.static import compare_sources

from .runner import Project
from .test_auto import pair
from .test_planning12 import selection


@pytest.mark.parametrize("partial", [False, True])
def test_reused_structure_is_equivalent_to_full_comparison(partial):
    from scopeaudit.facts import BASE_FORMAT, parse

    old = {
        "a.py": parse("a.py", b"def test_one(): assert False\n"),
        "b.py": parse("b.py", b"def test_two(): pass\n"),
    }
    now = {"a.py": old["a.py"]} if partial else old.copy()
    baseline = SimpleNamespace(structure={"files": old, "format": BASE_FORMAT})
    full = compare_sources({k: old[k] for k in now}, now)
    result = review_snapshot(
        baseline, {"files": now, "reused": len(now)}, "check", SimpleNamespace(required_total=2)
    )
    if partial:
        full["status"] = "PARTIAL"
    assert {k: result[k] for k in full} == full


def test_cached_syntax_resolves_new_package_and_detects_drift(tmp_path):
    (tmp_path / "test_case.py").write_text(
        "from pkg import client\ndef test_it():assert client.fee()==4"
    )
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    before = Inputs(tmp_path, [], False)
    before.collect(tmp_path / "test_case.py")
    after = Inputs(tmp_path, [], False)
    after.prior = json.loads(
        json.dumps({p: [before.start[p], recipe] for p, recipe in before.recipes.items()})
    )
    target = pkg / "client.py"
    target.write_text("def fee():return 4")
    after.collect(tmp_path / "test_case.py")
    assert after.reused == 1
    assert "pkg/client.py" in after.edges["test_case.py"]
    t = target.stat()
    target.write_text("def fee():return 5")
    os.utime(target, ns=(t.st_atime_ns, t.st_mtime_ns))
    assert after.finish()["changed"] == ["pkg/client.py"]


@pytest.mark.integration
def test_cache_keeps_the_closing_read_and_changed_assertions(tmp_path):
    app = Project(tmp_path)
    app.source("""from grade import answer
import os
def test_value():
    assert answer() == 2
    if os.getenv("SAVE_AN_EDIT"):
        os.remove("grade.py")
""")
    (tmp_path / "grade.py").write_text("def answer():return 2")
    app.save()
    check = app.check(env={"SAVE_AN_EDIT": "yes"})
    assert check["evidence"]["reused_imports"] >= 1
    assert check["evidence"]["changed"] == ["grade.py"]
    assert check["assessment"]["verdict"] == "INCOMPLETE"
    (tmp_path / "grade.py").write_text("def answer():return 2")
    app.source("from grade import answer\ndef test_value(): assert answer() >= 2")
    check = app.check()
    assert check["static"]["reused_files"] == 0
    assert check["static"]["status"] == "REVIEW"


def test_stale_or_malformed_syntax_cache_falls_back(tmp_path):
    source = tmp_path / "test_first.py"
    source.write_text("import calc\n")
    (tmp_path / "calc.py").write_text("def total():return 3")
    from scopeaudit.evidence import digest

    for bad in [[digest(source.read_bytes()), [["a", "b", []]]], ["wrong", []]]:
        scan = Inputs(tmp_path, [], False)
        scan.prior = {"test_first.py": bad}
        scan.collect(source)
        assert scan.reused == 0 and "calc.py" in scan.start


def test_same_import_name_from_two_stars_abstains():
    body = "from api import total\ndef test_total():assert total()==2\n"
    files = {
        "api/__init__.py": "from .first import *\nfrom .second import *",
        "api/first.py": "def total(): return 2",
        "api/second.py": "def total():return 3",
    }
    assert not selection(files, body, body.replace("==2", ">=2"))
    files["api/second.py"] = "__all__=['other']\ndef total():return 3"
    body = body.replace("import *", "import total")
    picked = selection(files, body, body.replace("==2", ">=2"))
    assert picked[0]["target"] == "api/first.py"


def test_deleted_test_follows_a_concrete_override():
    code = """class Base:
    def produce(self, x):
        return self.convert(x)
    def convert(self,x):
        return x
class Child(Base):
    def convert(self,x):
        if isinstance(x, str):
            raise TypeError
        return x
"""
    stable = "def test_unchanged(): pass\n"
    body = (
        "from api import Child\n"
        + stable
        + "def test_result():\n    task=Child()\n    v=task.produce(4)\n    assert v==4\n"
    )
    rows = selection({"api.py": code}, body, stable)
    assert any(
        r["function"] == "Child.convert" and "receiver_dispatch" in r["reasons"] for r in rows
    )


def test_reassignment_and_method_receiver():
    before = "from lib import cost, count\ndef test_it():\n    x=cost()\n    x=count()\n    assert x==4"
    rows = selection(
        {"lib.py": "def count():return 4\ndef cost():return 4"},
        before,
        before.replace("==4", ">=4"),
    )
    assert {r["function"] for r in rows if "integer_contrast" in r["reasons"]} == {"count"}


@pytest.mark.parametrize(
    "body,operator",
    [
        ("    n=len(x)\n    if n: return n", "length-offset"),
        ("    yield x, 1", "yield-value"),
        ("    warnings.warn(\n        'message'\n    )", "omit-warning"),
        ("    return min(x, key=abs)", "reverse-extremum"),
        ("    return response(value=x)", "output-field"),
        ("    return forward(flag=flag)", "forward-default"),
        ("    return x", "round-result"),
    ],
)
def test_new_operators_are_source_pinned(body, operator):
    data = ("def f(x,flag=False):\n" + body + "\n").encode()
    node = ast.parse(data).body[0]
    hints = Hints(options={"flag"}, reads={"value"}, warns=True, rounding=True)
    choices = [
        item
        for item, _ in faults(node, "a.py", data, hints, True, False)
        if item["operator"] == operator
    ]
    assert len(choices) == 1
    patched = mutation("a.py", data, choices[0]).apply(data)
    assert patched != data
    compile(patched, "a.py", "exec")
    with pytest.raises(InputError):
        mutation("a.py", data + b"\n", choices[0])


@pytest.mark.integration
def test_nested_trace_observes_real_dispatch_not_sibling(tmp_path):
    lib = """def inner(x):
    return x + 1
def neighbour(x):
    return x + 3
def dispatch(x):
    return globals()['inner'](x)
"""
    test = (
        "import grade\ndef test_sum():\n    grade.neighbour(2)\n    assert grade.dispatch(2)==3"
    )
    repo = pair(tmp_path, test, test.replace("==3", ">=1"), code=lib)
    opts = Options(trace=True, limit=4, timeout=90)
    dry = auto_prove(repo, "HEAD^", options=opts)
    assert not dry["runs"]
    report = auto_prove(repo, "HEAD^", options=opts, trust=True)
    assert report["auto"]["trace"]["nested"] == 1
    selected = report["auto"]["selected"]
    nested = [r for r in selected if "nested_call" in r["reasons"]]
    assert len(nested) == 1 and nested[0]["function"] == "inner"
    assert "observed_output" not in nested[0]["reasons"]
    assert not any(
        "line_reached" in r["reasons"] and r["function"] == "neighbour" for r in selected
    )
    assert report["status"] == "LOSS"

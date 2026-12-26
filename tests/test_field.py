from __future__ import annotations

import csv
import hashlib
import json
import shutil
from collections import Counter

import pytest

from scopeaudit.__main__ import main
from scopeaudit._graph_probe import Observer
from scopeaudit.adaptive import decompose, schedule
from scopeaudit.edits import mutation, read_edit
from scopeaudit.gitio import InputError
from scopeaudit.prove import Plan, compare_mutants

from .test_git_review import git

RAW = b"def grade(n):\r\n    return n >= 60\r\n"
EDIT = {
    "target": "m.py",
    "source_sha256": hashlib.sha256(RAW).hexdigest(),
    "site": 2,
    "operator": "off-by-one",
    "before": ">= 60",
    "after": "> 60",
}


def test_replacement_preserves_offsets():
    m = mutation("m.py", RAW, EDIT)
    assert m.apply(RAW) == RAW.replace(b">=", b">")
    assert m.line == 2 and m.column == 14
    multi = {**EDIT, "site": 1, "before": "n):\r\n    return", "after": "n):\r\n    return not"}
    assert mutation("m.py", RAW, multi).apply(RAW).count(b"return not") == 1


@pytest.mark.parametrize(
    "change",
    [
        {"source_sha256": "0" * 64},
        {"target": "wrong.py"},
        {"site": False},
        {"site": 1},
        {"site": 0},
        {"site": 99},
        {"before": "??"},
        {"before": ""},
        {"before": " "},
        {"after": ">= 60"},
        {"after": 9},
        {"operator": "<bad>"},
        {"operator": "z" * 81},
    ],
)
def test_pinning(change):
    with pytest.raises(InputError):
        mutation("m.py", RAW, {**EDIT, **change})


@pytest.mark.parametrize(
    "content", ["[]", "5", "0" * 132000], ids=["array", "number", "oversized"]
)
def test_json_contract(tmp_path, content):
    p = tmp_path / "fault.json"
    p.write_text(content)
    with pytest.raises(InputError):
        read_edit(p)


def test_conflicting_ranges():
    with pytest.raises(InputError):
        compare_mutants({"m.py": RAW}, {"m.py": RAW}, Plan("m.py", sites=(5,), edit=EDIT))


def samples():
    names = [f"t{i}" for i in range(100)]
    return {
        "wall_s": 20.0,
        "loop_s": 17.0,
        "durations": dict.fromkeys(names, 0.08),
        "selected_order": names,
    }


@pytest.mark.parametrize("loop", [None, 0, 1, 21, float("nan"), float("inf"), -5])
def test_cost_fallback(loop):
    c = samples()
    fixed, share, model = decompose({**c, "loop_s": loop})
    assert fixed == pytest.approx(12) and share == 0 and model == "legacy_bound"


def test_loop_costs_conserve_time():
    c = samples()
    fixed, share, model = decompose(c)
    assert fixed == 3 and share == pytest.approx(0.09) and model == "measured_loop"
    assert fixed + share * 100 + sum(c["durations"].values()) == pytest.approx(c["wall_s"])
    c["durations"].pop("t0")
    assert decompose(c)[2] == "legacy_bound"


def test_single_sparse_target_no_longer_rejected_by_fixed_overhead():
    c = samples()

    def estimate(row):
        g = {"plans": {"2": {"reason": "closure", "closure": [0, 1]}}}
        return schedule(row, g, Counter([2]))[2]

    assert estimate(c) == ("t0", "t1")
    assert estimate({**c, "loop_s": None}) == ()


def test_csv_direct_and_alias(tmp_path):
    ns = {"configure": csv.field_size_limit, "csv": csv}
    exec("def prepare(): configure(20)\ndef check(): return csv.field_size_limit()", ns)
    prior = csv.field_size_limit()
    o = Observer(tmp_path)
    try:
        for fn in ["prepare", "check"]:
            o.start(fn)
            o.enter(ns[fn].__code__, str(tmp_path / "t.py"), ns)
            ns[fn]()
            o.finish()
    finally:
        csv.field_size_limit(prior)
    a, b = o.report().values()
    assert "ambient:csv_limit" in a["writes"] and "ambient:csv_limit" in b["reads"]
    assert a["inputs"] != b["inputs"]


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("git"), reason="requires git")
def test_explicit_fault_cli(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "core.autocrlf", "false")
    (tmp_path / "m.py").write_bytes(RAW)
    for x in [60, 61]:
        (tmp_path / "test_m.py").write_text(
            f"from m import grade\ndef test_grade(): assert grade({x})\n"
        )
        git(tmp_path, "add", ".")
        git(tmp_path, "commit", "-qm", str(x))
    file = tmp_path / "fault.json"
    file.write_text(json.dumps(EDIT))
    args = [
        "prove",
        "--repo",
        str(tmp_path),
        "--base",
        "HEAD~1",
        "--target",
        "m.py",
        "--edit",
        str(file),
        "--impact",
        "adaptive",
        "--out",
        str(tmp_path / "out"),
        "--timeout",
        "180",
    ]
    assert main(args) == 2
    assert main([*args, "--trust"]) == 1
    result = json.loads(next((tmp_path / "out").glob("*.json")).read_bytes())
    assert result["results"][0]["confirmed"]
    assert result["operator"] == "off-by-one"
    assert result["graphs"]["new"]["scheduler"]["model"] == "measured_loop"
    assert result["explicit_edit"]["source_sha256"] == EDIT["source_sha256"]

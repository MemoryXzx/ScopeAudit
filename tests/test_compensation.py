from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from scopeaudit.__main__ import main
from scopeaudit.compensation import Index, Search, contains, extend, inventory
from scopeaudit.gitio import InputError
from scopeaudit.mutations import generate
from scopeaudit.prove import Plan, Trial, compare_mutants, validate

from .test_git_review import git

CODE = b"def grade(x):\n    return x >= 60\n"
PATH = "tests/test_main.py"
OTHER = "tests/test_copy.py"
OLD = PATH + "::test_minimum"
EXTRA = OTHER + "::test_minimum"
A = b"from m import grade\ndef test_minimum(): assert grade(60)\n"
B = A.replace(b"60", b"61")
LEFT = {"m.py": CODE, PATH: A}
RIGHT = {"m.py": CODE, PATH: B, OTHER: A, "tests/test_zero.py": b"def test_empty(): pass"}
PLAN = Plan("m.py", tests=(PATH,), search_limit=1, operator="boundary", timeout=160)


@pytest.mark.parametrize(
    "settings",
    [
        {"tests": ()},
        {"search_limit": 25},
        {"search_limit": -1},
        {"search_limit": True},
        {"search_order": "random"},
        {"search_roots": ("../test",)},
        {"search_roots": ("a/../../b",)},
    ],
)
def test_limits(settings):
    with pytest.raises(InputError):
        validate(replace(PLAN, **settings))


def test_union_keeps_order_without_duplicate_class_selection():
    ids = ("tests/a.py", "tests/b.py::Class::test_x", "tests/b.py::test_y", "tests/c.py")
    assert extend(ids, "tests/b.py") == ("tests/a.py", "tests/b.py", "tests/c.py")
    assert extend(ids, "tests/other.py") == (*ids, "tests/other.py")


def test_import_reachability_body_moves_and_path_mode():
    head = {
        **RIGHT,
        "pkg/helper.py": b"from m import grade as score",
        "pkg/pkg2.py": b"from .helper import score",
        "tests/test_a.py": b"from pkg.pkg2 import score\ndef test_threshold(): assert score(60)",
        "tests/test_loop.py": b"from pkg.helper import score\ndef test_again(): pass",
        "tests/conftest.py": A,
        "tests/test_bad.py": b"def invalid(",
    }
    index = Index(head, PLAN)
    rows = index.rank(LEFT, 2, [OLD], {})
    assert rows[0]["path"] == OTHER and "same_test_body" in rows[0]["reasons"]
    assert index.distance["tests/test_a.py"] == 3
    assert index.unknown == ["tests/test_bad.py"]
    alpha = Index(head, replace(PLAN, search_order="path")).rank(LEFT, 2, [OLD], {})
    assert alpha[0]["path"] == "tests/test_a.py"
    assert {s["path"] for s in rows} == {s["path"] for s in alpha}
    assert all(p not in index.candidates for p in (PATH, "tests/conftest.py"))


def test_roots_and_parent_scopes():
    head = {**RIGHT, "other/test_1.py": A, "tests2/test_main.py": A}
    plan = replace(PLAN, tests=(OLD,), search_roots=("tests",))
    index = Index(head, plan)
    assert set(index.candidates) == {PATH, OTHER, "tests/test_zero.py"}
    assert "local_parent" in next(
        row["reasons"] for row in index.rank(LEFT, 2, [OLD], {}) if row["path"] == PATH
    )
    assert not Index(head, replace(plan, tests=("tests",))).candidates


def clean(ids):
    return {
        "valid": True,
        "loaded": True,
        "hit": True,
        "rc": 0,
        "selected_order": list(ids),
        "passed": sorted(ids),
        "failed": [],
        "skipped": [],
        "by_line": {"2": list(ids)},
        "shared": [],
    }


def test_inventory_requires_order_and_status():
    a = clean(["a", "b"])
    assert contains(a, clean(["x", "a", "b"]))
    assert not contains(a, clean(["x", "b", "a"]))
    assert not contains(a, {**clean(["a", "b"]), "passed": ["b"], "skipped": ["a"]})
    assert inventory(a) != inventory(clean(["b", "a"]))


def fake_search(monkeypatch, mode):
    trial = Trial(LEFT, RIGHT, PLAN, None, False)
    trial.clean = [clean([OLD]), clean([OLD])]
    s = Search(trial)
    calls = []

    def mocked(side, tests, fault, source, subset=()):
        phase = len(calls) // 2
        calls.append((side, tests, source, subset))
        ids = [OLD] if side == 0 else [OLD, EXTRA] if phase >= 2 else [EXTRA]
        if mode == "side_effect" and phase == 2:
            ids = [OLD, "unrelated"]
        if mode == "overlap" and phase == 0:
            ids = [OLD]
        if mode == "unstable" and phase == 5:
            ids += ["changed"]
        if mode == "drift" and phase == 3:
            ids = [EXTRA]
        r = clean(ids)
        if mode == "collection":
            r.update(by_line={}, shared=[2])
        if mode == "no_hit":
            r.update(by_line={})
        if mode == "invalid" and phase == 0:
            r["valid"] = False
        if mode == "skip_child" and phase == 1:
            r["passed"] = []
        if source is None:
            return r
        if mode == "timeout" and phase == 0:
            return {"valid": False, "problem": "timeout"}
        if (
            (mode == "survive" and phase == 0)
            or (mode == "needs_peer" and phase == 1)
            or (mode == "loses_old" and side == 0)
        ):
            return r
        if mode == "uncovered" and phase == 0:
            r["hit"] = False
        failed = [ids[0]] if side == 0 or phase == 0 else [EXTRA]
        if mode == "mixed" and phase == 3:
            failed = [OLD, EXTRA]
        if mode == "side_effect" and phase == 2:
            r = clean([OLD, "unrelated"])
            failed = ["unrelated"]
        if mode == "order" and phase == 3:
            r["selected_order"].reverse()
        r.update(rc=1, failed=failed, passed=sorted(set(r["passed"]) - set(failed)))
        return r

    monkeypatch.setattr(s, "run", mocked)
    m = generate(CODE, operator="boundary")[0]
    attempt = {"path": OTHER, "trace": []}
    result = s.attempt(attempt, m, m.apply(CODE), [OLD])
    return result, calls, attempt


@pytest.mark.parametrize(
    "mode,status",
    [
        ("match", "confirmed"),
        ("collection", "confirmed"),
        ("no_hit", "unattributed_failure"),
        ("survive", "survived"),
        ("uncovered", "not_exercised"),
        ("unstable", "unstable"),
        ("drift", "expanded_not_confirmed"),
        ("invalid", "inconclusive"),
        ("needs_peer", "not_independent"),
        ("skip_child", "not_independent"),
        ("timeout", "inconclusive"),
        ("loses_old", "expanded_not_confirmed"),
        ("mixed", "changed_failure"),
        ("overlap", "context_changed"),
        ("order", "expanded_not_confirmed"),
    ],
)
def test_search_rejection_paths(mode, status, monkeypatch):
    result, calls, a = fake_search(monkeypatch, mode)
    assert result == status
    if result == "confirmed":
        assert len(calls) == 12 and calls[2][-1] == (EXTRA,)
        assert a["expansion"] == {"old": [PATH], "new": [PATH, OTHER]}
        assert a["witness"] == EXTRA


def test_missing_old_evidence(monkeypatch):
    result, _, _ = fake_search(monkeypatch, "side_effect")
    assert result == "original_witness_changed"


def test_no_candidates_and_budget_are_not_proof():
    trial = Trial(LEFT, {**LEFT, PATH: B}, PLAN, None, False)
    trial.old_failures["case"] = [OLD]
    trial.clean = [clean([OLD]), clean([OLD])]
    m = generate(CODE, operator="boundary")[0]
    s = Search(trial)
    assert s.evaluate({"id": "case"}, m)["status"] == "NO_OTHER_MODULES"
    trial.files[1].update(RIGHT)
    s = Search(trial)
    s.attempts = PLAN.search_limit
    r = s.evaluate({"id": "case"}, m)
    assert r["untried"] == 2 and r["status"] == "NO_WITNESS_IN_BUDGET"


def test_search_does_not_run_for_matching_tests(monkeypatch):
    def execute(*args):
        return clean([OLD])

    monkeypatch.setattr("scopeaudit.prove._execute", execute)
    r = compare_mutants(LEFT, RIGHT, PLAN)
    assert r["status"] == "NO_LOSS_OBSERVED" and not r["search"]["runs"]


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("git"), reason="requires Git")
def test_new_module_compensates_real_git(tmp_path: Path):
    git(tmp_path, "init", "-q")
    for label, files in [("old", LEFT), ("new", RIGHT)]:
        for path, body in files.items():
            dst = tmp_path / path
            dst.parent.mkdir(exist_ok=True, parents=True)
            dst.write_bytes(body)
        git(tmp_path, "add", ".")
        git(tmp_path, "commit", "-qm", label)
    args = [
        "prove",
        "--target",
        "m.py:2",
        "--repo",
        str(tmp_path),
        "--base",
        "HEAD~1",
        "--select",
        PATH,
        "--out",
        str(tmp_path / "reports"),
        "--trust",
        "--compensate",
        "--search-limit",
        "1",
        "--timeout",
        "180",
    ]
    assert main(args) == 1
    report = json.loads(next((tmp_path / "reports").glob("*.json")).read_bytes())
    row = report["results"][0]
    assert row["compensation"]["status"] == "COMPENSATED"
    assert row["compensation"]["witness"] == EXTRA
    assert row["compensation"]["witness_line"] == 2
    assert row["outcome"] == "loss" and report["search"]["runs"] == 12 and report["runs"] == 8
    assert "COMPENSATED" in next((tmp_path / "reports").glob("*.html")).read_text(
        encoding="utf8"
    )

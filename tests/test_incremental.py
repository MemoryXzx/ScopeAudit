"""Tests for cache invariants. Real pytest integration is exercised separately."""

from __future__ import annotations

import json
import time
from dataclasses import replace

import pytest

from scopeaudit.gitio import InputError
from scopeaudit.history import TTL_SECONDS, History, key_of, tree_signature
from scopeaudit.prove import Plan, agreement, compare_mutants

RULE = b"def positive(x):\n    return x > 0\n"
A = {"a.py": RULE, "test_one.py": b"# A"}
B = {"a.py": RULE, "test_one.py": b"# B"}
C = {"a.py": RULE, "test_one.py": b"# C"}
PLAN = Plan("a.py", operator="boundary")
ID = "test_one.py::test_ok[private-input]"
CLEAN = {
    "valid": True,
    "rc": 0,
    "passed": [ID],
    "failed": [],
    "skipped": [],
    "hit": True,
    "loaded": True,
    "selected_order": [ID],
}
FAIL = {**CLEAN, "rc": 1, "passed": [], "failed": [ID]}


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setattr("scopeaudit.history.environment", lambda tag: tag)
    return History(tmp_path / "cache", "env")


def baseline(files, plan, line, *args):
    return FAIL if line else CLEAN


def test_unknown_is_never_cached(history, monkeypatch):
    bad = {"valid": False, "problem": "timeout"}
    monkeypatch.setattr(
        "scopeaudit.prove._execute", lambda files, p, line, *rest: bad if line else CLEAN
    )
    r = compare_mutants(A, B, PLAN, history=history)
    assert r["status"] == "INCONCLUSIVE" and not list(history.folder.glob("*.json"))


def test_cache_rejects_red_control(history, monkeypatch):
    monkeypatch.setattr("scopeaudit.prove._execute", baseline)
    compare_mutants(A, B, PLAN, history=history)
    monkeypatch.setattr("scopeaudit.prove._execute", lambda *a: FAIL)
    r = compare_mutants(A, B, PLAN, history=history)
    assert r["tested"] == 0 and r["runs"] == 2 and r["status"] == "INCONCLUSIVE"


def test_cold_adjacent_warm(history, monkeypatch):
    monkeypatch.setattr("scopeaudit.prove._execute", baseline)
    r = compare_mutants(A, B, PLAN, history=history)
    assert r["runs"] == 4 and r["strategy"]["hits_reused"] == 0
    assert all("private-input" not in f.read_text() for f in history.folder.glob("*.json"))
    r = compare_mutants(B, C, PLAN, history=history)
    assert r["runs"] == 3 and r["results"][0]["sources"] == ["history", "full"]
    r = compare_mutants(B, C, PLAN, history=history, audit=True)
    assert r["runs"] == 2 and r["strategy"]["hits_reused"] == 2
    assert r["audit"]["combined_runs"] == 6 and r["audit"]["state"] == "MATCH"


@pytest.mark.parametrize(
    "setting",
    [
        {"tests": ("test_one.py",)},
        {"plugins": ("some.plugin",)},
        {"timeout": 60},
        {"extra": ("checks",)},
    ],
)
def test_settings_invalidate(history, monkeypatch, setting):
    monkeypatch.setattr("scopeaudit.prove._execute", baseline)
    compare_mutants(A, B, PLAN, history=history)
    r = compare_mutants(A, B, replace(PLAN, **setting), history=history)
    assert r["runs"] == 4


def test_all_files_and_inventory_in_key(history):
    key = history.side(A, CLEAN, ())
    assert key != history.side(B, CLEAN, ())
    assert key != history.side({**A, "conftest.py": b"changed"}, CLEAN, ())
    assert key != history.side({**A, "a.py": RULE + b"\n"}, CLEAN, ())
    assert key != history.side(A, {**CLEAN, "skipped": ["new"]}, ())
    assert key != history.side(A, {**CLEAN, "selected_order": ["a", "b"]}, ())
    assert tree_signature(A) == tree_signature(dict(reversed(list(A.items()))))
    assert key != History(history.folder, "other").side(A, CLEAN, ())


@pytest.mark.parametrize(
    "fault", ["garbage", "untrusted", "expired", "bad_id", "future", "incomplete"]
)
def test_bad_cache_is_a_miss(history, fault):
    k = "a" * 64
    history.write(k, CLEAN, FAIL)
    f = history.folder / (k + ".json")
    obj = json.loads(f.read_text())
    obj.pop("checksum")
    if fault == "expired":
        obj["created"] = time.time() - TTL_SECONDS - 5
    if fault == "future":
        obj["created"] = time.time() + 1000
    if fault == "bad_id":
        obj["failure_indices"] = [1234]
    if fault == "incomplete":
        del obj["created"]
    obj["checksum"] = key_of(obj) if fault != "untrusted" else ""
    f.write_text("{" if fault == "garbage" else json.dumps(obj))
    assert history.get(k, CLEAN) is None
    history.write(k, CLEAN, FAIL)
    assert history.get(k, CLEAN)["failed"] == [ID]


def test_loss_always_requires_fresh_executions(history, monkeypatch):
    def loss(tree, plan, line, *args):
        return FAIL if line and tree.get("test_one.py") == b"# A" else CLEAN

    monkeypatch.setattr("scopeaudit.prove._execute", loss)
    for _ in range(2):
        r = compare_mutants(A, B, PLAN, history=history)
        assert r["runs"] == 8 and r["status"] == "LOSS"
        assert r["results"][0]["confirmed"] is True
        assert r["results"][0]["sources"] == ["full", "full"]
    assert r["strategy"]["fallback_runs"] == 2


def test_audit_catches_stale_evidence_and_invalidates(history, monkeypatch):
    monkeypatch.setattr("scopeaudit.prove._execute", baseline)
    compare_mutants(A, B, PLAN, history=history)

    def changed(tree, plan, line, *args):
        return FAIL if line and tree.get("test_one.py") == b"# A" else CLEAN

    monkeypatch.setattr("scopeaudit.prove._execute", changed)
    r = compare_mutants(A, B, PLAN, history=history, audit=True)
    assert r["status"] == "INCONCLUSIVE" and r["audit"]["state"] == "MISMATCH"
    assert r["audit"]["full_status"] == "LOSS" and r["audit"]["full_losses"]
    assert r["strategy"]["cache"]["invalidated"] == 2
    assert compare_mutants(A, B, PLAN, history=history)["status"] == "LOSS"


def test_independent_order_failure():
    with pytest.raises(InputError, match="requires"):
        compare_mutants(A, B, PLAN, impact="direct")


def test_out_of_scope():
    a = {"status": "INCONCLUSIVE", "runs": 2, "results": [], "case_reports": 0, "elapsed_s": 1}
    assert agreement(a, a)["state"] == "INCONCLUSIVE"


def test_same_loss_label_with_different_witness_is_not_agreement():
    row = {"id": "mutant", "outcome": "loss", "old_witness_digest": "a"}
    a = {"status": "LOSS", "runs": 8, "results": [row], "case_reports": 4, "elapsed_s": 1}
    b = {**a, "results": [{**row, "old_witness_digest": "b"}]}
    report = agreement(a, b)
    assert report["state"] == "MISMATCH" and report["different_witnesses"] == ["mutant"]


def test_content_order_versus_prefix():
    from scopeaudit.prove import Trial

    row = {
        "shared": [],
        "passed": ["a", "b", "c", "d", "e"],
        "by_line": {"5": ["a"]},
        "selected_order": ["b", "a", "c", "d", "e"],
    }
    trial = Trial(A, B, PLAN, None, True)
    trial.clean = [row, row]
    assert trial.selection(0, 5) == ("a", "b")
    assert trial.selection(0, 6) == ()
    row["by_line"] = {"5": ["c"]}
    assert not trial.selection(0, 5)
    row["shared"] = [5]
    assert not trial.selection(0, 5)


def test_cache_refuses_invalid_key(history):
    with pytest.raises(InputError):
        history.get("../bad", CLEAN)
    with pytest.raises(InputError):
        history.write("#" * 64, CLEAN, FAIL)


def test_unchanged_suite_but_reordered_inventory_invalidates_history(history):
    base = {**CLEAN, "passed": ["a", "b"], "selected_order": ["a", "b"]}
    assert history.side(A, base, []) != history.side(
        A, {**base, "selected_order": ["b", "a"]}, []
    )


def test_shared_line_no_selection(monkeypatch):
    def shared(tree, plan, line, watch, subset):
        assert not subset
        return {**baseline(tree, plan, line), "shared": [2]}

    monkeypatch.setattr("scopeaudit.prove._execute", shared)
    assert compare_mutants(A, B, PLAN, impact=True)["strategy"]["subset_runs"] == 0


def test_misleading_subset_must_fall_back(monkeypatch):
    def fake(tree, plan, line, watch, subset):
        if subset:
            return FAIL
        return {
            **baseline(tree, plan, line),
            "by_line": {"2": [ID]},
            "passed": ["other"] if line else [ID, "other"],
            "selected_order": [ID, "other"],
        }

    monkeypatch.setattr("scopeaudit.prove._execute", fake)
    r = compare_mutants(A, B, PLAN, impact="direct", audit=True)
    assert r["strategy"]["fallback_runs"] == 2 and r["audit"]["state"] == "MATCH"


@pytest.mark.integration
def test_full_subprocess_warm_and_audit(tmp_path):
    # Distinct byte snapshots, but identical expectations.
    test = b"from a import positive\ndef test_edge(): assert not positive(0)\n"
    old = {**A, "test_one.py": test}
    new = {**B, "test_one.py": test + b"# revised\n"}
    h = History(tmp_path / "history", "demo")
    plan = replace(PLAN, timeout=170)
    assert compare_mutants(old, new, plan, history=h)["runs"] == 4
    r = compare_mutants(old, new, plan, history=History(h.folder, "demo"), audit=True)
    assert r["runs"] == 2 and r["audit"]["state"] == "MATCH"
    assert r["results"][0]["sources"] == ["history", "history"]

import itertools
import json
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from scopeaudit.collector import safe_id
from scopeaudit.compare import (
    compare,
    final_outcome,
    issues,
    outcomes,
    rerun_hint,
    save_assessment,
)
from scopeaudit.model import Baseline, Context, Phase, Run
from scopeaudit.store import StoreError, load, publish_report, save

CTX = Context("project", "linux", "cpython-3.11", "8", "config", ("tests",))
CLEAN = [Phase(k, "passed") for k in ("setup", "call", "teardown")]
BASE = Baseline("unit", "a" * 32, "2026-01-01T00:00:00Z", CTX, {"tests/a.py::test_a": "passed"})


def test_all_stage_combinations():
    for flags in itertools.product(("failed", "passed", "skipped"), repeat=3):
        events = [
            replace(stage, outcome=flag) for stage, flag in zip(CLEAN, flags, strict=True)
        ]
        result = final_outcome(events)
        assert (result == "passed") == all(flag == "passed" for flag in flags)
        if flags[2] == "failed":
            assert result == "teardown_error"


@pytest.mark.parametrize(
    "phases", [[], CLEAN[:1], CLEAN[:2], CLEAN[1:], CLEAN[::-1], CLEAN + CLEAN]
)
def test_incomplete_does_not_pass(phases):
    assert final_outcome(phases) == "incomplete_phases"


def test_mixed_outcomes_invariants():
    rng = random.Random(147)
    variants = [
        CLEAN,
        [*CLEAN[:1], Phase("call", "failed"), CLEAN[2]],
        [Phase("setup", "skipped"), CLEAN[2]],
        [CLEAN[0]],
    ]
    for _ in range(120):
        keys = [f"tests/a.py::test_{i}" for i in range(100)]
        rng.shuffle(keys)
        selected = keys[:65]
        base = replace(BASE, outcomes=dict.fromkeys(rng.sample(keys, 70), "passed"))
        run = Run(
            CTX,
            selected=selected,
            deselected=keys[65:82],
            collection_finished=True,
            phases={k: rng.choice(variants) for k in selected},
        )
        a = compare(run, outcomes(run), base, focus=False)
        assert sum(a.counts.values()) == 70
        assert a.counts.get("passed", 0) == sum(
            run.phases.get(k) == CLEAN for k in base.required
        )
        assert set(a.new) == set(selected) - base.required
        assert len({f.nodeid for f in a.findings}) == len(a.findings)
        assert a.verdict != "VERIFIED"


@pytest.mark.parametrize("field", ["platform", "python", "project", "collection", "pytest"])
def test_environment_mismatch(field):
    current = Run(
        replace(CTX, **{field: "other"}), selected=list(BASE.required), collection_finished=True
    )
    a = compare(current, outcomes(current), BASE, focus=False)
    assert a.verdict == "UNKNOWN" and a.differences == [field] and not a.findings


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"exit_code": 6}, "runner_error"),
        ({"exit_code": 3}, "runner_error"),
        ({"collection_errors": ["a"]}, "collection_error"),
        ({"collect_only": True}, "collection_only"),
        ({"interrupted": True}, "interrupted"),
        ({}, "unfinished_collection"),
        ({"unsupported": ["parallel"]}, "unsupported"),
    ],
)
def test_no_comparison_without_reliable_session(kwargs, reason):
    run = Run(CTX, **kwargs)
    for a in [save_assessment(run, {}), compare(run, {}, BASE, focus=False)]:
        assert a.reason == reason and not a.findings
        assert a.verdict not in ("SAVED", "VERIFIED")


def test_inconsistent_events():
    r = Run(CTX, selected=["a"], deselected=["a"], phases={"b": CLEAN})
    assert "conflicting_events" in issues(r)


@pytest.mark.parametrize(
    "s", ["../path", "/other", "tests with space", "x;bad", "--x", "$var", "tests&echo"]
)
def test_complex_targets_are_not_suggested(s):
    assert rerun_hint(replace(BASE, context=replace(CTX, targets=(s,)))) is None


@pytest.mark.parametrize("name", ["", "a/b", "a\\b", "../a", "a.json", "x" * 65, "L\n", "."])
def test_invalid_names(tmp_path, name):
    with pytest.raises(StoreError, match="invalid_name"):
        save(tmp_path, replace(BASE, name=name))


def test_atomic_concurrent_save(tmp_path):
    def write(i):
        try:
            save(tmp_path, replace(BASE, run_id=str(i)))
        except StoreError as e:
            assert str(e) == "baseline_exists"
            return None
        return str(i)

    with ThreadPoolExecutor(max_workers=4) as pool:
        winners = [value for value in pool.map(write, range(10)) if value is not None]
    assert winners == [load(tmp_path, "unit").run_id]
    assert not list(tmp_path.rglob(".tmp-*"))


def test_atomic_failure_cleanup(tmp_path, monkeypatch):
    from scopeaudit import store

    def fail(*args):
        raise OSError("write interrupted")

    monkeypatch.setattr(store.os, "rename" if store.os.name == "nt" else "link", fail)
    with pytest.raises(StoreError, match="storage_error"):
        save(tmp_path, BASE)
    assert not list(tmp_path.rglob("*.json"))
    assert not list(tmp_path.rglob(".tmp-*"))


def test_refuse_symlink(tmp_path):
    link = tmp_path / ".scopeaudit"
    target = tmp_path / "untouched"
    target.mkdir()
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("OS does not permit unprivileged symbolic links")
    with pytest.raises(StoreError, match="unsafe_storage"):
        save(tmp_path, BASE)
    assert not list(target.iterdir())


def test_publish_does_not_replace(tmp_path):
    rid = "f" * 32
    p = tmp_path / publish_report(tmp_path, rid, {"x": 1})
    with pytest.raises(StoreError):
        publish_report(tmp_path, rid, {"x": 2})
    assert json.loads(p.read_text()) == {"x": 1}
    with pytest.raises(StoreError):
        publish_report(tmp_path, "../escape", {})


def test_sensitive_path_redaction():
    for path in ("/home/name", r"C:\Secret\name", r"\\private\name", "../name"):
        assert "name" not in safe_id("test_a.py::test_data[" + path + "]")
    assert safe_id("test_a.py::test_data[alpha-1]") == "test_a.py::test_data[alpha-1]"

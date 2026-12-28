"""Deterministic comparisons, with no I/O or dependency on pytest internals."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import PurePosixPath

from .model import Assessment, Baseline, Context, Finding, Phase, Run

ERRORS = {"setup_error", "failed", "teardown_error", "strict_xpass"}
SKIPS = {"setup_skipped", "call_skipped", "teardown_skipped", "subtest_skipped"}
EXPECTED = {"expected_failure", "unexpected_pass"}
SAVED_STATES = {"passed"} | SKIPS | EXPECTED

ACTIONS = {
    "deselected": "rerun_baseline_scope",
    "target_subset": "rerun_baseline_scope",
    "not_observed": "check_collection",
    "identity_changed": "review_id_changes",
    "expected_failure": "review_xfail",
    "unexpected_pass": "review_xfail",
    "strict_xpass": "review_xfail",
    "stopped_early": "resolve_first_failure",
    "not_started": "check_interruption",
    "incomplete_phases": "check_interruption",
    "setup_error": "check_fixture_setup",
    "teardown_error": "check_fixture_teardown",
    "failed": "inspect_failure",
    **dict.fromkeys(SKIPS, "inspect_skip"),
}


def final_outcome(phases: list[Phase]) -> str:
    """A failed teardown takes precedence; individual phases stay in the report."""
    by = {p.when: p for p in phases}
    if len(by) != len(phases):
        return "incomplete_phases"
    for stage, failure in (
        ("teardown", "teardown_error"),
        ("setup", "setup_error"),
        ("call", "failed"),
    ):
        p = by.get(stage)
        if p and p.outcome == "failed":
            return "strict_xpass" if p.expected == "strict_xpass" else failure
    # A missing teardown is not evidence of a clean finish.
    shape = [p.when for p in phases]
    if shape not in (["setup", "call", "teardown"], ["setup", "teardown"]):
        return "incomplete_phases"
    for p in phases:
        if p.expected == "xfail":
            return "expected_failure"
        if p.outcome == "skipped":
            return f"{p.when}_skipped"
    if "call" not in by or not all(p.outcome == "passed" for p in phases):
        return "incomplete_phases"
    if any(p.expected == "xpass" for p in phases):
        return "unexpected_pass"
    return "passed"


def outcomes(run: Run) -> dict[str, str]:
    result = dict.fromkeys(run.deselected, "deselected")
    for key in run.selected:
        events = run.phases.get(key)
        if events:
            result[key] = final_outcome(events)
            sub = run.subtests.get(key, {})
            if sub.get("failed") and result[key] not in ERRORS:
                result[key] = "failed"
            elif result[key] == "passed" and sub.keys() - {"passed"}:
                result[key] = "subtest_skipped"
        else:
            result[key] = "stopped_early" if run.early_stop else "not_started"
    return result


def issues(run: Run) -> list[str]:
    """Unsupported execution modes must not produce an apparently good verdict."""
    problems = set(run.unsupported)
    if len(set(run.selected)) != len(run.selected):
        problems.add("duplicate_id")
    if set(run.selected).intersection(run.deselected) or set(run.phases).difference(
        run.selected
    ):
        problems.add("conflicting_events")
    for phases in run.phases.values():
        if len({p.when for p in phases}) != len(phases) or any(
            p.outcome == "rerun" for p in phases
        ):
            problems.add("reruns")
            break
    return sorted(problems)


def invalid_run(run: Run) -> tuple[str, str] | None:
    if run.collection_errors:
        return "INCOMPLETE", "collection_error"
    if run.interrupted or run.exit_code == 2:
        return "INCOMPLETE", "interrupted"
    if run.exit_code not in (0, 1, 5):
        return "INCOMPLETE", "runner_error"
    if issues(run):
        return "UNKNOWN", "unsupported"
    if run.collect_only:
        return "UNKNOWN", "collection_only"
    if not run.collection_finished:
        return "INCOMPLETE", "unfinished_collection"
    if not run.selected or run.exit_code == 5:
        return "UNKNOWN", "no_tests"
    return None


def save_assessment(run: Run, results: dict[str, str]) -> Assessment:
    invalid = invalid_run(run)
    if invalid:
        return Assessment("NOT_SAVED", invalid[1])
    if run.exit_code or run.early_stop or any(v in ERRORS for v in results.values()):
        return Assessment("NOT_SAVED", "unsuccessful_run")
    if run.context.selectors or run.deselected:
        return Assessment("NOT_SAVED", "filtered_save")
    if run.collection_skips:
        return Assessment("NOT_SAVED", "collection_skipped")
    if not set(results.values()) <= SAVED_STATES:
        return Assessment("NOT_SAVED", "incomplete_phases")
    if "passed" not in results.values():
        return Assessment("NOT_SAVED", "no_passes")
    return Assessment(
        "SAVED", "baseline_saved", required_total=sum(v == "passed" for v in results.values())
    )


def differences(a: Context, b: Context) -> list[str]:
    return [
        k
        for k in ("project", "platform", "python", "pytest", "collection")
        if getattr(a, k) != getattr(b, k)
    ]


def rerun_hint(base: Baseline) -> str | None:
    # Avoid generating shell fragments from arbitrary project or test names.
    if any(
        not re.fullmatch(r"[a-zA-Z0-9_.][a-zA-Z0-9_./-]*", t) or ".." in PurePosixPath(t).parts
        for t in base.context.targets
    ):
        return None
    return " ".join(("python -m pytest", *base.context.targets, "--scope-check=" + base.name))


def _outside_targets(nodeid: str, targets: tuple[str, ...]) -> bool:
    path = nodeid.partition("::")[0]
    return all(t != "." and path != t and not path.startswith(t + "/") for t in targets)


def _finding(key: str, outcome: str, run: Run, new_files: set[str]) -> Finding:
    caveat = ""
    if outcome == "not_observed":
        if "nodeid" in run.context.selectors or _outside_targets(key, run.context.targets):
            outcome = "target_subset"
            evidence = ["explicit_target", "absent_from_current_inventory"]
            caveat = "existence_not_proven"
        else:
            evidence = ["absent_from_current_inventory"]
            caveat = "cause_unknown"
            if key.partition("::")[0] in new_files:
                outcome = "identity_changed"
                evidence.append("new_id_in_same_file")
                caveat = "rename_not_proven"
    elif outcome == "deselected":
        evidence = ["pytest_deselected", *run.context.selectors]
        caveat = "exact_filter_not_proven"
    elif outcome in {"stopped_early", "not_started"}:
        evidence = ["selected", "no_phase_report"]
        if run.early_stop:
            evidence.append("early_stop")
    else:
        evidence = [
            f"{p.when}={p.outcome}" + (f" ({p.expected})" if p.expected else "")
            for p in run.phases.get(key, [])
        ]
        evidence.extend(f"subtest.{kind}={n}" for kind, n in run.subtests.get(key, {}).items())
    return Finding(outcome, key, evidence, ACTIONS[outcome], caveat)


def compare(
    run: Run,
    results: dict[str, str],
    baseline: Baseline | None,
    *,
    focus: bool,
    missing_reason: str = "baseline_missing",
) -> Assessment:
    """Only comparable runs get per-case differences. Never compare raw counts alone."""
    invalid = invalid_run(run)
    dynamic = issues(run) == ["dynamic_selection"] and baseline is not None
    if invalid and (
        not dynamic
        or invalid[1] != "unsupported"
        or run.collect_only
        or not run.collection_finished
    ):
        return Assessment(*invalid)
    if baseline is None:
        return Assessment("UNKNOWN", missing_reason)
    changed = differences(run.context, baseline.context)
    if changed:
        return Assessment("UNKNOWN", "context_mismatch", differences=changed)

    required = baseline.required
    new = sorted(set(run.selected) - baseline.outcomes.keys())
    new_files = {t.partition("::")[0] for t in new}
    counts: Counter[str] = Counter()
    findings: list[Finding] = []
    for key in required:
        outcome = results.get(key, "not_observed")
        counts[outcome] += 1
        if outcome != "passed":
            findings.append(_finding(key, outcome, run, new_files))
    # A new or formerly skipped test can still break the entire run.
    for key, outcome in results.items():
        if key not in required and outcome in ERRORS:
            findings.append(_finding(key, outcome, run, new_files))

    findings.sort(key=lambda f: (f.category not in ERRORS, f.category, f.nodeid))
    states = set(results.values())
    if run.early_stop or "stopped_early" in states:
        status, reason = "INCOMPLETE", "stopped_early"
    elif (run.exit_code and not (dynamic and run.exit_code == 5)) or states & ERRORS:
        status, reason = "FAILED", "test_failure"
    elif states & {"not_started", "incomplete_phases"}:
        status, reason = "INCOMPLETE", "incomplete_phases"
    elif run.collection_skips:
        status, reason = "INCOMPLETE", "collection_skipped"
    elif dynamic:
        status, reason = "PARTIAL", "dynamic_scope"
    elif focus:
        status, reason = "PARTIAL", "focus"
    elif findings:
        status, reason = "PARTIAL", "scope_gap"
    else:
        status, reason = "VERIFIED", "verified"

    return Assessment(
        status,
        reason,
        dict(sorted(counts.items())),
        new,
        findings,
        rerun=rerun_hint(baseline) if status != "VERIFIED" else None,
        required_total=len(required),
    )

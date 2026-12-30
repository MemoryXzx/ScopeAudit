"""Experimental expansion of repeatable, local losses on the same materialized pair."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from .compensation import Index, contains, extend, inventory
from .facts import Fact
from .history import key_of
from .mutations import Mutation
from .prove import Trial, classify, clean_ok, summary


def _check(local: Trial, m: Mutation, original: list[str], tests: tuple[str, ...]) -> Fact:
    plan = replace(local.plan, tests=tests, search_limit=0, project_limit=0)
    wider = Trial(local.files[0], local.files[1], plan, None, False)
    stage: Fact = {"scope": "related" if tests else "default", "selectors": list(tests)}

    def finish(status: str, reason: str) -> Fact:
        return dict(
            stage, status=status, reason=reason, runs=wider.runs, case_reports=wider.cases
        )

    base = wider.paired(0)
    stage["clean"] = [summary(x) for x in base]
    if not all(map(clean_ok, base)):
        return finish("INCONCLUSIVE", "controls_failed")
    if not all(contains(x, y) for x, y in zip(local.clean, base, strict=True)):
        return finish("INCONCLUSIVE", "local_inventory_missing_or_reordered")
    stage["added"] = [
        len(y["passed"]) - len(x["passed"]) for x, y in zip(local.clean, base, strict=True)
    ]
    if min(stage["added"]) <= 0:
        return finish("NO_EXPANSION", "no_additional_passing_case")
    changed = m.apply(local.files[1][plan.target])
    first = wider.paired(m.line, changed)
    stage["mutated"] = [summary(x) for x in first]
    states = [
        classify(x, y)
        if x["selected_order"] == y.get("selected_order")
        else "inventory_changed"
        for x, y in zip(base, first, strict=True)
    ]
    stage["outcomes"] = states
    if states[0] != "killed" or states[1] not in ("survived", "killed"):
        return finish("INCONCLUSIVE", "unconfirmed_pair")
    if not original or not set(original) <= set(first[0]["failed"]):
        return finish("INCONCLUSIVE", "original_failure_missing")
    again = wider.paired(0)
    if not all(
        clean_ok(y) and inventory(x) == inventory(y) for x, y in zip(base, again, strict=True)
    ):
        return finish("INCONCLUSIVE", "unstable_clean")
    repeat = wider.paired(m.line, changed)
    for i, row in enumerate(repeat):
        if (
            classify(again[i], row) != states[i]
            or inventory(first[i]) != inventory(row)
            or first[i].get("assertions") != row.get("assertions")
        ):
            return finish("INCONCLUSIVE", "unstable_mutated")
    stage["repeated"] = True
    stage["failed_hashes"] = [[key_of([n])[:20] for n in x["failed"][:32]] for x in first]
    stage["inventory_digests"] = [inventory(x) for x in base + first]
    # A crash, collection problem or setup failure is not a test assertion.
    if not all(set(x["failed"]) == set(x.get("assertions", ())) for x in first):
        return finish("INCONCLUSIVE", "non_assertion_failure")
    if states[1] == "killed":
        if set(first[1]["failed"]) & set(local.clean[1]["passed"]):
            return finish("INCONCLUSIVE", "local_behavior_changed")
        return finish("OTHER_TEST_CAUGHT", "additional_assertion_failed")
    return finish("PARTIAL_LOSS" if tests else "PROJECT_LOSS", "original_assertion_repeated")


def expand(trial: Trial, mutant: Mutation, failed: list[str]) -> Fact:
    """An invalid project control may get one bounded, explicitly partial retry."""
    first = _check(trial, mutant, failed, ())
    attempts = [first]
    if first["reason"] in (
        "controls_failed",
        "local_inventory_missing_or_reordered",
        "no_additional_passing_case",
    ):
        index = Index(trial.files[1], trial.plan)
        ranked = index.rank(
            trial.files[0], mutant.line, failed, trial.clean[0].get("node_paths", {})
        )
        tests = trial.plan.tests
        for proposal in ranked[:3]:
            path = proposal["path"]
            if path in trial.files[0] and not path.startswith(("-", "@")) and "::" not in path:
                tests = extend(tests, path)
        if tests != trial.plan.tests:
            attempts.append(_check(trial, mutant, failed, tests))
    return {
        "status": attempts[-1]["status"],
        "attempts": attempts,
        "runs": sum(a["runs"] for a in attempts),
        "case_reports": sum(a["case_reports"] for a in attempts),
    }


def investigate(trial: Trial, result: Fact, mutants: list[Mutation]) -> None:
    used = 0
    counts: Counter[str] = Counter()
    for entry, m in zip(result["results"], mutants, strict=True):
        if entry["outcome"] != "loss" or result["status"] != "LOSS":
            continue
        if used >= trial.plan.project_limit:
            counts["NOT_RUN"] += 1
            continue
        detail = expand(trial, m, trial.old_failures[entry["id"]])
        entry["project"] = detail
        used += 1
        counts[detail["status"]] += 1
        for key in ("runs", "case_reports"):
            result[key] += detail[key]
    result["project"] = {
        "counts": dict(counts),
        "attempted": used,
        "limit": trial.plan.project_limit,
    }

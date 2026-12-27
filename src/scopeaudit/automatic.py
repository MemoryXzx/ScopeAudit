"""Budgeted replay of changes, using a read-only plan by default."""

from __future__ import annotations

import time
import warnings
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from . import __version__
from .ci import prepare_review
from .facts import Fact
from .gitio import InputError, root_path
from .history import History
from .model import timestamp
from .planner import Choice, Planner
from .prove import Plan, compare_mutants, snapshots, validate


@dataclass(frozen=True)
class Options:
    limit: int = 4
    timeout: float = 30
    operator: str = "default"
    plugins: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    search_limit: int = 0
    search_roots: tuple[str, ...] = ()
    search_order: str = "ranked"
    order: str = "ranked"
    depth: int = 2
    impact: bool | str = False
    audit: bool = False
    incremental: bool = False
    cache_dir: Path | None = None
    cache_tag: str = ""


def _history(root: Path, options: Options) -> History | None:
    if not options.incremental:
        return None
    from .store import StoreError, _folder

    try:
        directory = options.cache_dir or _folder(root, "mutation-v1", create=True)
        return History(directory, options.cache_tag)
    except (OSError, StoreError) as exc:
        raise InputError("Cannot open local mutation history") from exc


def _group(choices: list[Choice], options: Options, extra: tuple[str, ...]) -> list[Plan]:
    # Group only identical scopes. Unioning different scopes can conceal a
    # local loss when one of the tests is a compensating witness.
    grouped: dict[tuple[str, tuple[str, ...]], list[int]] = {}
    for candidate in choices:
        grouped.setdefault((candidate.target, tuple(sorted(candidate.selectors))), []).append(
            candidate.index
        )
    result = []
    for (target, tests), indices in grouped.items():
        plan = Plan(
            target,
            operator=options.operator,
            limit=len(indices),
            timeout=options.timeout,
            tests=tests,
            plugins=options.plugins,
            extra=extra,
            indices=tuple(indices),
            search_limit=options.search_limit,
            search_roots=options.search_roots,
            search_order=options.search_order,
        )
        validate(plan)
        result.append(plan)
    return result


def auto_prove(
    repo: Path,
    base: str,
    head: str = "HEAD",
    *,
    trust: bool = False,
    options: Options = Options(),
    lang: str | None = None,
) -> Fact:
    from dataclasses import replace

    if options.order not in ("ranked", "path") or not 0 <= options.depth <= 2:
        raise InputError("Use ranked/path order and zero to two extra call hops")
    if (
        not 1 <= options.limit <= 32
        or not 0.1 <= options.timeout <= 3600
        or not 0 <= options.search_limit <= 24
    ):
        raise InputError("Invalid mutation, search or timeout budget")
    if options.impact == "direct" and not options.audit:
        raise InputError("Direct selection requires --audit-full")
    if options.audit and not (options.impact or options.incremental):
        raise InputError("--audit-full requires --impact or --incremental")
    if not options.incremental and (options.cache_dir or options.cache_tag):
        raise InputError("Cache options require --incremental")
    root = root_path(repo)
    start = time.perf_counter()
    review = prepare_review(root, base, head, merge=False, extra=options.extra, lang=lang)
    if review["status"] == "PARTIAL":
        raise InputError(
            "Static scan incomplete. Resolve unavailable or invalid test files before replay."
        )
    extra = tuple(dict.fromkeys((*review["policy"]["test_roots"], *options.extra)))
    pair = snapshots(root, review["base"], review["head"], extra)
    signals = [
        s
        for s in review["signals"]
        if not s.get("origin_view") and s["severity"] in ("high", "review")
    ]
    planner = Planner(pair, extra, options.operator, options.depth)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        chosen = planner.select(signals, options.limit, options.order)
    plans = _group(chosen, options, extra)
    covered = {k for c in chosen for k in c.evidence}
    unplanned = [
        {"id": s["id"], "path": s["path"], "test": s["test"], "rule": s["rule"]}
        for s in signals
        if s["id"] not in covered
    ]
    schedule: Fact = {
        "selected": [c.summary() for c in chosen],
        "order": options.order,
        "depth": options.depth,
        "budget": options.limit,
        "search_budget": options.search_limit,
        "candidate_count": len(planner.choices),
        "modules_read": len(planner.units),
        "truncated": planner.truncated,
        "unreadable": sorted(planner.failures),
        "unresolved": planner.unresolved,
        "unplanned": unplanned,
        "group_count": len(plans),
        "planning_seconds": round(time.perf_counter() - start, 6),
    }
    report: Fact = {
        "command": "prove",
        "auto": schedule,
        "schema_version": 1,
        "plugin_version": __version__,
        "created_at": timestamp(),
        "run_id": uuid4().hex,
        "base": pair.base,
        "head": pair.head,
        "lang": review["lang"],
        "signals": signals,
        "status": "PLANNED" if plans else "INCONCLUSIVE",
        "mode": "plan",
        "reason": "awaiting_trust"
        if plans
        else ("no_eligible_signals" if not signals else "no_supported_target"),
        "runs": 0,
        "tested": 0,
        "case_reports": 0,
        "groups": [],
        "counts": {},
        "compensated": 0,
    }
    if not plans or not trust:
        return report
    try:
        import pytest  # noqa: F401
    except ImportError as exc:
        raise InputError(
            "Install pytest and the project's dependencies before --trust"
        ) from exc
    history = _history(root, options)
    remaining = options.search_limit
    counts: Counter[str] = Counter()
    for plan in plans:
        plan = replace(plan, search_limit=remaining)
        d = compare_mutants(
            pair.old,
            pair.new,
            plan,
            history=history,
            impact=options.impact,
            audit=options.audit,
        )
        d.update(target=plan.target, selector=list(plan.tests), indices=list(plan.indices))
        report["groups"].append(d)
        counts.update(d["counts"])
        search = d.get("search", {})
        audit = d.get("audit", {})
        remaining -= search.get("attempted", 0)
        report["compensated"] += search.get("confirmed", 0)
        report["tested"] += d["tested"]
        report["runs"] += d["runs"] + search.get("runs", 0) + audit.get("full_runs", 0)
        report["case_reports"] += (
            d["case_reports"]
            + search.get("case_reports", 0)
            + audit.get("full_case_reports", 0)
        )
    states = {g["status"] for g in report["groups"]}
    if "LOSS" in states:
        status, reason = "LOSS", "repeatable_counterexample"
    elif "INCONCLUSIVE" in states or planner.truncated or unplanned or planner.failures:
        status, reason = "INCONCLUSIVE", "incomplete_evidence"
    else:
        status, reason = "NO_LOSS_OBSERVED", "sample_only"
    report.update(
        status=status,
        reason=reason,
        mode="replay",
        counts=dict(counts),
        elapsed_s=round(time.perf_counter() - start, 5),
        search_attempts=options.search_limit - remaining,
    )
    return report

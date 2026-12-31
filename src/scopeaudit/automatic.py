"""Budgeted replay of changes, using a read-only plan by default."""

from __future__ import annotations

import time
import warnings
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from . import __version__, runtime
from .ci import prepare_review
from .facts import Fact
from .gitio import InputError, pinned_reads, root_path
from .history import History
from .model import timestamp
from .planner import Choice, Planner
from .prove import Plan, ReplayPair, compare_mutants, snapshots, validate
from .source_index import Preview, fixture_file, fixture_roots, preview


@dataclass(frozen=True)
class Options:
    stop_on_loss: bool = False
    trace: bool = False
    parallel: bool = False
    python_only: bool = False
    fixtures: tuple[str, ...] = ()
    limit: int = 4
    timeout: float = 30
    operator: str = "default"
    plugins: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    search_limit: int = 0
    search_roots: tuple[str, ...] = ()
    search_order: str = "ranked"
    order: str = "adaptive"
    depth: int = 2
    impact: bool | str = False
    audit: bool = False
    incremental: bool = False
    cache_dir: Path | None = None
    cache_tag: str = ""
    static_slots: int | None = None
    project_limit: int = 0
    replay_profile: str = "auto"
    import_roots: tuple[str, ...] = ()
    project_order: str = "adaptive"
    launcher: str = "auto"
    total_timeout: float = runtime.DEFAULT_TOTAL
    operator_guard: str = "auto"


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
    groups: list[list[Choice]] = []
    for c in choices:
        if (
            not groups
            or groups[-1][0].target != c.target
            or groups[-1][0].selectors != c.selectors
        ):
            groups.append([])
        groups[-1].append(c)
    result = []
    for items in groups:
        target = items[0].target
        tests = tuple(sorted(items[0].selectors))
        explicit = items[0].edit if len(items) == 1 else None
        batch = (
            tuple(c.edit if c.edit else c.index for c in items)
            if len(items) > 1 and any(c.edit for c in items)
            else ()
        )
        indices = () if explicit or batch else tuple(c.index for c in items)
        plan = Plan(
            target,
            operator=options.operator,
            limit=len(items),
            edit=explicit,
            batch=batch,
            timeout=options.timeout,
            total_timeout=options.total_timeout,
            operator_guard=options.operator_guard,
            tests=tests,
            plugins=options.plugins,
            extra=extra,
            indices=tuple(indices),
            stop_on_loss=options.stop_on_loss,
            parallel=options.parallel,
            project_limit=options.project_limit,
            project_order=options.project_order,
            replay_profile=options.replay_profile,
            import_roots=options.import_roots,
            search_limit=options.search_limit,
            search_roots=options.search_roots,
            search_order=options.search_order,
        )
        validate(plan)
        result.append(plan)
    return result


@pinned_reads
def auto_prove(
    repo: Path,
    base: str,
    head: str = "HEAD",
    *,
    trust: bool = False,
    options: Options = Options(),
    lang: str | None = None,
    merge: bool = False,
) -> Fact:
    check_options(options)
    root = root_path(repo)
    start = time.perf_counter()
    review = prepare_review(
        root, base, head, merge=merge, extra=options.extra, lang=lang, planning=True
    )
    if review["status"] == "PARTIAL":
        raise InputError(
            "Static scan incomplete. Resolve unavailable or invalid test files before replay."
        )
    extra = tuple(dict.fromkeys((*review["policy"]["test_roots"], *options.extra)))
    if options.fixtures and not options.python_only:
        raise InputError("--fixture-root requires --python-only for Git replay")
    roots = fixture_roots(options.fixtures, extra)
    pair: ReplayPair | Preview
    if not trust:
        pair = preview(
            root,
            review["base"],
            review["head"],
            extra,
            python_only=options.python_only,
            fixtures=roots,
        )
    else:
        pair = snapshots(
            root,
            review["base"],
            review["head"],
            extra,
            python_only=options.python_only,
            fixtures=roots,
        )
    result = verify_pair(root, review, pair, extra, options, trust, start)
    result["auto"]["source_scope"] = (
        "python_and_selected_data" if options.python_only else "repository"
    )
    result["auto"]["fixture_roots"] = list(roots)
    if isinstance(pair, ReplayPair):
        from .gitio import CONFIGS, test_path

        result["auto"]["test_data_changes"] = sum(
            not p.endswith(".py")
            and p not in CONFIGS
            and test_path(p, extra)
            and pair.old.get(p) != pair.new.get(p)
            for p in pair.old.keys() | pair.new.keys()
        )
    return result


def check_options(options: Options) -> None:
    from .launcher import Session

    Session(options.launcher, options.parallel)
    runtime.validate(options.total_timeout, options.operator_guard)
    from .replay_profile import validate as check_runner

    check_runner(options.replay_profile, options.import_roots)
    if options.project_order not in ("adaptive", "ranked"):
        raise InputError("Invalid project verification order")
    if options.order not in ("adaptive", "ranked", "path") or not 0 <= options.depth <= 5:
        raise InputError("Use adaptive/ranked/path order and zero to five extra call hops")
    if (
        not 1 <= options.limit <= 32
        or not 0.1 <= options.timeout <= 3600
        or not 0 <= options.search_limit <= 24
        or type(options.project_limit) is not int
        or not 0 <= options.project_limit <= 8
    ):
        raise InputError("Invalid mutation, search or timeout budget")
    if options.static_slots is not None and (
        not options.trace
        or type(options.static_slots) is not int
        or not 0 <= options.static_slots <= options.limit
    ):
        raise InputError(
            "Use --static-slots with --trace and a value between 0 and the mutation budget"
        )
    if options.trace and options.order != "adaptive":
        raise InputError("Use adaptive ordering with --trace")
    if options.impact == "direct" and not options.audit:
        raise InputError("Direct selection requires --audit-full")
    if options.audit and not (options.impact or options.incremental):
        raise InputError("--audit-full requires --impact or --incremental")
    if not options.incremental and (options.cache_dir or options.cache_tag):
        raise InputError("Cache options require --incremental")


def guard_prove(
    repo: Path,
    name: str,
    *,
    trust: bool = False,
    options: Options = Options(),
    lang: str | None = None,
    expect_plan: str | None = None,
) -> Fact:
    """Overlay saved tests on the current in-memory Python snapshot, without commits."""
    import hashlib

    from . import guard, issues
    from .gitio import CONFIGS, test_path

    start = time.perf_counter()
    check_options(options)
    root = root_path(repo)
    record, before = guard._load(guard._location(root, name, False), root, name)
    source: dict[str, bytes] = {}
    after: dict[str, bytes] = {}
    review, _ = guard.review_session(
        root, record, before, lang, "review", source=source, after_view=after
    )
    extra = tuple(review["policy"]["test_roots"])
    if review["status"] == "PARTIAL":
        raise InputError("Incomplete guard scan. Fix invalid or missing files first.")
    if review["policy_files_changed"] or any(
        before.get(path) != after.get(path) for path in CONFIGS
    ):
        raise InputError(
            "Guard policy or test configuration changed. Resolve before local replay."
        )

    roots = fixture_roots(record.get("fixtures", []), extra)

    def suite(files: dict[str, bytes]) -> dict[str, bytes]:
        return {
            path: data
            for path, data in files.items()
            if path in CONFIGS
            or path.endswith(".py")
            and test_path(path, extra)
            or fixture_file(path, roots)
        }

    left, right = suite(before), suite(after)
    if not all(any(path.endswith(".py") for path in version) for version in (left, right)):
        raise InputError("Guard replay requires tests in both versions.")
    pair = ReplayPair(
        review["base"],
        review["head"],
        {**source, **left},
        {**source, **right},
        len(review["files"]),
        set(review["guard"]["changed_products"]),
    )

    # Hash every materialized file, including conftest and the saved tests.
    def fingerprint(group: dict[str, bytes]) -> dict[str, str]:
        return {p: hashlib.sha256(v).hexdigest() for p, v in group.items()}

    ident = issues.digest(
        [
            __version__,
            record["checksum"],
            fingerprint(source),
            fingerprint(right),
            options.limit,
            options.operator,
            options.depth,
            options.order,
            options.search_limit,
            options.project_limit,
            options.project_order,
            options.import_roots,
            options.replay_profile,
            options.launcher,
            options.stop_on_loss,
            options.trace,
            options.static_slots,
            options.parallel,
            options.timeout,
            options.total_timeout,
            options.operator_guard,
            options.plugins,
            options.search_roots,
            options.search_order,
        ]
    )
    if expect_plan is not None and expect_plan != ident:
        raise InputError(
            "The guard plan changed. Review the current files and regenerate the plan."
        )
    result = verify_pair(root, review, pair, extra, options, trust, start)
    result["guard"] = {
        **review["guard"],
        "scope": "python_and_selected_data" if roots else "python_and_root_test_config",
        "fixture_roots": list(roots),
        "fixture_count": sum(fixture_file(p, roots) for p in right),
        "plan_id": ident,
    }
    return result


def verify_pair(
    root: Path,
    review: Fact,
    pair: ReplayPair | Preview,
    extra: tuple[str, ...],
    options: Options,
    trust: bool,
    start: float,
) -> Fact:
    from .launcher import Session, active

    if not trust:
        return _verify_pair(root, review, pair, extra, options, trust, start)
    with runtime.scope(options.total_timeout, options.operator_guard) as budget:
        session = Session(options.launcher, options.parallel)
        token = active.set(session)
        try:
            result = _verify_pair(root, review, pair, extra, options, trust, start)
            result["auto"]["launcher"] = session.report()
        finally:
            active.reset(token)
            session.close(force=budget.exhausted)
        budget.finalize(result)
        return result


def _verify_pair(
    root: Path,
    review: Fact,
    pair: ReplayPair | Preview,
    extra: tuple[str, ...],
    options: Options,
    trust: bool,
    start: float,
) -> Fact:
    from dataclasses import replace

    signals = [
        s
        for s in review["signals"]
        if not s.get("origin_view")
        and s.get("category") != "integrity"
        and s["severity"] in ("high", "review")
    ]
    from . import replay_profile

    profile: Fact = {"requested": options.replay_profile, "effective": "preview", "removed": []}
    if trust and isinstance(pair, ReplayPair):
        profile = replay_profile.pair(
            pair.old, pair.new, options.replay_profile, options.plugins
        )
        if profile["effective"] == "native":
            options = replace(options, replay_profile="native")
    planner = Planner(pair, extra, options.operator, options.depth)
    planner.static_slots = options.static_slots
    trace: Fact = {"runs": 0, "case_reports": 0, "state": "requires_trust"}
    if trust:
        try:
            import pytest  # noqa: F401
        except ImportError as exc:
            raise InputError(
                "Install pytest and the project's dependencies before --trust"
            ) from exc
    if options.trace and trust and isinstance(pair, ReplayPair):
        from .discovery import discover

        with runtime.phase("discovery"):
            trace = discover(planner, pair, signals, options)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        chosen = (
            [] if runtime.expired() else planner.select(signals, options.limit, options.order)
        )
    if options.trace:
        trace["filtered_pairs"] = planner.unreached
    plans = _group(chosen, options, extra)
    covered = {k for c in chosen for k in c.evidence}
    unplanned = [
        {"id": s["id"], "path": s["path"], "test": s["test"], "rule": s["rule"]}
        for s in signals
        if s["id"] not in covered
    ]
    schedule: Fact = {
        **(pair.details() if isinstance(pair, Preview) else {}),
        "selected": [c.summary() for c in chosen],
        "order": options.order,
        "depth": options.depth,
        "budget": options.limit,
        "total_timeout": options.total_timeout,
        "operator_guard": options.operator_guard,
        "parallel": options.parallel,
        "trace": trace if options.trace else None,
        "static_retention": planner.retention or None,
        "search_budget": options.search_limit,
        "project_budget": options.project_limit,
        "fault_ranking": "evidence_diversity"
        if planner.use_portfolio and planner.traces and options.order == "adaptive"
        else options.order,
        "project_order": options.project_order,
        "replay_profile": replay_profile.public(profile),
        "import_roots": list(options.import_roots),
        "stop_on_loss": options.stop_on_loss,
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
        "experimental": True,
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
        "runs": trace["runs"],
        "tested": 0,
        "case_reports": trace["case_reports"],
        "groups": [],
        "counts": {},
        "compensated": 0,
    }
    if trust and not plans and trace["runs"]:
        report.update(mode="discovery", reason=trace["state"])
    if not plans or not trust:
        return report
    if not isinstance(pair, ReplayPair):
        raise InputError("A static preview is not an executable snapshot")
    history = _history(root, options)
    remaining = options.search_limit
    from .expansion import Agenda

    agenda = (
        Agenda(options.project_limit, options.project_order) if options.project_limit else None
    )
    counts: Counter[str] = Counter()
    report["skipped_after_loss"] = 0
    for group_index, plan in enumerate(plans):
        if runtime.expired():
            break
        plan = replace(plan, search_limit=remaining)
        d = compare_mutants(
            pair.old,
            pair.new,
            plan,
            history=history,
            impact=options.impact,
            audit=options.audit,
            **({"agenda": agenda} if agenda else {}),
        )
        d.update(target=plan.target, selector=list(plan.tests), indices=list(plan.indices))
        if plan.batch:
            d["batch"] = [
                {"site": b["site"], "operator": b["operator"]}
                if isinstance(b, dict)
                else {"index": b}
                for b in plan.batch
            ]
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
        if options.stop_on_loss and d["status"] == "LOSS":
            report["skipped_after_loss"] = d.get("skipped_after_loss", 0) + sum(
                group.limit for group in plans[group_index + 1 :]
            )
            break
    expanded: Fact = {}
    if agenda is not None:
        expanded = agenda.run()
        report["project"] = expanded
        report["runs"] += expanded["runs"]
        report["case_reports"] += expanded["case_reports"]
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
        unfinished=len(chosen) - report["tested"],
        interrupted=sum(g.get("interrupted", 0) for g in report["groups"]),
        search_attempts=options.search_limit - remaining,
        project_counts=expanded.get("counts", {}),
    )
    return report

"""Command-line entry points independent of pytest's own argument parser."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from uuid import uuid4

from . import __version__, issues, project
from .catalog import LANGUAGES
from .ci import gate, prepare_review, report_files, scan
from .evaluate import evaluate, html_score, terminal_score
from .facts import Fact
from .gitio import InputError, relative, root_path
from .model import timestamp
from .mutations import OPERATORS
from .review_report import html_report, terminal
from .static import RULES, rule_text


def target(arg: str) -> tuple[str, tuple[int, int] | None]:
    path, sep, location = arg.partition(":")
    relative(path)
    if not sep:
        return path, None
    m = re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?", location)
    if not m:
        raise InputError(
            "Use FILE.py, FILE.py:LINE or FILE.py:START-END, relative to the Git root"
        )
    return path, (int(m[1]), int(m[2] or m[1]))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="scopeaudit",
        description="Git test review and paired mutation experiments",
        allow_abbrev=False,
    )
    p.add_argument("--version", action="version", version="ScopeAudit " + __version__)
    sub = p.add_subparsers(dest="command", required=True)
    from . import agent

    agent.add(sub)
    from . import selection

    selection.add(sub)
    diff = sub.add_parser(
        "diff", help="read-only Git + AST comparison, never executes tests", allow_abbrev=False
    )
    proof = sub.add_parser(
        "prove",
        help="experimental paired verification of trusted tests",
        description="Experimental verification of test changes. With --auto, preview a plan first. Only --trust executes project code.",
        allow_abbrev=False,
    )
    score = sub.add_parser(
        "evaluate",
        help="score detectors on labeled test pairs; does not run user code",
        allow_abbrev=False,
    )
    score.add_argument(
        "--dataset", type=Path, help="local format 1 labeled examples (default built-in)"
    )
    score.add_argument(
        "--predictions", type=Path, help="JSON mapping from case id to external boolean verdict"
    )
    score.add_argument(
        "--export-inputs", type=Path, help="write label-free cases to a new file"
    )
    setup = sub.add_parser("init", help="create a starter scopeaudit.toml", allow_abbrev=False)
    config = sub.add_parser(
        "config", help="validate and show the effective static policy", allow_abbrev=False
    )
    baseline = sub.add_parser(
        "baseline", help="record known static issues for snapshot or diff", allow_abbrev=False
    )
    baseline.add_argument("action", choices=("create", "check"))
    baseline.add_argument("--head")
    baseline.add_argument(
        "--base", help="explicit old revision selects a diff baseline; otherwise use snapshot"
    )
    baseline.add_argument(
        "--force", action="store_true", help="replace a valid existing baseline after review"
    )
    for cmd in (setup, config, baseline):
        cmd.add_argument("--repo", type=Path, default=Path.cwd())
        cmd.add_argument("--json", action="store_true")
    for cmd in (diff, proof):
        cmd.add_argument(
            "--repo", type=Path, default=Path.cwd(), help="directory in a local Git checkout"
        )
        cmd.add_argument(
            "--base",
            default="HEAD" if cmd is diff else None,
            required=cmd is proof,
            help="old commit or tag",
        )
        cmd.add_argument(
            "--test-root",
            action="append",
            default=[],
            help="additional repo-relative test directory (repeatable)",
        )
    for cmd in (diff, proof, score):
        cmd.add_argument(
            "--out",
            type=Path,
            help="write a JSON and a standalone HTML report in this directory",
        )
        cmd.add_argument(
            "--json", action="store_true", help="print JSON instead of the short summary"
        )
    diff.add_argument(
        "--no-config", action="store_true", help="ignore project settings and issue baseline"
    )
    diff.add_argument(
        "--no-baseline", action="store_true", help="display accepted findings too"
    )
    diff.add_argument(
        "--fail-on",
        choices=project.POLICIES,
        help="gate on new issues only, overriding project fail_on",
    )
    diff.add_argument(
        "--witness",
        action="store_true",
        help="try a bounded single-subject counterexample search",
    )
    diff.add_argument(
        "--snapshot",
        action="store_true",
        help="inspect a single commit for ineffective checks, without a base diff",
    )
    diff.add_argument(
        "--fail-on-directional",
        action="store_true",
        help="enable predicate analysis and exit 1 on directional review priority",
    )
    diff.add_argument(
        "--file",
        help="focus on one repository-relative Python test file; excludes cross-file moves",
    )
    g = diff.add_mutually_exclusive_group()
    g.add_argument(
        "--head", help="new commit (default: working tree including nonignored untracked tests)"
    )
    g.add_argument("--staged", action="store_true", help="compare the index only")
    diff.add_argument(
        "--fail-on-high", action="store_true", help="exit 1 on high-priority static findings"
    )
    proof.add_argument(
        "--head", default="HEAD", help="new commit (default HEAD; never reads dirty files)"
    )
    proof.add_argument(
        "--merge-base",
        action="store_true",
        help="--auto only. Keep base policy, compare against the common ancestor",
    )
    auto = proof.add_mutually_exclusive_group()
    auto.add_argument(
        "--auto",
        action="store_true",
        help="experimental automatic verification. Infer targets and tests from committed edits. Preview only unless --trust is supplied",
    )
    proof.add_argument(
        "--auto-order",
        choices=("adaptive", "ranked", "path"),
        help="automatic order: adaptive (default), initial ranked heuristic or path",
    )
    proof.add_argument(
        "--auto-depth",
        type=int,
        choices=(0, 1, 2, 3, 4, 5),
        help="additional call hops for --auto (default 2)",
    )
    auto.add_argument(
        "--target",
        help="product file, optionally with line(s), e.g. src/fee.py:15-20",
    )
    proof.add_argument(
        "--select",
        action="append",
        default=[],
        help="optional pytest file, directory or nodeid to run on BOTH sides",
    )
    proof.add_argument(
        "--plugin",
        action="append",
        default=[],
        help="load a specific trusted pytest plugin module; autoload is off",
    )
    proof.add_argument(
        "--launcher",
        choices=("auto", "fresh", "fork"),
        help="Automatic verification. Linux uses isolated fork children by default for sequential pairs. Use fresh for a new interpreter each run.",
    )
    proof.add_argument(
        "--replay-profile",
        choices=("auto", "native"),
        help="Auto isolates recognized reporting flags when plugins are off. Native keeps pytest addopts.",
    )
    proof.add_argument(
        "--import-root", action="append", help="Repeatable snapshot-relative Python import path"
    )
    proof.add_argument(
        "--project-order",
        choices=("adaptive", "ranked"),
        help="Expansion policy for --project-limit",
    )
    proof.add_argument(
        "--project-limit",
        type=int,
        choices=range(1, 9),
        help="Experimental. Recheck this many local losses using snapshot-wide pytest discovery, then a labeled subset if unavailable.",
    )
    proof.add_argument(
        "--compensate",
        action="store_true",
        help="look for a repeatable independent witness outside --select after a confirmed loss",
    )
    proof.add_argument(
        "--search-limit",
        type=int,
        help="maximum additional candidate modules across all losses, default 3, maximum 24",
    )
    proof.add_argument(
        "--search-root",
        action="append",
        help="limit candidate paths to these repository directories or files",
    )
    proof.add_argument(
        "--search-order",
        choices=("ranked", "path"),
        help="rank candidates or use alphabetical order for a control",
    )
    proof.add_argument("--operator", choices=("default", *OPERATORS), default="default")
    proof.add_argument("--edit", type=Path, help="explicit trusted, source-pinned JSON fault")
    proof.add_argument("--sites", help="comma-separated source lines to test in one shared run")
    proof.add_argument(
        "--timeout", type=float, default=30.0, help="seconds per pytest subprocess (default 30)"
    )
    proof.add_argument("--max-mutants", type=int, default=4, help="1..32 (default 4)")
    proof.add_argument(
        "--incremental",
        action="store_true",
        help="reuse matching single-suite results; always rerun clean controls",
    )
    proof.add_argument(
        "--cache-dir",
        type=Path,
        help="trusted local directory (default .scopeaudit/mutation-v1)",
    )
    proof.add_argument(
        "--cache-tag", default="", help="additional cache namespace, e.g. dataset revision"
    )
    proof.add_argument(
        "--impact",
        nargs="?",
        const="prefix",
        choices=("prefix", "direct", "graph", "graph-auto", "adaptive"),
        default=False,
        help="prefix (default), direct (requires audit), graph, graph-auto, or cost-aware adaptive batching",
    )
    proof.add_argument(
        "--audit-full",
        action="store_true",
        help="add a full cache-free replay and compare all outcome labels",
    )
    proof.add_argument(
        "--trust",
        action="store_true",
        help="required: both revisions may execute code with your account privileges",
    )
    pr = sub.add_parser(
        "pr",
        help="review committed changes using the base branch policy, like the Action",
        allow_abbrev=False,
    )
    pr.add_argument("--repo", type=Path, default=Path.cwd())
    pr.add_argument("--base", required=True, help="trusted base revision, e.g. origin/main")
    pr.add_argument("--head", default="HEAD", help="committed revision to inspect")
    pr.add_argument(
        "--exact-base",
        action="store_true",
        help="compare directly instead of finding the merge base",
    )
    pr.add_argument(
        "--repository", default="", help="optional OWNER/REPO for clickable GitHub links"
    )
    pr.add_argument("--test-root", action="append", default=[])
    pr.add_argument("--fail-on", choices=project.POLICIES)
    demo = sub.add_parser(
        "demo",
        help="generate a self-contained sample PR in a temporary repository",
        allow_abbrev=False,
    )
    rules = sub.add_parser(
        "rules", help="list review rules or explain one rule ID", allow_abbrev=False
    )
    rules.add_argument("rule", nargs="?", choices=sorted([*RULES, "wider_predicate"]))
    for arg in (rules, pr, demo):
        arg.add_argument("--json", action="store_true")
    for arg in (pr, demo):
        arg.add_argument(
            "--out",
            type=Path,
            default=Path(".scopeaudit/demo-pr") if arg is demo else None,
            help="new report folder for HTML, JSON, Markdown and SARIF",
        )
    doctor = sub.add_parser(
        "doctor",
        help="diagnose this Git checkout and policy without executing tests",
        allow_abbrev=False,
    )
    guard = sub.add_parser(
        "guard",
        help="protect the saved workspace across AI or manual edits",
        description="Protect saved tests across edits. The prove action is experimental and previews a plan without --trust.",
        allow_abbrev=False,
    )
    for replay_command in (guard, proof):
        replay_command.add_argument(
            "--total-timeout",
            type=float,
            help="Wall budget in seconds across discovery, replay and expansion (default 300)",
        )
        replay_command.add_argument(
            "--operator-guard",
            choices=("auto", "off"),
            help="Limit slow injected faults relative to clean controls (default auto)",
        )
    doctor.add_argument(
        "--replay",
        action="store_true",
        help="Read-only pytest configuration, imports and dependency inventory",
    )
    doctor.add_argument("--head", help="Git revision for --replay, defaults to working tree")
    doctor.add_argument(
        "--import-root", action="append", help="Check an extra project directory"
    )
    doctor.add_argument(
        "--plugin",
        action="append",
        help="Check an explicit pytest plugin module without importing it",
    )
    doctor.add_argument("--replay-profile", choices=("auto", "native"))
    for cmd in (doctor, guard):
        cmd.add_argument("--repo", type=Path, default=Path.cwd())
        cmd.add_argument("--json", action="store_true")
    guard.add_argument("action", choices=("start", "status", "check", "prove", "clear"))
    guard.add_argument(
        "--name", default="default", help="independent session name for this Git worktree"
    )
    guard.add_argument(
        "--out", type=Path, help="report directory for guard check or guard prove"
    )
    guard.add_argument(
        "--test-root",
        action="append",
        default=[],
        help="extra protected test directory at start",
    )
    guard.add_argument(
        "--fail-on", choices=project.POLICIES, help="guard check policy (default review)"
    )
    proof.add_argument(
        "--python-only",
        action="store_true",
        help="--auto only. Opt into a restricted Python and selected fixture snapshot",
    )
    for command in (guard, proof):
        command.add_argument(
            "--trace",
            action="store_true",
            help="compare earlier and later paths, including removed checks (requires --trust to execute)",
        )
        command.add_argument(
            "--static-slots",
            type=int,
            help="reserve eligible preview choices in the traced budget (default one of four, 0 to disable)",
        )
        command.add_argument(
            "--parallel",
            action="store_true",
            help="run pairs of isolated tests concurrently (independent suites only)",
        )
        command.add_argument(
            "--fixture-root",
            action="append",
            default=[],
            help="include declared test data in guard start or prove --auto --python-only",
        )
        command.add_argument(
            "--stop-on-loss",
            action="store_true",
            help="automatic replay only. Stop at the first repeatable local loss",
        )
    guard.add_argument(
        "--trust",
        action="store_true",
        help="experimental guard prove only. Run trusted Python snapshots outside a sandbox",
    )
    guard.add_argument("--max-mutants", type=int, help="guard prove global budget (1..32)")
    guard.add_argument("--timeout", type=float, help="guard prove per-process timeout")
    guard.add_argument(
        "--launcher",
        choices=("auto", "fresh", "fork"),
        help="Automatic verification. Linux uses isolated fork children by default for sequential pairs. Use fresh for a new interpreter each run.",
    )
    guard.add_argument(
        "--replay-profile",
        choices=("auto", "native"),
        help="Auto isolates recognized reporting flags when plugins are off. Native keeps pytest addopts.",
    )
    guard.add_argument(
        "--import-root", action="append", help="Repeatable snapshot-relative Python import path"
    )
    guard.add_argument(
        "--project-order",
        choices=("adaptive", "ranked"),
        help="Expansion policy for --project-limit",
    )
    guard.add_argument(
        "--project-limit",
        type=int,
        choices=range(1, 9),
        help="Experimental. Recheck this many local losses using snapshot-wide pytest discovery, then a labeled subset if unavailable.",
    )
    guard.add_argument(
        "--compensate",
        action="store_true",
        help="search for other tests during trusted guard replay",
    )
    guard.add_argument(
        "--search-limit", type=int, help="guard prove compensation budget (1..24)"
    )
    guard.add_argument(
        "--expect-plan", help="refuse replay if the workspace or plan budget has changed"
    )
    p.add_argument("--lang", choices=LANGUAGES, help="review language (default en)")
    for arg in (setup, config, baseline, pr, demo, diff, rules, proof, score, guard, doctor):
        arg.add_argument(
            "--lang",
            choices=LANGUAGES,
            default=argparse.SUPPRESS,
            help="language for this report, en or zh",
        )
    return p


def execute(args: argparse.Namespace) -> tuple[Fact, int]:
    extra = tuple(relative(x.rstrip("/")) for x in getattr(args, "test_root", []))
    if args.command == "guard":
        from .guard import session

        if args.fixture_root and args.action != "start":
            raise InputError("Declare fixture roots at guard start")
        if args.action == "prove":
            from .automatic import Options, guard_prove

            if args.fail_on or extra:
                raise InputError("Use --test-root at start and --fail-on at check")
            if args.project_order and not args.project_limit:
                raise InputError("--project-order requires --project-limit")
            if args.search_limit is not None and (not args.compensate or args.search_limit < 1):
                raise InputError("--search-limit needs --compensate and a positive budget")
            opts = Options(
                stop_on_loss=args.stop_on_loss,
                trace=args.trace,
                static_slots=args.static_slots,
                parallel=args.parallel,
                launcher=args.launcher or "auto",
                limit=args.max_mutants if args.max_mutants is not None else 4,
                timeout=30 if args.timeout is None else args.timeout,
                project_limit=args.project_limit or 0,
                total_timeout=300.0 if args.total_timeout is None else args.total_timeout,
                operator_guard=args.operator_guard or "auto",
                project_order=args.project_order or "adaptive",
                replay_profile=args.replay_profile or "auto",
                import_roots=tuple(args.import_root or ()),
                search_limit=(args.search_limit or 3) if args.compensate else 0,
            )
            result = guard_prove(
                args.repo,
                args.name,
                trust=args.trust,
                options=opts,
                lang=args.lang,
                expect_plan=args.expect_plan,
            )
            return result, {"PLANNED": 0, "LOSS": 1, "NO_LOSS_OBSERVED": 0, "INCONCLUSIVE": 2}[
                result["status"]
            ]
        if (
            args.trust
            or args.stop_on_loss
            or args.trace
            or args.static_slots is not None
            or args.launcher
            or args.parallel
            or args.expect_plan is not None
            or args.project_order
            or args.import_root
            or args.replay_profile
            or args.project_limit
            or args.compensate
            or args.search_limit is not None
            or args.max_mutants is not None
            or args.timeout is not None
            or args.total_timeout is not None
            or args.operator_guard is not None
        ):
            raise InputError("Trusted execution and replay options apply only to guard prove")
        if args.action != "check" and (args.out or args.fail_on):
            raise InputError("Only guard check accepts --out and --fail-on")
        return session(
            args.repo,
            args.action,
            name=args.name,
            extras=extra,
            fixtures=tuple(args.fixture_root),
            lang=args.lang,
            fail_on=args.fail_on or "review",
        )
    if args.command == "doctor":
        from .doctor import diagnose

        if not args.replay and (
            args.head or args.plugin or args.import_root or args.replay_profile
        ):
            raise InputError("Use doctor --replay for replay-specific options")
        return diagnose(
            args.repo,
            args.lang,
            replay=args.replay,
            head=args.head,
            paths=tuple(args.import_root or ()),
            plugins=tuple(args.plugin or ()),
            mode=args.replay_profile or "auto",
        )
    if args.command == "rules":
        names = [args.rule] if args.rule else sorted([*RULES, "wider_predicate"])
        rows = []
        for rid in names:
            severity, title, advice = rule_text(rid, args.lang or "en")
            rows.append({"rule": rid, "severity": severity, "title": title, "advice": advice})
        return {"rules": rows, "lang": args.lang or "en"}, 0
    if args.command == "demo":
        from .demo import run

        return run(args.lang), 0
    if args.command == "pr":
        if args.repository and not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repository):
            raise InputError("--repository must be OWNER/REPO")
        d = prepare_review(
            args.repo,
            args.base,
            args.head,
            merge=not args.exact_base,
            lang=args.lang,
            extra=extra,
            policy_override=args.fail_on,
            repository=args.repository,
        )
        return d, int(d["gate"]["code"])
    if args.command in {"init", "config", "baseline"}:
        repo = root_path(args.repo)
        if args.command == "init":
            project.init(repo)
            return {"status": "CREATED", "path": project.CONFIG}, 0
        files = project.read_policy(repo)
        cfg = project.settings(files)
        if args.command == "config":
            if cfg.baseline != "off":
                if project.BASELINE in files:
                    issues.decode(files[project.BASELINE])
                elif cfg.baseline == "required":
                    raise InputError("Required issue baseline is missing")
            return {
                "status": "OK",
                "settings": cfg.detail(),
                "baseline_present": project.BASELINE in files,
            }, 0
        create = args.action == "create"
        if args.force and not create:
            raise InputError("--force is only valid for baseline create")
        if not create and (project.BASELINE not in files or cfg.baseline == "off"):
            raise InputError("Enable and create an issue baseline before checking")
        d = scan(
            repo,
            args.base or "HEAD",
            args.head,
            snapshot=args.base is None,
            no_baseline=create,
            lang=args.lang,
        )
        if create:
            return issues.save(repo, d, args.force), 0
        if d["baseline"]["state"] != "active":
            raise InputError("Baseline mode mismatch. Use --base for diff baselines.")
        return d, gate(d, "review")
    if args.command == "evaluate":
        data = evaluate(args.dataset, args.predictions, args.export_inputs)
        rc = 0
    elif args.command == "diff":
        if sum(map(bool, (args.fail_on_high, args.fail_on_directional, args.fail_on))) > 1:
            raise InputError("Choose a single fail-on policy")
        if args.snapshot and (args.witness or args.fail_on_directional):
            raise InputError("Snapshot scans a commit. Use --head only.")
        data = scan(
            args.repo,
            args.base,
            args.head,
            staged=args.staged,
            extra=extra,
            witness=args.witness or args.fail_on_directional,
            snapshot=args.snapshot,
            focus=args.file,
            lang=args.lang,
            no_config=args.no_config,
            no_baseline=args.no_baseline,
        )
        policy = (
            "high"
            if args.fail_on_high
            else "directional"
            if args.fail_on_directional
            else args.fail_on or data["policy"]["fail_on"]
        )
        rc = gate(data, policy)
        data["gate"] = {"policy": policy, "code": rc}
    else:
        from .edits import read_edit
        from .prove import Plan, prove

        if args.project_order and not args.project_limit:
            raise InputError("--project-order requires --project-limit")
        if not args.compensate and (
            args.search_limit is not None or args.search_root or args.search_order
        ):
            raise InputError("Search options require --compensate")
        if args.compensate and args.search_limit is not None and args.search_limit < 1:
            raise InputError("Specify a positive module budget")
        if args.auto:
            from .automatic import Options, auto_prove

            if args.select or args.edit or args.sites:
                raise InputError("Use --target for manual selectors, sites or explicit edits")
            opts = Options(
                stop_on_loss=args.stop_on_loss,
                trace=args.trace,
                static_slots=args.static_slots,
                parallel=args.parallel,
                launcher=args.launcher or "auto",
                python_only=args.python_only,
                fixtures=tuple(args.fixture_root),
                limit=args.max_mutants,
                timeout=args.timeout,
                operator=args.operator,
                plugins=tuple(args.plugin),
                extra=extra,
                project_limit=args.project_limit or 0,
                total_timeout=300.0 if args.total_timeout is None else args.total_timeout,
                operator_guard=args.operator_guard or "auto",
                project_order=args.project_order or "adaptive",
                replay_profile=args.replay_profile or "auto",
                import_roots=tuple(args.import_root or ()),
                search_limit=(args.search_limit or 3) if args.compensate else 0,
                search_roots=tuple(relative(f.rstrip("/")) for f in args.search_root or []),
                search_order=args.search_order or "ranked",
                order=args.auto_order or "adaptive",
                depth=2 if args.auto_depth is None else args.auto_depth,
                impact=args.impact,
                audit=args.audit_full,
                incremental=args.incremental,
                cache_dir=args.cache_dir,
                cache_tag=args.cache_tag or "",
            )
            auto = auto_prove(
                args.repo,
                args.base,
                args.head,
                trust=args.trust,
                options=opts,
                lang=args.lang,
                merge=args.merge_base,
            )
            return auto, {"PLANNED": 0, "LOSS": 1, "NO_LOSS_OBSERVED": 0, "INCONCLUSIVE": 2}[
                auto["status"]
            ]
        if (
            not args.target
            or args.python_only
            or args.fixture_root
            or args.merge_base
            or args.auto_order
            or args.auto_depth is not None
            or args.stop_on_loss
            or args.trace
            or args.static_slots is not None
            or args.launcher
            or args.parallel
        ):
            raise InputError(
                "Specify --target or --auto. Only --auto accepts automatic planning options."
            )
        path, lines = target(args.target)
        plan = Plan(
            path,
            lines,
            args.operator,
            args.max_mutants,
            args.timeout,
            tuple(args.select),
            tuple(args.plugin),
            extra,
            sites=tuple(sorted({int(n) for n in args.sites.split(",")}))
            if args.sites is not None
            else (),
            edit=read_edit(args.edit) if args.edit else None,
            project_limit=args.project_limit or 0,
            total_timeout=300.0 if args.total_timeout is None else args.total_timeout,
            operator_guard=args.operator_guard or "auto",
            project_order=args.project_order or "adaptive",
            replay_profile=args.replay_profile or "auto",
            import_roots=tuple(args.import_root or ()),
            search_limit=(args.search_limit or 3) if args.compensate else 0,
            search_roots=tuple(relative(f.rstrip("/")) for f in (args.search_root or [])),
            search_order=args.search_order or "ranked",
        )
        data = prove(
            args.repo,
            args.base,
            args.head,
            plan,
            trust=args.trust,
            incremental=args.incremental,
            impact=args.impact,
            audit=args.audit_full,
            cache_dir=args.cache_dir,
            cache_tag=args.cache_tag,
        )
        if plan.edit is not None:
            data["operator"] = plan.edit.get("operator", "custom")
            data["sites"] = [plan.edit["site"]]
        rc = {"LOSS": 1, "NO_LOSS_OBSERVED": 0, "INCONCLUSIVE": 2}[data["status"]]
    return {
        "schema_version": 1,
        "plugin_version": __version__,
        "command": args.command,
        "created_at": timestamp(),
        "run_id": uuid4().hex,
        "lang": args.lang or "en",
        **data,
    }, rc


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "selection":
        from . import selection

        return selection.main(args)
    if args.command in ("agent", "gate", "mcp"):
        from .agent import run

        return run(args)
    try:
        result, rc = execute(args)
        raw = json.dumps(result, ensure_ascii=True, indent=2)
        if args.command == "doctor":
            from .doctor import render

            print(raw if args.json else render(result))
            return rc
        if args.command == "guard" and args.action not in ("check", "prove"):
            zh = result.get("lang") == "zh"
            if args.json:
                print(raw)
            else:
                print(
                    "ScopeAudit guard",
                    result["name"],
                    result["status"],
                    "·",
                    result["protected_files"],
                    "个测试及配置文件" if zh else "test/config files",
                )
                if args.action != "clear":
                    print(
                        "测试及配置原文保存在 Git 私有目录。完成后清除会话。"
                        if zh
                        else "Test and config contents are stored locally in the Git directory. Clear the session when finished."
                    )
                    print("scopeaudit guard check --name", result["name"])
            return rc
        if args.command == "rules":
            if args.json:
                print(raw)
            else:
                for rule in result["rules"]:
                    print(
                        f"{rule['rule']} [{rule['severity']}] {rule['title']}\n  {rule['advice']}"
                    )
            return rc
        if args.command in {"config", "init", "baseline"}:
            if args.json or args.command == "config":
                print(raw)
            elif result.get("command") == "diff":
                print(terminal(result))
            else:
                print(
                    "ScopeAudit",
                    result["status"],
                    result["path"],
                    result.get("mode", ""),
                    result.get("issues", ""),
                )
            return rc
        if (
            args.out is not None
            and args.command in {"pr", "demo", "guard"}
            and result.get("command") != "prove"
        ):
            files = report_files(result)
            try:
                args.out.mkdir(parents=True, exist_ok=False)
            except FileExistsError as exc:
                raise InputError(
                    "Use a new --out directory. Existing reports are never overwritten."
                ) from exc
            for ext, value in files.items():
                with (args.out / ("review." + ext)).open("x", encoding="utf8") as f:
                    f.write(value)
            if not args.json:
                print(
                    "报告" if result.get("lang") == "zh" else "Reports",
                    args.out / "review.html",
                )
        elif args.out is not None:
            args.out.mkdir(parents=True, exist_ok=True)
            stem = args.out / (args.command + "-" + result["run_id"])
            rendered = html_score(result) if args.command == "evaluate" else html_report(result)
            artifacts = [(".json", raw + "\n"), (".html", rendered)]
            if args.command == "diff":
                from .ci import sarif, summary

                artifacts.extend(
                    [
                        (".md", summary(result, result["gate"]["policy"])),
                        (".sarif", json.dumps(sarif(result), indent=2)),
                    ]
                )
            if result.get("graphs"):
                from .dependency import dot

                artifacts.append((".dot", dot(result["graphs"])))
            for ext, content in artifacts:
                with stem.with_suffix(ext).open("x", encoding="utf-8") as f:
                    f.write(content)
            if not args.json:
                print("Reports:", stem.with_suffix(".html"))
        output = (
            raw
            if args.json
            else terminal_score(result)
            if args.command == "evaluate"
            else terminal(result)
        )
        if args.command == "demo" and not args.json:
            output += "\n" + (
                "演示成功。策略返回 1 是预期行为。"
                if result["lang"] == "zh"
                else "Demo passed. Gate 1 is intentional."
            )
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(output.encode(encoding, "backslashreplace").decode(encoding))
        return rc
    except (InputError, OSError, ValueError, RecursionError) as exc:
        if args.json:
            print(json.dumps({"status": "ERROR", "error": str(exc)}))
        else:
            print("ScopeAudit:", str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

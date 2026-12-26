"""Command-line entry points independent of pytest's own argument parser."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from uuid import uuid4

from . import __version__
from .evaluate import evaluate, html_score, terminal_score
from .facts import Fact
from .gitdiff import review
from .gitio import InputError, relative
from .model import timestamp
from .mutations import OPERATORS
from .review_report import html_report, terminal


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
    diff = sub.add_parser(
        "diff", help="read-only Git + AST comparison, never executes tests", allow_abbrev=False
    )
    proof = sub.add_parser(
        "prove",
        help="experimental: run trusted test suites on paired mutants",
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
        "--target",
        required=True,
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
    return p


def execute(args: argparse.Namespace) -> tuple[Fact, int]:
    extra = tuple(relative(x.rstrip("/")) for x in getattr(args, "test_root", []))
    if args.command == "evaluate":
        data = evaluate(args.dataset, args.predictions, args.export_inputs)
        rc = 0
    elif args.command == "diff":
        data = review(
            args.repo,
            args.base,
            args.head,
            staged=args.staged,
            extra=extra,
            witness=args.witness or args.fail_on_directional,
            snapshot=args.snapshot,
            focus=args.file,
        )
        rc = (
            2
            if data["status"] == "PARTIAL"
            else int(
                (args.fail_on_high and bool(data["counts"]["high"]))
                or (args.fail_on_directional and data["directional_priority"])
            )
        )
    else:
        from .edits import read_edit
        from .prove import Plan, prove

        if not args.compensate and (
            args.search_limit is not None or args.search_root or args.search_order
        ):
            raise InputError("Search options require --compensate")
        if args.compensate and args.search_limit is not None and args.search_limit < 1:
            raise InputError("Specify a positive module budget")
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
        **data,
    }, rc


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        result, rc = execute(args)
        raw = json.dumps(result, ensure_ascii=True, indent=2)
        if args.out is not None:
            args.out.mkdir(parents=True, exist_ok=True)
            stem = args.out / (args.command + "-" + result["run_id"])
            rendered = html_score(result) if args.command == "evaluate" else html_report(result)
            artifacts = [(".json", raw + "\n"), (".html", rendered)]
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

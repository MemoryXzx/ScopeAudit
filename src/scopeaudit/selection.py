"""Independent review of test selection. Only an explicit trusted verification runs tests."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from . import runtime
from .compare import ERRORS, final_outcome
from .evidence import Fact, current, impact, valid
from .gitio import InputError
from .identities import MAX_NODE_ID, fingerprint
from .model import Baseline, Run
from .store import NAME, StoreError, _folder, _reject_link, load


def audit(
    run: Run, states: dict[str, str], base: Baseline | None, graph: Fact, root: Path
) -> Fact:
    required = base.required if base else set()
    missing = required.difference(run.phases)
    failed = sorted(
        {k for k, v in states.items() if v in ERRORS}
        | {k for k, events in run.phases.items() if final_outcome(events) in ERRORS}
    )
    old = (base.structure or {}).get("inputs") if base else None
    historical = isinstance(old, dict) and bool(old.get("cases"))
    watched = dict(graph["files"])
    changed: set[str] = set()
    chains: Fact = {}
    if historical and isinstance(old, dict):
        for path, prior in old["files"].items():
            if path not in watched:
                watched[path] = current(root, path)
            if watched[path] != prior:
                changed.add(path)
        if missing:
            chains = impact(old, changed.union(graph["changed"]))
    from .case_index import prioritize

    index = (base.structure or {}).get("case_lines_v1") if base else None
    ranking = prioritize(
        root, old or {}, index, watched, changed.union(graph["changed"]), missing, chains
    )
    suspects = ranking["file_candidates"]
    return {
        "history": "AVAILABLE" if historical else "UNAVAILABLE",
        "failed": failed,
        "missing": sorted(missing),
        **ranking,
        "changed": sorted(changed),
        "chains": {k: chains[k] for k in suspects},
        "watched": watched,
        "unexplained": sorted(missing.difference(suspects)),
    }


def add(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    cmd = sub.add_parser(
        "selection",
        help="audit saved test evidence or verify suspected omissions",
        allow_abbrev=False,
    )
    cmd.add_argument("action", choices=("audit", "explain", "verify"))
    cmd.add_argument("--repo", type=Path, default=Path.cwd())
    cmd.add_argument("--baseline", default="unit")
    cmd.add_argument("--run-id")
    cmd.add_argument(
        "--include-deferred",
        action="store_true",
        help="Append remaining file-level suspects after line hits",
    )
    cmd.add_argument("--test", help="explain or verify one baseline node ID")
    cmd.add_argument(
        "--trust", action="store_true", help="allow local execution of trusted tests for verify"
    )
    from .scheduling import STRATEGIES

    cmd.add_argument(
        "--strategy",
        choices=STRATEGIES,
        default="adaptive",
        help="Omission ranking for verify, including ablation controls",
    )
    cmd.add_argument(
        "--budget-ms",
        type=int,
        help="Estimated case time for both passes, excluding startup and collection. Requires a timed baseline.",
    )
    cmd.add_argument("--limit", type=int, default=12)
    cmd.add_argument("--timeout", type=int, default=60)
    cmd.add_argument("--json", action="store_true")
    cmd.add_argument("--lang", choices=("en", "zh"), default="en")


def report_for(root: Path, name: str, run_id: str | None = None) -> Fact:
    if not NAME.fullmatch(name) or (
        run_id is not None and not re.fullmatch("[a-f0-9]{32}", run_id)
    ):
        raise InputError("Invalid baseline name or run ID")
    base = load(root, name)
    folder = _folder(root, "reports", create=False)
    if run_id:
        choices = [folder / f"{run_id}.json"]
    else:
        choices = sorted(
            folder.glob("*.json"), key=lambda p: p.lstat().st_mtime_ns, reverse=True
        )
    for path in choices[:256]:
        _reject_link(path)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 64 << 20:
            raise InputError("Report unavailable or too large")
        record: Fact = json.loads(path.read_bytes())
        if not isinstance(record, dict):
            raise InputError("Invalid report")
        if record.get("baseline_id") != name:
            continue
        if (
            record.pop("checksum", None) != fingerprint(record)
            or record.get("run_id") != path.stem
            or record.get("baseline_run_id") != base.run_id
            or record["run"]["context"]["project"]
            != fingerprint(os.path.normcase(str(root.resolve())))
            or not record.get("session_finished")
        ):
            raise InputError("Missing, incompatible or damaged evidence")
        return record
    raise InputError("No matching run. Run pytest with --scope-check first.")


def review(root: Path, name: str, run_id: str | None = None) -> Fact:
    report = report_for(root, name, run_id)
    graph = report["evidence"]
    selection = report["selection"]
    # Reports saved by 1.3 RC1/RC2 contain only file candidates.
    selection.setdefault("file_candidates", selection["candidates"])
    selection.setdefault("ranking", "file")
    selection.setdefault("deferred", [])
    selection.setdefault("hit_lines", {})
    stale = sorted(p for p, sha in selection["watched"].items() if current(root, p) != sha)
    affected = impact(graph, set(stale))
    status = graph["status"]
    if stale and status in {"CURRENT", "UNKNOWN"}:
        status = "STALE"
    verdict = report["assessment"]["verdict"]
    blocked = [x for x in report["run"]["unsupported"] if x != "dynamic_selection"]
    if selection["failed"] or report["run"]["exit_code"] == 1:
        decision = "FAILED"
    elif (
        not blocked
        and selection["candidates"]
        and verdict == "PARTIAL"
        and status == "UNKNOWN"
        and not report["observed"]["selected"]
    ):
        decision = "REVIEW"
    elif status != "CURRENT":
        decision = status
    elif blocked or verdict in {"UNKNOWN", "INCOMPLETE", "NOT_SAVED"}:
        decision = "UNKNOWN"
    elif selection["candidates"]:
        decision = "REVIEW"
    elif selection["missing"] or verdict == "PARTIAL":
        decision = "PARTIAL"
    elif verdict in {"VERIFIED", "SAVED"} and report["run"]["exit_code"] == 0:
        decision = "CURRENT"
    else:
        decision = "UNKNOWN"
    return {
        "status": decision,
        "run_id": report["run_id"],
        "started_at": report["started_at"],
        "baseline": name,
        "inventory": verdict,
        "evidence": status,
        "drift": graph["changed"],
        "stale": stale,
        "affected": {**graph["affected"], **affected},
        "issues": graph["issues"],
        "unsupported": report["run"]["unsupported"],
        "observed": report["observed"],
        "trace": graph["trace"],
        "workers": graph["workers"],
        **{k: v for k, v in selection.items() if k != "watched"},
    }


def check_targets(root: Path, targets: list[str]) -> None:
    for node in targets:
        file = node.partition("::")[0]
        if (
            not valid(file)
            or not file.endswith(".py")
            or node.startswith(("-", "@"))
            or "[redacted-" in node
            or not node.isprintable()
            or len(node) > MAX_NODE_ID
            or current(root, file) is None
        ):
            raise InputError("A selected case requires a manual full run")


def verify(root: Path, result: Fact, targets: list[str], timeout: int) -> Fact:
    """Two fresh interpreters. A collection/setup failure cannot confirm a missed assertion."""
    if result["status"] != "REVIEW" or not targets:
        raise InputError("No current candidate selection. Inspect the audit or rerun pytest.")
    check_targets(root, targets)
    runtime.pytest_root()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTEST_", "COV_CORE_", "COVERAGE_"))
    }
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    observations: list[Fact] = []
    reason = "runner_error"
    runs = 0
    with tempfile.TemporaryDirectory(prefix="scope-review-") as tmp:
        for i in range(2):
            # -B prevents writes, but a same-size edit can still load stale bytecode.
            # Redirect reads too, including an inherited shared prefix, per observation.
            env["PYTHONPYCACHEPREFIX"] = str(Path(tmp) / f"pyc-{i}")
            output = Path(tmp) / f"r{i}.json"
            try:
                runs += 1
                p = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        str(Path(__file__).with_name("_selection_probe.py")),
                        str(output),
                        *targets,
                    ],
                    cwd=root,
                    env=env,
                    timeout=timeout,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if (
                    p.returncode not in (0, 1)
                    or not output.is_file()
                    or output.stat().st_size > 1 << 20
                ):
                    break
                reason = "invalid_probe"
                sample = json.loads(output.read_bytes())
                if (
                    sorted(sample["selected"]) != sorted(targets)
                    or sample["invalid"]
                    or set(sample["calls"]) != set(targets)
                    or bool(p.returncode)
                    != any(x == "failed" for x in sample["calls"].values())
                ):
                    break
                observations.append(sample["calls"])
                reason = "evidence_changed"
                if review(root, result["baseline"], result["run_id"])["status"] != "REVIEW":
                    break
            except subprocess.TimeoutExpired:
                reason = "timeout"
                break
            except (OSError, ValueError, TypeError, KeyError):
                break
    stable = (
        len(observations) == 2
        and observations[0] == observations[1]
        and review(root, result["baseline"], result["run_id"])["status"] == "REVIEW"
    )
    failed = [t for t in targets if stable and observations[0][t] == "failed"]
    return {
        "status": "REPRODUCED"
        if failed
        else ("NO_FAILURE_OBSERVED" if stable else "INCONCLUSIVE"),
        "replayed": targets,
        "executed": runs,
        "reason": ("repeatable_assertion" if failed else "clean_sample")
        if stable
        else (
            "unstable_outcomes"
            if len(observations) == 2 and observations[0] != observations[1]
            else reason
        ),
        "confirmed": failed,
        "observations": observations,
        "remaining": sorted(set(result["missing"]) - set(targets)),
        "limit": "Isolated replay cannot establish failure under all ordering or plugin configurations.",
    }


def main(args: argparse.Namespace) -> int:
    try:
        if args.trust and args.action != "verify":
            raise InputError("--trust is only valid with verify")
        if not 1 <= args.limit <= 100 or not 1 <= args.timeout <= 3600:
            raise InputError("Limit must be 1..100 and timeout 1..3600 seconds")
        root = args.repo.resolve()
        if args.action != "verify" and (
            args.budget_ms is not None or args.strategy != "adaptive"
        ):
            raise InputError("Selection planning options require verify")
        if args.test and args.budget_ms is not None:
            raise InputError("Choose a budget or an explicit test")
        result = review(root, args.baseline, args.run_id)
        ranked = list(result["candidates"])
        if args.include_deferred:
            ranked.extend(result["deferred"])
        targets = ranked[: args.limit]
        if args.action == "verify" and not args.test:
            from .scheduling import plan

            if args.budget_ms is not None and (
                args.budget_ms <= 0 or not result.get("schedule", {}).get("cost_ms")
            ):
                raise InputError("Set a positive budget and save a timed baseline")
            schedule = plan(
                result, args.strategy, args.limit, args.budget_ms, args.include_deferred
            )
            result.update(schedule)
            targets = schedule["planned"]
        if args.test:
            if args.action == "verify" and args.test not in result["file_candidates"]:
                raise InputError("Test is not a suspected omission")
            if args.action == "explain":
                result["explanation"] = result["chains"].get(args.test) or result[
                    "affected"
                ].get(args.test)
            targets = [args.test]
        if args.action == "verify":
            if args.budget_ms is not None and not targets and result["status"] == "REVIEW":
                result.update(status="INCONCLUSIVE", executed=0, reason="budget_exhausted")
            elif not args.trust:
                result.update(planned=targets, executed=0, requires_trust=True)
            else:
                result.update(verify(root, result, targets, args.timeout))
        rc = (
            0
            if result["status"] == "CURRENT"
            else (
                1
                if result["status"] in {"DRIFT", "STALE", "FAILED", "REPRODUCED", "REVIEW"}
                else 2
            )
        )
    except runtime.MissingPytest as exc:
        result = {"status": "UNKNOWN", "error": str(exc), "executed": 0}
        rc = 2
    except (
        OSError,
        InputError,
        StoreError,
        KeyError,
        TypeError,
        ValueError,
        RecursionError,
        AttributeError,
    ):
        result = {
            "status": "UNKNOWN",
            "error": "No usable evidence for this selection. Check the run, baseline and options.",
        }
        rc = 2
    if args.json:
        print(json.dumps(result, ensure_ascii=True, indent=2))
    else:
        zh = args.lang == "zh"
        print("ScopeAudit", result["status"], result.get("run_id", ""))
        if "error" in result:
            if zh and result.get("executed") == 0:
                print('执行复验需要 pytest，请安装 "pytest-scopeaudit[pytest]"。')
            else:
                print("请检查基线、运行报告和参数。" if zh else result["error"])
        else:
            print(
                ("失败 / 缺失 / 建议复跑" if zh else "Failed / missing / candidates"),
                *(len(result[k]) for k in ("failed", "missing", "candidates")),
            )
            if workers := result.get("untraced_workers"):
                print(
                    (
                        "线程交接，保留文件级证据"
                        if zh
                        else "Thread handoffs with file evidence"
                    ),
                    len(workers),
                )
            if result.get("deferred"):
                print(
                    "其他文件级候选" if zh else "Deferred file candidates",
                    len(result["deferred"]),
                    "--include-deferred",
                )
            for k in ("failed", "drift", "stale", "confirmed", "remaining"):
                for value in result.get(k, [])[:10]:
                    print(" ", k, value)
            for case, chain in {**result["chains"], **result["affected"]}.items():
                if not args.test or case == args.test:
                    prefix = "deferred" if case in result.get("deferred", ()) else "case"
                    print(" ", prefix, case, " <- ", " -> ".join(chain))
                    if n := result.get("name_matches", {}).get(case):
                        print("   ", "同名标识符数" if zh else "Symbol overlap", n)
                    for path, lines in result.get("hit_lines", {}).get(case, {}).items():
                        print("   ", path, lines)
            if result.get("strategy"):
                print(
                    "排队策略" if zh else "Ordering",
                    result["strategy"],
                    " / ",
                    len(result["planned"]),
                    "条" if zh else "tests",
                )
                if result.get("estimated_case_ms") is not None:
                    print(
                        "预估两次用例时间，不含启动和收集"
                        if zh
                        else "Estimated case time for two runs, excluding startup and collection",
                        result["estimated_case_ms"],
                        "ms",
                    )
                if groups := result.get("families"):
                    print(
                        "参数组已选/总数" if zh else "Selected per parameter family",
                        ", ".join(f"{x['chosen']}/{x['members']}" for x in groups),
                    )
                for pos, node in enumerate(result["planned"], 1):
                    print(f"  {pos}. {node}")
            if result.get("reason"):
                print("原因" if zh else "Reason", result["reason"])
            if result.get("requires_trust"):
                print(
                    "预览未运行测试。仅在可信环境添加 --trust。"
                    if zh
                    else "Preview only. Use --trust only in an isolated, trusted environment."
                )
    return rc

"""Level 3: compare two suites on identical HEAD code and deterministic faults."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from contextvars import copy_context
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from . import replay_profile, runner_process, runtime
from .dependency import DependencyGraph
from .expansion import Agenda
from .facts import Fact
from .gitio import CONFIGS, InputError, read_tree, relative, root_path, test_path, tree
from .history import History, key_of
from .mutations import Mutation, generate


@dataclass(frozen=True)
class Plan:
    target: str
    lines: tuple[int, int] | None = None
    operator: str = "default"
    limit: int = 4
    timeout: float = 30.0
    tests: tuple[str, ...] = ()
    plugins: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    sites: tuple[int, ...] = ()
    observe_graph: bool = False
    discovery: bool = False
    parallel: bool = False
    batch: tuple[int | Fact, ...] = ()
    edit: Fact | None = None
    search_limit: int = 0
    search_roots: tuple[str, ...] = ()
    search_order: str = "ranked"
    stop_on_loss: bool = False
    indices: tuple[
        int, ...
    ] = ()  # zero-based positions in the deterministic mutation catalogue
    trace_cases: tuple[str, ...] = ()
    project_limit: int = 0
    replay_profile: str = "auto"
    import_roots: tuple[str, ...] = ()
    project_order: str = "adaptive"
    total_timeout: float = runtime.DEFAULT_TOTAL
    operator_guard: str = "auto"


def validate(plan: Plan) -> None:
    runtime.validate(plan.total_timeout, plan.operator_guard)
    replay_profile.validate(plan.replay_profile, plan.import_roots)
    if plan.project_order not in ("adaptive", "ranked"):
        raise InputError("Invalid project verification order")
    if (
        type(plan.search_limit) is not int
        or not 0 <= plan.search_limit <= 24
        or plan.search_order not in ("ranked", "path")
    ):
        raise InputError("Invalid compensation budget or order")
    if (
        type(plan.project_limit) is not int
        or not 0 <= plan.project_limit <= 8
        or (plan.project_limit and not plan.tests)
    ):
        raise InputError("Project expansion needs a local --select scope and at most 8 faults")
    if plan.search_limit and not plan.tests:
        raise InputError("Compensation search requires explicit local --select scope")
    for folder in plan.search_roots:
        relative(folder)
    if plan.batch and (
        plan.edit or plan.lines or plan.sites or plan.indices or len(plan.batch) > plan.limit
    ):
        raise InputError("A mixed plan must specify one complete ordered batch")
    if plan.indices and (
        plan.edit
        or plan.lines
        or plan.sites
        or len(plan.indices) > plan.limit
        or len(set(plan.indices)) != len(plan.indices)
        or any(type(i) is not int or i < 0 for i in plan.indices)
    ):
        raise InputError("Invalid explicit mutation selection")
    if plan.sites and (plan.lines or any(i < 1 for i in plan.sites)):
        raise InputError("Use --sites with a plain target filename and positive line numbers")
    if not 1 <= plan.limit <= 32 or not 0.1 <= plan.timeout <= 3600:
        raise InputError("Set --max-mutants to 1..32 and --timeout to 0.1..3600 seconds")
    if plan.lines and not 1 <= plan.lines[0] <= plan.lines[1]:
        raise InputError("Invalid line range")
    if not relative(plan.target).endswith(".py") or test_path(plan.target, plan.extra):
        raise InputError("Mutation target must be a Python product file, not a test")
    for name in plan.plugins:
        if not re.fullmatch(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*", name):
            raise InputError("Expected a pytest plugin module name")
    for spec in plan.tests:
        if spec.startswith(("-", "@")):
            raise InputError("Invalid test path")
        relative(spec.partition("::")[0])


@contextmanager
def _workspace() -> Iterator[str]:
    """Leave the normal teardown unchanged unless Windows reports a sharing violation."""
    tmp = TemporaryDirectory(prefix="sa-")
    try:
        yield tmp.name
    finally:
        try:
            tmp.cleanup()
        except PermissionError as exc:
            if getattr(exc, "winerror", None) != 32:
                raise
            # A terminated child's working directory can remain open briefly.
            # TemporaryDirectory has detached its finalizer on some Pythons.
            # Only retry the directory we just created. Never retry the test,
            # count this as a pass, or silently leave a persistent lock.
            for delay in (0.01, 0.03, 0.07, 0.15, 0.25):
                time.sleep(delay)
                try:
                    shutil.rmtree(tmp.name)
                    break
                except FileNotFoundError:
                    if os.path.lexists(tmp.name):
                        raise
                    break
                except PermissionError as busy:
                    if getattr(busy, "winerror", None) != 32:
                        raise
            else:
                raise


def _execute(
    files: dict[str, bytes],
    plan: Plan,
    line: int,
    watch: tuple[int, ...] = (),
    subset: tuple[str, ...] = (),
) -> Fact:
    """Directory isolation is NOT a security boundary. Execute only trusted snapshots."""
    if runtime.expired():
        return runtime.stopped("total_timeout", line, skipped=True)
    import pytest

    with _workspace() as tmp:
        top = Path(tmp).resolve()
        root = top / "project"
        root.mkdir()
        home = top / "home"
        home.mkdir()
        for pos, (path, content) in enumerate(files.items()):
            if not pos % 64 and runtime.expired():
                return runtime.stopped("total_timeout", line, skipped=True)
            dest = root / relative(path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as handle:
                handle.write(content)
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "SYSTEMDRIVE",
                "COMSPEC",
                "PATHEXT",
                "LANG",
                "LC_ALL",
                "TZ",
            }
        }
        env.update(
            {
                k: str(home)
                for k in (
                    "HOME",
                    "USERPROFILE",
                    "TEMP",
                    "TMP",
                    "TMPDIR",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "XDG_CACHE_HOME",
                )
            }
        )
        env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTEST_ADDOPTS="", NO_COLOR="1")
        profile = replay_profile.resolve(files, plan.replay_profile, plan.plugins)
        if any(not (root / relative(folder)).is_dir() for folder in plan.import_roots):
            return {"valid": False, "problem": "missing_import_root", "not_launched": True}
        output = top / "probe.json"
        config = {
            "target": plan.target,
            "line": line,
            "result": str(output),
            "tests": plan.tests,
            "plugins": plan.plugins,
            "deps": str(Path(pytest.__file__).resolve().parents[1]),
            "watch": watch,
            "subset": subset,
            "graph": plan.observe_graph,
            "discovery": plan.discovery,
            "trace_cases": plan.trace_cases,
            "import_roots": plan.import_roots,
            "addopts": profile.get("addopts"),
        }
        try:
            from .launcher import active

            runner = active.get()
            cap, reason = runtime.limits(plan.timeout)
            if cap <= 0:
                return runtime.stopped(reason, line, skipped=True)
            deadline = time.perf_counter() + cap
            rc = runner.run(root, env, config, cap) if runner is not None else None
            if rc is None:
                payload = json.dumps(config).encode()
                left = deadline - time.perf_counter()
                if left <= 0:
                    return runtime.stopped(reason, line, skipped=True)
                rc = runner_process.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        str(Path(__file__).with_name("_probe.py").resolve()),
                    ],
                    root,
                    env,
                    payload,
                    left,
                )
        except subprocess.TimeoutExpired:
            return runtime.stopped(reason, line)
        if runtime.expired():
            return runtime.stopped("total_timeout", line)
        if rc or not output.exists():
            return {"valid": False, "problem": "runner_error", "rc": rc}
        rec: Fact = json.loads(output.read_text(encoding="utf-8"))
        if not rec["valid"]:
            rec["problem"] = (
                "missing_dependency"
                if rec.get("missing")
                else "pytest_usage_or_config"
                if rec.get("rc") == 4
                else "collection_error"
                if rec.get("collection_error")
                else "invalid_collection_or_run"
            )
        elif not rec["loaded"]:
            rec.update(valid=False, problem="local_target_not_loaded")
        return rec


def summary(row: Fact) -> Fact:
    return {
        "rc": row.get("rc"),
        "valid": row["valid"],
        "problem": row.get("problem"),
        **({"missing": row["missing"]} if row.get("missing") else {}),
        "passed": len(row.get("passed", [])),
        "skipped": len(row.get("skipped", [])),
        "failed": len(row.get("failed", [])),
        "target_loaded": row.get("loaded", False),
        "line_hit": row.get("hit", False),
    }


def clean_ok(row: Fact) -> bool:
    return bool(row["valid"] and row["rc"] == 0 and row["passed"])


def classify(clean: Fact, run: Fact) -> str:
    if not clean_ok(clean) or not run["valid"]:
        return "invalid"
    if (
        set(clean["passed"]) != set(run["passed"]) | set(run["failed"])
        or clean["skipped"] != run["skipped"]
    ):
        return "inventory_changed"
    if not run["hit"]:
        return "not_exercised"
    return "killed" if run["failed"] else "survived"


class Trial:
    """A trial owns one product and two suites. Accounting counts real launches."""

    def __init__(
        self,
        old: dict[str, bytes],
        new: dict[str, bytes],
        plan: Plan,
        history: History | None,
        impact: str | bool,
    ):
        self.files = [old, new]
        self.plan = plan
        self.history = history
        self.impact = impact
        self.clean: list[Fact] = []
        self.sides: list[str] = []
        from threading import Lock

        self._account = Lock()
        self.runs = 0
        self.cases = 0
        self.subset_runs = 0
        self.fallbacks = 0
        self.reused = 0
        self.keys: set[str] = set()
        self.subcontrols: dict[tuple[int, tuple[str, ...]], Fact] = {}
        self.graph_mode = impact in ("graph", "graph-auto", "adaptive")
        self.graphs: dict[str, Fact] = {}
        self.choices: dict[tuple[int, int], tuple[str, ...]] = {}
        self.disabled_subsets: set[tuple[int, tuple[str, ...]]] = set()
        self.old_failures: dict[str, list[str]] = {}
        self.graph_reuses = 0
        self.watch: tuple[int, ...] = ()
        self.operator = plan.operator

    def launch(
        self,
        i: int,
        line: int,
        mutant: bytes | None = None,
        *,
        watch: tuple[int, ...] = (),
        subset: tuple[str, ...] = (),
    ) -> Fact:
        files = self.files[i] if mutant is None else {**self.files[i], self.plan.target: mutant}
        observe = self.graph_mode and mutant is None and (bool(watch) or bool(subset))
        start = time.perf_counter()
        base = (
            self.subcontrols.get((i, subset))
            if subset
            else self.clean[i]
            if self.clean
            else None
        )
        prior = float((base or {}).get("wall_s", 0))
        with runtime.mutation(self.operator, prior) if mutant is not None else nullcontext():
            r = _execute(
                files,
                replace(self.plan, observe_graph=True) if observe else self.plan,
                line,
                self.watch if observe else watch,
                subset,
            )
            if (
                mutant is not None
                and runtime.abort_reason(r) == "operator_error"
                and (budget := runtime.current.get())
            ):
                budget.stop("operator_error", line)
        r = {**r, "wall_s": time.perf_counter() - start}
        with self._account:
            if not r.get("not_launched"):
                self.runs += 1
                self.subset_runs += int(bool(subset))
            self.cases += sum(len(r.get(k, [])) for k in ("passed", "skipped", "failed"))
        return r

    def paired(
        self, line: int, modified: bytes | None = None, *, watch: tuple[int, ...] = ()
    ) -> list[Fact]:
        if not self.plan.parallel:
            left = self.launch(0, line, modified, watch=watch)
            if modified is not None and runtime.abort_reason(left):
                return [left, {"valid": False, "problem": "peer_aborted", "not_launched": True}]
            return [left, self.launch(1, line, modified, watch=watch)]
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="scopeaudit-pair") as pool:
            runs = [
                pool.submit(copy_context().run, self.launch, i, line, modified, watch=watch)
                for i in (0, 1)
            ]
            return [r.result() for r in runs]

    def controls(self, mutants: list[Mutation]) -> None:
        watch = tuple(sorted({m.line for m in mutants})) if self.impact else ()
        self.watch = watch
        self.clean = self.paired(0, watch=watch)
        if self.graph_mode and all(map(clean_ok, self.clean)):
            for i, c in enumerate(self.clean):
                graph = DependencyGraph(c["selected_order"], c["resources"])
                report = graph.record()
                self.graphs[("old", "new")[i]] = report
                for line in sorted(set(watch)):
                    pick = graph.plan(
                        c["by_line"].get(str(line), []), c["passed"], shared=line in c["shared"]
                    )
                    report["plans"][str(line)] = pick.plan
                    members = pick.members
                    if members and self.impact == "graph-auto":
                        seconds = c.get("durations", {})
                        startup = max(0.0, c["wall_s"] - sum(seconds.values()))
                        predicted = 2 * (startup + sum(seconds.get(t, 0.0) for t in members))
                        pick.plan.update(
                            full_s=round(c["wall_s"], 5), estimate_s=round(predicted, 5)
                        )
                        if predicted >= c["wall_s"]:
                            members = ()
                            pick.plan.update(
                                reason="cost_guard", scheduled=len(c["selected_order"])
                            )
                    self.choices[i, line] = tuple(sorted(members))
                if self.impact == "adaptive":
                    from .adaptive import schedule

                    for point, batch in schedule(
                        c, report, Counter(m.line for m in mutants)
                    ).items():
                        self.choices[i, point] = batch
        if self.history and all(map(clean_ok, self.clean)):
            options = (
                self.plan.target,
                self.plan.tests,
                self.plan.plugins,
                self.plan.timeout,
                self.plan.operator_guard,
                self.plan.extra,
                self.plan.import_roots,
                self.plan.replay_profile,
            )
            self.sides = [
                self.history.side(self.files[i], self.clean[i], options) for i in (0, 1)
            ]

    def selection(self, i: int, line: int) -> tuple[str, ...]:
        if self.graph_mode:
            return self.choices.get((i, line), ())
        # Collection-time execution and tests that skip are ambiguous.
        c = self.clean[i]
        if not self.impact or line in c.get("shared", []):
            return ()
        ids = c.get("by_line", {}).get(str(line), [])
        if not ids or len(ids) >= len(c["passed"]) or not set(ids) <= set(c["passed"]):
            return ()
        if self.impact == "direct":
            return tuple(ids)
        # Keep the ordered prefix to preserve earlier tests' state. Only
        # shrink if the clean subset control plus mutation can save cases.
        order = c.get("selected_order", [])
        covered = set(ids)
        last = max((j for j, key in enumerate(order) if key in covered), default=-1)
        prefix = order[: last + 1]
        if not prefix or 2 * len(prefix) >= len(order) or not set(prefix) <= set(c["passed"]):
            return ()
        return tuple(sorted(prefix))

    def projected(self, i: int, subset: tuple[str, ...], baseline: Fact) -> bool:
        if not self.graph_mode:
            return True
        full = self.clean[i]
        wanted = set(subset)
        if baseline.get("selected_order") != [k for k in full["selected_order"] if k in wanted]:
            return False
        for field in ("resources", "profile"):
            if any(baseline[field].get(k) != full[field].get(k) for k in subset):
                return False
        return True

    def experiment(self, m: Mutation, modified: bytes) -> Fact:
        from .identities import safe_id

        self.operator = m.operator
        entry: Fact = m.summary()
        entry["id"] = key_of([self.plan.target, m.summary(), m.replacement.hex()])[:24]
        try:
            compile(modified, self.plan.target, "exec", dont_inherit=True)
        except (SyntaxError, ValueError, OverflowError):
            entry["outcome"] = "invalid"
            return entry
        scope = (
            [entry["id"], m.start, m.end]
            if self.plan.edit is not None or self.plan.batch
            else entry["id"]
        )
        keys = [key_of([side, scope]) for side in self.sides]
        self.keys.update(keys)
        # Read both before publishing anything; each cold comparison is independent.
        pair: list[Fact] = []
        origins: list[str] = []
        partial_keys: dict[int, tuple[str, Fact]] = {}
        entry["selection_notes"] = []
        both = (
            self.paired(m.line, modified)
            if self.plan.parallel and not self.impact and not self.history
            else None
        )
        for i in (0, 1):
            if both is not None:
                pair.append(both[i])
                origins.append("full")
                continue
            if i and runtime.abort_reason(pair[0]):
                pair.append({"valid": False, "problem": "peer_aborted", "not_launched": True})
                origins.append("not_run")
                continue
            cached = self.history.get(keys[i], self.clean[i]) if self.history else None
            if cached is not None:
                pair.append(cached)
                origins.append("history")
                continue
            subset = self.selection(i, m.line)
            if subset and self.impact == "adaptive":
                # Full old-side survival forces fresh full evidence on the other side.
                if (
                    i == 1
                    and origins[0] == "full"
                    and classify(self.clean[0], pair[0]) != "killed"
                ):
                    entry["selection_notes"].append(
                        {"side": i, "reason": "paired_full_required"}
                    )
                    subset = ()
                elif (i, subset) in self.disabled_subsets:
                    entry["selection_notes"].append({"side": i, "reason": "batch_backoff"})
                    subset = ()
            if subset:
                # Some tests depend on setup by an earlier test. Run this selection
                # clean before crediting any failure to a mutation.
                sid = (i, subset)
                if sid not in self.subcontrols:
                    self.subcontrols[sid] = self.launch(i, 0, subset=subset)
                baseline = self.subcontrols[sid]
                if (
                    clean_ok(baseline)
                    and baseline["passed"] == list(subset)
                    and not baseline["skipped"]
                    and self.projected(i, subset, baseline)
                ):
                    prior = None
                    if self.history and self.graph_mode:
                        scoped = key_of(
                            [
                                "graph-kill",
                                keys[i],
                                subset,
                                baseline["profile"],
                                baseline["resources"],
                            ]
                        )
                        self.keys.add(scoped)
                        partial_keys[i] = (scoped, baseline)
                        prior = self.history.get(scoped, baseline)
                    r = prior or self.launch(i, m.line, modified, subset=subset)
                    if classify(baseline, r) == "killed":
                        pair.append(r)
                        origins.append("graph_history" if prior else "impact")
                        continue
                    entry["selection_notes"].append(
                        {"side": i, "reason": "subset_not_decisive"}
                    )
                else:
                    entry["selection_notes"].append(
                        {"side": i, "reason": "subset_control_or_projection_changed"}
                    )
                if self.impact == "adaptive":
                    self.disabled_subsets.add(sid)
                self.fallbacks += 1
            pair.append(self.launch(i, m.line, modified))
            origins.append("full")
        states = [
            "killed"
            if origins[i] in ("impact", "graph_history")
            else classify(self.clean[i], pair[i])
            for i in (0, 1)
        ]
        entry["initial_sources"] = origins.copy()
        if (
            not any(runtime.abort_reason(row) for row in pair)
            and any(s != "full" for s in origins)
            and (states[0] != states[1] or set(states) - {"killed", "survived"})
        ):
            # No differential conclusion can rest on history or a filtered run.
            for i in (0, 1):
                if origins[i] != "full":
                    pair[i] = self.launch(i, m.line, modified)
                    origins[i] = "full"
                    self.fallbacks += 1
                    states[i] = classify(self.clean[i], pair[i])
        self.graph_reuses += origins.count("graph_history")
        self.reused += origins.count("history") + origins.count("graph_history")
        entry.update(
            old=states[0],
            new=states[1],
            old_run=summary(pair[0]),
            new_run=summary(pair[1]),
            sources=origins,
        )
        outcome = {
            ("killed", "killed"): "both_killed",
            ("survived", "survived"): "both_survived",
            ("killed", "survived"): "loss",
            ("survived", "killed"): "gain",
        }.get((states[0], states[1]), "inconclusive")
        if outcome in ("loss", "gain"):
            again = self.paired(0)
            entry["repeat_clean"] = [summary(r) for r in again]
            stable = all(
                clean_ok(x)
                and all(
                    x.get(k) == self.clean[i].get(k)
                    for k in ("passed", "skipped", "selected_order")
                )
                for i, x in enumerate(again)
            )
            if stable:
                repeat = self.paired(m.line, modified)
                entry["repeat_mutated"] = [summary(r) for r in repeat]
                stable = all(
                    classify(again[i], repeat[i]) == states[i]
                    and pair[i]["failed"] == repeat[i].get("failed", [])
                    for i in (0, 1)
                )
            entry["confirmed"] = stable
            if not stable:
                outcome = "unstable"
        if self.history and keys[0] == keys[1] and states[0] != states[1]:
            outcome = "unstable"
            entry["confirmed"] = False
        stopped = next((runtime.abort_reason(x) for x in pair if runtime.abort_reason(x)), None)
        if stopped:
            entry["stopped"] = stopped
            outcome = "inconclusive"
        entry["outcome"] = outcome
        if outcome == "loss":
            self.old_failures[entry["id"]] = list(pair[0]["failed"])
            entry["assertion_only"] = all(
                set(x.get("assertions", ())) == set(x["failed"]) for x in (pair[0], repeat[0])
            )
        for i, label in enumerate(("old", "new")):
            entry[label + "_witnesses"] = [safe_id(k) for k in pair[i].get("failed", [])[:10]]
            entry[label + "_witness_digest"] = key_of(pair[i].get("failed", []))
            if (
                self.history
                and i in partial_keys
                and origins[i] == "impact"
                and outcome == "both_killed"
            ):
                partial_key, subcontrol = partial_keys[i]
                self.history.write(partial_key, subcontrol, pair[i])
            if self.history and origins[i] == "full":
                if outcome in ("unstable", "inconclusive"):
                    if entry["initial_sources"][i] == "history":
                        self.history.write(keys[i], self.clean[i], None)
                else:
                    self.history.write(keys[i], self.clean[i], pair[i])
        return entry


def compare_mutants(
    old: dict[str, bytes],
    new: dict[str, bytes],
    plan: Plan,
    *,
    history: History | None = None,
    impact: str | bool = False,
    audit: bool = False,
    agenda: Agenda | None = None,
) -> Fact:
    validate(plan)
    with runtime.scope(plan.total_timeout, plan.operator_guard) as budget:
        result = _compare_mutants(
            old, new, plan, history=history, impact=impact, audit=audit, agenda=agenda
        )
        budget.finalize(result)
        return result


def _compare_mutants(
    old: dict[str, bytes],
    new: dict[str, bytes],
    plan: Plan,
    *,
    history: History | None = None,
    impact: str | bool = False,
    audit: bool = False,
    agenda: Agenda | None = None,
) -> Fact:
    validate(plan)
    profile = replay_profile.pair(old, new, plan.replay_profile, plan.plugins)
    if profile["effective"] == "native":
        plan = replace(plan, replay_profile="native")
    if impact == "direct" and not audit:
        raise InputError("Direct line selection requires --audit-full")
    if impact not in (False, True, "prefix", "direct", "graph", "graph-auto", "adaptive"):
        raise InputError("Unknown selection mode")
    if plan.target not in new or old.get(plan.target) != new[plan.target]:
        raise InputError(
            "Both suites must use identical product source for the selected target"
        )
    start = time.perf_counter()
    content = new[plan.target]
    if plan.batch:
        from .edits import mutation

        catalog = (
            generate(content, operator=plan.operator)
            if any(type(q) is int for q in plan.batch)
            else []
        )
        mutants = []
        for choice in plan.batch:
            if isinstance(choice, dict):
                mutants.append(mutation(plan.target, content, choice))
            elif type(choice) is int and 0 <= choice < len(catalog):
                mutants.append(catalog[choice])
            else:
                raise InputError("Unknown mutation in batch")
    elif plan.edit is not None:
        from .edits import mutation

        fault = mutation(plan.target, content, plan.edit)
        if (
            plan.lines
            or (plan.sites and plan.sites != (fault.line,))
            or plan.operator not in ("default", fault.operator)
        ):
            raise InputError("The edit already fixes the line and operator")
        mutants = [fault]
    else:
        mutants = generate(content, lines=plan.lines, operator=plan.operator)
    if plan.indices:
        if max(plan.indices) >= len(mutants):
            raise InputError("Selected mutation index is no longer available")
        mutants = [mutants[i] for i in plan.indices]
    if plan.sites:
        mutants = [m for m in mutants if m.line in plan.sites]
        missing = sorted(set(plan.sites) - {m.line for m in mutants[: plan.limit]})
        if missing:
            raise InputError(f"Sites absent from mutation budget: {missing}")
    trial = Trial(old, new, plan, history, impact)
    d: Fact = {
        "status": "INCONCLUSIVE",
        "reason": "no_mutations",
        "replay_profile": replay_profile.public(profile),
        "import_roots": list(plan.import_roots),
        "available": len(mutants),
        "tested": 0,
        "results": [],
        "counts": {},
        "limited": len(mutants) > plan.limit,
    }
    if mutants:
        trial.controls(mutants[: plan.limit])
        d["clean"] = dict(zip(("old", "new"), map(summary, trial.clean), strict=True))
        if not all(map(clean_ok, trial.clean)):
            d["reason"] = "clean_runs_not_comparable"
        else:
            for m in mutants[: plan.limit]:
                if runtime.expired():
                    break
                found = trial.experiment(m, m.apply(content))
                d["results"].append(found)
                if plan.stop_on_loss and found["outcome"] == "loss":
                    d["skipped_after_loss"] = min(plan.limit, len(mutants)) - len(d["results"])
                    d["limited"] = len(d["results"]) < len(mutants)
                    break
            counts = Counter(row["outcome"] for row in d["results"])
            d["counts"] = dict(counts)
            d["tested"] = len(d["results"])
            if counts["loss"]:
                d.update(status="LOSS", reason="repeatable_counterexample")
            elif counts["invalid"] or counts["inconclusive"] or counts["unstable"]:
                d["reason"] = "incomplete_evidence"
            else:
                d.update(status="NO_LOSS_OBSERVED", reason="sample_only")
    d["unfinished"] = max(0, min(len(mutants), plan.limit) - d["tested"])
    d["interrupted"] = sum(bool(e.get("stopped")) for e in d["results"])
    if runtime.expired():
        d["limited"] = True
        if d["status"] != "LOSS":
            d.update(status="INCONCLUSIVE", reason="total_timeout")
    if plan.edit is not None:
        d["explicit_edit"] = {
            "source_sha256": plan.edit["source_sha256"],
            "site": plan.edit["site"],
            "edit_digest": key_of([plan.edit["before"], plan.edit["after"]]),
        }
    if trial.graphs:
        d["graphs"] = trial.graphs
    d.update(
        runs=trial.runs,
        controls_digest=key_of(
            [[c.get("passed"), c.get("skipped"), c.get("selected_order")] for c in trial.clean]
        ),
        case_reports=trial.cases,
        elapsed_s=round(time.perf_counter() - start, 4),
        strategy={
            "parallel": plan.parallel,
            "incremental": history is not None,
            "impact": bool(impact),
            "impact_mode": impact if isinstance(impact, str) else "prefix" if impact else "off",
            "graph_history_reused": trial.graph_reuses,
            "disabled_batches": len(trial.disabled_subsets),
            "tracers": [c.get("backend", "unknown") for c in trial.clean],
            "hits_reused": trial.reused,
            "subset_runs": trial.subset_runs,
            "subset_controls": len(trial.subcontrols),
            "fallback_runs": trial.fallbacks,
            "cache": dict(history.stats) if history else None,
        },
    )
    if audit:
        with runtime.phase("audit"):
            ref = compare_mutants(old, new, replace(plan, search_limit=0, project_limit=0))
        report = agreement(d, ref)
        d["audit"] = report
        if report["state"] != "MATCH":
            if history:
                for key in trial.keys:
                    history.write(key, {}, None)
                d["strategy"]["cache"] = dict(history.stats)
            d.update(status="INCONCLUSIVE", reason="audit_disagreed_or_incomplete")
    if plan.project_limit:
        queue = agenda if agenda is not None else Agenda(plan.project_limit, plan.project_order)
        queue.add(trial, d, mutants[: len(d["results"])])
        if agenda is None:
            d["project"] = queue.run()
            d["elapsed_s"] = round(time.perf_counter() - start, 4)
    if plan.search_limit:
        from .compensation import investigate

        with runtime.phase("compensation"):
            investigate(trial, d, mutants[: len(d["results"])])
    return d


def agreement(fast: Fact, ref: Fact) -> Fact:
    """Independent full-scope replay of the same selected mutation IDs."""

    def vector(d: Fact) -> dict[str, str]:
        return {r["id"]: r["outcome"] for r in d["results"]}

    ours, theirs = vector(fast), vector(ref)
    changes = [
        {"id": k, "candidate": ours.get(k), "full": theirs.get(k)}
        for k in sorted(ours.keys() | theirs.keys())
        if ours.get(k) != theirs.get(k)
    ]
    incomplete = (
        not ours
        or not theirs
        or any(
            v in {"unstable", "inconclusive", "invalid"}
            for v in [*ours.values(), *theirs.values()]
        )
    )
    different_controls = fast.get("controls_digest") != ref.get("controls_digest")
    confirmed = {r["id"]: r for r in fast["results"] if r["outcome"] in ("loss", "gain")}
    different_witnesses = [
        r["id"]
        for r in ref["results"]
        if r["id"] in confirmed
        and r["outcome"] == confirmed[r["id"]]["outcome"]
        and any(
            r.get(side + "_witness_digest") != confirmed[r["id"]].get(side + "_witness_digest")
            for side in ("old", "new")
        )
    ]
    state = (
        "MISMATCH"
        if changes
        or fast["status"] != ref["status"]
        or different_controls
        or different_witnesses
        else "INCONCLUSIVE"
        if incomplete
        else "MATCH"
    )
    return {
        "state": state,
        "differences": changes,
        "different_controls": different_controls,
        "different_witnesses": different_witnesses,
        "candidate_status": fast["status"],
        "full_status": ref["status"],
        "full_outcomes": theirs,
        "full_runs": ref["runs"],
        "full_case_reports": ref["case_reports"],
        "full_elapsed_s": ref["elapsed_s"],
        "combined_runs": ref["runs"] + fast["runs"],
        "full_losses": [r for r in ref["results"] if r["outcome"] == "loss"],
    }


@dataclass
class ReplayPair:
    base: str
    head: str
    old: dict[str, bytes]
    new: dict[str, bytes]
    changed: int
    product_changes: set[str]


def snapshots(
    root: Path,
    base: str,
    head: str,
    extra: tuple[str, ...],
    *,
    python_only: bool = False,
    fixtures: tuple[str, ...] = (),
) -> ReplayPair:
    """Overlay old tests onto new product code once for every selected target."""
    from .source_index import fixture_file

    def include(path: str) -> bool:
        return path.endswith(".py") or path in CONFIGS or fixture_file(path, fixtures)

    scope = include if python_only else None
    a, b = tree(root, base, include=scope), tree(root, head, include=scope)
    if a.special or b.special:
        raise InputError(
            "Level 3 requires ordinary files only. Symlinks and submodules are unsupported."
        )
    tests_a = {p for p in a.entries if test_path(p, extra)}
    tests_b = {p for p in b.entries if test_path(p, extra)}
    for folder in fixtures:
        if not any(fixture_file(p, (folder,)) for p in tests_a | tests_b):
            raise InputError("No supported fixture data under " + folder)
    if not tests_a or not tests_b:
        raise InputError("No recognized tests in one or both commits")
    for cfg in CONFIGS:
        if a.entries.get(cfg) != b.entries.get(cfg):
            raise InputError(
                "Root test/build configuration changed. Review the configuration separately first."
            )
    new = read_tree(root, b, b.entries)
    old = {p: v for p, v in new.items() if p not in tests_b}
    prior = read_tree(root, a, tests_a)
    if sum(map(len, old.values())) + sum(map(len, prior.values())) > 128 * 1024 * 1024:
        raise InputError("Expanded old suite exceeds 128 MiB")
    old.update(prior)
    return ReplayPair(
        a.name,
        b.name,
        old,
        new,
        sum(a.entries.get(p) != b.entries.get(p) for p in tests_a | tests_b),
        {p for p in b.entries.keys() - tests_b if a.entries.get(p) != b.entries[p]},
    )


def prove(
    root: Path,
    base: str,
    head: str,
    plan: Plan,
    *,
    trust: bool,
    incremental: bool = False,
    impact: str | bool = False,
    audit: bool = False,
    cache_dir: Path | None = None,
    cache_tag: str = "",
) -> Fact:
    if not trust:
        raise InputError(
            "This runs repository code outside a sandbox. Review both commits first and pass --trust."
        )
    validate(plan)
    root = root_path(root)
    pair = snapshots(root, base, head, plan.extra)
    old, new = pair.old, pair.new
    if not incremental and (cache_dir is not None or cache_tag):
        raise InputError("--cache-dir and --cache-tag require --incremental")
    if audit and not (impact or incremental):
        raise InputError("--audit-full requires --incremental or --impact")
    if incremental and cache_dir is None:
        from .store import StoreError, _folder

        try:
            cache_dir = _folder(root, "mutation-v1", create=True)
        except (StoreError, OSError) as exc:
            raise InputError("Cannot create local mutation history") from exc
    history = History(cache_dir, cache_tag) if incremental and cache_dir else None
    result = compare_mutants(old, new, plan, history=history, impact=impact, audit=audit)
    result.update(
        base=pair.base,
        head=pair.head,
        target=plan.target,
        operator=plan.operator,
        selector=list(plan.tests),
        line_range=plan.lines,
        sites=plan.sites,
        timeout=plan.timeout,
        extra_test_paths=list(plan.extra),
        plugins=list(plan.plugins),
        limit=plan.limit,
        tests_changed=pair.changed,
    )
    return result

"""Optional runtime evidence for the planner. Invoked only after explicit trust."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from . import runtime
from .contrastive import Contrast, eligible
from .delta import Delta
from .facts import Fact
from .gitio import test_path
from .prove import Plan, ReplayPair, _execute, clean_ok
from .provenance import Slice, dependencies, removed_checks

if TYPE_CHECKING:
    from .automatic import Options
    from .planner import Location, Planner


@dataclass
class Sites:
    lines: set[int]
    outputs: dict[int, set[str]]
    related: set[int] = field(default_factory=set)

    def produces(self, line: int, symbol: str) -> bool:
        names = self.outputs.get(line, set())
        return "*" in names or symbol.split(".")[-1] in names


def sites(slice_: Slice) -> Sites:
    """Distinguish calls feeding the receiver from the value being checked.

    Trace frames identify caller lines, not the expression evaluated. When
    nested calls share a line require a matching method or function name.
    Dynamic dispatch is safe to associate only on an unambiguous call line.
    """
    counts = Counter(c.lineno for c in slice_.calls)
    outputs: dict[int, set[str]] = defaultdict(set)
    for item in slice_.observed:
        if isinstance(item, ast.Attribute):
            outputs[item.lineno].add(item.attr)
        elif isinstance(item, ast.Call):
            target = item.func
            if counts[item.lineno] == 1:
                outputs[item.lineno].add("*")
            elif isinstance(target, ast.Attribute):
                outputs[item.lineno].add(target.attr)
            elif isinstance(target, ast.Name):
                outputs[item.lineno].add(target.id)
    return Sites(set(counts) | set(outputs), outputs)


def _assignment_sites(fn: ast.AST, line: int, sources: set[str]) -> set[int]:
    """Trace implicit operators in one straight-line block, including loop bodies."""
    found: set[int] = set()
    for block in ast.walk(fn):
        for _, nodes in ast.iter_fields(block):
            if not isinstance(nodes, list) or not nodes or not isinstance(nodes[0], ast.stmt):
                continue
            end = next(
                (i for i, node in enumerate(nodes) if getattr(node, "lineno", 0) == line), None
            )
            if end is None:
                continue
            wanted = set(sources)
            for stmt in reversed(nodes[max(0, end - 16) : end]):
                if isinstance(stmt, ast.Assert):
                    continue
                if not (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                ):
                    break
                name = stmt.targets[0].id
                if name not in wanted:
                    continue
                wanted.remove(name)
                for part in ast.walk(stmt.value):
                    if isinstance(
                        part,
                        (
                            ast.Call,
                            ast.BinOp,
                            ast.UnaryOp,
                            ast.Subscript,
                            ast.Attribute,
                            ast.Compare,
                        ),
                    ):
                        found.add(part.lineno)
                    if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Load):
                        wanted.add(part.id)
            return found
    return found


def _removed_calls(old: ast.AST, new: ast.AST, line: int) -> set[int]:
    """Side effects can reach an assertion without a direct value dependency.

    Use only absent calls in the same block. Do not cross unrelated statements.
    This evidence never qualifies as an observed output producer.
    """
    surviving = {ast.dump(c) for c in ast.walk(new) if isinstance(c, ast.Call)}
    for parent in ast.walk(old):
        for _, group in ast.iter_fields(parent):
            if not isinstance(group, list) or not group or not isinstance(group[0], ast.stmt):
                continue
            i = next((i for i, n in enumerate(group) if getattr(n, "lineno", 0) == line), None)
            if i is None:
                continue
            result = set()
            for stmt in reversed(group[max(0, i - 4) : i]):
                if not isinstance(stmt, (ast.Expr, ast.Assign, ast.With)):
                    break
                lost = {
                    c.lineno
                    for c in ast.walk(stmt)
                    if isinstance(c, ast.Call) and ast.dump(c) not in surviving
                }
                if not lost:
                    break
                result.update(lost)
            return result
    return set()


@dataclass(frozen=True)
class Focus:
    key: str
    alert: str
    replay: str
    left: Sites
    right: Sites
    removed: bool

    @property
    def one_sided(self) -> bool:
        return self.removed or not self.right.lines


def focus_set(planner: Planner, signals: list[Fact]) -> list[Focus]:
    """An absent test has no node selector in the new suite. Replay the module."""
    result = []
    names: set[str] = set()
    for s in sorted(signals, key=lambda x: not x.get("priority"))[:128]:
        path = s.get("call_path") or s["path"]
        name = s.get("caller") or s["test"]
        if not name or not path.endswith(".py") or path.startswith(("-", "@")):
            continue
        key = path + "::" + name
        if len(names) >= 8 and key not in names:
            continue
        old, new = planner.module(path, True), planner.module(path)
        if not old or name not in old.tests:
            continue
        removed = not new or name not in new.tests
        left = sites(
            removed_checks(old.tests[name])
            if removed
            else dependencies(old.tests[name], s.get("previous_call_line") or s.get("old_line"))
        )
        right = Sites(set(), {})
        if new and name in new.tests and s["rule"] != "assertion_removed":
            right = sites(dependencies(new.tests[name], s.get("call_line") or s.get("line")))
        if not removed and new and s["rule"] == "assertion_removed":
            line = s.get("previous_call_line") or s.get("old_line")
            if line:
                prior = old.tests[name]
                source = dependencies(prior, line)
                left.lines.update(_assignment_sites(prior, line, source.sources))
                left.related.update(_removed_calls(prior, new.tests[name], line))
        if not left.lines and not removed and not left.related:
            continue
        names.add(key)
        result.append(Focus(key, s["id"], path if removed else key, left, right, removed))
    return result


@dataclass
class Observed:
    route: tuple[Location, ...]
    hits: set[int]
    arcs: set[tuple[int, int]]
    producer: bool = False
    anchored: bool = False


def routes(
    result: Fact, req: Focus, earlier: bool, planner: Planner
) -> dict[Location, Observed]:
    out: dict[Location, Observed] = {}
    scope = req.left if earlier else req.right
    for case, caller, steps, lines, edges in result.get("routes", ()):
        if case != req.key or not steps:
            continue
        anchored = caller in scope.lines
        if not anchored and not (earlier and (req.removed or caller in scope.related)):
            continue
        route = tuple((p, n) for p, n in steps)
        path, symbol = location = route[-1]
        if path not in planner.pair.new or test_path(path, planner.extra):
            continue
        # A project-local test helper can sit between the test and its target.
        # Retain that context but never propose a mutation in a test module.
        # The static hop budget bounds speculative traversal. Recorded edges
        # are already bounded by the inspector and may cross more layers.
        if any(p not in planner.pair.new and p not in planner.pair.old for p, _ in route):
            continue
        found = out.setdefault(location, Observed(route, set(), set()))
        if (anchored and not found.anchored) or (
            anchored == found.anchored and len(route) < len(found.route)
        ):
            found.route = route
        found.anchored |= anchored
        found.hits.update(lines)
        found.arcs.update((a, b) for a, b in edges)
        found.producer |= len(route) == 1 and scope.produces(caller, symbol)
    return out


def register(
    planner: Planner, requests: list[Focus], left: Fact, right: Fact, out: Fact
) -> None:
    """Build a bounded observed graph. Absence is relative to the clean controls only."""
    later = {p: dict(counts) for p, counts in right.get("coverage", {}).items()}
    arcs = {tuple(e) for e in right.get("arcs", [])}
    graph: set[tuple[str, str]] = set()
    effects = eligible(left, right)
    from .differential import transitions

    jumps = transitions(left, right)
    from .portfolio import changes

    operands = changes(left, right)
    callers: dict[tuple[str, Location], set[tuple[Location, int]]] = defaultdict(set)
    for test, owner, site, callee in left.get("site_edges", ()):
        callers[test, (callee[0], callee[1])].add(((owner[0], owner[1]), site))
    successors: dict[tuple[str, int], set[int]] = defaultdict(set)
    for filename, first, second in arcs:
        successors[filename, first].add(second)
    old_cases = {t.partition("[")[0] for t in left["passed"]}
    new_cases = {t.partition("[")[0] for t in right["passed"]}
    lost: set[tuple[str, int]] = set()
    diverged: set[tuple[str, int]] = set()
    # Sort novel locations before applying the global reporting budget.
    candidates = []
    for req in requests:
        if req.key not in old_cases or (not req.removed and req.key not in new_cases):
            continue
        if req.removed and req.key in new_cases:
            continue
        old_routes = routes(left, req, True, planner)
        new_routes = routes(right, req, False, planner)
        for loc, old in sorted(old_routes.items()):
            p, sym = loc
            if planner.pair.old.get(p) != planner.pair.new.get(p):
                continue
            new = new_routes.get(loc)
            shared = old.hits.intersection(new.hits) if new else set()
            absent = {n for n in old.hits if not later.get(p, {}).get(n)}
            different = {a for a, b in old.arcs if (p, a, b) not in arcs and a in old.hits}
            if not req.one_sided and not shared and not absent and not different:
                continue
            kept = old.hits if req.one_sided else shared.union(absent, different)
            if not kept:
                continue
            producer = old.producer and bool(new and new.producer and shared)
            old_only = req.one_sided or not shared
            priority = (not bool(absent or different), not old.anchored, len(old.route))
            candidates.append(
                (priority, req, loc, old, kept, producer, old_only, absent, different)
            )
    used = 0
    for _, req, loc, obs, keep, producer, one, uncovered, changed in sorted(
        candidates, key=lambda t: t[0]
    )[:128]:
        key = req.replay, req.alert
        item = key, loc
        planner.traces.setdefault(key, {})[loc] = keep
        planner.locals[item] = [
            point
            for point in operands.get((req.key, loc), ())
            if point[0] in keep and point[0] not in uncovered
        ]
        planner.call_sites[item] = callers.get((req.key, loc), set())
        planner.jumps[item] = keep.intersection(jumps.get((req.key, loc), set()))
        p, _ = loc
        if producer:
            planner.trace_outputs.add(item)
        if len(obs.route) > 1:
            planner.trace_routes[item] = obs.route
        if one:
            planner.one_sided.add(item)
        planner.deltas[item] = Delta(
            uncovered, changed, {n: later.get(p, {}).get(n, 0) for n in keep}, obs.anchored, one
        )
        observed_arcs = {
            (line, step) for line in changed for step in successors.get((p, line), ())
        }
        planner.contrasts[item] = Contrast(
            effects.get((req.key, loc), ()),
            frozenset(
                (a, b) for a, b in obs.arcs if a in changed and (a, b) not in observed_arcs
            ),
            frozenset(observed_arcs),
        )
        lost.update((p, n) for n in uncovered)
        diverged.update((p, n) for n in changed)
        nodes = [req.key, *[f"{f}::{symbol}" for f, symbol in obs.route]]
        graph.update(zip(nodes[:-1], nodes[1:], strict=True))
        used += 1
    out.update(
        state="observed" if used else "no_observed_path",
        observed=used,
        effect_sites=sum(len(t.slots) for t in planner.contrasts.values()),
        effect_limit=bool(left.get("effects_limited") or right.get("effects_limited")),
        nested=len(planner.trace_routes),
        producers=len(planner.trace_outputs),
        expression_contrasts=sum(len(points) for points in planner.locals.values()),
        expression_limit=bool(left.get("local_limit") or right.get("local_limit")),
        changed_decisions=sum(len(u) for u in planner.jumps.values()),
        caller_sites=sum(len(u) for u in planner.call_sites.values()),
        branch_limit=bool(left.get("jump_limit") or right.get("jump_limit")),
        one_sided_locations=len(planner.one_sided),
        uncovered_lines=len(lost),
        changed_transitions=len(diverged),
        edges=[list(e) for e in sorted(graph)[:256]],
        edge_count=len(graph),
        graph_limited=bool(out.get("graph_limited"))
        or len(graph) > 256
        or len(candidates) > 128,
        depth_limited=bool(left.get("deep_paths") or right.get("deep_paths")),
    )
    if len(candidates) > 128:
        planner.truncated = True


def earlier_paths(planner: Planner, requests: list[Focus], earlier: Fact) -> Fact:
    """Expose earlier evidence for a deleted module without inventing a later run."""
    paths: list[Fact] = []
    for req in requests:
        if not req.removed or req.replay in planner.pair.new:
            continue
        for (path, name), obs in routes(earlier, req, True, planner).items():
            if len(paths) >= 128:
                return {"earlier_paths": paths, "graph_limited": True}
            paths.append(
                {
                    "test": req.key,
                    "path": path,
                    "function": name,
                    "chain": [req.key, *[p + "::" + n for p, n in obs.route]],
                    "executed_lines": sorted(obs.hits)[:64],
                    "truncated": len(obs.hits) > 64,
                }
            )
    return {"earlier_paths": paths} if paths else {}


def discover(planner: Planner, pair: ReplayPair, signals: list[Fact], options: Options) -> Fact:
    reqs = focus_set(planner, signals)
    out: Fact = {
        "state": "no_shared_call",
        "runs": 0,
        "case_reports": 0,
        "observed": 0,
        "selectors": sorted({r.key for r in reqs}),
        "single_side": sum(r.one_sided for r in reqs),
    }
    if not reqs:
        return out
    # Avoid overlapping path and node selectors. Every removed test gets a
    # real comparison against the remaining module, never a synthetic pass.
    whole = {r.replay for r in reqs if r.one_sided and r.removed}
    targets = sorted(
        whole | {r.replay for r in reqs if r.replay.partition("::")[0] not in whole}
    )
    out["scope"] = targets
    recordings: list[Fact] = []
    for files in (pair.old, pair.new):
        if runtime.expired():
            out["state"] = "total_timeout"
            return out
        chosen = tuple(s for s in targets if s.partition("::")[0] in files)
        if not chosen:
            out["state"] = "no_comparable_suite"
            if recordings:
                out["observed_before"] = len(recordings[0].get("routes", []))
            return out
        plan = Plan(
            chosen[0].partition("::")[0],
            tests=chosen,
            discovery=True,
            trace_cases=tuple(out["selectors"]),
            plugins=options.plugins,
            replay_profile=options.replay_profile,
            import_roots=options.import_roots,
            timeout=options.timeout,
        )
        result = _execute(files, plan, 0)
        out["runs"] += int(not result.get("not_launched"))
        out["case_reports"] += sum(
            len(result.get(k, [])) for k in ("passed", "failed", "skipped")
        )
        if not clean_ok(result) or result.get("trace_capped"):
            out["problem"] = result.get("problem")
            out["missing"] = result.get("missing", [])
            out["state"] = "trace_limit" if result.get("trace_capped") else "failed_control"
            return out
        if not recordings:
            out.update(earlier_paths(planner, reqs, result))
        recordings.append(result)
    register(planner, reqs, recordings[0], recordings[1], out)
    return out

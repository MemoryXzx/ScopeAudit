"""Optional runtime evidence for the planner. Invoked only after explicit trust."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .facts import Fact
from .gitio import test_path
from .prove import Plan, ReplayPair, _execute, clean_ok
from .provenance import Slice, dependencies

if TYPE_CHECKING:
    from .automatic import Options
    from .planner import Location, Planner


@dataclass
class Sites:
    lines: set[int]
    outputs: dict[int, set[str]]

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


def discover(planner: Planner, pair: ReplayPair, signals: list[Fact], options: Options) -> Fact:
    selected: dict[str, list[tuple[str, Sites, Sites]]] = {}
    for s in sorted(signals, key=lambda x: not x.get("priority"))[:128]:
        path = s.get("call_path") or s["path"]
        name = s.get("caller") or s["test"]
        if not name or not path.endswith(".py") or path.startswith(("-", "@")):
            continue
        old, new = planner.module(path, True), planner.module(path)
        if not old or not new or name not in old.tests or name not in new.tests:
            continue
        key = path + "::" + name
        if len(selected) >= 8 and key not in selected:
            continue
        line_a = s.get("previous_call_line") or s.get("old_line")
        line_b = s.get("call_line") or s.get("line")

        a = sites(dependencies(old.tests[name], line_a))
        b = sites(dependencies(new.tests[name], line_b))
        if a.lines and b.lines:
            selected.setdefault(key, []).append((s["id"], a, b))
    out: Fact = {
        "state": "no_shared_call",
        "runs": 0,
        "case_reports": 0,
        "selectors": list(selected),
        "observed": 0,
    }
    if not selected:
        return out
    module = next(iter(selected)).partition("::")[0]
    plan = Plan(
        module,
        tests=tuple(selected),
        discovery=True,
        plugins=options.plugins,
        timeout=options.timeout,
    )
    recordings = []
    nested: list[dict[tuple[tuple[str, str], tuple[Location, ...]], set[int]]] = [
        defaultdict(set),
        defaultdict(set),
    ]
    producers: list[set[tuple[tuple[str, str], Location]]] = [set(), set()]
    for i, files in enumerate((pair.old, pair.new)):
        result = _execute(files, plan, 0)
        out["runs"] += 1
        out["case_reports"] += sum(
            len(result.get(key, [])) for key in ("passed", "failed", "skipped")
        )
        if not clean_ok(result) or result.get("trace_capped"):
            out["state"] = "trace_limit" if result.get("trace_capped") else "failed_control"
            return out
        indexed: dict[tuple[str, str], dict[Location, set[int]]] = defaultdict(
            lambda: defaultdict(set)
        )
        for sel, path, symbol, caller, line in result.get("observed_calls", []):
            if path not in pair.new or test_path(path, planner.extra):
                continue
            for item in selected.get(sel, []):
                scope = item[1] if i == 0 else item[2]
                if caller in scope.lines:
                    indexed[(sel, item[0])][(path, symbol)].add(line)
                    if scope.produces(caller, symbol):
                        producers[i].add(((sel, item[0]), (path, symbol)))
        # Descendants of a checked call are observed execution evidence.
        # They do not automatically produce the asserted return value.
        for sel, caller, route, line in result.get("call_paths", []):
            if not 2 <= len(route) <= options.depth + 1:
                continue
            chain = tuple((p, n) for p, n in route)
            if any(p not in pair.new or test_path(p, planner.extra) for p, _ in chain):
                continue
            for alert, before, after in selected.get(sel, []):
                if caller in (before if i == 0 else after).lines:
                    nested[i][((sel, alert), chain)].add(line)
        recordings.append(indexed)
    left, right = recordings
    shared_outputs = producers[0] & producers[1]
    hits = 0
    for key in sorted(left.keys() & right.keys()):
        for loc in sorted(left[key].keys() & right[key].keys()):
            both = left[key][loc] & right[key][loc]
            if not both:
                continue
            if hits >= 128:
                out.update(state="trace_limit", observed=hits)
                return out
            planner.traces.setdefault(key, {})[loc] = both
            if (key, loc) in shared_outputs:
                planner.trace_outputs.add((key, loc))
            hits += 1
    for key, chain in sorted(nested[0].keys() & nested[1].keys(), key=lambda k: (len(k[1]), k)):
        both = nested[0][key, chain] & nested[1][key, chain]
        if not both:
            continue
        loc = chain[-1]
        if hits >= 128:
            out.update(state="trace_limit", observed=hits)
            return out
        entries = planner.traces.setdefault(key, {})
        if loc not in entries:
            hits += 1
            planner.trace_routes[key, loc] = chain
        entries.setdefault(loc, set()).update(both)
    out.update(
        nested=len(planner.trace_routes),
        state="observed" if hits else "no_shared_line",
        observed=hits,
        producers=len(planner.trace_outputs),
    )
    return out

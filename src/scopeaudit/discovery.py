"""Optional runtime evidence for the planner. Invoked only after explicit trust."""

from __future__ import annotations

import ast
from collections import defaultdict
from typing import TYPE_CHECKING

from .facts import Fact
from .gitio import test_path
from .prove import Plan, ReplayPair, _execute, clean_ok
from .provenance import dependencies

if TYPE_CHECKING:
    from .automatic import Options
    from .planner import Location, Planner


def discover(planner: Planner, pair: ReplayPair, signals: list[Fact], options: Options) -> Fact:
    selected: dict[str, list[tuple[str, set[int], set[int]]]] = {}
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

        def sites(nodes: set[ast.Call]) -> set[int]:
            return {n.lineno for n in nodes}

        a = sites(dependencies(old.tests[name], line_a).calls)
        b = sites(dependencies(new.tests[name], line_b).calls)
        if a and b:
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
                if caller in item[1 + i]:
                    indexed[(sel, item[0])][(path, symbol)].add(line)
        recordings.append(indexed)
    left, right = recordings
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
            hits += 1
    out.update(state="observed" if hits else "no_shared_line", observed=hits)
    return out

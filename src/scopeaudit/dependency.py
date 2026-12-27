"""Build a sparse, time-directed *possible* dependence graph for one clean run.

An edge a -> b means: include a if replaying b. Later may-writers retain
earlier may-writers transitively. Do not reorder tests or infer independence
from a missing edge. No project modules are imported here.
"""

from __future__ import annotations

import json
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

from .identities import safe_id

Record = dict[str, Any]


@dataclass
class Selection:
    requested: tuple[str, ...]
    members: tuple[str, ...]
    plan: Record


class DependencyGraph:
    def __init__(self, order: list[str], facts: dict[str, Record]):
        self.order = order
        self.index = {node: i for i, node in enumerate(order)}
        self.issues: dict[int, set[str]] = defaultdict(set)
        parents: dict[int, dict[int, set[str]]] = defaultdict(lambda: defaultdict(set))
        last: dict[str, int] = {}
        for i, node in enumerate(order):
            fact = facts.get(node)
            if fact is None:
                self.issues[i].add("missing_observation")
                continue
            self.issues[i].update(fact.get("unknown", []))
            for resource in set(fact["reads"]) | set(fact["writes"]):
                if resource in last:
                    parents[i][last[resource]].add(resource)
            for resource in fact["writes"]:
                last[resource] = i
            for prerequisite in fact.get("requires", []):
                j = self.index.get(prerequisite)
                if j is None or j >= i:
                    self.issues[i].add("unresolved_or_forward_requirement")
                else:
                    parents[i][j].add("declared")
        self.parents = {
            i: {j: sorted(v) for j, v in sorted(edges.items())} for i, edges in parents.items()
        }
        self.edges = sum(len(d) for d in self.parents.values())

    def plan(self, seeds: list[str], passed: list[str], *, shared: bool = False) -> Selection:
        """Multi-source reverse BFS. Project back onto the original test order."""
        root_ids = sorted({self.index[n] for n in seeds if n in self.index})
        queue = deque(root_ids)
        seen = set(queue)
        distance = dict.fromkeys(root_ids, 0)
        unknown: set[str] = set()
        while queue:
            i = queue.popleft()
            unknown.update(self.issues.get(i, ()))
            for j in self.parents.get(i, {}):
                if j not in seen:
                    distance[j] = distance[i] + 1
                    seen.add(j)
                    queue.append(j)
        ordered = sorted(seen)
        included = tuple(self.order[j] for j in ordered)
        reason = "closure"
        if shared:
            reason = "shared_line"
        elif not seeds:
            reason = "no_observed_seed"
        elif len(set(seeds)) != len(root_ids) or len(self.index) != len(self.order):
            reason = "ambiguous_ids"
        elif unknown:
            reason = "uncertain_dependency"
        elif not set(included) <= set(passed):
            reason = "nonpassing_required"
        elif 2 * len(included) >= len(self.order):
            reason = "dense_closure"
        elif not included:
            reason = "empty_selection"
        use = included if reason == "closure" else ()
        return Selection(
            tuple(self.order[j] for j in root_ids),
            use,
            {
                "seeds": root_ids,
                "closure": ordered,
                "added": sorted(seen - set(root_ids)),
                "max_depth": max(distance.values(), default=0),
                "reason": reason,
                "unknown": sorted(unknown),
                "scheduled": len(use) if use else len(self.order),
            },
        )

    def record(self) -> Record:
        return {
            "nodes": [safe_id(n) for n in self.order],
            "edges": [
                {"from": j, "to": i, "via": via}
                for i, ps in self.parents.items()
                for j, via in ps.items()
            ],
            "uncertain": [{"node": i, "why": sorted(v)} for i, v in self.issues.items() if v],
            "plans": {},
        }


def dot(graph: Record) -> str:
    """Graphviz DOT; numeric identity keeps redacted/parameterized IDs distinct."""

    def q(s: str) -> str:
        return json.dumps(s, ensure_ascii=False)

    lines = ["digraph ScopeAudit {", "rankdir=LR;", "node [shape=box,style=filled];"]
    for side, record in graph.items():
        if side not in ("old", "new"):
            continue
        lines.append(f'subgraph cluster_{side} {{ label="{side}";')
        roots = {k for p in record["plans"].values() for k in p["seeds"]}
        closure = {k for p in record["plans"].values() for k in p["closure"]}
        for idx, key in enumerate(record["nodes"]):
            color = "#aeeada" if idx in roots else "#ffeaaa" if idx in closure else "#e9eeef"
            lines.append(f'{side}_{idx} [label={q(key)},fillcolor="{color}"];')
        for edge in record["edges"]:
            label = q(", ".join(edge["via"]))
            lines.append(f"{side}_{edge['from']} -> {side}_{edge['to']} [label={label}];")
        lines.append("}")
    return "\n".join([*lines, "}", ""])
